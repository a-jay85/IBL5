"""The owner's request, read from the intent file bin/capture-intent writes.

This module is the only reader of `~/claude-plans/_intent/<branch>.md`. The file holds a
header line with a SHA-256 over the payload, then one line of JSON with the owner's typed
turns. Every failure (missing, unreadable, altered, wrong branch, over the byte cap) makes
`load` return None and the section builders return "", so every caller falls back to the
behavior it had before the file existed.

The PR body gets `pr_section` (a quoted copy with a provenance line). The second-reviewer
seat gets `seat_section`, read from the file and never from the PR body, so a hand-written
body section cannot reach the seat.
"""
from __future__ import annotations

import hashlib
import json
import os
import re

OWNER_REQUEST_CAP = 4_000
HEADER_RE = re.compile(r"^<!-- capture-intent v([12]) sha256=([0-9a-f]{64}) -->$")
# One or more `/`-separated parts, each starting with a letter or digit, so a
# branch like `t3/foo` maps to `_intent/t3/foo.md`. No empty part, no leading
# `/` or `.`, and the `..` check below keeps the path inside `_intent/`.
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*$")
PR_MARKER = "<!-- owner-request: harness-written -->"
HEADING = "## Owner request"

_MARKER_LINE_RE = re.compile("^" + re.escape(PR_MARKER) + r"[ \t]*$", re.M)

_HEADING_RE = re.compile(r"^## Owner request[ \t]*$", re.M)
_SUMMARY_RE = re.compile(r"^## Summary[ \t]*$", re.M)
_NEXT_SECTION_RE = re.compile(r"^## ", re.M)
# Based on `armable.FENCE_RE`, `_fence_step` and `_COMMENT_OPEN_RE`. bin/capture-intent loads
# this file by path, so it cannot import from the harness package. Unlike armable's pattern, this
# one reads a backtick run with another backtick later on the line as inline code, not a fence,
# and a marker indented four or more columns as code or as text of a nested list item.
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}(?!.*`)|~{3,})(.*)$")
_LIST_ITEM_RE = re.compile(r"^( *)(?:[-*+]|[0-9]{1,9}[.)])(?: +|$)")
# A thematic break such as `- - -`, which would otherwise read as a list item.
_BREAK_RE = re.compile(r"^ *(?:(?:- *){3,}|(?:\* *){3,}|(?:_ *){3,})$")
_ANY_HEADING_RE = re.compile(r" *#{1,6}(?: |$)")
_COMMENT_OPEN_RE = re.compile(r" {0,3}<!--")
# The begin marker of a harness-written block, right above the heading it opens.
_BLOCK_BEGIN_RE = re.compile(r"^<!-- [\w-]+:begin -->\s*\Z", re.M)
# The shape `pr_section` writes: heading, marker, one provenance line, then one quote per
# turn. Each quote opens with its `Message at` line, so any other blockquote ends the section.
_WRITTEN_RE = re.compile(
    r"## Owner request[ \t]*\n\n" + re.escape(PR_MARKER) + r"\n\n[^\n]+\n(?:\n+> \*\*Message at [^\n]*(?:\n>[^\n]*)*)+\n?")
# Closing lines that other harness steps append to the end of the body. They end a
# section of any other shape.
_CLOSING_RE = re.compile(
    r"^(?:<!-- backlog-closes:start -->|(?:Closes|Refs) (?:[\w.-]+/[\w.-]+)?#[0-9]+[ \t]*$)", re.M)
# Matched right below a `_WRITTEN_RE` match: a blank line, then a fence or a closing line.
_APPENDED_RE = re.compile(r"\n+(?: {0,3}(?:`{3}|~{3})|" + _CLOSING_RE.pattern + ")", re.M)


def intent_path(branch: str) -> str:
    return os.path.expanduser(f"~/claude-plans/_intent/{branch}.md")


