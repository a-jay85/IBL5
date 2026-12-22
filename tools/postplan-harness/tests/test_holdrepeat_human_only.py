"""Human-only hold classifier: `holdrepeat.human_only_names` and the `human-only-eligible` CLI.

Records are seeded through `holdrepeat.observe`, the production writer, so the record shape is
never hand-built.
"""
import json
import os
import subprocess
import sys

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS_ROOT)

from harness import holdrepeat

SLUG = "human-only-slug"


def _cond(n, reason="r"):
    return {"number": n, "name": f"cond-{n}", "blocked": True, "reason": reason}


def _seed(state_dir, nums, slug=SLUG, fp="fp"):
    holdrepeat.observe(state_dir, slug, armed=False,
                       conditions=[_cond(n) for n in nums],
                       fingerprint=fp, pr=1, now="t")


def _set_hold_set(state_dir, hold_set):
    rec = holdrepeat.load_record(state_dir, SLUG)
    rec["hold_set"] = hold_set
    holdrepeat._save_record(state_dir, SLUG, rec)


def test_subset_is_eligible(tmp_path):
    d = str(tmp_path)
    _seed(d, [1, 3, 8])
    assert holdrepeat.human_only_names(d, SLUG) == (
        "1 manual-testing-clearance, 3 unresolved-MISSING-items, 8 ui-review-floor")


def test_single_condition_each(tmp_path):
    d = str(tmp_path)
    expected = {
        1: "1 manual-testing-clearance",
        3: "3 unresolved-MISSING-items",
        8: "8 ui-review-floor",
    }
    for n, text in expected.items():
        _seed(d, [n])
        assert holdrepeat.human_only_names(d, SLUG) == text


def test_foreign_condition_not_eligible(tmp_path):
    d = str(tmp_path)
    _seed(d, [1, 8, 2])
    assert holdrepeat.human_only_names(d, SLUG) is None


def test_empty_hold_set_not_eligible(tmp_path):
    d = str(tmp_path)
    _seed(d, [8])
    _set_hold_set(d, [])
    assert holdrepeat.human_only_names(d, SLUG) is None


@pytest.mark.parametrize("bad", [[8], [[]], [["8"]], [[True]]])
def test_malformed_entries_not_eligible(tmp_path, bad):
    d = str(tmp_path)
    _seed(d, [8])
    _set_hold_set(d, bad)
    assert holdrepeat.human_only_names(d, SLUG) is None


def test_missing_and_unreadable_record(tmp_path):
    d = str(tmp_path)
    assert holdrepeat.human_only_names(d, "no-such-slug") is None
    _seed(d, [8])
    with open(holdrepeat.record_path(d, SLUG), "w") as fh:
        fh.write("{not json")
    assert holdrepeat.human_only_names(d, SLUG) is None
    _seed(d, [8], slug="wrong-schema")
    rec = holdrepeat.load_record(d, "wrong-schema")
    rec["schema_version"] = -1
    holdrepeat._save_record(d, "wrong-schema", rec)
    assert holdrepeat.human_only_names(d, "wrong-schema") is None


def test_fingerprint_match_and_mismatch(tmp_path):
    d = str(tmp_path)
    _seed(d, [1, 8], fp="fp-a")
    names = "1 manual-testing-clearance, 8 ui-review-floor"
    assert holdrepeat.human_only_names(d, SLUG, current_fp="fp-a") == names
    assert holdrepeat.human_only_names(d, SLUG, current_fp="fp-b") is None
    assert holdrepeat.human_only_names(d, SLUG, current_fp=None) == names


def test_empty_fingerprint_never_matches(tmp_path):
    # `fingerprint()` returns "" on failure; "" == "" must not count as unchanged.
    d = str(tmp_path)
    _seed(d, [1, 8], fp="")
    assert holdrepeat.human_only_names(d, SLUG, current_fp="") is None
    _seed(d, [1, 8], fp="fp-a")
    assert holdrepeat.human_only_names(d, SLUG, current_fp="") is None


