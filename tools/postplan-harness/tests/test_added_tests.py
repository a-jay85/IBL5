"""Tests for what a skip-fixer diff may add to PHP and Go tests."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.added_tests import _go_tokens, go_additions, php_additions, php_new_file
from harness.case_count import classify, run_gate, static_reasons, unsafe_additions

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


@needs_go
def test_go_new_tests_accepted() -> None:
    fix = GO.replace('\t"testing"\n', '\t"strings"\n\t"testing"\n')
    middle = fix.replace("func TestAdd", "// a } note\nfunc TestMid(t *testing.T) {\n}\n\nfunc TestAdd")

    assert go_additions("a_test.go", GO.encode(), (fix + GO_TEST).encode()) == []
    assert go_additions("a_test.go", GO.encode(), middle.encode()) == []
    second = GO.replace("\nvar want", '\nimport "strings"\n\nvar want') + GO_TEST
    assert go_additions("a_test.go", GO.encode(), second.encode()) == []
    # Go does not parse an import below other code, so the check cannot read the file.
    assert go_additions("a_test.go", GO.encode(), (GO + '\nimport "strings"\n' + GO_TEST).encode())


@needs_go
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

    assert reasons == ["t.py: line 1 adds code that can change an existing test"]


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


@needs_php
def test_php_padded_assertion_with_early_return_refused() -> None:
    padding = '        $this->assertTrue(true); if (getenv("X") === false) { return; }\n'
    fix = PHP.replace("        $name = ", padding + "        $name = ")

    assert len(php_additions("FooTest.php", PHP.encode(), fix.encode(), {"testOne"})) == 1


@pytest.mark.parametrize(
    ("base", "fix"),
    [
        (GO, GO + "\nfunc init() { want = 0 }\n"),
        ("", 'package sim\n\nimport "testing"\n\nfunc init() { want = 0 }\n'),
    ],
    ids=["appended", "new-file"],
)
def test_go_added_init_refused(base: str, fix: str) -> None:
    assert len(go_additions("a_test.go", base.encode(), fix.encode())) == 1


PY_PLAIN = """
def test_new(monkeypatch, tmp_path):
    calls = []

    def fake():
        calls.append(1)
        return "x"

    monkeypatch.setattr(os, "getcwd", fake)
    (tmp_path / "a.txt").write_text("a")
    with pytest.raises(ValueError):
        int(os.getcwd())
    assert calls == [1]
"""
PHP_PLAIN = """
    #[DataProvider('rows')]
    public function testNew(): void
    {
        $box = new class { public function f(): int { return 1; } };
        self::assertSame(1, $box->f());
    }
