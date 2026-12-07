"""Agent A's prompt carries master's rebase diff only when the caller passes it."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.review import agent_a_prompt
from harness.state import Classification, PlanInfo

META = {"number": 42, "title": "chore: x"}
MASTER = "diff --git a/a.py b/a.py\n-old master line\n+new master line\n"


def _cls() -> Classification:
    return Classification(has_php=True, has_modified=True, lines_php_changed=3,
                          files=["ibl5/classes/X.php"], filtered_diff="+<?php\n+$x = 1;\n")


def test_agent_a_prompt_includes_master_context():
    prompt = agent_a_prompt(META, _cls(), PlanInfo(), master_context=MASTER)
    block = prompt.index("MASTER CHANGES PULLED IN BY A REBASE")
    text = prompt.index("+new master line")
    pr = prompt.index("\n\nPR: #")
    assert block < text < pr


def test_agent_a_prompt_unchanged_without_master_context():
    plain = agent_a_prompt(META, _cls(), PlanInfo())
    assert agent_a_prompt(META, _cls(), PlanInfo(), master_context="") == plain
    assert "MASTER CHANGES PULLED IN BY A REBASE" not in plain
