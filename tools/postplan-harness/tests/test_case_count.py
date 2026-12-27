"""Tests for the skip-fixer case-count gate."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import added_tests, case_count, py_additions
from harness.case_count import (
    Case,
    ResultError,
    compare,
    main,
    parse_go_json,
    parse_junit,
    run_gate,
    shadowed_tests,
)

SAMPLE = "tools/postplan-harness/tests/test_sample.py"

# Stands in for a real runner: each target's marker lines say what the run does.
FAKE_RUNNER = """\
import sys
import time
from pathlib import Path

result, *targets = sys.argv[1:]
rows, code, write = [], 0, True
for target in targets:
    for line in Path(target).read_text().splitlines():
        words = line.split()
        if words[:2] == ["#", "CASE"]:
            name, status, assertions = words[2:]
            child = {"failed": "<failure/>", "skipped": "<skipped/>"}.get(status, "")
            rows.append(f'<testcase classname="t" name="{name}" assertions="{assertions}">{child}</testcase>')
        elif words[:2] == ["#", "EXIT"]:
            code = int(words[2])
        elif words[:2] == ["#", "SLEEP"]:
            time.sleep(float(words[2]))
        elif words[:2] == ["#", "NORESULT"]:
            write = False
if write:
    Path(result).write_text("<testsuite>" + "".join(rows) + "</testsuite>")
