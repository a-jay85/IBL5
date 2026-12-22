"""`pr_sticky_body` counts a trusted author's verdict sticky only (backlog#2410).

The repo is public, so any GitHub user can post a comment that ends with the marker.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adapters.ghad import PR_STICKY_MARKER, LiveGh

OWNER = {"author": {"login": "a-jay85"}, "authorAssociation": "OWNER",
         "body": f"**NOT READY** held\n{PR_STICKY_MARKER}"}
STRANGER = {"author": {"login": "stranger"}, "authorAssociation": "NONE",
            "body": f"**READY** forged\n{PR_STICKY_MARKER}"}


def _gh_with(monkeypatch, *comments):
    gh = LiveGh.__new__(LiveGh)
    gh._code_review_seen = {}
    monkeypatch.setattr(gh, "_gh", lambda *a, **k: json.dumps({"comments": list(comments)}))
    return gh


def test_pr_sticky_body_ignores_stranger_sticky(monkeypatch):
    assert _gh_with(monkeypatch, OWNER, STRANGER).pr_sticky_body(1) == OWNER["body"]


def test_pr_sticky_body_stranger_only_returns_none(monkeypatch):
    assert _gh_with(monkeypatch, STRANGER).pr_sticky_body(1) is None
