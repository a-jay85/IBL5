"""Last-resort PR body length guard, run by every harness adapter before it sends a body to GitHub.

GitHub rejects a PR body over 65,536 characters. `fit_body` returns the body unchanged when it is
under `BODY_CAP_BYTES`, else the first form that fits: the compact removed-guards block, then the
overflow block, which always holds condition (20). It edits only the removed-guards span, so every
other hold-bearing line (Manual Testing, Depends-on, gate-backtest, plan-checks, merge danger) keeps
its bytes. When neither form fits, it raises `pr-body-too-long` and sends nothing.
"""
from __future__ import annotations

from harness import removed_guards
from harness.state import HarnessError

GITHUB_BODY_LIMIT = 65_536
BODY_CAP_BYTES = 63_000


def body_size(body: str) -> int:
    """UTF-8 byte length. Always >= the UTF-16 unit and code point counts, so it never under-counts."""
    return len(body.encode("utf-8"))


def fit_body(body: str, cap: int = BODY_CAP_BYTES) -> tuple[str, str]:
    """`(body, stage)` with stage `none`, `compact` or `overflow`. Raises `HarnessError` when no form fits."""
    if body_size(body) <= cap:
        return body, "none"
    compact = removed_guards.compact_body(body)
    if compact is not None and body_size(compact) <= cap:
        return compact, "compact"
    overflow = removed_guards.overflow_body(body)
    if overflow is not None and body_size(overflow) <= cap:
        return overflow, "overflow"
    raise HarnessError("pr-body-too-long", f"PR body is {body_size(body)} bytes after fitting; cap {cap}")
