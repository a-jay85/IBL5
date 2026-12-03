"""Machine-span map, find/replace applier and bypass-request detection for the notes round."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import body_edits

HARNESS_ROOT = Path(__file__).resolve().parent.parent

BLOCKS_BODY = (
    "## Summary\n\nThe file has 23 cases.\n\n"
    "<!-- plan-checks:begin -->\nQkFTRTY0QkxPQg==\n<!-- plan-checks:end -->\n\n"
    "## After merge\n\nrun the backfill\n<!-- after-merge:end -->\n\n"
    "## Manual Testing\n\n- [ ] click it\n\n"
    "## Notes\n\naaa tail\n"
)


def _edit(find: str, replace: str) -> dict:
    return {"find": find, "replace": replace}


def test_apply_edits_applies_outside_machine_blocks():
    new, reason = body_edits.apply_edits(
        BLOCKS_BODY, [_edit("23 cases", "26 cases"), _edit("tail", "end")])
    assert reason == ""
    assert new == BLOCKS_BODY.replace("23 cases", "26 cases").replace("tail", "end")


@pytest.mark.parametrize("find", ["QkFTRTY0QkxPQg", "run the backfill", "click it",
                                  "cases.\n\n<!-- plan-checks"])
def test_apply_edits_refuses_find_inside_machine_block(find):
    assert body_edits.apply_edits(BLOCKS_BODY, [_edit(find, "x")]) == (
        None, "edit-touches-machine-block")


def test_apply_edits_refuses_find_not_found():
    assert body_edits.apply_edits(BLOCKS_BODY, [_edit("no such text", "x")]) == (
        None, "find-not-found")


@pytest.mark.parametrize("body,find", [("one two one", "one"), ("xaaax", "aa")])
def test_apply_edits_refuses_ambiguous_find(body, find):
    assert body_edits.apply_edits(body, [_edit(find, "x")]) == (None, "find-ambiguous")


@pytest.mark.parametrize("body,edits,reason", [
    ("abc", [], "no-edits"),
    ("abc", [_edit("a", "b")] * (body_edits.MAX_EDITS + 1), "too-many-edits"),
    ("<!-- plan-checks:begin -->", [_edit("plan", "x")], "machine-block-unbalanced"),
    ("abc", [_edit("a" * (body_edits.MAX_FIND + 1), "x")], "find-too-long"),
    ("abcdef", [_edit("abcd", "x"), _edit("cdef", "y")], "edits-overlap"),
])
def test_apply_edits_other_refusals(body, edits, reason):
    assert body_edits.apply_edits(body, edits) == (None, reason)


@pytest.mark.parametrize("body", [
    "text\n<!-- plan-checks:end -->\n",
    "<!-- a:begin -->\ntext\n<!-- b:end -->\n",
    "text\n<!-- after-merge:end -->\n",
])
def test_protected_spans_fails_closed_on_unbalanced_pairs(body):
    assert body_edits.protected_spans(body) is None


def test_protected_spans_heading_without_end_adds_nothing():
    assert body_edits.protected_spans("## After merge\n\nold body\n") == []


def test_mask_machine_blocks_hides_every_machine_span():
    masked = body_edits.mask_machine_blocks(BLOCKS_BODY)
    assert "The file has 23 cases." in masked and "aaa tail" in masked
    for hidden in ("QkFTRTY0QkxPQg", "run the backfill", "click it", "<!--"):
        assert hidden not in masked
    assert body_edits.MASK in masked


def test_every_harness_block_marker_pair_is_recognized():
    literal = re.compile(r"<!-- ?([a-z0-9][a-z0-9-]*):(begin|start|end)\b")
    roles: dict[str, set[str]] = {}
    for path in sorted((HARNESS_ROOT / "harness").glob("*.py")) + [HARNESS_ROOT / "runner.py"]:
        for name, role in literal.findall(path.read_text()):
            roles.setdefault(name, set()).add(role)
    assert {"plan-checks", "backlog-closes", "removed-guards"} <= set(roles)
    for name, seen in sorted(roles.items()):
        openers = seen - {"end"}
        if "end" in seen:
            assert openers or name in body_edits.SPECIAL_BLOCKS, name
        for opener in openers:
            first = f"<!-- {name}:{opener} -->"
            body = f"{first}\n<!-- {name}:end -->"
            spans = body_edits.protected_spans(body)
            assert spans is not None and (0, len(body)) in spans, f"{name}:{opener}"


def test_added_comment_markers_compares_whole_bodies():
    before = "x -- adr-edit-ok: y -->"
    after, reason = body_edits.apply_edits(before, [_edit("x ", "x <!")])
    assert reason == ""
    assert body_edits.added_comment_markers(before, after) == ["<!-- adr-edit-ok: y -->"]
    assert body_edits.added_comment_markers(after, after) == []


@pytest.mark.parametrize("kind,text,expected", [
    ("pr-copy", "the no-adr line is stale", True),
    ("followup", "add <!-- no-adr: x -->", True),
    ("followup", "the PR body needs adr-edit-ok", True),
    ("followup", "add a no-adr line to the pull request description", True),
    ("followup", "Make bin/adr-check require a no-adr reason", False),
    ("followup", "add <!-- some-new-marker: x --> to the body", True),
    ("pr-copy", "no adr needed here", False),
    ("pr-copy", "bin/check-column-rename-sweep reports two hits", False),
    ("followup", "bin/adr-check accepts a too-short no-adr reason", False),
    ("followup", "the title parser mishandles <!-- inside a code span", False),
])
def test_is_bypass_request_near_misses(kind, text, expected):
    note = {"title": "Note", "kind": kind, "detail": text}
    assert body_edits.is_bypass_request(note) is expected
