"""Condition (d) of the trace-pinned gate: the golden replay.

TestGolden runs on a copy of the engine tree whose only package-sim test file is the base
commit's `golden_test.go`. These tests drive `replay_golden` and `golden_replay_verdict`
with a recording `run_go`; one test runs the real Go toolchain on this worktree's engine."""
import shutil
import subprocess
from pathlib import Path

import pytest

from harness import trace_pinned as tp

SIM_DIR = "engine/internal/sim"
BASE_DRIVER = "package sim\n\n// base driver\n"
HEAD_DRIVER = "package sim\n\n// head driver\n"


def _git(root, *args) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root,
                          check=True, capture_output=True, text=True).stdout.strip()


def _write(root, rel, body):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)


def _commit(root, message) -> str:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _driver_repo(tmp_path, base_has_driver=True):
    """Temp repo: the base commit may hold BASE_DRIVER; the head commit holds HEAD_DRIVER and a
    helper test file. Returns (root, base)."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _write(root, "engine/go.mod", "module github.com/a-jay85/IBL5/engine\n\ngo 1.22\n")
    _write(root, f"{SIM_DIR}/sim_test.go", "package sim\n")
    if base_has_driver:
        _write(root, tp.GOLDEN_DRIVER, BASE_DRIVER)
    base = _commit(root, "base")
    _write(root, tp.GOLDEN_DRIVER, HEAD_DRIVER)
    _write(root, f"{SIM_DIR}/helper_test.go", "package sim\n")
    _commit(root, "head")
    return root, base


def _sim_tests(root):
    return sorted(p.name for p in (Path(root) / SIM_DIR).glob("*_test.go"))


def _recording_go(verdict, seen):
    def run_go(root, package, test, env=None, cover_profile=None, cover_pkgs=()):
        seen.append({"root": str(root), "package": package, "test": test,
                     "tests": _sim_tests(root),
                     "driver": (Path(root) / tp.GOLDEN_DRIVER).read_text()})
        return verdict

    return run_go


def test_golden_replay_runs_base_driver_alone(tmp_path):
    root, base = _driver_repo(tmp_path)
    seen = []
    assert tp.golden_replay_verdict(root, base, _recording_go("pass", seen)) == "ok"
    assert len(seen) == 1
    call = seen[0]
    assert call["root"] != str(root)
    assert call["package"] == "./internal/sim"
    assert call["test"] == "TestGolden"
    assert call["tests"] == ["golden_test.go"]


def test_golden_replay_uses_base_driver_not_head(tmp_path):
    root, base = _driver_repo(tmp_path)
    seen = []
    tp.golden_replay_verdict(root, base, _recording_go("pass", seen))
    assert [call["driver"] for call in seen] == [BASE_DRIVER]
    assert (root / tp.GOLDEN_DRIVER).read_text() == HEAD_DRIVER


@pytest.mark.parametrize("verdict",
                         ["fail", "skip", "absent", "go-unavailable", "timeout", "exit-1"])
def test_golden_replay_non_pass_verdicts_hold(tmp_path, verdict):
    root, base = _driver_repo(tmp_path)
    result = tp.golden_replay_verdict(root, base, _recording_go(verdict, []))
    assert result == f"golden-replay-{verdict}"


def test_golden_replay_missing_base_driver_holds(tmp_path):
    root, base = _driver_repo(tmp_path, base_has_driver=False)
    seen = []
    result = tp.golden_replay_verdict(root, base, _recording_go("pass", seen))
    assert result == "golden-replay-no-driver"
    assert seen == []


def test_golden_replay_leaves_worktree_untouched(tmp_path):
    root, base = _driver_repo(tmp_path)
    assert tp.golden_replay_verdict(root, base, _recording_go("pass", [])) == "ok"
    assert _sim_tests(root) == ["golden_test.go", "helper_test.go", "sim_test.go"]
    assert (root / tp.GOLDEN_DRIVER).read_text() == HEAD_DRIVER


@pytest.mark.skipif(shutil.which("go") is None, reason="needs go")
def test_golden_replay_real_engine_tree_passes():
    repo = Path(__file__).resolve().parents[3]
    assert tp.replay_golden(repo, (repo / tp.GOLDEN_DRIVER).read_text()) == "ok"