def _valid_turn(turn) -> bool:
    if not isinstance(turn, dict):
        return False
    index, redactions, stripped = turn.get("index"), turn.get("redactions"), turn.get("stripped")
    return (isinstance(index, int) and not isinstance(index, bool)
            and isinstance(turn.get("timestamp"), str)
            and isinstance(turn.get("text"), str) and bool(turn["text"])
            and isinstance(redactions, int) and not isinstance(redactions, bool)
            and redactions >= 0
            and isinstance(stripped, list) and all(isinstance(s, str) for s in stripped))


def _valid_sessions(sessions) -> bool:
    return (isinstance(sessions, list) and bool(sessions)
            and all(isinstance(s, dict) and isinstance(s.get("session"), str)
                    and isinstance(s.get("thread"), (str, type(None)))
                    and s.get("source") in ("pick", "worktree", "firing") for s in sessions))


def load(branch: str, path: str | None = None) -> dict | None:
    """The verified payload for `branch`, or None on any failure.

    `path` reads a copy kept under another name.
    A v1 payload comes back with the v2 keys added: `sessions`, and `session` on each turn.
    """
    if not isinstance(branch, str) or not BRANCH_RE.match(branch) or ".." in branch:
        return None
    try:
        with open(path or intent_path(branch), encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError):
        return None
    lines = text.split("\n")
    if len(lines) < 2:
        return None
    m = HEADER_RE.match(lines[0])
    if not m:
        return None
    payload = lines[1]
    if hashlib.sha256(payload.encode()).hexdigest() != m.group(2):
        return None
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if data.get("version") not in (1, 2):
        return None
    if data["version"] != int(m.group(1)):
        return None
    if data.get("branch") != branch:
        return None
    if data["version"] == 1:
        if not isinstance(data.get("session"), str):
            return None
        data["sessions"] = [{"session": data["session"], "thread": None, "source": "pick"}]
    elif not _valid_sessions(data.get("sessions")):
        return None
    turns = data.get("turns")
    if not isinstance(turns, list) or not turns or not all(_valid_turn(t) for t in turns):
        return None
    if data["version"] == 1:
        for t in turns:
            t["session"] = data["session"]
    sids = {s["session"] for s in data["sessions"]}
    if not all(t.get("session") in sids for t in turns):
        return None
    total = sum(len(t["text"].encode()) for t in turns)
    if total > OWNER_REQUEST_CAP:
        return None
    return data


def fence_for(text: str) -> str:
    """A backtick fence longer than any backtick run inside `text`."""
    runs = re.findall(r"`+", text)
    return "`" * max(3, max((len(r) for r in runs), default=0) + 1)


def seat_section(branch: str) -> str:
    """The `## Owner request` block for the seat prompt; "" when there is no valid file."""
    data = load(branch)
    if data is None:
        return ""
    parts = []
    for turn in data["turns"]:
        fence = fence_for(turn["text"])
        parts.append(f"Message at {turn['timestamp']}:\n\n{fence}text\n{turn['text']}\n{fence}")
    return "## Owner request\n\n" + "\n\n".join(parts)


def _changes_sentences(turns) -> list[str]:
    tags = []
    for turn in turns:
        for tag in turn["stripped"]:
            if tag not in tags:
                tags.append(tag)
    redactions = sum(t["redactions"] for t in turns)
    out = []
    if tags:
        out.append("It removed " + " and ".join(f"`{t}`" for t in tags) + " blocks.")
    if redactions:
        out.append(f"It replaced {redactions} spans with [REDACTED] (an email address or a token).")
    return out


