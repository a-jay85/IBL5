"""A plan's old merge keys never change what post-plan's arming step does.

Every pin is driven from plan file text, so the same test body runs before and after the
`auto_merge` / `hold_trigger` readers left the harness. The runner setup mirrors
test_runner_held_disarm.py. The recorded list holds the arm, disarm and commit-status calls
the fake GitHub adapter got.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import runner
from harness import classify, holdrepeat
from harness.adapters.llm import FixtureLlm
from harness.state import UsageLedger

pytestmark = pytest.mark.usefixtures("stub_ambient_git_show")

SLUG = "plan-flag-parity-synthetic"

CANNED = {
    "pr-copy": {"type": "chore", "title": "chore: replay", "commit_subject": "chore: replay commit",
                "summary_md": "## Summary\n- x\n"},
    "review-agent-a": [], "review-agent-b": [], "review-agent-d": [],
    "security-audit": [],
    "manual-classify": [],
}

HELD_SLIM_REPLY = ("VERDICT: NOT READY\nIMPORTANT:\n- `ibl5/a.php:3` SQL built by concat\n"
                   "NITS: none\n")

BODY = "# Synthetic plan\n\nBody with no matrix.\n"
OLD_SECTION = ("\n## Automouse Hold Justification\n\n**Decision:** Should the owner merge this?\n"
               "**Why held:** the synthetic change weakens a gate on purpose.\n")

PLANS = {
    "no-key": BODY,
    "true": "---\nauto_merge: true\n---\n" + BODY,
    "false-with-trigger": ("---\nauto_merge: false\nhold_trigger: gate-weakening\n---\n"
                           + BODY + OLD_SECTION),
    "docs-only-ready": "---\nauto_merge: docs-only-ready\n---\n" + BODY,
}

ARM_ACTIONS = ("pr_merge_auto", "pr_disable_auto_merge")


def _fixture(plan):
    return {
        "slug": SLUG,
        "diff": "diff --git a/ibl5/classes/Trade/TradeService.php b/ibl5/classes/Trade/TradeService.php\n+<?php echo 1;\n",
        "pr_number": 4242,
        "pr_meta": {"number": 4242, "title": "fix: synthetic",
                    "body": "## Manual Testing\n\nNo manual testing needed\n\n**Merge danger:** Door: two-way · Blast radius: localized · Why: mechanical: no one-way trigger in the realized diff\n",
                    "headRefOid": "deadbeef"},
        "labels": [],
        "final_state": "OPEN",
        "checks_outcome": {"exit": 0, "failed": []},
        "verify": {"phpunit": "OK (1 test)", "phpstan": "[OK] No errors"},
        "plan_content": plan,
    }


@pytest.fixture(autouse=True)
def _const_fingerprint(monkeypatch):
    monkeypatch.setattr(holdrepeat, "fingerprint", lambda *a, **k: "fp-const")


def _arm_calls(out):
    p = os.path.join(out, "actions.jsonl")
    if not os.path.exists(p):
        return []
    calls = []
    with open(p) as fh:
        for line in fh:
            if not line.strip():
                continue
            a = json.loads(line)
            name = a["action"]
            if name in ARM_ACTIONS or "status" in name:
                calls.append(name)
    return calls


def _run(tmp_path, name, plan_text, slim_reply=None):
    out = str(tmp_path / name / "out")
    canned = dict(CANNED)
    if slim_reply is not None:
        canned["slim-review"] = slim_reply
    llm = FixtureLlm(UsageLedger(), canned)
    runner.run(_fixture(plan_text), out, llm, mode="replay", live=False)
    return _arm_calls(out)


def test_arming_calls_match_with_and_without_old_flag(tmp_path):
    lists = {name: _run(tmp_path, name, text) for name, text in PLANS.items()}
    first = lists["no-key"]
    for name, calls in lists.items():
        assert calls == first, (name, calls, first)
    assert first.count("pr_merge_auto") >= 1, first


def test_slim_hold_beats_every_flag_value(tmp_path):
    lists = {name: _run(tmp_path, name, text, HELD_SLIM_REPLY) for name, text in PLANS.items()}
    first = lists["no-key"]
    for name, calls in lists.items():
        assert calls == first, (name, calls, first)
    assert "pr_merge_auto" not in first, first


def test_rerun_removes_blocks_left_by_older_runs_from_the_body(tmp_path):
    question = classify.render_manual_confirmation("Merge if you accept the old plan flag.")
    verification = (classify.REVIEWER_VERIFICATION_BEGIN + "\nold reviewer notes\n"
                    + classify.REVIEWER_VERIFICATION_END)
    fx = _fixture(BODY)
    fx["pr_meta"]["body"] = "\n\n".join([question, verification, fx["pr_meta"]["body"]])
    out = str(tmp_path / "out")
    runner.run(fx, out, FixtureLlm(UsageLedger(), dict(CANNED)), mode="replay", live=False)
    with open(os.path.join(out, "actions.jsonl")) as fh:
        edits = [line for line in fh if '"pr_edit_body"' in line]
    assert edits, "no PR body edit was recorded"
    assert "Merge if you accept the old plan flag." not in edits[-1]
    assert "Manual confirmation needed" not in edits[-1]
    assert "old reviewer notes" not in edits[-1]
    assert "Manual Testing" in edits[-1]
