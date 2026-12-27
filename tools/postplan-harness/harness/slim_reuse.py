"""Reuse a clean slim review when a later run of the same PR has identical inputs.

Any doubt means no reuse, and the runner calls the seat (ADR-0328). A held or degraded
record is never stored, so a re-run can still clear a false finding.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from . import owner_intent, slim_review

ANCHOR_KEYS = ("reviewed_tree", "diff_id", "own_id", "plan_hash")
_HERE = Path(__file__).resolve().parent
_AGENT_FILE = Path(".claude") / "agents" / f"{slim_review.AGENT}.md"
# The worktree's own copy is inside `reviewed_tree`, so only these two need hashing.
AGENT_DEFS = (_HERE.parents[2] / _AGENT_FILE, Path.home() / _AGENT_FILE)
SEAT_SOURCES = (_HERE / "slim_review.py", _HERE / "adapters" / "llm.py")


def fingerprint(branch: str, harness_checks: str) -> str:
    """sha256 of the seat inputs the anchors do not cover, or "" when one is unreadable.

    The PR title and body are left out: the harness rewrites the body between runs.
    """
    try:
        defs = [p.read_bytes() if p.is_file() else b"" for p in AGENT_DEFS]
        if not any(defs):
            return ""
        parts = [p.read_bytes() for p in SEAT_SOURCES]
        parts.extend(defs)
        parts.append((owner_intent.seat_section(branch) if branch else "").encode())
        parts.append((harness_checks or "").encode())
    except Exception:  # noqa: BLE001 - an unreadable input never allows reuse
        return ""
    digest = hashlib.sha256()
    for part in parts:
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    return digest.hexdigest()


def _clean(rec) -> bool:
    if not isinstance(rec, dict):
        return False
    if rec.get("verdict") != "READY" or rec.get("important") != []:
        return False
    if rec.get("degraded") != "":
        return False
    return isinstance(rec.get("nits"), list) and isinstance(rec.get("digest", {}), dict)


def entry(rec, pr, anchors: dict, fp: str, run_dir: str) -> dict | None:
    """A detached snapshot of a clean seat record for the state file, or None."""
    if not pr or not fp or not _clean(rec):
        return None
    try:
        return json.loads(json.dumps({"pr": str(pr), "anchors": anchors, "fingerprint": fp,
                                      "run_dir": str(run_dir), "record": rec}))
    except (TypeError, ValueError):
        return None


def reusable(stored, pr, anchors: dict, fp: str) -> tuple[dict | None, str]:
    """`(record, "")` when the stored review covers these inputs, else `(None, reason)`."""
    try:
        if not isinstance(stored, dict):
            return None, "no stored review"
        if not pr or stored.get("pr") != str(pr):
            return None, "stored review is for another PR"
        prior = stored.get("anchors")
        if not isinstance(prior, dict):
            return None, "stored review is malformed"
        for key in ANCHOR_KEYS:
            now = anchors.get(key)
            if not isinstance(now, str) or not now:
                return None, f"anchor {key} is empty"
            if prior.get(key) != now:
                return None, f"anchor {key} changed"
        if not fp or stored.get("fingerprint") != fp:
            return None, "reviewer inputs changed"
        if not _clean(stored.get("record")):
            return None, "stored review is not clean"
        rec = copy.deepcopy(stored["record"])
        rec["reused_from"] = str(stored.get("run_dir") or "unknown run")
        return rec, ""
    except Exception as exc:  # noqa: BLE001 - a broken entry runs the seat
        return None, f"reuse check failed ({type(exc).__name__})"
