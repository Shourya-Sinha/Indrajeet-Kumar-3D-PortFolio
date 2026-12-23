# Coding Lab and Cybersecurity Lab

## Coding Lab

### Opening a project

Allow its folder in **Settings > Files and commands**, then say "open my project shop-api" or choose it on the page. JARVIS finds out what the project is made of, builds a search index of its code on this computer, and keeps it up to date.

It recognizes

- **Python:** FastAPI, Django, Flask, Celery, SQLAlchemy and others
- **JavaScript and TypeScript:** NestJS, Express, React, Next.js, Vue, Nuxt, Angular, Remix, React Native, Expo, Svelte and others
- **Java and Kotlin:** Spring Boot, Spring Security, Hibernate, Quarkus, Android
- **Others:** Flutter and Dart, C and C++ (CMake, Make), Go, Rust, C#, PHP, Ruby
- **Around it:** SQL and NoSQL databases, Docker, Kubernetes, CI pipelines, Terraform

Projects with several parts, such as a backend and a frontend, are handled part by part.

### How a change is made

1. You ask, for example "find out why the discount test fails and fix it".
2. The agent reads the code and prepares a change with an explanation. Nothing is written yet.
3. You see every changed line and decide.
4. All files of a change are written, or none. If a file was changed in the meantime, nothing is written.
5. The tests run, after you agreed, because they execute the project's code. "Passed" means that the test program ended without an error **and** at least one test ran.
6. **Undo** takes back the whole change.

JARVIS refuses changes that contain a key or that are not valid Python, JSON or TOML.

### Git and reviews

Status, history, differences and line history are read without asking. A commit shows its message and files first, and contains exactly those. Protected files and keys are never committed. **There is no push:** do that yourself, or let JARVIS run the command after you approved it.

"Review my changes", "review the last commit", "review pull request 12" (needs the program `gh`, signed in) or "check this file for slow queries" collect the changed lines and places worth a look, and the model reads them. What such a review says is an opinion, not a test.

## Cybersecurity Lab

Findings come only from scanners and fixed checks, never from what a model believes. A scanner that is missing or failed is named, so that a clean result never means "not checked".

| Check | Works with | Asks |
|---|---|---|
| Code | Built-in rules, Semgrep | no |
| Keys and passwords, also in the Git history | Built-in rules, Gitleaks | no |
| Known flaws in packages | OSV-Scanner, the OSV database, Trivy | no |
| Docker, Kubernetes, pipelines | Built-in rules, Trivy | no |
| Container images | Trivy, which downloads the image | no |
| Files | YARA, Microsoft Defender | no |
| This computer | Windows logs, antivirus, firewall, autostart, services | no |
| Open ports of this computer | Own check, Nmap | no |
| Open ports of another computer | Own check, Nmap | needs a scope, then asks |
| A website: encryption, headers, cookies | A few ordinary requests | no. In your home network it needs a scope. |
| A website, tested actively | Nuclei, ZAP | needs a scope, then asks |

Semgrep and YARA come with the extra `security`. The others are programs of their own: **Scanners** shows how to install each, mostly with winget. JARVIS never installs them by itself.

### Working with findings

Each finding has a severity, a place, evidence and a suggestion. **Let JARVIS check and fix it** makes the agent read the code, judge the finding and prepare a change for you. A finding counts as fixed only when a new scan no longer reports it. False alarms and accepted risks need a note, so that you still know the reason later. **Report** saves everything as a document.

### Active tests

They send unusual requests to a running system. Doing that without permission is a crime in most countries, in India under the Information Technology Act. JARVIS needs all of these:

1. the switch **Allow active tests inside a scope**,
2. a scope: the exact hosts, for a limited time, confirmed by typing the sentence shown there,
3. your approval for each test.

Nuclei runs with settings that avoid overload, and without templates that crash systems or try passwords. Test only what you own or have written permission for.

### What it is not

It is a set of tools for a developer who wants to find problems in his own software. It does not replace a penetration test by a person, and it monitors nothing around the clock. Ghidra and Promptfoo are not built in; you can use them next to JARVIS.