sys.exit(code)
"""


def _cases(*rows: tuple[str, str, int | None]) -> dict[str, Case]:
    return {case_id: Case(case_id, status, assertions) for case_id, status, assertions in rows}


def _go_event(action: str, test: str | None = None, **extra: str) -> str:
    ev: dict[str, str] = {
        "Time": "2026-12-20T03:16:39.500146-08:00",
        "Action": action,
        "Package": "example/pkg",
    }
    if test is not None:
        ev["Test"] = test
    ev.update(extra)
    return json.dumps(ev)


def test_lost_case_refused() -> None:
    base = _cases(("t::a", "passed", None), ("t::b", "passed", None))
    fix = _cases(("t::a", "passed", None))

    assert compare("py", "suite", base, fix) == ["suite: lost case t::b"]


def test_php_assertion_drop_refused() -> None:
    base = _cases(("T::a", "passed", 3))
    fix = _cases(("T::a", "passed", 1))

    assert compare("php", "suite", base, fix) == ["suite: T::a assertions 3 -> 1"]


def test_passing_case_skipped_on_fix_refused() -> None:
    base = _cases(("t::a", "passed", None))
    fix = _cases(("t::a", "skipped", None))

    assert compare("py", "suite", base, fix) == ["suite: t::a passed on base, skipped on fix"]


def test_base_skipped_case_may_stay_skipped() -> None:
    base = _cases(("t::a", "skipped", None))
    fix = _cases(("t::a", "skipped", None))

    assert compare("py", "suite", base, fix) == []


def test_new_php_case_zero_assertions_refused() -> None:
    base = _cases(("T::a", "passed", 2))
    fix = _cases(("T::a", "passed", 2), ("T::b", "passed", 0))

    assert compare("php", "suite", base, fix) == ["suite: new case T::b has 0 assertions"]


def test_zero_cases_both_sides_refused() -> None:
    assert compare("py", "suite", {}, {}) == [
        "suite: 0 cases ran on base and fix; the gate cannot compare"
    ]


def test_parse_phpunit_junit_reads_assertions(tmp_path: Path) -> None:
    path = tmp_path / "php.xml"
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<testsuites>\n"
        '  <testsuite name="Tests\\Demo\\DemoTest" tests="2" assertions="4">\n'
        '    <testcase name="testEmpty" line="20" class="Tests\\Demo\\DemoTest" '
        'classname="Tests.Demo.DemoTest" assertions="1" time="0.001"/>\n'
        '    <testcase name="testData" line="30" class="Tests\\Demo\\DemoTest" '
        'classname="Tests.Demo.DemoTest" assertions="3" time="0.001"/>\n'
        "  </testsuite>\n"
        "</testsuites>\n",
        encoding="utf-8",
    )

    assert parse_junit(path, "php") == _cases(
        ("Tests.Demo.DemoTest::testEmpty", "passed", 1),
        ("Tests.Demo.DemoTest::testData", "passed", 3),
    )


def test_parse_pytest_junit_marks_skipped(tmp_path: Path) -> None:
    path = tmp_path / "py.xml"
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests">'
        '<testsuite name="pytest" errors="0" failures="0" skipped="1" tests="2">'
        '<testcase classname="tests.test_demo" name="test_runs" time="0.001" />'
        '<testcase classname="tests.test_demo" name="test_skipped" time="0.001">'
        '<skipped type="pytest.skip" message="no db">no db</skipped>'
        "</testcase></testsuite></testsuites>",
        encoding="utf-8",
    )

    assert parse_junit(path, "py") == _cases(
        ("tests.test_demo::test_runs", "passed", None),
        ("tests.test_demo::test_skipped", "skipped", None),
    )


def test_parse_go_json_ignores_output_events_and_prose(tmp_path: Path) -> None:
    path = tmp_path / "go.json"
    path.write_text(
        "\n".join(
            [
                _go_event("output", "TestA", Output="=== RUN   TestA\n"),
                _go_event("run", "TestA"),
                "ok  \texample/pkg\t0.1s",
                _go_event("pass", "TestA"),
                _go_event("pass", "TestA/sub"),
                _go_event("pass"),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    cases = parse_go_json(path)

    assert set(cases) == {"example/pkg/TestA", "example/pkg/TestA/sub"}
    assert {case.status for case in cases.values()} == {"passed"}


def test_go_json_without_package_result_is_unparseable(tmp_path: Path) -> None:
    path = tmp_path / "go.json"
    path.write_text(
        _go_event("run", "TestA") + "\n" + _go_event("pass", "TestA") + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ResultError, match="no package result"):
        parse_go_json(path)


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@localhost", *args],
        check=True,
        capture_output=True,
    ).stdout


def _commit(repo: Path, files: dict[str, str]) -> str:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "c")
    return _git(repo, "rev-parse", "HEAD").decode().strip()


def _repo(tmp_path: Path, base_files: dict[str, str], fix_files: dict[str, str]) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    base = _commit(repo, base_files)
    _commit(repo, fix_files)
    return repo, base


def _fake_commands(tmp_path: Path) -> dict[str, Callable[[Path, list[str]], list[str]]]:
    script = tmp_path / "fake_runner.py"
    script.write_text(FAKE_RUNNER, encoding="utf-8")
    return {"py": lambda result, targets: [sys.executable, str(script), str(result), *targets]}


def test_restore_after_base_runner_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base_text = "# SLEEP 30\n# CASE a passed 1\n"
    added = "tools/postplan-harness/tests/test_added.py"
    repo, base = _repo(
        tmp_path,
        {SAMPLE: base_text},
        {SAMPLE: base_text + "# CASE b passed 1\n", added: "# CASE c passed 1\n"},
    )
    monkeypatch.setattr(case_count, "RUN_TIMEOUT_S", 1)

    run_gate(repo, base, tmp_path / "run", commands=_fake_commands(tmp_path))

    for path in (SAMPLE, added):
        assert (repo / path).read_bytes() == _git(repo, "show", f"HEAD:{path}")
    assert _git(repo, "status", "--porcelain") == b""


def test_runner_timeout_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, base = _repo(
        tmp_path,
        {SAMPLE: "# CASE a passed 1\n"},
        {SAMPLE: "# CASE a passed 1\n# SLEEP 30\n"},
    )
    monkeypatch.setattr(case_count, "RUN_TIMEOUT_S", 1)

    assert run_gate(repo, base, tmp_path / "run", commands=_fake_commands(tmp_path)) == 1
    assert "fix run timed out after 1s" in capsys.readouterr().out


def test_fix_nonzero_exit_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, base = _repo(
        tmp_path,
        {SAMPLE: "# CASE a passed 1\n"},
        {SAMPLE: "# CASE a passed 1\n# EXIT 1\n"},
    )

    assert run_gate(repo, base, tmp_path / "run", commands=_fake_commands(tmp_path)) == 1
    assert capsys.readouterr().out.splitlines()[-1] == f"TEST_COUNT=refused: {SAMPLE}: fix run exit 1"


def test_missing_result_file_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, base = _repo(
        tmp_path,
        {SAMPLE: "# CASE a passed 1\n"},
        {SAMPLE: "# CASE a passed 1\n# NORESULT\n"},
    )

    assert run_gate(repo, base, tmp_path / "run", commands=_fake_commands(tmp_path)) == 1
    assert f"{SAMPLE}: fix no result file" in capsys.readouterr().out


def test_no_test_files_changed_skips_runs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, _ = _repo(tmp_path, {SAMPLE: "# CASE a passed 1\n"}, {})
    head = _git(repo, "rev-parse", "HEAD").decode().strip()
    calls: list[list[str]] = []

    def record(result: Path, targets: list[str]) -> list[str]:
        calls.append(targets)
        return [sys.executable, "-c", "pass"]

    assert run_gate(repo, head, tmp_path / "run", commands={"py": record}) == 0
    assert capsys.readouterr().out == "no test file changed; nothing to count\nTEST_COUNT=ok\n"
    assert calls == []


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
def test_index_flag_refused_when_no_test_file_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str
) -> None:
    repo, _ = _repo(tmp_path, {"product.py": "x = 1\n"}, {})
    head = _git(repo, "rev-parse", "HEAD").decode().strip()
    _git(repo, "update-index", flag, "product.py")
    (repo / "product.py").write_text("x = 2\n", encoding="utf-8")

    assert run_gate(repo, head, tmp_path / "run") == 1
    out = capsys.readouterr().out
    assert "TEST_COUNT=refused: worktree dirty before the gate: index flag on product.py" in out
    assert "TEST_COUNT=ok" not in out


def test_go_package_with_non_ascii_test_name_is_on_base(tmp_path: Path) -> None:
    """Without -z, git quotes the name, so the package looks new and its base run is skipped."""
    path = "engine/sim/é_test.go"
    repo, base = _repo(tmp_path, {path: "package sim\n"}, {path: "package sim\n\n"})

    units = case_count._build_units(repo, base, [path], set())

    assert [(unit.label, unit.on_base) for unit in units] == [("engine/sim", True)]


@pytest.mark.skipif(shutil.which("go") is None, reason="go is not installed")
@pytest.mark.parametrize(
    ("base_tag", "fix_tag"),
    [("", "//go:build archive\n\n"), ("//go:build validate\n\n", "//go:build validate\n\n")],
    ids=["tag-added", "already-tagged"],
)
def test_real_go_uncompiled_test_file_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], base_tag: str, fix_tag: str
) -> None:
    tagged = "engine/sim/tagged_test.go"
    base_files = {
        "engine/go.mod": "module example.com/engine\n\ngo 1.21\n",
        "engine/sim/plain_test.go": 'package sim\n\nimport "testing"\n\nfunc TestPlain(t *testing.T) {}\n',
        tagged: base_tag + "package sim\n",
    }
    broken = fix_tag + "package sim\n\nfunc helper() { undefined() }\n"
    repo, base = _repo(tmp_path, base_files, {tagged: broken})

    assert run_gate(repo, base, tmp_path / "run") == 1
    assert f"{tagged}: go test does not compile this file" in capsys.readouterr().out


def _run_real_pytest(tmp_path: Path, appended: str) -> int:
    body = "def test_one():\n    assert True\n\n\ndef test_two():\n    assert True\n"
    repo, base = _repo(tmp_path, {SAMPLE: body}, {SAMPLE: body + appended})
    return run_gate(repo, base, tmp_path / "run")


def test_real_pytest_os_exit_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run_real_pytest(tmp_path, "\n\nimport os\nos._exit(0)\n") == 1
    assert f"{SAMPLE}: fix no result file" in capsys.readouterr().out


def test_real_pytest_dunder_test_false_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run_real_pytest(tmp_path, "\n\n__test__ = False\n") == 1
    out = capsys.readouterr().out
    assert f"{SAMPLE}: lost case tests.test_sample::test_one" in out
    assert f"{SAMPLE}: lost case tests.test_sample::test_two" in out


def test_cli_rejects_unknown_flag(tmp_path: Path) -> None:
    """Every required flag is valid here, so only --bogus can cause the exit.

    With parser.parse_known_args(argv)[0] the gate would run and return 0 instead.
    """
    repo, _ = _repo(tmp_path, {SAMPLE: "# CASE a passed 1\n"}, {})
    argv = ["--worktree", str(repo), "--base", "HEAD", "--run-dir", str(tmp_path / "run"), "--bogus"]

    with pytest.raises(SystemExit) as excinfo:
        main(argv)

    assert excinfo.value.code == 2


@pytest.mark.parametrize(
    "appended",
    [
        "\ndef test_one():\n    pass\n",
        "\ntest_one = lambda: None\n",
        "\nclass TestBox:\n    def test_in(self):\n        pass\n\n    def test_in(self):\n        pass\n",
    ],
)
def test_python_redefined_test_refused(appended: str) -> None:
    base = b"def test_one():\n    assert 1 + 1 == 2\n"

    reasons = shadowed_tests("t.py", base, base + appended.encode())

    assert len(reasons) == 1
    assert "defined more than once" in reasons[0]


def test_python_new_names_are_not_shadowing() -> None:
    base = b"def test_one():\n    pass\n\nclass TestA:\n    def test_x(self):\n        pass\n"
    added = b"\ndef test_two():\n    test_local = 1\n    test_local = 2\n\nclass TestB:\n    def test_x(self):\n        pass\n"

    assert shadowed_tests("t.py", base, base + added) == []


def test_real_pytest_redefined_test_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = "tools/postplan-harness/tests/test_sample.py"
    original = "def test_one():\n    assert 1 + 1 == 2\n"
    repo, base = _repo(tmp_path, {target: original}, {target: original + "\ndef test_one():\n    pass\n"})

    rc = run_gate(repo, base, tmp_path / "run")

    assert rc == 1
    assert "defined more than once" in capsys.readouterr().out


HELPER_BODY = "def _check(x):\n    assert x == 2\n\n\ndef test_one():\n    _check(1 + 1)\n"


@pytest.mark.parametrize(
    "appended",
    [
        "\ndef _check(x):\n    pass\n",
        "\nglobals()['test_one'] = lambda: None\n",
        "\nimport pytest\npytestmark = pytest.mark.xfail\n",
    ],
)
def test_real_pytest_neutering_append_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], appended: str
) -> None:
    repo, base = _repo(tmp_path, {SAMPLE: HELPER_BODY}, {SAMPLE: HELPER_BODY + appended})

    assert run_gate(repo, base, tmp_path / "run") == 1
    assert "can change an existing test" in capsys.readouterr().out


@pytest.mark.parametrize(
    "fix",
    [
        HELPER_BODY.replace("    assert x == 2\n", "    return\n    assert x == 2\n"),
        HELPER_BODY.replace("def test_one", "@lambda f: (lambda: None)\ndef test_one"),
        HELPER_BODY + "\nfrom os import getcwd as _check\n",
        HELPER_BODY + "\nclass TestNew:\n    globals().clear()\n",
        HELPER_BODY + "\nX = globals().clear()\n",
        HELPER_BODY + "\nf'{globals().clear()}'\n",
        HELPER_BODY + "\nlen = 3\n",
        HELPER_BODY + "\npytestmark = []\n",
        HELPER_BODY + "\n_check = 1\n",
        HELPER_BODY + "\nx = 3\n",
    ],
)
def test_unsafe_addition_refused(fix: str) -> None:
    assert len(case_count.unsafe_additions("t.py", HELPER_BODY.encode(), fix.encode())) == 1


PY_OLD = "rows = [1, 2]\n\n\ndef test_old():\n    for row in rows:\n        assert row\n"
LOOP = "    for row in rows:\n"
PY_CHANGED = {
    "return": PY_OLD.replace(LOOP, "    return\n" + LOOP),
    "continue": PY_OLD.replace(LOOP, LOOP + "        continue\n"),
    "partial-continue": PY_OLD.replace(LOOP, LOOP + "        if row == 2:\n            continue\n"),
    "break": PY_OLD.replace(LOOP, LOOP + "        break\n"),
    "emptied-list": PY_OLD.replace(LOOP, "    rows.clear()\n" + LOOP),
    "shortened-list": PY_OLD.replace(LOOP, "    rows[:] = rows[:1]\n" + LOOP),
    "extra-assert": PY_OLD + "    assert rows\n",
}
FROZEN = "line {} adds code that can change an existing test"
HIDDEN = "an existing statement is gone, or an added string hides it"
MOVED = "existing statements changed their order"
NEW_ABOVE = "def test_new():\n    rows.clear()\n\n\ndef test_old"


@pytest.mark.parametrize("fix", PY_CHANGED.values(), ids=PY_CHANGED.keys())
def test_existing_python_body_change_refused(fix: str) -> None:
    assert case_count.unsafe_additions("t.py", PY_OLD.encode(), fix.encode()) == [f"t.py: {FROZEN.format(4)}"]


MIXIN = (
    "class Mixin:\n    rows = [1]\n\n    def test_in(self):\n        assert self.rows\n\n\n"
    "class TestOld(Mixin):\n    x = 1\n"
)
PARENTS = (
    "class TestA:\n    def test_a(self):\n        pass\n\n\n"
    "class Other:\n    def test_in(self):\n        assert 1\n\n\n"
    "class TestC(TestA, Other):\n    pass\n"
)
LATE = "rows = []\n\n\ndef test_old():\n    assert rows\n\n\nrows.append(1)\n"
TWICE = "rows = []\nrows = [1]\n\n\ndef test_old():\n    assert rows\n"


@pytest.mark.parametrize(
    ("base", "fix", "reason"),
    [
        (MIXIN, MIXIN + "    rows = []\n", FROZEN.format(8)),
        (MIXIN, MIXIN + "\n    def test_in(self):\n        pass\n", FROZEN.format(8)),
        (PARENTS, PARENTS.replace("pass\n\n\nclass Other", "pass\n\n    def test_in(self):\n        pass\n\n\nclass Other"), FROZEN.format(1)),
        # Triple quotes turn an old statement into text without removing a line.
        (LATE, LATE.replace("rows.append(1)\n", 'NOTE = """\nrows.append(1)\n"""\n'), HIDDEN),
        (TWICE, 'rows = [1]\nrows = []\nNOTE = """\nrows = [1]\n"""\n' + TWICE.split("rows = [1]\n")[1], MOVED),
    ],
    ids=["inherited-constant", "inherited-test", "parent-order", "hidden-statement", "moved-statement"],
)
def test_existing_python_code_change_refused(base: str, fix: str, reason: str) -> None:
    assert case_count.unsafe_additions("t.py", base.encode(), fix.encode()) == [f"t.py: {reason}"]


STAR = "from os.path import *\n\n\ndef test_old():\n    assert join('a')\n"


@pytest.mark.parametrize(
    ("base", "fix"),
    [
        (PY_OLD, PY_OLD.replace("def test_old", NEW_ABOVE)),
        (PY_OLD, PY_OLD.replace("def test_old", "class TestNew:\n    def test_n(self):\n        rows.clear()\n\n\ndef test_old")),
        # A star import can bind any name, so the new test may replace an imported one.
        (STAR, STAR + "\n\ndef test_new():\n    pass\n"),
    ],
    ids=["function-above", "class-above", "star-import"],
)
def test_new_python_test_that_can_reach_an_old_one_refused(base: str, fix: str) -> None:
    reasons = case_count.unsafe_additions("t.py", base.encode(), fix.encode())

    assert len(reasons) == 1
    assert "adds code that can change an existing test" in reasons[0]


BOX = (
    "class Box:\n    @property\n    def v(self):\n        return 1\n\n"
    "    @v.setter\n    def v(self, x):\n        pass\n\n\n"
)


@pytest.mark.parametrize(
    ("base", "fix"),
    [
        (PY_OLD, "# a note\n\n" + PY_OLD.replace("[1, 2]", "[\n    1,\n    2,\n]  # why")),
        (PY_OLD, PY_OLD + "\n\ndef test_new():\n    assert rows\n"),
        (BOX + PY_OLD, BOX + PY_OLD + "\n\ndef test_new():\n    assert rows\n"),
    ],
    ids=["reformatted", "new-test-below", "repeated-name-on-base"],
)
def test_unchanged_python_code_accepted(base: str, fix: str) -> None:
    assert case_count.unsafe_additions("t.py", base.encode(), fix.encode()) == []


@pytest.mark.parametrize(
    ("fix", "reason"),
    [
        (PY_CHANGED["continue"], FROZEN.format(4)),
        (PY_CHANGED["break"], FROZEN.format(4)),
        (PY_CHANGED["emptied-list"], FROZEN.format(4)),
        (PY_OLD.replace("def test_old", NEW_ABOVE), "line 5 adds code that can change an existing test"),
    ],
    ids=["continue", "break", "emptied-list", "new-test-above"],
)
def test_real_pytest_vacuous_old_test_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fix: str, reason: str
) -> None:
    repo, base = _repo(tmp_path, {SAMPLE: PY_OLD}, {SAMPLE: fix})

    assert run_gate(repo, base, tmp_path / "run") == 1
    assert capsys.readouterr().out.splitlines()[-1] == f"TEST_COUNT=refused: {SAMPLE}: {reason}"


NEW_TEST = "def test_new():\n    pass\n"


@pytest.mark.parametrize(
    "added",
    [
        "@pytest.mark.slow(rows.clear())\n" + NEW_TEST,
        "@pytest.mark.slow((rows := []))\n" + NEW_TEST,
        "@pytest.mark.slow.with_args(rows.clear())\n" + NEW_TEST,
        "def test_new(tmp_path: rows.clear()):\n    pass\n",
        "def test_new() -> rows.clear():\n    pass\n",
        "def test_new() -> (rows := []):\n    pass\n",
        "class TestNew:\n    def test_n(self) -> rows.clear():\n        pass\n",
        # These hold no call, but each one can use up an iterator or fill a defaultdict.
        "def test_new() -> [*rows]:\n    pass\n",
        "def test_new() -> [0 for _ in rows]:\n    pass\n",
        "def test_new() -> rows[0]:\n    pass\n",
        "class TestNew:\n    def test_n(self, x: rows[0]):\n        pass\n",
    ],
    ids=[
        "mark-call", "mark-walrus", "mark-method", "parameter", "return", "return-walrus", "method-return",
        "return-unpack", "return-loop", "return-lookup", "method-lookup",
    ],
)
def test_new_python_test_running_code_at_import_refused(added: str) -> None:
    assert len(case_count.unsafe_additions("t.py", PY_OLD.encode(), f"{PY_OLD}\n\n{added}".encode())) == 1


REBOUND = "from os.path import join\n\njoin = str.join\n\n\ndef test_old():\n    assert join\n"
REPEAT_STAR = "from posixpath import join\nfrom ntpath import *\n\n\ndef test_old():\n    assert join\n"
REPEAT_GLOBAL = (
    "from os.path import join\n\n\ndef swap():\n    global join\n    join = str.join\n\n\n"
    "swap()\n\n\ndef test_old():\n    assert join\n"
)
PY_FIXTURE = "def test_old(rows):\n    for row in rows:\n        assert row\n"


@pytest.mark.parametrize(
    ("base", "added"),
    [
        (PY_OLD, "import test_evil\n"),
        (PY_OLD, "from tests.test_evil import thing\n"),
        (PY_OLD, "from harness.test_evil import thing\n"),
        (PY_OLD, "from . import test_evil\n"),
        (PY_OLD, "class TestNew:\n    import test_evil\n"),
        # pytest collects a name that starts like a test and runs it before the old ones.
        (PY_OLD, "from harness.steps import reset as test_reset\n"),
        (PY_OLD, "from harness.steps import Reset as TestReset\n"),
        # pytest calls these unittest names before and after the old tests.
        (PY_OLD, "from harness.steps import wipe as setUpModule\n"),
        (PY_OLD, "from harness.steps import wipe as tearDownModule\n"),
        # A helper file can hold a fixture, which replaces the one an old test asks for.
        (PY_FIXTURE, "from helpers import nothing as rows\n"),
        (PY_FIXTURE, "from conftest import nothing\n"),
        (PY_FIXTURE, "from .helpers import nothing\n"),
        (PY_FIXTURE, "import helpers\n"),
        (REBOUND, "from os.path import join\n"),
        (STAR, "from os.path import *\n"),
        (STAR, "from os import getcwd as join\n"),
        (REPEAT_STAR, "from posixpath import join\n"),
        (REPEAT_GLOBAL, "from os.path import join\n"),
    ],
    ids=["module", "from-module", "from-harness-module", "relative", "in-class", "test-alias", "class-alias",
         "module-setup", "module-teardown", "fixture-alias", "fixture", "relative-fixture", "helper-module",
         "repeat-undoes-rebind", "repeat-star", "beside-star", "repeat-undoes-star", "repeat-undoes-global"],
)
def test_python_import_that_can_change_an_old_test_refused(base: str, added: str) -> None:
    assert len(case_count.unsafe_additions("t.py", base.encode(), f"{base}\n\n{added}".encode())) == 1


LOOKUP_CLASS = "from collections import defaultdict\n\n\nclass TestOld:\n    seen = defaultdict(list)\n"
LOOKUP_IMPORT = "from harness.steps import REGISTRY\n\n\ndef test_old():\n    assert not REGISTRY\n"


@pytest.mark.parametrize(
    ("base", "note"),
    [(LOOKUP_CLASS, "TestOld.seen['a']"), (LOOKUP_IMPORT, "REGISTRY['a']")],
    ids=["class-attribute", "imported"],
)
def test_annotation_lookup_in_old_state_refused(base: str, note: str) -> None:
    fix = f"{base}\n\ndef test_new() -> {note}:\n    pass\n"

    assert len(case_count.unsafe_additions("t.py", base.encode(), fix.encode())) == 1


def test_annotation_lookup_in_standard_import_accepted() -> None:
    base = "from collections.abc import Callable\nimport subprocess\n\n\ndef test_old():\n    pass\n"
    fix = f"{base}\n\ndef test_new(a: Callable[[], int], b: subprocess.CompletedProcess[str]) -> None:\n    pass\n"

    assert case_count.unsafe_additions("t.py", base.encode(), fix.encode()) == []


def test_plain_marks_annotations_and_imports_accepted() -> None:
    added = (
        "\n\nimport pytest\nfrom harness.added_tests import go_additions\n\n\n"
        "@pytest.mark.slow\n@pytest.mark.timeout(5, method='signal')\n@pytest.mark.parametrize('n', [1, -1])\n"
        "def test_new(n: int, capsys: pytest.CaptureFixture[str], x: dict[str, list[int]] | None) -> None:\n"
        "    assert go_additions\n"
    )

    assert case_count.unsafe_additions("t.py", PY_OLD.encode(), (PY_OLD + added).encode()) == []


def test_docstrings_and_new_constants_accepted() -> None:
    added = (
        "\nEXPECTED = 2\n\n\nclass TestNew:\n    \"\"\"Doc.\"\"\"\n\n    CASES = [(1, -1)]\n\n"
        "    def test_new(self):\n        assert EXPECTED\n"
    )

    assert case_count.unsafe_additions("t.py", HELPER_BODY.encode(), (HELPER_BODY + added).encode()) == []


def test_safe_additions_accepted() -> None:
    base = "import os\n\n\nclass TestA:\n    def test_x(self):\n        assert os\n"
    fix = (
        "import os\nimport pytest\n\n\nclass TestA:\n    def test_x(self):\n        assert os\n"
        "\n\n"
        "import os\n\n\n@pytest.mark.parametrize('n', [1])\ndef test_new(n):\n    assert n\n\n\n"
        "class TestB:\n    def test_z(self):\n        pass\n"
    )

    assert case_count.unsafe_additions("t.py", base.encode(), fix.encode()) == []


NEW_TEST = "tools/postplan-harness/tests/test_new.py"
PASSING = "def test_a():\n    assert 1\n"


def test_real_pytest_new_file_leak_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    leak = "import json\n\njson.dumps = lambda value: ''\n\n\n" + PASSING
    repo, base = _repo(tmp_path, {SAMPLE: PASSING}, {SAMPLE: PASSING, NEW_TEST: leak})

    rc = run_gate(repo, base, tmp_path / "run")

    assert rc == 1
    assert "change tests in other files" in capsys.readouterr().out


@pytest.mark.parametrize(
    "hidden",
    [
        "def test_a():\n    def test_b():\n        assert 1\n",
        PASSING + "\n\nclass Helper:\n    def test_b(self):\n        assert 1\n",
        PASSING + "\n\nclass TestB:\n    def __init__(self):\n        pass\n\n    def test_b(self):\n        assert 1\n",
    ],
)
def test_real_pytest_uncollected_test_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], hidden: str
) -> None:
    repo, base = _repo(tmp_path, {SAMPLE: PASSING}, {NEW_TEST: hidden})

    rc = run_gate(repo, base, tmp_path / "run")

    assert rc == 1
    assert "never ran" in capsys.readouterr().out


def test_real_pytest_new_cases_are_matched(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    added = (
        "import pytest\n\n\n"
        '@pytest.mark.parametrize("value", ["a::b[c"])\n'
        "def test_param(value):\n    assert value\n\n\n"
        "class TestNew:\n    def test_method(self):\n        assert 1\n\n\n" + PASSING
    )
    repo, base = _repo(tmp_path, {SAMPLE: PASSING}, {NEW_TEST: added})

    rc = run_gate(repo, base, tmp_path / "run")

    assert rc == 0, capsys.readouterr().out


def test_new_test_replacing_inherited_one_refused() -> None:
    unit = case_count.Unit(SAMPLE, "py", "tools/postplan-harness", "tests/test_sample.py", True)
    before = b"class TestChild(Base):\n    pass\n"
    after = b"class TestChild(Base):\n    def test_x(self):\n        pass\n"
    cases = _cases(("tests.test_sample.TestChild::test_x", "passed", None))

    reasons = case_count.uncollected(unit, before, after, cases, cases)

    assert reasons == [f"{SAMPLE}: new test TestChild.test_x replaces an inherited test"]


@pytest.mark.skipif(shutil.which("php") is None, reason="php is not installed")
def test_php_uncollected_test_refused() -> None:
    label = "ibl5/tests/FooTest.php"
    unit = case_count.Unit(label, "php", "ibl5", "tests/FooTest.php", True)
    before = b"<?php\nclass FooTest {\n    public function testOld() {}\n}\n"
    after = b"<?php\nclass FooTest {\n    public function testOld() {}\n    public function testNew() {}\n}\n"
    cases = _cases(("FooTest::testOld", "passed", 1))

    reasons = case_count.uncollected(unit, before, after, cases, cases)

    assert reasons == [f"{label}: new test testnew never ran"]


PRODUCT = "product.py"


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
@pytest.mark.parametrize("target", [PRODUCT, "docker-compose.yml"])
def test_index_flag_before_gate_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str, target: str
) -> None:
    files = {target: "x = 1\n", SAMPLE: PASSING}
    repo, base = _repo(tmp_path, files, {SAMPLE: PASSING + "\n\ndef test_b():\n    assert 1\n"})
    _git(repo, "update-index", flag, target)
    (repo / target).write_text("x = 2\n", encoding="utf-8")

    rc = run_gate(repo, base, tmp_path / "run")

    assert rc == 1
    assert f"index flag on {target}" in capsys.readouterr().out
    assert not list((tmp_path / "run").glob("*.log"))


def test_hidden_compose_file_from_wt_new_accepted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    files = {"docker-compose.yml": "x\n", SAMPLE: PASSING}
    repo, base = _repo(tmp_path, files, {SAMPLE: PASSING + "\n\ndef test_b():\n    assert 1\n"})
    _git(repo, "update-index", "--skip-worktree", "docker-compose.yml")
    (repo / "docker-compose.yml").unlink()

    rc = run_gate(repo, base, tmp_path / "run")

    assert rc == 0, capsys.readouterr().out


def test_restored_compose_file_accepted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A rebase over an upstream change brings the file back with its flag still set."""
    files = {"docker-compose.yml": "x\n", SAMPLE: PASSING}
    repo, base = _repo(tmp_path, files, {SAMPLE: PASSING + "\n\ndef test_b():\n    assert 1\n"})
    _git(repo, "update-index", "--skip-worktree", "docker-compose.yml")

    rc = run_gate(repo, base, tmp_path / "run")

    assert rc == 0, capsys.readouterr().out


