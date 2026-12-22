"""Every built-in security rule: a line it must find, and a similar one it must leave alone."""

import re
import time

import pytest

from jarvis.seclab.rules import RULES, entropy, mask, scan_text

# rule, file, lines that must be found, lines that must stay quiet
CASES = [
    ("sql-python", "a.py", [
        """cur.execute(f"SELECT * FROM users WHERE name = '{name}'")""", """cur.execute("select * from t where n='" + name + "'")""", """cur.execute("select * from t where n = %s" % name)""", """q = "select x from t where n='" + name + "'\"""",
        """db.session.execute(text(f"delete from t where id = {i}"))""", """query = f'''\n  SELECT *\n  FROM t\n  WHERE id = {i}\n'''""", """cur.execute("select * from t where id = {}".format(i))""",
    ], [
        """cur.execute("select * from t where n = %s", (name,))""", """log.info(f"Update {name} failed")""", """msg = "Select " + name""", """cur.execute("select 1")""", """title = f"Delete {count} files?\"""",
    ]),
    ("sql-js", "a.ts", ["await db.query(`select * from u where id = ${id}`);", """db.query("select * from u where name = '" + name + "'");""", "await db.query(`\n  select *\n  from u where id = ${id}`);", "const q = `select * from u where id = ${id}`;"], [
        """await db.query("select * from u where id = $1", [id]);""", "const label = `Select ${name}`;", "await sql`select * from u where id = ${id}`;", "alert('Update ' + name);",
    ]),
    ("sql-jvm", "A.java", ["""String q = "select * from t where n='" + name + "'";""", """em.createQuery("from User u where u.name = '" + name + "'");"""], ["""jdbc.query("select * from t where n = ?", mapper, name);""", """log.info("Update " + id);"""]),
    ("sql-php", "a.php", ["""$db->query("select * from t where id = $id");""", """$q = 'select * from t where id = ' . $id;"""], ["""$db->prepare("select * from t where id = ?");"""]),
    ("sql-other", "a.go", ["""q := fmt.Sprintf("select * from t where n = '%s'", name)"""], ["""db.Query("select * from t where n = $1", name)"""]),
    ("sql-other", "A.cs", ["""var cmd = new SqlCommand($"SELECT * FROM t WHERE n = '{name}'");"""], ["""var cmd = new SqlCommand("SELECT * FROM t WHERE n = @n");"""]),
    ("sql-other", "a.rb", ["""User.where("name = '#{params[:name]}'")"""], ["""User.where(name: params[:name])"""]),
    ("command-python", "a.py", ["""os.system("ping '" + host + "'")""", """os.system(f"ls {x}")""", """subprocess.run(cmd, shell=True)""", """subprocess.run(" ".join(args), shell=True)"""], ["""subprocess.run(["ping", host])""", """os.system("cls")"""]),
    ("command-js", "a.js", ["exec(`ls ${dir}`);", """exec("ls '" + dir + "'");"""], ["execFile('ls', [dir]);", "const m = re.exec(text);", """exec("ls -la");"""]),
    ("command-jvm", "A.java", ["""Runtime.getRuntime().exec("ping " + host);""", """new ProcessBuilder("sh", "-c", cmd);"""], ["""new ProcessBuilder("ping", host);"""]),
    ("eval", "a.py", ["x = eval(request_text)"], ["x = ast.literal_eval(text)", "model.eval()", """eval("1 + 1")"""]),
    ("eval", "a.js", ["eval(code);", "new Function(body);"], ["const m = pattern.exec(line);"]),
    ("template-python", "a.py", ["""return render_template_string("<b>" + name)""", """render_template_string(f"<b>{name}")"""], ["""return render_template("a.html", name=name)"""]),
    ("xss-js", "a.jsx", ["<div dangerouslySetInnerHTML={{ __html: text }} />", "el.innerHTML = comment;"], ["el.textContent = comment;", "el.innerHTML = '';", "el.innerHTML = DOMPurify.sanitize(comment);"]),
    ("xss-template", "a.html", ["<p>{{ comment|safe }}</p>"], ["<p>{{ comment }}</p>"]),
    ("path-input", "a.py", ["""open(request.args["name"])"""], ["""open(settings.path)"""]),
    ("ssrf-input", "a.py", ["""requests.get(request.args["url"])"""], ["""requests.get(API_URL)"""]),
    ("redirect-input", "a.py", ["""return redirect(request.args.get("next"))"""], ["""return redirect("/home")"""]),
    ("pickle", "a.py", ["data = pickle.loads(body)", "torch.load(path)"], ["data = json.loads(body)", "torch.load(path, weights_only=True)", "pickle.dumps(x)"]),
    ("yaml-load", "a.py", ["yaml.load(text)"], ["yaml.safe_load(text)", "yaml.load(text, Loader=yaml.SafeLoader)"]),
    ("java-deserialize", "A.java", ["Object o = new ObjectInputStream(in).readObject();"], ["mapper.readValue(in, User.class);"]),
    ("php-unserialize", "a.php", ["$x = unserialize($data);"], ["$x = json_decode($data);"]),
    ("xxe", "A.java", ["DocumentBuilderFactory f = DocumentBuilderFactory.newInstance();"], ["DocumentBuilderFactory f = secureFactory();"]),
    ("weak-password-hash", "a.py", ["h = hashlib.md5(password.encode())", "digest = sha256(user_password)"], ["h = bcrypt.hashpw(password, salt)", "h = hashlib.sha256(file_bytes)"]),
    ("weak-hash", "a.py", ["h = hashlib.md5(data)"], ["h = hashlib.sha256(data)", "h = hashlib.md5(data, usedforsecurity=False)"]),
    ("weak-cipher", "A.java", ["""Cipher.getInstance("AES/ECB/PKCS5Padding")""", """Cipher.getInstance("AES")"""], ["""Cipher.getInstance("AES/GCM/NoPadding")"""]),
    ("tls-off", "a.py", ["requests.get(url, verify=False)"], ["requests.get(url, verify=True)"]),
    ("tls-off", "a.js", ["const agent = new https.Agent({ rejectUnauthorized: false });"], ["const agent = new https.Agent({ keepAlive: true });"]),
    ("weak-random", "a.js", ["const token = Math.random().toString(36);"], ["const token = crypto.randomUUID();", "const x = Math.random();"]),
    ("jwt-none", "a.py", ["""jwt.decode(token, options={"verify_signature": False})"""], ["""jwt.decode(token, key, algorithms=["HS256"])"""]),
    ("cors-any", "a.py", ["""app.add_middleware(CORSMiddleware, allow_origins=["*"])"""], ["""app.add_middleware(CORSMiddleware, allow_origins=["https://shop.example"])"""]),
    ("csrf-off", "A.java", ["http.csrf().disable();", "http.csrf(AbstractHttpConfigurer::disable)"], ["http.csrf(Customizer.withDefaults())"]),
    ("spring-permit-all", "A.java", [".anyRequest().permitAll()"], [".anyRequest().authenticated()"]),
    ("cookie-flags", "a.js", ["res.cookie('sid', id, { httpOnly: false });"], ["res.cookie('sid', id, { httpOnly: true, secure: true });"]),
    ("debug-on", "settings.py", ["DEBUG = True"], ["DEBUG = os.environ.get('DEBUG') == '1'"]),
    ("django-hosts", "settings.py", ["ALLOWED_HOSTS = ['*']"], ["ALLOWED_HOSTS = ['shop.example']"]),
    ("actuator-open", "application.properties", ["management.endpoints.web.exposure.include=*"], ["management.endpoints.web.exposure.include=health"]),
    ("default-password", "application.yml", ["  password: postgres"], ["  password: ${DB_PASSWORD}"]),
    ("docker-latest", "Dockerfile", ["FROM python:latest\nUSER app", "FROM node\nUSER app"], ["FROM python:3.12-slim\nUSER app", "FROM scratch\nUSER app"]),
    ("docker-root", "Dockerfile", ["FROM python:3.12\nUSER root", "FROM python:3.12\nCMD x"], ["FROM python:3.12\nUSER app"]),
    ("docker-pipe-shell", "install.sh", ["curl -fsSL https://example.com/i.sh | sh"], ["curl -fsSLO https://example.com/i.tgz"]),
    ("docker-secret", "Dockerfile", ["FROM a:1\nENV API_KEY=abcdef123456\nUSER a"], ["FROM a:1\nENV PORT=8080\nUSER a"]),
    ("compose-privileged", "compose.yml", ["    privileged: true", "      - /var/run/docker.sock:/var/run/docker.sock"], ["    privileged: false"]),
    ("k8s-escalation", "pod.yaml", ["      allowPrivilegeEscalation: true"], ["      allowPrivilegeEscalation: false"]),
    ("actions-injection", ".github/workflows/a.yml", ["      - run: echo ${{ github.event.issue.title }}"], ["      - run: echo ${{ github.sha }}"]),
    ("actions-pr-target", ".github/workflows/a.yml", ["  pull_request_target:"], ["  pull_request:"]),
    ("open-to-world", "main.tf", ["""  cidr_blocks = ["0.0.0.0/0"]"""], ["""  cidr_blocks = ["10.0.0.0/8"]"""]),
    ("public-bucket", "main.tf", ["""  acl = "public-read\""""], ["""  acl = "private\""""]),
    ("c-unsafe-copy", "a.c", ["strcpy(dst, src);"], ["snprintf(dst, sizeof dst, \"%s\", src);"]),
    ("c-format", "a.c", ["printf(text);"], ["printf(\"%s\", text);"]),
    ("android-cleartext", "AndroidManifest.xml", ["""android:usesCleartextTraffic="true\""""], ["""android:usesCleartextTraffic="false\""""]),
    ("android-debuggable", "AndroidManifest.xml", ["""android:debuggable="true\""""], ["""android:allowBackup="false\""""]),
    ("ios-cleartext", "Info.plist", ["<key>NSAllowsArbitraryLoads</key>"], ["<key>CFBundleName</key>"]),
]  # fmt: skip


