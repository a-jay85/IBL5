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
REVIEW_EXEMPT_PREFIX = "REVIEW-EXEMPT: "
DEGRADED_REASON = "/pr-review degraded"

# The post-plan sticky (harness/fidelity.py STICKY_MARKER) and its slim review hold line
# (harness/slim_review.py HOLD_LINE_RE, ADR-0328). Copied, not imported: this file runs
# under `python3 -I` from master in CI. tests/test_review_done.py pins both copies.
STICKY_MARKER = "<!-- pr-ready-verdict -->"
SLIM_LINE_RE = re.compile(r"^<!-- slim-review: v1 important=(\d+) degraded=([01]) -->$", re.M)
# The review key the harness writes beside the slim line: the head tree the sticky's
# review read and that head's pdf_pr_fingerprint (bin/lib/pr-diff-fingerprint.sh).
STICKY_FP_RE = re.compile(r"^<!-- sticky-fp: v1 tree=([0-9a-f]{40}) fp=([0-9a-f]{40}) -->$")
STICKY_FP_PREFIX = "<!-- sticky-fp:"
# The one footer line the local gh shim appends to a comment body (backlog#2699). The jq
# readers strip the same shape; bin/test-trusted-marker-readers keeps the copies equal.
ATTRIBUTION_FOOTER_RE = re.compile(r"\s*<!-- claude-attribution --><sub>[^\n]*</sub>\s*\Z")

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


def sticky_fp_line(tree: str, fp: str) -> str:
    """The sticky's review key line. Raises ValueError unless both values are 40 hex.
    This module owns the format; harness/fidelity.py writes it through this function."""
    for v in (tree, fp):
        if not isinstance(v, str) or not _TREE_RE.fullmatch(v):
            raise ValueError(f"tree and fp must be 40 lowercase hex: {v!r}")
    return f"<!-- sticky-fp: v1 tree={tree} fp={fp} -->"


def trusted_sticky(comments: list[dict]) -> str | None:
    """The body of the newest trusted post-plan sticky, or None.

    A sticky has STICKY_MARKER as its last line, after one trailing attribution footer is
    dropped. An untrusted sticky is skipped, so a later untrusted one never replaces a
    trusted one."""
    comments = comments or []
    for c in reversed(comments):
        if not isinstance(c, dict):
            continue
        if c.get("author_association") not in TRUSTED_ASSOCIATIONS:
            continue
        body = (c.get("body") or "").replace("\r\n", "\n").rstrip()
        body = ATTRIBUTION_FOOTER_RE.sub("", body, count=1)
        if body.split("\n")[-1].rstrip() == STICKY_MARKER:
            return body
    return None


# The bash glob `"<!-- slim-review: v1 important="*" degraded="*" -->"` of hp_slim_held.
_SLIM_GLOB_RE = re.compile(r"<!-- slim-review: v1 important=.* degraded=.* -->")
_SLIM_COUNTS_RE = re.compile(r"important=([0-9]+) degraded=([01])")


def _last_slim_line(body: str) -> str | None:
    last = None
    for line in body.split("\n"):
        if line.endswith("\r"):
            line = line[:-1]
        if _SLIM_GLOB_RE.fullmatch(line):
            last = line
    return last


def slim_held(body: str) -> bool:
    """A port of `hp_slim_held` in bin/lib/held-prs.sh: True when the last slim-shaped
    line reports an important finding or a degraded review. An unparsable line is False
    here; `slim_counts` tells the gate to hold on it. test_slim_held_parity_with_bash
    pins this to the bash function."""
    last = _last_slim_line(body)
    m = _SLIM_COUNTS_RE.search(last) if last is not None else None
    if m is None:
        return False
    return int(m.group(1)) > 0 or m.group(2) == "1"


def slim_counts(body: str) -> tuple[int, bool] | None | str:
    """(important, degraded) from the last slim-shaped line. None with no slim-shaped
    line. "unreadable" when that line fails SLIM_LINE_RE (the gate holds on it)."""
    last = _last_slim_line(body)
    if last is None:
        return None
    m = SLIM_LINE_RE.fullmatch(last)
    if m is None:
        return "unreadable"
    return int(m.group(1)), m.group(2) == "1"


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
            parts.append(DEGRADED_REASON)
        return {"state": "hold", "why": "; ".join(parts)}
    if m.get("tree") != current_tree:
        return {"state": "pass", "why": f"/pr-review done on PR diff {current_fp[:12]}"}
    return {"state": "pass", "why": f"/pr-review done on tree {current_tree[:12]}"}


_STICKY_UNREADABLE = "post-plan sticky unreadable"


def sticky_verdict(comments: list[dict], current_tree: str | None,
                   current_fp: str | None) -> dict | None:
    """A hold from the newest trusted post-plan sticky, or None.

    Only the slim hold line holds (ADR-0328); the banner word does not. A sticky with
    no `sticky-fp` key line (written before the key existed) holds on any tree. A keyed
    sticky holds while its tree or fp matches the current head, or the current fp is
    unknown. When both differ, newer code superseded that review, and the marker check
    that ran first already passed on the current tree or fp."""
    body = trusted_sticky(comments)
    if body is None:
        return None
    counts = slim_counts(body)
    if counts is None:
        return None
    unreadable = {"state": "hold", "why": _STICKY_UNREADABLE}
    if counts == "unreadable":
        return unreadable
    imp, deg = counts
    if imp == 0 and not deg:
        return None
    fp_lines = [ln[:-1] if ln.endswith("\r") else ln for ln in body.split("\n")
                if ln.startswith(STICKY_FP_PREFIX)]
    why = (f"post-plan review holds ({imp} important finding(s))" if imp > 0
           else "post-plan review holds (slim review degraded)")
    hold = {"state": "hold", "why": why}
    if not fp_lines:
        return hold
    key = STICKY_FP_RE.fullmatch(fp_lines[-1])
    if key is None:
        return unreadable
    if not isinstance(current_fp, str) or not _TREE_RE.fullmatch(current_fp):
        current_fp = None
    if key.group(1) == current_tree or current_fp is None or key.group(2) == current_fp:
        return hold
    return None


