"""Built-in checks for source code and settings. They need no extra program and never leave the computer.

A rule points at a line and says why it is worth attention. It cannot follow data through a program,
so every result carries a confidence, and the agent has to read the code before calling it confirmed.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass

SEVERITIES = ("critical", "high", "medium", "low", "info")


@dataclass(slots=True)
class Finding:
    rule: str
    title: str
    severity: str
    confidence: str  # high, medium, low
    category: str  # secret, code, dependency, config, container, web, malware
    file: str = ""
    line: int = 0
    evidence: str = ""
    remediation: str = ""
    reference: str = ""
    engine: str = "builtin"


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    title: str
    severity: str
    confidence: str
    category: str
    files: re.Pattern[str]
    pattern: re.Pattern[str]
    fix: str
    reference: str = ""
    unless: re.Pattern[str] | None = None  # when the line also matches this, it is fine
    whole: bool = False  # searched in the whole file, for statements that span lines


PY, JS, JVM, PHP = r"\.pyi?$", r"\.(?:[cm]?[jt]sx?|vue|svelte)$", r"\.(?:java|kt|groovy)$", r"\.php$"
CODE = r"\.(?:pyi?|[cm]?[jt]sx?|vue|svelte|java|kt|groovy|php|rb|go|cs|dart|rs|swift|c|cc|cpp|h|hpp)$"
CONFIG = r"(?:\.(?:ya?ml|json|toml|ini|cfg|conf|properties|xml|env[\w.]*)|(?:^|/)\.env[\w.-]*)$"


def _r(id_: str, title: str, severity: str, confidence: str, category: str, files: str, pattern: str, fix: str, reference: str = "", unless: str = "", whole: bool = False) -> Rule:
    return Rule(id_, title, severity, confidence, category, re.compile(files, re.I), re.compile(pattern), fix, reference, re.compile(unless) if unless else None, whole)


def _either_quote(pattern: str) -> str:
    """The same pattern for "text" and 'text', where the other quote may appear inside. Q stands for the quote."""
    return "(?:" + "|".join(pattern.replace("Q", q) for q in ('"', "'")) + ")"


CWE = "https://cwe.mitre.org/data/definitions/{}.html"
_SQL = r"\b(?i:select|insert\s+into|update|delete\s+from|drop|alter)\b"
# The shape of a statement, so that a message such as "Update failed" does not count.
_STATEMENT = r"\b(?i:select\b[^\"'`]{0,300}?\bfrom|insert\s+into|update\s+[^\s\"'`]+\s+set|delete\s+from)\b"
_JOINED = r"\s*(?:%\s*[\w(]|\+\s*[\w(]|\.format\()"
_WHERE = _either_quote(r"Q[^Q]*\b(?i:where|and|or|values|like)\b[^Q]*(?:=|\(|,|%|\blike\b)\s*[%'\"]?Q\s*\+\s*\w")
RULES: list[Rule] = [
    # injection
    _r("sql-python", "SQL built from text", "high", "medium", "code", PY, r"(?:\bexecute\w*|\braw|\btext|\bquery)\(\s*(?:" + _either_quote(rf"[fF][rR]?Q[^Q]*{_SQL}[^Q]*\{{(?!\{{)") + "|" + _either_quote(rf"Q[^Q]*{_SQL}[^Q]*Q{_JOINED}") + ")", "Pass values as parameters: execute('... WHERE id = %s', (value,)).", CWE.format(89)),
    _r("sql-python", "SQL built from text", "high", "medium", "code", PY, r"^\s*\w+\s*\+?=\s*\(?\s*(?:" + _either_quote(rf"[fF][rR]?Q\s*{_STATEMENT}[^Q]*\{{(?!\{{)") + "|" + _either_quote(rf"Q\s*{_STATEMENT}[^Q]*Q{_JOINED}") + "|" + _WHERE + ")", "Build the statement with placeholders and pass the values separately.", CWE.format(89)),
    _r("sql-python", "SQL built from text", "high", "medium", "code", PY, r"[fF][rR]?(?P<q>\"{3}|'{3})\s*(?i:select|insert|update|delete|with)\b(?:(?!(?P=q))[\s\S]){0,1500}?\{(?!\{)", "Build the statement with placeholders and pass the values separately.", CWE.format(89), whole=True),
    _r("sql-js", "SQL built from text", "high", "medium", "code", JS, rf"(?:\bquery|\bexecute|\braw|\$queryRawUnsafe|\$executeRawUnsafe)\(\s*`(?=[^`]{{0,1500}}?{_SQL})[^`]{{0,1500}}?\$\{{", "Use placeholders ($1 or ?) and pass the values as an array.", CWE.format(89), whole=True),
    _r("sql-js", "SQL built from text", "high", "medium", "code", JS, "(?:" + _either_quote(rf"Q\s*{_STATEMENT}[^Q]*Q\s*\+\s*[\w(]") + "|" + _WHERE + rf"|=\s*`\s*{_STATEMENT}[^`]*\$\{{)", "Use placeholders ($1 or ?) and pass the values as an array.", CWE.format(89)),
    _r("sql-jvm", "SQL built from text", "high", "medium", "code", JVM, rf"""(?:"\s*{_STATEMENT}[^"]*"\s*\+\s*\w|{_WHERE}|create(?:Native)?Query\([^)]*"\s*\+\s*\w|"\s*{_STATEMENT}[^"]*\$\{{?\w)""", "Use a PreparedStatement or named parameters (:id).", CWE.format(89)),
    _r("sql-php", "SQL built from text", "high", "medium", "code", PHP, rf"""(?:"\s*{_STATEMENT}[^"]*\$\w|["']\s*{_STATEMENT}[^"]*["']\s*\.\s*\$\w)""", "Use prepared statements with bound parameters.", CWE.format(89)),
    _r("sql-other", "SQL built from text", "high", "medium", "code", r"\.(?:go|cs|rb)$", rf"""(?:Sprintf\(\s*[`"]\s*{_STATEMENT}[^`"]*%[svq]|\$@?"\s*{_STATEMENT}[^"]*\{{\w|"\s*{_STATEMENT}[^"]*(?:"\s*\+\s*\w|#\{{)|\b(?:where|find_by_sql|order)\(\s*"[^"]*#\{{)""", "Pass values as parameters of the query.", CWE.format(89)),
    _r("command-python", "Shell command built from text", "high", "medium", "code", PY, r"(?:os\.(?:system|popen)\(\s*(?:[fF][\"']|" + _either_quote(r"Q[^Q]*Q\s*[%+]") + r"|\w+\s*[)+])|subprocess\.\w+\(.*shell\s*=\s*True)", "Pass a list of arguments and leave shell=True out.", CWE.format(78)),
    _r("command-js", "Shell command built from text", "high", "medium", "code", JS, r"\bexec(?:Sync)?\(\s*(?:`[^`]*\$\{|" + _either_quote(r"Q[^Q]*Q\s*\+") + ")", "Use execFile or spawn with a list of arguments.", CWE.format(78)),
    _r("command-jvm", "Shell command built from text", "high", "medium", "code", JVM, r"""(?:getRuntime\(\)\.exec\([^)]*\+|ProcessBuilder\([^)]*"(?:sh|bash|cmd(?:\.exe)?)")""", "Pass each argument separately to ProcessBuilder and avoid a shell.", CWE.format(78)),
    _r("eval", "Runs text as code", "high", "medium", "code", rf"(?:{PY}|{JS}|{PHP})", r"""(?<![\w.])(?:eval|exec)\(\s*(?!["'][^"']*["']\s*\))\w|new Function\([^)]*\w""", "Parse the input instead of running it, for example with json.loads or ast.literal_eval.", CWE.format(95), r"\.exec\(|def (?:eval|exec)|function (?:eval|exec)|\bexec\(\s*(?:`|cmd|command)"),
    _r("template-python", "Template built from text", "high", "medium", "code", PY, r"render_template_string\(\s*(?:[fF][\"']|" + _either_quote(r"Q[^Q]*Q\s*[%+]") + r"|\w+\s*[+)%]|request)", "Keep templates in files and pass values as variables.", CWE.format(1336)),
    _r("xss-js", "HTML inserted without cleaning", "medium", "medium", "code", JS, r"""(?:dangerouslySetInnerHTML|\.innerHTML\s*\+?=\s*(?!\s*["'`]\s*["'`])(?!\s*["'][^"'+]*["']\s*;?\s*$)|document\.write\(|v-html\s*=|bypassSecurityTrustHtml|\{@html)""", "Insert text with textContent, or clean the HTML with DOMPurify first.", CWE.format(79), r"DOMPurify|sanitize"),
    _r("xss-template", "Template output without escaping", "medium", "medium", "code", r"\.(?:html?|jinja2?|j2|erb|php|ejs|hbs)$", r"""(?:\|\s*safe\b|\{%\s*autoescape\s+(?:false|off)|<%-\s*(?!include)\w|\{\{\{\s*\w|<\?=?\s*(?:echo\s+)?\$_(?:GET|POST|REQUEST))""", "Let the template escape the value; use htmlspecialchars in PHP.", CWE.format(79)),
    _r("path-input", "File path taken from the request", "high", "medium", "code", CODE, r"""(?:open|send_file|FileResponse|sendFile|readFile(?:Sync)?|createReadStream|new File|Paths\.get)\(\s*[^)]*(?:request\.(?:args|form|GET|POST|query_params|query|params|body|getParameter)|req\.(?:query|params|body))""", "Resolve the path, then check that it is still inside the intended folder.", CWE.format(22)),
    _r("ssrf-input", "Address taken from the request", "high", "medium", "code", CODE, r"""(?:requests\.\w+|httpx\.\w+|urlopen|fetch|axios(?:\.\w+)?|new URL)\(\s*[^)]*(?:request\.(?:args|form|GET|POST|query_params|json|getParameter)|req\.(?:query|params|body))""", "Allow only known hosts and refuse private addresses.", CWE.format(918)),
    _r("redirect-input", "Redirect target taken from the request", "medium", "medium", "code", CODE, r"""(?:redirect|sendRedirect|HttpResponseRedirect|RedirectResponse)\(\s*[^)]*(?:request\.(?:args|GET|POST|query_params|getParameter)|req\.(?:query|params|body))""", "Redirect only to paths of your own site.", CWE.format(601)),
    # deserialization and parsers
    _r("pickle", "Loads data that can run code", "high", "medium", "code", PY, r"\b(?:pickle|cPickle|dill|shelve|marshal|jsonpickle)\.(?:loads?|open|decode)\(|\btorch\.load\((?![^)]*weights_only\s*=\s*True)", "Use JSON for data from outside. For PyTorch pass weights_only=True.", CWE.format(502)),
    _r("yaml-load", "YAML loader that can run code", "high", "high", "code", PY, r"\byaml\.(?:unsafe_load|full_load|load)\((?![^)]*(?:SafeLoader|CSafeLoader))", "Use yaml.safe_load.", CWE.format(502), r"yaml\.safe_load"),
    _r("java-deserialize", "Loads Java objects from data", "high", "medium", "code", JVM, r"\bnew ObjectInputStream\(|enableDefaultTyping\(|@JsonTypeInfo\(\s*use\s*=\s*(?:JsonTypeInfo\.)?Id\.CLASS", "Use a plain data format, or an ObjectInputFilter with an allow list.", CWE.format(502)),
    _r("php-unserialize", "Loads PHP objects from data", "high", "medium", "code", PHP, r"\bunserialize\(\s*\$", "Use json_decode, or pass ['allowed_classes' => false].", CWE.format(502)),
    _r("xxe", "XML parser that follows external entities", "medium", "medium", "code", rf"(?:{PY}|{JVM})", r"(?:DocumentBuilderFactory|SAXParserFactory|XMLInputFactory)\.newInstance\(\)|\blxml\.etree\.(?:parse|fromstring)\(|resolve_entities\s*=\s*True", "Turn external entities off; in Python use defusedxml.", CWE.format(611)),
    # cryptography and transport
    _r("weak-password-hash", "Password hashed with a fast algorithm", "high", "medium", "code", CODE, r"(?i)(?:md5|sha1|sha256|sha-1|sha-256)\W.{0,60}(?:passw|pwd)|(?:passw|pwd)\w*.{0,60}(?:\bmd5|\bsha1|\bsha256|sha-1|sha-256)", "Use argon2, bcrypt or scrypt.", CWE.format(916), r"(?i)pbkdf2|hmac"),
    _r("weak-hash", "Weak hash algorithm", "low", "medium", "code", CODE, r"""(?i)(?:hashlib\.(?:md5|sha1)\(|createHash\(\s*["'](?:md5|sha1)["']|MessageDigest\.getInstance\(\s*"(?:MD5|SHA-?1)")""", "Use SHA-256 when this protects anything; for plain checksums it is fine.", CWE.format(328), r"usedforsecurity\s*=\s*False"),
    _r("weak-cipher", "Weak or outdated encryption", "high", "medium", "code", CODE, r"""(?:\b(?:DES|DESede|RC4|ARC4|Blowfish)\.new\(|Cipher\.getInstance\(\s*"(?:DES|DESede|RC4|AES"|AES/ECB)|MODE_ECB|createCipher\()""", "Use AES-GCM with a new nonce for every message.", CWE.format(327)),
    _r("tls-off", "Certificate check turned off", "high", "high", "code", rf"(?:{CODE}|{CONFIG})", r"""(?:verify\s*=\s*False|rejectUnauthorized["']?\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED["']?\s*[=:\]]+\s*["']?0|_create_unverified_context|InsecureSkipVerify\s*:\s*true|CURLOPT_SSL_VERIFYPEER\s*,\s*(?:false|0)|ALLOW_ALL_HOSTNAME_VERIFIER|badCertificateCallback\s*=\s*\([^)]*\)\s*=>\s*true)""", "Leave the check on. For your own certificate authority, pass its certificate instead.", CWE.format(295)),
    _r("weak-random", "Predictable random value used as a secret", "medium", "medium", "code", CODE, r"(?i)(?:token|secret|passw|session|otp|nonce|salt|reset|api_?key)\w*\s*[:=].{0,60}(?:random\.(?:random|randint|choice|choices|randrange)\(|Math\.random\(|new Random\(|\brand\()", "Use secrets.token_urlsafe, crypto.randomBytes or SecureRandom.", CWE.format(330)),
    # accounts, sessions and API protection
    _r("jwt-none", "Token accepted without checking its signature", "critical", "high", "code", CODE, r"""(?i)(?:verify_signature["']?\s*:\s*False|jwt\.decode\([^)]*verify\s*=\s*False|algorithms?["']?\s*[:=]\s*\[?\s*["']none["'])""", "Verify the signature and fix the list of accepted algorithms.", CWE.format(347)),
    _r("cors-any", "Any website may call this API", "medium", "medium", "code", rf"(?:{CODE}|{CONFIG})", r"""(?:allow_origins\s*=\s*\[\s*["']\*["']|Access-Control-Allow-Origin["']?\s*[,:=]\s*["']\*|@CrossOrigin(?:\(\s*(?:origins\s*=\s*)?"\*"\s*\)|\s*$)|CORS_(?:ORIGIN_)?ALLOW_ALL(?:_ORIGINS)?\s*=\s*True|allowedOrigins\(\s*"\*"|origin\s*:\s*["']\*["'])""", "List the exact origins that need access, above all when cookies are used.", CWE.format(942)),
    _r("csrf-off", "Protection against forged requests turned off", "medium", "medium", "code", CODE, r"(?:csrf\(\)\.disable\(\)|csrf\s*\(\s*(?:AbstractHttpConfigurer::disable|\w+\s*->\s*\w+\.disable\(\))|csrf\s*\{\s*(?:it\.)?disable|@csrf_exempt|WTF_CSRF_ENABLED\s*=\s*False)", "Keep it on for sites that use cookies. For APIs with bearer tokens only, turning it off is fine.", CWE.format(352)),
    _r("spring-permit-all", "Every request is allowed without login", "high", "medium", "code", JVM, r"anyRequest\(\)\.permitAll\(\)|web\.ignoring\(\)\.\w+\(\s*\"/\*\*\"", "End the rules with anyRequest().authenticated() and open single paths only.", CWE.format(862)),
    _r("cookie-flags", "Cookie readable by scripts or sent without encryption", "low", "medium", "code", CODE, r"(?i)(?:httponly|secure|session_cookie_secure|session_cookie_httponly|csrf_cookie_secure)[\"']?\s*[:=]\s*(?:False|false)\b", "Set HttpOnly, Secure and SameSite for session cookies.", CWE.format(1004)),
    _r("debug-on", "Debug mode turned on", "medium", "medium", "config", rf"(?:{PY}|{CONFIG})", r"(?:^\s*DEBUG\s*=\s*True|app\.run\([^)]*debug\s*=\s*True|^\s*(?:FLASK_DEBUG|APP_DEBUG|DEBUG)\s*[=:]\s*(?:1|true)\b)", "Turn it off outside development: it shows source code and settings to visitors.", CWE.format(489)),
    _r("django-hosts", "Django answers to any host name", "low", "medium", "config", PY, r"""ALLOWED_HOSTS\s*=\s*\[\s*["']\*["']""", "List the real host names.", CWE.format(644)),
    _r("actuator-open", "All Spring management endpoints are public", "high", "medium", "config", CONFIG, r"""(?:exposure\.include\s*[=:]\s*["']?\*|^\s*include\s*:\s*["']\*["'])""", "Expose only health and info, and protect the rest with a login.", CWE.format(200)),
    _r("default-password", "Password written into the settings", "high", "medium", "secret", CONFIG, r"""(?i)(?:password|passwd|secret)["']?\s*[:=]\s*["']?(?!\s*$)(?:admin|root|password|passw0rd|123456\d*|changeme|secret|postgres|test|guest|toor|qwerty)["']?\s*,?\s*$""", "Read it from an environment variable or a secret store, and change it.", CWE.format(798)),
    # containers, pipelines and infrastructure
    _r("docker-root", "Container runs as root", "medium", "medium", "container", r"(?:^|/)[^/]*dockerfile[^/]*$", r"^\s*USER\s+(?:root|0)\s*$", "Create a user in the Dockerfile and switch to it with USER.", CWE.format(250)),
    _r("docker-latest", "Base image without a fixed version", "low", "high", "container", r"(?:^|/)[^/]*dockerfile[^/]*$", r"^\s*FROM\s+(?!scratch\b)(?!\S*@)(?:[\w.-]+(?::\d+)?/)*[\w.-]+(?::latest)?(?:\s+AS\s+\w+)?\s*$", "Name a version, better a digest, so builds stay the same.", CWE.format(1357), r"(?i)^\s*FROM\s+(?:\$|base\b|build\b|builder\b|deps\b|runner\b)"),
    _r("docker-pipe-shell", "Downloads a script and runs it unchecked", "medium", "high", "container", r"(?:^|/)[^/]*dockerfile[^/]*$|\.(?:sh|ya?ml)$", r"(?:curl|wget)[^|;&]*\|\s*(?:sudo\s+)?(?:ba|z)?sh\b", "Download a fixed version, check its checksum, then run it.", CWE.format(494)),
    _r("docker-secret", "Secret stored in the image", "high", "medium", "secret", r"(?:^|/)[^/]*dockerfile[^/]*$", r"(?i)^\s*(?:ENV|ARG)\s+\w*(?:password|secret|token|api_?key)\w*\s*=\s*[\"']?[^\s\"'$]{6,}", "Pass it at run time, or use build secrets (RUN --mount=type=secret).", CWE.format(798)),
    _r("compose-privileged", "Container with full access to the host", "high", "high", "container", r"\.ya?ml$", r"^\s*(?:privileged\s*:\s*true|-\s*/var/run/docker\.sock:|hostNetwork\s*:\s*true|hostPID\s*:\s*true)", "Leave it out, or add the single capability that is needed.", CWE.format(250)),
    _r("k8s-escalation", "Container may gain more rights", "medium", "high", "container", r"\.ya?ml$", r"^\s*(?:allowPrivilegeEscalation\s*:\s*true|runAsUser\s*:\s*0\s*$|runAsNonRoot\s*:\s*false)", "Set runAsNonRoot: true and allowPrivilegeEscalation: false.", CWE.format(250)),
    _r("actions-injection", "Workflow runs text that outsiders control", "high", "medium", "config", r"\.github/workflows/[^/]+\.ya?ml$", r"(?:run:|^\s{6,}\S).*\$\{\{\s*github\.(?:event\.(?:issue|pull_request|comment|review|discussion)\.(?:title|body)|head_ref|event\.pull_request\.head\.ref)", "Put the value into an environment variable and use \"$NAME\" in the script.", CWE.format(94)),
    _r("actions-pr-target", "Workflow with write access runs for outside pull requests", "medium", "low", "config", r"\.github/workflows/[^/]+\.ya?ml$", r"^\s*pull_request_target\s*:?", "Use pull_request, or never check out the code of the pull request here.", CWE.format(829)),
    _r("open-to-world", "Open to the whole internet", "medium", "medium", "config", r"\.(?:tf|ya?ml|json)$", r"(?:cidr_blocks|CidrIp|source_ranges|source_address_prefix)[\"']?\s*[:=]\s*\[?\s*[\"'](?:0\.0\.0\.0/0|\*)", "Allow only the addresses that need access.", CWE.format(284)),
    _r("public-bucket", "Storage readable by everyone", "high", "medium", "config", r"\.(?:tf|ya?ml|json)$", r"(?:acl|AccessControl|access_control)[\"']?\s*[:=]\s*[\"'](?:public-read(?:-write)?|PublicRead(?:Write)?)", "Make it private and share single files with signed links.", CWE.format(732)),
    # memory safety
    _r("c-unsafe-copy", "Copies without checking the size", "high", "medium", "code", r"\.(?:c|cc|cpp|cxx|h|hpp)$", r"\b(?:gets|strcpy|strcat|sprintf|vsprintf)\s*\(", "Use fgets, snprintf or a string class with a known size.", CWE.format(120)),
    _r("c-format", "Format text from a variable", "high", "medium", "code", r"\.(?:c|cc|cpp|cxx)$", r"\b(?:printf|syslog)\s*\(\s*\w+\s*\)|\bfprintf\s*\(\s*\w+\s*,\s*\w+\s*\)", "Write printf(\"%s\", text).", CWE.format(134)),
    # mobile
    _r("android-cleartext", "App allows unencrypted connections", "medium", "high", "config", r"AndroidManifest\.xml$", r"usesCleartextTraffic\s*=\s*\"true\"", "Use HTTPS and remove the setting.", CWE.format(319)),
    _r("android-debuggable", "Released app can be debugged", "high", "high", "config", r"AndroidManifest\.xml$", r"android:debuggable\s*=\s*\"true\"", "Remove the setting; the build type decides it.", CWE.format(489)),
    _r("ios-cleartext", "App allows unencrypted connections", "medium", "high", "config", r"\.plist$", r"NSAllowsArbitraryLoads", "Allow single hosts only.", CWE.format(319)),
]  # fmt: skip

