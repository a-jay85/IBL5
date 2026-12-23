"""Mask text before any cut, so a cut never leaves half a secret that no rule can match.

Every length limit on process output goes through here. Text that fits is returned as it
is, because the masks that run at each public post still see it whole. Never imports runner
(circular), and loads the scanner late because `state` and `gitutil` sit below it.
"""
from __future__ import annotations

import re

WITHHELD = "(text withheld: the secret scan could not run)"

_REDACT_RULES = (
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s@]+@"), r"\1***@"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"), "***"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "***"),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1***"),
)


def redact(text: str) -> str:
    """Strip credentials from text that is about to reach the RESULT line, block, or DM."""
    for pattern, repl in _REDACT_RULES:
        text = pattern.sub(repl, text)
    return text


def mask(text: str | None, *, keep: tuple[str, ...] = ()) -> str:
    """All of `text` with secrets masked. When the scan cannot run, a note plus each string
    of `keep` that `text` holds: callers classify a failure by those fixed strings."""
    from . import secret_scan
    if not text or not text.strip():
        return text or ""
    try:
        return secret_scan.mask_secrets(redact(text))
    except secret_scan.ScanUnavailable:
        lowered = text.lower()
        return " ".join([WITHHELD, *(k for k in keep if k.lower() in lowered)])


def cut(text: str | None, limit: int, *, tail: bool = False, keep: tuple[str, ...] = ()) -> str:
    """The first `limit` characters of `text` (the last ones with `tail`), masked first."""
    text = text or ""
    if len(text) <= limit:
        return text
    masked = mask(text, keep=keep)
    if masked.startswith(WITHHELD):
        return masked              # short fixed strings, and a cut could drop a kept one
    return masked[-limit:] if tail else masked[:limit]
