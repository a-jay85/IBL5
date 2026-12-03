"""Post-plan's carry of a pre-fire review record (runner review arm).

Drives the replay runner like tests/test_review_cache_hit.py: a monkeypatched
`_review_cache_context` pins the key, and the pre-fire record sits in the run's
state dir, which is where `_state_dir` points a replay run.
"""
import dataclasses
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import armable, prefire_review, review_depth, reviewcache
from harness.adapters.ghad import RecordingGh
from harness.adapters.llm import FixtureLlm
from harness.classify import classify, files_from_diff
from harness.review import ReviewPhase
from harness.state import Finding, HarnessError, TerminalState, UsageLedger
from test_review_cache_hit import (ALPHA, BETA, CANNED_FINDINGS, DIFF, FILES, FIXTURE, KEY,
                                   REVIEW_PURPOSES, SLUG, _drive, _no_review_canned, _purposes,
                                   _review_posts, _seed_from)
from test_runner_replay import _actions

pytestmark = pytest.mark.usefixtures("stub_ambient_git_show")

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures",
                       "review_depth_cases.json")) as _fh:
    _BODIES = {row["id"]: row["body"] for row in json.load(_fh)}

STANDARD_BODY = "## Manual Testing\n\nNo manual testing needed\n\n" + _BODIES["two-way-localized"]
CLS = classify(files_from_diff(DIFF), DIFF)
DEEP_GATES = ReviewPhase(None, None, depth=review_depth.DEEP).gates(CLS)
STANDARD_GATES = ReviewPhase(None, None, depth=review_depth.STANDARD).gates(CLS)
PREFIRE_RUN = "prefire-20261202T000000Z"


@pytest.fixture(autouse=True)
def _standard_from_body(monkeypatch, tmp_path):
    """Depth comes from the live PR body alone (Phase 2's replay copy carries no Merge
    danger line), and the verifier gets a worktree so canned replies drive 4D."""
    real = runner._review_phase_for
    monkeypatch.setattr(runner, "_review_phase_for",
                        lambda llm, gh, copy, meta, log, worktree=None: real(
                            llm, gh, {"summary_md": ""}, meta, log, worktree=str(tmp_path)))
    monkeypatch.setitem(FIXTURE, "pr_meta", dict(FIXTURE["pr_meta"], body=STANDARD_BODY))


def _fd(path, score, line=3):
    return dataclasses.asdict(Finding(source="code-review", agent="A", path=path, line=line,
                                      body=f"prefire bug {path}", score=score, label="important"))


def _prefire_record(findings=None, *, dispositions=None, **over):
    findings = findings if findings is not None else [_fd(ALPHA, 85), _fd(BETA, 90)]
    arm = {"run_id": PREFIRE_RUN, "gates": dict(DEEP_GATES), "findings": findings,
           "scored_findings": [{"source": f["source"], "agent": f["agent"], "path": f["path"],
                                "line": f["line"], "score": f["score"], "label": f["label"],
                                "body_head": f["body"][:160]} for f in findings],
           "degraded_agents": []}
    doc = {"schema": prefire_review.SCHEMA_VERSION, "slug": SLUG, "branch": SLUG,
           "diff_id": KEY["diff_id"], "per_file": dict(FILES), "plan_hash": KEY["plan_hash"],
           "hunks": runner._hunk_positions(DIFF),
           "review_version": KEY["review_version"], "depth": review_depth.DEEP,
           "root_cause_checked": True, "run_id": PREFIRE_RUN, "written_at": "2026-12-02T00:00:00Z",
           "run_count": 1, "review": arm, "dispositions": dispositions or []}
    doc.update(over)
    return doc


def _seed_prefire(tmp_path, name, doc):
    state = str(tmp_path / f"state-{name}")
    prefire_review.save(state, SLUG, doc)
    return state


def _record_exists(tmp_path, name):
    return os.path.exists(prefire_review.record_path(str(tmp_path / f"state-{name}"), SLUG))


def _code_review_posts(out):
    return [a for a in _actions(out) if a["action"] == "pr_review_findings"
            and a.get("title") == "Code review"]


def _audit(res):
    return "\n".join(res.audit)


def test_reviewcache_hit_skips_carry(monkeypatch, tmp_path):
    fresh, _ = _drive(monkeypatch, tmp_path, name="fresh", canned=CANNED_FINDINGS)
    assert fresh.terminal != TerminalState.FAILED, fresh.error
    record = _seed_from(fresh)
    record["review"]["gates"] = dict(STANDARD_GATES)
    _seed_prefire(tmp_path, "hit", _prefire_record())
    hit, hit_out = _drive(monkeypatch, tmp_path, name="hit", canned=CANNED_FINDINGS, record=record)
    assert hit.terminal != TerminalState.FAILED, hit.error
    assert "no LLM calls, nothing posted" in _audit(hit)
    assert _review_posts(hit_out) == []
    assert hit.prefire_carry == ""
    assert "prefire-carry" not in _audit(hit)