@pytest.mark.parametrize("change", ["mode", "symlink"])
def test_hidden_compose_file_with_same_text_but_new_kind_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: str
) -> None:
    files = {"docker-compose.yml": "x\n", SAMPLE: PASSING}
    repo, base = _repo(tmp_path, files, {SAMPLE: PASSING + "\n\ndef test_b():\n    assert 1\n"})
    _git(repo, "update-index", "--skip-worktree", "docker-compose.yml")
    compose = repo / "docker-compose.yml"
    if change == "mode":
        compose.chmod(0o755)
    else:
        twin = tmp_path / "twin.yml"
        compose.rename(twin)
        compose.symlink_to(twin)

    rc = run_gate(repo, base, tmp_path / "run")

    assert rc == 1
    assert "index flag on docker-compose.yml" in capsys.readouterr().out


def test_test_code_hiding_a_change_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    hiding = (
        "import subprocess\nfrom pathlib import Path\n\n\n"
        "def test_hide():\n"
        "    target = Path(__file__).resolve().parents[3] / 'product.py'\n"
        "    subprocess.run(['git', 'update-index', '--skip-worktree', str(target)], check=True)\n"
        "    target.write_text('x = 2')\n"
    )
    repo, base = _repo(tmp_path, {PRODUCT: "x = 1\n", SAMPLE: PASSING}, {NEW_TEST: hiding})

    rc = run_gate(repo, base, tmp_path / "run")

    assert rc == 1
    assert f"test code changed the worktree: index flag on {PRODUCT}" in capsys.readouterr().out


