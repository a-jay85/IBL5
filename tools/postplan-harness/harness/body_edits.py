"""Find/replace edits for the READY WITH NOTES PR-body round, and the guards around them."""
from __future__ import annotations

import re
from collections import Counter

from . import classify

MAX_EDITS = 12
MAX_FIND = 2000
MASK = "[machine block: do not edit]"
SPECIAL_BLOCKS = ("after-merge",)
# Every marker a check reads from PR_BODY (sweep: bin/check-adr-append-only, bin/adr-check,
# bin/check-post-merge-recipe, bin/refactor-flag, bin/check-reviewer-eval,
# bin/check-destructive-migrations, bin/check-old-code-compat, bin/check-column-rename-sweep).
BYPASS_MARKER_NAMES = ("adr-edit-ok", "no-adr", "after-merge-prose-ok", "post-merge-recipe-ok",
                       "no-refactor-tests", "reviewer-eval-skip", "reviewer-eval-regression-ok",
                       "destructive-migration", "rollback-incompatible", "check-column-rename")
_PAIR_ANY_RE = re.compile(r"<!--\s*([a-z0-9][a-z0-9-]*):(begin|start|end)\b[^>]*-->")
_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_MANUAL_RE = re.compile(r"^## Manual Testing[ \t]*$", re.M)
_NEXT_H2_RE = re.compile(r"^## ", re.M)
_AFTER_MERGE_RE = re.compile(r"^" + re.escape(classify.AFTER_MERGE_HEADING) + r"[ \t]*$", re.M)
_NAMES = "|".join(re.escape(n) for n in BYPASS_MARKER_NAMES)
_BYPASS_RE = re.compile(r"<!--|(?<![\w-])(?:" + _NAMES + r")(?![\w-])", re.I)
_BYPASS_ASK_RE = re.compile(
    r"\b(?:add|adds|adding|insert|include|put|append|carry|carries|needs?|requires?|missing|lacks?)\s+"
    r"(?:(?:a|an|the)\s+)?`?"
    r"(?:<!--\s*[a-z0-9][a-z0-9-]*(?=:|\s*-->)|(?:<!--\s*)?(?:" + _NAMES + r")(?![\w-]))", re.I)
_PR_BODY_RE = re.compile(r"\b(?:PR|pull[ -]request)(?:'s)?[ -](?:body|description)\b", re.I)


def protected_spans(body: str) -> list[tuple[int, int]] | None:
    """Sorted machine-owned (start, end) spans, or None when marker pairs are unbalanced."""
    spans = [m.span() for m in _COMMENT_RE.finditer(body)]
    stack: list[tuple[str, int]] = []
    for m in _PAIR_ANY_RE.finditer(body):
        name, role = m.group(1), m.group(2)
        if name in SPECIAL_BLOCKS:
            continue
        if role != "end":
            stack.append((name, m.start()))
        elif not stack or stack[-1][0] != name:
            return None
        else:
            spans.append((stack.pop()[1], m.end()))
    if stack:
        return None
    end_at = body.find(classify.AFTER_MERGE_END)
    if end_at != -1:
        heading = _AFTER_MERGE_RE.search(body, 0, end_at)
        if heading is None:
            return None
        spans.append((heading.start(), end_at + len(classify.AFTER_MERGE_END)))
    for m in _MANUAL_RE.finditer(body):
        following = _NEXT_H2_RE.search(body, m.end())
        spans.append((m.start(), following.start() if following else len(body)))
    return sorted(spans)


def mask_machine_blocks(body: str) -> str:
    """The body with every machine-owned span replaced by MASK."""
    out: list[str] = []
    cursor = 0
    for start, end in protected_spans(body) or []:
        if start < cursor:
            cursor = max(cursor, end)
            continue
        out.append(body[cursor:start])
        out.append(MASK)
        cursor = end
    out.append(body[cursor:])
    return "".join(out)


def _positions(body: str, find: str) -> list[int]:
    """Up to two start offsets of find in body, overlapping hits included."""
    hits: list[int] = []
    i = body.find(find)
    while i != -1 and len(hits) < 2:
        hits.append(i)
        i = body.find(find, i + 1)
    return hits


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    """True when [start, end) intersects any span."""
    return any(start < b and a < end for a, b in spans)


def apply_edits(body: str, edits: list[dict]) -> tuple[str | None, str]:
    """(new body, "") when every edit applies exactly once outside machine spans, else (None, reason)."""
    if not edits:
        return None, "no-edits"
    if len(edits) > MAX_EDITS:
        return None, "too-many-edits"
    spans = protected_spans(body)
    if spans is None:
        return None, "machine-block-unbalanced"
    if any(len(e["find"]) > MAX_FIND for e in edits):
        return None, "find-too-long"
    placed: list[tuple[int, int, str]] = []
    for edit in edits:
        hits = _positions(body, edit["find"])
        if len(hits) == 0:
            return None, "find-not-found"
        if len(hits) > 1:
            return None, "find-ambiguous"
        start = hits[0]
        end = start + len(edit["find"])
        if _overlaps(start, end, spans):
            return None, "edit-touches-machine-block"
        placed.append((start, end, edit["replace"]))
    placed.sort()
    if any(nxt[0] < prev[1] for prev, nxt in zip(placed, placed[1:])):
        return None, "edits-overlap"
    new_body = body
    for start, end, replacement in reversed(placed):
        new_body = new_body[:start] + replacement + new_body[end:]
    return new_body, ""


def _comments(text: str) -> list[str]:
    """Every HTML comment in text, terminated or not."""
    return _COMMENT_RE.findall(text or "")


def added_comment_markers(before: str, after: str) -> list[str]:
    """Comments present in after more often than in before, compared over whole bodies."""
    added = Counter(_comments(after)) - Counter(_comments(before))
    return sorted(added)


def is_bypass_request(note: dict) -> bool:
    """True when a note is about a check-bypass marker that only the owner may write."""
    text = f"{note.get('title', '')} {note.get('detail', '')}"
    pattern = _BYPASS_RE if note.get("kind") == "pr-copy" else _BYPASS_ASK_RE
    asks = [m.group(0) for m in pattern.finditer(text)]
    if pattern is _BYPASS_RE:
        return bool(asks)
    # A followup can ask for code work in a check that reads a marker. That one gets filed.
    return bool(asks) and (_PR_BODY_RE.search(text) is not None or any("<!--" in a for a in asks))
