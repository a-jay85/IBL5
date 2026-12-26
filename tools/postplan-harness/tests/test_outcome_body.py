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


DIGEST = classify.render_merge_digest(["**Does:** a thing", "**Risk:** low"])
SUMMARY = "## Summary\n\nDoes a thing.\n\n## Manual Testing\n\nNo manual testing needed.\n"


def _both_survive(body):
    assert body.count(classify.OUTCOME_LINE_BEGIN) == 1
    assert "**Outcome to prove:** A GM sees X." in body
    assert body.count(classify.MERGE_DIGEST_BEGIN) == 1 and "**Risk:** low" in body
    d0, d1 = body.index(classify.MERGE_DIGEST_BEGIN), body.index(classify.MERGE_DIGEST_END)
    assert not d0 < body.index(classify.OUTCOME_LINE_BEGIN) < d1


def test_outcome_line_then_digest_both_survive():
    body = classify.upsert_outcome_line(SUMMARY, "A GM sees X.")
    body = classify.upsert_merge_digest(body, DIGEST)
    _both_survive(body)
    _both_survive(classify.upsert_merge_digest(
        classify.upsert_outcome_line(body, "A GM sees X."), DIGEST))


def test_digest_then_outcome_line_both_survive():
    # A PR that got its digest before its first outcome run: the span must land after
    # the digest block, or the next digest upsert erases it.
    body = classify.upsert_merge_digest(SUMMARY, DIGEST)
    body = classify.upsert_outcome_line(body, "A GM sees X.")
    _both_survive(body)
    _both_survive(classify.upsert_merge_digest(body, DIGEST))
    only_digest = classify.upsert_outcome_line(DIGEST + "\n", "A GM sees X.")
    _both_survive(classify.upsert_merge_digest(only_digest, DIGEST))


def test_ci_fix_body_proposal_cannot_touch_the_outcome_line():
    from harness import cifix_ship
    cur = classify.upsert_outcome_line(SUMMARY, "A GM sees X.")
    weaker = cur.replace("A GM sees X.", "The page loads.")
    dropped = classify.upsert_outcome_line(SUMMARY, None)
    added = classify.upsert_outcome_line(SUMMARY, "A GM sees X.")
    assert cifix_ship.judge_proposal(cur, weaker).reason == "outcome line change"
    assert cifix_ship.judge_proposal(cur, dropped).action == "refuse"
    assert cifix_ship.judge_proposal(SUMMARY, added).action == "refuse"
    benign = cur.replace("Does a thing.", "Does a clearer thing.")
    assert cifix_ship.judge_proposal(cur, benign).action == "apply"


GLUED = "see https://example.test/dir/`code`"
UNGLUED = "see https://example.test/dir/ `code`"


def test_outcome_and_proof_rows_unglue_urls_but_jsb_row_is_as_written():
    jsb = f"**jsb-native commit:** pending {GLUED}"
    once = classify.upsert_outcome_line("Intro.", GLUED, proof=GLUED, jsb_commit=jsb)
    assert f"**Outcome to prove:** {UNGLUED}\n" in once
    assert f"**Proof:** {UNGLUED}\n" in once
    assert f"{jsb}\n" in once
    assert classify.upsert_outcome_line(once, GLUED, proof=GLUED, jsb_commit=jsb) == once


def test_hold_notice_unglues_urls():
    just = "**Decision:** " + GLUED
    once = classify.upsert_hold_notice("Intro.", just)
    assert "> **Decision:** " + UNGLUED in once
    assert classify.upsert_hold_notice(once, just) == once


def test_hold_notice_stray_backtick_does_not_reach_the_next_paragraph():
    just = f"**Decision:** a stray ` here\n\n**Decision:** {GLUED}"
    assert "> **Decision:** " + UNGLUED in classify.upsert_hold_notice("Intro.", just)
