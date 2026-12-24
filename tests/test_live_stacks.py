"""Small projects of every kind with their real tools: a test fails, JARVIS changes the code, and it passes.

What a tool prints changes from version to version, so nothing but the tool itself can show that JARVIS reads it right.
JARVIS_LIVE_STACKS=some tries the tools that are there; with JARVIS_LIVE_STACKS=1 a missing one is a failure.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

from jarvis.security.permissions import Requester

OWNER = Requester("owner", "ui")
ALL = os.environ.get("JARVIS_LIVE_STACKS") == "1"
WINDOWS = sys.platform == "win32"


def _dotnet() -> str:
    exe = shutil.which("dotnet")
    return f"net{subprocess.run([exe, '--version'], capture_output=True, text=True, check=False).stdout.split('.')[0].strip()}.0" if exe else "net9.0"


def _js(name, script, needs, test):
    return {
        "tools": ["node", "npm"], "prepare": [["npm", "install", "--no-audit", "--no-fund", "--save-dev", *needs]],
        "files": {"package.json": json.dumps({"name": name, "version": "1.0.0", "scripts": {"test": script, "build": "node -e \"console.log('built')\"", "lint": "node --check sum.js"}}), "sum.js": "exports.sum = (a, b) => a - b;\n", "sum.test.js": test},
        "fix": ("sum.js", "a - b", "a + b"), "language": "JavaScript", "failing": "adds",
    }  # fmt: skip


JUNIT = "import org.junit.jupiter.api.Test;\nimport static org.junit.jupiter.api.Assertions.assertEquals;\n\nclass CalcTest {\n    @Test void adds() { assertEquals(5, Calc.add(2, 3)); }\n    @Test void zero() { assertEquals(4, Calc.add(4, 0)); }\n}\n"
CALC_JAVA = "public class Calc {\n    static int add(int a, int b) { return a - b; }\n}\n"
STACKS = {
    "go": {
        "tools": ["go"], "language": "Go", "fix": ("calc.go", "a - b", "a + b"), "failing": "TestAdd",
        "files": {
            "go.mod": "module example.com/calc\n\ngo 1.21\n", "calc.go": "package calc\n\nfunc Add(a, b int) int { return a - b }\n",
            "calc_test.go": 'package calc\n\nimport "testing"\n\nfunc TestAdd(t *testing.T) {\n\tif got := Add(2, 3); got != 5 {\n\t\tt.Fatalf("got %d", got)\n\t}\n}\n\nfunc TestZero(t *testing.T) {\n\tif Add(4, 0) != 4 {\n\t\tt.Fatal("zero")\n\t}\n}\n',
        },
    },
    "rust": {
        "tools": ["cargo"], "language": "Rust", "fix": ("src/lib.rs", "a - b", "a + b"), "failing": "adds",
        "files": {
            "Cargo.toml": '[package]\nname = "calc"\nversion = "0.1.0"\nedition = "2021"\n',
            "src/lib.rs": "pub fn add(a: i32, b: i32) -> i32 {\n    a - b\n}\n\n#[cfg(test)]\nmod tests {\n    use super::add;\n\n    #[test]\n    fn adds() {\n        assert_eq!(add(2, 3), 5);\n    }\n\n    #[test]\n    fn zero() {\n        assert_eq!(add(4, 0), 4);\n    }\n}\n",
        },
    },
    "cmake": {
        "tools": ["cmake", "ctest"], "language": "C++", "fix": ("adds.cpp", "add(2, -3)); return add(2, -3)", "add(2, 3)); return add(2, 3)"), "failing": "adds",
        "files": {
            "CMakeLists.txt": "cmake_minimum_required(VERSION 3.20)\nproject(calc CXX)\nenable_testing()\nadd_executable(adds adds.cpp)\nadd_executable(zero zero.cpp)\nadd_test(NAME adds COMMAND adds)\nadd_test(NAME zero COMMAND zero)\n",
            "calc.hpp": "inline int add(int a, int b) { return a + b; }\n", "adds.cpp": '#include "calc.hpp"\n#include <stdio.h>\nint main() { printf("%d\\n", add(2, -3)); return add(2, -3) == 5 ? 0 : 1; }\n', "zero.cpp": '#include "calc.hpp"\nint main() { return add(4, 0) == 4 ? 0 : 1; }\n',
        },
    },
    "make": {
        "tools": ["make", "gcc"], "language": "C", "fix": ("calc.h", "a - b", "a + b"), "failing": "", "counts": False,
        "files": {"Makefile": "calc_test: calc_test.c calc.h\n\tgcc -o calc_test calc_test.c\n\ntest: calc_test\n\t./calc_test\n", "calc.h": "static int add(int a, int b) { return a - b; }\n", "calc_test.c": '#include "calc.h"\nint main(void) { return add(2, 3) == 5 ? 0 : 1; }\n'},
    },
    "maven": {
        "tools": ["mvn"], "language": "Java", "fix": ("src/main/java/Calc.java", "a - b", "a + b"), "failing": "adds",
        "files": {
            "pom.xml": '<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion><groupId>example</groupId><artifactId>calc</artifactId><version>1</version>'
            "<properties><maven.compiler.release>17</maven.compiler.release><project.build.sourceEncoding>UTF-8</project.build.sourceEncoding></properties>"
            "<dependencies><dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId><version>5.11.4</version><scope>test</scope></dependency></dependencies>"
            "<build><plugins><plugin><groupId>org.apache.maven.plugins</groupId><artifactId>maven-surefire-plugin</artifactId><version>3.5.2</version></plugin></plugins></build></project>",
            "src/main/java/Calc.java": CALC_JAVA, "src/test/java/CalcTest.java": JUNIT,
        },
    },
    "gradle": {
        "tools": ["gradle"], "language": "Java", "fix": ("src/main/java/Calc.java", "a - b", "a + b"), "failing": "adds",
        "files": {
            "settings.gradle": "rootProject.name = 'calc'\n",
            "build.gradle": "plugins { id 'java' }\nrepositories { mavenCentral() }\ndependencies {\n    testImplementation 'org.junit.jupiter:junit-jupiter:5.11.4'\n    testRuntimeOnly 'org.junit.platform:junit-platform-launcher'\n}\ntest { useJUnitPlatform() }\n",
            "src/main/java/Calc.java": CALC_JAVA, "src/test/java/CalcTest.java": JUNIT,
        },
    },
    "spring": {
        "tools": ["mvn"], "language": "Java", "stack": "Spring Boot", "fix": ("src/main/java/shop/PriceController.java", "price + count", "price * count"), "failing": "total",
        "files": {
            "pom.xml": '<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion><parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId><version>3.5.0</version><relativePath/></parent>'
            "<groupId>shop</groupId><artifactId>shop</artifactId><version>1</version><properties><java.version>17</java.version></properties>"
            "<dependencies><dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-web</artifactId></dependency>"
            "<dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-test</artifactId><scope>test</scope></dependency></dependencies></project>",
            "src/main/java/shop/Shop.java": "package shop;\n\nimport org.springframework.boot.SpringApplication;\nimport org.springframework.boot.autoconfigure.SpringBootApplication;\n\n@SpringBootApplication\npublic class Shop {\n    public static void main(String[] args) { SpringApplication.run(Shop.class, args); }\n}\n",
            "src/main/java/shop/PriceController.java": 'package shop;\n\nimport org.springframework.web.bind.annotation.*;\n\n@RestController\nclass PriceController {\n    @GetMapping("/total")\n    int total(@RequestParam("price") int price, @RequestParam("count") int count) { return price + count; }\n}\n',
            "src/test/java/shop/PriceTest.java": "package shop;\n\nimport org.junit.jupiter.api.Test;\nimport org.springframework.beans.factory.annotation.Autowired;\nimport org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;\nimport org.springframework.boot.test.context.SpringBootTest;\nimport org.springframework.test.web.servlet.MockMvc;\n\n"
            'import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;\nimport static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;\n\n@SpringBootTest\n@AutoConfigureMockMvc\nclass PriceTest {\n    @Autowired MockMvc web;\n\n    @Test void total() throws Exception { web.perform(get("/total?price=10&count=3")).andExpect(content().string("30")); }\n    @Test void two() throws Exception { web.perform(get("/total?price=2&count=2")).andExpect(content().string("4")); }\n}\n',
        },
    },
    "dotnet": {
        "tools": ["dotnet"], "language": "C#", "fix": ("Calc.cs", "a - b", "a + b"), "failing": "Adds",
        "files": {
            "calc.csproj": '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>' + "{dotnet}" + "</TargetFramework><ImplicitUsings>enable</ImplicitUsings></PropertyGroup><ItemGroup>"
            '<PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.11.1" /><PackageReference Include="xunit" Version="2.9.2" /><PackageReference Include="xunit.runner.visualstudio" Version="2.8.2" /></ItemGroup></Project>',
            "Calc.cs": "public static class Calc { public static int Add(int a, int b) => a - b; }\n", "CalcTest.cs": "using Xunit;\n\npublic class CalcTest\n{\n    [Fact] public void Adds() => Assert.Equal(5, Calc.Add(2, 3));\n    [Fact] public void Zero() => Assert.Equal(4, Calc.Add(4, 0));\n}\n",
        },
    },
    "php": {
        "tools": ["php", "composer"], "language": "PHP", "fix": ("src/calc.php", "$a - $b", "$a + $b"), "failing": "testAdds", "prepare": [["composer", "install", "--no-interaction", "--quiet"]],
        "files": {
            "composer.json": json.dumps({"require-dev": {"phpunit/phpunit": "^10.5 || ^11 || ^12"}, "autoload": {"files": ["src/calc.php"]}}), "phpunit.xml": '<phpunit bootstrap="vendor/autoload.php"><testsuites><testsuite name="all"><directory>tests</directory></testsuite></testsuites></phpunit>',
            "src/calc.php": "<?php\nfunction add(int $a, int $b): int { return $a - $b; }\n", "tests/CalcTest.php": "<?php\nuse PHPUnit\\Framework\\TestCase;\n\nfinal class CalcTest extends TestCase\n{\n    public function testAdds(): void { $this->assertSame(5, add(2, 3)); }\n    public function testZero(): void { $this->assertSame(4, add(4, 0)); }\n}\n",
        },
    },
    "flutter": {
        "tools": ["flutter"], "language": "Dart", "stack": "Flutter", "fix": ("lib/calc.dart", "a - b", "a + b"), "failing": "adds", "build": False,
        "files": {
            "pubspec.yaml": "name: calc\nenvironment:\n  sdk: '>=3.4.0 <4.0.0'\ndependencies:\n  flutter:\n    sdk: flutter\ndev_dependencies:\n  flutter_test:\n    sdk: flutter\n",
            "lib/calc.dart": "int add(int a, int b) => a - b;\n", "test/calc_test.dart": "import 'package:calc/calc.dart';\nimport 'package:flutter_test/flutter_test.dart';\n\nvoid main() {\n  test('adds', () => expect(add(2, 3), 5));\n  test('zero', () => expect(add(4, 0), 4));\n}\n",
        },
    },
    "jest": _js("jest-calc", "jest", ["jest@29"], "const { sum } = require('./sum');\ntest('adds', () => expect(sum(2, 3)).toBe(5));\ntest('zero', () => expect(sum(4, 0)).toBe(4));\n"),
    "vitest": _js("vitest-calc", "vitest", ["vitest@3"], "import { expect, test } from 'vitest';\nimport { sum } from './sum.js';\ntest('adds', () => expect(sum(2, 3)).toBe(5));\ntest('zero', () => expect(sum(4, 0)).toBe(4));\n"),
    "mocha": _js("mocha-calc", "mocha sum.test.js", ["mocha@11"], "const assert = require('node:assert');\nconst { sum } = require('./sum');\ndescribe('sum', () => {\n  it('adds', () => assert.strictEqual(sum(2, 3), 5));\n  it('zero', () => assert.strictEqual(sum(4, 0), 4));\n});\n"),
    "node": _js("node-calc", "node --test", [], "const test = require('node:test');\nconst assert = require('node:assert');\nconst { sum } = require('./sum');\ntest('adds', () => assert.strictEqual(sum(2, 3), 5));\ntest('zero', () => assert.strictEqual(sum(4, 0), 4));\n"),
    "django": {
        "tools": [], "language": "Python", "stack": "Django", "fix": ("shop/prices.py", "price + count", "price * count"), "failing": "test_total",
        "prepare": [[sys.executable, "-m", "venv", ".venv"], [".venv/Scripts/python.exe" if WINDOWS else ".venv/bin/python", "-m", "pip", "install", "-q", "django"]],
        "files": {
            "requirements.txt": "django\n", "manage.py": "import os\nimport sys\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'settings')\nfrom django.core.management import execute_from_command_line\n\nexecute_from_command_line(sys.argv)\n",
            "settings.py": "SECRET_KEY = 'only for this test'\nINSTALLED_APPS = ['shop']\nROOT_URLCONF = 'shop.urls'\nDATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}\nALLOWED_HOSTS = ['*']\n", "shop/__init__.py": "",
            "shop/prices.py": "def total(price, count):\n    return price + count\n", "shop/urls.py": "from django.http import HttpResponse\nfrom django.urls import path\n\nfrom .prices import total\n\nurlpatterns = [path('total/<int:price>/<int:count>', lambda r, price, count: HttpResponse(str(total(price, count))))]\n",
            "shop/tests.py": "from django.test import TestCase\n\n\nclass PriceTest(TestCase):\n    def test_total(self):\n        self.assertEqual(self.client.get('/total/10/3').content, b'30')\n\n    def test_two(self):\n        self.assertEqual(self.client.get('/total/2/2').content, b'4')\n",
        },
    },
}  # fmt: skip


async def use(app, tool, **args):
    return await app.executor.execute(tool, args, OWNER)


@pytest.mark.live_stacks
@pytest.mark.parametrize("name", STACKS)
async def test_fail_change_pass(app, name, record_property):
    case = STACKS[name]
    if missing := [t for t in case["tools"] if not shutil.which(t)]:
        assert not (ALL and not (WINDOWS and name in ("make", "flutter", "php"))), f"{missing} should be installed here"
        pytest.skip(f"needs {', '.join(missing)}")
    root = app.work / name
    for path, text in case["files"].items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text.replace("{dotnet}", _dotnet() if "{dotnet}" in text else ""), encoding="utf-8")
    for command in case.get("prepare", []):  # what the owner has done before
        done = subprocess.run([shutil.which(command[0]) or str(root / command[0]), *command[1:]], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    project = await app.projects.open(str(root))
    unit = project["profile"]["units"][0]
    assert unit["language"] == case["language"] and case.get("stack", case["language"]) in project["profile"]["stack"], project["profile"]

    before = await use(app, "project_test")
    counted = case.get("counts", True)
    record_property("tests", f"{name}: {before.summary}")
    assert before.data["status"] == "failed" and (not counted or (before.data["passed"], before.data["failed"]) == (1, 1)), before.content[-3000:]
    assert not counted or any(case["failing"] in f for f in before.data["failures"]), before.data["failures"]

    file, old, new = case["fix"]
    await use(app, "change_propose", title="Correct the result", explanation="The wrong sign was used.", files=[{"path": file, "edits": [{"find": old, "replace": new}]}])
    assert (await use(app, "change_apply")).ok
    on_disk = (root / file).read_text(encoding="utf-8", errors="replace")
    assert old not in on_disk and new in on_disk, f"the fix is not on disk: {on_disk!r}"
    after = await use(app, "project_test")
    if after.data["status"] != "passed":
        stamps = {str(p.relative_to(root)): round(p.stat().st_mtime, 3) for p in sorted(root.rglob("*")) if p.is_file() and p.name in {"calc.hpp", "adds.cpp", "zero.cpp", "adds.obj", "adds.exe", "CL.read.1.tlog"}}
        record_property("build", f"times: {stamps}")
        said = [ln.strip() for ln in after.content.splitlines() if any(w in ln.lower() for w in ("adds", "calc", "cl.exe", "up-to-date", "compil"))][-40:]
        raise AssertionError(f"build said: {' | '.join(said)[-1600:]}")
    assert not counted or (after.data["passed"], after.data["failed"]) == (2, 0), f"command: {after.data['command']}; {after.content[-2400:]}"

    for task in ("build", "lint"):
        if unit[task] and case.get(task, True):
            assert (done := await use(app, "project_test", task=task)).data["status"] == "passed", done.content[-3000:]
    if counted and name != "vitest":
        only = {"cmake": "zero", "django": "shop.tests.PriceTest.test_two", "maven": "CalcTest", "gradle": "CalcTest", "spring": "PriceTest", "node": "sum.test.js", "jest": "sum.test.js", "mocha": "sum.test.js", "php": "testZero", "dotnet": "Zero", "go": "TestZero", "flutter": "zero"}.get(name, "zero")
        one = await use(app, "project_test", only=only)
        assert one.data["status"] == "passed" and one.data["passed"] >= 1, one.content[-3000:]
