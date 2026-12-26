"""Skip-fixer case-count gate (a-jay85/IBL5-backlog#2390)."""
from __future__ import annotations

import argparse
import ast
import builtins
import json
import os
import shutil
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from harness.added_tests import go_additions, php_additions

RUN_TIMEOUT_S = 600
CASE_ACTIONS = ("pass", "fail", "skip")
GO_STATUS = {"pass": "passed", "fail": "failed", "skip": "skipped"}


@dataclass(frozen=True)
class Case:
    case_id: str
    status: str
    assertions: int | None


class ResultError(Exception):
    """A test result file is missing, unreadable or incomplete."""


def _require_file(path: Path) -> None:
    if not path.is_file():
        raise ResultError(f"no result file: {path}")


def parse_junit(path: Path, kind: str) -> dict[str, Case]:
    _require_file(path)
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ResultError(f"unparseable result file: {path}") from exc
    cases: dict[str, Case] = {}
    for tc in root.iter("testcase"):
        cls = tc.get("classname") or tc.get("class") or ""
        case_id = f"{cls}::{tc.get('name', '')}"
        if case_id in cases:
            raise ResultError(f"duplicate case {case_id} in {path}")
        if tc.find("failure") is not None or tc.find("error") is not None:
            status = "failed"
        elif tc.find("skipped") is not None:
            status = "skipped"
        else:
            status = "passed"
        assertions = int(tc.get("assertions", "0")) if kind == "php" else None
        cases[case_id] = Case(case_id, status, assertions)
    return cases


def parse_go_json(path: Path) -> dict[str, Case]:
    _require_file(path)
    cases: dict[str, Case] = {}
    package_done = False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        action = ev.get("Action")
        if "Test" not in ev:
            if action in ("pass", "fail"):
                package_done = True
            continue
        if action not in CASE_ACTIONS:
            continue
        case_id = f"{ev.get('Package', '')}/{ev['Test']}"
        cases[case_id] = Case(case_id, GO_STATUS[action], None)
    if not package_done:
        raise ResultError(f"no package result in {path}")
    return cases


def compare(kind: str, label: str, base_cases: dict[str, Case], fix_cases: dict[str, Case]) -> list[str]:
    reasons: list[str] = []
    if not base_cases and not fix_cases:
        return [f"{label}: 0 cases ran on base and fix; the gate cannot compare"]
    for case_id, base_case in base_cases.items():
        fix_case = fix_cases.get(case_id)
        if fix_case is None:
            reasons.append(f"{label}: lost case {case_id}")
            continue
        if base_case.status == "passed" and fix_case.status != "passed":
            reasons.append(f"{label}: {case_id} passed on base, {fix_case.status} on fix")
        elif fix_case.status == "failed" or (fix_case.status == "skipped" and base_case.status != "skipped"):
            reasons.append(f"{label}: {case_id} is {fix_case.status} on fix")
        elif base_case.status == "failed" and fix_case.status == "passed":
            reasons.append(f"{label}: {case_id} failed on base and passes on fix; added tests cannot repair it")
        if kind == "php" and (fix_case.assertions or 0) < (base_case.assertions or 0):
            reasons.append(f"{label}: {case_id} assertions {base_case.assertions} -> {fix_case.assertions}")
    for case_id, case in fix_cases.items():
        if case_id in base_cases:
            continue
        if case.status != "passed":
            reasons.append(f"{label}: new case {case_id} is {case.status}")
        if kind == "php" and case.assertions == 0:
            reasons.append(f"{label}: new case {case_id} has 0 assertions")
    return reasons


