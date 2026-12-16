"""Run the PR's own tests with and without its change (the test-proof phase).

A scratch copy of the head is made with a detached git worktree. At head every changed
or added test must pass. With the non-test proof paths put back to base, at least one
must fail. Tool-level paths are checked against bin/lib/tool-dry-runs.tsv.
JUnit XML is read with ElementTree.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass

TIMEOUT = 900
GIT_TIMEOUT = 120
TSV_PATH = "bin/lib/tool-dry-runs.tsv"
# Used when no TSV row matches. `go vet` compiles every engine package and writes nothing.
_DEFAULT_ROWS = (("^engine/", "cd engine && go vet ./...", "-", "0"),)

_WT_ADD = "git worktree add --detach"
_WT_REMOVE = "git worktree remove --force"
_WT_PRUNE = "git worktree prune"

R_NEEDS_TEST = "needs-test-with-failing-side"
R_PASSES_WITHOUT = "passes-without-change"
R_REFACTOR = "refactor-claim-with-test-change"
R_NO_ROW = "needs-dry-run-row"
R_REAL_RUN = "real-run-exit"

_REASON_OK = re.compile(r"^[A-Za-z0-9_./ :=-]{1,120}$")
_PROOF_LINE = re.compile(r"^\*\*Proof:\*\*[ \t]*(.*)$", re.M)
_TEST_RES = (
    re.compile(r"^ibl5/tests/.*Test\.php$"),
    re.compile(r"^ibl5/tests/e2e/.*\.spec\.ts$"),
    re.compile(r"^tools/[^/]+/tests/.*test_[^/]*\.py$"),
    re.compile(r"(^|/)test_[^/]*\.py$"),
    re.compile(r"(^|/)[^/]*_test\.py$"),
    re.compile(r"(^|/)[^/]+_test\.go$"),
    re.compile(r"^bin/test-[^/]*$"),
)
_E2E_RE = re.compile(r"^ibl5/tests/e2e/")
_PROOF_LEVELS = ("tool", "test", "live")


@dataclass(frozen=True)
class ProofResult:
    state: str
    reason: str
    cases: tuple[str, ...] = ()


class _Bootstrap(Exception):
    pass


def is_test_file(path: str) -> bool:
    return any(r.search(path) for r in _TEST_RES)


def _git(args, cwd, check=False):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          timeout=GIT_TIMEOUT, check=check)


def _bootstrap_reason(stderr: str) -> str:
    tail = (stderr or "").strip()[:120]
    return f"bootstrap: {tail}" if _REASON_OK.fullmatch(tail) else "bootstrap"


def _changed(repo, base, head):
    p = _git(["git", "diff", "-z", "--name-status", "--no-renames", base, head], repo)
    if p.returncode != 0:
        raise _Bootstrap(p.stderr)
    fields = p.stdout.split("\0")      # status, path, status, path, ..., ""
    return [(status[:1], path) for status, path in zip(fields[::2], fields[1::2])]


def _write_config(scratch):
    ibl5 = os.path.join(scratch, "ibl5")
    example = os.path.join(ibl5, "config.php.example")
    if not os.path.isfile(example):
        return
    shutil.copyfile(example, os.path.join(ibl5, "config.php"))
    env = os.environ
    vals = [env.get("DB_HOST", "127.0.0.1"), env.get("DB_USER", "root"),
            env.get("DB_PASS", "root"), env.get("DB_NAME", "ibl5")]
    body = "<?php\n" + "".join(
        f"${k} = '{v}';\n" for k, v in zip(("dbhost", "dbuname", "dbpass", "dbname"), vals))
    with open(os.path.join(ibl5, "config.local.php"), "w") as fh:
        fh.write(body)


def _link(repo, scratch, rel):
    src = os.path.realpath(os.path.join(repo, rel))
    dst = os.path.join(scratch, rel)
    if not os.path.exists(src) or os.path.lexists(dst):
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.symlink(src, dst)


def _junit_counts(path):
    """(total, failed) from a JUnit file, or None when missing or unreadable."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    total = failed = 0
    for tc in root.iter("testcase"):
        total += 1
        if tc.find("failure") is not None or tc.find("error") is not None:
            failed += 1
    return total, failed


def _project_dir(scratch, rel):
    m = re.match(r"^(tools/[^/]+)/", rel)
    if m and os.path.isdir(os.path.join(scratch, m.group(1))):
        return os.path.join(scratch, m.group(1))
    return scratch


def _go_module(scratch, rel):
    """Nearest directory above `rel` that holds a go.mod, else the scratch root."""
    d = os.path.dirname(rel)
    while d and not os.path.isfile(os.path.join(scratch, d, "go.mod")):
        d = os.path.dirname(d)
    return os.path.join(scratch, d) if d else scratch


