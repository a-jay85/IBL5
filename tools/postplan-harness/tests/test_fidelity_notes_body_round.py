"""READY WITH NOTES body-only notes round: eligibility mode, gate, and runner wiring.

A READY WITH NOTES verdict with any `pr-copy` note gets a PR-body-only pass of
find/replace edits before the notes are filed, with one retry on recheck evidence.
Followups still file, and bypass requests are never rewritten or filed.
"""
from __future__ import annotations

import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import body_edits, fidelity, llm_calls
from harness.state import UsageLedger

from test_fidelity_body_only_round import _BodySeqGh
from test_fidelity_body_recheck import (TREE_1, VERDICT1_PURE_BODY, _body_only_git,
                                        _cleanup, _FakeGit, _found_plan, _item, _pass_all,
                                        _prior, _RecheckLlm, _Res, git_shim)  # noqa: F401

PLAN_HASH = "a" * 64

VERDICT_RWN = (
    "REVIEW-COVERAGE: CURRENT\n"
    "4. PR body vs. reality: the body says \"23-case\"; the file has 26 cases.\n"
    "Passed: 1, 2, 3, 5, 6.\n\n"
    "## FINDINGS\n"
    "- [NOTE] Check 4: the PR body claims a \"23-case\" test file; `ibl5/tests/FooTest.php` "
    "carries 26 `test` methods.\n\n"
    "READY WITH NOTES\n\n"
    "## DIGEST\n**What changed:** x\n**Why:** x\n**Risk:** x\n**Rollback:** x\n**Verified:** x\n"
)

_FOLLOWUP = {"title": "Guard the empty roster", "kind": "followup",
             "detail": "RosterParser::parse() crashes on an empty roster."}
_PR_COPY = {"title": "Fix the stale case count in the PR body", "kind": "pr-copy",
            "harm": "none",
            "detail": "The body misstates the count: it says 23 cases and the file has 26."}
_OMISSION = {"title": "Say the retry count in the PR body", "kind": "pr-copy",
             "harm": "none",
             "detail": "The PR body leaves out that the client retries 3 times."}
_BYPASS = {"title": "Refresh the no-adr line", "kind": "pr-copy", "harm": "none",
           "detail": "The PR body's no-adr line is stale."}
_PLAN_BLOCK = "<!-- plan-checks:begin -->\nQkFTRTY0QkxPQg==\n<!-- plan-checks:end -->"
_BLOCK_BODY = f"BEFORE body prose\n\n{_PLAN_BLOCK}\n"


# ---------------------------------------------------------------------------
# Phase 1: characterization (passes on master)
# ---------------------------------------------------------------------------

def test_eligibility_default_mode_still_declines_ready_with_notes():
    got = fidelity.body_recheck_eligibility(VERDICT_RWN, TREE_1, TREE_1, PLAN_HASH, PLAN_HASH)
    assert got == (None, "prior-verdict-unparsed")


def _drive_notes(tmp_path, pr, notes, extra_scripts=None, bodies=None, git=None, capture=None):
    gh = _BodySeqGh(str(tmp_path), bodies or ["BEFORE body prose"],
                    fixture={"pr_number": pr})
    git = git or _body_only_git()
    scripts = {
        "plan-fidelity-review": [VERDICT_RWN],
        "fidelity-notes": [notes],
    }
    scripts.update(extra_scripts or {})
    llm = _RecheckLlm(UsageLedger(), scripts)
    res = _Res()
    if capture is not None:
        capture.update(gh=gh, res=res, llm=llm)
    runner._run_fidelity(llm, str(tmp_path), str(tmp_path), git, gh,
                         _found_plan(tmp_path), "diff", "original-body", pr,
                         "dead" * 10, TREE_1, False, lambda _m: None, res)
    return res, llm, gh, git


def _created_titles(gh):
    return [a["title"] for a in gh.actions() if a["action"] == "followup_create"]


def test_notes_round_followup_and_misstated_files_followup_only(tmp_path, git_shim):
    pr = 9961
    try:
        res, llm, gh, git = _drive_notes(tmp_path, pr, [_PR_COPY, _FOLLOWUP], {
            FIX: [_edits()], RECHECK: [_pass_all]})
        assert res.fidelity["notes_round"]["outcome"] == "ready"
        assert res.fidelity["notes_round"]["body_fixed"] is True
        assert [n["title"] for n in res.fidelity["filed_notes"]] == [_FOLLOWUP["title"]]
        assert _created_titles(gh) == [_FOLLOWUP["title"]]
        assert _body_edits(gh)[-1].startswith("FIXED body prose")
        assert git.head_tree() == TREE_1
    finally:
        _cleanup(pr, f"{pr}-2")


