"""Which parts of a Markdown text GitHub shows as code.

`scan_unfenced` reads the block structure and `code_ranges` adds the code spans. The Manual
Testing gate counts no box inside code, so `code_ranges` errs one way only: where this reader
cannot tell, the text is not code. An unclosed fence and an unmatched backtick are not code.
"""
from __future__ import annotations

import functools
import re

# A backtick run whose info string holds a backtick is inline code, not a fence.
_FENCE_OPEN_RE = re.compile(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})")
_FENCE_CLOSE_RE = re.compile(r" {0,3}(`{3,}|~{3,}) *$")
_LIST_MARKER_RE = re.compile(r" {0,3}(?:[-*+]|(\d{1,9})[.)])(?=( +)[^ ]| *$)")
_THEMATIC_BREAK_RE = re.compile(r" {0,3}([-*_])(?: *\1){2,} *$")
_ATX_HEADING_RE = re.compile(r" {0,3}#{1,6}(?: |$)")
# HTML blocks that run to their own end text, through blank lines: (opener, end).
_HTML_TO_END = tuple((re.compile(" {0,3}" + o, re.I), re.compile(e, re.I)) for o, e in (
    (r"<!--", r"-->"), (r"<\?", r"\?>"), (r"<!\[(?-i:CDATA)\[", r"\]\]>"),
    (r"<!(?-i:[A-Z])", r">"),
    (r"<(?:script|pre|style|textarea)(?=[ >]|$)", r"</(?:script|pre|style|textarea)>")))
# HTML blocks that end at a blank line: a block-level tag, or any whole tag on its own line.
_HTML_TAG_BLOCK_RE = re.compile(
    r" {0,3}</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    r"colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|"
    r"frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|"
    r"noframes|ol|optgroup|option|p|param|section|source|summary|table|tbody|td|tfoot|th|"
    r"thead|title|tr|track|ul)(?=[ >]|/>|$)", re.I)
_HTML_LONE_TAG_RE = re.compile(
    r""" {0,3}<(?:[a-z][a-z0-9-]*(?: +[a-z_:][a-z0-9_.:-]*"""
    r"""(?: *= *(?:[^ "'=<>`]+|'[^']*'|"[^"]*"))?)* */?|/[a-z][a-z0-9-]* *)> *$""", re.I)
_SETEXT_RE = re.compile(r" {0,3}(?:=+|-+) *$")
_QUOTE_RE = re.compile(r" {0,3}> ?")
# Lines as GitHub splits them. str.splitlines also breaks on form feeds and U+2028.
_MD_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")


def scan_unfenced(body: str) -> tuple[list[tuple[int, str]], int]:
    """(lines, append_at): the (offset, text) of each line of `body` outside a fenced
    code block and outside an HTML block that hides text, and where to append.
    `append_at` is len(body), or the start of a top-level fence or HTML block that never
    closes: text put after that line would be hidden, on GitHub and from the next run.
    """
    lines, append_at, _, _ = _scan_blocks(body)
    return lines, append_at


