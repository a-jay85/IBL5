"""In-run fix round: accept-or-discard state machine over the existing fixers."""
import hashlib
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import fix_round, mutation_repair
from harness.armable import holding_findings
from harness.labels import LABEL_IMPORTANT, render_body
from harness.state import ArmDecision, ConditionResult, Finding, HarnessError, RunResult
from harness.thread_ingestion import declined_body, fixed_body
from harness.usage_pause import UsagePause
from test_mutation_repair import (HELD_LINE, NEW_MATCH, OLD_MATCH, R40_DIFF, R40_FILE, R40_NEW,
                                  R40_OLD, R40_REPLACE, R40_TEXT, STALE_LINE, _plan_text,
                                  _row_block)

PR = 77
FIX = '{"verdict":"FIX","reason":"Added the guard"}'
DECLINE = '{"verdict":"DECLINE","reason":"already guarded","category":"already-fixed"}'


def _decision(*nums):
    return ArmDecision(armed=False, conditions=[ConditionResult(n, f"c{n}", True) for n in nums])


def _finding(path="ibl5/a.php", body="Guard the null row.", score=85):
    f = Finding(source="code-review", agent="A", path=path, line=3, body=body, score=score)
    f.label = LABEL_IMPORTANT
    return f


def _thread(cid, *, login="a-jay85", typ="User", path="ibl5/t.php", body="Please cache this."):
    return {"commentId": cid, "isResolved": False, "isOutdated": False, "path": path,
            "line": 4, "score": None, "body": body, "authorLogin": login, "authorType": typ}


class _Gh:
    def __init__(self, threads=()):
        self.threads = list(threads)
        self.resolved = []

    def pr_thread_ids(self, pr):
        return {t["commentId"] for t in self.threads}

    def trusted_open_threads(self, pr, include_outdated=False):
        return list(self.threads)

    def actions(self):
        return []

    def resolve_review_thread(self, pr, cid, body):
        self.resolved.append((cid, body))


class _BodyGh(_Gh):
    def __init__(self, body="orig"):
        super().__init__()
        self.body, self.edits = body, []

    def pr_body_fresh(self):
        return self.body

    def pr_edit_body(self, pr, body):
        self.edits.append((pr, body))
        self.body = body


class _Git:
    def __init__(self, undo_error=""):
        self.sha = "head0"
        self.n = 0
        self.drops = []
        self.undo_error = undo_error

    def head(self):
        return self.sha

    def is_dirty(self):
        return False

    def changed_files(self, base=None):
        return []

    def drop_commit(self, pre):
        self.drops.append(pre)
        if self.undo_error:
            return self.undo_error
        self.sha = pre
        return ""

    def commit(self, msg):
        self.n += 1
        self.sha = f"head{self.n}"
        return self.sha


class _Llm:
    def __init__(self, git, replies, *, on_call=None):
        self.git = git
        self.replies = list(replies)
        self.calls = 0
        self.kwargs = []
        self.on_call = on_call

    def call_tooled(self, purpose, model, prompt, **kw):
        self.calls += 1
        self.kwargs.append(kw)
        if self.on_call:
            self.on_call(self.calls)
        return self.replies.pop(0)


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _run(tmp_path, *, decision=None, res=None, gh=None, git=None, llm=None, recheck=None,
         already_tried=False, commit=None, clock=None, env=None, plan=None, inputs=None,
         mutation_check=None, fidelity_fix=None, conflict_rereview=None, prior=None,
         deadline_at=None, meta_fix=None, body_snapshot=None):
    git = git or _Git()
    res = res if res is not None else RunResult(terminal="x")
    gh = gh or _Gh()
    llm = llm or _Llm(git, [FIX])
    rec = fix_round.run_fix_round(
        decision=decision or _decision(2), res=res, gh=gh, llm=llm, git=git,
        worktree=str(tmp_path), plan=plan, pr=PR, out_dir=str(tmp_path), log=lambda m: None,
        commit=commit or (lambda msg: git.commit(msg)),
        recheck=recheck or (lambda pre: {"new_holding": [], "conformance_added": [],
                                         "degraded": False}),
        already_tried=already_tried, clock=clock or _Clock(), env=env or {}, inputs=inputs,
        mutation_check=mutation_check, fidelity_fix=fidelity_fix,
        conflict_rereview=conflict_rereview, prior=prior, deadline_at=deadline_at,
        meta_fix=meta_fix, body_snapshot=body_snapshot)
    return rec, res, gh, git, llm


def test_accepts_when_recheck_clean(tmp_path):
    res = RunResult(terminal="x")
    res.findings = [_finding()]
    rec, res, gh, git, _ = _run(tmp_path, res=res)
    assert rec["status"] == "accepted"
    assert rec["sha"] == "head1"
    assert gh.resolved == []
    assert rec["defer"] and rec["defer"][0]["kind"] == "fixed"
    assert os.path.exists(os.path.join(str(tmp_path), fix_round.RESULT_BASENAME))


def test_new_holding_finding_discards_commit(tmp_path):
    res = RunResult(terminal="x")
    res.findings = [_finding()]
    snap = list(res.findings)

    def rc(pre):
        res.findings = []        # the re-check replaced the list
        return {"new_holding": [("x", "y")], "conformance_added": [], "degraded": False}

    rec, res, gh, git, _ = _run(tmp_path, res=res, recheck=rc)
    assert rec["status"] == "rejected" and rec["reason"] == "new-finding"
    assert git.head() == "head0"
    assert res.findings == snap
    assert gh.resolved == []


def test_timeout_discards_without_push_or_reply(tmp_path):
    res = RunResult(terminal="x")
    res.findings = [_finding(), _finding(path="ibl5/b.php")]
    clock = _Clock()
    git = _Git()
    llm = _Llm(git, [FIX, FIX], on_call=lambda n: setattr(clock, "t", fix_round.DEADLINE_S + 1))
    rec, res, gh, git, llm = _run(tmp_path, res=res, git=git, llm=llm, clock=clock)
    assert rec["status"] == "rejected" and rec["reason"] == "timeout"
    assert git.drops == ["head0"]
    assert gh.resolved == []
    assert llm.calls == 1


def test_commit_denial_discards(tmp_path):
    res = RunResult(terminal="x")
    res.findings = [_finding()]

    def deny(msg):
        raise HarnessError("pre-commit-denied", "hook refused")

    rec, *_ = _run(tmp_path, res=res, commit=deny)
    assert rec["status"] == "rejected"
    assert rec["reason"] == "error:pre-commit-denied"


def test_usage_pause_drops_commit_and_reraises(tmp_path):
    res = RunResult(terminal="x")
    res.findings = [_finding(), _finding(path="ibl5/b.php")]
    git = _Git()

    def pause(n):
        if n == 2:
            raise UsagePause("limit") if _pause_takes_arg() else UsagePause()

    llm = _Llm(git, [FIX, FIX], on_call=pause)
    with pytest.raises(UsagePause):
        _run(tmp_path, res=res, git=git, llm=llm)
    assert git.head() == "head0"
    with open(os.path.join(str(tmp_path), fix_round.RESULT_BASENAME)) as fh:
        assert json.load(fh)["status"] == "aborted"


def _pause_takes_arg():
    try:
        UsagePause("x")
        return True
    except TypeError:
        return False


def test_undo_failure_raises_fail_closed(tmp_path):
    res = RunResult(terminal="x")
    res.findings = [_finding()]
    git = _Git(undo_error="not uptodate")
    with pytest.raises(HarnessError) as ei:
        _run(tmp_path, res=res, git=git,
             recheck=lambda pre: {"new_holding": ["k"], "conformance_added": [],
                                  "degraded": False})
    assert ei.value.kind == "fix-round-undo-failed"


def test_second_call_is_noop(tmp_path):
    res = RunResult(terminal="x")
    res.findings = [_finding()]
    rec, res, gh, git, llm = _run(tmp_path, res=res)
    res.fix_round = rec
    before = llm.calls
    rec2, *_ = _run(tmp_path, res=res, git=git, llm=llm)
    assert rec2 is rec
    assert llm.calls == before
    assert fix_round.MAX_FIX_ROUNDS == 2


def test_enabled_unset_empty_zero():
    assert fix_round.enabled({}) is True
    assert fix_round.enabled({"POSTPLAN_FIX_ROUND": ""}) is True
    assert fix_round.enabled({"POSTPLAN_FIX_ROUND": "0"}) is False
    assert fix_round.enabled({"POSTPLAN_FIX_ROUND": "off"}) is True


