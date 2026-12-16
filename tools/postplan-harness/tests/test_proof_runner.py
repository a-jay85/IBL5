from __future__ import annotations

import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from harness import proof_runner
from harness.proof_runner import ProofResult, run_test_proof

TOOL_ROW = "^bin/mytool$\tbash bin/mytool {pr}\t-\t0\n"


def sh(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        fh.write(text)


def report(levels, **files):
    return SimpleNamespace(
        levels=tuple(levels), controls=(),
        per_file={p: SimpleNamespace(level=lv, detectors=()) for p, lv in files.items()})


def commit(repo, msg):
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-q", "-m", msg)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True,
                          text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = str(tmp_path / "repo")
    os.makedirs(r)
    sh(r, "git", "init", "-q")
    write(r, "calc.py", "def add(a, b):\n    return a - b\n")
    write(r, "bin/lib/tool-dry-runs.tsv", "# c\n")
    return r


def fix_commit(repo, test_body="from calc import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"):
    base = commit(repo, "base")
    write(repo, "calc.py", "def add(a, b):\n    return a + b\n")
    write(repo, "tests/test_calc.py", test_body)
    return base, commit(repo, "fix")


def listed(repo):
    return subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=repo,
                          capture_output=True, text=True).stdout


def test_pass_with_fail_without_passes(repo, tmp_path):
    base, head = fix_commit(repo)
    rep = report(["test"], **{"calc.py": "test", "tests/test_calc.py": "test"})
    res = run_test_proof(repo, base, head, rep, "", str(tmp_path / "out"))
    assert res.state == "pass", res
    assert "with:1" in res.cases and "without-failed:1" in res.cases


def test_passes_without_change_fails(repo, tmp_path):
    base, head = fix_commit(repo, "def test_ok():\n    assert True\n")
    rep = report(["test"], **{"calc.py": "test", "tests/test_calc.py": "test"})
    res = run_test_proof(repo, base, head, rep, "", str(tmp_path / "out"))
    assert (res.state, res.reason) == ("failed", "passes-without-change")


def test_bootstrap_error_is_could_not_run(repo, tmp_path):
    base, head = fix_commit(repo)
    rep = report(["test"], **{"calc.py": "test", "tests/test_calc.py": "test"})
    res = run_test_proof(repo, base, "0" * 40, rep, "", str(tmp_path / "out"))
    assert res.state == "could-not-run"
    assert res.reason.startswith("bootstrap")


def test_tool_without_test_fails(repo, tmp_path):
    base = commit(repo, "base")
    write(repo, "bin/mytool", "#!/bin/bash\nexit 0\n")
    head = commit(repo, "tool")
    rep = report(["tool"], **{"bin/mytool": "tool"})
    res = run_test_proof(repo, base, head, rep, "", str(tmp_path / "out"))
    assert (res.state, res.reason) == ("failed", "needs-test-with-failing-side")


