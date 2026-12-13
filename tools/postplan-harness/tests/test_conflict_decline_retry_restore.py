"""The decline retry starts from a clean file, or is refused.

Every resolver test runs inside a real temp git repo stopped mid-rebase."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adaptations import parse_justifications
from harness.conflict import (
    EARLIER_EDITS_NOTE,
    RETRY_RESTORED_NOTE,
    ConflictResolutionResult,
    _unmerged_stages,
    inventory_conflicts,
    resolve_all,
    resolve_one,
)
from harness.state import HarnessError


# ── Real temp-repo helpers (copied from test_conflict_resolver.py) ───────────

def _sh(d, *args, check=True):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", "-C", d, *args], check=check,
                          capture_output=True, text=True, env=env)


def _live_run(d):
    def run(*args, check=True):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        r = subprocess.run(["git", "-C", d, *args], capture_output=True,
                           text=True, errors="replace", env=env)
        if check and r.returncode != 0:
            raise HarnessError("git", r.stderr or r.stdout)
        return r.stdout
    return run


def _start_conflicting_rebase(d):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", d, "rebase", "origin/master"],
                   capture_output=True, text=True, env=env)  # expected rc!=0


# ── Fixtures ─────────────────────────────────────────────────────────────────

def _write(d, name, text):
    with open(os.path.join(d, name), "w") as fh:
        fh.write(text)


def _read_bytes(full_path):
    try:
        with open(full_path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def _lines(two="line 2", eleven="line 11"):
    rows = [f"line {n}" for n in range(1, 13)]
    rows[1] = two
    rows[10] = eleven
    return "\n".join(rows) + "\n"


MERGED = _lines("master two + branch two", "master eleven + branch eleven")


def _init_repo():
    d = tempfile.mkdtemp(prefix="conflict-retry-test-")
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")
    return d


def _commit_all(d, message):
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", message)
    return _sh(d, "rev-parse", "HEAD").stdout.strip()


def _marker_count(data):
    return sum(1 for l in data.splitlines() if l.startswith(b"<<<<<<<"))


def _make_two_block_repo():
    """Temp repo stopped mid-rebase with two conflict blocks in f.txt. Returns (d, pre_sha)."""
    d = _init_repo()
    _write(d, "f.txt", _lines())
    _write(d, "other.txt", "other\n")
    _commit_all(d, "base")

    _sh(d, "checkout", "-b", "feat")
    _write(d, "f.txt", _lines("branch two", "branch eleven"))
    _commit_all(d, "feat: change f.txt")

    _sh(d, "checkout", "master")
    _write(d, "f.txt", _lines("master two", "master eleven"))
    _sh(d, "update-ref", "refs/remotes/origin/master", _commit_all(d, "master change"))

    _sh(d, "checkout", "feat")
    pre_sha = _sh(d, "rev-parse", "HEAD").stdout.strip()
    _start_conflicting_rebase(d)
    assert _marker_count(_read_bytes(os.path.join(d, "f.txt"))) == 2
    return d, pre_sha


def _make_two_file_conflict_repo(tmp_path):
    """Temp repo stopped mid-rebase: a.txt and b.txt both-modified, c.txt modify/delete.

    Also leaves an untracked scratch/keep.txt behind. Returns (d, pre_sha)."""
    d = _init_repo()
    for name in ("a", "b", "c"):
        _write(d, f"{name}.txt", f"base {name}\n")
    _commit_all(d, "base")

    _sh(d, "checkout", "-b", "feature")
    for name in ("a", "b", "c"):
        _write(d, f"{name}.txt", f"branch {name}\n")
    _commit_all(d, "feature: change all three")

    _sh(d, "checkout", "master")
    _write(d, "a.txt", "master a\n")
    _write(d, "b.txt", "master b\n")
    _sh(d, "rm", "-q", "c.txt")
    _commit_all(d, "master change")

    _sh(d, "checkout", "feature")
    pre_sha = _sh(d, "rev-parse", "HEAD").stdout.strip()
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", d, "rebase", "master"],
                   capture_output=True, text=True, env=env)  # expected rc!=0
    os.makedirs(os.path.join(d, "scratch"))
    _write(d, "scratch/keep.txt", "keep\n")
    return d, pre_sha


def _make_modify_delete_repo():
    """Branch modifies f.txt, master deletes it. Returns (d, pre_sha) mid-rebase."""
    d = _init_repo()
    _write(d, "f.txt", "base\n")
    _write(d, "other.txt", "other\n")
    _commit_all(d, "base")

    _sh(d, "checkout", "-b", "feat")
    _write(d, "f.txt", "branch version\n")
    _commit_all(d, "feat: change f.txt")

    _sh(d, "checkout", "master")
    _sh(d, "rm", "-q", "f.txt")
    _sh(d, "commit", "-m", "master: delete f.txt")
    _sh(d, "update-ref", "refs/remotes/origin/master",
        _sh(d, "rev-parse", "HEAD").stdout.strip())

    _sh(d, "checkout", "feat")
    pre_sha = _sh(d, "rev-parse", "HEAD").stdout.strip()
    _start_conflicting_rebase(d)
    assert _read_bytes(os.path.join(d, "f.txt")) == b"branch version\n"
    return d, pre_sha


class _ScriptedLlm:
    """Each step is (edit_fn, reply). An exception reply is raised."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.calls = []

    def call_tooled(self, purpose, model, prompt, *, cwd, allowed_tools,
                    denied_tools=(), add_dirs=(), max_turns=None, **_):
        target = os.path.join(cwd, purpose.removeprefix("conflict-resolve:"))
        self.calls.append({"model": model, "prompt": prompt,
                           "bytes": _read_bytes(target)})
        if not self.steps:
            return "FAILED"
        edit_fn, reply = self.steps.pop(0)
        if edit_fn is not None:
            edit_fn(cwd)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    @property
    def models(self):
        return [c["model"] for c in self.calls]


