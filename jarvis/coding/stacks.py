"""What a project is made of, and how to test and build it. Reads manifests; runs nothing."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tomllib
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..security.paths import walk
from ..tools.files import SKIP_DIRS

WINDOWS = sys.platform == "win32"
THEN = "&&"  # between the steps of one command; the next one runs only when the one before succeeded

NODE = {
    "@nestjs/core": "NestJS", "next": "Next.js", "nuxt": "Nuxt", "@remix-run/react": "Remix", "@react-router/dev": "React Router", "@angular/core": "Angular", "expo": "Expo",
    "react-native": "React Native", "vue": "Vue", "react": "React", "express": "Express", "fastify": "Fastify", "svelte": "Svelte", "@sveltejs/kit": "SvelteKit", "astro": "Astro",
    "electron": "Electron", "@tauri-apps/api": "Tauri", "vite": "Vite", "graphql": "GraphQL", "socket.io": "Socket.IO",
}  # fmt: skip
PYTHON = {
    "fastapi": "FastAPI", "django": "Django", "flask": "Flask", "starlette": "Starlette", "djangorestframework": "Django REST", "celery": "Celery", "sqlalchemy": "SQLAlchemy",
    "pandas": "pandas", "torch": "PyTorch", "tensorflow": "TensorFlow", "streamlit": "Streamlit", "scrapy": "Scrapy",
}  # fmt: skip
JVM = {
    "spring-boot": "Spring Boot", "spring-security": "Spring Security", "hibernate": "Hibernate", "quarkus": "Quarkus", "micronaut": "Micronaut", "ktor": "Ktor",
    "com.android": "Android", "org.junit": "JUnit", "lombok": "Lombok",
}  # fmt: skip
STORES = {
    "pg": "PostgreSQL", "postgres": "PostgreSQL", "postgresql": "PostgreSQL", "psycopg": "PostgreSQL", "psycopg2": "PostgreSQL", "psycopg2-binary": "PostgreSQL", "asyncpg": "PostgreSQL",
    "mysql": "MySQL", "mysql2": "MySQL", "pymysql": "MySQL", "mysqlclient": "MySQL", "mysql-connector-j": "MySQL", "mysql-connector-java": "MySQL", "mariadb": "MariaDB",
    "mongoose": "MongoDB", "mongodb": "MongoDB", "pymongo": "MongoDB", "motor": "MongoDB", "spring-boot-starter-data-mongodb": "MongoDB", "redis": "Redis", "ioredis": "Redis", "jedis": "Redis",
    "sqlite3": "SQLite", "better-sqlite3": "SQLite", "sqflite": "SQLite", "@prisma/client": "Prisma", "typeorm": "TypeORM", "sequelize": "Sequelize", "drizzle-orm": "Drizzle", "knex": "Knex",
    "cassandra-driver": "Cassandra", "elasticsearch": "Elasticsearch", "@aws-sdk/client-dynamodb": "DynamoDB", "neo4j": "Neo4j", "firebase": "Firebase", "cloud_firestore": "Firestore", "h2": "H2",
}  # fmt: skip


@dataclass(slots=True)
class Unit:
    """One part of a project that is built and tested on its own."""

    folder: str  # "" for the project folder itself
    language: str
    manager: str
    frameworks: list[str] = field(default_factory=list)
    stores: list[str] = field(default_factory=list)
    test: list[str] = field(default_factory=list)  # [] when there is no known test command
    parser: str = ""
    build: list[str] = field(default_factory=list)
    lint: list[str] = field(default_factory=list)
    manifest: str = ""


def _read(path: Path, limit: int = 400_000) -> str:
    try:
        return path.read_bytes()[:limit].decode("utf-8", "replace")
    except OSError:
        return ""


def _json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(_read(path) or "{}")
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(_read(path))
    except tomllib.TOMLDecodeError:
        return {}


def _known(table: dict[str, str], names: set[str]) -> list[str]:
    return list(dict.fromkeys(label for name, label in table.items() if name in names))


# -- one function per ecosystem -------------------------------------------------------------------


def node_unit(folder: Path, name: str) -> Unit:
    data = _json(folder / "package.json")
    deps = {*data.get("dependencies", {}), *data.get("devDependencies", {})}
    manager = next((m for f, m in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lockb", "bun"), ("bun.lock", "bun")) if (folder / f).exists()), "npm")
    scripts = data.get("scripts") or {}
    unit = Unit(name, "TypeScript" if "typescript" in deps or (folder / "tsconfig.json").exists() else "JavaScript", manager, _known(NODE, deps), _known(STORES, deps), manifest="package.json")
    script = scripts.get("test", "")
    if script and "no test specified" not in script:
        unit.test = [manager, "test"]
        if re.search(r"\bvitest\b(?!.*\brun\b)", script):
            unit.test = [manager, "test", "--", "--run"] if manager == "npm" else [manager, "test", "--run"]
        elif re.search(r"\bng test\b", script):
            unit.test = [manager, "test", "--", "--watch=false", "--browsers=ChromeHeadless"]
        unit.parser = "node"
    if "build" in scripts:
        unit.build = [manager, "run", "build"]
    if "lint" in scripts:
        unit.lint = [manager, "run", "lint"]
    return unit


def python_of(folder: Path) -> list[str]:
    """The interpreter that has the project's packages."""
    for base in (folder, folder.parent):
        for name in (".venv", "venv", "env"):
            exe = base / name / ("Scripts/python.exe" if WINDOWS else "bin/python")
            if exe.is_file():
                return [str(exe)]
    for lock, tool in (("uv.lock", "uv"), ("poetry.lock", "poetry"), ("pdm.lock", "pdm")):
        if (folder / lock).exists() and shutil.which(tool):
            return [tool, "run", "python"]
    return [next((exe for n in ("python", "python3", "py") if (exe := shutil.which(n))), sys.executable)]