def _test_bindings(source: bytes) -> Counter[tuple[str, str]]:
    """Count how often each scope binds each test name."""
    counts: Counter[tuple[str, str]] = Counter()

    def walk(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            names: list[str] = []
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names = [child.name]
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                names = [child.id]
            elif isinstance(child, ast.alias):
                names = [child.asname or child.name]
            counts.update((scope, name) for name in names if name.startswith(("test", "Test")))
            if isinstance(child, ast.ClassDef):
                walk(child, f"{scope}{child.name}.")
            elif not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                walk(child, scope)

    walk(ast.parse(source), "")
    return counts


def shadowed_tests(label: str, base_source: bytes, fix_source: bytes) -> list[str]:
    """Python keeps only the last definition, so a second one silently replaces a test."""
    base = _test_bindings(base_source)
    return [
        f"{label}: {scope}{name} is defined more than once, so one definition never runs"
        for (scope, name), count in _test_bindings(fix_source).items()
        if count > 1 and count > base[(scope, name)]
    ]


_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
# Names pytest reads as settings or hooks, so binding one changes tests that already exist.
_MAGIC_PREFIXES = ("__", "pytest", "setup", "setUp", "teardown", "tearDown")
# Modules known to hold no pytest fixture. Importing a fixture replaces the one of that name for
# every old test in the file, and a conftest or helper module does not show which names are fixtures.
# Spelled out because `sys.stdlib_module_names` needs Python 3.10.
_STDLIB = frozenset((
    "__future__", "argparse", "ast", "base64", "builtins", "collections", "concurrent", "contextlib", "copy",
    "dataclasses", "datetime", "decimal", "difflib", "enum", "errno", "fcntl", "functools", "glob", "hashlib",
    "importlib", "inspect", "io", "itertools", "json", "logging", "math", "ntpath", "operator", "os", "pathlib",
    "posixpath", "random", "re", "shlex", "shutil", "signal", "socket", "sqlite3", "stat", "string", "subprocess",
    "sys", "tempfile", "textwrap", "threading", "time", "types", "typing", "unittest", "urllib", "uuid", "zoneinfo",
))
_FIXTURE_FREE = _STDLIB | {"harness", "pytest", "runner"}


def _bound_names(body: list[ast.stmt]) -> set[str]:
    names: set[str] = set()
    for stmt in body:
        if isinstance(stmt, _DEFS):
            names.add(stmt.name)
            continue
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names.add(node.id)
            elif isinstance(node, ast.alias):
                names.add(node.asname or node.name.split(".")[0])
    return names


def _module_root(stmt: ast.Import | ast.ImportFrom, alias: ast.alias) -> str:
    """The top package of an import, or "" for a relative one."""
    if isinstance(stmt, ast.Import):
        return alias.name.split(".")[0]
    return "" if stmt.level else (stmt.module or "").split(".")[0]


def _safe_import(stmt: ast.Import | ast.ImportFrom, base: list[ast.stmt], bound: set[str]) -> bool:
    origin = (type(stmt), getattr(stmt, "module", None), getattr(stmt, "level", 0))
    seen = {
        (type(old), getattr(old, "module", None), getattr(old, "level", 0), a.name, a.asname)
        for old in base
        if isinstance(old, (ast.Import, ast.ImportFrom))
        for a in old.names
    }
    reassigned = {name for old in base for node in ast.walk(old) if isinstance(node, ast.Global) for name in node.names}
    for alias in stmt.names:
        name = alias.asname or alias.name.split(".")[0]
        if name != "*" and (*origin, alias.name, alias.asname) in seen:
            # Repeating an import undoes a later rebind of the same name, also one by a star import or `global`.
            if "*" in bound or name in reassigned or sum(name in _bound_names([old]) for old in base) > 1:
                return False
            continue
        # The new tests may need pytest itself, which the magic prefix would refuse.
        if isinstance(stmt, ast.Import) and alias.name == "pytest" and alias.asname is None:
            continue
        # The fixer can write any test file, and importing one runs its code before every old test.
        path = [*(getattr(stmt, "module", None) or "").split("."), *alias.name.split(".")]
        if any(part.startswith("test_") for part in path):
            return False
        if _module_root(stmt, alias) not in _FIXTURE_FREE:
            return False
        # pytest collects an imported function whose name starts like a test, and runs it first.
        if name.startswith((*_MAGIC_PREFIXES, "test", "Test")):
            return False
        # A star import on base can already bind this name.
        if "*" in bound or name == "*" or name in bound or name in dir(builtins):
            return False
    return True


def _is_literal(node: ast.expr) -> bool:
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError):
        return False
    return True


def _safe_statement(stmt: ast.stmt, base: list[ast.stmt], bound: set[str]) -> bool:
    """A docstring, or a literal bound to a name the existing code never binds or reads."""
    if isinstance(stmt, ast.Expr):
        return isinstance(stmt.value, ast.Constant)
    if not isinstance(stmt, ast.Assign):
        return False
    if not _is_literal(stmt.value):
        return False
    read = {
        node.id if isinstance(node, ast.Name) else node.attr
        for old in base
        for node in ast.walk(old)
        if isinstance(node, (ast.Name, ast.Attribute))
    }
    taken = bound | read | set(dir(builtins))
    # A star import can bind any name, so nothing is provably new beside one.
    return "*" not in bound and all(
        isinstance(target, ast.Name)
        and target.id not in taken
        and not target.id.startswith((*_MAGIC_PREFIXES, "test", "Test"))
        for target in stmt.targets
    )


