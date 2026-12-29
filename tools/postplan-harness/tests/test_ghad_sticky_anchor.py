"""A verdict sticky is a comment whose last line is the marker (backlog#2249).

A comment that quotes the marker inline, in a blockquote, or on its first line must
never count, or a quoted copy could arm a PR or block carry-forward.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adapters.ghad import PR_STICKY_MARKER, LiveGh, _is_verdict_sticky

REAL = f"**Reviewed tree:** {'a' * 40}\nREVIEW-COVERAGE: CURRENT\nREADY\n{PR_STICKY_MARKER}"


def test_last_line_marker_is_sticky():
    assert _is_verdict_sticky(REAL)
    assert _is_verdict_sticky(REAL + "\n\n")
    assert _is_verdict_sticky(PR_STICKY_MARKER)


def test_inline_quote_is_not_sticky():
    assert not _is_verdict_sticky(f"The bot writes `{PR_STICKY_MARKER}` at the end.")
    assert not _is_verdict_sticky(f"see {PR_STICKY_MARKER}")


def test_blockquote_line_is_not_sticky():
    assert not _is_verdict_sticky(f"> READY\n> {PR_STICKY_MARKER}\n\nquoted above")
    assert not _is_verdict_sticky(f"> READY\n> {PR_STICKY_MARKER}")


def test_first_line_only_is_not_sticky():
    assert not _is_verdict_sticky(f"{PR_STICKY_MARKER}\nREADY\nmore text")


def test_crlf_tail_is_sticky():
    assert _is_verdict_sticky(REAL.replace("\n", "\r\n") + "\r\n")


def test_none_body_is_not_sticky():
    assert not _is_verdict_sticky(None)
    assert not _is_verdict_sticky("")


def test_arm_body_ignores_quoted_copy(tmp_path):
    quoted = f"> READY\n> {PR_STICKY_MARKER}\n\nquoted above"
    payload = json.dumps({"comments": [
        {"body": quoted, "viewerDidAuthor": True, "authorAssociation": "OWNER"},
        {"body": REAL, "viewerDidAuthor": True, "authorAssociation": "OWNER"},
        {"body": f"note: `{PR_STICKY_MARKER}`", "viewerDidAuthor": True, "authorAssociation": "OWNER"},
    ]})
    gh = LiveGh(str(tmp_path / "out"), str(tmp_path), "my-branch")
    gh._gh = lambda *a, **k: payload
    assert gh.pr_arm_sticky_body(1) == REAL
    assert gh.pr_sticky_body(1) == REAL


# The footer the local gh shim appends to a comment body (backlog#2699).
FOOT = "\n\n<!-- claude-attribution --><sub>Written by Claude Code</sub>"


def test_stamped_sticky_is_sticky():
    assert _is_verdict_sticky(REAL + FOOT)
    assert _is_verdict_sticky(REAL + FOOT + "\n")
    assert _is_verdict_sticky((REAL + FOOT).replace("\n", "\r\n"))


def test_footer_does_not_loosen_the_anchor():
    assert not _is_verdict_sticky(f"> READY\n> {PR_STICKY_MARKER}{FOOT}")
    assert not _is_verdict_sticky(f"see `{PR_STICKY_MARKER}`{FOOT}")
    assert not _is_verdict_sticky(REAL + FOOT + "\nmore prose")
    assert not _is_verdict_sticky(REAL + FOOT + FOOT)
    assert not _is_verdict_sticky(FOOT)


def test_sticky_bodies_come_back_without_the_footer(tmp_path):
    payload = json.dumps({"comments": [
        {"body": REAL + FOOT, "viewerDidAuthor": True, "authorAssociation": "OWNER"},
        {"body": REAL + FOOT, "viewerDidAuthor": False, "authorAssociation": "NONE"},
    ]})
    gh = LiveGh(str(tmp_path / "out"), str(tmp_path), "my-branch")
    gh._gh = lambda *a, **k: payload
    assert gh.pr_arm_sticky_body(1) == REAL
    assert gh.pr_sticky_body(1) == REAL