def pr_section(branch: str) -> str:
    """The marked `## Owner request` section for the PR body; "" when there is no valid file."""
    from .plain_brackets import plain_brackets  # local: bin/capture-intent loads this file alone

    data = load(branch)
    if data is None:
        return ""
    turns = data["turns"]
    v2 = data["version"] == 2
    if v2:
        labels = {"worktree": "made the worktree", "firing": "fired post-plan", "pick": "picked by hand"}
        parts = [f"session `{s['session']}` ({labels[s['source']]})"
                 + (f" in T3 thread `{s['thread']}`" if s["thread"] else "") for s in data["sessions"]]
        provenance = "The harness copied these messages with `bin/capture-intent` from " + " and ".join(parts) + "."
    else:
        provenance = (f"The harness copied these messages from session `{data['session']}` "
                      "with `bin/capture-intent`.")
    changes = _changes_sentences(turns)
    quoted = []
    for turn in turns:
        origin = f" (session `{turn['session'][:8]}`)" if v2 else ""
        lines = [f"> **Message at {turn['timestamp']}**{origin}", ">"]
        lines += [f"> {ln}" if ln else ">" for ln in turn["text"].split("\n")]
        quoted.append("\n".join(lines))
    written = "\n\n".join(quoted)
    plain = plain_brackets(written)
    if plain != written:
        changes.append("It changed square checkbox brackets to round ones, so the Manual "
                       "Testing gate counts no open step here.")
    if changes:
        provenance += (" The text below is the owner's typed text, byte for byte, "
                       "except for these changes. " + " ".join(changes))
    else:
        provenance += " The text below is the owner's typed text, byte for byte."
    return f"{HEADING}\n\n{PR_MARKER}\n\n{provenance}\n\n{plain}\n"


def _fence_step(line: str, opener: str | None) -> tuple[bool, str | None]:
    """Advance fence state by one line. `opener` is the open fence's run, or None.

    Returns (line is an opening or closing fence, new opener).
    """
    m = _FENCE_RE.match(line)
    if not m:
        return False, opener
    run = m.group(1)
    if opener is None:
        return True, run
    if run[0] == opener[0] and len(run) >= len(opener) and not m.group(2).strip():
        return True, None
    return False, opener


def _hidden_spans(body: str) -> list[tuple[int, int]]:
    """(start, end) offsets of each closed code fence and HTML comment block."""
    return _scan_blocks(body)[0]


def _scan_blocks(body: str) -> tuple[list[tuple[int, int]], bool]:
    """The spans `_hidden_spans` returns, and whether the code fences pair up cleanly.

    They do not when one is still open at the end, or when one holds or ends at a marker
    that reads as another block's opening line: one with an info string, or a longer run.

    An unclosed one gives no span. A comment block opens only on a line that starts with
    `<!--` outside a fence, and a fence marker inside a comment opens nothing. A list item
    ends at the first line indented less than its text, and so does a fence or comment
    inside it. A fence can open on the line of the item's own marker. `PR_MARKER` alone on a line closes no comment: it belongs to a section that
    was written below an unclosed one.
    """
    spans: list[tuple[int, int]] = []
    opener: str | None = None
    in_comment = False
    items: list[int] = []   # text column of each open list item, outermost first
    base = 0                # text column of the item that holds the open fence or comment
    para = False            # the line above is paragraph text
    clean = True
    start = offset = 0
    for line in body.split("\n"):
        end = offset + len(line)
        text = line.expandtabs(4)
        indent = len(text) - len(text.lstrip())
        lead = 0            # column where a fence may open: past the marker of a new item
        if text.strip() and indent < base:
            opener, in_comment, base = None, False, 0
        if not in_comment and opener is None and text.strip():
            opens = _COMMENT_OPEN_RE.match(text) or _FENCE_RE.match(text)
            rule = _BREAK_RE.match(text)
            item = None if rule else _LIST_ITEM_RE.match(text)
            # Text right below a paragraph continues it at any indent. Other lines do not.
            block = opens or rule or _ANY_HEADING_RE.match(text)
            if not para or block or item or text.lstrip().startswith(">"):
                items = [c for c in items if c <= indent]
            deep = indent >= (items[-1] if items else 0) + 4
            code = not para and not item and deep
            rest = (text[item.end():] if item else text).lstrip("> ")
            para = not block and not code and bool(rest) and not _ANY_HEADING_RE.match(rest)
            if item:
                items.append(item.end())
                while inner_item := _LIST_ITEM_RE.match(text[items[-1]:]):
                    items.append(items[-1] + inner_item.end())
                if not deep and _FENCE_RE.match(text[items[-1]:]):
                    base = lead = items[-1]
                    para = False
            elif opens:
                base = items[-1] if items else 0
        else:
            para = False
        comment = None if in_comment or opener is not None else _COMMENT_OPEN_RE.match(text)
        if in_comment and line == PR_MARKER:
            in_comment, base = False, 0
        elif in_comment or comment:
            if comment:
                start = offset
            in_comment = "-->" not in line
            if not in_comment:
                spans.append((start, end))
                base = 0
        else:
            inner = _FENCE_RE.match(text[base:]) if opener is not None else None
            if inner and inner.group(1).startswith(opener) and (
                    inner.group(1) != opener or inner.group(2).strip()):
                clean = False
            is_fence, opener = _fence_step(text[lead if opener is None else base:], opener)
            if is_fence and opener is not None:
                start = offset
            elif is_fence:
                spans.append((start, end))
                base = 0
        offset = end + 1
    return spans, clean and opener is None