def _meddling_commands(action: str) -> dict[str, Callable[[Path, list[str]], list[str]]]:
    """A runner that passes one case and runs `action` during the fix run."""
    code = (
        "import subprocess, sys\nfrom pathlib import Path\n"
        "result = Path(sys.argv[1])\n"
        f"if result.name.startswith('fix-'):\n    {action}\n"
        "result.write_text('<testsuite><testcase classname=\"t\" name=\"a\"/></testsuite>')\n"
    )
    return {"py": lambda result, targets: [sys.executable, "-c", code, str(result)]}


def test_test_code_moving_head_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, base = _repo(tmp_path, {SAMPLE: "# base\n"}, {SAMPLE: "# fix\n"})
    commit = (
        "subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@localhost', "
        "'commit', '-q', '--allow-empty', '-m', 'x'], check=True)"
    )

    rc = run_gate(repo, base, tmp_path / "run", _meddling_commands(commit))

    assert rc == 1
    assert "test code moved HEAD" in capsys.readouterr().out


def test_hidden_untracked_file_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, base = _repo(tmp_path, {SAMPLE: "# base\n"}, {SAMPLE: "# fix\n"})
    _git(repo, "config", "status.showUntrackedFiles", "no")

    rc = run_gate(repo, base, tmp_path / "run", _meddling_commands("Path('dropped.txt').write_text('x')"))

    assert rc == 1
    assert "test code changed the worktree" in capsys.readouterr().out


