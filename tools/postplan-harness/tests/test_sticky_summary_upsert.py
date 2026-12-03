"""Tests for editing the harness's repeat summary comments in place (adapters/ghad.py)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import cifix
from harness.adapters.ghad import (CI_SURVIVOR_MARKER, LiveGh, _sticky_tail,
                                   _sticky_target_id)
from harness.state import HarnessError

A = "a" * 40
B = "b" * 40
LOGIN = "bot"


def _c(cid, body, login=LOGIN):
    return {"id": cid, "user": {"login": login}, "body": body}


def _clean(sha, heading="## Code review"):
    return f"{heading}\n\nNo issues found.\n\n<!-- reviewed-head: {sha} -->"


# --- matcher ---------------------------------------------------------------

def test_target_matches_same_head_same_login():
    assert _sticky_tail(_clean(A)) == f"<!-- reviewed-head: {A} -->"
    assert _sticky_target_id([_c(7, _clean(A))], LOGIN, "Code review", _clean(A)) == "7"


def test_target_ignores_other_author():
    earlier = [_c(7, _clean(A), login="someone-else")]
    assert _sticky_target_id(earlier, LOGIN, "Code review", _clean(A)) == ""


def test_target_ignores_code_reviewer_notes_heading():
    earlier = [_c(7, _clean(A, heading="## Code reviewer notes"))]
    assert _sticky_target_id(earlier, LOGIN, "Code review", _clean(A)) == ""


def test_target_ignores_details_comment():
    shell = f"<details><summary>x</summary>\n\nbody\n</details>\n\n<!-- reviewed-head: {A} -->"
    assert _sticky_target_id([_c(7, shell)], LOGIN, "Code review", _clean(A)) == ""


def test_target_ignores_mid_body_marker():
    quoted = f"## Code review\n\nOld.\n\n<!-- reviewed-head: {A} -->\n\ntrailer text"
    assert _sticky_target_id([_c(7, quoted)], LOGIN, "Code review", _clean(A)) == ""


def test_target_ignores_unmarked_summary():
    degraded = "## Code review\n\nReview unavailable - unparseable output from: review-agent-a"
    assert _sticky_target_id([_c(7, degraded)], LOGIN, "Code review", degraded) == ""


# --- survivor marker -------------------------------------------------------

def test_survivor_comment_ends_with_marker():
    body = cifix.survivor_comment(["PHPUnit"], [], False)
    assert body.endswith("\n\n<!-- ci-fix-survivor -->")


def test_survivor_marker_copies_equal():
    assert CI_SURVIVOR_MARKER == cifix.SURVIVOR_MARKER