def _scan_blocks(body: str) -> tuple[list[tuple[int, str]], int, list[tuple[int, int]],
                                     list[list[tuple[int, str]]]]:
    """(lines, append_at, code, paras): `scan_unfenced`'s pair, the (start, end) of each code
    block, and each paragraph or heading as its lines' (offset, text) without the markers.

    Follows the CommonMark block rules (match the open containers, then open new blocks),
    because a guess at any one of them turns body text into a fence or a fence into text.
    """
    code_blocks: list[tuple[int, int]] = []
    paras: list[list[tuple[int, str]]] = []
    is_code = False  # the open block shows its text as code once it closes
    lines: list[tuple[int, str]] = []
    open_: list[int] = []  # open containers, outermost first: item content width, 0 a quote
    bare = False  # the innermost item is still empty: a blank line ends it
    para = False  # the line above is paragraph text
    closes = None  # tells whether a line ends the open fence or HTML block
    tag_block = False  # in an HTML block that a blank line ends; it hides nothing
    block_at = pos = 0
    for line in _MD_LINE_RE.findall(body):
        raw = line.rstrip("\r\n")
        rest = raw.expandtabs(4)
        start, pos = pos, pos + len(line)
        blank = not rest.strip()
        kept = 0
        for width in open_:
            if width == 0:
                quote = _QUOTE_RE.match(rest)
                if not quote:
                    break
                rest = rest[quote.end():]
            elif rest[:width].strip() or (blank and bare and kept == len(open_) - 1):
                break
            else:
                rest = rest[width:]
            kept += 1
        same = kept == len(open_)
        blank = not rest.strip()
        if closes and same:
            if closes(rest):
                closes = None
                if is_code:
                    code_blocks.append((block_at, start + len(raw)))
            continue
        closes = None
        tag_block = tag_block and same and not blank
        if tag_block:
            lines.append((start, raw))
            continue

        new: list[int] = []
        in_para = para and same
        leaf = False  # the line is a whole block that no paragraph text follows
        bare = bare and same and blank
        while not blank and not rest.startswith("    "):
            if quote := _QUOTE_RE.match(rest):
                new.append(0)
                rest = rest[quote.end():]
            elif opener := _FENCE_OPEN_RE.match(rest):
                closes, leaf = functools.partial(_closes_fence, opener.group(1)), True
                # GitHub draws a `math` fence as a formula, which is text to the gate
                is_code = not re.match(r"math\b", rest[opener.end():].strip(), re.I)
            elif end := next((e for o, e in _HTML_TO_END if o.match(rest)), None):
                is_code = False
                closes, leaf = None if end.search(rest) else end.search, True
            elif _HTML_TAG_BLOCK_RE.match(rest) or (
                    not in_para and _HTML_LONE_TAG_RE.match(rest)):
                tag_block = leaf = True
            elif (_ATX_HEADING_RE.match(rest) or (in_para and _SETEXT_RE.match(rest))
                  or _THEMATIC_BREAK_RE.match(rest)):
                leaf = True
            elif ((marker := _LIST_MARKER_RE.match(rest))
                  # an empty item, or a number other than 1, cannot interrupt a paragraph
                  and not (in_para and not (marker.group(2)
                                            and int(marker.group(1) or 1) == 1))):
                gap = len(marker.group(2) or "")
                # 5+ spaces after the marker: indented code, one column in
                new.append(marker.end() + (gap if 1 <= gap < 5 else 1))
                rest = rest[new[-1]:]
                bare = not gap
            else:
                break
            in_para = False
            if leaf:
                break
            blank = not rest.strip()
        lazy = para and not same and not new and not leaf and not blank
        if not lazy:  # a lazy line continues the paragraph above
            open_[kept:] = new
            code = rest.startswith("    ") and not in_para
            para = not (leaf or blank or code)
            if code and not blank:
                code_blocks.append((start, start + len(raw)))
        if para or (leaf and not closes and not tag_block):
            text = _tail(raw, rest)
            if lazy or in_para and not leaf:
                paras[-1].append((start + len(raw) - len(text), text))
            else:
                paras.append([(start + len(raw) - len(text), text)])
        if closes:
            block_at = start
        else:
            lines.append((start, raw))
    return lines, block_at if closes and not open_ else len(body), code_blocks, paras


def _tail(raw: str, rest: str) -> str:
    """The end of `raw` that `rest`, its tab-expanded end, was cut from."""
    skip = len("".join(raw.split())) - len("".join(rest.split()))
    at = 0
    while skip:
        skip -= not raw[at].isspace()
        at += 1
    return raw[at:]


def _closes_fence(run: str, text: str) -> bool:
    closer = _FENCE_CLOSE_RE.match(text)
    return bool(closer) and closer.group(1).startswith(run)


# A footnote's indented lines are text, and a definition whose label holds a backtick can take
# that backtick out of a `[text][label]` anywhere.
_UNSURE_RE = re.compile(r"^[ \t>]*(?:[-*+][ \t]+|\d{1,9}[.)][ \t]+)*"
                        r"\[(?:\^[^\]\n]*|[^\]\n]*`[^\n]*)\]:", re.M)