def _replace_block(full_path, index, text):
    """Replace the index-th (0-based) conflict block, marker lines included, with text."""
    with open(full_path) as fh:
        rows = fh.read().splitlines(keepends=True)
    start = [i for i, l in enumerate(rows) if l.startswith("<<<<<<<")][index]
    end = next(i for i in range(start, len(rows)) if rows[i].startswith(">>>>>>>"))
    rows[start:end + 1] = [text]
    with open(full_path, "w") as fh:
        fh.write("".join(rows))


def _resolve_block(index, text):
    return lambda cwd: _replace_block(os.path.join(cwd, "f.txt"), index, text)


def _resolve_both(cwd):
    # Last block first, so index 0 still names the first block.
    _resolve_block(1, "master eleven + branch eleven\n")(cwd)
    _resolve_block(0, "master two + branch two\n")(cwd)


def _write_merged(cwd):
    _write(cwd, "f.txt", MERGED)


def _record(word):
    return "ADAPTED-LINE: " + json.dumps(
        {"from": f"branch {word}", "to": f"master {word} + branch {word}",
         "old": "branch", "new": f"master {word} + branch"})


RECORD_TWO = _record("two")
RECORD_ELEVEN = _record("eleven")


def _cleanup(d, key):
    shutil.rmtree(f"/tmp/postplan-conflict-stages-{key}", ignore_errors=True)
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def two_block():
    d, pre_sha = _make_two_block_repo()
    key = f"t-{uuid.uuid4().hex}"
    try:
        yield d, pre_sha, key
    finally:
        _cleanup(d, key)


@pytest.fixture
def modify_delete():
    d, pre_sha = _make_modify_delete_repo()
    key = f"t-{uuid.uuid4().hex}"
    try:
        yield d, pre_sha, key
    finally:
        _cleanup(d, key)


def _run_all(llm, d, pre_sha, key, *, stages=frozenset({1, 2, 3}),
             retries=1) -> ConflictResolutionResult:
    run = _live_run(d)
    inventory = inventory_conflicts(run)
    assert inventory.stage_sets["f.txt"] == stages
    return resolve_all(
        llm, run, worktree=d, key=key, inventory=inventory, branch_stage=3,
        pre_sha=pre_sha, model="sonnet", decline_retry_model="opus",
        max_decline_retries=retries,
    )


def _run_one(llm, d, pre_sha, key, *, sink=None):
    return resolve_one(
        llm, _live_run(d), worktree=d, key=key, path="f.txt", branch_stage=3,
        pre_sha=pre_sha, adaptations=sink,
    )


# ── Characterization: record handling ────────────────────────────────────────

