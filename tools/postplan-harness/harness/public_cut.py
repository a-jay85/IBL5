"""Mask text before any cut, so a cut never leaves half a secret that no rule can match.

`public_text` uses `redact` from here. No other harness module calls this one yet, so length
limits elsewhere still cut unmasked text. `cut` returns text that fits as it is, unmasked:
the caller must mask it before a public post. Never imports runner (circular), and loads the
scanner late because `state` and `gitutil` sit below it.
"""
from __future__ import annotations

import re

WITHHELD = "(text withheld: the secret scan could not run)"

_REDACT_RULES = (
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s@]+@"), r"\1***@"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"), "***"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "***"),
    # The value may follow the word `token`, which must stay: gitleaks needs it as a key name.
    # `*` is in the class so that a value the scan masked only in part goes whole.
    (re.compile(r"""(?i)\b(bearer\s+(?:token["']?(?:\s*[:=]\s*["']?|\s+(?=[a-z._~+/=*-]*\d)))?)"""
                r"[A-Za-z0-9._~+/=*-]+"), r"\1***"),
)


def redact(text: str) -> str:
    """Strip credentials from text that is about to reach the RESULT line, block, or DM."""
    for pattern, repl in _REDACT_RULES:
        text = pattern.sub(repl, text)
    return text


def _mask(text: str | None, keep: tuple[str, ...]) -> tuple[str, bool]:
    """`mask`'s result, and whether the scan ran. Callers need the flag because `text` itself
    can start with WITHHELD, when an earlier step already withheld part of it."""
    from . import secret_scan
    if not text or not text.strip():
        return text or "", True
    try:
        fixed = re.compile("|".join(map(re.escape, keep)), re.I) if keep else None
        # The scan comes first: `redact` rewrites words such as `token` that gitleaks needs.
        return redact(secret_scan.mask_secrets(text, keep=fixed)), True
    except secret_scan.ScanUnavailable:
        lowered = text.lower()
        return " ".join([WITHHELD, *(k for k in keep if k.lower() in lowered)]), False


def mask(text: str | None, *, keep: tuple[str, ...] = ()) -> str:
    """All of `text` with secrets masked. Callers classify a failure by the fixed strings of
    `keep`, so no mask replaces them. When the scan cannot run, the result is a note plus
    each string of `keep` that `text` holds."""
    return _mask(text, keep)[0]


def mask_lines(lines: list[str]) -> list[str]:
    """Each of `lines` with secrets masked, read as one text so that a key over many lines is
    found. When the scan cannot run, every line is the note."""
    if not lines:
        return []
    masked, scanned = _mask("\n".join(lines), ("\n",))
    out = masked.split("\n")
    return out if scanned and len(out) == len(lines) else [WITHHELD] * len(lines)


def cut(text: str | None, limit: int, *, tail: bool = False, keep: tuple[str, ...] = ()) -> str:
    """The first `limit` characters of `text` (the last ones with `tail`), masked first."""
    text = text or ""
    if len(text) <= limit:
        return text
    masked, scanned = _mask(text, keep)
    if not scanned:
        return masked              # short fixed strings, and a cut could drop a kept one
    return masked[-limit:] if tail and limit else masked[:limit]     # [-0:] is all of it
