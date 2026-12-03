"""Unit tests for harness/plan_hold_label.py.

Run: cd tools/postplan-harness && python3 -m pytest -q tests/test_plan_hold_label.py
(repo path: tools/postplan-harness/tests/test_plan_hold_label.py).
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from harness import plan_hold_label as phl
from harness.adapters.ghad import RecordingGh
from harness.adapters import gitad
from harness.parity_lane import CAPTURE_DIR


class FakeGh:
    def __init__(self, add_ok=True, raise_on=None):
        self.calls: list[tuple] = []
        self.add_ok = add_ok
        self.raise_on = raise_on

    def label_ensure(self, label, color, description):
        self.calls.append(("ensure", label, color))
        if self.raise_on == "ensure":
            raise RuntimeError("boom")

    def pr_label_add_checked(self, pr, label):
        self.calls.append(("add", pr, label))
        return self.add_ok

    def pr_label_remove(self, pr, label):
        self.calls.append(("remove", pr, label))
        return True


def plan(found=True, held=True, triggers=()):
    return SimpleNamespace(found=found, auto_merge_false=held,
                           auto_merge_value="false" if held else None,
                           hold_triggers=tuple(triggers))


def run(gh, pr, p):
    logs: list[str] = []
    return phl.sync(gh, pr, p, logs.append), logs


@pytest.mark.parametrize("triggers", [(), ("ui",), ("security-surface", "ui"), ("bogus",)])
def test_owner_held_plan_adds_orange_label(triggers):
    gh = FakeGh()
    action, _ = run(gh, 12, plan(triggers=triggers))
    assert action == "added"
    assert gh.calls == [("ensure", phl.LABEL, phl.COLOR), ("add", 12, phl.LABEL)]


@pytest.mark.parametrize("triggers", [("security-surface",), ("gate-weakening", "golden-snapshot"),
                                      ("sql-equivalent",)])
def test_reviewer_clearable_only_plan_gets_no_label(triggers):
    gh = FakeGh()
    action, _ = run(gh, 12, plan(triggers=triggers))
    assert action == "removed"
    assert gh.calls == [("remove", 12, phl.LABEL)]


def test_found_plan_without_hold_removes_label():
    gh = FakeGh()
    action, _ = run(gh, 12, plan(held=False))
    assert action == "removed"
    assert gh.calls == [("remove", 12, phl.LABEL)]


def test_plan_blind_run_leaves_label_alone():
    gh = FakeGh()
    action, _ = run(gh, 12, plan(found=False))
    assert action == "skip"
    assert gh.calls == []


def test_no_pr_number_does_nothing():
    gh = FakeGh()
    assert run(gh, None, plan())[0] == "skip"
    assert gh.calls == []


def test_add_failure_is_logged_not_raised():
    action, logs = run(FakeGh(add_ok=False), 12, plan())
    assert action == "add-failed"
    assert any("add failed" in line for line in logs)


def test_error_never_escapes():
    action, logs = run(FakeGh(raise_on="ensure"), 12, plan())
    assert action == "error"
    assert any("ignored" in line for line in logs)


def test_recording_gh_label_ensure_records_nothing(tmp_path):
    gh = RecordingGh(str(tmp_path))
    gh.label_ensure(phl.LABEL, phl.COLOR, phl.DESCRIPTION)
    assert gh.actions() == []


PORT_BRANCH = "jsb-port-r12-r1"
PORT_FILE = "engine/internal/sim/foo.go"
ADDED = [("ensure", phl.LABEL, phl.COLOR), ("add", 12, phl.LABEL)]


class LaneGh(FakeGh):
    def __init__(self, branch, worktree, **kw):
        super().__init__(**kw)
        self.branch = branch
        self.worktree = worktree


def _committed(root, *rels):
    """A git repo at root whose HEAD holds each rel as a regular file. The parity fence
    reads lane paths from the committed tree (ADR-0292), so an in-lane verdict needs one."""
    for rel in rels:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"package sim\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--allow-empty", "-m", "c")


def lane_run(gh, p, files):
    logs: list[str] = []
    return phl.sync(gh, 12, p, logs.append, list_files=lambda: list(files)), logs


@pytest.mark.parametrize("triggers", [("trace-pinned",), ("trace-pinned", "golden-new"),
                                      ("golden-new",), ("golden-snapshot", "trace-pinned")])
def test_in_lane_port_plan_loses_label(tmp_path, triggers):
    _committed(tmp_path, PORT_FILE)
    gh = LaneGh(PORT_BRANCH, str(tmp_path))
    action, logs = lane_run(gh, plan(triggers=triggers), [PORT_FILE])
    assert action == "lane-removed"
    assert gh.calls == [("remove", 12, phl.LABEL)]
    assert any("parity lane" in line for line in logs)


def test_in_lane_capture_plan_loses_label(tmp_path):
    rel = f"{CAPTURE_DIR}/r12.jsonl"
    (tmp_path / CAPTURE_DIR).mkdir(parents=True)
    (tmp_path / rel).write_bytes(b"{}\n")
    _committed(tmp_path)
    gh = LaneGh("jsb-capture-r12", str(tmp_path))
    action, _ = lane_run(gh, plan(triggers=("golden-new",)), [rel])
    assert action == "lane-removed"
    assert gh.calls == [("remove", 12, phl.LABEL)]


def test_in_lane_plan_without_tokens_keeps_label(tmp_path):
    gh = LaneGh(PORT_BRANCH, str(tmp_path))
    action, _ = lane_run(gh, plan(triggers=()), [PORT_FILE])
    assert action == "added"
    assert gh.calls == ADDED


def test_lane_plan_with_token_outside_lane_keeps_label(tmp_path):
    _committed(tmp_path, PORT_FILE)
    gh = LaneGh(PORT_BRANCH, str(tmp_path))
    action, _ = lane_run(gh, plan(triggers=("trace-pinned", "ui")), [PORT_FILE])
    assert action == "added"
    assert gh.calls == ADDED


def test_outside_lane_path_keeps_label(tmp_path):
    gh = LaneGh(PORT_BRANCH, str(tmp_path))
    files = [PORT_FILE, "tools/postplan-harness/runner.py"]
    action, _ = lane_run(gh, plan(triggers=("trace-pinned",)), files)
    assert action == "added"
    assert gh.calls == ADDED


def test_gh_without_branch_keeps_label(tmp_path):
    gh = FakeGh()
    gh.worktree = str(tmp_path)
    action, _ = lane_run(gh, plan(triggers=("trace-pinned",)), [PORT_FILE])
    assert action == "added"
    assert gh.calls == ADDED


def test_file_list_error_keeps_label(tmp_path):
    def boom():
        raise RuntimeError("git failed")
    gh = LaneGh(PORT_BRANCH, str(tmp_path))
    logs: list[str] = []
    action = phl.sync(gh, 12, plan(triggers=("trace-pinned",)), logs.append, list_files=boom)
    assert action == "added"
    assert gh.calls == ADDED


def test_empty_worktree_keeps_label():
    gh = LaneGh(PORT_BRANCH, "")
    action, _ = lane_run(gh, plan(triggers=("trace-pinned",)), [PORT_FILE])
    assert action == "added"
    assert gh.calls == ADDED


def test_default_file_list_is_arming_conformance_files(tmp_path, monkeypatch):
    seen: dict = {}

    class FakeGit:
        def __init__(self, worktree, *args, **kwargs):
            seen["worktree"] = worktree

        def conformance_files(self, base="origin/master"):
            seen["base"] = base
            return [PORT_FILE]

    monkeypatch.setattr(gitad, "LiveGit", FakeGit)
    _committed(tmp_path, PORT_FILE)
    gh = LaneGh(PORT_BRANCH, str(tmp_path))
    logs: list[str] = []
    action = phl.sync(gh, 12, plan(triggers=("trace-pinned",)), logs.append)
    assert action == "lane-removed"
    assert seen == {"worktree": str(tmp_path), "base": "origin/master"}


def _git(cwd, *args):
    import subprocess

    subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        check=True, capture_output=True)


def test_default_file_list_reads_a_real_worktree(tmp_path):
    """No fake git. A broken LiveGit call would fail closed and keep the label with no error."""
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/master", "HEAD")
    changed = tmp_path / PORT_FILE
    changed.parent.mkdir(parents=True)
    changed.write_text("package sim\n")
    gh = LaneGh(PORT_BRANCH, str(tmp_path))
    logs: list[str] = []
    action = phl.sync(gh, 12, plan(triggers=("trace-pinned",)), logs.append)
    assert action == "lane-removed"
    assert gh.calls == [("remove", 12, phl.LABEL)]