def test_resolved_round_records_reach_sink_once(two_block):
    d, pre_sha, key = two_block
    llm = _ScriptedLlm([
        (_resolve_block(1, "master eleven + branch eleven\n"),
         f"{RECORD_ELEVEN}\nRESOLVED"),
        (_resolve_block(0, "master two + branch two\n"),
         f"{RECORD_TWO}\nRESOLVED"),
    ])
    sink: list = []
    assert _run_one(llm, d, pre_sha, key, sink=sink) == (True, "")
    assert len(llm.calls) == 2
    expected, reason = parse_justifications(RECORD_TWO, "f.txt")
    assert reason == "" and len(expected) == 1
    assert sink == list(expected)


def test_declined_attempt_records_never_reach_sink(two_block):
    d, pre_sha, key = two_block
    llm = _ScriptedLlm([
        (_resolve_block(1, "master eleven + branch eleven\n"),
         f"{RECORD_ELEVEN}\nFAILED"),
        (_write_merged, "RESOLVED"),
    ])
    result = _run_all(llm, d, pre_sha, key)
    assert result.success, result.reason
    assert llm.models == ["sonnet", "opus"]
    assert result.adaptations == ()


# ── Failed rounds leave the index alone and tell the next round ──────────────

def test_unresolved_round_leaves_index_unmerged(two_block):
    d, pre_sha, key = two_block
    llm = _ScriptedLlm([(_resolve_both, "done"), (None, "FAILED")])
    ok, reason = _run_one(llm, d, pre_sha, key)
    assert not ok and reason.startswith("resolver declined: f.txt")
    listed = _sh(d, "ls-files", "-u", "--", "f.txt").stdout.splitlines()
    assert [l.split()[2] for l in listed] == ["1", "2", "3"]


def test_next_round_prompt_names_earlier_edits(two_block):
    d, pre_sha, key = two_block
    llm = _ScriptedLlm([
        (_resolve_block(1, "master eleven + branch eleven\n"), "RESOLVED"),
        (_resolve_block(0, "master two + branch two\n"), "RESOLVED"),
    ])
    assert _run_one(llm, d, pre_sha, key) == (True, "")
    assert EARLIER_EDITS_NOTE not in llm.calls[0]["prompt"]
    assert EARLIER_EDITS_NOTE in llm.calls[1]["prompt"]


def test_round_without_edit_gets_no_earlier_edits_note(two_block):
    d, pre_sha, key = two_block
    llm = _ScriptedLlm([
        (None, RuntimeError("boom")),
        (_resolve_both, "RESOLVED"),
    ])
    assert _run_one(llm, d, pre_sha, key) == (True, "")
    assert "Previous round failed: call_tooled raised: boom" in llm.calls[1]["prompt"]
    assert EARLIER_EDITS_NOTE not in llm.calls[1]["prompt"]


# ── The decline retry starts from the pre-attempt file ───────────────────────

def _drop_master_line(cwd):
    _resolve_block(1, "branch eleven\n")(cwd)


def _case_a(d, pre_sha, key):
    """Sonnet drops a master line and declines; Opus then merges."""
    before = _read_bytes(os.path.join(d, "f.txt"))
    llm = _ScriptedLlm([(_drop_master_line, "FAILED"), (_write_merged, "RESOLVED")])
    result = _run_all(llm, d, pre_sha, key)
    assert result.success, result.reason
    assert llm.models == ["sonnet", "opus"]
    return before, llm


def test_decline_retry_starts_from_pre_attempt_bytes(two_block):
    before, llm = _case_a(*two_block)
    assert llm.calls[1]["bytes"] == before


def test_decline_retry_prompt_says_edits_were_undone(two_block):
    _, llm = _case_a(*two_block)
    assert RETRY_RESTORED_NOTE.strip() in llm.calls[1]["prompt"]


def test_decline_retry_after_unresolved_round_succeeds(two_block):
    d, pre_sha, key = two_block
    llm = _ScriptedLlm([
        (_resolve_both, "done"),
        (None, "FAILED"),
        (_write_merged, "RESOLVED"),
    ])
    result = _run_all(llm, d, pre_sha, key)
    assert result.success, result.reason
    assert llm.models == ["sonnet", "sonnet", "opus"]
    assert _marker_count(llm.calls[2]["bytes"]) == 2


