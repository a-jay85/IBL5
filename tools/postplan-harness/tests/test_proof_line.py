"""The plan's Proof line rides into the PR body inside the outcome span (ADR-0351)."""
import os
import re
import sys

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS_ROOT)

from harness import cifix_ship, classify, planfile  # noqa: E402
from harness.planfile import parse_proof_line  # noqa: E402

OUTCOME = "A GM opens the trade page and sees the new cap figure for their team."
PROOF = "`tests/test_cap.py::test_cap_figure` proves the cap figure"

PLAN = f"""---
impl_model: sonnet
---

# Plan

```markdown
## Outcome

**Proof:** `a fenced example that must not count`
```

## Outcome

**Outcome:** {OUTCOME}
**Proof:** {PROOF}

## Phase 1: x
"""

SUMMARY = "## Summary\n\nDoes a thing.\n\n## Manual Testing\n\nNo manual testing needed.\n"


def test_parse_proof_line_reads_outcome_section():
    assert parse_proof_line(PLAN) == PROOF
    other_heading = "# Plan\n\n## Approach\n\n**Proof:** `bin/test-foo` case `bar`\n"
    assert parse_proof_line(other_heading) is None
    fenced_only = "# Plan\n\n## Outcome\n\n```\n**Proof:** `bin/test-foo` case `bar`\n```\n"
    assert parse_proof_line(fenced_only) is None
    after_next_section = "## Outcome\n\n**Outcome:** x\n\n## Phase 1\n\n**Proof:** `t`\n"
    assert parse_proof_line(after_next_section) is None


def test_upsert_outcome_line_carries_proof():
    once = classify.upsert_outcome_line(SUMMARY, OUTCOME, PROOF)
    begin = once.index(classify.OUTCOME_LINE_BEGIN)
    end = once.index(classify.OUTCOME_LINE_END)
    span = once[begin:end]
    assert f"**Outcome to prove:** {OUTCOME}\n**Proof:** {PROOF}\n" in span
    assert classify.upsert_outcome_line(once, OUTCOME, PROOF) == once
    alone = classify.upsert_outcome_line(SUMMARY, OUTCOME, None)
    assert "**Proof:**" not in alone
    assert f"**Outcome to prove:** {OUTCOME}\n{classify.OUTCOME_LINE_END}" in alone
    assert classify.upsert_outcome_line(SUMMARY, None, None) == SUMMARY
    # No Outcome line: the Proof line still rides, for the body-only jsb-native check.
    proof_only = classify.upsert_outcome_line(SUMMARY, None, PROOF)
    assert f"{classify.OUTCOME_LINE_BEGIN}\n**Proof:** {PROOF}\n{classify.OUTCOME_LINE_END}" in proof_only
    assert "Outcome to prove" not in proof_only


def test_runner_body_carries_proof_line():
    with open(os.path.join(HARNESS_ROOT, "runner.py"), encoding="utf-8") as fh:
        src = fh.read()
    call = re.search(r"body = upsert_outcome_line\(body,(.*?)\)\n", src, re.S)
    assert call is not None, "runner.py no longer calls upsert_outcome_line on the PR body"
    args = call.group(1)
    assert "plan.outcome_line if plan.found else None" in args
    assert "plan.proof_line if plan.found else None" in args
    plan = planfile.locate_plan("x", content_override=PLAN)
    plan.found = True
    body = classify.upsert_outcome_line(
        SUMMARY, plan.outcome_line if plan.found else None,
        plan.proof_line if plan.found else None)
    lines = body.splitlines()
    i = lines.index(f"**Outcome to prove:** {OUTCOME}")
    assert lines[i + 1] == f"**Proof:** {PROOF}"
    assert lines[i + 2] == classify.OUTCOME_LINE_END


def test_cifix_refuses_proof_line_change():
    cur = classify.upsert_outcome_line(SUMMARY, OUTCOME, PROOF)
    weaker = cur.replace(PROOF, "no automated test: the page needs a person to look")
    assert weaker != cur
    assert cifix_ship.judge_proposal(cur, weaker).reason == "outcome line change"
