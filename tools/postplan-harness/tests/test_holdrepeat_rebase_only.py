"""Rebase-only eligibility: `holdrepeat.rebase_only_eligible`, its CLI, and `refresh_fingerprint`.

Records are seeded through `holdrepeat.observe`, the production writer, so the record shape is
never hand-built.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import holdrepeat, unplanned_scope

SLUG = "rebase-only-slug"


def _cond(n, reason="r"):
    return {"number": n, "name": f"cond-{n}", "blocked": True, "reason": reason}


def _seed(state_dir, nums, slug=SLUG):
    holdrepeat.observe(state_dir, slug, armed=False,
                       conditions=[_cond(n) for n in nums],
                       fingerprint="fp", pr=1, now="t")


KEPT_ITEM = "[unplanned-scope] Adds bin/foo helper. Next action: keep."
KEPT_FID = {"review_items": [{"verdict": "NOT READY", "blocking": [KEPT_ITEM]}],
            "kept_unplanned": [unplanned_scope.title_of("- [BLOCKING] " + KEPT_ITEM)],
            "kept_owner_scope": []}


def _sg():
    return _cond(18, holdrepeat.SELF_GOVERNING_REASON)


def _observe(state_dir, conditions, slug=SLUG, fp="fp", fidelity=None):
    holdrepeat.observe(state_dir, slug, armed=False, conditions=conditions,
                       fingerprint=fp, pr=1, now="t", fidelity=fidelity)
    rec = holdrepeat.load_record(state_dir, slug)
    assert rec is not None, "observe wrote no record; this case would pass for the wrong reason"
    return rec


def _kinds(rec):
    return sorted(rec.get("hold_kinds") or [])


def test_eligible_for_7_and_8(tmp_path):
    d = str(tmp_path)
    _seed(d, [7, 8])
    assert holdrepeat.rebase_only_eligible(d, SLUG) is True


def test_eligible_for_condition_3_only(tmp_path):
    d = str(tmp_path)
    holdrepeat.observe(d, SLUG, armed=False,
                       conditions=[_cond(3, "MISSING-FILE: ibl5/classes/Foo.php")],
                       fingerprint="fp", pr=1, now="t")
    assert holdrepeat.rebase_only_eligible(d, SLUG) is True


def test_not_eligible_when_machine_fixable_condition_present(tmp_path):
    d = str(tmp_path)
    _seed(d, [7, 15], slug="a")
    _seed(d, [3, 12], slug="b")
    assert holdrepeat.rebase_only_eligible(d, "a") is False
    assert holdrepeat.rebase_only_eligible(d, "b") is False


@pytest.mark.parametrize("state", ["SELF-GOVERNING", "ONE-WAY"])
def test_eligible_for_merge_danger_kind(tmp_path, state):
    d = str(tmp_path)
    holdrepeat.observe(d, SLUG, armed=False,
                       conditions=[_cond(18, f"state={state}")],
                       fingerprint="fp", pr=1, now="t")
    assert holdrepeat.rebase_only_eligible(d, SLUG) is True
    holdrepeat.observe(d, SLUG, armed=False,
                       conditions=[_cond(7), _cond(18, f"state={state}")],
                       fingerprint="fp", pr=1, now="t")
    assert holdrepeat.rebase_only_eligible(d, SLUG) is True


@pytest.mark.parametrize("reason", ["state=MISSING", "state=MISSING after 1 retry",
                                    "state=MALFORMED", "state=UNREADABLE"])
def test_not_eligible_for_fixable_merge_danger_state(tmp_path, reason):
    d = str(tmp_path)
    holdrepeat.observe(d, SLUG, armed=False, conditions=[_cond(7), _cond(18, reason)],
                       fingerprint="fp", pr=1, now="t")
    assert holdrepeat.rebase_only_eligible(d, SLUG) is False


def test_merge_danger_kind_does_not_admit_other_conditions(tmp_path):
    d = str(tmp_path)
    holdrepeat.observe(d, SLUG, armed=False,
                       conditions=[_cond(15), _cond(18, "state=SELF-GOVERNING")],
                       fingerprint="fp", pr=1, now="t")
    assert holdrepeat.rebase_only_eligible(d, SLUG) is False


def test_kept_scope_kind_does_not_admit_18(tmp_path):
    d = str(tmp_path)
    _seed(d, [7, 18])
    rec = holdrepeat.load_record(d, SLUG)
    rec["hold_kinds"] = [holdrepeat.KIND_KEPT_SCOPE]
    holdrepeat._save_record(d, SLUG, rec)
    assert holdrepeat.rebase_only_eligible(d, SLUG) is False


@pytest.mark.parametrize("bad", [None, "18:self-governing", ["18:bogus"], [18]])
def test_malformed_kinds_keep_18_out(tmp_path, bad):
    d = str(tmp_path)
    holdrepeat.observe(d, SLUG, armed=False, conditions=[_cond(18, "state=ONE-WAY")],
                       fingerprint="fp", pr=1, now="t")
    rec = holdrepeat.load_record(d, SLUG)
    rec["hold_kinds"] = bad
    holdrepeat._save_record(d, SLUG, rec)
    assert holdrepeat.rebase_only_eligible(d, SLUG) is False


def test_cli_eligible_for_merge_danger_kind(tmp_path):
    d = str(tmp_path)
    holdrepeat.observe(d, SLUG, armed=False, conditions=[_cond(18, "state=ONE-WAY")],
                       fingerprint="fp", pr=1, now="t")
    assert holdrepeat.main(["rebase-eligible", "--state-dir", d, "--slug", SLUG]) == 10


def test_not_eligible_for_condition_13(tmp_path):
    d = str(tmp_path)
    _seed(d, [13])
    assert holdrepeat.rebase_only_eligible(d, SLUG) is False


def test_not_eligible_without_record(tmp_path):
    d = str(tmp_path)
    assert holdrepeat.rebase_only_eligible(d, "no-such-slug") is False
    _seed(d, [7])
    rec = holdrepeat.load_record(d, SLUG)
    rec["schema_version"] = -1
    holdrepeat._save_record(d, SLUG, rec)
    assert holdrepeat.rebase_only_eligible(d, SLUG) is False


def test_not_eligible_for_empty_hold_set(tmp_path):
    d = str(tmp_path)
    _seed(d, [7])
    rec = holdrepeat.load_record(d, SLUG)
    rec["hold_set"] = []
    holdrepeat._save_record(d, SLUG, rec)
    assert holdrepeat.rebase_only_eligible(d, SLUG) is False


def test_eligible_for_kept_scope_12_with_kind(tmp_path):
    d = str(tmp_path)
    rec_a = _observe(d, [_cond(12)], slug="a", fidelity=KEPT_FID)
    rec_b = _observe(d, [_cond(7), _cond(12)], slug="b", fidelity=KEPT_FID)
    assert _kinds(rec_a) == [holdrepeat.KIND_KEPT_SCOPE]
    assert _kinds(rec_b) == [holdrepeat.KIND_KEPT_SCOPE]
    assert holdrepeat.rebase_only_eligible(d, "a") is True
    assert holdrepeat.rebase_only_eligible(d, "b") is True


def test_not_eligible_for_bare_12(tmp_path):
    d = str(tmp_path)
    rec_a = _observe(d, [_cond(7), _cond(12)], slug="a")
    rec_b = _observe(d, [_cond(7), _cond(12), _sg()], slug="b")
    assert _kinds(rec_a) == []
    assert _kinds(rec_b) == [holdrepeat.KIND_SELF_GOVERNING]
    assert holdrepeat.rebase_only_eligible(d, "a") is False
    assert holdrepeat.rebase_only_eligible(d, "b") is False


def test_eligible_for_self_governing_18(tmp_path):
    d = str(tmp_path)
    rec = _observe(d, [_sg()])
    assert _kinds(rec) == [holdrepeat.KIND_SELF_GOVERNING]
    assert holdrepeat.rebase_only_eligible(d, SLUG) is True


def test_not_eligible_for_18_without_self_governing_kind(tmp_path):
    d = str(tmp_path)
    rec = _observe(d, [_cond(7), _cond(18)])
    assert _kinds(rec) == []
    assert holdrepeat.rebase_only_eligible(d, SLUG) is False


def test_not_eligible_for_12_mixed_with_11_or_16(tmp_path):
    d = str(tmp_path)
    rec_a = _observe(d, [_cond(7), _cond(11), _cond(12)], slug="a", fidelity=KEPT_FID)
    rec_b = _observe(d, [_cond(7), _cond(12), _cond(16)], slug="b", fidelity=KEPT_FID)
    assert _kinds(rec_a) == [holdrepeat.KIND_KEPT_SCOPE]
    assert _kinds(rec_b) == [holdrepeat.KIND_KEPT_SCOPE]
    assert holdrepeat.rebase_only_eligible(d, "a") is False
    assert holdrepeat.rebase_only_eligible(d, "b") is False


def test_condition_1_stays_out_of_rebase_only(tmp_path):
    d = str(tmp_path)
    _observe(d, [_cond(1)], slug="a")
    _observe(d, [_cond(1), _cond(7)], slug="b")
    _observe(d, [_cond(1), _cond(12)], slug="c", fidelity=KEPT_FID)
    assert holdrepeat.rebase_only_eligible(d, "a") is False
    assert holdrepeat.rebase_only_eligible(d, "b") is False
    assert holdrepeat.rebase_only_eligible(d, "c") is False


def test_current_fp_must_equal_record_fingerprint(tmp_path):
    d = str(tmp_path)
    _seed(d, [7, 8])
    assert holdrepeat.rebase_only_eligible(d, SLUG, current_fp="fp") is True
    assert holdrepeat.rebase_only_eligible(d, SLUG, current_fp="other") is False
    assert holdrepeat.rebase_only_eligible(d, SLUG, current_fp=None) is True


def test_record_without_fingerprint_not_eligible_with_current_fp(tmp_path):
    d = str(tmp_path)
    _observe(d, [_cond(7)], slug="a", fp="")
    assert holdrepeat.rebase_only_eligible(d, "a", current_fp="") is False
    _seed(d, [7], slug="b")
    rec = holdrepeat.load_record(d, "b")
    del rec["fingerprint"]
    holdrepeat._save_record(d, "b", rec)
    assert holdrepeat.rebase_only_eligible(d, "b", current_fp="abc") is False


def test_cli_exit_codes(tmp_path):
    d = str(tmp_path)
    _seed(d, [7, 8], slug="ok")
    _seed(d, [7, 15], slug="bad")
    argv = ["rebase-eligible", "--state-dir", d, "--slug"]
    assert holdrepeat.main(argv + ["ok"]) == 10
    assert holdrepeat.main(argv + ["bad"]) == 0
    assert holdrepeat.main(argv + ["none"]) == 0


def test_cli_rebase_eligible_accepts_owner_only_kinds(tmp_path):
    d = str(tmp_path)
    _observe(d, [_cond(7), _cond(12)], slug="k", fidelity=KEPT_FID)
    assert holdrepeat.main(["rebase-eligible", "--state-dir", d, "--slug", "k"]) == 10


def test_cli_rebase_eligible_rejects_bare_12(tmp_path):
    d = str(tmp_path)
    _observe(d, [_cond(7), _cond(12)], slug="bare")
    assert holdrepeat.main(["rebase-eligible", "--state-dir", d, "--slug", "bare"]) == 0


def test_cli_fails_open_to_not_eligible(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("boom")
    monkeypatch.setattr(holdrepeat, "rebase_only_eligible", boom)
    assert holdrepeat.main(["rebase-eligible", "--state-dir", str(tmp_path),
                            "--slug", SLUG]) == 0


def test_cli_rejects_missing_slug(tmp_path):
    with pytest.raises(SystemExit) as exc:
        holdrepeat.main(["rebase-eligible", "--state-dir", str(tmp_path)])
    assert exc.value.code == 2


# --- Phase 4: refresh_fingerprint ------------------------------------------------------

def test_refresh_fingerprint_updates_only_fingerprint(tmp_path):
    d = str(tmp_path)
    conds = [_cond(7), _cond(8)]
    holdrepeat.observe(d, SLUG, armed=False, conditions=conds, fingerprint="fp", pr=1, now="t")
    holdrepeat.mark_dm_sent(d, SLUG, holdrepeat.structural_key(conds))
    before = holdrepeat.load_record(d, SLUG)
    assert holdrepeat.refresh_fingerprint(d, SLUG, "new", "t2") is True
    after = holdrepeat.load_record(d, SLUG)
    assert after["fingerprint"] == "new"
    assert after["updated_at"] == "t2"
    for key in ("hold_set", "structural", "structural_key", "repeat_count", "dm_sent_key"):
        assert after[key] == before[key], key


def test_refresh_fingerprint_unknown_slug_writes_nothing(tmp_path):
    d = str(tmp_path)
    assert holdrepeat.refresh_fingerprint(d, "no-such-slug", "new", "t2") is False
    assert os.listdir(d) == []


def test_refresh_fingerprint_empty_fp_is_noop(tmp_path):
    d = str(tmp_path)
    _seed(d, [7])
    path = holdrepeat.record_path(d, SLUG)
    before = open(path, "rb").read()
    assert holdrepeat.refresh_fingerprint(d, SLUG, "", "t2") is False
    assert open(path, "rb").read() == before