def _find_visible(pattern: re.Pattern[str], body: str, pos: int = 0,
                  end: int | None = None) -> re.Match[str] | None:
    """The first match of `pattern` in body[pos:end] that no closed fence or comment hides."""
    spans = _hidden_spans(body)
    return next((h for h in pattern.finditer(body, pos, len(body) if end is None else end)
                 if not any(a < h.start() < b for a, b in spans)), None)


def _next_section(body: str, pos: int) -> int:
    """Where the next `## ` section starts, begin marker included; the body's end if none.

    A `## ` line inside a closed code fence or comment does not start a section.
    """
    nxt = _find_visible(_NEXT_SECTION_RE, body, pos)
    if not nxt:
        return len(body)
    begin = _BLOCK_BEGIN_RE.search(body[:nxt.start()], pos)
    return begin.start() if begin else nxt.start()


def _stands_where_placed(body: str, own: re.Match[str]) -> bool:
    """Whether `own` ends the first `## Summary`, as `upsert_owner_request` leaves it.

    Only the text above is read, so a fence that closes later hides nothing here. A body
    with no summary above the section passes: the section then went to the body's end.
    """
    above = body[:own.start()]
    s = _find_visible(_SUMMARY_RE, above)
    return s is None or _next_section(above, s.end()) == len(above)


def _pairs_below(body: str, pos: int) -> bool:
    """Whether the code fences from `pos` to the next `## ` line pair up cleanly."""
    nxt = _NEXT_SECTION_RE.search(body, pos)
    return _scan_blocks(body[pos:nxt.start() if nxt else len(body)])[1]


def _is_exposed_quote(body: str, own: re.Match[str]) -> bool:
    """Whether a stray fence above flipped the pairs and so shows a quoted section.

    The flip hides a `## ` line above the quote, and it leaves the quote's own closing line
    unpaired below. The last closing line above then opens the quote's block, with that
    block's text right below it. A blank line there reads as a finished block above the live
    section. All the signs are in the body itself, so every call gives the same answer.
    """
    above = [(a, b) for a, b in _hidden_spans(body)
             if b <= own.start() and not _COMMENT_OPEN_RE.match(body, a)]
    return (not _scan_blocks(body)[1] and not _pairs_below(body, own.end())
            and any(_NEXT_SECTION_RE.search(body, a, b) for a, b in above)
            and bool(body[above[-1][1]:above[-1][1] + 2].strip()))


def _closes_cleanly(body: str, own: re.Match[str]) -> bool:
    """Whether the fences pair up from hidden `own` down to the line that closes over it.

    Below a quote they do not, because the quote's own closing line is left over.
    """
    end = next(b for a, b in _hidden_spans(body) if a < own.start() < b)
    return _scan_blocks(body[own.end():end])[1]


