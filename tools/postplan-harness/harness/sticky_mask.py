"""Mask the sticky comment without touching the lines machines read (backlog#2127).

The masker replaces every copy of a found value. A finding that quotes a password whose
value is `slim` would also rewrite the slim hold line, and the merge hold would be lost.

Only fixed text that the harness writes is kept: marker names, field labels, verdict words
and counts of up to three digits. A model that copies a marker line can put no value of its
own in kept text. The 40-hex ids and the hold states are not fixed, so a found secret is
still masked there, and a reader that cannot parse an id keeps the hold.

Never imports runner (circular).
"""
from __future__ import annotations

import re

from . import conflict_report, fidelity, public_cut, secret_scan

_WORDS = "(?:READY WITH NOTES|NOT READY|READY)"
_FULL_LINES = (
    *(re.escape(s) for s in (
        fidelity.STICKY_MARKER, fidelity.ARM_HELD_MARKER, fidelity.ARM_DONE_MARKER,
        conflict_report.SECTION_BEGIN, conflict_report.SECTION_END,
        fidelity.MERGE_DIGEST_HEADING, "---", "</details>",
        "<details><summary>Audit trail</summary>", "**Important findings:** none")),
    r"<!-- slim-review: v1 important=\d{1,3} degraded=[01] -->",
)
_LINE_STARTS = (
    rf"\*\*{_WORDS}\*\*", rf"{_WORDS}\b(?: \(re-review\))?",
    r"Auto-merge held: \d{1,3} important /pr-review finding\(s\) not on a diff line",
    r"Auto-merge held:(?: /pr-review degraded(?=\r?$))?", re.escape(fidelity.ARM_PENDING_PREFIX),
    r"<!-- sticky-fp: v1 tree=",
    r"\*\*Review kind:\*\* delta\b", r"\*\*Important findings \(\d{1,3}\):\*\*",
    r"\*\*(?:Reviewed tree|Reviewed diff|Own change|Plan hash):\*\*",
    *(re.escape(label) for label in fidelity.LABELS),
)
# The line breaks around a kept line are kept too: a found value can span several lines, and
# a marker glued to the mask is no longer a line of its own.
KEEP_RE = re.compile(
    r"\n?^(?:" + "|".join(_FULL_LINES) + r")[ \t]*(?:\r?\n|\Z)"
    r"|\n?^(?:" + "|".join(_LINE_STARTS) + r")"
    r"|· auto-merge (?:armed|held(?: \(not armed yet\))?)(?=\r?$)", re.M)


def redact(body: str) -> str:
    """`public_cut.redact` on everything between the kept pieces."""
    out, pos = [], 0
    for m in KEEP_RE.finditer(body):
        out += [public_cut.redact(body[pos:m.start()]), m[0]]
        pos = m.end()
    return "".join([*out, public_cut.redact(body[pos:])])


def mask(body: str) -> str:
    """`body` with every secret masked. Raises ScanUnavailable when the scan cannot run,
    and SecretNotLocated, which carries the masked body, when one finding has no place.
    The scan reads the raw body: `redact` drops hidden characters, and a secret glued to the
    word before it matches no rule."""
    try:
        return redact(secret_scan.mask_secrets(body, keep=KEEP_RE))
    except secret_scan.SecretNotLocated as exc:
        raise secret_scan.SecretNotLocated(str(exc), redact(exc.masked)) from exc
