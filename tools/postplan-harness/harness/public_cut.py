"""Mask text before any cut, so a cut never leaves half a secret that no rule can match.

`redact` is the one set of token rules: runner, `public_text`, `sticky_mask` and
`thread_ingestion` all use it. `cut` returns text that fits as it is, unmasked: the caller
must mask it before a public post. Never imports runner (circular), and loads the scanner
late because `state` and `gitutil` sit below it.
"""
from __future__ import annotations

import re

from . import visible_text

WITHHELD = "(text withheld: the secret scan did not clear it)"

# A character of a value after `bearer`, and what may stand between the two.
_VALUE = r"""(?:[^\s"'`<>\[\](){}\\,]|\\/)"""
_GLUE = r"""(?:\\(?:u[0-9a-f]{4}|[nrt])|[\s:\\"'`<\[({]|=>?|[\])}](?=\s*[:=]))"""

# No rule needs a word edge: in JSON a line break is `\n`, so an `n` stands before the
# secret. `*` counts as a part of a value, so one the scan masked only in part goes whole.
_REDACT_RULES = (
    (re.compile(r"(:(?:\\?/){2})[^/\s]+@"), r"\1***@"),
    # After a letter, as in `highs_leaderboard_pagination`, the rest must hold a capital, a digit
    # or a `*`. Every token does. The letter of an escape such as `\n` does not count.
    (re.compile(r"(?:(?<![A-Za-z])|(?<=\\[A-Za-z])|(?=gh[pousr]_[a-z_.-]{0,200}[A-Z0-9*]))"
                r"gh[pousr]_[A-Za-z0-9_.*-]{20,}"), "***"),
    (re.compile(r"github_pat_[A-Za-z0-9_*]{20,}"), "***"),
    # The word `token` stays when a value follows it: gitleaks needs it as a key name. After
    # only blanks, the next word counts as a value if it has a digit or 20 characters.
    (re.compile(rf"""(?i)(bearer(?:(?:{_GLUE}+|[_-]?)tokens?(?:\s*(?!\s){_GLUE}+"""
                rf"""|\s+(?={_VALUE}*\d|{_VALUE}{{20}}))|{_GLUE}+"""
                rf"""|(?={_VALUE}{{0,30}}\d)(?={_VALUE}{{20}}))){_VALUE}+"""), r"\1***"),
)


def redact(text: str) -> str:
    """Strip credentials from text that is about to reach the RESULT line, block, or DM.
    Invisible characters go first, because a rule cannot see a value past one."""
    text = visible_text.plain(text)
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


def stored(text: str | None, limit: int | None = None) -> str:
    """`text`, or its last `limit` characters, for a field that is scanned again and may then
    be posted. The scan comes before `redact`, which drops hidden characters and so glues a
    secret to the word before it. When the scan cannot run, only text with nothing hidden
    that fits in `limit` is kept, with just the token rules applied."""
    text = text or ""
    masked, scanned = _mask(text, ())
    if scanned:
        return masked[-limit:] if limit else masked
    if visible_text.plain(text) == text and (limit is None or len(text) <= limit):
        return redact(text)
    return masked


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