def test_skips_when_no_target_hold(tmp_path):
    res = RunResult(terminal="x")
    res.findings = [_finding()]
    rec, res, gh, git, llm = _run(tmp_path, res=res, decision=_decision(7, 8))
    assert rec["status"] == "skipped" and rec["reason"] == "no-target-hold"
    assert llm.calls == 0


def test_user_thread_reply_flushed_with_pushed_sha(tmp_path):
    gh = _Gh([_thread(901)])
    rec, res, gh, git, _ = _run(tmp_path, decision=_decision(11), gh=gh)
    assert rec["status"] == "accepted"
    row = rec["items"][0]
    assert row["author"] == "a-jay85" and row["outcome"] == "fixed"
    assert fix_round.flush(gh, PR, rec, "abc1234", lambda m: None) == 1
    assert gh.resolved == [(901, fixed_body("abc1234", "Added the guard"))]


def test_untrusted_thread_never_reaches_fixer(tmp_path):
    gh = _Gh([_thread(902, login="stranger")])
    rec, res, gh, git, llm = _run(tmp_path, decision=_decision(11), gh=gh)
    assert llm.calls == 0
    assert rec["status"] == "no-change"


def test_unthreaded_decline_not_pruned(tmp_path):
    res = RunResult(terminal="x")
    f = _finding()
    res.findings = [f]
    git = _Git()
    rec, res, gh, git, _ = _run(tmp_path, res=res, git=git, llm=_Llm(git, [DECLINE]))
    assert rec["status"] == "no-change"
    assert rec["items"][0]["outcome"] == "declined" and not rec["items"][0]["threaded"]
    assert fix_round.prune_keys(rec) == set()
    # A threaded decline of the same shape IS pruned.
    rec2 = {"items": [dict(rec["items"][0], threaded=True)]}
    assert len(fix_round.prune_keys(rec2)) == 1
    # And a fixed unthreaded finding is pruned by the rendered-body key.
    rec3 = {"items": [dict(rec["items"][0], outcome="fixed")]}
    from harness.same_run_threads import _key
    assert fix_round.prune_keys(rec3) == {_key(f.path, render_body(f, 1000))}


def test_confix_only_unattempted_items(tmp_path, monkeypatch):
    res = RunResult(terminal="x")
    res.unresolved_conformance = ["MISSING: a.php", "MISSING: b.php"]
    res.conformance_fix = {"items": ["MISSING: a.php"]}
    seen = {}

    def fake_remediate(llm, git, plan, worktree, out_dir, items, **kw):
        seen["items"] = list(items)
        return {"sha": "", "items": list(items)}

    monkeypatch.setattr(fix_round.conformance_fix, "remediate_missing", fake_remediate)
    rec, *_ = _run(tmp_path, res=res, decision=_decision(3))
    assert seen["items"] == ["MISSING: b.php"]
    assert rec["status"] == "no-change"


_TRIED_ITEMS = ["MISSING-FILE: ibl5/a.php", "MISSING: ibl5/tests/b.php"]


def _tried_res():
    """A result whose MISSING items Phase 5.0-pre already tried and could not fix."""
    res = RunResult(terminal="x")
    res.unresolved_conformance = list(_TRIED_ITEMS)
    res.conformance_fix = {"items": list(_TRIED_ITEMS), "fixable": [],
                           "unfixable": list(_TRIED_ITEMS), "reason": "no-fixable-items"}
    return res


class _NoCallGh(_Gh):
    def pr_thread_ids(self, pr):
        raise AssertionError("a skipped round must not fetch threads")

    def trusted_open_threads(self, pr, include_outdated=False):
        raise AssertionError("a skipped round must not fetch threads")

    def actions(self):
        raise AssertionError("a skipped round must not read actions")


class _NoCallGit(_Git):
    def head(self):
        raise AssertionError("a skipped round must not read the head")


def test_condition3_only_with_no_fixable_items_skips_before_gh(tmp_path):
    rec, *_ = _run(tmp_path, res=_tried_res(), decision=_decision(3),
                   gh=_NoCallGh(), git=_NoCallGit())
    assert rec["status"] == "skipped"
    assert rec["reason"] == "no-fixable-conformance"


def test_condition3_with_untried_item_still_runs(tmp_path, monkeypatch):
    res = _tried_res()
    res.unresolved_conformance.append("MISSING: ibl5/c.php")
    seen = {}

    def fake_remediate(llm, git, plan, worktree, out_dir, items, **kw):
        seen["items"] = list(items)
        return {"sha": "", "items": list(items)}

    monkeypatch.setattr(fix_round.conformance_fix, "remediate_missing", fake_remediate)
    rec, *_ = _run(tmp_path, res=res, decision=_decision(3))
    assert seen["items"] == ["MISSING: ibl5/c.php"]
    assert rec["status"] != "skipped"


def test_condition3_plus_review_hold_still_collects(tmp_path):
    """A [2,3,11] hold keeps review_tg {2, 11}; review_tg.clear() would wrongly skip it."""
    calls = []

    class _CountGh(_Gh):
        def pr_thread_ids(self, pr):
            calls.append(pr)
            return super().pr_thread_ids(pr)

    rec, *_ = _run(tmp_path, res=_tried_res(), decision=_decision(2, 3, 11), gh=_CountGh())
    assert len(calls) == 1
    assert rec["status"] != "skipped"


def test_condition3_with_unwired_conflict_skips_named(tmp_path):
    """A [3,14] hold with no conflict re-review wired has nothing to act on."""
    rec, *_ = _run(tmp_path, res=_tried_res(), decision=_decision(3, 14),
                   gh=_NoCallGh(), git=_NoCallGit(), conflict_rereview=None)
    assert rec["status"] == "skipped"
    assert rec["reason"] == "no-fixable-conformance"


def test_no_eligible_hold_reason_kept_without_condition3(tmp_path):
    rec, *_ = _run(tmp_path, decision=_decision(19), gh=_NoCallGh(), git=_NoCallGit())
    assert rec["status"] == "skipped"
    assert rec["reason"] == "no-eligible-hold"


def test_holding_findings_filters_nit_and_low_score():
    a, b = _finding(), _finding(score=40)
    c = _finding()
    c.label = "nit"
    assert holding_findings([a, b, c]) == [a]


def test_summary_line_per_status():
    acc = {"status": "accepted", "sha": "abcdef1234567890",
           "items": [{"outcome": "fixed"}, {"outcome": "declined"}]}
    assert fix_round.summary_line(acc) == (
        "Fix round: fixed 1 of 2 items in abcdef123456; "
        "re-reviewed and re-evaluated on the new head")
    nc = {"status": "no-change", "reevaluate": True, "items": [{"outcome": "declined"}]}
    assert fix_round.summary_line(nc) == "Fix round: no code change; 1 threads declined"
    assert fix_round.summary_line(dict(nc, reevaluate=False)) == ""
    assert fix_round.summary_line({"status": "rejected", "reason": "timeout"}) == (
        "Fix round: discarded (timeout); this verdict is the pre-round hold")
    assert fix_round.summary_line({"status": "skipped", "reason": "holdrepeat-same-holds"}) == (
        "Fix round: skipped (already tried for these holds)")
    assert fix_round.summary_line({"status": "skipped", "reason": "disabled"}) == ""
    assert fix_round.summary_line({}) == ""


def test_summary_line_names_kept_open_declines():
    kept = {"status": "no-change", "reevaluate": False, "declines_kept_open": 2,
            "items": [{"outcome": "skipped", "kept_open": True}] * 2}
    assert fix_round.summary_line(kept) == (
        "Fix round: no code change; PR body edit undone, 2 declines kept open")
    acc = {"status": "accepted", "sha": "abcdef1234567890", "items": [{"outcome": "fixed"}]}
    two = dict(acc, rounds=[acc, dict(kept, declines_kept_open=1)])
    assert fix_round.summary_line(two) == (
        "Fix round: fixed 1 of 1 items in abcdef123456; "
        "re-reviewed and re-evaluated on the new head; "
        "round 2: no code change; PR body edit undone, 1 declines kept open")


class _DirtyGit(_Git):
    """_Git whose tree is dirty until restore_paths runs; records every call in order."""

    def __init__(self, dirty=True, **kw):
        super().__init__(**kw)
        self.dirty = dirty
        self.calls = []
        self.clean_at_drop = None

    def is_dirty(self):
        return self.dirty

    def dirty_paths(self):
        self.calls.append(("dirty_paths", None))
        return ["a.php", "new.php"]

    def unstage_paths(self, paths):
        self.calls.append(("unstage_paths", list(paths)))

    def restore_paths(self, paths):
        self.calls.append(("restore_paths", list(paths)))
        self.dirty = False

    def drop_commit(self, pre):
        self.clean_at_drop = not self.dirty
        return super().drop_commit(pre)


