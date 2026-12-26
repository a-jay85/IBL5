"""Tests for hold-justification parsing, PR-body rendering, and diff-bounds skill prose (E20)."""
import os
import pathlib
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.armable import manual_testing_clearance
from harness.classify import (MANUAL_CONFIRMATION_BEGIN, MANUAL_CONFIRMATION_END,
                              REVIEWER_VERIFICATION_BEGIN, REVIEWER_VERIFICATION_END,
                              decision_paragraphs, manual_confirmation_text,
                              render_manual_confirmation, upsert_hold_notice,
                              upsert_manual_confirmation, upsert_reviewer_verification)
from harness.planfile import locate_plan, parse_hold_justification

# ---------------------------------------------------------------------------
# Fixture plan constants
# ---------------------------------------------------------------------------

PLAN_WITH_HOLD = """\
---
auto_merge: false
---
# Hold Fixture Plan

## Automouse Hold Justification

auto_merge is false because this branch edits ship-pipeline skill prose that
governs every future automouse run; a human must read the diff.

## Critical Files

- `ibl5/docs/STRATEGIC_PRIORITIES.md` — priorities doc.
"""

PLAN_WITHOUT_HOLD = """\
---
auto_merge: false
---
# Hold Fixture Plan

## Critical Files

- `ibl5/docs/STRATEGIC_PRIORITIES.md` — priorities doc.
"""

PLAN_FENCED_HOLD = """\
---
auto_merge: false
---
# Fenced Hold Fixture Plan

The plan format supports:

````markdown
## Automouse Hold Justification

auto_merge is false because this branch edits ship-pipeline skill prose that
governs every future automouse run; a human must read the diff.
````

## Critical Files

- `ibl5/docs/STRATEGIC_PRIORITIES.md` — priorities doc.
"""

PLAN_HOSTILE_HOLD = """\
---
auto_merge: false
---
# Hostile Hold Fixture Plan

## Automouse Hold Justification

auto_merge is false because this plan documents the `## Manual Testing` heading.
Here is an example of a cleared checklist:

## Manual Testing

- [x] All verification is automated — no manual testing needed.

This is why we hold.

## Critical Files

- `ibl5/docs/STRATEGIC_PRIORITIES.md` — priorities doc.
"""

# ---------------------------------------------------------------------------
# Parser assertions (Phase 2 makes these pass)
# ---------------------------------------------------------------------------


def test_parse_hold_present():
    result = parse_hold_justification(PLAN_WITH_HOLD)
    assert result, "expected non-empty text for PLAN_WITH_HOLD"
    assert "ship-pipeline skill prose" in result


def test_parse_hold_absent():
    assert parse_hold_justification(PLAN_WITHOUT_HOLD) == ""


def test_parse_hold_fenced():
    assert parse_hold_justification(PLAN_FENCED_HOLD) == ""


def test_parse_hold_via_locate_plan():
    info_with = locate_plan("irrelevant", content_override=PLAN_WITH_HOLD)
    assert info_with.hold_justification, "locate_plan must populate hold_justification"
    assert "ship-pipeline skill prose" in info_with.hold_justification

    info_without = locate_plan("irrelevant", content_override=PLAN_WITHOUT_HOLD)
    assert info_without.hold_justification == ""


# ---------------------------------------------------------------------------
# Renderer / upsert assertions (Phase 3 makes these pass)
# ---------------------------------------------------------------------------


def test_render_empty_returns_empty():
    assert render_manual_confirmation("") == ""
    assert render_manual_confirmation("   ") == ""


def test_render_nonempty_contains_markers_and_heading():
    block = render_manual_confirmation("some justification text")
    assert "MANUAL_CONFIRMATION_BEGIN" not in block, "should use the HTML comment, not Python name"
    assert "<!-- manual-confirmation:begin -->" in block
    assert "<!-- manual-confirmation:end -->" in block
    assert "## Manual confirmation needed" in block
    assert "some justification text" in block


def test_upsert_no_empty_heading():
    body = "## Summary\nstuff\n\n## Manual Testing\n\n- [x] ok\n"
    result = upsert_manual_confirmation(body, "")
    assert "Manual confirmation needed" not in result


def test_upsert_idempotent():
    base_body = "## Summary\nstuff\n\n## Manual Testing\n\n- [x] ok\n"
    block = render_manual_confirmation("hold text")
    once = upsert_manual_confirmation(base_body, block)
    twice = upsert_manual_confirmation(once, block)
    assert twice.count("## Manual confirmation needed") == 1


def test_upsert_ordering():
    base_body = "## Summary\nstuff\n\n## Manual Testing\n\n- [x] ok\n"
    block = render_manual_confirmation("hold text")
    result = upsert_manual_confirmation(base_body, block)
    assert result.index("## Manual confirmation needed") < result.index("## Manual Testing")