# ---------------------------------------------------------------------------
# Phase 2: eligibility notes mode, gate, fix call
# ---------------------------------------------------------------------------

def test_pr_copy_round_findings_mixed_returns_pr_copy_only():
    got = fidelity.pr_copy_round_findings([_FOLLOWUP, _PR_COPY])
    assert got == [f"{_PR_COPY['title']}: {_PR_COPY['detail']}"]


def test_pr_copy_round_findings_empty_returns_none():
    assert fidelity.pr_copy_round_findings([]) is None


def test_pr_copy_round_findings_all_pr_copy_returns_texts():
    got = fidelity.pr_copy_round_findings([_PR_COPY])
    assert got == [f"{_PR_COPY['title']}: {_PR_COPY['detail']}"]


def test_eligibility_notes_mode_accepts_ready_with_notes():
    got = fidelity.body_recheck_eligibility(VERDICT_RWN, TREE_1, TREE_1, PLAN_HASH,
                                            PLAN_HASH, notes=["F"])
    assert got == (["F"], None)


def test_eligibility_notes_mode_declines_not_ready_and_tree_change():
    got = fidelity.body_recheck_eligibility(VERDICT1_PURE_BODY, TREE_1, TREE_1, PLAN_HASH,
                                            PLAN_HASH, notes=["F"])
    assert got == (None, "prior-verdict-unparsed")
    got = fidelity.body_recheck_eligibility(VERDICT_RWN, TREE_1, "b" * 40, PLAN_HASH,
                                            PLAN_HASH, notes=["F"])
    assert got == (None, "tree-changed")


def test_eligibility_default_mode_still_accepts_not_ready_body_findings():
    got, reason = fidelity.body_recheck_eligibility(VERDICT1_PURE_BODY, TREE_1, TREE_1,
                                                    PLAN_HASH, PLAN_HASH)
    assert reason is None and got and got[0].startswith("- [BLOCKING] Check 4")


def test_fix_pr_copy_notes_returns_the_new_body(tmp_path):
    edit = {"find": "OLD", "replace": "NEW"}
    llm = _RecheckLlm(UsageLedger(), {
        "plan-fidelity-notes-body-fix-2": [{"edits": [edit]}]})
    got = fidelity.fix_pr_copy_notes(llm, "OLD body", ["F"], str(tmp_path), round_num=1)
    assert got == [edit]
    assert llm.calls == [("plan-fidelity-notes-body-fix-2", "sonnet")]
    assert "OLD body" in llm.prompts["plan-fidelity-notes-body-fix-2"]


def test_fix_prompt_masks_plan_checks_blob(tmp_path):
    llm = _RecheckLlm(UsageLedger(), {
        "plan-fidelity-notes-body-fix-2": [_edits()]})
    fidelity.fix_pr_copy_notes(llm, _BLOCK_BODY, ["F"], str(tmp_path), round_num=1)
    prompt = llm.prompts["plan-fidelity-notes-body-fix-2"]
    assert body_edits.MASK in prompt
    assert "QkFTRTY0QkxPQg==" not in prompt


def test_body_edits_envelope_variants_unwrapped(tmp_path):
    edit = {"find": "OLD", "replace": "NEW"}
    for reply in ({"result": {"edits": [edit]}}, [edit]):
        llm = _RecheckLlm(UsageLedger(), {"plan-fidelity-notes-body-fix-2": [reply]})
        assert fidelity.fix_pr_copy_notes(llm, "OLD body", ["F"], str(tmp_path),
                                          round_num=1) == [edit]
    llm = _RecheckLlm(UsageLedger(), {"plan-fidelity-notes-body-fix-2": [{"body": "x"}]})
    assert fidelity.fix_pr_copy_notes(llm, "OLD body", ["F"], str(tmp_path),
                                      round_num=1) is None
    audit = json.loads((tmp_path / "notes-body-fix-2.json").read_text())
    assert audit["error"]


def test_recheck_prompt_judges_omission_in_notes_mode_only():
    args = (["F"], [], "old", "new", "M\tx\n", "evidence")
    assert llm_calls._OMISSION_RESOLVED_RULE in llm_calls.pr_body_recheck_prompt(
        *args, notes_mode=True)
    assert llm_calls._OMISSION_RESOLVED_RULE not in llm_calls.pr_body_recheck_prompt(*args)