class _ResLists:
    def __init__(self):
        self.findings = ["f1"]
        self.scored_findings = ["s1", "s2"]
        self.degraded_agents = ["A"]
        self.unresolved_conformance = ["MISSING: a.php"]
        self.review_delta = ["d1"]


def test_clean_tree_noop_when_clean():
    git = _DirtyGit(dirty=False)
    fix_round.clean_tree(git)
    assert git.calls == []


def test_clean_tree_unstages_then_restores_dirty_paths():
    git = _DirtyGit()
    fix_round.clean_tree(git)
    paths = ["a.php", "new.php"]
    assert git.calls == [("dirty_paths", None), ("unstage_paths", paths),
                         ("restore_paths", paths)]


def test_snapshot_restore_roundtrip():
    obj = _ResLists()
    originals = {k: list(getattr(obj, k)) for k in fix_round._SNAPSHOT_FIELDS}
    snap = fix_round.snapshot(obj)
    obj.findings.append("extra")           # in-place mutation
    obj.scored_findings = []               # reassignment
    obj.degraded_agents.clear()
    obj.unresolved_conformance = ["other"]
    obj.review_delta.append("x")
    fix_round.restore(obj, snap)
    for k, v in originals.items():
        assert getattr(obj, k) == v
    for k in originals:                    # restored lists are copies of the snapshot's
        snap[k].append("poison")
        assert getattr(obj, k) == originals[k]


def test_discard_cleans_tree_before_undo(tmp_path):
    res = RunResult(terminal="x")
    res.findings = [_finding()]
    git = _DirtyGit()
    rec, res, gh, git, _ = _run(
        tmp_path, res=res, git=git,
        recheck=lambda pre: {"new_holding": ["k"], "conformance_added": [], "degraded": False})
    assert rec["status"] == "rejected"
    assert git.clean_at_drop is True
    assert [c[0] for c in git.calls] == ["dirty_paths", "unstage_paths", "restore_paths"]
    assert git.head() == "head0"


class _FlushGh:
    def __init__(self, fail_resolve=False):
        self.fail_resolve = fail_resolve
        self.filed = []

    def resolve_review_thread(self, pr, cid, body):
        if self.fail_resolve:
            raise HarnessError("gh", "down")

    def issue_titles(self, label, strict=False):
        return []

    def followup_create(self, title, body, label):
        self.filed.append(title)
        return 5


def _followup_record():
    return {"defer": [{"comment_id": 9, "kind": "declined", "reason": "elsewhere", "path": "a.php", "line": 3,
                       "followup": {"title": "Fix it", "harm": "crash", "trigger": "null row"}}]}


def test_flush_files_deferred_followup_after_reply():
    gh = _FlushGh()
    assert fix_round.flush(gh, PR, _followup_record(), "abc", lambda m: None) == 1
    assert gh.filed == ["Fix it"]


def test_flush_skips_followup_when_reply_fails():
    gh = _FlushGh(fail_resolve=True)
    rec = _followup_record()
    assert fix_round.flush(gh, PR, rec, "abc", lambda m: None) == 0
    assert gh.filed == []
    assert rec["defer"][0]["flush_failed"] is True


def test_disabled_round_spends_no_tokens_on_new_holds(tmp_path):
    git = _Git()
    llm = _Llm(git, [])
    rec, _, _, _, llm = _run(tmp_path, decision=_decision(12, 14, 19), git=git, llm=llm,
                             env={"POSTPLAN_FIX_ROUND": "0"})
    assert rec["status"] == "skipped"
    assert rec["reason"] == "disabled"
    assert llm.calls == 0


# ---- Executable Mutations rows, condition (19) ----

CALC = "def f(total_cap, used):\n    return total_cap - used\n\ndef g():\n    return 1\n"
TEST_PATH = "tests/test_calc.py"
HELD_BLOCK = _row_block(8, match="return 1", replace="return 2", check="true")
STALE_BLOCK = _row_block(7, check="true")
NEW_MATCH_REPLY = f"NEW-MATCH: {NEW_MATCH}"
NO_RECHECK_FINDINGS = {"new_holding": [], "conformance_added": [], "degraded": False}


_DIFF_UNREADABLE = object()


def _section(path, added):
    return (f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n--- a/{path}\n"
            f"+++ b/{path}\n@@ -1 +1,2 @@\n x\n+{added}\n")


class _MutGit(_Git):
    """`diff_vs_base` gives real-shaped sections, so the real patch-id delta runs on them."""

    def __init__(self, root, touches=(TEST_PATH,), *, diff_after=None, repair_diff=None):
        super().__init__()
        self.root = root
        self.touches = touches
        self.diff_after = diff_after
        self.repair_diff = repair_diff

    def diff_vs_base(self, base=None):
        if self.repair_diff is _DIFF_UNREADABLE:
            raise HarnessError("git", "diff failed")
        if self.repair_diff is not None:
            return self.repair_diff
        base_diff = _section("calc.py", "base")
        if self.sha == "head0":
            return base_diff
        if self.diff_after is not None:
            return self.diff_after
        moved = "".join(_section(p, "fixed") for p in self.touches)
        return moved if "calc.py" in self.touches else base_diff + moved

    def read_worktree_file(self, path):
        return (self.root / path).read_text()


def _plan(tmp_path, *blocks):
    (tmp_path / "calc.py").write_text(CALC)
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_text(*blocks, rows=(7, 8)))
    return SimpleNamespace(path=str(plan))


def _proof(*tripped, holding=()):
    return SimpleNamespace(results=tuple(SimpleNamespace(row=r, kind="TRIPPED") for r in tripped)
                           + tuple(SimpleNamespace(row=h.split()[1], kind="HELD") for h in holding),
                           holding=tuple(holding), tree_suspect=False)


def _holding(*lines):
    return SimpleNamespace(exec_mutations_holding=list(lines))


def test_held_row_strengthened_test_is_accepted_3701(tmp_path):
    plan = _plan(tmp_path, HELD_BLOCK)
    seen = []

    def check(path, remaining):
        seen.append((path, remaining))
        return _proof("8")

    rec, _, _, git, llm = _run(tmp_path, decision=_decision(19), git=_MutGit(tmp_path), plan=plan,
                               inputs=_holding(HELD_LINE), mutation_check=check)
    assert rec["status"] == "accepted"
    assert rec["reevaluate"] is True
    assert rec["sha"] == "head1"
    assert git.drops == []
    assert llm.calls == 1
    assert seen[0][0] == plan.path

    other = tmp_path / "again"
    other.mkdir()
    plan = _plan(other, HELD_BLOCK)
    rec, _, _, git, _ = _run(other, decision=_decision(19), git=_MutGit(other), plan=plan,
                             inputs=_holding(HELD_LINE),
                             mutation_check=lambda p, r: _proof(holding=[HELD_LINE]))
    assert rec["status"] == "rejected"
    assert rec["reevaluate"] is False


def test_held_row_fix_touching_source_is_discarded(tmp_path):
    plan = _plan(tmp_path, HELD_BLOCK)
    calls = []
    rec, _, _, git, _ = _run(tmp_path, decision=_decision(19), plan=plan,
                             git=_MutGit(tmp_path, touches=("calc.py",)),
                             inputs=_holding(HELD_LINE),
                             mutation_check=lambda p, r: calls.append(p) or _proof("8"))
    assert (rec["status"], rec["reason"]) == ("rejected", "non-test-edit")
    assert git.drops == ["head0"]
    assert git.head() == "head0"
    assert calls == []


def test_held_row_fix_with_unreadable_delta_is_discarded(tmp_path):
    plan = _plan(tmp_path, HELD_BLOCK)
    rec, _, _, git, _ = _run(tmp_path, decision=_decision(19), plan=plan,
                             git=_MutGit(tmp_path, diff_after=""),
                             inputs=_holding(HELD_LINE),
                             mutation_check=lambda p, r: _proof("8"))
    assert (rec["status"], rec["reason"]) == ("rejected", "non-test-edit")
    assert git.drops == ["head0"]


def test_held_row_declined_runs_no_proof(tmp_path):
    plan = _plan(tmp_path, HELD_BLOCK)
    git = _MutGit(tmp_path)
    calls = []
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(19), git=git, plan=plan,
                           llm=_Llm(git, [DECLINE]), inputs=_holding(HELD_LINE),
                           mutation_check=lambda p, r: calls.append(p))
    assert rec["status"] == "no-change"
    assert calls == []