def _plain_mark(node: ast.expr) -> bool:
    """`pytest.mark.<name>`, bare or called once on literals, so it runs no other code at import."""
    values: list[ast.expr] = []
    if isinstance(node, ast.Call):
        values = [*node.args, *(keyword.value for keyword in node.keywords)]
        node = node.func
    return (
        isinstance(node, ast.Attribute)
        and ast.unparse(node.value) == "pytest.mark"
        and all(_is_literal(value) for value in values)
    )


# Python runs an annotation at import unless the file or the version turns that off.
_ANNOTATION_NODES = (
    ast.Name, ast.Attribute, ast.Constant, ast.Subscript, ast.Tuple, ast.List, ast.BinOp, ast.BitOr, ast.Load
)


def _annotations(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.expr]:
    notes = [part.annotation for part in ast.walk(node.args) if isinstance(part, ast.arg)]
    return [note for note in [*notes, node.returns] if note is not None]


def _looked_up_names(node: ast.stmt) -> set[str]:
    """Names that an annotation in this definition indexes. Indexing a defaultdict changes it."""
    return {
        name.id
        for function in ast.walk(node)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        for note in _annotations(function)
        for part in ast.walk(note)
        if isinstance(part, ast.Subscript)
        for name in ast.walk(part.value)
        if isinstance(name, ast.Name)
    }


def _indexable_state(base: list[ast.stmt]) -> set[str]:
    """Old names that can hold state: all but functions and imports of the standard library."""
    state: set[str] = set()
    for stmt in base:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            loose = [alias for alias in stmt.names if _module_root(stmt, alias) not in _STDLIB]
            state |= {alias.asname or alias.name.split(".")[0] for alias in loose if alias.name != "pytest"}
        elif not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            state |= _bound_names([stmt])
    return state


def _safe_new_def(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> bool:
    if isinstance(node, ast.ClassDef):
        return (
            node.name.startswith("Test")
            and not (node.decorator_list or node.bases or node.keywords)
            and not _unsafe_statements([], node.body)
        )
    marks_only = all(_plain_mark(mark) for mark in node.decorator_list)
    has_defaults = bool(node.args.defaults or any(node.args.kw_defaults))
    plain_types = all(isinstance(part, _ANNOTATION_NODES) for note in _annotations(node) for part in ast.walk(note))
    return node.name.startswith("test") and marks_only and not has_defaults and plain_types


def _first_lost(base: list[ast.stmt], fix: list[ast.stmt]) -> ast.stmt | None:
    """The first old statement that the fix no longer holds, unchanged and in its old order."""
    # `in` reads the iterator up to the match, so each search starts below the last one.
    rest = map(ast.dump, fix)
    return next((old for old in base if ast.dump(old) not in rest), None)


def _unsafe_statements(base: list[ast.stmt], fix: list[ast.stmt]) -> list[ast.stmt]:
    """Return the added statements that could change what an existing test does.

    The caller has already checked that every base statement is kept.
    """
    bound = _bound_names(base)
    state = _indexable_state(base)
    old = [ast.dump(node) for node in base]
    unsafe: list[ast.stmt] = []
    for stmt in fix:
        if old and ast.dump(stmt) == old[0]:
            old.pop(0)
            continue
        if isinstance(stmt, _DEFS):
            # pytest runs a file top down, so a new test above old code can change what
            # an old test reads. A star import can bind any name, the new one included.
            safe = not old and not {stmt.name, "*"} & bound and _safe_new_def(stmt)
            safe = safe and not _looked_up_names(stmt) & state
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            safe = _safe_import(stmt, base, bound)
        else:
            safe = _safe_statement(stmt, base, bound)
        if not safe:
            unsafe.append(stmt)
    return unsafe


def unsafe_additions(label: str, base_source: bytes, fix_source: bytes) -> list[str]:
    """An existing file keeps all its code and may only gain new tests, harmless imports and constants."""
    base, fix = ast.parse(base_source).body, ast.parse(fix_source).body
    # pytest does not report how far a body ran, so no existing body may change at all.
    lost = _first_lost(base, fix)
    if lost is not None:
        return [f"{label}: old line {lost.lineno} is changed, hidden or moved, which can change an existing test"]
    return [
        f"{label}: line {stmt.lineno} adds code that can change an existing test"
        for stmt in _unsafe_statements(base, fix)
    ]


COMMANDS: dict[str, Callable[[Path, list[str]], list[str]]] = {
    "php": lambda result, targets: [
        "vendor/bin/phpunit", "--do-not-cache-result", "--log-junit", str(result), *targets
    ],
    "py": lambda result, targets: [
        sys.executable, "-m", "pytest", "-q", "-p", "no:xdist", "-p", "no:cacheprovider",
        f"--junitxml={result}", *targets
    ],
    # go has no result-file flag: run_unit sends its stdout to the result path.
    "go": lambda result, targets: ["go", "test", "-count=1", "-json", *targets],
}


@dataclass(frozen=True)
class Unit:
    label: str
    kind: str
    cwd: str
    target: str
    on_base: bool


@dataclass(frozen=True)
class RunResult:
    exit_code: int | None
    timed_out: bool
    result: Path


def classify(path: str) -> str | None:
    name = os.path.basename(path)
    if path.startswith("ibl5/tests/") and name.endswith("Test.php"):
        return "php"
    if path.startswith("tools/postplan-harness/tests/") and name.startswith("test_") and name.endswith(".py"):
        return "py"
    if path.startswith("engine/") and name.endswith("_test.go"):
        return "go"
    return None


def _git(worktree: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(worktree), *args], check=True, capture_output=True).stdout


