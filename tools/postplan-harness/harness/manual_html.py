"""Read a PR body's Manual Testing section the way GitHub shows it.

Every Manual Testing reader (armable condition (1), cifix_ship, bin/lib/pr-armable.sh,
bin/check-pr-manual-testing) renders the body with GitHub's Markdown API, or takes the
posted `bodyHTML`, and reads the HTML here with one stdlib `HTMLParser`. GitHub's
renderer decides what a reader sees, so fences, HTML blocks, comments, setext and
indented headings need no Markdown parser of our own.

Stdlib only, and no import from `harness`: shell callers run this file by path
(`python3 tools/postplan-harness/harness/manual_html.py classify ...`).

The window runs from each `<h2>` whose text starts with "Manual Testing" (not inside a
blockquote or list item) to the next top-level `<h1>`/`<h2>`. A heading nested in
`<details>` or a quote stays inside the section. An open box before or after the section holds too. Fail closed: a failed render, or a raw
`## Manual Testing` line outside an HTML comment whose text the HTML never shows, is
`HELD render-failed`. A heading quoted in a fence shows as code, so it reads as no section.

Offline seam: `IBL5_MANUAL_HTML_FIXTURES=<dir>` reads `<dir>/<sha256(body)>.html`, then
the packed `<dir>/bundle.json.gz`, and never calls the network. `IBL5_MANUAL_HTML_RECORD=<dir>` renders live and writes each
result there (record_manual_html_fixtures.py), using `IBL5_MANUAL_HTML_RECORD_GH` (the
real gh) so a test's `GH_CMD` stub cannot spoil a recording. Empty values mean "not set".
"""
from __future__ import annotations

import argparse
import functools
import gzip
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Optional, Sequence

REPO = "a-jay85/IBL5"
_CLOSING_HEADINGS = ("h1", "h2")
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
# Tags whose text a reader does not take as a step or as the sentinel: code, and
# struck-through text. `pre` holds `code`, so it is covered too.
_LITERAL = {"pre", "code"}
_STRUCK = {"del", "s", "strike"}
# A rendered line that opens with list markers and then `[ ]` reads as an open step, even
# where GitHub drew it as text (a continuation line after a <br>, a nested marker).
_OPEN_TEXT_RE = re.compile(r"^[ \t>]*(?:(?:[-*+]|\d+[.)])[ \t]+)*\[\s*\]")
# Before the first section a bare `[]` opens table cells and prose (`| null | [] |`), and no
# box is there to tick, so only `[ ]` with blank space inside counts.
_OPEN_BEFORE_RE = re.compile(_OPEN_TEXT_RE.pattern.replace(r"\[\s*\]", r"\[\s+\]"))
# Mid-line, a `[ ]` with blank space inside still reads as an open box to a person
# (`- **Row 2** [ ] check by hand`). A bare `[]` there is too common in prose to count.
_OPEN_MIDLINE_RE = re.compile(r"\[[ \t]+\]")
_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
# Rendered plain text that still shows heading marks means GitHub drew the heading as text
# (it followed an HTML block with no blank line), so the reader lost it.
_SHOWN_HEADING_RE = re.compile(r"(?m)^[ \t>]*#{1,6}[ \t]+Manual Testing|^[ \t>]*Manual Testing[^\n]*\n[ \t>]*(?:=+|-+)[ \t]*$")
RAW_HEADING_RE = re.compile(r"(?m)^ {0,3}#{1,2}[ \t]+Manual Testing|^Manual Testing[^\n]*\n {0,3}(?:=+|-+)[ \t]*$")

