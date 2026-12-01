"""Red-CI rescue attempt marker: `holdrepeat.mark_red_ci_attempt` and `red_ci_attempted`.

Also pins the exact `human-only-eligible` call `bin/pr-cycle` makes (no `--worktree`).
"""
import os
import subprocess
import sys

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS_ROOT)

from harness import holdrepeat

SLUG = "red-ci-slug"


def _seed(state_dir, slug=SLUG):
    holdrepeat._save_record(state_dir, slug, {
        "schema_version": holdrepeat.SCHEMA_VERSION,
        "hold_set": [[7, "plan-auto-merge-hold", "x"]],
        "fingerprint": "fp1",
        "repeat_count": 2,
        "dm_sent_key": "k",
    })


def test_mark_red_ci_attempt_sets_marker(tmp_path):
    d = str(tmp_path)
    _seed(d)
    assert holdrepeat.mark_red_ci_attempt(d, SLUG, "fp1") is True
    rec = holdrepeat.load_record(d, SLUG)
    assert rec[holdrepeat.RED_CI_ATTEMPT_KEY] == "fp1"
    assert holdrepeat.RED_CI_ATTEMPT_KEY == "red_ci_attempt_fp"
    assert holdrepeat.red_ci_attempted(d, SLUG, "fp1") is True


def test_red_ci_attempted_false_for_other_fingerprint(tmp_path):
    d = str(tmp_path)
    _seed(d)
    assert holdrepeat.red_ci_attempted(d, SLUG, "fp1") is False
    holdrepeat.mark_red_ci_attempt(d, SLUG, "fp1")
    assert holdrepeat.red_ci_attempted(d, SLUG, "fp2") is False
    assert holdrepeat.red_ci_attempted(d, SLUG, "") is False
    assert holdrepeat.red_ci_attempted(d, "other-slug", "fp1") is False


def test_mark_red_ci_attempt_preserves_hold_fields(tmp_path):
    d = str(tmp_path)
    _seed(d)
    before = holdrepeat.load_record(d, SLUG)
    holdrepeat.mark_red_ci_attempt(d, SLUG, "fp9")
    after = holdrepeat.load_record(d, SLUG)
    for key in ("hold_set", "fingerprint", "repeat_count", "dm_sent_key", "schema_version"):
        assert after[key] == before[key], key
    assert set(after) - set(before) == {holdrepeat.RED_CI_ATTEMPT_KEY}


def test_mark_red_ci_attempt_unknown_slug_writes_nothing(tmp_path):
    d = str(tmp_path)
    _seed(d, slug="slug-a")
    a_path = holdrepeat.record_path(d, "slug-a")
    with open(a_path, "rb") as fh:
        a_bytes = fh.read()
    listing = sorted(os.listdir(d))
    assert holdrepeat.mark_red_ci_attempt(d, "slug-b", "fp1") is False
    assert not os.path.exists(holdrepeat.record_path(d, "slug-b"))
    with open(a_path, "rb") as fh:
        assert fh.read() == a_bytes
    assert sorted(os.listdir(d)) == listing


def test_mark_red_ci_attempt_empty_fp_writes_nothing(tmp_path):
    d = str(tmp_path)
    _seed(d)
    path = holdrepeat.record_path(d, SLUG)
    with open(path, "rb") as fh:
        before = fh.read()
    assert holdrepeat.mark_red_ci_attempt(d, SLUG, "") is False
    with open(path, "rb") as fh:
        assert fh.read() == before


def _observe(state_dir, number, reason):
    cond = {"number": number, "name": "c", "reason": reason, "blocked": True}
    return holdrepeat.observe(state_dir, SLUG, armed=False, conditions=[cond],
                              fingerprint="fp1", pr=1, now="t")


@pytest.mark.parametrize("first, second", [
    ((1, "a"), (1, "a")),  # no structural condition: record is rewritten
    ((7, "a"), (7, "b")),  # changed structural key: record is rewritten
    ((7, "a"), (1, "a")),  # structural hold becomes non-structural
    ((7, "a"), (7, "a")),  # repeat: record is updated in place
])
def test_observe_keeps_red_ci_marker(tmp_path, first, second):
    d = str(tmp_path)
    _observe(d, *first)
    assert holdrepeat.mark_red_ci_attempt(d, SLUG, "fp1") is True
    _observe(d, *second)
    assert holdrepeat.red_ci_attempted(d, SLUG, "fp1") is True


def test_human_only_eligible_cli_without_worktree_exits_10(tmp_path):
    d = str(tmp_path)
    _seed(d)
    proc = subprocess.run(
        [sys.executable, "-m", "harness.holdrepeat", "human-only-eligible",
         "--state-dir", d, "--slug", SLUG],
        cwd=HARNESS_ROOT, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 10, proc.stderr
    assert "7 plan-auto-merge-hold" in proc.stdout