def test_unproven_mutation_round_is_discarded(tmp_path):
    plan = _plan(tmp_path, STALE_BLOCK, HELD_BLOCK)
    git = _MutGit(tmp_path)
    res = RunResult(terminal="x")
    res.findings = [_finding()]

    def recheck(pre):
        res.findings = []
        return NO_RECHECK_FINDINGS

    rec, res, _, git, _ = _run(tmp_path, decision=_decision(19), git=git, plan=plan, res=res,
                               llm=_Llm(git, [FIX, NEW_MATCH_REPLY]), recheck=recheck,
                               inputs=_holding(STALE_LINE, HELD_LINE),
                               mutation_check=lambda p, r: _proof("7", holding=[HELD_LINE]))
    assert (rec["status"], rec["reason"]) == ("rejected", "mutation-unproven")
    assert git.head() == "head0"
    assert git.drops == ["head0"]
    assert [f.path for f in res.findings] == ["ibl5/a.php"]
    assert rec["row_repairs"] == []
    assert rec["reevaluate"] is False
    assert not os.path.exists(os.path.join(str(tmp_path), fix_round.REPAIRED_PLAN_BASENAME))


def test_stale_row_repair_recorded_plan_untouched_3680(tmp_path):
    plan = _plan(tmp_path, STALE_BLOCK)
    before = open(plan.path, "rb").read()
    git = _MutGit(tmp_path)
    seen = []
    rec, _, _, _, llm = _run(tmp_path, decision=_decision(19), git=git, plan=plan,
                             llm=_Llm(git, [NEW_MATCH_REPLY]), inputs=_holding(STALE_LINE),
                             mutation_check=lambda p, r: seen.append(p) or _proof("7"))
    assert (rec["status"], rec["reason"]) == ("no-change", "no-commit")
    assert rec["reevaluate"] is True
    assert rec["row_repairs"] == [{"row": "7", "file": "calc.py", "old_match": OLD_MATCH,
                                   "new_match": NEW_MATCH}]
    assert open(plan.path, "rb").read() == before
    copy = os.path.join(str(tmp_path), fix_round.REPAIRED_PLAN_BASENAME)
    assert seen == [copy]
    assert f"match: {NEW_MATCH}\n" in open(copy).read()
    assert rec["plan_sha256"] == hashlib.sha256(before).hexdigest()
    assert llm.kwargs[0]["allowed_tools"] == ("Read",)
    assert {"Write", "Edit", "Bash", "Agent"} <= set(llm.kwargs[0]["denied_tools"])


def test_refused_repair_records_reasons_and_skips_proof(tmp_path):
    plan = _plan(tmp_path, STALE_BLOCK)
    git = _MutGit(tmp_path)
    calls = []
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(19), git=git, plan=plan,
                           llm=_Llm(git, ["NEW-MATCH: def g():"]), inputs=_holding(STALE_LINE),
                           mutation_check=lambda p, r: calls.append(p))
    assert "match-dissimilar row 7" in rec["mutation"]["refused"]
    assert rec["row_repairs"] == []
    assert (rec["status"], rec["reevaluate"]) == ("no-change", False)
    assert calls == []
    assert not os.path.exists(os.path.join(str(tmp_path), fix_round.REPAIRED_PLAN_BASENAME))


def test_repair_reply_without_new_match_records_no_repair(tmp_path):
    plan = _plan(tmp_path, STALE_BLOCK)
    git = _MutGit(tmp_path)
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(19), git=git, plan=plan,
                           llm=_Llm(git, ['{"NEW-MATCH": "x"}']), inputs=_holding(STALE_LINE))
    assert rec["mutation"]["dropped"] == ["row 7: no-new-match"]
    assert rec["row_repairs"] == []
    assert fix_round.digest_rows(rec) == []


def test_repair_with_no_prover_is_discarded(tmp_path):
    plan = _plan(tmp_path, STALE_BLOCK)
    git = _MutGit(tmp_path)
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(19), git=git, plan=plan,
                           llm=_Llm(git, [NEW_MATCH_REPLY]), inputs=_holding(STALE_LINE))
    assert (rec["status"], rec["reason"]) == ("rejected", "mutation-unproven")
    assert rec["row_repairs"] == []


# ---- Per-row stale repair: accept the rows that pass, keep the rest stale ----

TRIO_SRC = ("def f(total_cap, used):\n    return total_cap - used\n\n"
            "def h(total_lim, spent):\n    return total_lim * spent\n\n"
            "def k(x):\n    y = compute(x)\n    return y\n")
# (row, old match, new match, replace). Rows 1 and 2 are similar renames; row 3 is not.
TRIO = (("1", "return cap - used", "return total_cap - used", "return total_cap + used"),
        ("2", "return lim * spent", "return total_lim * spent", "return total_lim / spent"),
        ("3", "y = x", "y = compute(x)", "y = None"))
TRIO_REFUSED = "3"


def _stale_line(row, path):
    return f"row {row} NOT-APPLIED — match occurs 0 times in {path} (need exactly 1)"


def _trio_plan(tmp_path):
    (tmp_path / "trio.py").write_text(TRIO_SRC)
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_text(*(_row_block(r, match=o, replace=rep, check="true", file="trio.py")
                                 for r, o, _, rep in TRIO), rows=(1, 2, 3)))
    return SimpleNamespace(path=str(plan))


def _run_trio(tmp_path, *, mutation_check=None, git=None):
    plan = _trio_plan(tmp_path)
    git = git or _MutGit(tmp_path, repair_diff="")
    replies = [f"NEW-MATCH: {n}" for _, _, n, _ in TRIO]
    holding = _holding(*(_stale_line(r, "trio.py") for r, *_ in TRIO))
    check = mutation_check or (lambda p, r: _proof(
        "1", "2", holding=[_stale_line(TRIO_REFUSED, "trio.py")]))
    rec, *_ = _run(tmp_path, decision=_decision(19), git=git, plan=plan,
                   llm=_Llm(git, replies), inputs=holding, mutation_check=check)
    return rec, plan


def test_partial_repair_applies_accepted_rows_and_records_refused(tmp_path):
    rec, _ = _run_trio(tmp_path)
    assert len(rec["row_repairs"]) == 2
    assert [r["row"] for r in rec["row_repairs"]] == ["1", "2"]
    assert rec["mutation"]["refused"] == [f"match-dissimilar row {TRIO_REFUSED}"]
    assert rec["repaired_plan"]
    assert rec["reevaluate"] is True


def test_partial_repair_copy_keeps_refused_row_old_match(tmp_path):
    rec, plan = _run_trio(tmp_path)
    before = open(plan.path).read()
    rows = mutation_repair.parse_rows(rec["repaired_plan"], tmp_path)
    assert rows is not None
    assert {r.row: r.match for r in rows} == {"1": TRIO[0][2], "2": TRIO[1][2], "3": TRIO[2][1]}
    assert open(plan.path).read() == before
    assert f"match: {TRIO[2][2]}" not in open(rec["repaired_plan"]).read()


def test_partial_repair_proof_excuses_refused_row(tmp_path):
    seen = []

    def check(path, remaining):
        seen.append(path)
        return _proof("1", "2", holding=[_stale_line(TRIO_REFUSED, "trio.py")])

    rec, _ = _run_trio(tmp_path, mutation_check=check)
    assert rec["reason"] != "mutation-unproven"
    assert rec["status"] != "rejected"
    assert seen == [rec["repaired_plan"]]
    assert [r["row"] for r in rec["row_repairs"]] == ["1", "2"]


def test_batch_level_refusal_discards_every_proposal(tmp_path, monkeypatch):
    # The stub refuses the batch as a whole, so even rows that would pass on their own drop.
    monkeypatch.setattr(mutation_repair, "validate_repair",
                        lambda *a, **kw: ["row-order-changed"])
    calls = []
    rec, _ = _run_trio(tmp_path, mutation_check=lambda p, r: calls.append(p))
    assert rec["row_repairs"] == []
    assert rec["mutation"]["refused"] == ["row-order-changed"]
    assert "repaired_plan" not in rec
    assert not os.path.exists(os.path.join(str(tmp_path), fix_round.REPAIRED_PLAN_BASENAME))
    assert calls == []


def _r40_plan(tmp_path, *extra_blocks, rows=(40,)):
    src = tmp_path / R40_FILE
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(R40_TEXT)
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_text(_row_block(40, match=R40_OLD, replace=R40_REPLACE, check="true",
                                          file=R40_FILE), *extra_blocks, rows=rows))
    return SimpleNamespace(path=str(plan))


def test_row40_provenance_repair_recorded(tmp_path):
    plan = _r40_plan(tmp_path)
    git = _MutGit(tmp_path, repair_diff=R40_DIFF)
    rec, *_ = _run(tmp_path, decision=_decision(19), git=git, plan=plan,
                   llm=_Llm(git, [f"NEW-MATCH: {R40_NEW}"]),
                   inputs=_holding(_stale_line("40", R40_FILE)),
                   mutation_check=lambda p, r: _proof("40"))
    assert rec["row_repairs"] == [{"row": "40", "file": R40_FILE, "old_match": R40_OLD,
                                   "new_match": "line = line.rstrip() if keep_indent else line.strip()"}]
    assert "refused" not in rec["mutation"]