def _run_cli(d, slug):
    env = dict(os.environ, PYTHONPATH=HARNESS_ROOT)
    return subprocess.run(
        [sys.executable, "-m", "harness.holdrepeat", "human-only-eligible",
         "--state-dir", d, "--slug", slug],
        capture_output=True, text=True, env=env, cwd=HARNESS_ROOT, timeout=60)


def test_cli_exit_codes(tmp_path):
    d = str(tmp_path)
    _seed(d, [1, 8], slug="ok")
    _seed(d, [1, 8, 2], slug="bad")
    ok = _run_cli(d, "ok")
    assert ok.returncode == 10
    assert ok.stdout.strip() == "1 manual-testing-clearance, 8 ui-review-floor"
    bad = _run_cli(d, "bad")
    assert bad.returncode == 0
    assert bad.stdout == ""
    none = _run_cli(d, "none")
    assert none.returncode == 0
    assert none.stdout == ""
    with open(holdrepeat.record_path(d, "broken"), "w") as fh:
        json.dump({"schema_version": -1}, fh)
    broken = _run_cli(d, "broken")
    assert broken.returncode == 0
    assert broken.stdout == ""


# Condition 7 is retired. An old record may still carry its row; it must read as absent.

_OLD_7_ROW = [7, "plan-auto-merge-hold", "plan sets auto_merge: false"]


def _rebase_cli(d, slug):
    env = dict(os.environ, PYTHONPATH=HARNESS_ROOT)
    return subprocess.run(
        [sys.executable, "-m", "harness.holdrepeat", "rebase-eligible",
         "--state-dir", d, "--slug", slug],
        capture_output=True, text=True, env=env, cwd=HARNESS_ROOT, timeout=60)


def _old_record(d, slug, rows):
    _seed(d, [8], slug=slug)
    rec = holdrepeat.load_record(d, slug)
    rec["hold_set"] = rows
    holdrepeat._save_record(d, slug, rec)


def test_retired_7_alone_never_declines_or_rebases(tmp_path):
    d = str(tmp_path)
    _old_record(d, "old7", [_OLD_7_ROW])
    _old_record(d, "empty", [])
    for slug in ("old7", "empty"):
        assert holdrepeat.human_only_names(d, slug) is None, slug
        assert holdrepeat.rebase_only_eligible(d, slug) is False, slug
    old = _run_cli(d, "old7")
    ref = _run_cli(d, "empty")
    assert (old.returncode, old.stdout) == (ref.returncode, ref.stdout) == (0, "")
    old_r = _rebase_cli(d, "old7")
    ref_r = _rebase_cli(d, "empty")
    assert (old_r.returncode, old_r.stdout) == (ref_r.returncode, ref_r.stdout) == (0, "")


@pytest.mark.parametrize("rows, declined", [
    ([_OLD_7_ROW], False),
    ([[3, "unresolved-MISSING-items", "MISSING: t.php"], _OLD_7_ROW], True),
])
def test_retired_7_alone_never_trips_the_repeat_decline(tmp_path, rows, declined):
    d = str(tmp_path)
    _old_record(d, "s", rows)
    rec = holdrepeat.load_record(d, "s")
    rec.update(structural_key="k", dm_sent_key="k", fingerprint="fp")
    holdrepeat._save_record(d, "s", rec)
    assert holdrepeat.should_decline(d, "s", "fp")[0] is declined


def test_retired_7_beside_3_acts_like_3(tmp_path):
    d = str(tmp_path)
    three = [[3, "unresolved-MISSING-items", "MISSING: t.php"]]
    _old_record(d, "both", three + [_OLD_7_ROW])
    _old_record(d, "three", three)
    for slug in ("both", "three"):
        assert holdrepeat.human_only_names(d, slug) == "3 unresolved-MISSING-items", slug
        assert holdrepeat.rebase_only_eligible(d, slug) is True, slug
    both = _run_cli(d, "both")
    only = _run_cli(d, "three")
    assert (both.returncode, both.stdout) == (only.returncode, only.stdout) == (10, "3 unresolved-MISSING-items\n")
    assert _rebase_cli(d, "both").returncode == _rebase_cli(d, "three").returncode == 10
