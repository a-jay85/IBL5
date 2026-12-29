"""Shared normalizer: render Verification Matrix rows as PR-body checkboxes.

Single algorithm called two ways:
  - harness calls render_rows() in-process
  - a shell caller runs bin/normalize-manual-testing (exec wrapper)
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass

from .armable import SENTINEL_RE
from .plain_brackets import plain_brackets

NOISE = {"", "-", "--", "—", "n/a", "na", "manual", "none", "human"}
CLASS_RE = re.compile(r"truly.?manual", re.I)
TIMING_RE = re.compile(r"^(pre|post).?impl\b", re.I)
# A `vr:` capture cell (or its `no-vr:` escape) must reach the PR body verbatim —
# it is the only channel CI has to the plan, which lives outside the repo (ADR-0126).
# Exempt it from the noise filters explicitly; today it survives only by luck.
VR_RE = re.compile(r"\bno-vr:|\bvr:", re.I)
NUM_RE = re.compile(r"^\d+$")
# A `post-merge: <reason>` location cell (bin/check-plan gate [PM]). Tagged rows
# render under ## After merge, outside the Phase 6.5 condition (1) window.
POST_MERGE_RE = re.compile(r"(?:^|[^a-z-])post-merge:\s*(?P<reason>.*)$", re.I | re.S)


@dataclass
class ManualRow:
    number: str
    text: str
    raw: str
    post_merge_reason: str = ""
    tag: str = ""


LOC_CELL_INDEX = 4  # `| # | What | Type | Timing | Location |`, as bin/check-plan's MC_LOC


def row_from_cells(cells: list[str], ordinal: int, in_matrix: bool = True) -> ManualRow:
    """`post-merge:` is read from the location cell of a What-to-verify row only,
    the one cell bin/check-plan gate [PM] validates."""
    raw = " | ".join(cells)
    number = cells[0] if cells and NUM_RE.match(cells[0].strip()) else str(ordinal)
    kept = [
        c for c in cells[1:]
        if VR_RE.search(c) or (
            not CLASS_RE.search(c)
            and not TIMING_RE.match(c.strip())
            and c.strip().lower() not in NOISE
        )
    ]
    text = " — ".join(kept) if kept else raw
    reason = ""
    if in_matrix and len(cells) > LOC_CELL_INDEX:
        m = POST_MERGE_RE.search(cells[LOC_CELL_INDEX])
        reason = m.group("reason").strip() if m else ""
    # A Truly-manual row needs a person. Untagged means "auto:mac agent-row" to
    # pmr_parse_row (ADR-0198 Update 2026-12-07), so a post-merge row says so here.
    return ManualRow(number=number, text=text, raw=raw, post_merge_reason=reason,
                     tag="manual" if reason else "")


def render_rows(rows: list[ManualRow]) -> str:
    result = "\n".join(f"- [ ] **Row {r.number}** — {r.text}" for r in rows)
    _assert_no_sentinel(result)
    return result


def _after_merge_line(r: ManualRow) -> str:
    tag = f" [{r.tag}]" if r.tag else ""
    return f"- **Row {r.number}**{tag} — {r.text}"


def render_after_merge(rows: list[ManualRow]) -> str:
    """Plain bullets for the ## After merge section; no checkbox brackets."""
    result = plain_brackets("\n".join(_after_merge_line(r) for r in rows))
    _assert_no_sentinel(result)
    return result


def _assert_no_sentinel(text: str) -> None:
    for line in text.splitlines():
        if SENTINEL_RE.match(line):
            raise ValueError("normalizer emitted manual-testing sentinel")


def main(argv: list[str] | None = None) -> int:
    from .planfile import parse_matrix  # local import keeps module-level cycle-free

    args = list(argv if argv is not None else sys.argv[1:])
    after = "--after-merge" in args
    args = [a for a in args if a != "--after-merge"]
    unknown = [a for a in args if a.startswith("--")]
    if unknown:
        print(f"unknown flag: {unknown[0]}", file=sys.stderr)
        return 2
    if args:
        try:
            with open(args[0]) as fh:
                content = fh.read()
        except OSError as e:
            print(str(e), file=sys.stderr)
            return 1
    else:
        content = sys.stdin.read()

    _, manual_raw, post_merge_raw = parse_matrix(content)
    rows = list(post_merge_raw if after else manual_raw)
    if not rows:
        return 0
    try:
        rendered = render_after_merge(rows) if after else render_rows(rows)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 3
    print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
