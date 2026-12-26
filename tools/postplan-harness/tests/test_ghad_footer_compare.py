"""A read-back after a write ignores the attribution footer (backlog#2832).

The local gh shim appends the footer to a sent body. A compare that keeps it never
matches, so the retry after a transient error posts the comment a second time.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adapters.ghad import LiveGh

# The footer the local gh shim appends to a comment body (backlog#2699).
FOOT = "\n\n<!-- claude-attribution --><sub>Written by Claude Code</sub>"
OLD_FOOT = "\n\n<!-- claude-attribution --><sub>Written by an earlier model</sub>"

SAME = [
    pytest.param("hello" + FOOT, "hello", id="footer-on-stored"),
    pytest.param("hello" + FOOT, "hello" + FOOT, id="footer-on-both"),
    pytest.param("hello" + FOOT, "hello" + OLD_FOOT, id="shim-replaced-the-sent-footer"),
    pytest.param(("a\nb" + FOOT).replace("\n", "\r\n") + "\r\n", "a\nb", id="crlf"),
]
DIFFERENT = [
    pytest.param("goodbye" + FOOT, "hello", id="other-text"),
    pytest.param("goodbye" + FOOT, "hello" + FOOT, id="other-text-footer-on-both"),
    pytest.param("hello" + FOOT + "\n\nmore", "hello", id="text-after-footer"),
]


def _live(tmp_path, fake_gh):
    gh = LiveGh(str(tmp_path / "out"), str(tmp_path), "my-branch")
    gh._gh = fake_gh
    return gh


def _count(tmp_path, field, stored, sent):
    payload = json.dumps({field: [{"body": stored}]})
    return _live(tmp_path, lambda *a, **k: payload)._matching_count(1, field, sent)


def _patch_landed(tmp_path, stored, sent):
    gh = _live(tmp_path, lambda *a, **k: stored + "\n")
    seen = {}
    gh._gh_landed = lambda argv, *, label, landed, input_text=None: seen.update(landed=landed)
    gh._patch_comment("7", sent)
    return seen["landed"]()


@pytest.mark.parametrize("field", ["comments", "reviews"])
@pytest.mark.parametrize("stored,sent", SAME)
def test_matching_count_ignores_the_footer(tmp_path, field, stored, sent):
    assert _count(tmp_path, field, stored, sent) == 1


@pytest.mark.parametrize("stored,sent", DIFFERENT)
def test_matching_count_keeps_different_bodies_apart(tmp_path, stored, sent):
    assert _count(tmp_path, "comments", stored, sent) == 0


@pytest.mark.parametrize("stored,sent", SAME)
def test_patch_landed_ignores_the_footer(tmp_path, stored, sent):
    assert _patch_landed(tmp_path, stored, sent) == (True, "")


@pytest.mark.parametrize("stored,sent", DIFFERENT)
def test_patch_not_landed_for_a_different_body(tmp_path, stored, sent):
    assert _patch_landed(tmp_path, stored, sent) == (False, None)