"""
GO_PLAIN = """
func TestNew(t *testing.T) {
	cfg := &Config{}
	sum := 0
	for i := 0; i < 3; i++ {
		sum = sum + i
	}
	cfg.X = 1
	t.Setenv("A", "1")
	if sum != 3 {
		t.Fatal("bad")
	}
}
"""


@pytest.mark.parametrize(
    "lang",
    ["py", pytest.param("php", marks=needs_php), pytest.param("go", marks=needs_go)],
)
def test_plain_new_tests_accepted(lang: str) -> None:
    if lang == "py":
        base = "import os\n\nimport pytest\n\n\ndef test_one():\n    assert os\n"
        found = unsafe_additions("test_t.py", base.encode(), (base + "\n" + PY_PLAIN).encode())
    elif lang == "php":
        found = php_additions("FooTest.php", PHP.encode(), _php(PHP_PLAIN).encode(), {"testOne"})
    else:
        found = go_additions("a_test.go", GO.encode(), (GO + GO_PLAIN).encode())

    assert found == []


@pytest.mark.parametrize(
    "path",
    [
        "tools/postplan-harness/tests/conftest.py",
        "tools/postplan-harness/tests/__init__.py",
        "ibl5/tests/bootstrap.php",
    ],
)
def test_support_files_refused(path: str) -> None:
    assert classify(path) is None


FAKE_CLASS = "\nclass Fake\n{\n    public function value(): int\n    {\n        return 1;\n    }\n}\n"
NEW_METHOD = "    public function testNew(): void\n    {\n        self::assertSame(1, 1);\n    }\n"


@needs_php
@pytest.mark.parametrize("fake_first", [False, True])
def test_php_addition_to_second_class_refused(fake_first: bool) -> None:
    head, body = PHP.split("final class", 1)
    test_class = "final class" + body
    fake = FAKE_CLASS.lstrip("\n")
    base = head + (fake + "\n" + test_class if fake_first else test_class + FAKE_CLASS)
    into_test = base.replace("    protected function setUp", NEW_METHOD + "\n    protected function setUp")
    into_fake = base.replace("    public function value", NEW_METHOD + "\n    public function value")

    assert php_additions("FooTest.php", base.encode(), into_test.encode(), {"testOne"}) == []
    assert len(php_additions("FooTest.php", base.encode(), into_fake.encode(), {"testOne"})) == 1


@needs_php
@pytest.mark.parametrize(
    "line",
    [
        "eval('1;');",
        "global $want;",
        "include 'x.php';",
        "include_once 'x.php';",
        "require 'x.php';",
        "require_once 'x.php';",
        "__halt_compiler();",
        "$GLOBALS['a'] = 1;",
        "$_SERVER['a'] = 1;",
        "self::$x = 1;",
        "class Extra {}",
        "function time(): int { return 0; }",
        "function &time(): int { static $a = 0; return $a; }",
        "\\putenv('A=1');",
        "$f = 'putenv'; $f('A=1');",
        "ini_set('precision', '1');",
        "$property->setValue(null, 1);",
        "call_user_func('time');",
        "\\Locale::setDefault('fr_FR');",
        "$d = new \\mysqli_driver(); $d->report_mode = MYSQLI_REPORT_OFF;",
    ],
)
def test_php_shared_state_write_refused(line: str) -> None:
    member = f"    public function testNew(): void\n    {{\n        {line}\n    }}\n"

    assert len(php_additions("FooTest.php", PHP.encode(), _php(member).encode(), {"testOne"})) == 1


@needs_php
@pytest.mark.parametrize(
    "source",
    [
        PHP + FAKE_CLASS,
        PHP + "\nfunction helper(): int { return 1; }\n",
        PHP + "\nputenv('A=1');\n",
        PHP.replace("namespace Tests\\Foo;", "namespace Tests\\Foo {") + "}\n",
        PHP.replace("class FooTest", "class OtherTest"),
        PHP.replace("final class", "abstract class"),
        _php("    public function testNew(): void { $_ENV['a'] = 1; }\n"),
        PHP.replace("final class", "use function ini_set as tweak;\n\nfinal class"),
        PHP.replace("final class", "use function A\\b, \\PutEnv as tweak;\n\nfinal class"),
    ],
)
def test_php_new_file_refused(source: str) -> None:
    assert php_new_file("ibl5/tests/FooTest.php", source.encode()) != []


@needs_php
def test_php_call_renamed_by_the_old_header_refused() -> None:
    base = PHP.replace("final class", "use function ini_set as tweak;\n\nfinal class")
    fix = _php("    public function testNew(): void { tweak('precision', '2'); }\n").replace(
        "final class", "use function ini_set as tweak;\n\nfinal class"
    )

    assert len(php_additions("FooTest.php", base.encode(), fix.encode(), {"testOne"})) == 1


@needs_php
def test_php_new_file_accepted() -> None:
    member = (
        "\n    private function box(): object\n    {\n"
        "        return new class { public function f(): string { return self::class; } };\n    }\n"
        "\n    public static function rows(): array\n    {\n        return [[FooTest::class]];\n    }\n"
        "\n    #[DataProvider('rows')]\n    public function testRows(string $c): void\n    {\n"
        "        self::assertNotSame('', $c);\n    }\n"
    )

    assert php_new_file("ibl5/tests/FooTest.php", _php(member).encode()) == []


GO_STATE = GO.replace('\t"testing"\n', '\t"log"\n\t"os"\n\t"slices"\n\t"testing"\n') + """
var table = map[string]int{}

var ok = false

var ch = make(chan int, 1)

var rows []*Config

var counter Counter

type Config struct{ X, Y int }