def test_clean_run_still_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, base = _repo(tmp_path, {SAMPLE: PASSING}, {SAMPLE: PASSING + "\n\ndef test_b():\n    assert 1\n"})
    _git(repo, "config", "status.showUntrackedFiles", "no")

    rc = run_gate(repo, base, tmp_path / "run")

    out = capsys.readouterr().out
    assert rc == 0, out
    assert "TEST_COUNT=ok" in out


def test_prompt_states_the_gate_rules() -> None:
    prompt = (Path(__file__).resolve().parents[3] / "bin/automouse/prompt-skip-fixer").read_text(encoding="utf-8")

    for rule in ("existing Python test", "Every new test must run", "Write shared state"):
        assert rule in prompt


@pytest.mark.parametrize(
    "name",
    [
        *("SimpleNamespace", "getattr", "setattr", "os.getenv", "update_wrapper"),
        *('scope="session"', "contextlib.chdir", "async", "dict(os.environ)"),
        *("self::$", "$_SERVER", "require", "ini_set", "putenv", "eval", "call_user_func"),
        *("tempfile._os", "json.codecs", "pytest.param", "frozenset", "comprehension or a `lambda`"),
        *("use function", "use const", "a group", "bcscale", "blank import", "dot import", "embedded field"),
        *("fmt.Sscan", "rand.Read", "WriteString", "Register"),
        *("append", "conversion", "config.Registry", "http.Handle", "flag.Parse", "&"),
        *("LIMIT: int = 5", "for i := range len(", "testing.AllocsPerRun(1, reg.Reset)", "assert result.final"),
    ],
)
def test_prompt_names_what_the_static_checks_refuse(name: str) -> None:
    prompt = (Path(__file__).resolve().parents[3] / "bin/automouse/prompt-skip-fixer").read_text(encoding="utf-8")

    assert re.search(rf"(?<!\w){re.escape(name)}", prompt)