SENTINEL_RE = re.compile(r"^\s*No manual testing needed", re.IGNORECASE)
_RAW_SENTINEL_RE = re.compile(r"(?mi)^[ \t]*No manual testing needed")
# Comments as GitHub hides them: one that opens a line runs to its close (or the end), and a
# mid-line one hides text only when it closes. A lone mid-line `<!--` hides nothing.
_HIDDEN_COMMENT_RE = re.compile(r"(?m)^ {0,3}<!--(?s:.*?)(?:-->|\Z)|<!--(?s:.*?)-->")
# The gate-backtest state lives in a hidden comment, so no rendered text shows a change to it.
_STATE_COMMENT_RE = re.compile(r"<!--\s*gate-backtest-state:.*?-->", re.S)
# Tail-clause AND gate. Strips the sentinel prefix plus any hyphen / en-dash / em-dash
# run to isolate the tail.
SENTINEL_PREFIX_RE = re.compile(r"^\s*No manual testing needed\s*[—–-]*\s*", re.IGNORECASE)
# (tail keyword, required changed-file pattern). Each named type needs one matching file.
TAIL_TYPE_RULES = (
    (re.compile(r"\b(e2e|playwright)\b", re.IGNORECASE), re.compile(r"^ibl5/tests/e2e/.*\.spec\.ts$")),
    (re.compile(r"\b(unit|phpunit)\b", re.IGNORECASE), re.compile(r"^ibl5/tests/.*Test\.php$")),
    (re.compile(r"\bintegration\b", re.IGNORECASE), re.compile(r"^ibl5/tests/DatabaseIntegration/")),
)


def tail_clause_ok(sentinel: str, changed_files: Optional[Sequence[str]]) -> bool:
    """True when every test type the sentinel's tail names has a matching changed file.

    An empty or None `changed_files` skips the check (callers that cannot supply a list).
    """
    if not changed_files:
        return True
    tail = SENTINEL_PREFIX_RE.sub("", sentinel, count=1)
    for keyword_re, file_re in TAIL_TYPE_RULES:
        if keyword_re.search(tail) and not any(file_re.search(f) for f in changed_files):
            return False
    return True


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[str] = []
        self._window = False
        self._heading_tag: Optional[str] = None
        self._heading_text = ""
        self._window_before: Optional[bool] = None
        self._await_strong = False
        self._li_pending = False
        self._p_text: Optional[str] = None
        self._literal = 0
        self._struck = 0
        self._line_start = False
        self.mt_seen = False
        self.heading_shown_as_text = False
        self.key: list[str] = []
        self.section_found = False
        self.open_boxes = 0
        # Open boxes after a top-level h1/h2 ended the window. A new heading inside the
        # section must not hide a step a person still has to do, so these hold too.
        self.open_after = 0
        # Open boxes before the first Manual Testing section (all of them when there is
        # none). A box under a near-miss heading such as `### Manual Testing` lands here.
        self.open_before = 0
        # (ticked_rows, len(paragraphs)) where each Manual Testing section opens, so each
        # section is judged alone: one section's rows or sentinel cannot clear another.
        self.starts: list[tuple[int, int]] = []
        self.ticked_rows = 0
        self.boxes = 0
        self.paragraphs: list[str] = []
        self.text: list[str] = []

    # stack holds open non-void tags; GitHub's heading wrapper div is pushed as "div.mh"
    # and ignored for depth, so a top-level heading inside it still counts as depth 0.
    def _depth(self) -> int:
        return sum(1 for t in self._stack if t != "div.mh")

    def _top_level_item(self) -> bool:
        return [t for t in self._stack if t != "div.mh"] in (["ul", "li"], ["ul", "li", "p"])

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag in _CLOSING_HEADINGS:
            # A top-level h1/h2 closes the window only once its text is known: a heading
            # with no text shows nothing, so the boxes after it still read as this section.
            self._window_before = self._window if self._depth() == 0 else None
            if self._depth() == 0:
                self._window = False
            self._heading_tag, self._heading_text = tag, ""
        if self._window and tag == "input" and attr.get("type") == "checkbox":
            self._li_pending = False
            self._line_start = False
            self.boxes += 1
            self.key.append("[x]" if "checked" in attr else "[ ]")
            if "checked" in attr:
                self._await_strong = self._top_level_item()
            else:
                self.open_boxes += 1  # checkbox
        elif not self._window and tag == "input" and attr.get("type") == "checkbox":
            # The box took the line start, so a `[]` in the row's own text is not a second box.
            self._li_pending = self._line_start = False
            if "checked" not in attr:
                self._count_outside(1)
        elif self._await_strong:
            if tag == "strong":
                self.ticked_rows += 1
            self._await_strong = False
        if self._window:
            for name in ("href", "src"):
                if attr.get(name):
                    self.key.append(f"<{name}={attr[name]}>")
        if tag in _LITERAL:
            self._literal += 1
        if tag in _STRUCK:
            self._struck += 1
        if tag in ("li", "br", "p", "div", "blockquote", "td", "th", "dd", "dt", "summary"):
            self._line_start = True
        if tag == "li":
            self._li_pending = True
        # The sentinel counts only from a plain top-level paragraph.
        if tag == "p" and self._window and self._depth() == 0:
            self._p_text = ""
        if tag == "div" and "markdown-heading" in (attr.get("class") or ""):
            self._stack.append("div.mh")
        elif tag not in _VOID:
            self._stack.append(tag)

    def handle_endtag(self, tag):
        if tag == self._heading_tag:
            if self._window_before and not self._heading_text.strip():
                self._window = True
            quoted = bool({"blockquote", "li"} & set(self._stack))
            if tag == "h2" and not quoted and self._heading_text.strip().startswith("Manual Testing"):
                self._window = True
                self.section_found = True
                self.starts.append((self.ticked_rows, len(self.paragraphs)))
            self._heading_tag = None
        if tag in _LITERAL and self._literal:
            self._literal -= 1
        if tag in _STRUCK and self._struck:
            self._struck -= 1
        if tag == "p" and self._p_text is not None:
            self.paragraphs.extend(" ".join(line.split()) for line in self._p_text.split("\n"))
            self._p_text = None
        names = (tag, tag + ".mh")
        if any(n in self._stack for n in names):
            while self._stack.pop() not in names:
                pass

    def handle_data(self, data):
        if "Manual Testing" in data:
            self.mt_seen = True
            if not self._literal and not self._heading_tag and _SHOWN_HEADING_RE.search(data):
                self.heading_shown_as_text = True
        if self._heading_tag:
            self._heading_text += data
        if not self._window:
            if not self._literal:
                self._count_outside(self._open_text(data))
            elif data.strip():
                # Code took the line start, so a `[]` right after it is not a box.
                self._li_pending = self._line_start = self._await_strong = False
            return
        self.text.append(data)
        self.key.append(data)
        if self._p_text is not None:
            # Code or struck text that opens a line taints it, so the sentinel cannot start
            # after it. Struck text is dropped; code text stays for the tail-clause check.
            if (self._struck or self._literal) and data.strip() and not self._p_text.rsplit("\n", 1)[-1].strip():
                self._p_text += "\x00"
            if not self._struck:
                self._p_text += data
        if self._literal:
            if data.strip():
                self._li_pending = self._line_start = self._await_strong = False
            return
        self.open_boxes += self._open_text(data)

    def _count_outside(self, n: int) -> None:
        """Count open boxes outside a section: before the first one, or after one ended."""
        if self.section_found:
            self.open_after += n
        else:
            self.open_before += n

    def _open_text(self, data) -> int:
        """How many rendered lines in `data` read as an open step."""
        found = 0
        open_re = _OPEN_TEXT_RE if self.section_found else _OPEN_BEFORE_RE
        for i, line in enumerate(data.split("\n")):
            if i:
                self._line_start = True
            if not line.strip():
                continue
            if ((self._line_start or self._li_pending) and open_re.match(line)) \
                    or _OPEN_MIDLINE_RE.search(line):
                found += 1
            self._line_start = False
        if data.strip():
            self._li_pending = False
            self._await_strong = False
        return found