def _names(worktree: Path, base: str, *flags: str) -> list[str]:
    out = _git(worktree, "diff", "--name-only", "--no-renames", "-z", *flags, base, "HEAD")
    return [os.fsdecode(name) for name in out.split(b"\0") if name]


def _build_units(worktree: Path, base: str, changed: list[str], added: set[str]) -> list[Unit]:
    units: dict[tuple[str, str], Unit] = {}
    for path in changed:
        kind = classify(path)
        if kind == "php":
            unit = Unit(path, kind, "ibl5", path.removeprefix("ibl5/"), path not in added)
        elif kind == "py":
            cwd = "tools/postplan-harness"
            unit = Unit(path, kind, cwd, path.removeprefix(f"{cwd}/"), path not in added)
        else:
            package = os.path.dirname(path)
            listed = _git(worktree, "ls-tree", "-z", "--name-only", base, f"{package}/")
            target = "./" + os.path.relpath(package, "engine")
            unit = Unit(package, "go", "engine", target, any(n.endswith(b"_test.go") for n in listed.split(b"\0")))
        units[(unit.kind, unit.label)] = unit
    return list(units.values())


def run_unit(
    unit: Unit,
    stem: str,
    worktree: Path,
    run_dir: Path,
    commands: dict[str, Callable[[Path, list[str]], list[str]]],
) -> RunResult:
    # Absolute: the runner's cwd is inside the worktree, not the caller's.
    result = run_dir.resolve() / f"{stem}.result"
    result.unlink(missing_ok=True)
    cmd = commands[unit.kind](result, [unit.target])
    with open(run_dir / f"{stem}.log", "wb") as log:
        stdout = open(result, "wb") if unit.kind == "go" else log
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=worktree / unit.cwd,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                stdout=stdout,
                stderr=log,
                start_new_session=True,
            )
            try:
                return RunResult(proc.wait(timeout=RUN_TIMEOUT_S), False, result)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                return RunResult(None, True, result)
        except OSError as exc:
            log.write(f"{exc}\n".encode())
            return RunResult(127, False, result)
        finally:
            if stdout is not log:
                stdout.close()


def side_cases(unit: Unit, side: str, run: RunResult) -> tuple[dict[str, Case], str | None]:
    if run.timed_out:
        return {}, f"{unit.label}: {side} run timed out after {RUN_TIMEOUT_S}s"
    try:
        cases = parse_go_json(run.result) if unit.kind == "go" else parse_junit(run.result, unit.kind)
    except ResultError as exc:
        return {}, f"{unit.label}: {side} {exc}"
    return cases, None


