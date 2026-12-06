"""Last-resort PR body length guard, run by every harness adapter before it sends a body to GitHub.

GitHub rejects a PR body over 65,536 characters. `fit_body` returns the body unchanged when it is
under `BODY_CAP_BYTES`. Over the cap it raises `pr-body-too-long` and sends nothing. ADR-0328 removed
the removed-guards block, the only part of a body this guard could shrink, so no shorter form exists.
"""
from __future__ import annotations

from harness.state import HarnessError

GITHUB_BODY_LIMIT = 65_536
BODY_CAP_BYTES = 63_000
FULL_BODY_FILE = "pr-body-full.md"


def body_size(body: str) -> int:
    """UTF-8 byte length. Always >= the UTF-16 unit and code point counts, so it never under-counts."""
    return len(body.encode("utf-8"))


def fit_body(body: str, cap: int = BODY_CAP_BYTES) -> tuple[str, str]:
    """`(body, "none")` when the body fits. Raises `HarnessError` when it does not."""
    if body_size(body) <= cap:
        return body, "none"
    raise HarnessError("pr-body-too-long", f"PR body is {body_size(body)} bytes; cap {cap}")