def _go_counts(stdout):
    """(total, failed) from `go test -json`. A package that fails with no failed test
    (it did not compile, or it panicked) counts as one failure."""
    total = failed = 0
    failed_pkgs, broken_pkgs = set(), set()
    for line in (stdout or "").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        action, pkg = ev.get("Action"), ev.get("Package")
        if ev.get("Test"):
            if action in ("pass", "fail"):
                total += 1
            if action == "fail":
                failed += 1
                failed_pkgs.add(pkg)
        elif action == "fail":
            broken_pkgs.add(pkg)
    extra = len(broken_pkgs - failed_pkgs)
    return total + extra, failed + extra


def _build_runs(scratch, files, out_dir, side):
    """List of (kind, argv, cwd, junit) for the given test files."""
    runs = []
    py: dict[str, list[str]] = {}
    go: dict[str, set[str]] = {}
    for rel in files:
        if rel.endswith(".py"):
            cwd = _project_dir(scratch, rel)
            py.setdefault(cwd, []).append(os.path.relpath(os.path.join(scratch, rel), cwd))
        elif rel.endswith(".php"):
            cwd = os.path.join(scratch, "ibl5")
            runs.append(("php", [os.path.join(cwd, "vendor/bin/phpunit"),
                                 os.path.relpath(os.path.join(scratch, rel), cwd)], cwd))
        elif rel.endswith("_test.go"):
            cwd = _go_module(scratch, rel)
            pkg = os.path.relpath(os.path.dirname(os.path.join(scratch, rel)), cwd)
            go.setdefault(cwd, set()).add("." if pkg == "." else f"./{pkg}")
        elif os.path.basename(rel).startswith("test-"):
            runs.append(("sh", [os.path.join(scratch, rel)], scratch))
    for cwd, rels in py.items():
        runs.append(("py", [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *rels], cwd))
    for cwd, pkgs in go.items():
        runs.append(("go", ["go", "test", "-json", "-count=1", *sorted(pkgs)], cwd))
    n_junit = sum(1 for r in runs if r[0] in ("py", "php"))
    out, i = [], 0
    for kind, argv, cwd in runs:
        junit = None
        if kind in ("py", "php"):
            junit = os.path.join(out_dir, f"{side}.xml" if n_junit == 1 else f"{side}-{i}.xml")
            i += 1
            argv = argv + (["--log-junit", junit] if kind == "php" else [f"--junit-xml={junit}"])
        out.append((kind, argv, cwd, junit))
    return out


def _exec(runs):
    """Run everything; returns (total, failed). Raises _Bootstrap on a missing JUnit file,
    or when no run had a test case."""
    total = failed = 0
    empty = ""
    for kind, argv, cwd, junit in runs:
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=cwd + os.pathsep + os.environ.get("PYTHONPATH", ""))
        try:
            p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                               timeout=TIMEOUT, env=env)
        except subprocess.TimeoutExpired:
            raise _Bootstrap("timeout")
        except OSError as e:
            raise _Bootstrap(str(e))
        if kind == "sh":
            total += 1
            failed += 1 if p.returncode != 0 else 0
            continue
        counts = _go_counts(p.stdout) if kind == "go" else _junit_counts(junit)
        if counts is not None and counts[0] == 0 and kind == "php" and p.returncode == 0:
            # phpunit.xml excludes the database group, so such a file runs nothing.
            empty = p.stderr or p.stdout or "no tests ran"
            continue
        if counts is None or counts[0] == 0:
            raise _Bootstrap(p.stderr or p.stdout)
        total += counts[0]
        failed += counts[1]
    if empty and not total:
        raise _Bootstrap(empty)
    return total, failed


def _tsv_rows(scratch):
    rows = []
    try:
        with open(os.path.join(scratch, TSV_PATH), encoding="utf-8") as fh:
            for raw in fh:
                line = raw.rstrip("\n")
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                cols = line.split("\t")
                if len(cols) >= 4:
                    rows.append(cols[:4])
    except OSError:
        pass
    return rows


def _limit_codes():
    try:
        from harness import proof_receipt
        return tuple(proof_receipt.LIMIT_CODES)
    except (ImportError, AttributeError):
        return ()


def _plan_proof_kind(plan_text):
    m = _PROOF_LINE.search(plan_text or "")
    return (m.group(1).strip().lower() if m else "")


def _test_dirs(scratch, paths):
    dirs = []
    for p in paths:
        m = re.match(r"^(tools/[^/]+)/", p)
        d = f"{m.group(1)}/tests" if m else next(
            (t for root, t in (("ibl5/", "ibl5/tests"), ("engine/", "engine"))
             if p.startswith(root)), None)
        if d and os.path.isdir(os.path.join(scratch, d)) and d not in dirs:
            dirs.append(d)
    return dirs


def _all_tests_in(scratch, d):
    found = []
    for root, _dirs, names in os.walk(os.path.join(scratch, d)):
        for n in names:
            rel = os.path.relpath(os.path.join(root, n), scratch)
            if is_test_file(rel) and not _E2E_RE.search(rel):
                found.append(rel)
    return sorted(found)


def _run_side(scratch, files, out_dir, side):
    return _exec(_build_runs(scratch, files, out_dir, side))


