"""Skip-fixer case-count gate (a-jay85/IBL5-backlog#2390)."""
from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from harness.added_tests import go_additions, php_additions, php_declared_tests, php_new_file
from harness.py_additions import declared_tests, new_file_additions, unsafe_additions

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


# Settings that could make `git status` skip a changed file.
HONEST = (
    "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "-c", "core.trustctime=true",
    "-c", "core.checkStat=default", "-c", "core.fileMode=true",
)


def _absent_or_unedited(worktree: Path, name: str) -> bool:
    """True if a hidden file is missing, or still has the kind, mode and bytes the index records."""
    try:
        mode = os.lstat(worktree / name).st_mode
    except FileNotFoundError:
        return True
    if not stat.S_ISREG(mode):
        return False
    kind = b"100755" if mode & stat.S_IXUSR else b"100644"
    blob = _git(worktree, "hash-object", "--no-filters", "--", name).strip()
    return _git(worktree, "ls-files", "-s", "-z", "--", name).startswith(b"%s %s 0\t" % (kind, blob))


def worktree_changes(worktree: Path) -> str | None:
    """The first changed or hidden path. skip-worktree and assume-unchanged hide edits from git status."""
    for line in _git(worktree, "ls-files", "-v", "-z").split(b"\0"):
        # bin/wt-new hides docker-compose.yml in every worktree and deletes it. A rebase can bring it back.
        if line == b"S docker-compose.yml" and _absent_or_unedited(worktree, "docker-compose.yml"):
            continue
        if line and not line.startswith(b"H "):
            return f"index flag on {os.fsdecode(line[2:])}"
    status = _git(
        worktree, *HONEST, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"
    )
    return os.fsdecode(status.splitlines()[0]) if status else None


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


def static_reasons(
    path: str, before: bytes | None, after: bytes, ran: set[str], package: Path | None = None
) -> list[str]:
    """before is None for a file the fix creates. ran names the PHP tests that ran on base.

    package is the directory of a Go file.
    """
    kind = classify(path)
    if kind == "go":
        return go_additions(path, before or b"", after, package)
    if kind == "php":
        return php_new_file(path, after) if before is None else php_additions(path, before, after, ran)
    reasons = shadowed_tests(path, before or b"", after)
    if before is None:
        return reasons + new_file_additions(path, after)
    return reasons + unsafe_additions(path, before, after)


def _py_ran(cases: dict[str, Case], stem: str) -> set[tuple[tuple[str, ...], str]]:
    ran = set()
    for case_id in cases:
        owner, _, name = case_id.partition("::")
        scope = f".{owner}.".rpartition(f".{stem}.")[2]
        ran.add((tuple(part for part in scope.split(".") if part), name.split("[", 1)[0]))
    return ran


def _php_ran(cases: dict[str, Case]) -> set[str]:
    """PHPUnit method names, without the data set suffix."""
    return {case_id.split("::", 1)[1].split(" ", 1)[0] for case_id in cases}


def uncollected(
    unit: Unit, before: bytes | None, after: bytes, base_cases: dict[str, Case], fix_cases: dict[str, Case]
) -> list[str]:
    """Every test the fix declares must run. The runner decides what it collects, so ask its report."""
    # go test runs every TestXxx it compiles, and the Go checks refuse other new names.
    if unit.kind == "go":
        return []
    if unit.kind == "php":
        old = Counter() if before is None else php_declared_tests(before)
        ran_names = {name.lower() for name in _php_ran(fix_cases)}
        return [
            f"{unit.label}: new test {name} never ran"
            for name in php_declared_tests(after) - old
            if name not in ran_names
        ]
    new = declared_tests(after) - declared_tests(before or b"")
    stem = PurePosixPath(unit.label).stem
    ran, inherited = _py_ran(fix_cases, stem), _py_ran(base_cases, stem)
    reasons = []
    for key in new:
        name = ".".join((*key[0], key[1]))
        if key not in ran:
            reasons.append(f"{unit.label}: new test {name} never ran")
        if key in inherited:
            reasons.append(f"{unit.label}: new test {name} replaces an inherited test")
    return reasons


def run_gate(
    worktree: Path,
    base: str,
    run_dir: Path,
    commands: dict[str, Callable[[Path, list[str]], list[str]]] = COMMANDS,
) -> int:
    run_dir.mkdir(parents=True, exist_ok=True)
    # Sources are read from this commit, so test code cannot rewrite them before the check reads them.
    head = _git(worktree, "rev-parse", "HEAD").decode().strip()
    changed = _names(worktree, base)
    # This comes before the early return, because the wrapper's own `git status` cannot see a hidden edit.
    if (dirty := worktree_changes(worktree)) is not None:
        print(f"TEST_COUNT=refused: worktree dirty before the gate: {dirty}")
        return 1
    if not changed:
        print("no test file changed; nothing to count")
        print("TEST_COUNT=ok")
        return 0
    for path in changed:
        if classify(path) is None:
            print(f"TEST_COUNT=refused: not a test file the gate can run: {path}")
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

    if (dirty := worktree_changes(worktree)) is not None:
        print(f"TEST_COUNT=error: the base swap did not restore the worktree: {dirty}")
        return 2

    reasons = uncompiled_go_tests(worktree, changed)
    old_packages = {unit.label for unit in units if unit.kind == "go" and unit.on_base}
    for path in changed:
        # Every file of a Go package runs together, so a new file can change an old test.
        if os.path.dirname(path) in old_packages and (worktree / path).is_file():
            before = None if path in added else _git(worktree, "show", f"{base}:{path}")
            after = _git(worktree, "show", f"{head}:{path}")
            reasons.extend(static_reasons(path, before, after, set(), (worktree / path).parent))
    for index, unit in enumerate(units):
        base_cases, base_reason = base_sides.get(index, ({}, None))
        before, after = None, b""
        if unit.kind != "go":
            before = _git(worktree, "show", f"{base}:{unit.label}") if unit.on_base else None
            after = _git(worktree, "show", f"{head}:{unit.label}")
            ran: set[str] = set()
            if unit.kind == "php":
                ran = _php_ran(base_cases)
            reasons.extend(static_reasons(unit.label, before, after, ran))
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
            reasons.extend(uncollected(unit, before, after, base_cases, fix_cases))

    if (dirty := worktree_changes(worktree)) is not None:
        reasons.append(f"test code changed the worktree: {dirty}")
    if _git(worktree, "rev-parse", "HEAD").decode().strip() != head:
        reasons.append("test code moved HEAD")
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