@dataclass(frozen=True)
class ManualInputs:
    render_ok: bool
    section_found: bool
    open_boxes: int
    ticked_rows: int
    sentinel: Optional[str]
    section_text: str
    boxes: int
    # Section text with each box's state and each link target in place, so a moved tick
    # or a changed link changes the key.
    key_text: str = ""
    # Open boxes later in the body, after a top-level h1/h2 ended the section.
    open_after: int = 0
    # (ticked rows, sentinel or None) for each Manual Testing section, in body order.
    sections: tuple = ()
    # Open boxes before the first Manual Testing section.
    open_before: int = 0

    @property
    def section_key(self) -> tuple:
        return (self.section_found, self.open_boxes, self.ticked_rows, self.sentinel, self.section_text,
                self.key_text, self.open_after, self.open_before, self.sections)

    def per_section(self) -> tuple:
        return self.sections or ((self.ticked_rows, self.sentinel),)


def _gh_argv() -> list[str]:
    return shlex.split(os.environ.get("GH_CMD") or "gh")


def render_markdown(body: str) -> Optional[str]:
    """GitHub's HTML for `body`, or None when the render failed or no fixture exists."""
    key = hashlib.sha256(body.encode("utf-8")).hexdigest()
    record = os.environ.get("IBL5_MANUAL_HTML_RECORD")
    fixtures = os.environ.get("IBL5_MANUAL_HTML_FIXTURES")
    if fixtures and not record:
        return fixture_html(fixtures, key)
    payload = json.dumps({"text": body, "mode": "gfm", "context": REPO})
    # A recording run renders with the real gh even where a test stubs GH_CMD or PATH.
    gh = shlex.split(os.environ.get("IBL5_MANUAL_HTML_RECORD_GH") or "gh") if record else _gh_argv()
    try:
        proc = subprocess.run(gh + ["api", "markdown", "--input", "-"],
                              input=payload, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    # An empty render comes back as "": inputs_for decides whether the body warranted it.
    if record:
        out = Path(record) / f"{key}.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(proc.stdout, encoding="utf-8")
    return proc.stdout


BUNDLE_NAME = "bundle.json.gz"


@functools.lru_cache(maxsize=4)
def _bundle(directory: str) -> dict:
    try:
        with gzip.open(Path(directory) / BUNDLE_NAME, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def fixture_html(directory: str, key: str) -> Optional[str]:
    """A recorded render: a loose `<key>.html` first, then the packed bundle, else None."""
    try:
        return (Path(directory) / f"{key}.html").read_text(encoding="utf-8")
    except OSError:
        pass
    html = _bundle(str(directory)).get(key)
    return html if isinstance(html, str) else None


def pack_fixtures(directory: Path) -> int:
    """Fold every loose `<key>.html` into the bundle, delete them, and return the count.

    One gzip file keeps the PR diff small: the reviewer seat degrades on a large diff.
    """
    data = dict(_bundle(str(directory)))
    loose = sorted(directory.glob("*.html"))
    for f in loose:
        data[f.stem] = f.read_text(encoding="utf-8")
    blob = json.dumps(data, sort_keys=True, ensure_ascii=False, indent=0).encode("utf-8")
    (directory / BUNDLE_NAME).write_bytes(gzip.compress(blob, compresslevel=9, mtime=0))
    for f in loose:
        f.unlink()
    _bundle.cache_clear()
    return len(data)


_PR_QUERY = ('query($number:Int!){repository(owner:"a-jay85",name:"IBL5")'
             '{pullRequest(number:$number){body bodyHTML}}}')


def fetch_pr(number: int) -> Optional[tuple[str, str]]:
    """(body, bodyHTML) of a posted PR from one GraphQL call, or None on any failure."""
    try:
        proc = subprocess.run(_gh_argv() + ["api", "graphql", "-f", f"query={_PR_QUERY}",
                                            "-F", f"number={number}"],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    try:
        pr = json.loads(proc.stdout)["data"]["repository"]["pullRequest"]
        if not isinstance(pr["body"], str) or not isinstance(pr["bodyHTML"], str):
            return None
        return pr["body"], pr["bodyHTML"]
    except (ValueError, KeyError, TypeError):
        return None


def _failed() -> ManualInputs:
    return ManualInputs(render_ok=False, section_found=False, open_boxes=0, ticked_rows=0,
                        sentinel=None, section_text="", boxes=0)


def inputs_for(body: str, html: Optional[str] = None) -> ManualInputs:
    """The Manual Testing fields GitHub shows for `body` (rendered unless `html` is given)."""
    body = body or ""
    if not body.strip():
        return ManualInputs(render_ok=True, section_found=False, open_boxes=0, ticked_rows=0,
                            sentinel=None, section_text="", boxes=0)
    if html is None:
        html = render_markdown(body)
    if html is not None and not html.strip() and not _COMMENT_RE.sub("", body).strip():
        # A body of only HTML comments renders to nothing: no section, not a failure.
        return ManualInputs(render_ok=True, section_found=False, open_boxes=0, ticked_rows=0,
                            sentinel=None, section_text="", boxes=0)
    if html is None or not html.strip():
        return _failed()
    r = _Reader()
    r.feed(html)
    r.close()
    # Fail closed when the render lost a heading. Either GitHub printed its marks as plain
    # text (any Manual Testing heading, even with another section found), or a raw heading
    # outside a comment left no "Manual Testing" text anywhere in the HTML.
    lost = r.heading_shown_as_text or (
        RAW_HEADING_RE.search(_COMMENT_RE.sub("", body)) and not r.section_found and not r.mt_seen)
    # The sentinel also needs a raw line that opens with it. Markup that draws nothing
    # (an empty image or link, a <br>, an empty tag) cannot make a later word the start.
    raw_sentinel = bool(_RAW_SENTINEL_RE.search(_HIDDEN_COMMENT_RE.sub("", body)))

    def first_sentinel(paras: list[str]) -> Optional[str]:
        found = next((p for p in paras if SENTINEL_RE.match(p)), None)
        return found if raw_sentinel else None

    sentinel = first_sentinel(r.paragraphs)
    ends = r.starts[1:] + [(r.ticked_rows, len(r.paragraphs))]
    sections = tuple((t1 - t0, first_sentinel(r.paragraphs[p0:p1]))
                     for (t0, p0), (t1, p1) in zip(r.starts, ends))
    return ManualInputs(render_ok=not lost, section_found=r.section_found, open_boxes=r.open_boxes,
                        ticked_rows=r.ticked_rows, sentinel=sentinel,
                        section_text=" ".join("".join(r.text).split()), boxes=r.boxes,
                        key_text=" ".join("".join(r.key).split()), open_after=r.open_after,
                        sections=sections, open_before=r.open_before)


def verdict(inp: ManualInputs, changed_files: Optional[Sequence[str]] = None) -> tuple[str, str]:
    """Condition (1) verdict and reason: CLEARED / UNKNOWN / HELD <reason>."""
    if not inp.render_ok:
        return ("HELD", "render-failed")
    if not inp.section_found:
        return ("UNKNOWN", "")
    if inp.open_boxes or inp.open_after or inp.open_before:
        return ("HELD", "unchecked")
    # Every section must clear by itself, with a ticked row or the sentinel.
    for ticked, sentinel in inp.per_section():
        if ticked:
            continue
        if sentinel is None:
            return ("HELD", "no-rows")
        if not tail_clause_ok(sentinel, changed_files):
            return ("HELD", "tail-clause")
    return ("CLEARED", "")


def guard_section(current: str, proposed: str, restore: Callable[[str, str], str]) -> str:
    """The body to post: `proposed` only when its rendered section equals `current`'s.

    Tries `restore(proposed, current)` once when the sections differ, and falls back to
    `current` when the restored section still differs or `current` cannot be rendered.
    """
    if _STATE_COMMENT_RE.findall(proposed) != _STATE_COMMENT_RE.findall(current):
        return current
    cur = inputs_for(current)
    if not cur.render_ok:
        return current
    prop = inputs_for(proposed)
    if prop.render_ok and prop.section_key == cur.section_key:
        return proposed
    restored = restore(proposed, current)
    res = inputs_for(restored)
    if res.render_ok and res.section_key == cur.section_key:
        return restored
    return current


def _read_files_file(path: Optional[str]) -> list[str]:
    if not path:
        return []
    try:
        return [l.strip() for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    except OSError:
        return []


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="manual_html.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    cls = sub.add_parser("classify")
    src = cls.add_mutually_exclusive_group(required=True)
    src.add_argument("--body-file")
    src.add_argument("--pr", type=int)
    cls.add_argument("--files-file")
    cls.add_argument("--fields", action="store_true")
    ren = sub.add_parser("render")
    ren.add_argument("--body-file", required=True)
    args = parser.parse_args(argv)

    if args.cmd == "render":
        html = render_markdown(Path(args.body_file).read_text(encoding="utf-8"))
        if html is None:
            return 1
        sys.stdout.write(html)
        return 0

    if args.pr is not None:
        fetched = fetch_pr(args.pr)
        inp = _failed() if fetched is None else inputs_for(fetched[0], fetched[1])
    else:
        try:
            body = Path(args.body_file).read_text(encoding="utf-8")
        except OSError:
            inp = _failed()
        else:
            inp = inputs_for(body)
    state, reason = verdict(inp, _read_files_file(args.files_file))
    line = state if not reason else f"{state} {reason}"
    if args.fields:
        print(f"{int(inp.render_ok)} {int(inp.section_found)} {inp.open_boxes} {inp.ticked_rows} "
              f"{int(inp.sentinel is not None)} {state} {reason or '-'} {inp.boxes}")
        print(inp.section_text)
    else:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
