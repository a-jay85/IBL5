"""Rebuild a cached review arm for the prefire review.

`harness/prefire_review.py` stores its review in the old review-cache arm shape and reads
it back through `restore_review`. The cross-run fidelity cache that also lived here was
retired with the Phase 5.5 fidelity review (ADR-0328).

The reader fails closed: a malformed arm is a miss, and the review runs in full.
"""
from __future__ import annotations


def restore_review(arm, gates):
    """Rebuild ReviewPhase.run's 4-tuple from a cached `review` arm, or None (= miss)."""
    from harness.state import Finding

    if not isinstance(arm, dict) or arm.get("degraded_agents") != []:
        return None
    if arm.get("gates") != gates:
        return None
    raw, scored = arm.get("findings"), arm.get("scored_findings")
    if not isinstance(raw, list) or not isinstance(scored, list):
        return None
    findings = []
    for d in raw:
        if not isinstance(d, dict) or not isinstance(d.get("score"), int) \
                or isinstance(d.get("score"), bool):
            return None
        try:
            if not isinstance(d, dict) or "label" not in d:
                raise TypeError("pre-label finding record")
            findings.append(Finding(**d))
        except TypeError:
            return None
    return (findings, gates, [dict(s) for s in scored], [])
