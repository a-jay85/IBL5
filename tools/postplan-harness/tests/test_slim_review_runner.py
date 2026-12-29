"""The slim reviewer inside the runner: the hold at every arm site, the one DM, the issue.

Live-shaped replay runs reuse the fakes from test_arm_verdict_gate.py and
test_runner_replay.py. The DM command is a script that appends one line per call.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import types
from types import SimpleNamespace

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import runner
from harness import review_done, slim_review
from harness.adapters.llm import FixtureLlm
from harness.jsb_proof import StageResult
from harness.state import TerminalState, UsageLedger
from test_arm_verdict_gate import (_armable_fixture, _live_stubs,  # noqa: F401
                                    _stateful_armed)
from test_runner_replay import CANNED, _LiveShapedGit, _actions, _run_live_shaped_with

IMPORTANT_REPLY = ("VERDICT: NOT READY\nIMPORTANT:\n- `ibl5/a.php:3` SQL built by concat\n"
                   "NITS:\n- `b.md:1` typo\n")
NITS_REPLY = "VERDICT: READY\nIMPORTANT: none\nNITS:\n- `b.md:1` typo\n"


def _dm_log(monkeypatch, tmp_path):
    log = tmp_path / "dm.log"
    script = tmp_path / "fake-dm"
    script.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{log}'\nexit 0\n")
    script.chmod(0o755)
    monkeypatch.setenv("HOLDREPEAT_DM_CMD", str(script))
    return log


def _dm_lines(log):
    return log.read_text().splitlines() if log.exists() else []


def _names(out):
    return [a["action"] for a in _actions(out)]


def _run(monkeypatch, tmp_path, reply, fx=None, extra=None):
    fx = fx or _armable_fixture()
    _live_stubs(monkeypatch, tmp_path, fx)
    out = str(tmp_path / "out")
    canned = {"slim-review": reply}
    canned.update(extra or {})
    res, llm = _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit, fixture=fx,
                                     canned_extra=canned)
    return res, llm, out


def test_important_finding_unarmed_one_dm(monkeypatch, tmp_path):
    log = _dm_log(monkeypatch, tmp_path)
    res, _llm, out = _run(monkeypatch, tmp_path, IMPORTANT_REPLY)
    names = _names(out)
    assert "pr_merge_auto" not in names, names
    assert res.slim_review["important"] == ["`ibl5/a.php:3` SQL built by concat"]
    assert res.terminal == TerminalState.SHIPPED_HELD
    lines = _dm_lines(log)
    assert len(lines) == 1, lines
    assert "held PR #" in lines[0] and "1 important finding" in lines[0]
    stickies = [a for a in _actions(out) if a["action"] == "pr_sticky_verdict"]
    assert stickies and "· auto-merge held" in stickies[-1]["body"]
    assert slim_review.hold_line(res.slim_review) in stickies[-1]["body"]


def test_nit_only_arms(monkeypatch, tmp_path):
    log = _dm_log(monkeypatch, tmp_path)
    res, _llm, out = _run(monkeypatch, tmp_path, NITS_REPLY)
    names = _names(out)
    assert names.count("pr_merge_auto") >= 1, names
    assert res.slim_review["nits"] == ["`b.md:1` typo"]
    assert _dm_lines(log) == []
    assert "followup_upsert" not in names
    stickies = [a for a in _actions(out) if a["action"] == "pr_sticky_verdict"]
    assert "<details><summary>Nits (1)" in stickies[-1]["body"]
    assert "· auto-merge armed" in stickies[-1]["body"]


def test_phase7_rearm_stays_unarmed_no_second_dm(monkeypatch, tmp_path):
    log = _dm_log(monkeypatch, tmp_path)
    fx = _armable_fixture(ci_fix_rewatch=[{"exit": 8, "failed": ["Tests and Analysis"]},
                                          {"exit": 0, "failed": []}],
                          head_trees=["a" * 40])
    seen = []
    real_rearm = runner._rearm_after_ci_fix

    def spy(*a, **k):
        d = real_rearm(*a, **k)
        seen.append(d)
        return d

    monkeypatch.setattr(runner, "_rearm_after_ci_fix", spy)
    res, _llm, out = _run(monkeypatch, tmp_path, IMPORTANT_REPLY,
                          fx=fx, extra={"ci-fix": ["edits made"]})
    assert seen, "the Phase 7 re-arm never ran"
    assert res.rearm and res.rearm.get("outcome") in ("armed", "held"), res.rearm
    names = _names(out)
    assert "pr_merge_auto" not in names, names
    assert len(_dm_lines(log)) == 1, _dm_lines(log)


def _gh(sticky=None, raises=False):
    gh = types.SimpleNamespace(calls=[])
    gh.pr_merge_auto = lambda pr: gh.calls.append(pr)
    gh.pr_auto_merge_armed = lambda pr: False

    def body(pr):
        if raises:
            raise OSError("gh down")
        return sticky
    gh.pr_sticky_body = body
    return gh


def _arm(gh, pr, lines, verdict="READY"):
    return runner._arm_open_pr(gh, pr, lines.append, verdict=verdict, source="t")


def test_arm_open_pr_reads_slim_hold_line():
    held = "x\n<!-- slim-review: v1 important=2 degraded=0 -->\nREADY\n<!-- pr-ready-verdict -->"
    gh = _gh(held)
    lines: list[str] = []
    assert _arm(gh, 12, lines) is False
    assert gh.calls == [], "an important finding on the sticky must keep the PR unarmed"

    degraded = "<!-- slim-review: v1 important=0 degraded=1 -->\n<!-- pr-ready-verdict -->"
    gh = _gh(degraded)
    _arm(gh, 12, lines)
    assert gh.calls == []

    # The last hold line wins, and a tree move between runs changes nothing.
    cleared = held + "\n<!-- slim-review: v1 important=0 degraded=0 -->\n"
    gh = _gh(cleared)
    _arm(gh, 12, lines)
    assert gh.calls == [12]

    # A sticky saved with CRLF line endings still holds.
    gh = _gh(held.replace("\n", "\r\n"))
    _arm(gh, 12, lines)
    assert gh.calls == [], "a CRLF sticky must keep the hold"


def test_clean_slim_seat_still_needs_a_passing_verdict_word():
    clean = "<!-- slim-review: v1 important=0 degraded=0 -->\nNOT READY\n<!-- pr-ready-verdict -->"
    for verdict in ("NOT READY", None):
        gh = _gh(clean)
        lines: list[str] = []
        assert _arm(gh, 12, lines, verdict=verdict) is False
        assert gh.calls == [], verdict
        assert any(f"review verdict {verdict or 'none'}" in ln for ln in lines), lines


def test_slim_hold_disarms_an_armed_pr():
    held = "<!-- slim-review: v1 important=1 degraded=0 -->\nREADY\n<!-- pr-ready-verdict -->"
    gh = _gh(held)
    gh.pr_auto_merge_armed = lambda pr: True
    gh.disabled = []
    gh.pr_disable_auto_merge = lambda pr: gh.disabled.append(pr)
    _arm(gh, 12, [])
    assert gh.disabled == [12] and gh.calls == []


def test_sticky_without_slim_line_follows_the_sticky_verdict():
    conflict = ("## Conflict report\n\nresolved `a.php`\n\nREADY\n<!-- pr-ready-verdict -->")
    gh = _gh(conflict)
    lines: list[str] = []
    _arm(gh, 7, lines)
    assert gh.calls == [7]
    gh = _gh(None)
    _arm(gh, 7, lines)
    assert gh.calls == [7]
    gh = _gh(raises=True)
    assert _arm(gh, 7, lines) is False
    assert gh.calls == [], "a sticky read error holds (fail-closed)"
    assert any("slim-hold: sticky unreadable; holding" in ln for ln in lines), lines


def test_slim_review_step_makes_no_commit(monkeypatch, tmp_path):
    marks: list[str] = []
    real_run = slim_review.run

    def spy(*a, **k):
        marks.append("seat")
        return real_run(*a, **k)

    monkeypatch.setattr(runner.slim_review, "run", spy)
    res, llm, out = _run(monkeypatch, tmp_path, IMPORTANT_REPLY)
    assert marks == ["seat"]
    argvs = [argv for purpose, argv in llm.tooled_argvs if purpose == slim_review.STAGE]
    assert len(argvs) == 1
    argv = " ".join(argvs[0])
    denied = argvs[0][argvs[0].index("--disallowedTools") + 1].split(",")
    # A literal list: reading DENIED_TOOLS here would follow a mutated tuple.
    for tool in ("Bash", "Write", "Edit", "NotebookEdit", "Agent", "Skill"):
        assert tool in denied, tool
    assert "pr-slim-reviewer" in argv
    # Every git write the run makes happens before the seat; none sits between the
    # seat's review and the first sticky post.
    acts = _actions(out)
    names = [a["action"] for a in acts]
    first_sticky = names.index("pr_sticky_verdict")
    review_edit = max(i for i, n in enumerate(names[:first_sticky]) if n == "pr_edit_body")
    between = names[review_edit:first_sticky]
    for write in ("git_commit", "commit", "git_push", "push", "push_ff"):
        assert write not in between, between


def test_degraded_seat_holds_without_issue(monkeypatch, tmp_path):
    log = _dm_log(monkeypatch, tmp_path)
    res, _llm, out = _run(monkeypatch, tmp_path,
                          {"raise": {"kind": "llm-tooled-timeout", "detail": "slow"}})
    names = _names(out)
    assert res.slim_review["degraded"]
    assert "pr_merge_auto" not in names, names
    assert "followup_upsert" not in names, names
    lines = _dm_lines(log)
    assert len(lines) == 1 and "did not complete" in lines[0], lines

    # A reply the parser cannot read holds the same way.
    res2 = types.SimpleNamespace(slim_review=None)
    res2.slim_review = slim_review.parse("VERDICT: READY\nIMPORTANT: None of these\nNITS: none")
    assert runner._slim_hold(_gh(), 1, res2, lambda m: None) is True


def test_unfixed_findings_important_only(monkeypatch, tmp_path):
    _dm_log(monkeypatch, tmp_path)
    res, _llm, out = _run(monkeypatch, tmp_path, IMPORTANT_REPLY)
    upserts = [a for a in _actions(out) if a["action"] == "followup_upsert"]
    assert len(upserts) == 1
    assert "SQL built by concat" in upserts[0]["body"]
    assert "typo" not in upserts[0]["body"], "nits never go to the issue"

    res2 = types.SimpleNamespace(slim_review=None)
    res2.slim_review = {"verdict": "READY", "important": [], "nits": ["n"], "degraded": ""}
    assert runner._unfixed_finding_items(res2, None) == []



def _post_review_env(monkeypatch, delta):
    """Stub the reviewed..head file list and the delta seat; return the delta calls."""
    calls: list[list[str]] = []
    real_run = runner.subprocess.run

    def fake_run(argv, *a, **k):
        if isinstance(argv, (list, tuple)) and "--name-only" in argv:
            return types.SimpleNamespace(returncode=0, stdout="ibl5/fix.php\0", stderr="")
        return real_run(argv, *a, **k)

    def fake_delta(git, gh, llm, worktree, plan, files, log, *, tag, pr, master_context=""):
        calls.append(list(files))
        return dict(delta, files=list(files))

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setattr(runner, "_delta_files_review", fake_delta)
    return calls


def _state(rec, head="b" * 40):
    git = types.SimpleNamespace(head=lambda: head)
    res = types.SimpleNamespace(slim_review=rec)
    return runner._slim_state(git, _gh(), None, ".", None, res, 12, lambda _m: None)


def test_commit_after_slim_review_gets_a_delta_review(monkeypatch):
    calls = _post_review_env(monkeypatch, {"important": 1, "degraded": False,
                                           "findings": ["`ibl5/fix.php:2` new bug"]})
    rec = {"important": [], "nits": [], "degraded": None, "head": "a" * 40}
    st = _state(rec)
    assert calls == [["ibl5/fix.php"]]
    assert st["held"] is True and st["important"] == 1
    assert rec["important"] == ["`ibl5/fix.php:2` new bug"]


def test_clean_delta_review_moves_the_reviewed_head(monkeypatch):
    calls = _post_review_env(monkeypatch, {"important": 0, "degraded": False, "findings": []})
    rec = {"important": [], "nits": [], "degraded": None, "head": "a" * 40}
    assert _state(rec)["held"] is False
    assert rec["head"] == "b" * 40
    assert _state(rec)["held"] is False and len(calls) == 1, "the same head is not re-reviewed"


def test_unknown_reviewed_head_holds(monkeypatch):
    _post_review_env(monkeypatch, {"important": 0, "degraded": False, "findings": []})
    st = _state({"important": [], "nits": [], "degraded": None})
    assert st["held"] is True and st["degraded"] is True


HOLD_LINE = "<!-- slim-review: v1 important=1 degraded=0 -->"


def test_mark_sticky_slim_held_keeps_marker_on_last_line():
    from harness import fidelity
    # The way fidelity.compose_sticky ends: details, a blank line, the verdict word, the marker.
    body = ("## Verdict\n\nsome lines\n\n</details>\n\nREADY\n"
            f"{fidelity.STICKY_MARKER}\n")
    written = []
    gh = types.SimpleNamespace(pr_arm_sticky_body=lambda pr: body,
                               pr_sticky_verdict=lambda pr, b: written.append(b))
    ret = runner._mark_sticky_slim_held(gh, 7, lambda m: None, 1, False)
    assert written and ret == written[-1]
    lines = [ln for ln in written[-1].split("\n") if ln.strip()]
    assert lines[-1] == fidelity.STICKY_MARKER
    assert lines[-2] == "READY"
    assert lines[-3] == HOLD_LINE
    assert fidelity.sticky_arming_verdict(written[-1]) == "READY"


def test_mark_sticky_slim_held_marker_only_body():
    from harness import fidelity
    body = f"{fidelity.STICKY_MARKER}\n"
    written = []
    gh = types.SimpleNamespace(pr_arm_sticky_body=lambda pr: body,
                               pr_sticky_verdict=lambda pr, b: written.append(b))
    runner._mark_sticky_slim_held(gh, 7, lambda m: None, 1, False)
    lines = [ln for ln in written[-1].split("\n") if ln.strip()]
    assert lines == [HOLD_LINE, fidelity.STICKY_MARKER]


@pytest.mark.parametrize("kind", ["llm-usage-limit", "llm-auth-expired", "llm-refusal"])
def test_terminal_seat_error_disarms_before_the_stop(monkeypatch, tmp_path, kind):
    from harness.state import HarnessError

    def boom(*a, **k):
        raise HarnessError(kind, "seat stopped")

    monkeypatch.setattr(runner.slim_review, "run", boom)
    res, _llm, out = _run(monkeypatch, tmp_path, NITS_REPLY)
    assert res.error_kind == kind
    assert "pr_disable_auto_merge" in _names(out)


def test_runner_spawns_no_fidelity_session(monkeypatch, tmp_path):
    # ADR-0328: the slim seat is the only reviewer. No call names the retired
    # plan-fidelity reviewer, by agent def or by purpose.
    res, llm, out = _run(monkeypatch, tmp_path, NITS_REPLY)
    purposes = [p for p, _argv in llm.tooled_argvs] + [c.purpose for c in llm.ledger.calls]
    argvs = [" ".join(argv) for _p, argv in llm.tooled_argvs]
    assert not any("fidelity" in p for p in purposes), purposes
    assert not any("pr-ready-phase6" in a for a in argvs), argvs
    assert purposes.count(slim_review.STAGE) >= 1, purposes
    assert not hasattr(res, "fidelity")
    assert not hasattr(runner, "_run_fidelity")


def test_slim_review_writes_done_marker(monkeypatch, tmp_path):
    res, _llm, out = _run(monkeypatch, tmp_path, NITS_REPLY)
    assert not res.slim_review.get("degraded")
    assert res.pr_number
    marker = tmp_path / f"post-plan-slim-review-{res.pr_number}.done"
    assert marker.exists(), sorted(p.name for p in tmp_path.iterdir())


def test_degraded_slim_review_writes_no_marker(monkeypatch, tmp_path):
    res, _llm, out = _run(monkeypatch, tmp_path,
                          {"raise": {"kind": "llm-tooled-timeout", "detail": "slow"}})
    assert res.slim_review["degraded"]
    assert not list(tmp_path.glob("post-plan-slim-review-*.done"))
    # The writer itself skips a degraded record, and a failed write never raises.
    logs: list[str] = []
    runner._write_slim_done_marker(7, {"degraded": "seat error"}, logs.append)
    assert not (tmp_path / "post-plan-slim-review-7.done").exists()
    monkeypatch.setattr(runner, "SLIM_DONE_DIR", str(tmp_path / "missing-dir"))
    runner._write_slim_done_marker(7, {"degraded": ""}, logs.append)
    assert any("done marker write FAILED" in ln for ln in logs), logs


# --- Merge digest: sticky wiring, delta survival, PR-body upsert ---

def test_post_sticky_passes_slim_digest_rows():
    import ast
    with open(runner.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute) and n.func.attr == "compose_sticky"
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "fidelity"]
    assert len(calls) == 1
    fifth = calls[0].args[4]
    assert isinstance(fifth, ast.Call)
    assert isinstance(fifth.func, ast.Attribute) and fifth.func.attr == "slim_digest_rows"
    assert "res.slim_review" in ast.unparse(fifth.args[0])


_DIGEST = {"rows": ["**What changed:** x", "**Why:** y", "**Watch:** z"], "degraded": ""}


@pytest.mark.parametrize("delta", [
    {"important": 0, "degraded": False, "findings": []},
    {"important": 0, "degraded": True, "findings": []},
])
def test_slim_state_delta_keeps_digest(monkeypatch, delta):
    import copy
    calls = _post_review_env(monkeypatch, delta)
    rec = {"important": [], "nits": [], "degraded": None, "head": "a" * 40,
           "digest": copy.deepcopy(_DIGEST)}
    before = copy.deepcopy(rec["digest"])
    _state(rec)
    assert calls == [["ibl5/fix.php"]]
    assert rec["digest"] == before


class _BodyGh:
    def __init__(self, body="Summary text.\n", raises=None):
        self.body = body
        self.edits: list[str] = []
        self.reads = 0
        self.raises = raises

    def pr_body_fresh(self):
        self.reads += 1
        return self.body

    def pr_edit_body(self, pr, body):
        if self.raises:
            raise self.raises
        self.edits.append(body)
        self.body = body


def _rows(rec):
    from harness import fidelity
    return fidelity.slim_digest_rows(rec, {}, {})


def _good_rec():
    return {"verdict": "READY", "important": [], "nits": [], "degraded": "",
            "digest": dict(_DIGEST)}


def test_pr_body_digest_inserts_then_is_idempotent():
    from harness import fidelity
    gh, logs, rec = _BodyGh(), [], _good_rec()
    assert runner._upsert_pr_body_digest(gh, 5, rec, _rows(rec), {}, logs.append) == "updated"
    assert gh.body.count("## Merge digest") == 1
    for lbl in fidelity.LABELS:
        assert gh.body.count(lbl) == 1, lbl
    assert "Summary text." in gh.body
    assert runner._upsert_pr_body_digest(gh, 5, rec, _rows(rec), {}, logs.append) == "unchanged"
    assert len(gh.edits) == 1


def test_pr_body_digest_replaces_stale_block():
    from harness.classify import render_merge_digest
    stale = render_merge_digest(["**What changed:** OLD-ROW"]) + "\n\nSummary text.\n"
    gh, rec = _BodyGh(body=stale), _good_rec()
    assert runner._upsert_pr_body_digest(gh, 5, rec, _rows(rec), {}, lambda _m: None) \
        == "updated"
    assert "OLD-ROW" not in gh.body
    assert gh.body.count("## Merge digest") == 1
    assert "**What changed:** x" in gh.body and "Summary text." in gh.body


def test_pr_body_digest_skips_degraded():
    bad = _good_rec()
    bad["digest"] = {"rows": [], "degraded": "missing **Watch:**"}
    gh, logs = _BodyGh(), []
    # The body is read, because an older digest block there would be stale.
    assert runner._upsert_pr_body_digest(gh, 5, bad, _rows(bad), {}, logs.append) == "skipped"
    assert gh.reads == 1 and gh.edits == []
    assert any("PR body digest left as is" in ln for ln in logs), logs
    missing = _good_rec()
    del missing["digest"]
    for rec, rows in ((missing, _rows(missing)), (_good_rec(), [])):
        gh, logs = _BodyGh(), []
        assert runner._upsert_pr_body_digest(gh, 5, rec, rows, {}, logs.append) == "skipped"
        assert gh.reads == 0 and gh.edits == []
        assert any("PR body digest left as is" in ln for ln in logs), logs


def test_pr_body_digest_skips_when_the_body_read_comes_back_empty():
    # LiveGh._fetch_meta turns a failed read into {}, so pr_body_fresh returns "".
    # Writing then would replace the Summary and After merge rows with the digest alone.
    for blank in ("", "  \n"):
        gh, logs, rec = _BodyGh(body=blank), [], _good_rec()
        assert runner._upsert_pr_body_digest(gh, 5, rec, _rows(rec), {}, logs.append) \
            == "skipped"
        assert gh.edits == []
        assert any("read came back empty" in ln for ln in logs), logs


def test_pr_body_digest_failure_is_logged():
    gh, logs, rec = _BodyGh(raises=OSError("boom")), [], _good_rec()
    assert runner._upsert_pr_body_digest(gh, 5, rec, _rows(rec), {}, logs.append) == "failed"
    assert any("PR body digest write FAILED (OSError)" in ln for ln in logs), logs


_TASK_WATCH = "**Watch:** The new launchd job is not installed by merging."


def test_pr_body_digest_skips_rows_that_trip_the_after_merge_prose_gate():
    # The required Meta checks job runs bin/check-post-merge-recipe on the PR body. A Watch
    # row that reads as an owner task after merge turns it red when no After merge row exists.
    rec = _good_rec()
    rows = _rows(rec)
    rows[2] = _TASK_WATCH
    gh, logs = _BodyGh(), []
    assert runner._upsert_pr_body_digest(gh, 5, rec, rows, {}, logs.append) == "skipped"
    assert gh.edits == []
    assert any("after-merge prose gate" in ln for ln in logs), logs


def _stale_body(rest="Summary text.\n"):
    from harness.classify import render_merge_digest
    block = render_merge_digest(["**What changed:** OLD-ROW"])
    return block + "\n\n" + rest if rest else block


def _degraded_digest_rec():
    rec = _good_rec()
    rec["digest"] = {"rows": [], "degraded": "missing **Watch:**"}
    return rec


def test_degraded_digest_clears_stale_pr_body_block():
    gh, logs, rec = _BodyGh(body=_stale_body()), [], _degraded_digest_rec()
    assert runner._upsert_pr_body_digest(gh, 5, rec, _rows(rec), {}, logs.append) == "cleared"
    assert gh.edits == ["Summary text.\n"]
    assert any("stale PR body digest removed" in ln for ln in logs), logs


def test_failed_seat_clears_stale_pr_body_block():
    gh = _BodyGh(body=_stale_body())
    rec = {"verdict": "NOT READY", "important": [], "nits": [],
           "degraded": "seat error: RuntimeError"}
    assert runner._upsert_pr_body_digest(gh, 5, rec, _rows(rec), {}, lambda _m: None) \
        == "cleared"
    assert gh.edits == ["Summary text.\n"]


def test_carried_record_without_digest_keeps_pr_body_block():
    carried = _good_rec()
    del carried["digest"]
    for rec, rows in ((carried, _rows(carried)), (None, [])):
        gh = _BodyGh(body=_stale_body())
        assert runner._upsert_pr_body_digest(gh, 5, rec, rows, {}, lambda _m: None) == "skipped"
        assert gh.edits == []
        assert gh.body == _stale_body()


def test_prose_gate_drop_clears_stale_pr_body_block():
    rec = _good_rec()
    rows = _rows(rec)
    rows[2] = _TASK_WATCH
    gh, logs = _BodyGh(body=_stale_body()), []
    assert runner._upsert_pr_body_digest(gh, 5, rec, rows, {}, logs.append) == "cleared"
    assert gh.edits == ["Summary text.\n"]
    assert any("after-merge prose gate" in ln for ln in logs), logs


def test_degraded_digest_without_block_leaves_pr_body():
    gh, rec = _BodyGh(), _degraded_digest_rec()
    assert runner._upsert_pr_body_digest(gh, 5, rec, _rows(rec), {}, lambda _m: None) \
        == "skipped"
    assert gh.edits == []


def test_degraded_digest_never_blanks_a_digest_only_body():
    gh, rec = _BodyGh(body=_stale_body(rest="")), _degraded_digest_rec()
    assert runner._upsert_pr_body_digest(gh, 5, rec, _rows(rec), {}, lambda _m: None) \
        == "skipped"
    assert gh.edits == []


def test_pr_body_digest_prose_gate_passes_with_an_after_merge_row():
    body = ("Summary text.\n\n## After merge\n\n"
            "- **Row 1** [manual] — install the launchd job\n")
    rec = _good_rec()
    rows = _rows(rec)
    rows[2] = _TASK_WATCH
    gh = _BodyGh(body=body)
    assert runner._upsert_pr_body_digest(gh, 5, rec, rows, {}, lambda _m: None) == "updated"


def test_pr_body_digest_written_when_the_body_already_fails_the_prose_gate():
    # The digest adds no new failure, so it still lands; skipping would only hide it.
    gh, rec = _BodyGh(body="The owner runs bin/foo by hand.\n"), _good_rec()
    rows = _rows(rec)
    rows[2] = _TASK_WATCH
    assert runner._upsert_pr_body_digest(gh, 5, rec, rows, {}, lambda _m: None) == "updated"


def test_seat_digest_rows_linkify_backlog_refs():
    rec = _good_rec()
    rec["digest"] = {"rows": ["**What changed:** fixes backlog#45", "**Why:** y",
                              "**Watch:** z"], "degraded": ""}
    assert "/IBL5-backlog/issues/45>)" in _rows(rec)[0]


# -- sticky review key and settle re-dispatch (backlog#2476) -----------------------

T_ = "1" * 40
F_ = "c" * 40
KEY_LINE = f"<!-- sticky-fp: v1 tree={T_} fp={F_} -->"


def _keyed_sticky(banner="· auto-merge armed", extra=()):
    from harness import fidelity
    lines = [f"**READY** — 2026-12-15 {banner}", *extra, "",
             "<details><summary>Audit trail</summary>", "",
             f"**Reviewed tree:** {T_}", HOLD_LINE, "", "</details>",
             KEY_LINE, "", "READY", fidelity.STICKY_MARKER]
    return "\n".join(lines) + "\n"


def _rewriter_cases():
    from harness import fidelity
    held = [fidelity.ARM_HELD_MARKER, "Auto-merge held: 1 important /pr-review finding(s) not on a diff line"]
    return {
        "held": (_keyed_sticky(), lambda gh, log: runner._mark_sticky_held(gh, 7, log, "some reason")),
        "unarmed": (_keyed_sticky(), lambda gh, log: runner._mark_sticky_unarmed(gh, 7, log, "waiting")),
        "armed": (_keyed_sticky("· auto-merge pending"), lambda gh, log: runner._mark_sticky_armed(gh, 7, log)),
        "append_hold": (_keyed_sticky("· auto-merge held", held),
                        lambda gh, log: runner._append_sticky_hold(gh, 7, log, "another")),
        "cleared": (_keyed_sticky("· auto-merge held", held),
                    lambda gh, log: runner._rewrite_cleared_sticky(gh, 7, log)),
        "red_ci": (_keyed_sticky(), lambda gh, log: runner._red_ci_mark_sticky(gh, log, 7, "red ci block")),
    }


@pytest.mark.parametrize("case", sorted(_rewriter_cases()))
def test_sticky_rewriters_keep_review_key(case):
    body, call = _rewriter_cases()[case]
    if case == "red_ci":
        body = body.replace("<details><summary>Audit trail</summary>", runner.RED_CI_STICKY_ANCHOR)
    written = []
    gh = types.SimpleNamespace(pr_arm_sticky_body=lambda pr: body, pr_sticky_body=lambda pr: body,
                               pr_sticky_verdict=lambda pr, b: written.append(b))
    call(gh, lambda m: None)
    assert written, f"{case} wrote nothing"
    assert written[-1].splitlines().count(KEY_LINE) == 1, written[-1]


def _later_review(body, call):
    """Run `call` on a posted sticky `body`. Returns the written bodies."""
    written = []

    def write(pr, b):
        written.append(b)
    gh = types.SimpleNamespace(
        pr_arm_sticky_body=lambda pr: written[-1] if written else body,
        pr_sticky_verdict=write)
    call(gh, lambda m: None)
    return written


def _settle_on_newer_code(body):
    """The settle verdict for `body` once a clean /pr-review marker covers newer code."""
    tree, fp = "2" * 40, "d" * 40
    comments = [{"author_association": "OWNER", "body": b} for b in
                (body, review_done.marker_line(tree, 0, 0, False, fp))]
    r = subprocess.run(
        [sys.executable, "-I", review_done.__file__, "settle"], capture_output=True, text=True,
        timeout=60, input=json.dumps({"current_tree": tree, "current_fp": fp,
                                      "comments": comments}))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.parametrize("old_important", [0, 1])
def test_settle_holds_when_a_later_review_raises_the_count(old_important):
    body = _keyed_sticky().replace("important=1", f"important={old_important}")
    # The old sticky alone does not hold newer code that has a clean marker.
    assert _settle_on_newer_code(body)["state"] == "success"
    written = _later_review(body, lambda gh, log: runner._decline_arm(
        gh, 7, log, "fix review found a problem", important=old_important + 1))
    assert review_done.STICKY_FP_PREFIX not in written[-1]
    assert written[-1].rstrip().endswith(review_done.STICKY_MARKER)
    assert _settle_on_newer_code(written[-1]) == {
        "state": "pending",
        "description": f"REVIEW-HOLD: post-plan review holds ({old_important + 1} "
                       "important finding(s))"}


def test_settle_holds_when_newer_code_review_matches_the_old_count():
    written = _later_review(_keyed_sticky(), lambda gh, log: runner._decline_arm(
        gh, 7, log, "fix review found a problem", important=1, newer_code=True))
    assert review_done.STICKY_FP_PREFIX not in written[-1]
    assert HOLD_LINE in written[-1].splitlines()
    assert _settle_on_newer_code(written[-1])["state"] == "pending"


def test_same_review_decline_keeps_the_key():
    """The run that posted the sticky declines with the counts already on it. That is the
    keyed review itself, so newer code with a clean marker must still clear it."""
    written = _later_review(_keyed_sticky(), lambda gh, log: runner._decline_arm(
        gh, 7, log, "slim review found 1 important finding(s)", important=1))
    assert written[-1].splitlines().count(KEY_LINE) == 1
    assert _settle_on_newer_code(written[-1])["state"] == "success"


def _inputs_gh(tree=T_, fp=F_, raises=False):
    def reader(pr, head=None):
        if raises:
            raise OSError("gh down")
        return {"current_tree": tree, "current_fp": fp, "comments": []}
    return types.SimpleNamespace(pr_review_done_inputs=reader)


def test_sticky_review_key_needs_matching_tree():
    logs = []
    assert runner._sticky_review_key(_inputs_gh(), 7, T_, logs.append) == (T_, F_)
    assert runner._sticky_review_key(_inputs_gh(), 7, "2" * 40, logs.append) is None
    assert runner._sticky_review_key(_inputs_gh(fp="nothex"), 7, T_, logs.append) is None
    assert runner._sticky_review_key(_inputs_gh(fp=None), 7, T_, logs.append) is None
    assert runner._sticky_review_key(types.SimpleNamespace(), 7, T_, logs.append) is None
    assert logs == []
    assert runner._sticky_review_key(_inputs_gh(raises=True), 7, T_, logs.append) is None
    assert logs == ["sticky key: read FAILED for PR #7 (OSError); sticky written without a key"]


def test_every_sticky_write_goes_through_write_sticky():
    import ast
    with open(runner.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    inside = {id(n) for fn in ast.walk(tree)
              if isinstance(fn, ast.FunctionDef) and fn.name == "_write_sticky"
              for n in ast.walk(fn)}
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute) and n.func.attr == "pr_sticky_verdict"]
    assert calls, "no pr_sticky_verdict call found"
    stray = [n.lineno for n in calls if id(n) not in inside]
    assert not stray, f"pr_sticky_verdict called outside _write_sticky at lines {stray}"


def test_write_sticky_dispatches_after_write():
    order = []
    gh = types.SimpleNamespace(pr_sticky_verdict=lambda pr, b: order.append("write") or "42",
                               dispatch_settle=lambda pr: order.append("dispatch"))
    assert runner._write_sticky(gh, 7, "body", lambda m: None) == "42"
    assert order == ["write", "dispatch"]
    order.clear()

    def boom(pr, b):
        raise OSError("write failed")
    gh.pr_sticky_verdict = boom
    with pytest.raises(OSError):
        runner._write_sticky(gh, 7, "body", lambda m: None)
    assert order == []


def _posted_sticky(body, logs=None):
    posted = []
    gh = types.SimpleNamespace(pr_sticky_verdict=lambda pr, b: posted.append(b) or "9")
    runner._write_sticky(gh, 7, body, (logs if logs is not None else []).append)
    return posted[0]


def test_write_sticky_masks_a_short_secret_and_keeps_machine_lines():
    token = "ghp_" + "a1B2c3D4e5" * 4
    password = "".join(("Zq8", "vN3x", "Lw7Rk2"))
    keep = ["**READY** · auto-merge held", runner.fidelity.ARM_HELD_MARKER,
            "<!-- slim-review: v1 important=1 degraded=0 -->",
            f"<!-- sticky-fp: v1 tree={T_} fp={'3' * 40} -->", runner.fidelity.STICKY_MARKER]
    body = "\n".join(keep[:2] + [f"Auto-merge held: GITHUB_TOKEN={token}",
                                 f"API_KEY={password}"] + keep[2:]) + "\n"
    out = _posted_sticky(body)
    assert token not in out and password not in out
    assert [ln for ln in out.splitlines() if ln in keep] == keep
    assert _posted_sticky(out) == out   # a rewrite of a posted sticky changes nothing


@pytest.mark.parametrize("value", ["slim", "important", "verdict", "degraded", "review", "held"])
def test_a_found_value_cannot_rewrite_the_machine_lines(value):
    keep = ["**NOT READY** · auto-merge held", "Auto-merge held: 2 important /pr-review finding(s) "
            "not on a diff line", runner.fidelity.ARM_HELD_MARKER,
            "<!-- slim-review: v1 important=1 degraded=0 -->", runner.fidelity.STICKY_MARKER]
    out = _posted_sticky("\n".join([*keep[:3], f'the diff has password = "{value}" in it',
                                    *keep[3:]]) + "\n")
    assert 'password = "***"' in out
    assert [ln for ln in out.splitlines() if ln in keep] == keep


def test_a_copied_marker_cannot_carry_a_secret():
    secret = "".join(("Zq8", "vN3x", "Lw7Rk2"))
    for line in (f"<!-- slim-review: v1 important={secret} degraded=0 -->",
                 f"**Reviewed tree:** {secret}", f"Auto-merge held: {secret}",
                 f"<!-- slim-review: v1 important=1 degraded=0 --> {secret}"):
        assert secret not in _posted_sticky(f"MYSQL_PWD={secret}\n{line}\n")


def test_a_token_word_before_a_marker_line_does_not_eat_it():
    hold = "<!-- slim-review: v1 important=1 degraded=0 -->"
    assert _posted_sticky(f"it sends Bearer\n{hold}\n") == f"it sends Bearer\n{hold}\n"


_PLAIN_PW = "".join(("Zq8", "vN3x", "Lw7Rk2"))
_BASIC = base64.b64encode(f"admin:{_PLAIN_PW}".encode()).decode()
_B64_PW = base64.b64encode(_PLAIN_PW.encode()).decode()


@pytest.mark.parametrize("lines", [
    pytest.param([f"DB_PASSWORD={_PLAIN_PW}"], id="plain"),
    pytest.param([f"DB_PASSWORD={_PLAIN_PW}", f"Authorization: Basic {_BASIC}"], id="plain_and_basic"),
    pytest.param([f"DB_PASSWORD={_PLAIN_PW}", f'password="{_B64_PW}"'], id="plain_and_base64"),
    pytest.param([f'password="{_B64_PW}"'], id="base64"),
])
def test_an_encoded_secret_does_not_stop_the_sticky_mask(lines):
    keep = ["**NOT READY** · auto-merge held", runner.fidelity.ARM_HELD_MARKER,
            "<!-- slim-review: v1 important=1 degraded=0 -->", runner.fidelity.STICKY_MARKER]
    logs = []
    out = _posted_sticky("\n".join([*keep[:2], *lines, *keep[2:]]) + "\n", logs)
    assert not [v for v in (_PLAIN_PW, _BASIC, _B64_PW) if v in out]
    assert [ln for ln in out.splitlines() if ln in keep] == keep
    assert logs == []


def test_write_sticky_masks_the_rest_when_one_finding_has_no_place(monkeypatch):
    hold = "<!-- slim-review: v1 important=1 degraded=0 -->"
    real = runner.secret_scan._locate
    monkeypatch.setattr(runner.secret_scan, "_locate", lambda *a: [
        *real(*a), runner.secret_scan._Finding("gone", (), False)])
    logs = []
    assert _posted_sticky(f"DB_PASSWORD={_PLAIN_PW}\n{hold}\n", logs) == f"DB_PASSWORD=***\n{hold}\n"
    assert logs == ["sticky: one finding has no place in the text for PR #7; "
                    "every other one is masked"]


def test_write_sticky_keeps_the_hold_when_the_scan_cannot_run(monkeypatch):
    def no_scan(text, **_kw):
        raise runner.secret_scan.ScanUnavailable("gitleaks not found")
    monkeypatch.setattr(runner.secret_scan, "mask_secrets", no_scan)
    token, hold, logs = "ghp_" + "a1B2c3D4e5" * 4, "<!-- slim-review: v1 important=1 degraded=0 -->", []
    out = _posted_sticky(f"held: {token}\n{hold}\n", logs)
    assert out == f"held: ***\n{hold}\n"
    assert logs == ["sticky: secret scan could not run for PR #7 (gitleaks not found); "
                    "token patterns masked only"]


def test_write_sticky_without_dispatch_method_just_writes():
    gh = types.SimpleNamespace(pr_sticky_verdict=lambda pr, b: "9")
    assert runner._write_sticky(gh, 7, "body", lambda m: None) == "9"


def test_write_sticky_dispatch_failure_is_logged():
    def boom(pr):
        raise RuntimeError("no")
    logs = []
    gh = types.SimpleNamespace(pr_sticky_verdict=lambda pr, b: "1", dispatch_settle=boom)
    runner._write_sticky(gh, 7, "body", logs.append)
    assert any(ln.startswith("resettle: dispatch FAILED for PR #7 (RuntimeError)") for ln in logs), logs


def test_real_client_has_dispatch_settle(tmp_path):
    from harness.adapters import ghad
    gh = ghad.LiveGh(str(tmp_path), str(tmp_path), "b")
    calls = []
    gh._gh = lambda *a, **k: calls.append(a) or "a-jay85/IBL5\n"
    gh.dispatch_settle(7)
    assert ("workflow", "run", "all-checks-settled.yml", "--repo", "a-jay85/IBL5",
            "-f", "pr_number=7") in calls, calls


# ---------------------------------------------------------------- jsb-native hold

def _run_jsb(monkeypatch, tmp_path, state, reply=NITS_REPLY):
    _dm_log(monkeypatch, tmp_path)
    fx = _armable_fixture()
    fx["jsb_proof"] = True
    result = StageResult(state=state, reason="parity-tests did not succeed",
                         levels=("jsb-native",), patch_key="c" * 40)
    monkeypatch.setattr(runner.jsb_proof, "check", lambda **_kw: result)
    return _run(monkeypatch, tmp_path, reply, fx=fx)


def test_jsb_hold_makes_slim_terminal_not_ready(monkeypatch, tmp_path):
    res, llm, out = _run_jsb(monkeypatch, tmp_path, "failed")
    assert res.jsb_proof.state == "failed"
    assert runner._slim_terminal(res) == "NOT READY"
    assert res.slim_review["important"] == [
        "jsb-native tests not green: failed on cccccccccccc (parity-tests did not succeed)."]
    assert "pr_merge_auto" not in _names(out), _names(out)
    assert res.terminal == TerminalState.SHIPPED_HELD


def test_jsb_pass_leaves_record_unchanged(monkeypatch, tmp_path):
    res, _llm, out = _run_jsb(monkeypatch, tmp_path, "pass")
    assert runner._slim_terminal(res) == "READY"
    assert res.slim_review["important"] == []
    assert _names(out).count("pr_merge_auto") >= 1


def test_jsb_hold_with_no_seat_record_stays_none():
    held = StageResult(state="failed", reason="r", patch_key="c" * 40)
    assert runner.jsb_proof.apply_hold(None, held) is None


def test_jsb_check_crash_holds(monkeypatch):
    def boom(**_kw):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(runner.jsb_proof, "check_pr", boom)
    gh = types.SimpleNamespace(pr_body=lambda: "")
    plan = types.SimpleNamespace(found=False, path="")
    got = runner._jsb_proof_check(gh, plan, ".", lambda _m: None)
    assert got.state == "could-not-run" and "secret" not in got.reason


def test_jsb_hold_reaches_the_partial_review(monkeypatch, tmp_path):
    """The path that reviews only some files never sees `res`, so it runs its own check."""
    held = StageResult(state="failed", reason="r", levels=("jsb-native",), patch_key="c" * 40)
    seen = {}

    def seat(*_a, **kw):
        seen.update(kw)
        return {"verdict": "READY", "important": [], "nits": [], "degraded": ""}

    monkeypatch.setattr(runner, "_jsb_proof_check", lambda *_a: held)
    monkeypatch.setattr(runner, "_slim_plan_text", lambda *_a: "")
    monkeypatch.setattr(runner, "_merge_target", lambda _git: "origin/master")
    monkeypatch.setattr(runner.slim_review, "run", seat)
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda *_a, **_k: types.SimpleNamespace(stdout="diff --git a/x b/x\n"))
    gh = types.SimpleNamespace(pr_meta=lambda: {}, pr_body=lambda: "")
    git = types.SimpleNamespace(branch=lambda: "b")
    out = runner._delta_files_review(git, gh, None, ".", None, ["x"], lambda _m: None,
                                     tag="t", pr=1)
    assert out["important"] == 1 and "failed on cccccccccccc" in out["findings"][0]
    assert "State: failed" in seen["harness_checks"]


def _partial_git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                   check=True, capture_output=True, text=True)


def _partial_repo(tmp_path):
    """A PR that edits two files, adds, deletes and renames one each, on a base that moved."""
    repo = tmp_path / "repo"
    (repo / "bin").mkdir(parents=True)
    (repo / "tests").mkdir()
    _partial_git(repo, "init", "-q", "-b", "main")
    (repo / "bin/check-plan").write_text("one\n")
    (repo / "lib.py").write_text("one\n")
    (repo / "gone.txt").write_text("bye\n")
    (repo / "old_name.py").write_text("".join(f"line {i}\n" for i in range(20)))
    _partial_git(repo, "add", "-A")
    _partial_git(repo, "commit", "-q", "-m", "base")
    _partial_git(repo, "checkout", "-q", "-b", "pr")
    (repo / "bin/check-plan").write_text("two\n")
    (repo / "lib.py").write_text("two\n")
    (repo / "gone.txt").unlink()
    (repo / "old_name.py").rename(repo / "new_name.py")
    (repo / "tests/test_a.py").write_text("def test_a():\n    assert True\n")
    _partial_git(repo, "add", "-A")
    _partial_git(repo, "commit", "-q", "-m", "pr")
    _partial_git(repo, "checkout", "-q", "main")
    (repo / "master_only.txt").write_text("later\n")
    _partial_git(repo, "add", "-A")
    _partial_git(repo, "commit", "-q", "-m", "master moved")
    _partial_git(repo, "checkout", "-q", "pr")
    return repo


def _partial_review(monkeypatch, repo, files, *, section="",
                    reply="VERDICT: READY\nIMPORTANT: none\nNITS: none\n"):
    prompts = []

    class _PromptLLM:
        def call_tooled(self, stage, model, prompt, **kw):
            prompts.append(prompt)
            return reply

    monkeypatch.setattr(runner, "_jsb_proof_check", lambda *a, **k: None)
    monkeypatch.setattr(runner.jsb_proof, "harness_section", lambda _r: section)
    monkeypatch.setattr(runner.jsb_proof, "apply_hold", lambda rec, _r: rec)
    git = SimpleNamespace(merge_target=lambda: "main", branch=lambda: "")
    gh = SimpleNamespace(pr_meta=lambda: {"title": "t"}, pr_body=lambda: "adds tests/test_a.py")
    out = runner._delta_files_review(git, gh, _PromptLLM(), str(repo), None, files,
                                     lambda _m: None, tag="post-review", pr=1)
    return out, prompts


def test_delta_review_prompt_names_the_left_out_pr_files(monkeypatch, tmp_path):
    out, prompts = _partial_review(monkeypatch, _partial_repo(tmp_path), ["bin/check-plan"])
    assert out["degraded"] is False
    note = prompts[0].split("## Partial diff", 1)[1]
    listed = note.split("```text\n", 1)[1].split("\n```", 1)[0].splitlines()
    assert listed == ["D gone.txt", "M lib.py", "A new_name.py", "D old_name.py",
                      "A tests/test_a.py"]


def test_partial_review_prompt_skips_digest(monkeypatch, tmp_path):
    out, prompts = _partial_review(monkeypatch, _partial_repo(tmp_path), ["bin/check-plan"])
    assert out["degraded"] is False
    assert slim_review.NO_DIGEST_SECTION in prompts[0]
    # Only the partial-review path may name the note: the main review needs its digest.
    plain = slim_review.build_prompt("d", "", "", "t", "b", ".")
    assert slim_review.NO_DIGEST_SECTION not in plain
    with open(runner.__file__, encoding="utf-8") as fh:
        assert fh.read().count("NO_DIGEST_SECTION") == 1


def test_partial_review_keeps_jsb_section_beside_the_note(monkeypatch, tmp_path):
    _out, prompts = _partial_review(monkeypatch, _partial_repo(tmp_path), ["bin/check-plan"],
                                    section="JSB-SECTION")
    assert slim_review.NO_DIGEST_SECTION in prompts[0]
    assert "JSB-SECTION" in prompts[0]


def test_partial_review_survives_an_ignored_note(monkeypatch, tmp_path):
    out, _prompts = _partial_review(
        monkeypatch, _partial_repo(tmp_path), ["bin/check-plan"],
        reply=("VERDICT: READY\nIMPORTANT: none\nNITS:\n"
               "MERGE DIGEST:\n**What changed:** x\n**Why:** y\n"))
    assert out["degraded"] is False
    assert out["findings"] == []


def test_delta_review_of_every_pr_file_has_no_partial_note(monkeypatch, tmp_path):
    every = ["bin/check-plan", "gone.txt", "lib.py", "new_name.py", "old_name.py",
             "tests/test_a.py"]
    out, prompts = _partial_review(monkeypatch, _partial_repo(tmp_path), every)
    assert out["degraded"] is False
    assert "## Partial diff" not in prompts[0]


def test_delta_review_holds_when_the_file_list_fails(monkeypatch, tmp_path):
    def boom(*_a, **_k):
        raise subprocess.CalledProcessError(128, "git")

    monkeypatch.setattr(runner, "_left_out_files", boom)
    out, prompts = _partial_review(monkeypatch, _partial_repo(tmp_path), ["bin/check-plan"])
    assert out["degraded"] is True
    assert prompts == []


# ---------------------------------------------------------------- refire on the same PR

_OWN_DIFF = ("diff --git a/ibl5/x.php b/ibl5/x.php\n--- a/ibl5/x.php\n+++ b/ibl5/x.php\n"
             "@@ -1,2 +1,2 @@\n <?php\n-echo 1;\n+echo 2;\n")


def _run_twice(monkeypatch, tmp_path, replies=(NITS_REPLY, NITS_REPLY),
               trees=("a" * 40, "a" * 40), plan_found=True, before_second=None):
    """Two runs of one slug and PR on one state dir. Returns (results, seat calls per run)."""
    from harness.adapters.probe import FixtureProbe

    _dm_log(monkeypatch, tmp_path)
    fx = _armable_fixture()
    _live_stubs(monkeypatch, tmp_path, fx)
    monkeypatch.setattr(runner.ciwatch, "start_background_watch", lambda *a, **k: None)
    plan_file = tmp_path / "plan.md"
    plan_file.write_text(fx["plan_content"])
    real_locate = runner.locate_plan

    def locate(*a, **k):
        plan = real_locate(*a, **k)
        plan.found = plan_found
        plan.path = str(plan_file) if plan_found else None
        return plan

    monkeypatch.setattr(runner, "locate_plan", locate)
    results, calls = [], []
    for i in range(2):
        if i == 1 and before_second is not None:
            before_second()

        class _Git(_LiveShapedGit):
            tree = trees[i]

            def head_tree(self):
                return self.tree

            def own_change_diff(self, base="origin/master"):
                return _OWN_DIFF

        monkeypatch.setattr(runner, "ReplayGit", _Git)
        llm = FixtureLlm(UsageLedger(), dict(CANNED, **{"slim-review": replies[i]}))
        run_fx = json.loads(json.dumps(fx))
        results.append(runner.run(run_fx, str(tmp_path / f"out{i + 1}"), llm, mode="replay",
                                  headless=True, live=True, probe=FixtureProbe(run_fx),
                                  state_dir=str(tmp_path / "state")))
        calls.append(sum(1 for stage, _argv in llm.tooled_argvs if stage == slim_review.STAGE))
    return results, calls


def test_refire_on_changed_tree_runs_seat_again(monkeypatch, tmp_path):
    results, calls = _run_twice(monkeypatch, tmp_path, trees=("a" * 40, "b" * 40))
    assert calls == [1, 1]
    # The tree is the only anchor that moved, so the tree alone decided it.
    first, second = (r.slim_review["anchors"] for r in results)
    assert all(first.values()) and all(second.values()), (first, second)
    assert {k for k in first if first[k] != second[k]} == {"reviewed_tree"}


def test_refire_on_held_record_runs_seat_again(monkeypatch, tmp_path):
    results, calls = _run_twice(monkeypatch, tmp_path, replies=(IMPORTANT_REPLY,) * 2)
    assert calls == [1, 1]
    assert results[0].slim_review["anchors"] == results[1].slim_review["anchors"]
    assert all(results[0].slim_review["anchors"].values())


def test_plan_blind_refire_runs_seat_again(monkeypatch, tmp_path):
    results, calls = _run_twice(monkeypatch, tmp_path, plan_found=False)
    assert calls == [1, 1]
    anchors = results[1].slim_review["anchors"]
    assert results[0].slim_review["anchors"] == anchors
    assert [k for k, v in anchors.items() if not v] == ["plan_hash"]


def _stored_review(tmp_path):
    (path,) = (tmp_path / "state").glob("inline-phase6-test.json")
    return json.loads(path.read_text())["slim_review"]


def test_refire_with_identical_inputs_reuses_clean_review(monkeypatch, tmp_path):
    marked = []
    monkeypatch.setattr(runner, "_write_slim_done_marker",
                        lambda pr, rec, log: marked.append(json.loads(json.dumps(rec))))
    results, calls = _run_twice(monkeypatch, tmp_path)
    assert calls == [1, 0]
    first, second = (json.loads(json.dumps(r.slim_review)) for r in results)
    assert second.pop("reused_from") == str(tmp_path / "out1")
    assert second == first
    assert slim_review.hold_line(second) == "<!-- slim-review: v1 important=0 degraded=0 -->"
    assert [m.get("reused_from") for m in marked] == [None, str(tmp_path / "out1")]
    assert marked[0] == first
    # The sticky and the arm site read the reused record the way they read a fresh one.
    assert results[0].terminal == results[1].terminal == TerminalState.SHIPPED_ARMED
    stickies = [a for a in _actions(str(tmp_path / "out2")) if a["action"] == "pr_sticky_verdict"]
    assert slim_review.hold_line(second) in stickies[-1]["body"]


def test_reused_review_still_gets_this_runs_jsb_hold(monkeypatch, tmp_path):
    def hold_from_now_on():
        monkeypatch.setattr(runner.jsb_proof, "apply_hold", lambda rec, _res: {
            **rec, "verdict": "NOT READY", "important": [*rec["important"], "jsb hold"]})

    results, calls = _run_twice(monkeypatch, tmp_path, before_second=hold_from_now_on)
    assert calls == [1, 0]
    assert results[1].slim_review["important"] == ["jsb hold"]
    assert results[1].terminal == TerminalState.SHIPPED_HELD
    assert _stored_review(tmp_path)["record"]["important"] == []


def test_held_review_clears_stored_entry(monkeypatch, tmp_path):
    stored = []
    _results, calls = _run_twice(monkeypatch, tmp_path, replies=(NITS_REPLY, IMPORTANT_REPLY),
                                 trees=("a" * 40, "b" * 40),
                                 before_second=lambda: stored.append(_stored_review(tmp_path)))
    assert calls == [1, 1]
    assert stored[0]["record"]["verdict"] == "READY"
    assert _stored_review(tmp_path) is None