def exemption_blocker(markers, comments) -> str | None:
    """Why an earlier review result forbids the patch-bump exemption, on any tree."""
    if markers:
        m = markers[-1]
        if m["important"] > 0 or m["unanchored"] > 0 or m["degraded"]:
            return "the newest /pr-review marker reports findings or a degraded review"
    body = trusted_sticky(comments)
    counts = slim_counts(body) if body is not None else None
    if counts == "unreadable" or (isinstance(counts, tuple) and (counts[0] > 0 or counts[1])):
        return "the post-plan slim review holds"
    return None


def held_marker_unmatchable(markers, current_fp) -> bool:
    """True when the diff fingerprint is unreadable and a held marker carries one. That
    marker may be for the current diff, so the exemption must not apply."""
    if isinstance(current_fp, str) and _TREE_RE.fullmatch(current_fp):
        return False
    return any(m.get("fp") and (m["unanchored"] > 0 or m["degraded"]) for m in markers)


def with_exemption(verdict, markers, comments, current_tree, found) -> dict:
    """Turn a `wait` into a pass for a proven patch-level bump. All else is unchanged."""
    if verdict["state"] != "wait" or not isinstance(found, dict):
        return verdict
    if found.get("boring") is not True or found.get("tree") != current_tree:
        return verdict
    if exemption_blocker(markers, comments):
        return verdict
    return {"state": "pass", "exempt": True,
            "why": "patch-level dependency bump, no /pr-review needed"}


def live_exemption(verdict, gh, pr, markers, comments, current_tree, log) -> dict:
    """with_exemption for the harness. A failed read holds: a quiet wait would wait for
    a review that the status gate may already have waived."""
    reader = getattr(gh, "pr_boring_bump", None)
    if verdict["state"] != "wait" or reader is None or exemption_blocker(markers, comments):
        return verdict
    try:
        found = reader(pr)
    except Exception as exc:  # noqa: BLE001 - fail-closed
        found = {"error": True, "reason": type(exc).__name__}
    if not isinstance(found, dict):
        return verdict
    moved = found.get("boring") is True and found.get("tree") != current_tree
    if found.get("error") is True or moved:
        return {"state": "hold", "why": "review exemption unreadable; "
                                        "re-run bin/post-plan-now --auto"}
    out = with_exemption(verdict, markers, comments, current_tree, found)
    if out.get("exempt"):
        log(f"review-done: PR #{pr} exempt, {out['why']} (no marker written)")
    return out


def settle_status(verdict: dict) -> dict:
    """The `All checks settled` status for a green head: success, or pending with a reason."""
    if verdict["state"] != "pass":
        prefix = REVIEW_WAIT_PREFIX if verdict["state"] == "wait" else REVIEW_HOLD_PREFIX
        return {"state": "pending", "description": (prefix + verdict["why"])[:140]}
    desc = (REVIEW_EXEMPT_PREFIX + verdict["why"])[:140] if verdict.get("exempt") else ""
    return {"state": "success", "description": desc}


def gate_state(gh, pr: int, log) -> dict:
    """The review-done gate for `pr`. Never raises; an unreadable marker holds."""
    reader = getattr(gh, "pr_review_done_inputs", None)
    if reader is None:
        log("review-done: gh adapter has no reader; arming as before")
        return {"state": "pass", "why": "gh adapter has no review-done reader"}
    try:
        inputs = reader(pr)
        markers = trusted_markers(inputs["comments"])
        verdict = marker_verdict(inputs["current_tree"], markers, inputs.get("current_fp"))
        if held_marker_unmatchable(markers, inputs.get("current_fp")):
            return verdict
        return live_exemption(verdict, gh, pr, markers, inputs["comments"],
                              inputs["current_tree"], log)
    except Exception as exc:  # noqa: BLE001 - an unreadable marker holds (fail-closed)
        return {"state": "hold", "why": f"review-done marker unreadable ({type(exc).__name__})"}


def _settle_main(argv: list[str]) -> int:
    """`settle`: one JSON object {current_tree, current_fp, comments} on stdin, one
    {state, description} object on stdout. Bad input prints nothing there and returns 2.
    The optional key `exempt` holds the JSON that `boring_bump.py classify` printed."""
    if argv != ["settle"]:
        print("usage: review_done.py settle < inputs.json", file=sys.stderr)
        return 2
    try:
        data = json.load(sys.stdin)
        markers = trusted_markers(data["comments"])
        verdict = marker_verdict(data["current_tree"], markers, data["current_fp"])
        if not held_marker_unmatchable(markers, data["current_fp"]):
            verdict = with_exemption(verdict, markers, data["comments"],
                                     data["current_tree"], data.get("exempt"))
        if verdict["state"] == "pass":
            verdict = sticky_verdict(data["comments"], data["current_tree"],
                                     data["current_fp"]) or verdict
        line = json.dumps(settle_status(verdict))
    except Exception as exc:  # noqa: BLE001 - the caller posts pending on rc 2
        print(f"review_done settle: bad input ({type(exc).__name__})", file=sys.stderr)
        return 2
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(_settle_main(sys.argv[1:]))