def test_carry_used_on_exact_match(monkeypatch, tmp_path):
    _seed_prefire(tmp_path, "carry", _prefire_record())
    res, out = _drive(monkeypatch, tmp_path, name="carry", canned=_no_review_canned())
    assert res.terminal != TerminalState.FAILED, res.error
    assert not set(REVIEW_PURPOSES) & set(_purposes(res))
    posts = _code_review_posts(out)
    assert len(posts) == 1
    assert posts[0]["head_sha"] == FIXTURE["pr_meta"]["headRefOid"]
    assert sorted((f["path"], f["line"], f["score"]) for f in posts[0]["findings"]) == \
        [(ALPHA, 3, 85), (BETA, 3, 90)]
    assert res.phase4b_reviewed_head == FIXTURE["pr_meta"]["headRefOid"]
    assert res.prefire_carry == PREFIRE_RUN
    assert f"prefire-carry: review carried from pre-fire run {PREFIRE_RUN}" in _audit(res)


def test_carry_saves_review_cache_arm(monkeypatch, tmp_path):
    state = _seed_prefire(tmp_path, "carry", _prefire_record())
    res, out = _drive(monkeypatch, tmp_path, name="carry", canned=_no_review_canned())
    assert res.terminal != TerminalState.FAILED, res.error
    cached = reviewcache.load_record(state, SLUG)
    arm = cached["review"]
    assert arm["findings"] == _prefire_record()["review"]["findings"]
    assert arm["gates"] == STANDARD_GATES
    assert arm["run_id"] == os.path.basename(out)
    # The carried tuple reports this run's gates, so the review checkpoint and log never
    # carry the record's deep-only key.
    assert f"phase4 gates={STANDARD_GATES} findings:" in _audit(res)
    assert "'depth': 'deep'" not in _audit(res)
    # Second run: the review cache answers and nothing is posted.
    monkeypatch.setattr(runner, "_review_cache_context", lambda *a, **k: (KEY, dict(FILES)))
    out2 = str(tmp_path / "out-again")
    again = runner.run(dict(FIXTURE), out2, FixtureLlm(UsageLedger(), _no_review_canned()),
                       mode="replay", headless=True, state_dir=state)
    assert again.terminal != TerminalState.FAILED, again.error
    assert "no LLM calls, nothing posted" in _audit(again)
    assert _review_posts(out2) == []


def test_carry_declined_runs_full_review(monkeypatch, tmp_path):
    _seed_prefire(tmp_path, "miss", _prefire_record(diff_id="e" * 40))
    res, _ = _drive(monkeypatch, tmp_path, name="miss", canned=CANNED_FINDINGS)
    assert res.terminal != TerminalState.FAILED, res.error
    assert "review-agent-a" in _purposes(res)
    assert "prefire-carry: declined (diff changed since pre-fire review)" in _audit(res)
    assert res.prefire_carry == ""


@pytest.mark.parametrize("hunks, reason", [
    (dict(runner._hunk_positions(DIFF), **{ALPHA: ["999,1"]}),
     f"finding line outside every pre-fire hunk: {ALPHA}:3"),
    (dict(runner._hunk_positions(DIFF), **{ALPHA: ["1,30", "40,30"]}),
     f"hunk count changed since pre-fire review: {ALPHA}"),
    (dict(runner._hunk_positions(DIFF), **{ALPHA: ["x,3"]}),
     f"hunk ranges unparseable: {ALPHA}"),
    (None, "record has no hunk positions"),
])
def test_carry_declined_when_lines_cannot_be_remapped(monkeypatch, tmp_path, hunks, reason):
    _seed_prefire(tmp_path, "moved", _prefire_record(hunks=hunks))
    res, _ = _drive(monkeypatch, tmp_path, name="moved", canned=CANNED_FINDINGS)
    assert res.terminal != TerminalState.FAILED, res.error
    assert "review-agent-a" in _purposes(res)
    assert f"prefire-carry: declined ({reason})" in _audit(res)
    assert res.prefire_carry == ""


def test_carry_remaps_finding_line_when_its_hunk_moved(monkeypatch, tmp_path):
    # Pre-fire, Alpha's hunk started at line 5; today it starts at line 1.
    hunks = dict(runner._hunk_positions(DIFF), **{ALPHA: ["5,60"]})
    _seed_prefire(tmp_path, "remap", _prefire_record([_fd(ALPHA, 85, line=7), _fd(BETA, 90)],
                                                     hunks=hunks))
    res, out = _drive(monkeypatch, tmp_path, name="remap", canned=_no_review_canned())
    assert res.terminal != TerminalState.FAILED, res.error
    assert res.prefire_carry == PREFIRE_RUN
    assert not set(REVIEW_PURPOSES) & set(_purposes(res))
    posts = _code_review_posts(out)
    assert len(posts) == 1
    assert sorted((f["path"], f["line"]) for f in posts[0]["findings"]) == [(ALPHA, 3), (BETA, 3)]
    assert f"prefire-carry: remapped {ALPHA}:7 -> 3" in _audit(res)
    assert f"prefire-carry: remapped {BETA}" not in _audit(res)