_TABLE_RULE_RE = re.compile(r"[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
_CELL_RE = re.compile(r"(?:\\.|[^|\n\\]|\\(?=\n))+")
_CODE_TAG_RE = re.compile(r"<code>[^<>`$\\]*</code>", re.I)
# A tag or `<url>` that ends before any backtick, so it can hide none. The text of these
# tags is not Markdown, so they stay out.
_WHOLE_TAG_RE = re.compile(
    r"""</?(?!(?:script|style|textarea|title|xmp|iframe|noembed|noframes|plaintext)\b)"""
    r"""[a-z][a-z0-9-]*(?:\s+[a-z_:][\w:.-]*(?:="[^"<>`]*")?)*\s*/?>|<https?://[^\s<>`]*>""", re.I)
_URL_RE = re.compile(r"(?:[a-z][a-z0-9+.-]*://|www\.|mailto:|xmpp:)[^\s<]*", re.I)
_LINK_TARGET_RE = re.compile(r"\]\([^()`\\]*\)")
_INLINE_RE = re.compile(r"\\.|`+|<(?=[a-z/!?])|\]\(|(?:[a-z][a-z0-9+.-]*://|www\.|mailto:|xmpp:)",
                        re.I | re.S)


def _code_spans(text: str) -> list[tuple[int, int]]:
    """The (start, end) of each code span in one paragraph. It stops at the first tag, link or
    bare URL that may take a backtick for itself."""
    spans, pos = [], 0
    while m := _INLINE_RE.search(text, pos):
        at, token = m.start(), m[0]
        if token[0] == "\\":
            pos = m.end() if token[1] in "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~" else at + 1
        elif token[0] == "`":
            close = re.compile(rf"(?<!`)`{{{len(token)}}}(?!`)").search(text, m.end())
            pos = close.end() if close else m.end()
            # GitHub draws $`a`$ as a formula, which is text to the gate
            if close and not (text[:at].endswith("$") and text.startswith("$", pos)):
                spans.append((at, pos))
        elif token == "<" and (tag := _CODE_TAG_RE.match(text, at)):
            pos = tag.end()
            spans.append((at, pos))
        else:
            whole = {"<": _WHOLE_TAG_RE, "](": _LINK_TARGET_RE}.get(token, _URL_RE).match(text, at)
            if not whole or "`" in whole[0]:
                break
            pos = whole.end()
    return spans


# A definition is no paragraph, so the `---` under one is text and not a heading's underline.
_DEFINITION_RE = re.compile(r"^[ \t>*+\-\d.)]*\[[^\]]+\]:", re.M)
_UNDERLINE_RE = re.compile(r"^[ \t>*+\-\d.)]*(?:=+|-+)[ \t]*$", re.M)


def code_ranges(text: str) -> list[tuple[int, int]]:
    """The (start, end) of each piece of `text` that GitHub shows as code, in order."""
    if _UNSURE_RE.search(text) or _DEFINITION_RE.search(text) and _UNDERLINE_RE.search(text):
        return []
    _, _, ranges, paras = _scan_blocks(text)
    for para in paras:
        joined, starts = "", []
        for offset, line in para:
            starts.append((len(joined), offset))
            joined += line + "\n"

        def source(at: int) -> int:
            base, offset = next(s for s in reversed(starts) if s[0] <= at)
            return offset + at - base

        # a definition takes its title's backticks along, and it may end on any line
        spans = [] if _DEFINITION_RE.match(joined) else _code_spans(joined)
        if spans and any(_TABLE_RULE_RE.match(line) for _, line in para[1:]):
            # a table cell ends at its `|`, even between two backticks
            cells = {(cell.start() + s, cell.start() + e)
                     for cell in _CELL_RE.finditer(joined)
                     for s, e in _code_spans(cell[0])}
            spans = [s for s in spans if s in cells]
        ranges += [(source(s), source(e - 1) + 1) for s, e in spans]
    return sorted(ranges)