def python_unit(folder: Path, name: str) -> Unit:
    text = "\n".join(_read(folder / f) for f in ("requirements.txt", "requirements-dev.txt", "requirements_dev.txt", "Pipfile", "setup.py", "setup.cfg", "environment.yml"))
    project = _toml(folder / "pyproject.toml")
    listed = [*project.get("project", {}).get("dependencies", []), *(d for group in project.get("project", {}).get("optional-dependencies", {}).values() for d in group), *(d for group in project.get("dependency-groups", {}).values() for d in group if isinstance(d, str))]
    poetry = project.get("tool", {}).get("poetry", {})
    names = {m.lower() for m in re.findall(r"^[ \t\"']*([A-Za-z][\w.-]*)", text + "\n" + "\n".join(listed), re.M)} | {n.lower() for n in poetry.get("dependencies", {})} | {n.lower() for g in poetry.get("group", {}).values() for n in g.get("dependencies", {})}
    manager = next((m for f, m in (("uv.lock", "uv"), ("poetry.lock", "poetry"), ("Pipfile", "pipenv"), ("pdm.lock", "pdm")) if (folder / f).exists()), "pip")
    unit = Unit(name, "Python", manager, _known(PYTHON, names), _known(STORES, names), manifest=next((f for f in ("pyproject.toml", "requirements.txt", "setup.py", "Pipfile", "manage.py") if (folder / f).exists()), ""))
    python = python_of(folder)
    uses_pytest = "pytest" in names or "pytest" in project.get("tool", {}) or any((folder / f).exists() for f in ("pytest.ini", "conftest.py", "tests/conftest.py", "test/conftest.py")) or "[tool:pytest]" in text
    has_tests = any(True for _ in _test_files(folder, r"(?:test_.*|.*_test|tests)\.py$"))
    if (folder / "manage.py").exists():
        unit.frameworks = list(dict.fromkeys(["Django", *unit.frameworks]))
        if not uses_pytest:
            unit.test, unit.parser = [*python, "manage.py", "test", "--noinput"], "unittest"
    if uses_pytest:
        unit.test, unit.parser = [*python, "-m", "pytest", "-q", "-rf", "--no-header", "-p", "no:cacheprovider"], "pytest"
    elif not unit.test and has_tests:
        unit.test, unit.parser = [*python, "-m", "unittest", "discover", "-v"], "unittest"
    if "ruff" in names or "ruff" in project.get("tool", {}):
        unit.lint = [*python, "-m", "ruff", "check", "."]
    return unit


def _test_files(folder: Path, pattern: str) -> Iterator[Path]:
    seen = 0
    for base, dirs, files in walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            seen += 1
            if re.match(pattern, name, re.I):
                yield Path(base) / name
        if seen > 20_000:
            return


def maven_unit(folder: Path, name: str) -> Unit:
    text = _read(folder / "pom.xml")
    names = set(re.findall(r"<artifactId>\s*([\w.-]+)", text))
    mvn = _wrapper(folder, "mvnw", "mvn")
    kotlin = "kotlin-maven-plugin" in names
    return Unit(name, "Kotlin" if kotlin else "Java", "maven", [v for k, v in JVM.items() if k in text], _known(STORES, names), [mvn, "-B", "test"], "maven", [mvn, "-B", "-DskipTests", "package"], manifest="pom.xml")


