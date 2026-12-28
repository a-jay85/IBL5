"""Copied text for the PR body, with no text that reads as a checkbox.

The Manual Testing gate (manual_html.py) reads the page GitHub renders. It counts any `[ ]`
shown outside code as an open step, so an owner message or a plan field that only mentions a
box would hold the PR. Every harness step that copies outside text into the body passes it
through `plain_brackets`. The rows under `## Manual Testing` never go through it.

The rewrite judges a bracket the way the gate does. Code stays as written, because the gate
counts nothing there (`md_scan.code_ranges`). A box that opens a row of the model-written
summary stays too, because it may be a real step (`plain_summary`).

Pass whole lines, after any cut and with their list or quote marks: a mark or a neighbor
line can decide what is code.

Round brackets are the one form that works. A backslash or an entity still renders as `[ ]`.
A zero-width character would travel along when the owner copies the text.
"""
from __future__ import annotations

import re
import sys
from html.entities import html5

from .md_scan import code_ranges

_OPEN = r"(?:\[|&(?:#0*91|#x0*5b|lbrack|lsqb);)"
_CLOSE = r"(?:\]|&(?:#0*93|#x0*5d|rbrack|rsqb);)"
# One blank as the gate's `\s` reads it, typed or as any HTML entity that shows as one.
_SPACES = [c for c in range(sys.maxunicode + 1) if chr(c).isspace()]
_BLANK_ENTITY = (r"&(?:"
          + "|".join(sorted(n[:-1] for n, v in html5.items()
                            if n.endswith(";") and v.isspace()))
          + r"|#0*(?:" + "|".join(str(c) for c in _SPACES)
          + r")|#x0*(?:" + "|".join(f"{c:x}" for c in _SPACES) + r"));")
_BLANK = rf"(?:[^\S\n]|{_BLANK_ENTITY})"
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
# The box that opens a line, after any list, quote, heading or emphasis marks and tags. A box
# glued to it stays with it: `[ ]( )` would be a link, with no box left to hold on.
_STEP_BOX_RE = re.compile(
    rf"^(?:(?:[^\S\n]|[>*+\-#_~\\])|\d{{1,9}}[.)]|<[^<>\n]*>|{_BLANK_ENTITY})*((?:{_OPEN}(?:{_BLANK}*|x)\\?{_CLOSE})+)",
    re.I | re.M)


def plain_brackets(text: str) -> str:
    """`text` with every checkbox-looking `[ ]`, `[]`, `[x]` and `[X]` outside code in round
    brackets. A second call changes nothing.
    """
    return _rewrite(text, keep_steps=False)


def plain_summary(summary: str) -> str:
    """The model-written summary with its mid-line and table-cell boxes in round brackets.

    A box that opens a row is a step somebody may have to do, so it stays and holds the PR,
    in a quote too: a quoted step and a quoted example look the same here.
    """
    return _rewrite(summary, keep_steps=True)


def _rewrite(text: str, keep_steps: bool) -> str:
    # Private stand-ins for the kept code and the kept box. The backticks make each read as
    # code to the patterns.
    code_mark, box_mark = [c for c in map(chr, range(0xE000, 0xF8FF)) if c not in text][:2]
    while True:
        kept: dict[str, list[str]] = {code_mark: [], box_mark: []}

        def hide(mark: str, piece: str) -> str:
            kept[mark].append(piece)
            return f"`{mark}`"

        out, done = "", 0
        for start, end in code_ranges(text):
            out += text[done:start] + hide(code_mark, text[start:end])
            done = end
        out += text[done:]
        if keep_steps:
            out = _STEP_BOX_RE.sub(
                lambda m: m[0][:m.start(1) - m.start()] + hide(box_mark, m[1]), out)
        out = _BLANK_BOX_RE.sub(r"(\1)", out)
        out = _TICKED_BOX_RE.sub(r"(\1)", out)
        out = _LEADING_EMPTY_RE.sub(r"\1(\2)", out)
        out = _LONE_EMPTY_RE.sub(r"\1(\2)", out)
        pieces = {mark: iter(found) for mark, found in kept.items()}
        out = re.sub(f"`([{code_mark}{box_mark}])`", lambda m: next(pieces[m[1]]), out)
        if out == text:  # `[][]`: the second pair leads its line once the first is round
            return out
        text = out