# Tokens with a shape of their own. The value itself is never stored or shown.
SECRETS: list[tuple[str, str, re.Pattern[str]]] = [
    ("aws-access-key", "AWS access key", re.compile(r"\b((?:AKIA|ASIA)[0-9A-Z]{16})\b")),
    ("github-token", "GitHub token", re.compile(r"\b((?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b")),
    ("google-api-key", "Google API key", re.compile(r"\b(AIza[0-9A-Za-z_-]{35})\b")),
    ("slack-token", "Slack token", re.compile(r"\b(xox[abposr]-[0-9A-Za-z-]{10,})")),
    ("stripe-key", "Stripe secret key", re.compile(r"\b((?:sk|rk)_live_[0-9A-Za-z]{20,})\b")),
    ("openai-key", "OpenAI key", re.compile(r"\b(sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,})\b")),
    ("anthropic-key", "Anthropic key", re.compile(r"\b(sk-ant-[A-Za-z0-9_-]{32,})\b")),
    ("huggingface-token", "Hugging Face token", re.compile(r"\b(hf_[A-Za-z]{30,40})\b")),
    ("npm-token", "npm token", re.compile(r"\b(npm_[A-Za-z0-9]{36})\b")),
    ("sendgrid-key", "SendGrid key", re.compile(r"\b(SG\.[\w-]{16,32}\.[\w-]{32,64})\b")),
    ("telegram-token", "Telegram bot token", re.compile(r"\b(\d{8,10}:AA[\w-]{33})\b")),
    ("private-key", "Private key", re.compile(r"(-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY(?: BLOCK)?-----)")),
    ("connection-string", "Password inside an address", re.compile(r"\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@\"'<>{}$]{1,64}:([^\s@\"'<>{}$%]{4,})@[^\s\"'/]+")),
    ("razorpay-key", "Razorpay key", re.compile(r"\b(rzp_live_[A-Za-z0-9]{14})\b")),
]  # fmt: skip
_ASSIGNED = re.compile(r"""(?ix)\b([\w.-]*(?:secret|token|passw(?:or)?d|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|auth[_-]?key)[\w.-]*)["']?\s*(?:=>|:=|[:=])\s*["'`]([^"'`\s]{8,200})["'`]""")
_PLACEHOLDER = re.compile(r"(?i)^(?:x{3,}|\*{3,}|\.{3,}|<.*>|\$\{?.*|\{\{.*|%.*%|your[-_ ].*|my[-_].*|change[-_]?me.*|example.*|sample.*|dummy.*|test.*|fake.*|mock.*|placeholder.*|todo.*|none|null|undefined|true|false|password|secret|token|.*(?:example|placeholder|your_|xxxx|1234567).*|process\.env.*|os\.environ.*)$")
_SAMPLE_KEY = re.compile(r"(?i)example|x{6,}|your[-_]?")  # for keys with a shape of their own, where digits in a row prove nothing
_SKIP_SECRET_FILES = re.compile(r"(?i)(?:package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|uv\.lock|\.min\.js|\.map|\.svg)$")