def test_body_recheck_decline_fills_evidence(tmp_path):
    pr = 990101
    reply = {"findings": [_item("F1", "unresolved", "no hunk shows the 3 retries")],
             "hunks": [_item("H1", "unsupported", "diff shows no retry")]}

    def _run(git, out):
        llm = _RecheckLlm(UsageLedger(), {"plan-fidelity-body-recheck-2": [reply]})
        got = fidelity.body_recheck(
            llm, git, str(tmp_path), str(tmp_path), _found_plan(tmp_path), "dead" * 10,
            "Body.\n\nAdded wording about attempts.", "Body.", pr,
            _prior(tmp_path, VERDICT_RWN), "M\tx\n", PLAN_HASH, PLAN_HASH,
            round_num=1, notes=["F"], evidence=out)
        assert got[0] is None
        return got[3]

    try:
        evidence: dict = {}
        assert _run(_FakeGit(), evidence) == "recheck-unresolved"
        assert evidence["F1"] == "no hunk shows the 3 retries"
        assert "Added wording about attempts." in evidence["H1"]
        assert "diff shows no retry" in evidence["H1"]
        untouched: dict = {}
        assert _run(_FakeGit(tree="beef" * 10), untouched) == "tree-changed"
        assert untouched == {}
    finally:
        _cleanup(f"{pr}-2")


# ---------------------------------------------------------------------------
# Phase 3: runner wiring
# ---------------------------------------------------------------------------

FIX = "plan-fidelity-notes-body-fix-2"
RECHECK = "plan-fidelity-body-recheck-2"
_FIXED_BODY = "FIXED body prose: the file has 26 cases."
FIX_RETRY = FIX + "-retry"
RECHECK_RETRY = RECHECK + "-retry"


def _edits(find="BEFORE body prose", replace=_FIXED_BODY):
    return {"edits": [{"find": find, "replace": replace}]}


def _fail(prompt):
    """A recheck reply that leaves F1 open and supports every added hunk."""
    hids = re.findall(r"^(H\d+) \((?:insert|replace)\):", prompt, re.M)
    return {"findings": [_item("F1", "unresolved", "CHECKER-EVIDENCE-7")],
            "hunks": [_item(h, "supported") for h in hids]}


def _body_edits(gh):
    return [a["body"] for a in gh.actions() if a["action"] == "pr_edit_body"]


def test_notes_round_all_pr_copy_ends_ready(tmp_path, git_shim):
    pr = 9962
    try:
        res, llm, gh, git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits()], RECHECK: [_pass_all]})
        assert _body_edits(gh)[-1].startswith("FIXED body prose")
        assert [p for p, _m in llm.calls if p == FIX] == [FIX]
        path2 = fidelity.verdict_path(f"{pr}-2")
        assert fidelity.parse_verdict(path2) == "READY"
        assert res.fidelity["notes_round"]["outcome"] == "ready"
        assert res.fidelity["verdict_1"] == "READY WITH NOTES"
        assert res.fidelity["verdict_2"] == "READY"
        assert res.fidelity["reviewed_tree_2"] == TREE_1
        assert res.fidelity["verdict_path"] == path2
        assert res.fidelity["review_items"][-1]["remediation_sha"] == runner.BODY_ONLY_SHA
        terminal = fidelity.sticky_terminal(res.fidelity)
        assert terminal.startswith("READY (re-review)")
        assert fidelity._terminal_verdict_word(terminal) == "READY"
        assert _created_titles(gh) == []
        assert res.fidelity.get("filed_notes") is None
        assert res.fidelity.get("rounds", []) == []
        assert git.head_tree() == TREE_1
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_recheck_fail_keeps_notes_and_files(tmp_path, git_shim):
    pr = 9963
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits()], RECHECK: [_fail],
            FIX_RETRY: [_edits()], RECHECK_RETRY: [_fail]})
        edits = _body_edits(gh)
        assert edits[-1] == "BEFORE body prose"
        assert any(e.startswith("FIXED body prose") for e in edits)
        assert res.fidelity["notes_round"]["outcome"] == "recheck-unresolved"
        assert res.fidelity.get("verdict_2") is None
        assert [n["title"] for n in res.fidelity["filed_notes"]] == [
            f"PR #{pr} copy: {_PR_COPY['title']}"]
        assert _created_titles(gh) == [f"PR #{pr} copy: {_PR_COPY['title']}"]
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_envelope_fix_declines_and_files(tmp_path, git_shim):
    pr = 9964
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [{"result": {"body": "x"}}]})
        assert res.fidelity["notes_round"]["outcome"] == "fix-unavailable"
        assert res.fidelity.get("verdict_2") is None
        assert _created_titles(gh) == [f"PR #{pr} copy: {_PR_COPY['title']}"]
        assert not [e for e in _body_edits(gh) if e.startswith("FIXED")]
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_protected_line_dropped_declines(tmp_path, git_shim):
    pr = 9965
    before = "# Title\nBEFORE body prose"
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits("# Title\n", "")]}, bodies=[before])
        assert res.fidelity["notes_round"]["outcome"] == "protected-line-dropped"
        assert not [e for e in _body_edits(gh) if not e.startswith("# Title")]
        assert _created_titles(gh) == [f"PR #{pr} copy: {_PR_COPY['title']}"]
        assert res.fidelity.get("verdict_2") is None
    finally:
        _cleanup(pr, f"{pr}-2")


