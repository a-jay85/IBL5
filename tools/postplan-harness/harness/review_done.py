"""The /pr-review done marker: grammar, trusted reader and the arming gate state.

/pr-review's posting helpers (`bin/lib/post-review-findings.sh`) write one issue
comment whose last line is the marker below, keyed on the PR head's tree SHA. A tree key
survives a rebase that changes no file, where a head key would not. The fallback writer
is `runner._review_done_settle`, which `bin/pr-review-now`'s runner tail calls on every
exit path. `runner._arm_open_pr` refuses to arm until a trusted marker exists for the
PR's current tree, and holds when that marker reports an important finding that is not
on a diff line or a degraded review.

A marker may also carry `fp=`, the fingerprint of the PR's diff at the reviewed head
(`bin/lib/pr-diff-fingerprint.sh`). A rebase or a master merge changes the tree and
keeps the fingerprint, so a marker matches on either one.

`review_done.py settle` is the CLI that bin/settle-pr-status pipes its inputs to. CI
runs it with `python3 -I`, so this file imports the standard library only.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

# The trust set matches bin/pr-triage's author_association filter.
TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
MARKER_RE = re.compile(r"^<!-- pr-review-done: v1 tree=([0-9a-f]{40}) important=(\d+) "
                       r"unanchored=(\d+) degraded=([01])(?: fp=([0-9a-f]{40}))? -->$", re.M)

# Openers of the `All checks settled` status description. Every other site that reads
# or writes one copies it under a parity test.
REVIEW_WAIT_PREFIX = "REVIEW-WAIT: "
REVIEW_HOLD_PREFIX = "REVIEW-HOLD: "

# The checkout this file belongs to; bin/lib/pr-diff-fingerprint.sh lives under it.
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         "..", "..", ".."))

_TREE_RE = re.compile(r"^[0-9a-f]{40}$")


def _is_count(n) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and n >= 0


def marker_line(tree: str, important: int, unanchored: int, degraded: bool,
                fp: str | None = None) -> str:
    """The machine-readable marker line. Raises ValueError on a bad tree, count or fp."""
    if not isinstance(tree, str) or not _TREE_RE.match(tree):
        raise ValueError(f"tree must be 40 lowercase hex: {tree!r}")
    if not _is_count(important) or not _is_count(unanchored):
        raise ValueError(f"counts must be ints >= 0: {important!r}, {unanchored!r}")
    if fp is not None and (not isinstance(fp, str) or not _TREE_RE.fullmatch(fp)):
        raise ValueError(f"fp must be 40 lowercase hex: {fp!r}")
    flag = 1 if degraded else 0
    tail = f" fp={fp}" if fp is not None else ""
    return (f"<!-- pr-review-done: v1 tree={tree} important={important} "
            f"unanchored={unanchored} degraded={flag}{tail} -->")


def marker_body(tree: str, important: int, unanchored: int, degraded: bool,
                fp: str | None = None) -> str:
    """One visible line, a blank line, then the marker as the last line."""
    line = marker_line(tree, important, unanchored, degraded, fp)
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
        tree, important, unanchored, degraded, fp = matches[-1]
        out.append({"tree": tree, "important": int(important),
                    "unanchored": int(unanchored), "degraded": degraded == "1",
                    "fp": fp or None})
    return out


def diff_fingerprint(repo: str, base_ref: str, head_sha: str, *, root: str) -> str | None:
    """The PR diff fingerprint from bin/lib/pr-diff-fingerprint.sh, or None on any failure."""
    script = '. "$1/bin/lib/pr-diff-fingerprint.sh"; pdf_pr_fingerprint "$2" "$3" "$4"'
    try:
        r = subprocess.run(["bash", "-c", script, "_", root, repo, base_ref, head_sha],
                           cwd=root, capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001 - no fingerprint leaves the tree-only match
        return None
    out = r.stdout.strip()
    return out if r.returncode == 0 and _TREE_RE.match(out) else None


UNANCHORED_HELD_RE = re.compile(
    r"Auto-merge held: [1-9]\d* important /pr-review finding\(s\) not on a diff line")


def unanchored_reason(n: int) -> str:
    """The hold reason for `n` important findings no diff line carries. The settle path
    matches held sticky lines with UNANCHORED_HELD_RE, so change the two together."""
    return f"{n} important /pr-review finding(s) not on a diff line"


def deciding_marker(current_tree: str | None, markers: list[dict],
                    current_fp: str | None = None) -> dict | None:
    """The newest marker matching the current tree or PR diff fingerprint, or None."""
    if not isinstance(current_fp, str) or not _TREE_RE.fullmatch(current_fp):
        current_fp = None
    mine = [m for m in markers
            if m.get("tree") == current_tree or (current_fp and m.get("fp") == current_fp)]
    return mine[-1] if mine else None


def marker_verdict(current_tree: str | None, markers: list[dict],
                   current_fp: str | None = None) -> dict:
    """{"state": "pass"|"wait"|"hold", "why": str} for the current tree or PR diff.

    A marker matches on the tree or on the diff fingerprint. The newest match decides."""
    if not isinstance(current_tree, str) or not _TREE_RE.match(current_tree):
        return {"state": "hold", "why": "current tree unreadable"}
    if not isinstance(current_fp, str) or not _TREE_RE.fullmatch(current_fp):
        current_fp = None
    m = deciding_marker(current_tree, markers, current_fp)
    if m is None:
        return {"state": "wait",
                "why": f"no /pr-review done marker for tree {current_tree[:12]}"}
    if m["unanchored"] > 0 or m["degraded"]:
        parts = []
        if m["unanchored"] > 0:
            parts.append(unanchored_reason(m["unanchored"]))
        if m["degraded"]:
            parts.append("/pr-review degraded")
        return {"state": "hold", "why": "; ".join(parts)}
    if m.get("tree") != current_tree:
        return {"state": "pass", "why": f"/pr-review done on PR diff {current_fp[:12]}"}
    return {"state": "pass", "why": f"/pr-review done on tree {current_tree[:12]}"}


def settle_status(verdict: dict) -> dict:
    """The `All checks settled` status for a green head: success, or pending with a reason."""
    if verdict["state"] == "pass":
        return {"state": "success", "description": ""}
    prefix = REVIEW_WAIT_PREFIX if verdict["state"] == "wait" else REVIEW_HOLD_PREFIX
    return {"state": "pending", "description": (prefix + verdict["why"])[:140]}


def gate_state(gh, pr: int, log) -> dict:
    """The review-done gate for `pr`. Never raises; an unreadable marker holds."""
    reader = getattr(gh, "pr_review_done_inputs", None)
    if reader is None:
        log("review-done: gh adapter has no reader; arming as before")
        return {"state": "pass", "why": "gh adapter has no review-done reader"}
    try:
        inputs = reader(pr)
        return marker_verdict(inputs["current_tree"], trusted_markers(inputs["comments"]), inputs.get("current_fp"))
    except Exception as exc:  # noqa: BLE001 - an unreadable marker holds (fail-closed)
        return {"state": "hold", "why": f"review-done marker unreadable ({type(exc).__name__})"}


def _settle_main(argv: list[str]) -> int:
    """`settle`: one JSON object {current_tree, current_fp, comments} on stdin, one
    {state, description} object on stdout. Bad input prints nothing there and returns 2."""
    if argv != ["settle"]:
        print("usage: review_done.py settle < inputs.json", file=sys.stderr)
        return 2
    try:
        data = json.load(sys.stdin)
        verdict = marker_verdict(data["current_tree"], trusted_markers(data["comments"]),
                                 data["current_fp"])
        line = json.dumps(settle_status(verdict))
    except Exception as exc:  # noqa: BLE001 - the caller posts pending on rc 2
        print(f"review_done settle: bad input ({type(exc).__name__})", file=sys.stderr)
        return 2
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(_settle_main(sys.argv[1:]))