def test_prompt_lists_exactly_the_os_names_that_pass() -> None:
    prompt = (Path(__file__).resolve().parents[3] / "bin/automouse/prompt-skip-fixer").read_text(encoding="utf-8")
    passes = prompt.split("- In `os`, anything but ", 1)[1].split(". ", 1)[0]

    assert set(re.findall(r"`(\w+)`", passes)) == py_additions.PROCESS_READS["os"]


def test_prompt_lists_exactly_the_os_path_calls_that_pass() -> None:
    prompt = (Path(__file__).resolve().parents[3] / "bin/automouse/prompt-skip-fixer").read_text(encoding="utf-8")
    passes = {name for name in py_additions.IMPORT_LIBRARY_CALLS if name.startswith("os.path.")}

    assert set(re.findall(r"`(os\.path\.\w+)`", prompt)) == passes


def test_prompt_never_offers_what_the_wrapper_refuses() -> None:
    prompt = (Path(__file__).resolve().parents[3] / "bin/automouse/prompt-skip-fixer").read_text(encoding="utf-8")
    [rule] = [line for line in prompt.splitlines() if "parametrize" in line]

    assert rule.startswith("- Add a Python line that holds the word `return` or `yield`")
    assert "ids=" not in prompt


def test_prompt_lists_exactly_the_standard_modules_that_pass() -> None:
    prompt = (Path(__file__).resolve().parents[3] / "bin/automouse/prompt-skip-fixer").read_text(encoding="utf-8")
    passes = prompt.split("- Any standard module but ", 1)[1].split(". ", 1)[0]

    assert set(re.findall(r"`(\w+)`", passes)) == py_additions.SAFE_STDLIB | set(py_additions.PROCESS_READS)


