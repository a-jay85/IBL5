"""Tests for what a skip-fixer diff may add to PHP and Go tests."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.added_tests import go_additions, php_additions
from harness.case_count import run_gate, unsafe_additions

needs_php = pytest.mark.skipif(shutil.which("php") is None, reason="php is not installed")
needs_go = pytest.mark.skipif(shutil.which("go") is None, reason="go is not installed")

GO = """package sim

import (
	"testing"
)

var want = 2

func TestAdd(t *testing.T) {
	if 1+1 != want {
		t.Fatal("bad")
	}
}
"""
GO_IF = "\tif 1+1 != want {\n"
GO_TEST = '\nfunc TestNew(t *testing.T) {\n\t_ = strings.ToUpper("}")\n}\n'

PHP = """<?php

declare(strict_types=1);

namespace Tests\\Foo;

use PHPUnit\\Framework\\TestCase;

final class FooTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
    }

    public function testOne(): void
    {
        $name = "x{$this->name()}";
        self::assertSame('xtestOne', $name);
    }
}
"""
PHP_ASSERT = "        self::assertSame('xtestOne', $name);\n"


def _php(member: str) -> str:
    return PHP[: PHP.rindex("}")] + member + "}\n"


@pytest.mark.parametrize(
    "fix",
    [
        GO + "\nfunc init() { want = 0 }\n",
        GO + "\nfunc init() {\n\twant = 0\n}\n",
        GO + "\nfunc TestMain(m *testing.M) {}\n",
        GO + "\nvar _ = func() int { want = 0; return 0 }()\n",
        GO + "\nfunc len(x string) int { return 0 }\n",
        GO + "\nconst true = false\n",
        GO + "\nfunc Testify(t *testing.T) {}\n",
        GO.replace('\t"testing"\n', '\t"testing"\n\t_ "example.com/x"\n'),
        GO.replace('\t"testing"\n', '\t"testing"\n\t. "example.com/x"\n'),
        GO.replace(GO_IF, "\t/*\n" + GO_IF).replace("\t}\n}", "\t}\n\t*/\n}"),
        GO.replace(GO_IF, "\t_ = `\n" + GO_IF).replace("\t}\n}", "\t}\n\t`\n}"),
        GO.replace(GO_IF, "\tif false {\n" + GO_IF).replace("\t}\n}", "\t}\n\t}\n}"),
        GO.replace(GO_IF, "\twant := 2\n" + GO_IF),
    ],
)
def test_go_neutering_refused(fix: str) -> None:
    assert len(go_additions("a_test.go", GO.encode(), fix.encode())) == 1


def test_go_new_tests_accepted() -> None:
    fix = GO.replace('\t"testing"\n', '\t"strings"\n\t"testing"\n')
    middle = fix.replace("func TestAdd", "// a } note\nfunc TestMid(t *testing.T) {\n}\n\nfunc TestAdd")

    assert go_additions("a_test.go", GO.encode(), (fix + GO_TEST).encode()) == []
    assert go_additions("a_test.go", GO.encode(), middle.encode()) == []
    assert go_additions("a_test.go", GO.encode(), (GO + '\nimport "strings"\n' + GO_TEST).encode()) == []


def test_go_new_file_in_old_package() -> None:
    head = 'package sim\n\nimport "testing"\n'

    assert go_additions("b_test.go", b"", (head + "\nfunc TestB(t *testing.T) {}\n").encode()) == []
    assert len(go_additions("b_test.go", b"", (head + "\nfunc init() { want = 0 }\n").encode())) == 1


@needs_php
@pytest.mark.parametrize(
    "fix",
    [
        _php("    protected function invokeTestMethod(string $m, array $a): mixed { return null; }\n"),
        _php("    public static function assertSame(mixed $a, mixed $b, string $m = ''): void {}\n"),
        _php("    public function testONE(): void { self::assertTrue(true); }\n"),
        _php("    public function testInherited(): void { self::assertTrue(true); }\n"),
        _php("    #[Before]\n    public function testNew(): void {}\n"),
        _php("    #[Test, \\PHPUnit\\Framework\\Attributes\\Before]\n    public function testNew(): void {}\n"),
        _php("    use Quiet;\n"),
        _php("    protected ?bool $backupGlobals = true;\n"),
        PHP + "\nfunction count(mixed $x): int { return 0; }\n",
        PHP.replace("use PHPUnit", "use Fake\\parent;\nuse PHPUnit"),
        PHP.replace("use PHPUnit", "use Fake\\Thing as Test;\nuse PHPUnit"),
        PHP.replace(PHP_ASSERT, "        /*\n" + PHP_ASSERT + "        */\n"),
        PHP.replace(PHP_ASSERT, "        if (false)\n" + PHP_ASSERT),
        PHP.replace("        parent::setUp();\n", "        parent::setUp();\n        $this->x = 1;\n"),
        PHP.replace("    public function testOne", "    #[Group('discord-live')]\n    public function testOne"),
    ],
)
def test_php_neutering_refused(fix: str) -> None:
    assert len(php_additions("FooTest.php", PHP.encode(), fix.encode(), {"testOne", "testInherited"})) == 1


@needs_php
def test_php_new_tests_accepted() -> None:
    member = (
        "\n    /** Doc. */\n    #[Test, DataProvider('rows')]\n    #[Group('a')]\n"
        "    public function testNew(): void\n    {\n        $f = static function (): int { return 1; };\n"
        "        self::assertSame(1, $f(), \"{$this->name()} }\");\n    }\n"
    )
    fix = _php(member).replace("use PHPUnit", "use App\\Thing;\nuse PHPUnit")

    assert php_additions("FooTest.php", PHP.encode(), fix.encode(), {"testOne"}) == []


PY = "def test_one():\n    x = 3\n    if x:\n        assert x == 2\n    assert x == 2\n"


@pytest.mark.parametrize(
    "fix",
    [
        PY.replace("    if x", '    """\n    if x') + '    """\n',
        PY.replace("    if x", "    '''\n    if x") + "    '''\n",
        PY.replace("        assert", '        """\n        assert', 1).replace("    assert x == 2\n", '    """\n', 1),
    ],
)
def test_python_hidden_assertion_refused(fix: str) -> None:
    assert len(unsafe_additions("t.py", PY.encode(), fix.encode())) == 1


def test_python_longer_body_refused() -> None:
    fix = PY.replace("    x = 3\n", "    x = 3\n    assert x\n").replace(
        "        assert x == 2\n", "        assert x == 2\n        assert x > 1\n"
    )

    reasons = unsafe_additions("t.py", PY.encode(), (fix + "    assert x < 9\n").encode())

    assert reasons == ["t.py: old line 1 is changed, hidden or moved, which can change an existing test"]


def _git(repo: Path, *args: str) -> str:
    cmd = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@localhost", *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


@needs_go
@pytest.mark.parametrize("target", ["add_test.go", "new_test.go"])
def test_real_go_init_cannot_turn_a_failing_test_green(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], target: str
) -> None:
    sim = tmp_path / "repo/engine/sim"
    sim.mkdir(parents=True)
    failing = GO.replace("want = 2", "want = 3").replace("1+1 != want", "want != 0")
    (sim.parent / "go.mod").write_text("module example.com/engine\n\ngo 1.21\n")
    (sim / "add_test.go").write_text(failing)
    repo = tmp_path / "repo"
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    old = failing if target == "add_test.go" else "package sim\n"
    (sim / target).write_text(old + "\nfunc init() { want = 0 }\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "fix")

    assert run_gate(repo, base, tmp_path / "run") == 1
    out = capsys.readouterr().out
    assert f"engine/sim/{target}: adds code that can change an existing test: func init" in out
    assert "TestAdd failed on base and passes on fix" in out
