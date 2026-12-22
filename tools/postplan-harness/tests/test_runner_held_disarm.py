"""A run with an advisory hold (condition 3, unresolved MISSING items) still arms its PR.

Replay runs drive runner.run() to SHIPPED_ARMED, then read the Fake gh action log. The
sticky builder test pins the advisory-notes wording.
"""
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import runner
import sticky_shapes
from harness import holdrepeat
from harness.adapters.llm import FixtureLlm
from harness.state import TerminalState, UsageLedger

pytestmark = pytest.mark.usefixtures("stub_ambient_git_show")

SLUG = "holdrepeat-synthetic"

CANNED = {
    "pr-copy": {"type": "chore", "title": "chore: replay", "commit_subject": "chore: replay commit",
                "summary_md": "## Summary\n- x\n"},
    "review-agent-a": [], "review-agent-b": [], "review-agent-d": [],
    "security-audit": [],
    "manual-classify": [],
}

HOLD_3_PLAN = "---\nstatus: ready\n---\n# Synthetic plan\n\n## Verification Matrix\n\n| Behavior | Test type | Test |\n|---|---|---|\n| saves | PHPUnit | `ibl5/tests/Unit/MissingTest.php` |\n"
CLEAN_PLAN = "# Synthetic plan\n\nBody with no matrix and no frontmatter.\n"


def _fixture(plan=HOLD_3_PLAN, **over):
    fx = {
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
    fx.update(over)
    return fx


DISARM_LINE = "Any auto-merge already set on this PR is now turned off."  # removed wording


@pytest.fixture(autouse=True)
def _const_fingerprint(monkeypatch):
    monkeypatch.setattr(holdrepeat, "fingerprint", lambda *a, **k: "fp-const")


def _run(tmp_path, plan):
    out = str(tmp_path / "out")
    llm = FixtureLlm(UsageLedger(), dict(CANNED))
    res = runner.run(_fixture(plan), out, llm, mode="replay", live=False)
    return res, out


def _actions(out):
    p = os.path.join(out, "actions.jsonl")
    if not os.path.exists(p):
        return []
    with open(p) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _names(out):
    return [a["action"] for a in _actions(out)]


def test_held_run_still_arms_and_never_disarms(tmp_path):
    """Condition 3 (a planned test missing from the diff) is advisory now: the run arms."""
    res, out = _run(tmp_path, HOLD_3_PLAN)
    assert res.terminal == TerminalState.SHIPPED_ARMED
    names = _names(out)
    assert names.count("pr_disable_auto_merge") == 0
    assert names.count("pr_merge_auto") >= 1


def test_armed_run_does_not_disarm(tmp_path):
    res, out = _run(tmp_path, CLEAN_PLAN)
    assert res.terminal == TerminalState.SHIPPED_ARMED
    names = _names(out)
    assert names.count("pr_disable_auto_merge") == 0
    assert names.count("pr_merge_auto") >= 1


def _sticky(tmp_path, decision):
    inputs = sticky_shapes.pr3267_inputs(tmp_path, v1="READY", v2=None)
    inputs["decision"] = decision
    return sticky_shapes.render_sticky(inputs)


def test_held_sticky_says_armed_and_lists_advisory_holds(tmp_path):
    held = types.SimpleNamespace(armed=False, holds=[types.SimpleNamespace(
        number=3, name="unresolved-MISSING-items", reason="MISSING: t.php")])
    body = _sticky(tmp_path, held)
    assert "auto-merge armed" in body
    assert "Advisory review notes (these do not hold the merge):" in body
    assert "unresolved-MISSING-items" in body
    assert DISARM_LINE not in body