def entropy(text: str) -> float:
    return -sum((n := text.count(c) / len(text)) * math.log2(n) for c in set(text)) if text else 0.0


def mask(value: str) -> str:
    """Enough to recognize the key, too little to use it."""
    return f"{value[:4]}...{value[-2:]} ({len(value)} characters)" if len(value) >= 16 else f"{value[:2]}... ({len(value)} characters)"


def scan_secrets(path: str, text: str) -> Iterator[Finding]:
    if _SKIP_SECRET_FILES.search(path):
        return
    test_file = bool(re.search(r"(?i)(?:^|/)(?:tests?|__tests__|fixtures?|mocks?|examples?|docs?)/|\.(?:test|spec|example|sample|template)\b", path))
    advice = "Replace the key at its provider now: once it was in a file or in Git, treat it as known. Then read it from an environment variable or a secret store."
    for number, line in enumerate(text.split("\n"), 1):
        if len(line) > 4000 or re.search(r"(?i)(?:gitleaks|jarvis):\s*(?:allow|ignore)", line):
            continue
        found = False
        for rule, title, pattern in SECRETS:
            if (match := pattern.search(line)) and not (_PLACEHOLDER.match(match[1]) if rule == "connection-string" else _SAMPLE_KEY.search(match[1])):
                found = True
                severity = "medium" if test_file else "critical" if rule in ("private-key", "aws-access-key", "stripe-key", "github-token") else "high"
                yield Finding(f"secret-{rule}", title, severity, "medium" if test_file or rule == "connection-string" else "high", "secret", path, number, match[0].replace(match[1], mask(match[1])) if rule != "private-key" else match[1], advice, CWE.format(798))
        if not found and (match := _ASSIGNED.search(line)):
            value = match[2]
            if not _PLACEHOLDER.match(value) and entropy(value) >= (3.0 if len(value) >= 16 else 2.7) and re.search(r"\d", value) and not re.search(r"[({]|^https?://|^[\w-]+\.[\w.-]+$|^/", value):
                yield Finding("secret-assigned", f"Fixed value for {match[1]}", "low" if test_file else "high", "low" if test_file else "medium", "secret", path, number, f"{match[1]} = {mask(value)}", advice, CWE.format(798))


