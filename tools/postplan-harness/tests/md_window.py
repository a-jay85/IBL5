"""Test-only Markdown window reader, kept for restore-span tests.

The arming gate reads GitHub's rendered HTML (harness/manual_html.py). These
tests still compare `classify` restore spans against the old line reader.
"""
from __future__ import annotations

import re

from harness.armable import _fence_step, _uncomment_lines


def _manual_section(body: str) -> list[str] | None:
    """Extract every `## Manual Testing` window. Returns None when the heading is absent.

    The Markdown-line reader the gate used before manual_html read GitHub's HTML.
    Fence state (``` / ~~~) is tracked across the whole body, and `## ` lines
    inside a fence are ignored. Outside a fence, `## Manual Testing` opens a
    window even while one is open, and any other `## ` line closes it. A fenced
    `## Manual Testing` example opens nothing, a fenced `## rerun` line does not
    hide the rows after it, and a second heading cannot hide its rows. HTML
    comment blocks outside fences are blanked first (`_uncomment_lines`). Fence
    lines inside a window are kept so the ticked-row count can see them. The
    `## ` heading lines themselves are left out; the shell keeps them, but no
    box, row, fence or sentinel pattern can match a `## ` line.
    """
    section: list[str] = []
    seen = False
    in_range = False
    opener: str | None = None
    for l in _uncomment_lines(body):
        is_fence, opener = _fence_step(l, opener)
        fence = opener is not None
        if is_fence:
            if in_range:
                section.append(l)
            continue
        if not fence and re.match(r"^## Manual Testing", l):
            in_range = seen = True
            continue
        if not fence and re.match(r"^## ", l):
            in_range = False
            continue
        if in_range:
            section.append(l)
    if not seen:
        return None
    return section
