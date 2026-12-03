"""Does the owner's approval still cover this PR's own diff?

The harness asks this before every push and at the points where no push happens. The
approval itself is read through approval_carry, so this module never keeps its own copy of
the approved fingerprint.
"""
from __future__ import annotations

import difflib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from harness import approval_carry, approval_ledger, unplanned_scope

_CARRY_RE = re.compile(
    r"^<!-- owner-approve-carry head=[0-9a-f]{40} diff=(?P<diff>[0-9a-f]{40}) "
    r"src=(?P<src>\S*) from=[0-9a-f]{40} -->$")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@.*$")
_DM_CAP = 1900  # bin/discord-dm cuts here


@dataclass(frozen=True)
class State:
    word: str            # covered | carry-eligible | uncovered | not-approved | unreadable
    fp: str = ""         # the fingerprint that was judged
    approved_fp: str = ""
    approved_head: str = ""


def _carry_covers(comments, approval, fp) -> bool:
    """True when an authentic carry comment for this approval names fp as its diff."""
    created = approval.get("created_at") or ""
    src_id = str(approval.get("id") or "")
    for c in comments or []:
        if not isinstance(c, dict) or not unplanned_scope._authentic(c):
            continue
        if (c.get("created_at") or "") < created:
            continue
        lines = [ln.strip() for ln in (c.get("body") or "").replace("\r", "").split("\n") if ln.strip()]
        m = _CARRY_RE.match(lines[-1]) if lines else None
        if m and m.group("src") == src_id and m.group("diff") == fp:
            return True
    return False


def classify(comments, links, fp) -> State:
    if comments is None:
        return State("unreadable", fp)
    hit = approval_carry.genuine_approval(comments)
    if hit is None:
        return State("not-approved", fp)
    _created, approval, m = hit
    approved_fp, approved_head = m.group("diff"), m.group("head")
    base = dict(fp=fp, approved_fp=approved_fp if approved_fp != "unread" else "",
                approved_head=approved_head)
    if approved_fp == "unread" or not approval_ledger._is_hex(fp) or links is None:
        return State("unreadable", **base)
    d = approval_carry.evaluate(comments, links, fp)
    if d.reason == "no-finish":
        return State("not-approved", **base)
    if d.reason == "unchanged":
        return State("covered", **base)
    if _carry_covers(comments, approval, fp):
        return State("covered", **base)
    if d.ok:
        return State("carry-eligible", **base)
    if d.reason in ("outside-commit", "gate-file"):
        return State("uncovered", **base)
    return State("unreadable", **base)


def _git(worktree, *args) -> Optional[str]:
    try:
        return subprocess.run(["git", "-C", worktree, *args], capture_output=True, text=True,
                              timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def _has_commit(worktree, sha) -> bool:
    try:
        subprocess.run(["git", "-C", worktree, "cat-file", "-e", f"{sha}^{{commit}}"],
                       capture_output=True, timeout=30, check=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _normalized(out: str) -> list:
    lines = []
    for line in out.splitlines():
        if line.startswith("index "):
            continue
        line = _HUNK.sub("@@", line)
        lines.append(line)
    return lines


def _path_of(header: str) -> str:
    i = header.rfind(" b/")
    return header[i + 3:] if i >= 0 else header


def _delta_lines(old, new):
    out = []
    old_file = {}
    new_file = {}
    cur = ""
    for i, line in enumerate(old):
        if line.startswith("diff --git "):
            cur = _path_of(line)
        old_file[i] = cur
    cur = ""
    for i, line in enumerate(new):
        if line.startswith("diff --git "):
            cur = _path_of(line)
        new_file[i] = cur
    last = None
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        path = new_file.get(j1) if j1 < j2 else old_file.get(i1, "")
        if path is None:
            path = old_file.get(i1, "")
        if path != last:
            out.append(f"file {path}")
            last = path
        out.extend(f"was: {ln}" for ln in old[i1:i2])
        out.extend(f"now: {ln}" for ln in new[j1:j2])
    return out


def own_diff_delta(worktree, base_ref, approved_head, new_ref="HEAD") -> Optional[str]:
    """The changed lines between the approved own diff and the new own diff, or None."""
    if not approved_head:
        return None
    if not _has_commit(worktree, approved_head):
        _git(worktree, "fetch", "--no-tags", "--quiet", "origin", approved_head)
        if not _has_commit(worktree, approved_head):
            return None
    old_out = _git(worktree, "diff", "-U0", f"{base_ref}...{approved_head}")
    new_out = _git(worktree, "diff", "-U0", f"{base_ref}...{new_ref}")
    if old_out is None or new_out is None:
        return None
    old, new = _normalized(old_out), _normalized(new_out)
    return "\n".join(_delta_lines(old, new))


def reok_message(pr, state: State, delta: Optional[str], context: str) -> str:
    if state.word == "unreadable":
        head = (f"PR #{pr}: could not read whether your approval still covers the diff "
                f"({context}). Auto-merge is off.")
    else:
        head = f"PR #{pr}: your approval no longer covers the diff ({context}). Auto-merge is off."
    tail = f'To re-approve: bin/owner-approve {pr} "<your words>"'
    if delta:
        body = delta.split("\n")
    else:
        body = [f"delta unavailable. Approved diff {state.approved_fp or 'unknown'}, "
                f"new diff {state.fp or 'unknown'}."]
    room = _DM_CAP - len(head) - len(tail) - 2
    kept, used = [], 0
    for i, line in enumerate(body):
        left = len(body) - i
        note = f"... {left} more lines"
        reserve = 0 if left == 1 else len(note) + 1  # room for the cut note
        if used + len(line) + 1 + reserve > room:
            kept.append(note)
            break
        kept.append(line)
        used += len(line) + 1
    msg = "\n".join([head, *kept, tail])
    if len(msg) > _DM_CAP:
        msg = f"{head}\n{tail}"[:_DM_CAP]
    return msg


def notify_once(common_dir, pr, key, message, send: Callable[[str], bool]) -> bool:
    """Send one DM per (pr, key). A marker under the git common dir records a sent DM."""
    marker = Path(common_dir) / "approved-diff-dm" / f"{pr}-{key}"
    if marker.exists():
        return False
    if not send(message):
        return False
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(message[:200] + "\n")
    except OSError:
        pass
    return True