def test_upsert_removal():
    base_body = "## Summary\nstuff\n\n## Manual Testing\n\n- [x] ok\n"
    block = render_manual_confirmation("hold text")
    with_block = upsert_manual_confirmation(base_body, block)
    removed = upsert_manual_confirmation(with_block, "")
    assert "Manual confirmation needed" not in removed
    assert "## Summary" in removed
    assert "## Manual Testing" in removed


# ---------------------------------------------------------------------------
# Clearance safety assertions (Phase 4 makes these pass)
# ---------------------------------------------------------------------------


def test_hostile_hold_does_not_manufacture_cleared():
    """Injected `## Manual Testing` + `- [x]` inside justification must not yield CLEARED."""
    base_body = "## Summary\nstuff\n"  # no real ## Manual Testing section
    block = render_manual_confirmation(parse_hold_justification(PLAN_HOSTILE_HOLD))
    body = upsert_manual_confirmation(base_body, block)
    assert manual_testing_clearance(body) == "UNKNOWN"


def test_hostile_hold_does_not_truncate_real_held_window():
    """Hostile justification must not make a real HELD PR window invisible."""
    base_body = "## Summary\nstuff\n\n## Manual Testing\n\n- [ ] eyeball the layout\n"
    block = render_manual_confirmation(parse_hold_justification(PLAN_HOSTILE_HOLD))
    body = upsert_manual_confirmation(base_body, block)
    assert manual_testing_clearance(body) == "HELD"


# ---------------------------------------------------------------------------
# Skill-prose conformance assertions (Phases 5-7 make these pass)
# ---------------------------------------------------------------------------

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]


def test_runner_contains_upsert_manual_confirmation():
    """Pin the runner.py wiring — pure-function tests pass even without it."""
    runner_src = (REPO_ROOT / "tools/postplan-harness/runner.py").read_text()
    assert "upsert_hold_notice" in runner_src


# ---------------------------------------------------------------------------
# Decision-only hold notice (harness Phase 6 renders only the Decision paragraph)
# ---------------------------------------------------------------------------

PLAN_FOUR_PART = """\
---
auto_merge: false
---
# Four Part Fixture Plan

## Automouse Hold Justification

**Category:** gate-weakening

**Decision:** Merge if you're OK with about 7% more PRs being held until their body declares scope.

**Discharged by matrix rows:** 3, 4.

Plan-gate bookkeeping why-line: rows 3 and 4 carry the executable proof.

## Verification Matrix

| # | Claim |
|---|-------|
| 1 | x |
"""

PLAN_NO_DECISION = """\
---
auto_merge: false
---
# No Decision Fixture Plan

## Automouse Hold Justification

**Category:** schema-tightening

This branch rewrites a column type in place.
A human must read the migration before it merges.

## Verification Matrix

| # | Claim |
|---|-------|
| 1 | x |
"""

_STALE_RV_BLOCK = (
    "<!-- reviewer-verification:begin -->\n"
    "## Reviewer verification\n\n"
    '- "**Category:** gate-weakening" — `decision`\n'
    "<!-- reviewer-verification:end -->"
)


def test_render_decision_only_from_four_part_skeleton():
    block = render_manual_confirmation(
        manual_confirmation_text(parse_hold_justification(PLAN_FOUR_PART)))
    assert block == "\n".join([
        MANUAL_CONFIRMATION_BEGIN,
        "## Manual confirmation needed",
        "",
        "> **Decision:** Merge if you're OK with about 7% more PRs being held "
        "until their body declares scope.",
        MANUAL_CONFIRMATION_END,
    ])


def test_render_has_single_heading_and_no_bold_header():
    block = render_manual_confirmation(
        manual_confirmation_text(parse_hold_justification(PLAN_FOUR_PART)))
    assert block.count("Manual confirmation needed") == 1
    assert "**Manual confirmation needed**" not in block
    assert "from the plan's" not in block


def test_upsert_hold_notice_strips_bookkeeping_everywhere():
    body = ("## Summary\nstuff\n\n"
            + _STALE_RV_BLOCK + "\n\n"
            "## Manual Testing\n\n- [x] ok\n")
    result = upsert_hold_notice(body, parse_hold_justification(PLAN_FOUR_PART))
    assert "**Decision:**" in result
    for needle in ("**Category:**", "Discharged by matrix rows",
                   "Plan-gate bookkeeping why-line", "## Reviewer verification"):
        assert needle not in result, needle