def gradle_unit(folder: Path, name: str) -> Unit:
    file = "build.gradle.kts" if (folder / "build.gradle.kts").exists() else "build.gradle"
    text = _read(folder / file) + _read(folder / "gradle" / "libs.versions.toml")
    names = set(re.findall(r"[\"':]([\w.-]+)[\"':]", text))
    gradle = _wrapper(folder, "gradlew", "gradle")
    language = "Kotlin" if "kotlin" in text and not (folder / "src/main/java").exists() else "Java"
    return Unit(name, language, "gradle", [v for k, v in JVM.items() if k in text], _known(STORES, names), [gradle, "test", "--console=plain"], "gradle", [gradle, "assemble", "--console=plain"], manifest=file)


def _wrapper(folder: Path, wrapper: str, tool: str) -> str:
    for base in (folder, folder.parent):
        local = base / (f"{wrapper}.cmd" if WINDOWS and wrapper == "mvnw" else f"{wrapper}.bat" if WINDOWS else wrapper)
        if local.is_file():
            return str(local)
    return tool


def dart_unit(folder: Path, name: str) -> Unit:
    text = _read(folder / "pubspec.yaml")
    names = set(re.findall(r"^  ([a-z_][\w]*):", text, re.M))
    flutter = "sdk: flutter" in text or "flutter" in names
    tool = "flutter" if flutter else "dart"
    has_tests = (folder / "test").is_dir()
    return Unit(name, "Dart", tool, ["Flutter"] if flutter else [], _known(STORES, names), [tool, "test", "--reporter", "expanded"] if has_tests else [], "dart", ["flutter", "build", "apk"] if flutter else [], [tool, "analyze"], "pubspec.yaml")


def go_unit(folder: Path, name: str) -> Unit:
    text = _read(folder / "go.mod")
    known = {"gin-gonic/gin": "Gin", "labstack/echo": "Echo", "gofiber/fiber": "Fiber"}
    return Unit(name, "Go", "go", [v for k, v in known.items() if k in text], [v for k, v in (("lib/pq", "PostgreSQL"), ("jackc/pgx", "PostgreSQL"), ("mongo-driver", "MongoDB"), ("go-redis", "Redis")) if k in text], ["go", "test", "-v", "./..."], "go", ["go", "build", "./..."], ["go", "vet", "./..."], "go.mod")


def rust_unit(folder: Path, name: str) -> Unit:
    names = set(_toml(folder / "Cargo.toml").get("dependencies", {}))
    known = {"actix-web": "Actix", "axum": "Axum", "rocket": "Rocket", "tauri": "Tauri"}
    return Unit(name, "Rust", "cargo", _known(known, names), _known(STORES, names), ["cargo", "test"], "cargo", ["cargo", "build"], ["cargo", "clippy"], "Cargo.toml")


def dotnet_unit(folder: Path, name: str, manifest: str) -> Unit:
    text = "\n".join(_read(p) for p in [*folder.glob("*.csproj"), *folder.glob("*/*.csproj")][:20])
    return Unit(name, "C#", "dotnet", ["ASP.NET Core"] if "Microsoft.NET.Sdk.Web" in text else [], [v for k, v in (("Npgsql", "PostgreSQL"), ("SqlClient", "SQL Server"), ("MongoDB", "MongoDB")) if k in text], ["dotnet", "test", "--nologo"] if "Test.Sdk" in text else [], "dotnet", ["dotnet", "build", "--nologo"], manifest=manifest)


def c_unit(folder: Path, name: str) -> Unit:
    cmake, make = folder / "CMakeLists.txt", folder / "Makefile"
    text = _read(cmake)
    cpp = bool(re.search(r"\bCXX\b", text)) or any(folder.glob("**/*.cpp")) if cmake.exists() else any(folder.glob("*.cpp")) or any(folder.glob("src/*.cpp"))
    unit = Unit(name, "C++" if cpp else "C", "cmake" if cmake.exists() else "make", manifest=cmake.name if cmake.exists() else make.name)
    if cmake.exists():
        unit.build = ["cmake", "-S", ".", "-B", "build", THEN, "cmake", "--build", "build", "--config", "Debug", "--verbose"]
        if "enable_testing" in text or "add_test" in text or "include(CTest)" in text:
            # ctest does not build. Alone it would test the program from before the change.
            unit.test, unit.parser = [*unit.build, THEN, "ctest", "--test-dir", "build", "-C", "Debug", "--output-on-failure"], "ctest"
    else:
        targets = set(re.findall(r"^([\w-]+)\s*:", _read(make), re.M))
        unit.build = ["make"]
        if goal := next((t for t in ("test", "check") if t in targets), ""):
            unit.test, unit.parser = ["make", goal], "exit"
    return unit