def test_protected_lines_dropped_helper():
    before = "# Title\n<!-- marker -->\nprose"
    assert runner._protected_lines_dropped(before, "# Title\nprose") is True
    assert runner._protected_lines_dropped(before, "# Title\n<!-- marker -->\nnew prose") is False


def test_fix_pr_copy_notes_envelope_declines(tmp_path):
    for reply in ({"result": {"body": "x"}}, "a bare string", {"edits": []},
                  {"edits": [{"find": "", "replace": "x"}]},
                  {"edits": [{"find": "OLD"}]}):
        llm = _RecheckLlm(UsageLedger(), {"plan-fidelity-notes-body-fix-2": [reply]})
        assert fidelity.fix_pr_copy_notes(llm, "OLD body", ["F"], str(tmp_path),
                                          round_num=1) is None


class _RecheckBoom(RuntimeError):
    """Stands in for a git error or UsagePause raised inside body_recheck."""


def test_notes_round_recheck_raises_restores_body(tmp_path, git_shim):
    pr = 9966

    def _raise(_prompt):
        raise _RecheckBoom("recheck boom")

    cap: dict = {}
    try:
        with pytest.raises(_RecheckBoom):
            _drive_notes(tmp_path, pr, [_PR_COPY], {
                FIX: [_edits()], RECHECK: [_raise]}, capture=cap)
        gh, res = cap["gh"], cap["res"]
        edits = _body_edits(gh)
        assert any(e.startswith("FIXED body prose") for e in edits)
        assert edits[-1] == "BEFORE body prose"
        outcome = res.fidelity["notes_round"]["outcome"]
        assert outcome == "recheck-raised"
        # A raise is its own outcome; it must never read as a skipped recheck.
        assert outcome != "recheck-skipped"
        assert res.fidelity.get("verdict_2") is None
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_ready_records_body_only_remediation(tmp_path, git_shim):
    pr = 9967
    try:
        res, _llm, _gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits()], RECHECK: [_pass_all]})
        fid = res.fidelity
        assert fid["verdict_2"] == "READY"
        # These two hold on master too; the notes round must leave them alone.
        assert fid["findings_round"] == 0
        assert fid["rounds_completed"] == 0
        assert fid["remediation_sha"] == runner.BODY_ONLY_SHA
        assert runner._last_remediation_commit(fid) is None
        digest = ["**What changed:** a", "**Why:** b", "**Watch:** none",
                  "**Touches:** c", "**Machine-authored fixes:** none"]
        rows = fidelity.digest_rows_for_display(digest, fid)
        assert rows[4] == "**Machine-authored fixes:** none (post-plan remediation: body-only)"
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_declined_leaves_remediation_unset(tmp_path, git_shim):
    pr = 9968
    try:
        res, _llm, _gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits()], RECHECK: [_fail],
            FIX_RETRY: [_edits()], RECHECK_RETRY: [_fail]})
        assert res.fidelity["notes_round"]["outcome"] == "recheck-unresolved"
        assert res.fidelity["remediation_sha"] is None
    finally:
        _cleanup(pr, f"{pr}-2")


_COMMIT_SHA = "c0ffee" * 6 + "abcd"


