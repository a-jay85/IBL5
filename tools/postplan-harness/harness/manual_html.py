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
`<details>` or a quote stays inside the section. Fail closed: a failed render, or a raw
`## Manual Testing` line whose HTML has no such `<h2>`, is `HELD render-failed`.

Offline seam: `IBL5_MANUAL_HTML_FIXTURES=<dir>` reads `<dir>/<sha256(body)>.html` and
never calls the network. `IBL5_MANUAL_HTML_RECORD=<dir>` renders live and writes each
result there (record_manual_html_fixtures.py), using `IBL5_MANUAL_HTML_RECORD_GH` (the
real gh) so a test's `GH_CMD` stub cannot spoil a recording. Empty values mean "not set".
"""
from __future__ import annotations

import argparse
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
RAW_HEADING_RE = re.compile(r"(?m)^ {0,3}#{1,2}[ \t]+Manual Testing|^Manual Testing[^\n]*\n {0,3}(?:=+|-+)[ \t]*$")

SENTINEL_RE = re.compile(r"^\s*No manual testing needed", re.IGNORECASE)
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
        self._await_strong = False
        self._li_pending = False
        self._p_text: Optional[str] = None
        self.section_found = False
        self.open_boxes = 0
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
        if tag in _CLOSING_HEADINGS and self._depth() == 0:
            self._window = False
        if tag in ("h1", "h2"):
            self._heading_tag, self._heading_text = tag, ""
        if self._window and tag == "input" and attr.get("type") == "checkbox":
            self._li_pending = False
            self.boxes += 1
            if "checked" in attr:
                self._await_strong = self._top_level_item()
            else:
                self.open_boxes += 1  # checkbox
        elif self._await_strong:
            if tag == "strong":
                self.ticked_rows += 1
            self._await_strong = False
        if tag == "li":
            self._li_pending = True
        if tag == "p" and self._window:
            self._p_text = ""
        if tag == "div" and "markdown-heading" in (attr.get("class") or ""):
            self._stack.append("div.mh")
        elif tag not in _VOID:
            self._stack.append(tag)

    def handle_endtag(self, tag):
        if tag == self._heading_tag:
            quoted = bool({"blockquote", "li"} & set(self._stack))
            if tag == "h2" and not quoted and self._heading_text.strip().startswith("Manual Testing"):
                self._window = True
                self.section_found = True
            self._heading_tag = None
        if tag == "p" and self._p_text is not None:
            self.paragraphs.extend(" ".join(line.split()) for line in self._p_text.split("\n"))
            self._p_text = None
        names = (tag, tag + ".mh")
        if any(n in self._stack for n in names):
            while self._stack.pop() not in names:
                pass

    def handle_data(self, data):
        if self._heading_tag:
            self._heading_text += data
        if not self._window:
            return
        self.text.append(data)
        if self._p_text is not None:
            self._p_text += data
        if data.strip():
            if self._li_pending and data.lstrip().startswith("[ ]"):
                self.open_boxes += 1
            self._li_pending = False
            self._await_strong = False


@dataclass(frozen=True)
class ManualInputs:
    render_ok: bool
    section_found: bool
    open_boxes: int
    ticked_rows: int
    sentinel: Optional[str]
    section_text: str
    boxes: int

    @property
    def section_key(self) -> tuple:
        return (self.section_found, self.open_boxes, self.ticked_rows, self.sentinel, self.section_text)


def _gh_argv() -> list[str]:
    return shlex.split(os.environ.get("GH_CMD") or "gh")


def render_markdown(body: str) -> Optional[str]:
    """GitHub's HTML for `body`, or None when the render failed or no fixture exists."""
    key = hashlib.sha256(body.encode("utf-8")).hexdigest()
    record = os.environ.get("IBL5_MANUAL_HTML_RECORD")
    fixtures = os.environ.get("IBL5_MANUAL_HTML_FIXTURES")
    if fixtures and not record:
        path = Path(fixtures) / f"{key}.html"
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return None
    payload = json.dumps({"text": body, "mode": "gfm", "context": REPO})
    # A recording run renders with the real gh even where a test stubs GH_CMD or PATH.
    gh = shlex.split(os.environ.get("IBL5_MANUAL_HTML_RECORD_GH") or "gh") if record else _gh_argv()
    try:
        proc = subprocess.run(gh + ["api", "markdown", "--input", "-"],
                              input=payload, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    if record:
        out = Path(record) / f"{key}.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(proc.stdout, encoding="utf-8")
    return proc.stdout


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
    if html is None or not html.strip():
        return _failed()
    r = _Reader()
    r.feed(html)
    r.close()
    ok = not (RAW_HEADING_RE.search(body) and not r.section_found)
    sentinel = next((p for p in r.paragraphs if SENTINEL_RE.match(p)), None)
    return ManualInputs(render_ok=ok, section_found=r.section_found, open_boxes=r.open_boxes,
                        ticked_rows=r.ticked_rows, sentinel=sentinel,
                        section_text=" ".join("".join(r.text).split()), boxes=r.boxes)


def verdict(inp: ManualInputs, changed_files: Optional[Sequence[str]] = None) -> tuple[str, str]:
    """Condition (1) verdict and reason: CLEARED / UNKNOWN / HELD <reason>."""
    if not inp.render_ok:
        return ("HELD", "render-failed")
    if not inp.section_found:
        return ("UNKNOWN", "")
    if inp.open_boxes:
        return ("HELD", "unchecked")
    if inp.ticked_rows:
        return ("CLEARED", "")
    if inp.sentinel is not None:
        if tail_clause_ok(inp.sentinel, changed_files):
            return ("CLEARED", "")
        return ("HELD", "tail-clause")
    return ("HELD", "no-rows")


def guard_section(current: str, proposed: str, restore: Callable[[str, str], str]) -> str:
    """The body to post: `proposed` only when its rendered section equals `current`'s.

    Tries `restore(proposed, current)` once when the sections differ, and falls back to
    `current` when the restored section still differs or `current` cannot be rendered.
    """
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
