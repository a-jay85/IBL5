"""The /pr-review done marker: grammar, trusted reader and the arming gate state.

/pr-review's posting helpers (`bin/lib/post-review-findings.sh`) write one issue
comment whose last line is the marker below, keyed on the PR head's tree SHA. A tree key
survives a rebase that changes no file, where a head key would not. The fallback writer
is `runner._review_done_settle`, which `bin/pr-review-now`'s runner tail calls on every
exit path. `runner._arm_open_pr` refuses to arm until a trusted marker exists for the
PR's current tree, and holds when that marker reports an important finding that is not
on a diff line or a degraded review.
"""
from __future__ import annotations

import re

# The trust set matches bin/pr-triage's author_association filter.
TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
MARKER_RE = re.compile(r"^<!-- pr-review-done: v1 tree=([0-9a-f]{40}) important=(\d+) "
                       r"unanchored=(\d+) degraded=([01]) -->$", re.M)

_TREE_RE = re.compile(r"^[0-9a-f]{40}$")


def _is_count(n) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and n >= 0


def marker_line(tree: str, important: int, unanchored: int, degraded: bool) -> str:
    """The machine-readable marker line. Raises ValueError on a bad tree or count."""
    if not isinstance(tree, str) or not _TREE_RE.match(tree):
        raise ValueError(f"tree must be 40 lowercase hex: {tree!r}")
    if not _is_count(important) or not _is_count(unanchored):
        raise ValueError(f"counts must be ints >= 0: {important!r}, {unanchored!r}")
    flag = 1 if degraded else 0
    return (f"<!-- pr-review-done: v1 tree={tree} important={important} "
            f"unanchored={unanchored} degraded={flag} -->")


def marker_body(tree: str, important: int, unanchored: int, degraded: bool) -> str:
    """One visible line, a blank line, then the marker as the last line."""
    line = marker_line(tree, important, unanchored, degraded)
    visible = (f"/pr-review finished on tree `{tree[:12]}`: {important} important, "
               f"{unanchored} not on a diff line")
    if degraded:
        visible += ", review degraded"
    return f"{visible}\n\n{line}"


def trusted_markers(comments: list[dict]) -> list[dict]:
    """Markers from trusted authors, in comment order, the last one per comment body."""
    out: list[dict] = []
    for c in comments or []:
        if not isinstance(c, dict):
            continue
        assoc = (c.get("author_association") or "").upper()
        if assoc not in TRUSTED_ASSOCIATIONS:
            continue
        body = (c.get("body") or "").replace("\r\n", "\n")
        matches = MARKER_RE.findall(body)
        if not matches:
            continue
        tree, important, unanchored, degraded = matches[-1]
        out.append({"tree": tree, "important": int(important),
                    "unanchored": int(unanchored), "degraded": degraded == "1"})
    return out


def marker_verdict(current_tree: str | None, markers: list[dict]) -> dict:
    """{"state": "pass"|"wait"|"hold", "why": str} for the current tree."""
    if not isinstance(current_tree, str) or not _TREE_RE.match(current_tree):
        return {"state": "hold", "why": "current tree unreadable"}
    mine = [m for m in markers if m.get("tree") == current_tree]
    if not mine:
        return {"state": "wait",
                "why": f"no /pr-review done marker for tree {current_tree[:12]}"}
    m = mine[-1]
    if m["unanchored"] > 0 or m["degraded"]:
        parts = []
        if m["unanchored"] > 0:
            parts.append(f"{m['unanchored']} important /pr-review finding(s) not on a diff line")
        if m["degraded"]:
            parts.append("/pr-review degraded")
        return {"state": "hold", "why": "; ".join(parts)}
    return {"state": "pass", "why": f"/pr-review done on tree {current_tree[:12]}"}


def gate_state(gh, pr: int, log) -> dict:
    """The review-done gate for `pr`. Never raises; an unreadable marker holds."""
    reader = getattr(gh, "pr_review_done_inputs", None)
    if reader is None:
        log("review-done: gh adapter has no reader; arming as before")
        return {"state": "pass", "why": "gh adapter has no review-done reader"}
    try:
        inputs = reader(pr)
        return marker_verdict(inputs["current_tree"], trusted_markers(inputs["comments"]))
    except Exception as exc:  # noqa: BLE001 - an unreadable marker holds (fail-closed)
        return {"state": "hold", "why": f"review-done marker unreadable ({type(exc).__name__})"}