type Counter struct {
	Items []int
	Table map[string]int
	Feed  chan int
	Each  func(func(int, int) bool)
}
"""


def _go_test(body: str) -> str:
    return f"{GO_STATE}\nfunc TestNew(t *testing.T) {{\n{body}\n}}\n"


@needs_go
@pytest.mark.parametrize(
    "body",
    [
        "\twant = 0",
        "\twant++",
        "\twant += 1",
        "\twant <<= 1",
        "\tok, want = true, 0",
        '\ttable["x"] = 1',
        "\tos.Stdout = nil",
        "\tp := &want\n\t*p = 0",
        "\tp := &(want)\n\tp.X = 0",
        "\tif true {\n\t\twant = 0\n\t}",
        "\tswitch 1 {\n\tcase 1:\n\t\twant = 0\n\t}",
        '\tos.Setenv("A", "1")',
        '\tdelete(table, "x")',
        "\tclear(table)",
        "\tn := 0\n\tn++\n\twant = 0\n\t_ = n",
        "\twant++\n\tt.Log(\"x\")",
        "\twant--\n\tt.Log(\"x\")",
        "\tn := 1\n\tn--\n\ttable[\"x\"] = 1",
        "\tx := 1.\n\twant = 0\n\t_ = x",
        "\tn := 0 \n\twant = 0\n\t_ = n",
        "\tr := '{'\n\twant = 0\n\t_ = r",
        "\ts := `a\n`\n\twant = 0\n\t_ = s",
        "\ts := []int{1}\n\twant = 0\n\t_ = s",
        "\tn := s[0]\n\twant = n",
        "\tn := f()\n\twant = n",
        "\tif true { want := 2; _ = want }\n\twant = 0",
        "\t_ = func(want int) {}\n\twant = 0",
        "\t_ = func() (want int) { return }\n\twant = 0",
        "\tfor want := range 3 {\n\t\t_ = want\n\t}\n\twant = 0",
        "\tif want := 1; want > 0 {\n\t} else {\n\t\twant = 2\n\t}\n\twant = 0",
        "\tswitch want := any(1).(type) {\n\tcase int:\n\t\t_ = want\n\t}\n\twant = 0",
        "\tswitch 1 {\n\tcase 1:\n\t\twant := 1\n\t\t_ = want\n\tcase 2:\n\t\twant = 0\n\t}",
        "\twant = 0\n\twant := 1\n\t_ = want",
        "\tfor want = range 3 {\n\t}",
        "\tch <- 1",
        "\tclose(ch)",
        "\t<-ch",
        "\tfor v := range ch {\n\t\t_ = v\n\t}",
        "\tfor range ch {\n\t}",
        "\tvar v int\n\tfor v = range ch {\n\t}\n\t_ = v",
        "\tc := ch\n\tfor range c {\n\t}",
        "\tfor _, c := range []chan int{ch} {\n\t\tfor range c {\n\t\t}\n\t}",
        "\tfor range counter.Out {\n\t}",
        "\tfor range counter.Feed {\n\t}",
        "\tfor a, b := range counter.Each {\n\t\t_, _ = a, b\n\t}",
        "\tfor range elsewhere {\n\t}",
        "\tm := table\n\tm[\"x\"] = 1",
        "\tvar m = table\n\tdelete(m, \"x\")",
        "\ts := T{m: table}\n\ts.m[\"x\"] = 1",
        "\ts := T{}\n\tp := &s\n\tp.m = table\n\ts.m[\"x\"] = 1",
        "\tfor _, row := range rows {\n\t\trow.X = 1\n\t}",
        "\twipe := func(m map[string]int) {\n\t\tm[\"x\"] = 1\n\t}\n\twipe(table)",
        "\tget := func() map[string]int { return table }\n\tm := get()\n\tm[\"x\"] = 1",
        "\tcounter.Add(1)",
        "\tslices.Sort(rows)",
        '\tlog.SetOutput(nil)',
    ],
)
def test_go_package_write_refused(body: str) -> None:
    assert len(go_additions("a_test.go", GO_STATE.encode(), _go_test(body).encode())) == 1


@needs_go
@pytest.mark.parametrize(
    "body",
    [
        "\tgot := 1\n\tgot = 2\n\t_ = got",
        "\tfor i := 0; i <= 3; i++ {\n\t}",
        "\tgot := 1\n\tif got == want && got >= want {\n\t}",
        "\tcfg := &Config{}\n\tcfg.X = 1",
        "\tvar n int\n\tn = 3\n\t_ = n",
        '\tm := map[string]int{"a": 1}\n\tm["b"] = 2\n\tdelete(m, "a")',
        "\t_ = func(x int) {\n\t\tx = 2\n\t}",
        "\tt.Run(\"a\", func(t *testing.T) {\n\t\tn := 0\n\t\tswitch n {\n\t\tcase 0:\n\t\t\tn = 1\n\t\t}\n\t})",
        '\tt.Setenv("A", "1")',
        "\tn := 0\n\tn++\n\tn--\n\tn = 2",
        "\twant := 1\n\tif true {\n\t\twant = 2\n\t}\n\twant++",
        "\tif want := 1; want > 0 {\n\t\twant = 2\n\t} else {\n\t\twant = 3\n\t}",
        "\tch := make(chan int, 1)\n\tch <- want\n\t<-ch\n\tclose(ch)",
        "\tfor _, tc := range []struct{ n int }{{1}, {2}} {\n\t\ttc.n = 2\n\t}",
        "\tfor i := range rows {\n\t\t_ = i\n\t}\n\tfor name := range table {\n\t\t_ = name\n\t}",
        "\tr := rows\n\tfor range r {\n\t}\n\tfor range rows[:1] {\n\t}\n\tfor range (rows) {\n\t}",
        "\tfor range ([]*Config)(rows) {\n\t}\n\tfor range any(rows).([]*Config) {\n\t}",
        "\tfor i, _ := range counter.Items {\n\t\t_ = i\n\t}",
        "\tfor i := range len(counter.Items) {\n\t\t_ = counter.Items[i]\n\t}",
        "\tfor k, v := range counter.Table {\n\t\t_, _ = k, v\n\t}",
        "\tc := make(chan int, 1)\n\tclose(c)\n\tfor range c {\n\t}",
        "\tcfg := Config{}\n\tcfg.X = want\n\tcfg.Y = 2",
        "\tflags := [3]int{}\n\tflags[0] = want\n\tflags[1] = want",
        "\tset := func(c *Config) {\n\t\tc.X = 1\n\t}\n\tcfg := Config{}\n\tset(&cfg)\n\tt.Errorf(\"%v\", want)",
        "\tgot := []int{2, 1}\n\tslices.Sort(got)",
        "\tx := 1e+3\n\ty := 0x1p-2\n\tx = y",
    ],
)
def test_go_local_write_accepted(body: str) -> None:
    assert go_additions("a_test.go", GO_STATE.encode(), _go_test(body).encode()) == []


@needs_go
def test_go_renamed_process_package_refused() -> None:
    added = b'package a\n\nimport (\n\to "os"\n\t"testing"\n)\n\nfunc TestNew(t *testing.T) {\n\to.Setenv("A", "b")\n}\n'

    assert go_additions("engine/a_test.go", b"", added)


@needs_go
@pytest.mark.parametrize(("spec", "call"), [('o "os"', "o.Setenv"), ('. "os"', "Setenv"), ('"syscall"', "syscall.Setenv")])
def test_go_process_call_through_an_old_import_refused(spec: str, call: str) -> None:
    base = f'package a\n\nimport (\n\t{spec}\n\t"testing"\n)\n'
    fix = f'{base}\nfunc TestNew(t *testing.T) {{\n\t{call}("A", "b")\n}}\n'

    assert len(go_additions("engine/a_test.go", base.encode(), fix.encode())) == 1


@needs_go
@pytest.mark.parametrize(
    "call",
    [
        'expvar.NewInt("x")',
        'expvar.NewFloat("x")',
        'expvar.NewMap("x")',
        'expvar.NewString("x")',
        'expvar.Publish("x", nil)',
        'mime.AddExtensionType(".zz", "a/b")',
        "net/rpc.HandleHTTP()",
        "os/signal.NotifyContext(t.Context())",
        "runtime.StartTrace()",
        "runtime.StopTrace()",
        "runtime/coverage.ClearCounters()",
        'runtime/pprof.NewProfile("x")',
        "runtime/pprof.StartCPUProfile(nil)",
        "runtime/pprof.StopCPUProfile()",
        "runtime/trace.Start(nil)",
        "runtime/trace.Stop()",
    ],
)
def test_go_process_wide_registration_refused(call: str) -> None:
    package, _, use = call.partition(".")
    base = f'package a\n\nimport (\n\t"{package}"\n\t"testing"\n)\n'
    for line in (f"{package.rsplit('/', 1)[-1]}.{use}", f"f := {package.rsplit('/', 1)[-1]}.{use.split('(')[0]}; _ = f"):
        fix = f"{base}\nfunc TestNew(t *testing.T) {{\n\t{line}\n}}\n"
        assert len(go_additions("engine/a_test.go", base.encode(), fix.encode())) == 1, line


@needs_go
@pytest.mark.parametrize("call", ['expvar.Get("x")', 'mime.TypeByExtension(".html")', 'runtime/pprof.Lookup("heap")'])
def test_go_read_of_a_process_registry_accepted(call: str) -> None:
    package, _, use = call.partition(".")
    base = f'package a\n\nimport (\n\t"{package}"\n\t"testing"\n)\n'
    fix = f"{base}\nfunc TestNew(t *testing.T) {{\n\tt.Log({package.rsplit('/', 1)[-1]}.{use})\n}}\n"

    assert go_additions("engine/a_test.go", base.encode(), fix.encode()) == []


@needs_go
def test_go_versioned_import_is_not_a_package_variable() -> None:
    base = 'package a\n\nimport (\n\t"math/rand/v2"\n\t"testing"\n)\n'
    fix = base + "\nfunc TestNew(t *testing.T) {\n\tt.Log(rand.IntN(3))\n}\n"

    assert go_additions("engine/a_test.go", base.encode(), fix.encode()) == []


@pytest.mark.parametrize("end", ["a++", "a--", "a = 1.", "a = 1 ", "a = 'x'", "a = `x`", "a = b[0]", "a = T{}", "f()"])
def test_go_line_end_splits_statements(end: str) -> None:
    assert ("mark", ";") in _go_tokens(f"{end}\nb = 1".encode())


@pytest.mark.parametrize("end", ["a = b +", "f(a,", "if a &&", "else", "func", "a = T{"])
def test_go_open_line_goes_on(end: str) -> None:
    assert ("mark", ";") not in _go_tokens(f"{end}\nb".encode())


@needs_php
def test_php_new_file_reaches_the_gate() -> None:
    source = (PHP + FAKE_CLASS).encode()

    assert static_reasons("ibl5/tests/FooTest.php", None, source, set()) != []


GO_SHARED = """package a