def test_tool_without_dry_run_row_fails(repo, tmp_path):
    base = commit(repo, "base")
    write(repo, "bin/mytool", "#!/bin/bash\nexit 0\n")
    write(repo, "calc.py", "def add(a, b):\n    return a + b\n")
    write(repo, "tests/test_calc.py", "from calc import add\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    head = commit(repo, "tool")
    rep = report(["tool", "test"], **{"bin/mytool": "tool", "calc.py": "test",
                                      "tests/test_calc.py": "test"})
    res = run_test_proof(repo, base, head, rep, "", str(tmp_path / "out"))
    assert (res.state, res.reason) == ("failed", "needs-dry-run-row")


def test_tool_real_run_nonzero_fails(repo, tmp_path):
    write(repo, "bin/lib/tool-dry-runs.tsv", TOOL_ROW)
    base = commit(repo, "base")
    write(repo, "bin/mytool", "#!/bin/bash\nexit 3\n")
    write(repo, "calc.py", "def add(a, b):\n    return a + b\n")
    write(repo, "tests/test_calc.py", "from calc import add\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    head = commit(repo, "tool")
    rep = report(["tool", "test"], **{"bin/mytool": "tool", "calc.py": "test",
                                      "tests/test_calc.py": "test"})
    res = run_test_proof(repo, base, head, rep, "", str(tmp_path / "out"))
    assert (res.state, res.reason) == ("failed", "real-run-exit")


def test_refactor_claim_with_test_change_rejected(repo, tmp_path):
    base, head = fix_commit(repo)
    rep = report(["test"], **{"calc.py": "test", "tests/test_calc.py": "test"})
    res = run_test_proof(repo, base, head, rep, "**Proof:** refactor: no behavior change",
                         str(tmp_path / "out"))
    assert (res.state, res.reason) == ("failed", "refactor-claim-with-test-change")


@pytest.mark.parametrize("code, expected", [
    (7, ("failed", "real-run-exit")),
    (0, ("pass", "refactor")),
])
def test_refactor_claim_still_runs_tool_command(repo, tmp_path, code, expected):
    write(repo, "bin/lib/tool-dry-runs.tsv", TOOL_ROW)
    write(repo, "bin/mytool", "#!/bin/bash\nexit 0\n")
    write(repo, "tools/foo/mod.py", "X = 1\n")
    write(repo, "tools/foo/tests/test_mod.py", "def test_ok():\n    assert True\n")
    base = commit(repo, "base")
    write(repo, "bin/mytool", f"#!/bin/bash\n# tidied\nexit {code}\n")
    write(repo, "tools/foo/mod.py", "X = 1  # tidied\n")
    head = commit(repo, "refactor")
    rep = report(["tool", "test"], **{"bin/mytool": "tool", "tools/foo/mod.py": "test"})
    res = run_test_proof(repo, base, head, rep, "**Proof:** refactor: no behavior change",
                         str(tmp_path / "out"))
    assert (res.state, res.reason) == expected, res
    assert ("real-run:bin/mytool" in res.cases) == (code == 0)


def test_scratch_tree_removed_on_error(repo, tmp_path, monkeypatch):
    base, head = fix_commit(repo)
    rep = report(["test"], **{"calc.py": "test", "tests/test_calc.py": "test"})

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(proof_runner, "_run_side", boom)
    out = str(tmp_path / "out")
    with pytest.raises(RuntimeError):
        run_test_proof(repo, base, head, rep, "", out)
    assert not os.path.exists(os.path.join(out, "scratch"))
    assert os.path.join(out, "scratch") not in listed(repo)


@pytest.mark.skipif(shutil.which("go") is None, reason="go not installed")
def test_go_engine_change_with_test_passes(repo, tmp_path):
    write(repo, "engine/go.mod", "module example.com/engine\n\ngo 1.22\n")
    write(repo, "engine/calc/calc.go", "package calc\n\nfunc Add(a, b int) int { return a - b }\n")
    base = commit(repo, "base")
    write(repo, "engine/calc/calc.go", "package calc\n\nfunc Add(a, b int) int { return a + b }\n")
    write(repo, "engine/calc/calc_test.go",
          'package calc\n\nimport "testing"\n\nfunc TestAdd(t *testing.T) {\n'
          '\tif Add(1, 2) != 3 {\n\t\tt.Fatal("bad")\n\t}\n}\n')
    head = commit(repo, "fix")
    rep = report(["tool"], **{"engine/calc/calc.go": "tool", "engine/calc/calc_test.go": "tool"})
    res = run_test_proof(repo, base, head, rep, "", str(tmp_path / "out"))
    assert res.state == "pass", res
    assert "with:1" in res.cases and "without-failed:1" in res.cases
    assert "real-run:engine/calc/calc.go" in res.cases


def test_php_run_has_no_group_filter(tmp_path):
    runs = proof_runner._build_runs(str(tmp_path), ["ibl5/tests/ATest.php"], str(tmp_path), "with")
    assert "--group" not in runs[0][1]


def fake_php_run(tmp_path, name, cases):
    junit = str(tmp_path / f"{name}.xml")
    xml = "<testsuites>" + "<testcase/>" * cases + "</testsuites>"
    code = f"open({junit!r}, 'w').write({xml!r})"
    return ("php", [sys.executable, "-c", code], str(tmp_path), junit)


def test_empty_php_file_is_skipped(tmp_path):
    runs = [fake_php_run(tmp_path, "db", 0), fake_php_run(tmp_path, "unit", 1)]
    assert proof_runner._exec(runs) == (1, 0)


def test_only_empty_php_files_cannot_run(tmp_path):
    with pytest.raises(proof_runner._Bootstrap):
        proof_runner._exec([fake_php_run(tmp_path, "db", 0)])
