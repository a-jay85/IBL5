"""Copied text for the PR body, with no text that reads as a checkbox.

The Manual Testing gate (manual_html.py) reads the page GitHub renders. It counts any `[ ]`
shown outside code as an open step, so an owner message or a plan field that only mentions a
box would hold the PR. Every harness step that copies outside text into the body passes it
through `plain_brackets`. The rows under `## Manual Testing` never go through it.

Round brackets are the one form that works. A backslash or an entity still renders as `[ ]`.
A zero-width character would travel along when the owner copies the text.
"""
from __future__ import annotations

import re

_OPEN = r"(?:\[|&(?:#0*91|#x0*5b|lbrack|lsqb);)"
_CLOSE = r"(?:\]|&(?:#0*93|#x0*5d|rbrack|rsqb);)"
_BLANK = r"(?:[^\S\n]|&(?:nbsp|ensp|emsp|thinsp|Tab|#0*(?:9|32|160)|#x0*(?:9|20|a0));)"
# A backslash before a bracket stays: `\(` shows as `(`, as `\[` shows as `[`.
_BLANK_BOX_RE = re.compile(rf"{_OPEN}({_BLANK}+\\?){_CLOSE}", re.I)
# Not `$row[x]`, `[x](url)` or `[x][ref]`.
_TICKED_BOX_RE = re.compile(rf"(?<![\w\])]){_OPEN}(x\\?){_CLOSE}(?![(\[])", re.I)
# `[]` is a box where it opens a line, a list item, a quote, a table cell or a tag, or stands
# alone as a word. `int[]`, `$list[]` and the code span `[]` stay as they are.
_EMPTY = rf"{_OPEN}(\\?){_CLOSE}"
_LEADING_EMPTY_RE = re.compile(
    rf"((?:^|\||<[^<>\n]*>)(?:[^\w\n\[\]`&]|\d{{1,9}}[.)])*){_EMPTY}", re.I | re.M)
_LONE_EMPTY_RE = re.compile(rf"((?<!\S)[(*_\"']*\\?){_EMPTY}(?=[.,;:!?)*_\"'|]*(?:\s|\Z))", re.I)


def plain_brackets(text: str) -> str:
    """`text` with every checkbox-looking `[ ]`, `[]`, `[x]` and `[X]` in round brackets.

    A second call changes nothing.
    """
    while True:
        out = _BLANK_BOX_RE.sub(r"(\1)", text)
        out = _TICKED_BOX_RE.sub(r"(\1)", out)
        out = _LEADING_EMPTY_RE.sub(r"\1(\2)", out)
        out = _LONE_EMPTY_RE.sub(r"\1(\2)", out)
        if out == text:  # `[][]`: the second pair leads its line once the first is round
            return out
        text = out