def _stranded_section(body: str) -> re.Match[str] | None:
    """The harness-written section a stray code fence has closed over, or None.

    A later code block's marker can close an unbalanced fence above the section and so
    hide it. A section quoted in a fence looks much the same, so these signs tell them apart:

    - `upsert_owner_request` writes a blank line above the section it places.
    - It places the section at the end of `## Summary`. Fences between it and the next
      `## ` line pair up. Below a quote, the quote's own closing line is left over.
    - The text below pairs up cleanly when it is parsed from there with no fence open,
      either to the body's end or to the line that closed over the section.

    Some quotes are the same text as a hidden section, for example one with a lone fence
    further down. Those count as hidden, because a wrong "quote" answer leaves the old
    request in the body beside a second copy. A copy in plain sight that stands where
    `upsert_owner_request` puts it is the live one, and then every hidden copy is a quote.
    """
    spans, balanced = _scan_blocks(body)
    likely = None
    placed = None
    for own in _WRITTEN_RE.finditer(body):
        if own.start() and body[own.start() - 1] != "\n":
            continue
        span = next(((a, b) for a, b in spans if a < own.start() < b), None)
        if span and (_COMMENT_OPEN_RE.match(body, span[0])
                     or not body.endswith("\n\n", 0, own.start())):
            continue
        nxt = _NEXT_SECTION_RE.search(body, own.end())
        # With every fence in the body closed, no stray one shows a copy in plain sight.
        paired = balanced and not span or _pairs_below(body, own.end())
        in_place = _stands_where_placed(body, own)
        if in_place and paired:
            if not span:
                return None
            placed = placed or own
        elif span and not likely:
            clean = (_scan_blocks(body[own.end():])[1]
                     or _scan_blocks(body[own.end():span[1]])[1])
            # The section may have ended the body when it was placed, with fences added
            # below it since. Then no `## ` line follows, or an appended line comes next.
            # The line that closed over it then opens a block, with that block's text right
            # below. Where all fences pair up and it has none, it is a quote's closing line.
            opens = not balanced or body[span[1]:span[1] + 2].strip()
            at_end = opens and (not nxt or _APPENDED_RE.match(body, own.end()))
            if (in_place or paired) and clean or in_place and at_end:
                likely = own
    return placed or likely


def upsert_owner_request(body: str, section: str) -> str:
    """Place `section` at the end of `## Summary`, replacing any harness-written copy.

    With an empty `section`, a marked (harness-written) section is removed and an unmarked
    one is kept as it is. A second call with the same arguments returns the same body,
    unless removal leaves a quote that reads the same as a hidden section
    (see `_stranded_section`).
    Removal takes only what `pr_section` wrote. A section of any other shape runs to the
    next heading or the first closing line. A copy that a stray fence hides is replaced
    where it stands. Removal repeats until no harness-written copy is left. It keeps a quote
    that a stray fence brought into plain sight. Once a pass finds the live section in plain
    sight, a hidden copy with a closing line left over below it is a quote and stays.
    """
    own, in_sight = _stranded_section(body), False
    out = _upsert_once(body, section, own)
    while not section and out != body:
        in_sight = in_sight or own is None
        body, own = out, _stranded_section(out)
        if in_sight and own and not _closes_cleanly(body, own):
            break
        out = _upsert_once(body, section, own)
    return out


def _upsert_once(body: str, section: str, own: re.Match[str] | None) -> str:
    """One pass of `upsert_owner_request`: it replaces or removes a single copy.

    `own` is the hidden section to act on, if there is one.
    """
    if own:
        head, rest = body[:own.start()], body[own.end():]
        if section:
            return head + section.rstrip("\n") + "\n" + rest
        return head.rstrip("\n") + "\n\n" + rest.lstrip("\n")
    m = _find_visible(_HEADING_RE, body)
    if m:
        end = _next_section(body, m.end())
        if section or _find_visible(_MARKER_LINE_RE, body, m.end(), end):
            own = _WRITTEN_RE.match(body, m.start()) or _find_visible(_CLOSING_RE, body, m.end(), end)
            if own:
                if not section and own.re is _WRITTEN_RE and _is_exposed_quote(body, own):
                    return body
                end = own.end() if own.re is _WRITTEN_RE else own.start()
            rest = body[end:].lstrip("\n")
            head = body[:m.start()].rstrip("\n")
            if rest:
                body = head + "\n\n" + rest if head else rest
            else:
                body = head + "\n"
    if not section:
        return body
    s = _find_visible(_SUMMARY_RE, body)
    cut = _next_section(body, s.end()) if s else len(body)
    pre = body[:cut].rstrip("\n") + "\n\n" if body[:cut].strip() else ""
    body = pre + body[cut:]
    cut = len(pre)
    return body[:cut] + section.rstrip("\n") + "\n\n" + body[cut:]