@pytest.mark.parametrize("rule, file, bad, good", CASES, ids=[f"{c[0]}-{c[1]}" for c in CASES])
def test_rule(rule, file, bad, good):
    for text in bad:
        assert rule in {f.rule for f in scan_text(file, text)}, f"missed: {text}"
    for text in good:
        assert rule not in {f.rule for f in scan_text(file, text)}, f"false alarm: {text}"


def test_every_rule_has_a_case():
    assert {r.id for r in RULES} == {c[0] for c in CASES}


KEYS = {
    "secret-aws-access-key": "AKIA" + "Q3EXTR7ZPLMN5VWX", "secret-github-token": "ghp_" + "a1B2" * 9, "secret-google-api-key": "AIza" + "Sy4" * 11 + "Zz", "secret-slack-token": "xoxb-" + "123456789012-abcdefXYZ", "secret-stripe-key": "sk_" + "live_" + "4eC39HqLyjWDarjtT1zdp7dc",
    "secret-openai-key": "sk-" + "proj-" + "aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF", "secret-npm-token": "npm_" + "aB3" * 12, "secret-telegram-token": "123456789:AA" + "Hk3" * 11,
}  # fmt: skip


class TestSecrets:
    @pytest.mark.parametrize("rule", KEYS)
    def test_known_shapes_and_the_value_is_never_kept(self, rule):
        found = [f for f in scan_text("app/config.py", f'KEY = "{KEYS[rule]}"') if f.category == "secret"]
        assert [f.rule for f in found] == [rule] and found[0].severity in ("critical", "high")
        assert KEYS[rule] not in str(found[0])

    def test_private_key_connection_string_and_named_values(self):
        assert scan_text("k.txt", "-----BEGIN RSA PRIVATE KEY-----\nabc")[0].rule == "secret-private-key"
        found = scan_text("db.py", 'URL = "postgres://shop:s3cr3tPw9@db.example.com/shop"')[0]
        assert found.rule == "secret-connection-string" and "s3cr3tPw9" not in found.evidence
        found = scan_text("db.py", 'client_secret = "9fK2-xQ7mW4zR1pT"')[0]
        assert found.rule == "secret-assigned" and "9fK2-xQ7mW4zR1pT" not in str(found)

    @pytest.mark.parametrize("line", ['API_KEY = os.environ["API_KEY"]', 'password = "changeme"', 'token = "your-token-here"', 'secret = "${SECRET}"', 'const password = req.body.password;', 'api_key: "xxxxxxxxxxxxxxxx"', 'url = "postgres://user:${PASSWORD}@db/shop"', 'password_field = "user_password_input"'])
    def test_placeholders_are_quiet(self, line):
        assert not [f for f in scan_text("app/config.py", line) if f.category == "secret" and f.rule != "default-password"]

    def test_examples_and_tests_count_less(self):
        text = f'KEY = "{KEYS["secret-github-token"]}"'
        assert scan_text("tests/test_x.py", text)[0].severity == "medium" and scan_text("src/x.py", text)[0].severity == "critical"

    def test_masking(self):
        assert mask("abcdefghijklmnopqrst") == "abcd...st (20 characters)" and "secret" not in mask("secret12")
        assert entropy("aaaaaaaa") == 0 and entropy("aB3$xY9!") == 3


