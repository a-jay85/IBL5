"""Copied text for the PR body, with no text that reads as a checkbox.

The Manual Testing gate (manual_html.py) reads the page GitHub renders. It counts any `[ ]`
shown outside code as an open step, so an owner message or a plan field that only mentions a
box would hold the PR. Every harness step that copies outside text into the body passes it
through `plain_brackets`. The rows under `## Manual Testing` never go through it.

The rewrite changes a bracket only where the gate counts it:

- `[ ]` with a space or tab inside, anywhere.
- `[]`, or a pair around any other blank, where it opens a line, a list item, a quote or a
  table cell. The gate counts `[]` there only after the Manual Testing section starts. A copied
  block can land there, so this reads every block that way.
- `[x]`, where it opens a list item. GitHub ticks it, and a ticked row can clear the section.

So `returns [] instead of null` stays true. Code stays as written, because the gate counts
nothing there (`md_scan.code_ranges`). The model-written summary sits before the section, so
its `[]` stays too, and so does a box that opens a row, because it may be a real step
(`plain_summary`).

Pass whole lines, after any cut and with their list or quote marks: a mark or a neighbor
line can decide what is code.

Round brackets are the one form that works. A backslash or an entity still renders as `[ ]`.
A zero-width character would travel along when the owner copies the text.
"""
from __future__ import annotations

import re
import sys
from bisect import bisect_right
from html import unescape
from html.entities import html5

from .md_scan import TABLE_RULE_RE, code_ranges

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
_LINK_TARGET = (r"""\([^\S\n]*(?:<[^<>\n]*>|[^\s()<>]*)(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?[^\S\n]*\)""")
_TICK = r"(?:x|&#(?:0*88|0*120|x0*58|x0*78);)"
# A link or image with no text shows no box. An escaped or entity bracket makes no link.
_LINK = rf"(?<!\\)\[(?:{_BLANK}*|x)\]{_LINK_TARGET}"
# A backslash before a bracket stays: `\(` shows as `(`, as `\[` shows as `[`.
_BOX = rf"{_OPEN}({_BLANK}*\\?|{_TICK}\\?){_CLOSE}"
_BOX_RE = re.compile(_BOX, re.I)
# Boxes glued together are judged as one: half a rewrite could turn `[][ ]` into a link.
_BOX_RUN_RE = re.compile(rf"(?:{_BOX})+", re.I)
_LINK_RE = re.compile(_LINK, re.I)
_ATTRS = r"""(?:\s+[a-z_:][\w:.-]*(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))?)*\s*/?>"""
# What starts a new line on the page, as the gate's reader sees it. An escaped `|` starts none.
_LINE_START_RE = re.compile(
    rf"\r\n?|\n|&(?:#0*1[03]|#x0*[ad]|NewLine);|(?<!\\)\||"
    rf"<(?:li|br|p|div|blockquote|td|th|dd|dt|summary)\b{_ATTRS}", re.I)
# What shows nothing between a line's start and its box: a comment, a tag, an image, an empty
# link, a footnote's label, a backslash and emphasis marks.
_UNSEEN_RE = re.compile(
    rf"<!--.*?-->|</?[a-z][a-z0-9-]*{_ATTRS}|!\[[^\]\n]*\]{_LINK_TARGET}|{_LINK}"
    r"|^\s*\[\^[^\]\n]+\]:|[\\*_~]", re.I | re.S)
_ONLY_MARKS_RE = re.compile(r"(?:[\s>]|(?:[-+]|#{1,6}|\d+[.)])(?=\s))*")
# GitHub ticks an `[x]` between a list marker or a raw `<li>` and a blank.
_ITEM = r"(?:[-*+]|\d{1,9}[.)])(?=\s)"
_ITEM_OPENS_RE = re.compile(rf"(?:^(?:[^\S\n]|>|{_ITEM})*{_ITEM}\s+|<li\b{_ATTRS}\s*)\\?\Z", re.I | re.M)
_BLANK_NEXT_RE = re.compile(rf"\s|\Z|{_BLANK_ENTITY}", re.I)
_TABLE_LINE_MARKS_RE = re.compile(rf"(?:[^\S\n]|>|{_ITEM})*")
# The box that opens a line, after any list, quote, heading or emphasis marks and tags. A box
# glued to it stays with it: `[ ]( )` would be a link, with no box left to hold on.
_STEP_BOX_RE = re.compile(
    rf"^(?:(?:[^\S\n]|[>*+\-#_~\\])|\d{{1,9}}[.)]|<[^<>\n]*>|{_BLANK_ENTITY})*((?:{_OPEN}(?:{_BLANK}*|x)\\?{_CLOSE})+)",
    re.I | re.M)


def plain_brackets(text: str) -> str:
    """`text` with every bracket pair the gate could count in round brackets. A second call
    changes nothing.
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
        out = _round_counted(out, empties=not keep_steps)
        pieces = {mark: iter(found) for mark, found in kept.items()}
        out = re.sub(f"`([{code_mark}{box_mark}])`", lambda m: next(pieces[m[1]]), out)
        if out == text:
            return out
        text = out


def _round_counted(text: str, empties: bool) -> str:
    """`text`, whose code is hidden, with each counted box in round brackets. `empties` is
    False for text before the Manual Testing section, where the gate counts no `[]`.
    """
    tables = _table_spans(text)
    starts = [0] + [m.end() for m in _LINE_START_RE.finditer(text)
                    if m[0] != "|" or any(a <= m.start() < b for a, b in tables)]

    def opens_line(at: int) -> bool:
        before = text[starts[bisect_right(starts, at) - 1]:at]
        return bool(_ONLY_MARKS_RE.fullmatch(unescape(_UNSEEN_RE.sub("", before))))

    def ticks_item(m: re.Match) -> bool:
        # the marker can sit alone on the line above
        above = text.rfind("\n", 0, max(text.rfind("\n", 0, m.start()), 0)) + 1
        return bool(_BLANK_NEXT_RE.match(text, m.end())
                    and _ITEM_OPENS_RE.search(text[above:m.start()]))

    def is_link(run: re.Match) -> bool:
        link = _LINK_RE.match(text, run.start())
        # a tag at the front of a block can turn Markdown off for all of it
        block = text[text.rfind("\n\n", 0, run.start()) + 1:run.start()]
        return bool(link) and link.end() > run.end() and "<" not in block

    def counted(run: re.Match) -> bool:
        if is_link(run):
            return False
        inside = [unescape(b[1]).rstrip("\\") for b in _BOX_RE.finditer(run[0])]
        if any(i and not i.strip(" \t") for i in inside):
            return True
        if inside[0].lower() == "x":
            return ticks_item(run)
        return bool(inside[0] or empties) and opens_line(run.start())

    return _BOX_RUN_RE.sub(
        lambda run: _BOX_RE.sub(r"(\1)", run[0]) if counted(run) else run[0], text)


def _table_spans(text: str) -> list[tuple[int, int]]:
    """The (start, end) of each table: the line above a `|---|` rule, down to a blank line."""
    lines, spans = text.splitlines(keepends=True), []
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    for i, line in enumerate(lines):
        rule = line[_TABLE_LINE_MARKS_RE.match(line).end():].rstrip("\r\n")
        if i and re.search(r"[|:]", rule) and TABLE_RULE_RE.fullmatch(rule):
            end = next((j for j in range(i, len(lines)) if not lines[j].strip(" \t>\r\n")), len(lines))
            spans.append((offsets[i - 1], offsets[end]))
    return spans
