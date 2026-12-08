"""Tests for harness/reviewcache.py: `restore_review`, the prefire review's arm reader."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import reviewcache as rc


def test_restore_finding_without_label_key_is_a_miss():
    """Mutation: delete the `"label" not in d` guard => fails."""
    old_shape = {"source": "code-review", "agent": "A", "path": "x.py", "line": 3,
                 "body": "b", "score": 85}
    arm = {"degraded_agents": [], "gates": {}, "findings": [old_shape], "scored_findings": []}
    assert rc.restore_review(arm, {}) is None
    arm["findings"] = [dict(old_shape, label="important")]
    assert rc.restore_review(arm, {}) is not None


def test_restore_review_misses_on_degraded_or_gate_change():
    arm = {"degraded_agents": ["review-agent-a"], "gates": {}, "findings": [],
           "scored_findings": []}
    assert rc.restore_review(arm, {}) is None
    arm["degraded_agents"] = []
    assert rc.restore_review(arm, {"a": True}) is None
    assert rc.restore_review(arm, {}) == ([], {}, [], [])