def _restore_base(scratch, base, changed, proof_paths):
    for status, path in changed:
        if path not in proof_paths or is_test_file(path):
            continue
        if status == "A":
            target = os.path.join(scratch, path)
            if os.path.lexists(target):
                os.remove(target)
        else:
            _git(["git", "checkout", base, "--", path], scratch, check=True)


def _prove(repo, base, head, report, plan_text, out_dir, scratch, pr):
    changed = _changed(repo, base, head)
    proof_paths = {p for p, fl in report.per_file.items()
                   if getattr(fl, "level", None) in _PROOF_LEVELS}
    live_files = {p for _s, p in changed}
    proof_paths &= live_files
    any_test_changed = [p for _s, p in changed if is_test_file(p)]
    runnable = sorted(p for s, p in changed
                      if s != "D" and is_test_file(p) and not _E2E_RE.search(p))

    _write_config(scratch)
    for rel in ("ibl5/vendor", "node_modules", "ibl5/node_modules"):
        _link(repo, scratch, rel)

    cases: list[str] = []
    tool_paths = sorted(p for p in proof_paths
                        if report.per_file[p].level == "tool" and not is_test_file(p))
    rows = _tsv_rows(scratch) + list(_DEFAULT_ROWS)
    limits = _limit_codes()
    plan_rows = []  # (path, row or None)
    for p in tool_paths:
        if p.startswith(".github/workflows/"):
            cases.append(f"workflow:{p}")
            continue
        row = next((r for r in rows if re.search(r[0], p)), None)
        plan_rows.append((p, row))

    # A refactor claim swaps the with/without test rule for "existing tests stay green".
    # It still owes the real command for each changed tool.
    refactor = _plan_proof_kind(plan_text).startswith("refactor:")
    existing = []
    if refactor:
        if any_test_changed:
            return ProofResult("failed", R_REFACTOR, ())
        for d in _test_dirs(scratch, [p for _s, p in changed]):
            existing += _all_tests_in(scratch, d)
        if not existing:
            return ProofResult("failed", R_NEEDS_TEST, ())
    else:
        levels = set(report.levels)
        needs_tests = bool(levels & {"test", "tool"})
        exempt = bool(tool_paths) and "test" not in levels and all(
            p.startswith(".github/workflows/") or (r is not None and r[1] == "-" and r[2] in limits)
            for p, r in [(p, next((r for r in rows if re.search(r[0], p)), None)) for p in tool_paths])
        if needs_tests and not runnable and not exempt:
            return ProofResult("failed", R_NEEDS_TEST, tuple(cases))

    for p, row in plan_rows:
        if row is None or (row[1] == "-" and row[2] not in limits):
            return ProofResult("failed", R_NO_ROW, tuple(cases))

    if refactor:
        total, failed = _run_side(scratch, existing, out_dir, "with")
        cases.append(f"with:{total}")
        if failed:
            return ProofResult("failed", "refactor-tests-fail", tuple(cases))
    elif runnable:
        total, failed = _run_side(scratch, runnable, out_dir, "with")
        cases.append(f"with:{total}")
        if failed:
            return ProofResult("failed", "tests-fail-with-change", tuple(cases))
        _restore_base(scratch, base, changed, proof_paths)
        total_wo, failed_wo = _run_side(scratch, runnable, out_dir, "without")
        cases.append(f"without-failed:{failed_wo}")
        if failed_wo == 0:
            return ProofResult("failed", R_PASSES_WITHOUT, tuple(cases))

    ran = set()
    for p, row in plan_rows:
        if row[1] in ran:
            continue   # one row can cover many changed files; its command runs once
        if row[1] == "-":
            cases.append(f"limit:{row[2]}:{p}")
            continue
        cmd = row[1]
        for key, val in (("{base}", base), ("{head}", head), ("{pr}", pr)):
            cmd = cmd.replace(key, shlex.quote(str(val)))
        try:
            expected = int(row[3])
        except ValueError:
            expected = 0
        try:
            r = subprocess.run(["bash", "-c", cmd], cwd=scratch, capture_output=True,
                               text=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise _Bootstrap("timeout")
        if r.returncode != expected:
            return ProofResult("failed", R_REAL_RUN, tuple(cases))
        ran.add(row[1])
        cases.append(f"real-run:{p}")
    return ProofResult("pass", "refactor" if refactor else "", tuple(cases))


def run_test_proof(repo, base, head, report, plan_text, out_dir, pr="0") -> ProofResult:
    """Prove the PR's tests fail without its change and pass with it."""
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(out_dir, "scratch")
    try:
        add = _git([*shlex.split(_WT_ADD), scratch, head], repo)
        if add.returncode != 0:
            return ProofResult("could-not-run", _bootstrap_reason(add.stderr))
        return _prove(repo, base, head, report, plan_text, out_dir, scratch, pr)
    except _Bootstrap as e:
        return ProofResult("could-not-run", _bootstrap_reason(str(e)))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        return ProofResult("could-not-run", _bootstrap_reason(str(getattr(e, "stderr", "") or e)))
    finally:
        _git(shlex.split(_WT_REMOVE) + [scratch], repo)
        _git(shlex.split(_WT_PRUNE), repo)