_IGNORED = re.compile(r"(?i)\b(?:nosec|nosemgrep|jarvis:\s*ignore)\b")
_COMMENT = re.compile(r"^\s*(?://|#(?!!)|\*|/\*|<!--|--\s)")


def scan_text(path: str, text: str) -> list[Finding]:
    """All built-in checks for one file."""
    out = list(scan_secrets(path, text))
    rules = [r for r in RULES if r.files.search(path)]
    if rules:
        test_file = bool(re.search(r"(?i)(?:^|/)(?:tests?|__tests__|spec|e2e)/|(?:^|/)test_|[._](?:test|spec)\.", path))
        lines = text.split("\n")

        def note(rule: Rule, number: int) -> None:
            line = lines[number - 1]
            if len(line) > 3000 or _COMMENT.match(line) or _IGNORED.search(line) or (rule.unless and rule.unless.search(line)):
                return
            severity = "low" if test_file and rule.severity in ("critical", "high", "medium") else rule.severity
            evidence = line.strip()[:240]
            if rule.category == "secret":
                evidence = re.sub(r"([:=]\s*[\"']?)\S+", r"\1...", evidence, count=1)
            out.append(Finding(rule.id, rule.title, severity, "low" if test_file else rule.confidence, rule.category, path, number, evidence, rule.fix, rule.reference))

        for rule in rules:
            if rule.whole:
                for match in rule.pattern.finditer(text):
                    note(rule, text.count("\n", 0, match.start()) + 1)
        single = [r for r in rules if not r.whole]
        for number, line in enumerate(lines, 1):
            if len(line) <= 3000:
                for rule in single:
                    if rule.pattern.search(line):
                        note(rule, number)
    if re.search(r"(?:^|/)[^/]*dockerfile[^/]*$", path, re.I) and re.search(r"(?m)^\s*FROM\s", text) and not re.search(r"(?m)^\s*USER\s+\S", text):
        out.append(Finding("docker-root", "Container runs as root", "medium", "medium", "container", path, 1, "The file has no USER line.", "Create a user in the Dockerfile and switch to it with USER.", CWE.format(250)))
    unique = {(f.rule, f.line): f for f in out}
    return sorted(unique.values(), key=lambda f: (f.line, SEVERITIES.index(f.severity)))
