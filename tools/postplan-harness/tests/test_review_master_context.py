"""The slim seat's prompt carries master's rebase diff only when the caller passes it."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.slim_review import build_prompt

DIFF = "diff --git a/b.py b/b.py\n+pr line\n"
MASTER = "diff --git a/a.py b/a.py\n-old master line\n+new master line\n"
HEADING = "## Master changes pulled in by a rebase"


def _prompt(**kw) -> str:
    return build_prompt(DIFF, "", "", "chore: x", "body", "/wt", **kw)


def test_slim_prompt_includes_master_context_before_diff():
    prompt = _prompt(master_context=MASTER)
    block = prompt.index(HEADING)
    text = prompt.index("+new master line")
    diff = prompt.index("## Diff")
    assert block < text < diff


def test_slim_prompt_unchanged_without_master_context():
    plain = _prompt()
    assert _prompt(master_context="") == plain
    assert HEADING not in plain