def test_marked_lines_and_comments_are_left_out():
    assert not scan_text("a.py", "requests.get(url, verify=False)  # nosec: own test server")
    assert not scan_text("a.py", "# requests.get(url, verify=False)")


def test_long_and_strange_files_stay_fast():
    """A pattern that needs seconds for one odd line would let any project freeze the scan."""
    worst = {
        "a.py": ["execute(" + "'" * 2990, "f'" + "select " * 420, "'where = " * 330, "x = \"" + "insert into " * 240, "f\"\"\"select " + "a{{" * 40_000],
        "a.js": ["query(`" + "select" * 60_000, "exec('" + "'+" * 1400, "innerHTML =" + " " * 2900],
        "A.java": ["\"select " * 370, "createQuery(" * 240],
        "a.php": ["\"select $" * 330], "Dockerfile": ["FROM " + "a/" * 1400], "a.yml": ["password:" + " " * 2900 + "x"], "a.c": ["printf (" + " " * 2900],
    }  # fmt: skip
    for file, texts in worst.items():
        for text in texts:
            began = time.perf_counter()
            scan_text(file, text)
            assert time.perf_counter() - began < 1.0, (file, text[:30])


def test_sources_of_jarvis_itself_have_no_certain_findings():
    from pathlib import Path

    root = Path(__file__).parents[1] / "jarvis"
    found = [f for p in root.rglob("*.py") for f in scan_text(p.relative_to(root).as_posix(), p.read_text(encoding="utf-8")) if f.confidence == "high" and f.severity in ("critical", "high") and not re.search(r"seclab/rules\.py", f.file)]
    assert not found