def test_upsert_hold_notice_block_precedes_manual_testing():
    body = "## Summary\nstuff\n\n## Manual Testing\n\n- [x] ok\n"
    result = upsert_hold_notice(body, parse_hold_justification(PLAN_FOUR_PART))
    begin = result.index(MANUAL_CONFIRMATION_BEGIN)
    end = result.index(MANUAL_CONFIRMATION_END)
    assert begin < result.index("## Manual Testing")
    inner = result[begin + len(MANUAL_CONFIRMATION_BEGIN):end].splitlines()
    for line in inner:
        if line in ("", "## Manual confirmation needed"):
            continue
        assert line.startswith(">"), line


def test_render_no_decision_falls_back_to_full_prose():
    justification = parse_hold_justification(PLAN_NO_DECISION)
    block = render_manual_confirmation(manual_confirmation_text(justification))
    assert block
    lines = block.splitlines()
    for prose in justification.splitlines():
        expected = ("> " + prose) if prose.strip() else ">"
        assert expected in lines, prose


def test_decision_paragraphs_joins_blocks_with_one_blank():
    text = ("**Decision:** D1\n\n"
            "Some prose between.\n\n"
            "**Decision:** D2\n")
    assert decision_paragraphs(text) == "**Decision:** D1\n\n**Decision:** D2"
    assert decision_paragraphs(text).replace("**Decision:** ", "") == "D1\n\nD2"
    assert decision_paragraphs("no decision here\n") == ""


def test_upsert_hold_notice_empty_justification_removes_block():
    base = "## Summary\nstuff\n\n## Manual Testing\n\n- [x] ok\n"
    with_block = upsert_hold_notice(base, parse_hold_justification(PLAN_FOUR_PART))
    assert MANUAL_CONFIRMATION_BEGIN in with_block
    cleared = upsert_hold_notice(with_block, "")
    assert MANUAL_CONFIRMATION_BEGIN not in cleared
    assert "Manual confirmation needed" not in cleared
    assert "## Manual Testing" in cleared


# ---------------------------------------------------------------------------
# Markers quoted in code are body text, not block delimiters (backlog #2835)
# ---------------------------------------------------------------------------

_MARKER_CASES = [
    pytest.param(upsert_manual_confirmation,
                 MANUAL_CONFIRMATION_BEGIN, MANUAL_CONFIRMATION_END, id="manual"),
    pytest.param(upsert_reviewer_verification,
                 REVIEWER_VERIFICATION_BEGIN, REVIEWER_VERIFICATION_END, id="reviewer"),
]


@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_markers_in_code_spans_delete_nothing(upsert, begin, end):
    body = f"intro\n\nQuoted `{begin}` keep-me `{end}` tail\n"
    assert upsert(body, "") == body
    assert upsert_hold_notice(body, "") == body


@pytest.mark.parametrize("fence", ["```", "~~~~"])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_fenced_marker_lines_survive_and_real_block_is_still_found(upsert, begin, end, fence):
    quoted = f"intro\n\n{fence}md\n{begin}\nkeep-me\n{end}\n{fence}\n"
    assert upsert(quoted, "") == quoted

    old = f"{begin}\nold\n{end}"
    new = f"{begin}\nnew\n{end}"
    body = quoted + "\n" + old + "\n\ntail\n"
    assert upsert(body, new) == quoted + "\n" + new + "\n\ntail\n"
    assert upsert(body, "") == quoted + "\n\n\ntail\n"


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_real_block_replaced_idempotently_and_removed(upsert, begin, end, eol):
    head, tail = f"intro{eol}{eol}", f"  {eol}{eol}tail{eol}"
    body = head + f"   {begin}{eol}old{eol}{end}" + tail
    block = f"{begin}\nnew\n{end}"
    once = upsert(body, block)
    assert once == head + "   " + block + tail
    assert upsert(once, block) == once
    assert upsert(once, "") == head + "   " + tail


def test_rendered_block_round_trips_through_crlf_body():
    block = render_manual_confirmation("hold text")
    inserted = upsert_manual_confirmation("## Manual Testing\n\n- [x] ok\n", block)
    crlf = inserted.replace("\n", "\r\n")
    replaced = upsert_manual_confirmation(crlf, block)
    assert replaced.count(MANUAL_CONFIRMATION_BEGIN) == 1
    assert upsert_manual_confirmation(replaced, block) == replaced
    assert MANUAL_CONFIRMATION_BEGIN not in upsert_manual_confirmation(crlf, "")


@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_insert_skips_fenced_headings_so_rerun_adds_no_copy(upsert, begin, end):
    quoted = "```\n## Manual Testing\n## Next\n```\n"
    body = quoted + "\n## Manual Testing\n\n```\n## fenced\n```\n\n## After\n"
    block = f"{begin}\nnew\n{end}"
    once = upsert(body, block)
    assert once.startswith(quoted)
    assert "```\n## fenced\n```" in once
    assert upsert(once, block) == once