def test_repair_diff_unreadable_refuses_dissimilar_row(tmp_path):
    (tmp_path / "calc.py").write_text(CALC)
    plan = _r40_plan(tmp_path, STALE_BLOCK, rows=(7, 40))
    git = _MutGit(tmp_path, repair_diff=_DIFF_UNREADABLE)
    with pytest.raises(HarnessError):
        git.diff_vs_base()
    rec, *_ = _run(tmp_path, decision=_decision(19), git=git, plan=plan,
                   llm=_Llm(git, [NEW_MATCH_REPLY, f"NEW-MATCH: {R40_NEW}"]),
                   inputs=_holding(STALE_LINE, _stale_line("40", R40_FILE)),
                   mutation_check=lambda p, r: _proof("7", holding=[_stale_line("40", R40_FILE)]))
    assert rec["status"] != "aborted"
    assert "match-dissimilar row 40" in rec["mutation"]["refused"]
    assert [r["row"] for r in rec["row_repairs"]] == ["7"]


def test_unparsable_plan_skips_the_rows(tmp_path):
    git = _MutGit(tmp_path)
    plan = SimpleNamespace(path=str(tmp_path / "missing.md"))
    rec, _, _, _, llm = _run(tmp_path, decision=_decision(19), git=git, plan=plan,
                             llm=_Llm(git, []), inputs=_holding(STALE_LINE, HELD_LINE))
    assert rec["mutation"]["skipped"] == "parse-failed"
    assert (rec["status"], rec["reevaluate"]) == ("no-change", False)
    assert llm.calls == 0


def test_no_eligible_hold_touches_nothing(tmp_path):
    class Untouchable(_Git):
        def head(self):
            raise AssertionError("no-eligible-hold returns before reading the head")

    git = Untouchable()
    gh = _Gh()
    gh.pr_thread_ids = None
    rec, _, _, _, llm = _run(tmp_path, decision=_decision(19, 12, 14), git=git, gh=gh,
                             llm=_Llm(git, []),
                             inputs=_holding("row 7 BASELINE-FAILED — check failed before mutation"))
    assert (rec["status"], rec["reason"]) == ("skipped", "no-eligible-hold")
    assert llm.calls == 0


# ---- Fidelity NOT READY, condition (12) ----

def test_fidelity_fix_called_once_for_not_ready(tmp_path):
    calls = []
    res = RunResult(terminal="x")
    res.findings = [_finding(), _finding(path="ibl5/b.php")]
    git = _Git()

    def fidelity_fix(remaining):
        calls.append(remaining)
        return {"ran": True, "blockers": 1}

    rec, _, _, _, _ = _run(tmp_path, decision=_decision(2, 12), res=res, git=git,
                           llm=_Llm(git, [DECLINE, DECLINE]), fidelity_fix=fidelity_fix)
    assert calls == [fix_round.DEADLINE_S]
    assert rec["fidelity"] == {"ran": True, "blockers": 1}


def test_fidelity_commit_goes_through_recheck(tmp_path):
    git = _Git()
    rejected, _, _, _, _ = _run(tmp_path, decision=_decision(12), git=git, llm=_Llm(git, []),
                                fidelity_fix=lambda rem: git.commit("fix") and {"ran": True},
                                recheck=lambda pre: dict(NO_RECHECK_FINDINGS, degraded=True))
    assert (rejected["status"], rejected["reason"]) == ("rejected", "recheck-degraded")
    assert git.drops == ["head0"]


# ---- Conflict review with no verdict, condition (14) ----

@pytest.mark.parametrize("got,reevaluate", [
    (("CONFLICT-REVIEW=CLEAN", 1, "reviewed"), True),
    (("CONFLICT-REVIEW=FOUND-PROBLEM", 1, "reviewed"), True),
    (("CONFLICT-REVIEW=ABSENT", 2, "reviewed"), False),
    (None, False),
])
def test_conflict_rereview_clean_sets_reevaluate(tmp_path, got, reevaluate):
    git = _Git()
    rec, _, _, _, llm = _run(tmp_path, decision=_decision(14), git=git, llm=_Llm(git, []),
                             conflict_rereview=lambda: got)
    assert rec["status"] == "no-change"
    assert rec["reevaluate"] is reevaluate
    assert llm.calls == 0
    if got:
        assert rec["conflict_rereview"] == {"verdict": got[0], "calls": got[1], "reason": got[2]}
    else:
        assert rec["conflict_rereview"] == {}


def test_conflict_rereview_runs_after_the_recheck(tmp_path):
    order = []
    res = RunResult(terminal="x")
    res.findings = [_finding()]

    def recheck(pre):
        order.append("recheck")
        return NO_RECHECK_FINDINGS

    rec, _, _, _, _ = _run(tmp_path, decision=_decision(2, 14), res=res, recheck=recheck,
                           conflict_rereview=lambda: order.append("conflict")
                           or ("CONFLICT-REVIEW=ABSENT", 2, "reviewed"))
    assert rec["status"] == "accepted"
    assert order == ["recheck", "conflict"]


# ---- Swapping the proven repair onto the plan, after the push ----

def _repaired_record(tmp_path, plan_path):
    copy = tmp_path / fix_round.REPAIRED_PLAN_BASENAME
    copy.write_bytes(b"repaired\n")
    with open(plan_path, "rb") as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    return {"status": "no-change", "repaired_plan": str(copy), "plan_sha256": sha,
            "row_repairs": [{"row": "7", "file": "calc.py", "old_match": "old m",
                             "new_match": "new m"}]}