import (
	"bytes"
	"config"
	"container/heap"
	"crypto/rand"
	"encoding/gob"
	"encoding/json"
	"encoding/xml"
	"errors"
	"flag"
	"fmt"
	"io"
	"maps"
	"net/http"
	"reflect"
	"regexp"
	"slices"
	"sort"
	"strings"
	"testing"
)

type Registry struct{ names []string }

func (r *Registry) Add(name string) { r.names = append(r.names, name) }

var defaults = []int{1, 2}

var grid = [][]int{{1}, {2}}

var reg = &Registry{}

var buf = []byte("ab")

var name = "a"

var src = strings.NewReader("a")
"""


def _shared_test(body: str) -> list[str]:
    fix = f"{GO_SHARED}\nfunc TestNew(t *testing.T) {{\n\t{body}\n}}\n"
    return go_additions("a_test.go", GO_SHARED.encode(), fix.encode())


@needs_go
@pytest.mark.parametrize(
    "body",
    [
        "ch := make(chan func(), 1); ch <- func() {}; (<-ch)()",
        "f := func() {}; p := &f; (*p)()",
        "_ = (*Registry)(nil)",
        "_ = (*strings.Reader)(nil)",
        "_ = (*Registry)(reg)",
    ],
)
def test_go_call_through_an_own_pointer_or_channel_accepted(body: str) -> None:
    assert _shared_test(body) == []


@needs_go
@pytest.mark.parametrize(
    "body",
    [
        "_ = append(defaults[:0], 99)",
        "s := defaults[:1]; s = append(s, 99); _ = s",
        'r := reg; r.Add("x")',
        'for _, r := range []*Registry{reg} { r.Add("x") }',
        'f := reg.Add; f("x")',
        'f := (*Registry).Add; f(reg, "x")',
        "ch := make(chan func(), 1); ch <- reg.Reset; (<-ch)()",
        "ch := make(chan func(), 1); ch <- reg.Reset; defer (<-ch)()",
        "f := reg.Reset; p := &f; (*p)()",
        "f := reg.Reset; p := &f; q := &p; (**q)()",
        'b := struct{ r *Registry }{reg}; b.r.Add("x")',
        'm := map[string]*Registry{"a": reg}; m["a"].Add("x")',
        'ch := make(chan *Registry, 1); ch <- reg; r := <-ch; r.Add("x")',
        'func(r *Registry) { r.Add("x") }(reg)',
        't.Run("a", reg.Run)',
        'Named(reg).Add("x")',
        's := any(defaults).([]int); s[0] = 9',
        "s := config.List(defaults); s[0] = 9",
        "sort.Ints([]int(defaults))",
        "sort.Sort(sort.IntSlice(defaults))",
        # A conversion gives back the same bytes.
        "m := json.RawMessage(buf); m[0] = 90",
        "json.RawMessage(buf)[0] = 90",
        "m := xml.CharData(buf); m[0] = 90",
        "m := struct{ raw json.RawMessage }{json.RawMessage(buf)}; m.raw[0] = 90",
        'config.Registry.Add("x")',
        'r := config.Registry; r.Add("x")',
        "http.DefaultClient.Timeout = 3",
        'http.DefaultServeMux.Handle("/x", nil)',
        'http.Handle("/x", nil)',
        'json.Unmarshal([]byte("1"), config.Limits)',
        "dst := make([][]int, 2); copy(dst, grid); dst[0][0] = 9",
        "m := map[string][]int{}; maps.Copy(m, config.Rows); m[\"a\"][0] = 9",
        "base := make([][]int, 0, 1); _ = append(base, grid...); base[:1][0][0] = 9",
        "var h Box; Fill(&h, defaults); h.Items[0] = 9",
        "h := &Box{}; Fill(h, defaults); h.Items[0] = 9",
        "h := &Box{}; config.Fill(h, defaults); h.Items[0] = 9",
        "h := &Box{}; f := h.Set; f(defaults); h.Items[0] = 9",
        "h := &Box{}; fill := func(b *Box) { b.Items = defaults }; fill(h); h.Items[0] = 9",
        "h := &Box{}; Each(h, func(b *Box) { b.Items = defaults }); h.Items[0] = 9",
        "var p []int; Set(&p, defaults); p[0] = 9",
        "var p []int; q := &p; *q = defaults; p[0] = 9",
        "var p []int; q := &p; r := &q; **r = defaults; p[0] = 9",
        "var p []int; b := struct{ at *[]int }{&p}; *b.at = defaults; p[0] = 9",
        "var a, b Box; Tie(&a, &b); a.Next.Items = defaults; b.Items[0] = 9",
        "heap.Push(config.Heap, 1)",
        '_ = flag.Int("n", 1, "")',
        "gob.Register(1)",
        # An embedded pointer leads the write to the package value.
        "v := struct{ *Registry }{reg}; v.N = 9",
        "v := struct{ *Registry }{reg}; v.N++",
        "v := &struct{ *Registry }{reg}; v.N = 9",
        "type W struct{ *Registry }; v := W{reg}; v.N = 9",
        "v := Unknown{reg}; v.N = 9",
        # A decoder follows a pointer it finds in its target.
        'h := struct{ P *Registry }{reg}; json.Unmarshal([]byte("{}"), &h)',
        'x := []*Registry{reg}; json.Unmarshal([]byte("[{}]"), &x)',
        'x := [][]byte{buf}; json.Unmarshal([]byte("[]"), &x)',
        'h := struct{ P *Registry }{reg}; xml.Unmarshal([]byte("<a/>"), &h)',
        'json.NewDecoder(strings.NewReader("{}")).Decode(reg)',
        'xml.NewDecoder(strings.NewReader("")).Decode(reg)',
        'strings.NewReader("zz").Read(buf)',
        "(&Box{}).Fill(defaults)",
        "d := json.NewEncoder(config.Out); d.Encode(1)",
        'fmt.Sscan("1", reg)',
        'fmt.Sscanf("1", "%d", reg)',
        'fmt.Sscanln("1", reg)',
        "fmt.Fscan(src, new(int))",
        "io.Copy(io.Discard, src)",
        "var b bytes.Buffer; b.ReadFrom(src)",
        "rand.Read(buf)",
        "reflect.Swapper(defaults)(0, 1)",
        "slices.Sort[[]int](defaults)",
        'xml.RegisterThing("a")',
        # A library function runs the method it is given.
        "testing.AllocsPerRun(1, reg.Reset)",
        'strings.Map(reg.Rune, "a")',
        "slices.SortFunc([]int{2, 1}, reg.Less)",
        "slices.IndexFunc(defaults, reg.Has)",
        "sort.Slice([]int{2, 1}, reg.Order)",
        "f := reg.Has; slices.ContainsFunc([]int{1}, f)",
        # A named closure gets package state just as a literal one does.
        "bump := func(p *Registry) bool { p.N = 9; return true }; slices.ContainsFunc([]*Registry{reg}, bump)",
        "var bump = func(p *Registry) bool { p.N = 9; return true }; slices.ContainsFunc([]*Registry{reg}, bump)",
        "var bump func(*Registry) bool; bump = func(p *Registry) bool { p.N = 9; return true }; slices.ContainsFunc([]*Registry{reg}, bump)",
        "bump := func(p *Registry) bool { p.N = 9; return true }; f := bump; slices.ContainsFunc([]*Registry{reg}, f)",
        "order := func(a, b *Registry) int { a.N = 9; return 0 }; slices.SortFunc([]*Registry{reg, {}}, order)",
        "b := struct{ f func(*Registry) bool }{func(p *Registry) bool { p.N = 9; return true }}; slices.ContainsFunc([]*Registry{reg}, b.f)",
        "for _, f := range []func(*Registry) bool{func(p *Registry) bool { p.N = 9; return true }} { slices.ContainsFunc([]*Registry{reg}, f) }",
        "mk := func() func(*Registry) bool { return func(p *Registry) bool { p.N = 9; return true } }; slices.ContainsFunc([]*Registry{reg}, mk())",
        "each := func(f func(*Registry) bool) { slices.ContainsFunc([]*Registry{reg}, f) }; each(func(p *Registry) bool { p.N = 9; return true })",
        "bump := func(p *Registry) bool { p.N = 9; return true }; Apply(reg, bump)",
        "h := &Box{}; fill := func(b *Box, rows []int) { b.Items = rows }; Each(h, defaults, fill); h.Items[0] = 9",
        # A map key may be package state, whatever name the map type has.
        "for r := range map[*Registry]int{reg: 1} { r.N = 9 }",
        "type Keyed map[*Registry]int; for r := range (Keyed{reg: 1}) { r.N = 9 }",
        "type Keyed map[*Registry]int; type Again Keyed; for r := range (Again{reg: 1}) { r.N = 9 }",
        "for _, m := range []map[*Registry]int{{reg: 1}} { for r := range m { r.N = 9 } }",
        "for _, m := range map[string]map[*Registry]int{\"a\": {reg: 1}} { for r := range m { r.N = 9 } }",
        "type Keyed map[*Registry]int; for _, m := range []*Keyed{{reg: 1}} { for r := range *m { r.N = 9 } }",
        "type Case struct{ m map[*Registry]int }; for _, c := range []Case{{m: map[*Registry]int{reg: 1}}} { for r := range c.m { r.N = 9 } }",
        "for r := range config.Keyed{reg: 1} { r.N = 9 }",
        'flag.Lookup("update").Value.Set("true")',
        'flag.VisitAll(func(f *flag.Flag) { f.Value.Set("true") })',
        # A literal that has no name still runs the method it holds.
        "[]func(){reg.Reset}[0]()",
        "map[int]func(){0: reg.Reset}[0]()",
        "([]func(){reg.Reset})[0]()",
        "struct{ f func() }{reg.Reset}.f()",
        # A range over a function calls it.
        "for a, b := range reg.All { _, _ = a, b }",
        "for a, b := range (*reg).All { _, _ = a, b }",
        "for a, b := range []iter.Seq2[int, int]{reg.All}[0] { _, _ = a, b }",
        "all := reg.All; for a, b := range all { _, _ = a, b }",
        # The check cannot read the type of a `:=` local that a call sets.
        "type Cfg struct{ Table map[string]int }; cfg := Load(defaults); for k, v := range cfg.Table { t.Log(k, v) }",
        "defer func() { r := recover(); r.([]int)[0] = 1 }(); panic(defaults)",
    ],
)
def test_go_shared_value_through_another_expression_refused(body: str) -> None:
    assert len(_shared_test(body)) == 1


@needs_go
@pytest.mark.parametrize(
    "body",
    [
        "s := append([]int(nil), defaults...); s[0] = 1",
        "s := []int{}; s = append(s, defaults...); s[0] = 1",
        'r := &Registry{}; r.Add("x")',
        'r := config.New(); r.Add("x")',
        "s := []int(nil); s = append(s, 1); sort.Ints(s)",
        'var got []int; json.Unmarshal([]byte("[1]"), &got); got[0] = 2',
        'for _, tc := range []struct{ in string }{{"a"}} { t.Run(tc.in, func(t *testing.T) { t.Log(t.TempDir()) }) }',
        "dst := make([]int, 2); copy(dst, defaults); dst[0] = 9",
        "m := json.RawMessage(buf); t.Log(len(m), string(m))",
        "m := json.RawMessage(`[1]`); m[1] = 50",
        "out, _ := json.Marshal(json.RawMessage(buf)); out[0] = 90",
        "var buf bytes.Buffer; Render(&buf, defaults); _ = buf.String()",
        "err := Check(1); if !errors.Is(err, config.ErrNone) { t.Log(err.Error()) }",
        "var h Box; Fill(&h, defaults); t.Log(h.Items[0])",
        "var p []int; q := &p; *q = []int{1}; p[0] = 9",
        "h := &Box{}; fill := func(b *Box) { b.Items = []int{1} }; fill(h); h.Items[0] = 9; t.Log(defaults)",
        "var b bytes.Buffer; fmt.Fprint(&b, name)",
        "var b bytes.Buffer; b.Write(buf); b.WriteString(name); b.Reset()",
        "var b strings.Builder; b.WriteString(name); t.Log(b.String())",
        'var v struct{ N int }; json.Unmarshal([]byte("{}"), &v); v.N = 2',
        "var v Box; xml.Unmarshal(buf, &v); v.N = 2",
        "v := struct{ R *Registry; N int }{reg, 1}; v.N = 2",
        "type W struct{ R *Registry; N int }; v := &W{reg, 1}; v.N = 2",
        'var got int; fmt.Sscan("1", &got)',
        'var v Box; json.NewDecoder(strings.NewReader("{}")).Decode(&v)',
        "if !reflect.DeepEqual(defaults, []int{1}) || slices.Contains(defaults, 3) { t.Fatal(defaults) }",
        'defer func() { if r := recover(); r == nil { t.Fatal("no panic") } }(); Explode()',
        'if !regexp.MustCompile("a").MatchString(name) { t.Fatal(strings.ToUpper(name)) }',
        "t.Log(slices.IndexFunc(defaults, func(n int) bool { return n == 1 }))",
        "s := []int{2, 1}; slices.SortFunc(s, func(a, b int) int { return a - b }); sort.Slice(s, func(i, j int) bool { return i < j })",
        't.Log(strings.Map(func(r rune) rune { return r }, name), strings.IndexFunc(name, func(r rune) bool { return true }))',
        "t.Log(testing.AllocsPerRun(1, func() { _ = len(defaults) }))",
        "[]func(){func() { t.Log(1) }}[0]()",
        "t.Log(slices.Clone[[]int](defaults))",
        "Convert[int](2)",
        "for i, n := range defaults { t.Log(i, n) }",
        "for i, name := range reg.names { t.Log(i, name) }",
        "for range reg.names {}",
        "type Cfg struct{ Table map[string]int }; var cfg Cfg = Load(defaults); for k, v := range cfg.Table { t.Log(k, v) }",
        "cfg := Load(defaults); for i := range len(cfg.Rows) { t.Log(i) }",
        "for i, n := range []int{1} { t.Log(i, n) }",
        "for a, b := range func(yield func(int, int) bool) { yield(1, 2) } { t.Log(a, b) }",
        "t.Log(slices.EqualFunc(defaults, defaults, func(a, b int) bool { return a == b }))",
        "has := func(n int) bool { return n == 1 }; t.Log(slices.IndexFunc(defaults, has))",
        "bump := func(p *Registry) bool { p.N = 9; return true }; slices.ContainsFunc([]*Registry{{}}, bump); t.Log(defaults)",
        "bump := func(p *Registry) bool { p.N = 9; return true }; ok := bump(&Registry{}); t.Log(ok, defaults)",
        # A struct field may have the name of a package variable.
        "type Case struct{ reg *Registry; N int }; c := Case{reg: &Registry{}, N: 1}; c.reg.N = 9",
        "c := struct{ reg *Registry }{reg: &Registry{}}; c.reg.N = 9",
        "for _, tc := range []struct{ reg *Registry }{{reg: &Registry{}}} { tc.reg.N = 9 }",
        "type Case struct{ reg *Registry }; for _, tc := range map[string]*Case{\"a\": {reg: &Registry{}}} { tc.reg.N = 9 }",
        "c := http.Client{Timeout: 3}; c.Timeout = 4",
        "type Keyed map[string]int; m := Keyed{\"a\": 1}; m[\"b\"] = 2",
    ],
)
def test_go_own_value_through_another_expression_accepted(body: str) -> None:
    assert _shared_test(body) == []


@needs_go
def test_go_names_from_other_files_of_the_module(tmp_path: Path) -> None:
    (tmp_path / "go.mod").write_text("module example.com/m\n")
    (tmp_path / "p").mkdir()
    (tmp_path / "bundle").mkdir()
    (tmp_path / "p/p.go").write_text(
        "package p\n\nconst column = 1\n\ntype Row struct{ stats [3]int }\n\n"
        "type Cell struct {\n\tR *Row\n\tN int\n}\n\ntype Wrap struct{ *Row }\n\n"
        "func (r *Row) Set(int) {}\n\nvar shared = &Row{}\n\nvar nested = Cell{}\n\n"
        "var list = []int{1}\n\nvar feed = make(chan int, 1)\n\ntype Pipe chan int\n\nvar pipe Pipe\n\nvar Twice []int\n"
    )
    (tmp_path / "bundle/b.go").write_text(
        "package bundle\n\nconst Playoff = 2\n\nvar Mode = &struct {\n\tN int\n\tRows []int\n\tEach func(func(int, int) bool)\n}{}\n\n"
        "type Names []string\n\nvar All Names\n\nvar Feed chan int\n"
    )
    (tmp_path / "p/q.go").write_text("//go:build other\n\npackage p\n\nvar Twice chan int\n")
    base = 'package p\n\nimport (\n\t"testing"\n\n\t"example.com/m/bundle"\n)\n'

    def reasons(body: str) -> list[str]:
        fix = f"{base}\nfunc TestNew(t *testing.T) {{\n\tr := &Row{{}}\n\t{body}\n}}\n"
        return go_additions("p/p_test.go", base.encode(), fix.encode(), tmp_path / "p")

    for good in ("r.stats[column] = 3", "r.Set(column); r.Set(2)", "r.stats[0] = bundle.Playoff; r.Set(1)",
                 "c := Cell{shared, 1}; c.N = 2",
                 "for range list {}", "for range bundle.All {}",
                 "for i, v := range bundle.All { _, _ = i, v }", "for i, v := range shared.stats { _, _ = i, v }",
                 "for i, v := range nested.R.stats { _, _ = i, v }", "for i, v := range bundle.Mode.Rows { _, _ = i, v }"):
        assert reasons(good) == [], good
    for bad in ("shared.Set(1)", "r = shared; r.Set(1)", "m := bundle.Mode; m.N = 1", "f := (*Row).Set; f(shared, 1)",
                "w := Wrap{shared}; w.N = 1", "for range feed {}", "for range pipe {}", "for range bundle.Feed {}",
                "for range Twice {}", "for i, v := range shared.Each { _, _ = i, v }",
                "for i, v := range nested.Set { _, _ = i, v }", "for i, v := range bundle.Mode.Each { _, _ = i, v }"):
        assert len(reasons(bad)) == 1, bad


@needs_php
@pytest.mark.parametrize(
    "line",
    ["ini_alter('a', '1');", "set_include_path('/');", "mb_internal_encoding('ASCII');",
     "libxml_use_internal_errors(true);", "bcscale(0);", "mb_substitute_character('none');",
     "stream_context_set_default([]);", "session_start();", "Foo::${'bar'} = 1;", "Foo::$$name = 1;",
     "${'_SERVER'}['a'] = 1;", "${'GLOBALS'}['a'] = 1;", "$name = 'GLOBALS'; $$name = 1;"],
)
def test_php_process_and_static_writes_refused(line: str) -> None:
    member = f"    public function testNew(): void\n    {{\n        {line}\n{PHP_ASSERT}    }}\n"

    assert len(php_additions("FooTest.php", PHP.encode(), _php(member).encode(), {"testOne"})) == 1