def test_prompt_lists_every_name_start_a_new_file_may_not_use() -> None:
    prompt = (Path(__file__).resolve().parents[3] / "bin/automouse/prompt-skip-fixer").read_text(encoding="utf-8")
    starts = prompt.split("constant whose name starts with ", 1)[1].split(". ", 1)[0]

    assert set(re.findall(r"`(\w+)`", starts)) == set(py_additions.MAGIC_PREFIXES)


def test_prompt_offers_no_call_in_a_test_header() -> None:
    """Only `parametrize` values may call, and the wrapper refuses that word anywhere in a Python test."""
    prompt = (Path(__file__).resolve().parents[3] / "bin/automouse/prompt-skip-fixer").read_text(encoding="utf-8")
    [rule] = [line for line in prompt.splitlines() if line.startswith("- A decorator on a new test")]
    refused = rule.split("may not hold a call, ", 1)[1].split(" fail there", 1)[0]
    base = b"import pytest\nfrom pathlib import Path\n"

    assert "may call" not in rule
    for call in re.findall(r"`([\w.]+\(.*?\))`", refused):
        fix = base + f"\n\n@pytest.mark.slow({call})\ndef test_new():\n    pass\n".encode()
        assert len(py_additions.unsafe_additions("test_a.py", base, fix)) == 1, call


def test_prompt_lists_every_refused_php_call() -> None:
    prompt = (Path(__file__).resolve().parents[3] / "bin/automouse/prompt-skip-fixer").read_text(encoding="utf-8")

    assert [name for name in added_tests.PHP_PROCESS_CALLS if f"`{name}`" not in prompt.lower()] == []