def uncompiled_go_tests(worktree: Path, paths: list[str]) -> list[str]:
    """Refuse a changed Go test file that a plain `go test` leaves out, e.g. behind a build tag."""
    template = "{{range .TestGoFiles}}{{println .}}{{end}}{{range .XTestGoFiles}}{{println .}}{{end}}"
    reasons: list[str] = []
    for path in paths:
        if classify(path) != "go" or not (worktree / path).is_file():
            continue
        package = "./" + os.path.relpath(os.path.dirname(path), "engine")
        listed = subprocess.run(
            ["go", "list", "-e", "-f", template, package],
            cwd=worktree / "engine", check=True, capture_output=True, timeout=RUN_TIMEOUT_S,
        ).stdout
        if os.fsencode(os.path.basename(path)) not in listed.splitlines():
            reasons.append(f"{path}: go test does not compile this file (build tag or file name)")
    return reasons


def run_gate(
    worktree: Path,
    base: str,
    run_dir: Path,
    commands: dict[str, Callable[[Path, list[str]], list[str]]] = COMMANDS,
) -> int:
    run_dir.mkdir(parents=True, exist_ok=True)
    changed = _names(worktree, base)
    if not changed:
        print("no test file changed; nothing to count")
        print("TEST_COUNT=ok")
        return 0
    for path in changed:
        if classify(path) is None:
            print(f"TEST_COUNT=refused: not a test file the gate can run: {path}")
            return 1
    if _git(worktree, "status", "--porcelain"):
        print("TEST_COUNT=refused: worktree dirty before the gate")
        return 1

    added = set(_names(worktree, base, "--diff-filter=A"))
    units = _build_units(worktree, base, changed, added)

    aside = run_dir / "aside"
    base_sides: dict[int, tuple[dict[str, Case], str | None]] = {}
    try:
        for path in changed:
            if path in added:
                dest = aside / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(worktree / path, dest)
            else:
                (worktree / path).write_bytes(_git(worktree, "show", f"{base}:{path}"))
        for index, unit in enumerate(units):
            if unit.on_base:
                run = run_unit(unit, f"base-{index}", worktree, run_dir, commands)
                base_sides[index] = side_cases(unit, "base", run)
    finally:
        _git(worktree, "checkout", "HEAD", "--", *changed)
        shutil.rmtree(aside, ignore_errors=True)

    if _git(worktree, "status", "--porcelain"):
        print("TEST_COUNT=error: the base swap did not restore the worktree")
        return 2

    reasons = uncompiled_go_tests(worktree, changed)
    old_packages = {unit.label for unit in units if unit.kind == "go" and unit.on_base}
    for path in changed:
        # Every file of a Go package runs together, so a new file can change an old test.
        if os.path.dirname(path) in old_packages and (worktree / path).is_file():
            before = b"" if path in added else _git(worktree, "show", f"{base}:{path}")
            reasons.extend(go_additions(path, before, (worktree / path).read_bytes()))
    for index, unit in enumerate(units):
        base_cases, base_reason = base_sides.get(index, ({}, None))
        if unit.kind == "py":
            before = _git(worktree, "show", f"{base}:{unit.label}") if unit.on_base else b""
            after = (worktree / unit.label).read_bytes()
            reasons.extend(shadowed_tests(unit.label, before, after))
            # A new file holds no existing test to change.
            if unit.on_base:
                reasons.extend(unsafe_additions(unit.label, before, after))
        if unit.kind == "php" and unit.on_base:
            before = _git(worktree, "show", f"{base}:{unit.label}")
            ran = {case_id.split("::", 1)[1].split(" ", 1)[0] for case_id in base_cases}
            reasons.extend(php_additions(unit.label, before, (worktree / unit.label).read_bytes(), ran))
        if base_reason is not None:
            reasons.append(f"base run unusable: {base_reason}")
        fix_run = run_unit(unit, f"fix-{index}", worktree, run_dir, commands)
        fix_cases, fix_reason = side_cases(unit, "fix", fix_run)
        if fix_reason is not None:
            reasons.append(fix_reason)
        if fix_run.exit_code != 0:
            reasons.append(f"{unit.label}: fix run exit {fix_run.exit_code}")
        if base_reason is None and fix_reason is None:
            reasons.extend(compare(unit.kind, unit.label, base_cases, fix_cases))

    for reason in reasons:
        print(reason)
    if reasons:
        more = f" (+{len(reasons) - 1} more)" if len(reasons) > 1 else ""
        print(f"TEST_COUNT=refused: {reasons[0]}{more}")
        return 1
    print("TEST_COUNT=ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Skip-fixer case-count gate.")
    parser.add_argument("--worktree", type=Path, required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return run_gate(args.worktree, args.base, args.run_dir)
    except Exception as exc:
        print(f"TEST_COUNT=error: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