def test_apply_plan_repair_refuses_changed_plan(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_bytes(b"original\n")
    rec = _repaired_record(tmp_path, plan)
    plan.write_bytes(b"changed by someone else\n")
    logs = []
    assert fix_round.apply_plan_repair(SimpleNamespace(path=str(plan)), rec, str(tmp_path),
                                       logs.append) is False
    assert plan.read_bytes() == b"changed by someone else\n"
    assert rec["repair_applied"] is False
    assert logs == ["fix-round: plan changed during the round; row repair not applied"]
    assert fix_round.digest_rows(rec) == []
    assert "repaired" not in fix_round.summary_line(dict(rec, reevaluate=True))


def test_apply_plan_repair_swaps_through_a_symlink_and_keeps_the_original(tmp_path):
    real = tmp_path / "real.md"
    real.write_bytes(b"original\n")
    link = tmp_path / "link.md"
    link.symlink_to(real)
    rec = _repaired_record(tmp_path, link)
    assert fix_round.apply_plan_repair(SimpleNamespace(path=str(link)), rec, str(tmp_path),
                                       lambda m: None) is True
    assert link.is_symlink()
    assert real.read_bytes() == b"repaired\n"
    assert (tmp_path / fix_round.ORIGINAL_PLAN_BASENAME).read_bytes() == b"original\n"
    assert rec["repair_applied"] is True
    on_disk = json.loads((tmp_path / fix_round.RESULT_BASENAME).read_text())
    assert on_disk["repair_applied"] is True


def test_apply_plan_repair_without_repairs_is_a_noop(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_bytes(b"original\n")
    assert fix_round.apply_plan_repair(SimpleNamespace(path=str(plan)), {"row_repairs": []},
                                       str(tmp_path), lambda m: None) is False
    assert plan.read_bytes() == b"original\n"


def test_apply_plan_repair_read_failure_is_not_applied(tmp_path):
    rec = {"row_repairs": [{"row": "7"}], "plan_sha256": "x", "repaired_plan": "y"}
    logs = []
    assert fix_round.apply_plan_repair(SimpleNamespace(path=str(tmp_path / "gone.md")), rec,
                                       str(tmp_path), logs.append) is False
    assert rec["repair_applied"] is False
    assert logs[0].startswith("fix-round: row repair not applied")


def test_summary_and_digest_list_the_repair():
    repair = {"row": "7", "file": "calc.py", "old_match": "old m", "new_match": "new m"}
    rec = {"status": "no-change", "reevaluate": True, "items": [], "row_repairs": [repair],
           "repair_applied": True, "conflict_rereview": {"verdict": "CONFLICT-REVIEW=CLEAN"}}
    line = fix_round.summary_line(rec)
    assert "; repaired Executable Mutations row 7 match in calc.py" in line
    assert "; conflict review re-run: CONFLICT-REVIEW=CLEAN" in line
    assert "row 7 match in calc.py" in fix_round.summary_line(dict(rec, status="accepted", sha="abc"))
    rows = fix_round.digest_rows(rec)
    assert len(rows) == 1
    assert "row 7 (calc.py)" in rows[0] and "`old m`" in rows[0] and "`new m`" in rows[0]


# --- security-audit items wait for the reviewer bar ------------------------------------

def _sec_finding(path="ibl5/s.php"):
    f = Finding(source="security-audit", agent="security", path=path, line=7,
                body="Escape the name before output.", score=90)
    f.label = LABEL_IMPORTANT
    return f


def _bar(passed, reason="r"):
    from harness.reviewer_bar import Verdict
    return lambda: Verdict(passed, reason)


def test_collect_items_security_excluded_without_bar():
    res = RunResult(terminal="x")
    sec = _sec_finding()
    res.findings = [sec, _finding()]
    record = {}
    items = fix_round.collect_items(_Gh(), PR, res, [], record)
    assert [i["path"] for i in items] == ["ibl5/a.php"]
    assert record["security_excluded"] == 1
    assert record["security_bar"].startswith("FAIL ")
    # Condition (2) still holds on it: the finding is untouched in the holding set.
    assert sec in holding_findings(res.findings)


def test_collect_items_threaded_security_row_excluded_without_bar():
    t = dict(_thread(901, login="review-agent", typ="Bot"), agent="security")
    res = RunResult(terminal="x")
    record = {}
    items = fix_round.collect_items(_Gh([t]), PR, res, [], record,
                                    security_bar=_bar(False, "missing: x"))
    assert items == []
    assert record["security_excluded"] == 1
    assert record["security_bar"] == "FAIL missing: x"


def test_collect_items_security_included_when_bar_passes():
    res = RunResult(terminal="x")
    res.findings = [_sec_finding(), _finding()]
    record = {}
    items = fix_round.collect_items(_Gh(), PR, res, [], record,
                                    security_bar=_bar(True, "pass: ok"))
    assert sorted(i["path"] for i in items) == ["ibl5/a.php", "ibl5/s.php"]
    assert record["security_items"] == 1
    assert "security_excluded" not in record
    assert record["security_bar"] == "PASS pass: ok"


def test_collect_items_bar_raises_fails_closed():
    def boom():
        raise RuntimeError("bar broke")

    res = RunResult(terminal="x")
    res.findings = [_sec_finding()]
    record = {}
    items = fix_round.collect_items(_Gh(), PR, res, [], record, security_bar=boom)
    assert items == []
    assert record["security_bar"].startswith("FAIL error:")
    assert record["security_excluded"] == 1


def test_collect_items_no_security_candidate_never_calls_bar():
    calls = []

    def bar():
        calls.append(1)
        raise AssertionError("bar evaluated")

    res = RunResult(terminal="x")
    res.findings = [_finding()]
    record = {}
    items = fix_round.collect_items(_Gh([_thread(903)]), PR, res, [], record, security_bar=bar)
    assert len(items) == 2
    assert calls == []
    assert not [k for k in record if k.startswith("security_")]


def _run_sec(tmp_path, recheck, *, findings=None):
    git = _Git()
    res = RunResult(terminal="x")
    res.findings = findings if findings is not None else [_sec_finding()]
    rec = fix_round.run_fix_round(
        decision=_decision(2), res=res, gh=_Gh(), llm=_Llm(git, [FIX]), git=git,
        worktree=str(tmp_path), plan=None, pr=PR, out_dir=str(tmp_path), log=lambda m: None,
        commit=lambda msg: git.commit(msg), recheck=recheck, already_tried=False,
        clock=_Clock(), env={}, security_bar=_bar(True, "pass: ok"))
    return rec, res, git


def _seat_recheck(calls, res_box, *, seat="opus", degraded=(), clear=True):
    """A recheck stub that records its call and, when `clear`, leaves no finding."""
    def recheck(pre, **kw):
        calls.append((pre, kw))
        res = res_box[0]
        if clear:
            res.findings = []
        res.degraded_agents = list(degraded)
        return {"new_holding": [], "conformance_added": [], "degraded": bool(degraded),
                "security_seat": seat}
    return recheck


def _run_seat(tmp_path, **kw):
    calls, box = [], []
    git = _Git()
    res = RunResult(terminal="x")
    res.findings = [_sec_finding()]
    box.append(res)
    rec = fix_round.run_fix_round(
        decision=_decision(2), res=res, gh=_Gh(), llm=_Llm(git, [FIX]), git=git,
        worktree=str(tmp_path), plan=None, pr=PR, out_dir=str(tmp_path), log=lambda m: None,
        commit=lambda msg: git.commit(msg), recheck=_seat_recheck(calls, box, **kw),
        already_tried=False, clock=_Clock(), env={}, security_bar=_bar(True, "pass: ok"))
    return rec, res, git, calls


def test_security_round_rechecks_with_opus_seat(tmp_path):
    rec, res, git, calls = _run_seat(tmp_path)
    assert calls == [("head0", {"security_seat": "opus"})]
    assert rec["status"] == "accepted"
    assert rec["security_items"] == 1


def test_security_recheck_not_clean_rejects(tmp_path):
    rec, res, git, calls = _run_seat(tmp_path, clear=False)
    assert rec["status"] == "rejected"
    assert rec["reason"] == "security-recheck-not-clean"
    assert git.drops == ["head0"] and git.sha == "head0"
    assert any(f.source == "security-audit" for f in holding_findings(res.findings))


def test_security_recheck_wrong_seat_rejects(tmp_path):
    rec, res, git, calls = _run_seat(tmp_path, seat="sonnet")
    assert rec["status"] == "rejected"
    assert rec["reason"] == "security-recheck-seat"
    assert git.drops == ["head0"]


def test_security_recheck_missing_seat_rejects(tmp_path):
    # The runner reports no seat when the delta review never ran.
    rec, res, git, calls = _run_seat(tmp_path, seat=None)
    assert rec["status"] == "rejected"
    assert rec["reason"] == "security-recheck-seat"


def test_security_recheck_degraded_rejects(tmp_path):
    rec, res, git, calls = _run_seat(tmp_path, degraded=("security-audit",))
    assert rec["status"] == "rejected"
    assert rec["reason"] == "security-recheck-degraded"


def test_non_security_round_recheck_single_arg(tmp_path):
    calls = []

    def recheck(pre):                # a one-argument stub, as before this change
        calls.append(pre)
        return {"new_holding": [], "conformance_added": [], "degraded": False}

    rec, res, git = _run_sec(tmp_path, recheck, findings=[_finding()])
    assert calls == ["head0"]
    assert rec["status"] == "accepted"
    assert "security_items" not in rec


def test_security_recheck_rejects_on_security_hold_in_another_file(tmp_path):
    # The round fixed ibl5/s.php, but a security finding still holds on another file.
    calls, box = [], []

    def recheck(pre, **kw):
        calls.append((pre, kw))
        box[0].findings = [_sec_finding("ibl5/other.php")]
        return {"new_holding": [], "conformance_added": [], "degraded": False,
                "security_seat": "opus"}

    git = _Git()
    res = RunResult(terminal="x")
    res.findings = [_sec_finding()]
    box.append(res)
    rec = fix_round.run_fix_round(
        decision=_decision(2), res=res, gh=_Gh(), llm=_Llm(git, [FIX]), git=git,
        worktree=str(tmp_path), plan=None, pr=PR, out_dir=str(tmp_path), log=lambda m: None,
        commit=lambda msg: git.commit(msg), recheck=recheck, already_tried=False,
        clock=_Clock(), env={}, security_bar=_bar(True, "pass: ok"))
    assert rec["status"] == "rejected"
    assert rec["reason"] == "security-recheck-not-clean"
    assert git.drops == ["head0"]


def test_collect_items_security_past_cap_keeps_all_security_out():
    res = RunResult(terminal="x")
    code = [_finding(path=f"ibl5/c{n}.php") for n in range(fix_round.MAX_ITEMS)]
    res.findings = code + [_sec_finding("ibl5/s1.php"), _sec_finding("ibl5/s2.php")]
    record = {}
    items = fix_round.collect_items(_Gh(), PR, res, [], record,
                                    security_bar=_bar(True, "pass: ok"))
    assert [i["path"] for i in items] == [f"ibl5/c{n}.php" for n in range(fix_round.MAX_ITEMS)]
    assert record["security_overflow"] == 2
    assert "security_items" not in record
    assert "overflow" not in record


def test_security_past_cap_round_uses_plain_recheck(tmp_path):
    calls = []

    def recheck(pre, **kw):
        calls.append((pre, kw))
        return {"new_holding": [], "conformance_added": [], "degraded": False}

    code = [_finding(path=f"ibl5/c{n}.php") for n in range(fix_round.MAX_ITEMS)]
    git = _Git()
    res = RunResult(terminal="x")
    res.findings = code + [_sec_finding()]
    rec = fix_round.run_fix_round(
        decision=_decision(2), res=res, gh=_Gh(), llm=_Llm(git, [FIX] * fix_round.MAX_ITEMS),
        git=git, worktree=str(tmp_path), plan=None, pr=PR, out_dir=str(tmp_path),
        log=lambda m: None, commit=lambda msg: git.commit(msg), recheck=recheck,
        already_tried=False, clock=_Clock(), env={}, security_bar=_bar(True, "pass: ok"))
    assert calls == [("head0", {})]
    assert rec["status"] == "accepted"
    assert rec["security_overflow"] == 1
    assert "security_items" not in rec


# ---- Pre-push meta-checks, condition (16) ----

def _meta_res(*names):
    res = RunResult(terminal="x")
    res.meta_check_failures = [{"name": n, "output": ""} for n in names]
    return res


def _meta_fixer(git, calls, verdict, reason, *, commits=True, checks=("check-docs-since",)):
    def meta_fix(remaining):
        calls.append(remaining)
        if commits:
            git.commit("meta")
        return {"verdict": verdict, "reason": reason, "checks": list(checks)}
    return meta_fix


def test_meta_hold_cleared_round_accepted(tmp_path):
    calls = []
    git = _Git()
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(16), res=_meta_res("check-docs-since"),
                           git=git, llm=_Llm(git, []),
                           meta_fix=_meta_fixer(git, calls, "cleared", "attempt 1 (sonnet)"))
    assert rec["status"] == "accepted"
    assert rec["targets"] == [16]
    assert rec["meta"]["verdict"] == "cleared"
    assert calls == [fix_round.DEADLINE_S]
    assert git.head() == "head1"


def test_meta_gate_path_rejects_round(tmp_path):
    calls = []
    git = _Git()
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(16), res=_meta_res("check-docs-since"),
                           git=git, llm=_Llm(git, []),
                           meta_fix=_meta_fixer(git, calls, "failed", "gate-path"))
    assert (rec["status"], rec["reason"]) == ("rejected", "meta-check-gate-path")
    assert git.head() == rec["head_before"] == "head0"
    assert git.drops == ["head0"]