def test_mark_notes_round_remediation_keeps_commit_sha():
    fid = {"remediation_sha": _COMMIT_SHA, "rounds": [{"remediation_sha": _COMMIT_SHA}]}
    runner._mark_notes_round_remediation(fid)
    assert fid["remediation_sha"] == _COMMIT_SHA
    assert runner._last_remediation_commit(fid) == _COMMIT_SHA


@pytest.mark.parametrize("fid", [{}, {"remediation_sha": None}, {"remediation_sha": ""}])
def test_mark_notes_round_remediation_fills_empty_slot(fid):
    runner._mark_notes_round_remediation(fid)
    assert fid["remediation_sha"] == runner.BODY_ONLY_SHA
    assert "findings_round" not in fid
    assert "rounds_completed" not in fid


# ---------------------------------------------------------------------------
# Find/replace guards, retry, filing split and bypass requests
# ---------------------------------------------------------------------------

def test_notes_round_plan_checks_block_bytes_unchanged(tmp_path, git_shim):
    pr = 9970
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits()], RECHECK: [_pass_all]}, bodies=[_BLOCK_BODY])
        assert res.fidelity["notes_round"]["outcome"] == "ready"
        final = _body_edits(gh)[-1]
        assert _FIXED_BODY in final
        assert _PLAN_BLOCK in final
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_find_inside_machine_block_refused(tmp_path, git_shim):
    pr = 9971
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits("QkFTRTY0QkxPQg", "CHANGED")], RECHECK: [_pass_all]},
            bodies=[_BLOCK_BODY])
        assert res.fidelity["notes_round"]["outcome"] == "edit-refused:edit-touches-machine-block"
        assert not [e for e in _body_edits(gh) if "CHANGED" in e]
        assert res.fidelity.get("verdict_2") is None
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_added_adr_edit_ok_marker_refused(tmp_path, git_shim):
    pr = 9972
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits()], RECHECK: [_fail],
            FIX_RETRY: [_edits(replace="FIXED <!-- adr-edit-ok: x -->")],
            RECHECK_RETRY: [_pass_all]})
        assert res.fidelity["notes_round"]["outcome"] == "bypass-marker-added"
        assert not [e for e in _body_edits(gh) if "adr-edit-ok" in e]
        assert _body_edits(gh)[-1] == "BEFORE body prose"
        assert res.fidelity.get("verdict_2") is None
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_omission_only_reaches_ready(tmp_path, git_shim):
    pr = 9973
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_OMISSION], {
            FIX: [_edits()], RECHECK: [_pass_all]})
        assert res.fidelity.get("verdict_2") == "READY"
        assert res.fidelity["notes_round"]["outcome"] == "ready"
        assert _created_titles(gh) == []
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_followup_and_omission_runs_round(tmp_path, git_shim):
    pr = 9974
    assert fidelity.pr_copy_round_findings([_FOLLOWUP, _OMISSION]) == [
        f"{_OMISSION['title']}: {_OMISSION['detail']}"]
    try:
        res, llm, gh, _git = _drive_notes(tmp_path, pr, [_OMISSION, _FOLLOWUP], {
            FIX: [_edits()], RECHECK: [_pass_all]})
        assert [p for p, _m in llm.calls if p == FIX] == [FIX]
        assert res.fidelity["notes_round"]["outcome"] == "ready"
        assert _created_titles(gh) == [_FOLLOWUP["title"]]
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_followup_blocks_ready_adoption(tmp_path, git_shim):
    pr = 9975
    try:
        res, _llm, _gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY, _FOLLOWUP], {
            FIX: [_edits()], RECHECK: [_pass_all]})
        assert res.fidelity["verdict_1"] == "READY WITH NOTES"
        assert res.fidelity.get("verdict_2") is None
        assert all(i.get("remediation_sha") != runner.BODY_ONLY_SHA
                   for i in res.fidelity["review_items"])
        terminal = fidelity.sticky_terminal(res.fidelity)
        assert fidelity._terminal_verdict_word(terminal) == "READY WITH NOTES"
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_retry_passes_after_one_decline(tmp_path, git_shim):
    pr = 9976
    try:
        res, llm, gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits()], RECHECK: [_fail],
            FIX_RETRY: [_edits()], RECHECK_RETRY: [_pass_all]})
        assert res.fidelity["notes_round"]["outcome"] == "ready"
        assert res.fidelity["notes_round"]["attempts"] == 2
        assert res.fidelity["verdict_2"] == "READY"
        assert _body_edits(gh)[-1].startswith("FIXED body prose")
        assert [p for p, _m in llm.calls if p.endswith("-retry")] == [FIX_RETRY, RECHECK_RETRY]
        assert _created_titles(gh) == []
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_retry_prompt_carries_recheck_evidence(tmp_path, git_shim):
    pr = 9977
    try:
        _res, llm, _gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits()], RECHECK: [_fail],
            FIX_RETRY: [_edits()], RECHECK_RETRY: [_pass_all]})
        assert "CHECKER-EVIDENCE-7" not in llm.prompts[FIX]
        assert "F1: CHECKER-EVIDENCE-7" in llm.prompts[FIX_RETRY]
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_two_declines_restore_body(tmp_path, git_shim):
    pr = 9978
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY], {
            FIX: [_edits()], RECHECK: [_fail],
            FIX_RETRY: [_edits()], RECHECK_RETRY: [_fail]})
        assert res.fidelity["notes_round"]["attempts"] == 2
        assert _body_edits(gh)[-1] == "BEFORE body prose"
        assert res.fidelity.get("verdict_2") is None
        assert _created_titles(gh) == [f"PR #{pr} copy: {_PR_COPY['title']}"]
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_omission_fix_failure_files_nothing(tmp_path, git_shim):
    pr = 9979
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_OMISSION], {
            FIX: [{"body": "x"}]})
        assert res.fidelity["notes_round"]["outcome"] == "fix-unavailable"
        assert _created_titles(gh) == []
        assert res.fidelity.get("verdict_2") is None
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_bypass_note_excluded_from_rewrite(tmp_path, git_shim):
    pr = 9980
    try:
        _res, llm, _gh, _git = _drive_notes(tmp_path, pr, [_PR_COPY, _BYPASS], {
            FIX: [_edits()], RECHECK: [_pass_all]})
        assert _PR_COPY["title"] in llm.prompts[FIX]
        assert _BYPASS["title"] not in llm.prompts[FIX]
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_bypass_note_not_filed(tmp_path, git_shim):
    pr = 9981
    try:
        res, llm, gh, _git = _drive_notes(tmp_path, pr, [_BYPASS])
        assert _created_titles(gh) == []
        assert [n["title"] for n in res.fidelity["bypass_notes"]] == [_BYPASS["title"]]
        assert not [p for p, _m in llm.calls if p.startswith("plan-fidelity-notes-body-fix")]
        assert res.fidelity.get("verdict_2") is None
    finally:
        _cleanup(pr, f"{pr}-2")