def test_decline_retry_restores_modify_delete_survivor(modify_delete):
    d, pre_sha, key = modify_delete
    survivor = _read_bytes(os.path.join(d, "f.txt"))
    llm = _ScriptedLlm([
        (lambda cwd: _write(cwd, "f.txt", "garbage\n"), "FAILED"),
        (None, "RESOLVED"),
    ])
    result = _run_all(llm, d, pre_sha, key, stages=frozenset({1, 3}))
    assert result.success, result.reason
    assert llm.models == ["sonnet", "opus"]
    assert llm.calls[1]["bytes"] == survivor


# ── The retry is refused on unknown state ────────────────────────────────────

def _assert_refused(result, llm):
    assert not result.success
    assert result.reason.startswith("decline retry refused: f.txt: "), result.reason
    assert result.decline_retries == 0
    assert llm.models == ["sonnet"]


def test_decline_retry_refused_when_index_stages_changed(two_block):
    d, pre_sha, key = two_block

    def resolve_and_stage(cwd):
        _resolve_both(cwd)
        _sh(cwd, "add", "--", "f.txt")

    llm = _ScriptedLlm([(resolve_and_stage, "FAILED")])
    result = _run_all(llm, d, pre_sha, key)
    _assert_refused(result, llm)
    assert result.reason.startswith("decline retry refused: f.txt: index stages changed")