def test_meta_still_failing_rejects_round(tmp_path):
    calls = []
    git = _Git()
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(16), res=_meta_res("check-docs-since"),
                           git=git, llm=_Llm(git, []),
                           meta_fix=_meta_fixer(git, calls, "failed", "still-failing"))
    assert (rec["status"], rec["reason"]) == ("rejected", "meta-check-still-failing")
    assert git.head() == rec["head_before"] == "head0"


def test_meta_unfixable_skips_without_call(tmp_path):
    calls = []
    git = _Git()
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(16), res=_meta_res("check-model-pins"),
                           git=git, llm=_Llm(git, []),
                           meta_fix=_meta_fixer(git, calls, "cleared", "x"))
    assert calls == []
    assert (rec["status"], rec["reason"]) == ("skipped", "no-eligible-hold")
    assert rec["meta"]["reason"] == "unfixable: check-model-pins"
    assert git.head() == "head0"


def test_meta_mixed_list_skips_without_call(tmp_path):
    calls = []
    git = _Git()
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(16),
                           res=_meta_res("check-docs-since", "check-numbering"),
                           git=git, llm=_Llm(git, []),
                           meta_fix=_meta_fixer(git, calls, "cleared", "x"))
    assert calls == []
    assert rec["status"] == "skipped"
    assert rec["meta"]["verdict"] == "skipped"
    assert git.head() == "head0"


def test_meta_refused_round_continues(tmp_path):
    calls = []
    git = _Git()
    rec, _, _, _, _ = _run(tmp_path, decision=_decision(12, 16),
                           res=_meta_res("check-docs-since"), git=git, llm=_Llm(git, []),
                           fidelity_fix=lambda rem: git.commit("fix") and {"ran": True},
                           meta_fix=_meta_fixer(git, calls, "refused", "no-edit", commits=False))
    assert rec["status"] == "accepted"
    assert git.head() == "head1"
    assert git.drops == []
    assert rec["meta"]["verdict"] == "refused"
    assert len(calls) == 1


def test_summary_line_names_cleared_meta_checks():
    line = fix_round.summary_line({"status": "accepted", "sha": "abc", "items": [],
                                   "meta": {"verdict": "cleared",
                                            "checks": ["check-docs-since"]}})
    assert line.endswith("; meta-check fix cleared check-docs-since")


# --- second round: progress gate, shared deadline, merged record ---------------------------

def _accepted(sha="a" * 40, fixed=2, total=2):
    items = [{"outcome": "fixed"}] * fixed + [{"outcome": "declined"}] * (total - fixed)
    return {"status": "accepted", "reason": "", "targets": [12, 14], "items": items,
            "sha": sha, "reevaluate": True, "head_before": "head0", "row_repairs": []}


def test_second_round_stop_due_on_strict_shrink():
    assert fix_round.second_round_stop(_accepted(), [12, 14], [14], time.monotonic() + 600) == ""


def test_second_round_stop_equal_sets_is_no_shrink():
    got = fix_round.second_round_stop(_accepted(), [12, 14], [12, 14], time.monotonic() + 600)
    assert got == "no-shrink"


def test_second_round_stop_non_subset_is_no_shrink():
    got = fix_round.second_round_stop(_accepted(), [2, 12, 14], [12, 19], time.monotonic() + 600)
    assert got == "no-shrink"


def test_second_round_stop_requires_accepted_round_one():
    future = time.monotonic() + 600
    rejected = {"status": "rejected", "reason": "timeout"}
    assert fix_round.second_round_stop(rejected, [12, 14], [14], future) == "round-1-rejected"
    no_change = {"status": "no-change"}
    assert fix_round.second_round_stop(no_change, [12, 14], [14], future) == "round-1-no-change"


def test_second_round_stop_deadline_passed():
    got = fix_round.second_round_stop(_accepted(), [12, 14], [14], time.monotonic() - 1)
    assert got == "deadline"


def test_second_round_stop_all_targets_cleared():
    got = fix_round.second_round_stop(_accepted(), [12], [], time.monotonic() + 600)
    assert got == "no-target-hold"


def test_second_round_stop_already_ran():
    first = fix_round.with_rounds(_accepted(), _accepted("b" * 40))
    assert fix_round.second_round_stop(first, [12, 14], [14], time.monotonic() + 600) == "already-ran"


def test_with_rounds_keeps_round_one_top_level():
    first, second = _accepted("a" * 40), _accepted("b" * 40, fixed=1, total=1)
    merged = fix_round.with_rounds(first, second)
    assert merged["status"] == "accepted"
    assert merged["sha"] == "a" * 40
    assert merged["targets"] == [12, 14]
    assert len(merged["rounds"]) == 2
    assert merged["rounds"][1] is second


def test_write_record_skipped_round_two_keeps_prior(tmp_path):
    prior = _accepted()
    skipped = {"status": "skipped", "reason": "no-eligible-hold"}
    assert fix_round.write_record(str(tmp_path), skipped, prior) is skipped
    written = json.loads((tmp_path / fix_round.RESULT_BASENAME).read_text())
    assert written == prior
    assert "rounds" not in written


def test_run_fix_round_round_two_skips_prior_early_return(tmp_path):
    prior = _accepted()
    res = RunResult(terminal="x")
    res.fix_round = prior
    rec, *_ = _run(tmp_path, res=res, env={fix_round.ENV_FLAG: "0"}, prior=prior)
    assert rec is not res.fix_round
    assert rec["reason"] == "disabled"


def test_run_fix_round_round_two_shares_deadline(tmp_path):
    prior = _accepted()
    res = RunResult(terminal="x")
    res.fix_round = prior
    res.findings = [_finding()]
    git = _Git()
    git.sha = "head5"
    clock = _Clock()
    rec, res, gh, git, llm = _run(tmp_path, res=res, git=git, clock=clock, prior=prior,
                                  deadline_at=clock() - 1)
    assert rec["status"] == "rejected" and rec["reason"] == "timeout"
    assert rec["head_before"] == "head5"
    assert git.drops == ["head5"]
    written = json.loads((tmp_path / fix_round.RESULT_BASENAME).read_text())
    assert written["rounds"][0] == prior
    assert written["rounds"][1]["reason"] == "timeout"
    assert written["status"] == "accepted"