def test_notes_round_bypass_note_keeps_ready_with_notes(tmp_path, git_shim):
    pr = 9982
    try:
        res, _llm, gh, _git = _drive_notes(tmp_path, pr, [_OMISSION, _BYPASS], {
            FIX: [_edits()], RECHECK: [_pass_all]})
        assert res.fidelity["notes_round"]["outcome"] == "ready"
        assert res.fidelity["notes_round"]["body_fixed"] is True
        assert res.fidelity.get("verdict_2") is None
        assert _created_titles(gh) == []
        assert _body_edits(gh)[-1].startswith("FIXED body prose")
    finally:
        _cleanup(pr, f"{pr}-2")


def test_still_open_lists_bypass_note_by_name():
    fid = {
        "review_items": [{"verdict": "READY WITH NOTES", "blocking": [],
                          "notes": ["first", "second"]}],
        "filed_notes": [{"title": "Guard the empty roster", "state": "already tracked"}],
        "bypass_notes": [{"title": "Add <!-- no-adr: x --> to the body", "detail": ""}],
    }
    text = "\n".join(fidelity._status_sections(fid, "READY WITH NOTES"))
    assert "<! -- no-adr: x -->" in text
    assert "not filed: asks for a PR-body marker only the owner adds" in text
    assert "<!-- no-adr" not in text
    assert "more notes were not filed" not in text


def test_still_open_bypass_only_never_repeats_the_raw_marker():
    fid = {
        "review_items": [{"verdict": "READY WITH NOTES", "blocking": [],
                          "notes": ["Body count is stale",
                                    "Body needs <!-- no-adr: x --> line"]}],
        "filed_notes": [],
        "bypass_notes": [{"title": "Body needs <!-- no-adr: x --> line", "detail": ""}],
    }
    text = "\n".join(fidelity._status_sections(fid, "READY WITH NOTES"))
    assert text.count("no-adr: x") == 1
    assert "<!-- no-adr" not in text
    assert "1 more notes were not filed" in text
