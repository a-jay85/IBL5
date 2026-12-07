"""Same-run thread keys: the ``(path, body[:160])`` identity of review findings.

The Phase 4.5b same-run pass is gone. What remains are the key helpers the fix round and
the runner use to match posted findings against thread rows and to prune dispositioned ones.
"""
from __future__ import annotations

from . import thread_ingestion
from .labels import POSTED_BODY_LIMIT, render_body

ORIGIN = thread_ingestion.ORIGIN_SAME_RUN
KEY_LEN = 160                    # matches review.py body_head and the per-thread body_head


def _key(path, body) -> tuple[str, str]:
    return (path or "", (body or "")[:KEY_LEN])


def posted_keys(actions: list[dict]) -> set[tuple[str, str]]:
    """``(path, body prefix)`` of every finding this process posted as a review comment."""
    keys: set[tuple[str, str]] = set()
    for a in actions or ():
        if a.get("action") != "pr_review_findings":
            continue
        for f in a.get("findings") or ():
            keys.add(_key(f.get("path"), f.get("body")))
    return keys


def dispositioned_keys(result: dict) -> set[tuple[str, str]]:
    """Keys of the threads the fixer FIXED or DECLINED. A skipped thread is never pruned."""
    delta = (result or {}).get("delta_review")
    if delta is not None and delta.get("new_findings") is None:
        return set()  # the fix went unreviewed, so nothing is released from condition (2)
    return {_key(row.get("path"), row.get("body_head"))
            for row in (result or {}).get("threads") or ()
            if row.get("outcome") in ("fixed", "declined")}


DELTA_DEGRADED_PURPOSE = "same-run-delta-review"


def delta_degraded(result: dict) -> list[str]:
    """Degraded-agent marker when the fix delta went unreviewed, so arming holds."""
    delta = (result or {}).get("delta_review")
    if delta is not None and delta.get("new_findings") is None:
        return [DELTA_DEGRADED_PURPOSE]
    return []


def prune_findings(findings, scored, keys) -> tuple[list, list]:
    """Drop the findings (and scored rows) whose thread the fixer dispositioned.

    Arming condition (2) reads ``res.findings`` from memory, so this is what releases it
    for a finding this run fixed or declined. Everything else is kept unchanged.
    A thread key comes from the posted body, which ``render_body`` prefixes with the label
    and score header, so a finding matches on its rendered body. Scored rows keep the raw
    body head and are dropped by the raw key of a dropped finding.
    """
    keys = set(keys or ())
    kept, dropped_raw = [], set()
    for f in findings or ():
        if _key(f.path, render_body(f, POSTED_BODY_LIMIT)) in keys:
            dropped_raw.add(_key(f.path, f.body))
        else:
            kept.append(f)
    kept_scored = [r for r in scored or ()
                   if _key(r.get("path"), r.get("body_head")) not in dropped_raw]
    return kept, kept_scored
