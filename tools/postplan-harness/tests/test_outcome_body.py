"""The plan's outcome line rides into the PR body as a protected span (ADR-0336)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import body_edits, classify
from harness.planfile import parse_outcome_line

PLAN = """# Plan

```markdown
## Outcome

**Outcome:** a fenced example that must not count
```

## Outcome

**Outcome:** A GM opens the trade page and sees the new cap figure for their team.

## Phase 1: x
"""


def test_parse_outcome_line_from_plan():
    assert parse_outcome_line(PLAN) == (
        "A GM opens the trade page and sees the new cap figure for their team.")
    assert parse_outcome_line("# Plan\n\n## Phase 1\n") is None
    fenced_only = "```\n## Outcome\n\n**Outcome:** fenced\n```\n"
    assert parse_outcome_line(fenced_only) is None


def test_upsert_outcome_line_idempotent():
    body = "## Summary\n\nDoes a thing.\n\n## Manual Testing\n\nNo manual testing needed.\n"
    once = classify.upsert_outcome_line(body, "A GM sees X.")
    assert once.count(classify.OUTCOME_LINE_BEGIN) == 1
    assert "**Outcome to prove:** A GM sees X." in once
    assert once.index(classify.OUTCOME_LINE_BEGIN) < once.index("## Manual Testing")
    assert classify.upsert_outcome_line(once, "A GM sees X.") == once
    changed = classify.upsert_outcome_line(once, "A GM sees Y.")
    assert changed.count(classify.OUTCOME_LINE_BEGIN) == 1
    assert "A GM sees Y." in changed and "A GM sees X." not in changed
    # None adds nothing and removes nothing.
    assert classify.upsert_outcome_line(body, None) == body
    assert classify.upsert_outcome_line(once, None) == once


def test_outcome_span_protected():
    body = classify.upsert_outcome_line("## Summary\n\nDoes a thing.\n", "A GM sees X.")
    spans = body_edits.protected_spans(body)
    assert spans is not None
    line_at = body.index("**Outcome to prove:**")
    assert any(s <= line_at < e for s, e in spans)