def test_decline_retry_refused_when_other_path_touched(two_block):
    """The resolver refuses before any retry."""
    d, pre_sha, key = two_block

    def touch_other(cwd):
        with open(os.path.join(cwd, "other.txt"), "a") as fh:
            fh.write("extra\n")

    llm = _ScriptedLlm([(touch_other, "FAILED")])
    result = _run_all(llm, d, pre_sha, key)
    assert not result.success
    assert result.reason.startswith("resolver edited other paths: f.txt: other.txt")
    assert result.decline_retries == 0
    assert llm.models == ["sonnet"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
def test_decline_retry_refused_when_restore_write_fails(two_block):
    d, pre_sha, key = two_block
    target = os.path.join(d, "f.txt")

    def edit_then_lock(cwd):
        _drop_master_line(cwd)
        os.chmod(target, 0o444)

    llm = _ScriptedLlm([(edit_then_lock, "FAILED")])
    try:
        result = _run_all(llm, d, pre_sha, key)
    finally:
        os.chmod(target, 0o644)
    _assert_refused(result, llm)
    assert "restore failed" in result.reason


def test_unmerged_stages_ignores_sibling_path():
    listing = ("100644 aaa 1\tf.txt\x00100644 bbb 2\tf.txt.bak\x00100644 ccc 3\tf.txt\x00"
               "100644 ddd 2\tdir/f.txt\x00warning: not a stage line\x00")
    assert _unmerged_stages(listing, "f.txt") == frozenset({1, 3})


def test_unmerged_stages_matches_non_ascii_path():
    listing = "100644 aaa 1\tcaf\u00e9 \"x\".txt\x00100644 bbb 2\tcaf\u00e9 \"x\".txt\x00"
    assert _unmerged_stages(listing, 'caf\u00e9 "x".txt') == frozenset({1, 2})


def test_no_decline_retry_when_retries_exhausted(two_block):
    d, pre_sha, key = two_block
    llm = _ScriptedLlm([(None, "FAILED")])
    result = _run_all(llm, d, pre_sha, key, retries=0)
    assert not result.success
    assert result.reason.startswith("resolver declined: f.txt")
    assert llm.models == ["sonnet"]


# ── Edits to other paths are refused ─────────────────────────────────────────

@pytest.fixture
def two_file(tmp_path):
    d, pre_sha = _make_two_file_conflict_repo(tmp_path)
    key = "t2244-" + os.path.basename(d)
    try:
        yield d, pre_sha, key
    finally:
        _cleanup(d, key)


def _resolve_in(llm, d, pre_sha, key, *, path="a.txt", stages=frozenset({1, 2, 3})):
    return resolve_one(
        llm, _live_run(d), worktree=d, key=key, path=path, stages=stages,
        branch_stage=3, master_sha="master", pre_sha=pre_sha,
    )


def _stages_of(d, path):
    return _unmerged_stages(_sh(d, "ls-files", "-u", "-z", "--", path).stdout, path)


def test_resolve_one_keeps_untouched_conflicted_sibling(two_file):
    """Conflicted siblings and untracked files left alone cause no refusal.

    `paths.discard(path)` drops the target from the other-path snapshot. With
    `paths.discard(None)` the target's own edit is refused and this test fails."""
    d, pre_sha, key = two_file
    sibling = os.path.join(d, "b.txt")
    untracked = os.path.join(d, "scratch/keep.txt")
    before = (_read_bytes(sibling), _read_bytes(untracked))
    llm = _ScriptedLlm([(lambda cwd: _write(cwd, "a.txt", "merged a\n"), "RESOLVED")])
    assert _resolve_in(llm, d, pre_sha, key) == (True, "")
    assert (_read_bytes(sibling), _read_bytes(untracked)) == before
    assert _stages_of(d, "b.txt") == frozenset({1, 2, 3})


def _writer(*writes):
    def edit(cwd):
        for name, text in writes:
            _write(cwd, name, text)
    return edit


def test_failed_reply_after_editing_other_conflicted_file_is_refused(two_file):
    d, pre_sha, key = two_file
    merged = _writer(("a.txt", "merged a\n"), ("b.txt", "merged b\n"))
    llm = _ScriptedLlm([
        (_writer(("b.txt", "branch b\n")), "FAILED"),
        (merged, "RESOLVED"),
        (merged, "RESOLVED"),
    ])
    run = _live_run(d)
    inventory = inventory_conflicts(run)
    assert inventory.files[0] == "a.txt"
    result = resolve_all(
        llm, run, worktree=d, key=key, inventory=inventory, branch_stage=3,
        master_sha="master", pre_sha=pre_sha, decline_retry_model="m2",
        max_decline_retries=1,
    )
    assert result.success is False
    assert result.reason.startswith("resolver edited other paths: a.txt: b.txt"), result.reason
    assert result.decline_retries == 0
    assert len(llm.calls) == 1


def test_deleted_reply_after_editing_other_file_is_refused_before_git_rm(two_file):
    d, pre_sha, key = two_file
    llm = _ScriptedLlm([(_writer(("b.txt", "branch b\n")), "DELETED")])
    ok, reason = _resolve_in(llm, d, pre_sha, key, path="c.txt", stages=frozenset({1, 3}))
    assert ok is False
    assert reason.startswith("resolver edited other paths: c.txt: b.txt"), reason
    assert _stages_of(d, "c.txt") == frozenset({1, 3})
    assert os.path.exists(os.path.join(d, "c.txt"))


def test_exception_round_after_other_edit_refuses_without_second_call(two_file):
    d, pre_sha, key = two_file

    def edit_then_raise(cwd):
        _write(cwd, "b.txt", "branch b\n")
        raise RuntimeError("boom")

    llm = _ScriptedLlm([
        (edit_then_raise, "RESOLVED"),
        (_writer(("a.txt", "merged a\n")), "RESOLVED"),
    ])
    ok, reason = _resolve_in(llm, d, pre_sha, key)
    assert ok is False
    assert reason.startswith("resolver edited other paths: a.txt: b.txt"), reason
    assert len(llm.calls) == 1


def test_resolved_reply_that_creates_untracked_file_is_refused(two_file):
    d, pre_sha, key = two_file
    llm = _ScriptedLlm([
        (_writer(("a.txt", "merged a\n"), ("stray.txt", "stray\n")), "RESOLVED"),
    ])
    ok, reason = _resolve_in(llm, d, pre_sha, key)
    assert ok is False
    assert reason.startswith("resolver edited other paths: a.txt: stray.txt"), reason
    assert _stages_of(d, "a.txt") == frozenset({1, 2, 3})


def test_edit_inside_preexisting_untracked_dir_is_refused(two_file):
    d, pre_sha, key = two_file

    def edit(cwd):
        _write(cwd, "a.txt", "merged a\n")
        with open(os.path.join(cwd, "scratch/keep.txt"), "a") as fh:
            fh.write("more\n")

    llm = _ScriptedLlm([(edit, "RESOLVED")])
    ok, reason = _resolve_in(llm, d, pre_sha, key)
    assert ok is False
    assert reason.startswith("resolver edited other paths: a.txt: scratch/keep.txt"), reason