def php_unit(folder: Path, name: str) -> Unit:
    data = _json(folder / "composer.json")
    names = {*data.get("require", {}), *data.get("require-dev", {})}
    test = ["php", "vendor/bin/phpunit"] if "phpunit/phpunit" in names else []
    return Unit(name, "PHP", "composer", _known({"laravel/framework": "Laravel", "symfony/framework-bundle": "Symfony"}, names), [], test, "phpunit", manifest="composer.json")


def ruby_unit(folder: Path, name: str, rake: bool) -> Unit:
    return Unit(name, "Ruby", "bundler", [], [], ["bundle", "exec", "rake", "test"] if rake else [], "", [], [], "Gemfile" if (folder / "Gemfile").exists() else "Rakefile")


def _units_in(folder: Path, name: str, files: set[str]) -> list[Unit]:
    out: list[Unit] = []
    if "package.json" in files:
        out.append(node_unit(folder, name))
    if files & {"pyproject.toml", "requirements.txt", "setup.py", "Pipfile", "manage.py"}:
        out.append(python_unit(folder, name))
    if "pom.xml" in files:
        out.append(maven_unit(folder, name))
    elif files & {"build.gradle", "build.gradle.kts"}:
        out.append(gradle_unit(folder, name))
    if "pubspec.yaml" in files:
        out.append(dart_unit(folder, name))
    if "go.mod" in files:
        out.append(go_unit(folder, name))
    if "Cargo.toml" in files:
        out.append(rust_unit(folder, name))
    if manifest := next((f for f in sorted(files) if f.endswith((".sln", ".slnx"))), next((f for f in sorted(files) if f.endswith(".csproj")), "")):
        out.append(dotnet_unit(folder, name, manifest))
    if "composer.json" in files:
        out.append(php_unit(folder, name))
    if files & {"Gemfile", "Rakefile"}:
        out.append(ruby_unit(folder, name, "Rakefile" in files))
    if not out and files & {"CMakeLists.txt", "Makefile"}:
        out.append(c_unit(folder, name))
    return out


def detect(root: Path) -> dict[str, Any]:
    """The units of a project and what surrounds them. Looks three folders deep."""
    units: list[Unit] = []
    extras: dict[str, list[str]] = {"containers": [], "pipelines": [], "kubernetes": [], "infrastructure": [], "sql": []}
    for base, dirs, names in walk(root):
        relative = Path(base).relative_to(root)
        depth = len(relative.parts)
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS and (not d.startswith(".") or d == ".github")) if depth < 3 else []
        name = "" if depth == 0 else relative.as_posix()
        files = set(names)
        inside = [u for u in units if u.folder == "" or name.startswith(u.folder + "/")]
        for unit in _units_in(Path(base), name, files):
            # Modules of a Maven, Gradle, Cargo, CMake or .NET build are tested from the top.
            if unit.manager in ("maven", "gradle", "cargo", "cmake", "make", "dotnet") and any(u.manager == unit.manager for u in inside):
                parent = next(u for u in inside if u.manager == unit.manager)
                parent.frameworks = list(dict.fromkeys([*parent.frameworks, *unit.frameworks]))
                parent.stores = list(dict.fromkeys([*parent.stores, *unit.stores]))
                continue
            if name.startswith((".github", "android", "ios")) and inside:
                continue  # generated parts of mobile apps
            units.append(unit)
        for file in sorted(files):
            path, low = (relative / file).as_posix(), file.lower()
            if low.startswith("dockerfile") or low.endswith(".dockerfile") or re.match(r"(?:docker-)?compose.*\.ya?ml$", low):
                extras["containers"].append(path)
            elif path.startswith(".github/workflows/") or low in (".gitlab-ci.yml", "jenkinsfile", "azure-pipelines.yml", "bitbucket-pipelines.yml"):
                extras["pipelines"].append(path)
            elif low == "chart.yaml":
                extras["kubernetes"].append(path)
            elif low.endswith((".yaml", ".yml")) and depth and re.search(r"^apiVersion:", head := _read(Path(base) / file, 4000), re.M) and re.search(r"^kind:", head, re.M):
                extras["kubernetes"].append(path)
            elif low.endswith((".tf", ".bicep")):
                extras["infrastructure"].append(path)
            elif low.endswith(".sql"):
                extras["sql"].append(path)
        if len(units) >= 30:
            break
    return {
        "units": [asdict(u) for u in units],
        "stack": list(dict.fromkeys(x for u in units for x in (u.language, *u.frameworks, *u.stores))),
        "extras": {k: v[:20] for k, v in extras.items() if v},
    }