def test_carry_keeps_lines_on_unmoved_files(monkeypatch, tmp_path):
    _seed_prefire(tmp_path, "still", _prefire_record([_fd(ALPHA, 85, line=42)]))
    res, out = _drive(monkeypatch, tmp_path, name="still", canned=_no_review_canned())
    assert res.terminal != TerminalState.FAILED, res.error
    assert res.prefire_carry == PREFIRE_RUN
    assert [(f["path"], f["line"]) for f in _code_review_posts(out)[0]["findings"]] == [(ALPHA, 42)]
    assert "prefire-carry: remapped" not in _audit(res)


@pytest.mark.parametrize("old, new, line, want", [
    (["5,60"], ["1,60"], 7, (3, "")),
    (["10", "20,0"], ["12", "25,0"], 20, (25, "")),
    (["10,2"], ["12,2"], 15, (15, "finding line outside every pre-fire hunk: p:15")),
    (["10,2"], ["12,2", "30,1"], 10, (10, "hunk count changed since pre-fire review: p")),
    (["10,2"], ["10,2"], 99, (99, "")),
])
def test_remap_line_cases(old, new, line, want):
    assert runner._remap_line("p", line, {"p": old}, {"p": new}) == want


def test_carry_ignores_moved_hunks_in_files_without_findings(monkeypatch, tmp_path):
    hunks = dict(runner._hunk_positions(DIFF), **{BETA: ["999,1"]})
    _seed_prefire(tmp_path, "other", _prefire_record([_fd(ALPHA, 85)], hunks=hunks))
    res, _ = _drive(monkeypatch, tmp_path, name="other", canned=_no_review_canned())
    assert res.terminal != TerminalState.FAILED, res.error
    assert res.prefire_carry == PREFIRE_RUN


def test_hunk_positions_track_new_side_lines_only():
    def diff(header):
        return f"diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n{header}\n+y\n"
    base = runner._hunk_positions(diff("@@ -40,0 +41 @@ def f():"))
    assert base == {"x.py": ["41"]}
    assert runner._hunk_positions(diff("@@ -30,0 +41 @@ def g():")) == base
    assert runner._hunk_positions(diff("@@ -60,0 +61 @@ def f():")) != base


def test_carry_declined_on_malformed_record(monkeypatch, tmp_path):
    doc = _prefire_record()
    doc["review"]["findings"] = {"findings": doc["review"]["findings"]}
    _seed_prefire(tmp_path, "bad", doc)
    res, out = _drive(monkeypatch, tmp_path, name="bad", canned=CANNED_FINDINGS)
    assert res.terminal != TerminalState.FAILED, res.error
    assert "review-agent-a" in _purposes(res)
    assert "prefire-carry: declined (restore_review rejected the carried arm)" in _audit(res)
    assert res.prefire_carry == ""
    assert not [a for a in _actions(out) if a["action"] == "pr_comment"
                and a.get("title") == "Code review" and "No issues found." in a.get("body", "")]


def test_carry_declined_plan_blind_runner(monkeypatch, tmp_path):
    _seed_prefire(tmp_path, "blind", _prefire_record())
    blind = dict(KEY, plan_hash="")
    res, _ = _drive(monkeypatch, tmp_path, name="blind", canned=CANNED_FINDINGS, key=blind)
    assert res.terminal != TerminalState.FAILED, res.error
    assert "review-agent-a" in _purposes(res)
    assert "prefire-carry: declined (plan-blind run)" in _audit(res)
    assert not _record_exists(tmp_path, "blind")


class _FailingPostGh(RecordingGh):
    def post_review_findings(self, *a, **k):
        raise HarnessError("gh-failed", "post_review_findings refused")


def test_carry_post_failure_fails_closed(monkeypatch, tmp_path):
    _seed_prefire(tmp_path, "fail", _prefire_record())
    monkeypatch.setattr(runner, "RecordingGh", _FailingPostGh)
    res, _ = _drive(monkeypatch, tmp_path, name="fail", canned=_no_review_canned())
    assert res.terminal == TerminalState.FAILED
    assert _record_exists(tmp_path, "fail")


def test_carry_declined_disposition_still_holds(monkeypatch, tmp_path):
    disp = [{"path": BETA, "line": 3, "action": "declined", "reason": "intended"}]
    _seed_prefire(tmp_path, "disp", _prefire_record([_fd(BETA, 90)], dispositions=disp))
    res, _ = _drive(monkeypatch, tmp_path, name="disp", canned=_no_review_canned())
    assert res.terminal != TerminalState.FAILED, res.error
    assert res.prefire_carry == PREFIRE_RUN
    assert [(f.path, f.score) for f in res.findings] == [(BETA, 90)]
    assert armable.holding_findings(res.findings)
    assert any(c.number == 2 and c.blocked for c in res.arm.conditions)
    assert f"prefire-carry: implementer marked {BETA}:3 declined: intended" in _audit(res)


def test_carry_consumes_record(monkeypatch, tmp_path):
    _seed_prefire(tmp_path, "consume", _prefire_record())
    res, _ = _drive(monkeypatch, tmp_path, name="consume", canned=_no_review_canned())
    assert res.terminal != TerminalState.FAILED, res.error
    assert res.prefire_carry == PREFIRE_RUN
    assert not _record_exists(tmp_path, "consume")