def test_summary_line_two_rounds_adds_round_two_clause():
    first = _accepted("a" * 40)
    ok = fix_round.with_rounds(first, _accepted("b" * 40, fixed=1, total=1))
    assert fix_round.summary_line(ok) == (
        "Fix round: fixed 2 of 2 items in aaaaaaaaaaaa; "
        "re-reviewed and re-evaluated on the new head; "
        "round 2: fixed 1 of 1 items in bbbbbbbbbbbb")
    bad = fix_round.with_rounds(first, {"status": "rejected", "reason": "new-finding"})
    assert fix_round.summary_line(bad).endswith(
        "; round 2: discarded (new-finding); this verdict is the round-1 hold")


def test_digest_rows_includes_round_two_repairs():
    first = _accepted()
    second = dict(_accepted("b" * 40), repair_applied=True,
                  row_repairs=[{"row": 7, "file": "x.py", "old_match": "old", "new_match": "new"}])
    assert fix_round.digest_rows(first) == []
    rows = fix_round.digest_rows(fix_round.with_rounds(first, second))
    assert len(rows) == 1
    assert "row 7 (x.py)" in rows[0]


def _body_res():
    res = RunResult(terminal="x")
    res.findings = [_finding()]
    return res


def _stale_then(gh, result):
    """A recheck that models the agent's raw `gh pr edit`, then returns or raises `result`."""
    def recheck(pre):
        gh.body = "stale claim"
        if isinstance(result, BaseException):
            raise result
        return result
    return recheck


_REJECTING = {"new_holding": [("x", "y")], "conformance_added": [], "degraded": False}
_CLEAN = {"new_holding": [], "conformance_added": [], "degraded": False}


def test_rejected_round_restores_pr_body(tmp_path):
    gh = _BodyGh()
    rec, *_ = _run(tmp_path, res=_body_res(), gh=gh, recheck=_stale_then(gh, _REJECTING),
                   body_snapshot="orig")
    assert rec["status"] == "rejected"
    assert gh.body == "orig"
    assert rec["pr_body"]["reason"] == "restored"


def test_aborted_round_restores_pr_body(tmp_path):
    gh = _BodyGh()
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path, res=_body_res(), gh=gh,
             recheck=_stale_then(gh, KeyboardInterrupt()), body_snapshot="orig")
    assert gh.body == "orig"
    with open(tmp_path / "fix-round.json") as fh:
        assert json.load(fh)["status"] == "aborted"


def test_undo_failure_raises_after_pr_body_restore(tmp_path):
    gh = _BodyGh()
    with pytest.raises(HarnessError) as err:
        _run(tmp_path, res=_body_res(), gh=gh, git=_Git(undo_error="not uptodate"),
             recheck=_stale_then(gh, _REJECTING), body_snapshot="orig")
    assert err.value.kind == "fix-round-undo-failed"
    assert gh.body == "orig"


def test_no_change_round_restores_pr_body(tmp_path):
    gh = _BodyGh()
    git = _Git()
    llm = _Llm(git, [DECLINE], on_call=lambda n: setattr(gh, "body", "stale claim"))
    rec, *_ = _run(tmp_path, res=_body_res(), gh=gh, git=git, llm=llm, body_snapshot="orig")
    assert rec["status"] == "no-change"
    assert gh.body == "orig"


def test_decline_resolves_when_body_unchanged(tmp_path):
    gh = _BodyGh()
    gh.threads = [_thread(501, body="Declare the behavior change in the PR body.")]
    git = _Git()
    llm = _Llm(git, [DECLINE])
    rec, res, gh, git, llm = _run(tmp_path, gh=gh, git=git, llm=llm,
                                  res=RunResult(terminal="x"),
                                  decision=_decision(11, 2), body_snapshot="orig")
    assert rec["status"] == "no-change"
    assert rec["pr_body"]["restored"] is False
    assert rec["pr_body"]["reason"] == "unchanged"
    assert [d["comment_id"] for d in rec["defer"]] == [501]
    assert rec["reevaluate"] is True
    assert "declines_kept_open" not in rec
    assert len(fix_round.prune_keys(rec)) == 1
    assert fix_round.flush(gh, PR, rec, "head0", lambda m: None) == 1
    assert [c for c, _ in gh.resolved] == [501]


def test_body_restore_keeps_declined_threads_open(tmp_path):
    gh = _BodyGh()
    gh.threads = [_thread(501, body="Declare the behavior change in the PR body.")]
    git = _Git()
    llm = _Llm(git, [DECLINE], on_call=lambda n: gh.pr_edit_body(PR, "orig + declared change"))
    rec, res, gh, git, llm = _run(tmp_path, gh=gh, git=git, llm=llm,
                                  res=RunResult(terminal="x"),
                                  decision=_decision(11, 2), body_snapshot="orig")
    assert rec["status"] == "no-change"
    assert rec["pr_body"]["restored"] is True
    assert gh.body == "orig"
    assert rec["defer"] == []
    assert rec["reevaluate"] is False
    assert rec["declines_kept_open"] == 1
    assert [(r["outcome"], r.get("kept_open")) for r in rec["items"]] == [("skipped", True)]
    assert fix_round.prune_keys(rec) == set()
    assert fix_round.flush(gh, PR, rec, "head0", lambda m: None) == 0
    assert gh.resolved == []
    assert fix_round.summary_line(rec) == (
        "Fix round: no code change; PR body edit undone, 1 declines kept open")


def test_body_restore_with_conflict_rereview_keeps_thread_open(tmp_path):
    gh = _BodyGh()
    gh.threads = [_thread(501, body="Declare the behavior change in the PR body.")]
    git = _Git()
    llm = _Llm(git, [DECLINE], on_call=lambda n: gh.pr_edit_body(PR, "orig + declared change"))
    rec, res, gh, git, llm = _run(
        tmp_path, gh=gh, git=git, llm=llm, res=RunResult(terminal="x"),
        decision=_decision(11, 2, 14), body_snapshot="orig",
        conflict_rereview=lambda: ("CONFLICT-REVIEW=CLEAN", 1, "reviewed"))
    assert rec["status"] == "no-change"
    assert rec["pr_body"]["restored"] is True
    assert rec["conflict_rereview"]["verdict"] == "CONFLICT-REVIEW=CLEAN"
    assert rec["reevaluate"] is True
    assert rec["defer"] == []
    assert rec["declines_kept_open"] == 1
    assert fix_round.prune_keys(rec) == set()
    assert fix_round.flush(gh, PR, rec, "head0", lambda m: None) == 0
    assert gh.resolved == []


def test_accepted_round_keeps_edited_pr_body(tmp_path):
    gh = _BodyGh()
    rec, *_ = _run(tmp_path, res=_body_res(), gh=gh, recheck=_stale_then(gh, _CLEAN),
                   body_snapshot="orig")
    assert rec["status"] == "accepted"
    assert gh.body == "stale claim"
    assert "pr_body" not in rec


def test_discard_without_body_snapshot_records_no_pr_body(tmp_path):
    gh = _BodyGh(body="stale claim")
    rec, *_ = _run(tmp_path, res=_body_res(), gh=gh, recheck=_stale_then(gh, _REJECTING))
    assert rec["status"] == "rejected"
    assert "pr_body" not in rec
    assert gh.edits == []


class _SecondCommitIsGateGit(_Git):
    """The second item's commit touches a gate path; the first one does not."""

    def changed_files(self, base=None):
        return ["bin/check-foo"] if base == "head2^" else []


def _soft_drop_round(tmp_path):
    """Item A is a kept fix, item B a gate-path fix. Each fixer call rewrites the PR body."""
    res = RunResult(terminal="x")
    res.findings = [_finding(), _finding(path="ibl5/b.php")]
    gh = _BodyGh()
    git = _SecondCommitIsGateGit()
    llm = _Llm(git, [FIX, FIX],
               on_call=lambda n: setattr(gh, "body", "A-EDIT" if n == 1 else "B-EDIT"))
    rec, *_ = _run(tmp_path, res=res, gh=gh, git=git, llm=llm)
    return rec, gh, git


def test_soft_drop_in_kept_fix_round_restores_pr_body(tmp_path):
    rec, gh, git = _soft_drop_round(tmp_path)
    assert rec["status"] == "accepted"
    assert rec["sha"] == "head1"
    assert git.drops == ["head1"]
    assert gh.edits == [(PR, "A-EDIT")]
    assert gh.body == "A-EDIT"


def test_soft_drop_in_kept_fix_round_leaves_round_pr_body_unset(tmp_path):
    rec, gh, _ = _soft_drop_round(tmp_path)
    assert rec["status"] == "accepted"
    assert gh.body == "A-EDIT"
    assert rec.get("pr_body") is None
