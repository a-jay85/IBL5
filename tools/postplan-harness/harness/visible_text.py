"""Text without the characters a reader cannot see, so the scan reads what the post shows.

A secret with a NUL or a color code inside matches no rule, and it is whole again once a
later step (bash, a terminal, a browser) drops that character. `secret_scan.mask_secrets`
therefore scans and returns `plain(text)`. Only newline, tab and carriage return stay.
Text that only looks different, such as a value with a space after each letter, is as it was.
"""
from __future__ import annotations

import re

# Format characters (Unicode Cf), blank letters, variation selectors, lone surrogates and
# noncharacters. tests/test_visible_text.py checks the list against unicodedata.
_FORMAT = (
    "\u00ad\u034f\u0600-\u0605\u061c\u06dd\u070f\u0890\u0891\u08e2\u115f\u1160\u17b4\u17b5"
    "\u180b-\u180f\u200b-\u200f\u2028-\u202e\u2060-\u206f\u3164\ud800-\udfff\ufdd0-\ufdef"
    "\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufffb\ufffe\uffff\U000110bd\U000110cd"
    "\U00013430-\U0001343f\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff"
)
# BEL, backspace, ESC, CSI and ST stay for the first pass: the next steps read them.
_HIDDEN = re.compile(f"[\x00-\x06\x0b\x0c\x0e-\x1a\x1c-\x1f\x7f-\x9a\x9d-\x9f{_FORMAT}]")
_CONTROL = re.compile("[\x07\x08\x1b\x9b\x9c]")
_ESCAPE = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"                  # colors, cursor moves
    r"|\x1b[\]PX^_][^\x07\x1b\x9c\n]*(?:\x07|\x9c|\x1b\\)"   # window titles, links
    r"|\x1b[ -/]*[0-~]")
# Bold and underline as `man` prints them: X, backspace, X or _, backspace, X.
_BOLD = re.compile(r"([^\n\x08])(?:\x08\1)+")
# Not in a longer row of backspaces, where the `_` is a part of a name such as MYSQL_PWD.
_UNDERLINE = re.compile(r"(?<!\x08)(?:_\x08([^\n\x08])|([^\n\x08])\x08_)(?!\x08)")
# gitleaks knows only the ASCII blanks.
_BLANK = re.compile("[\u00a0\u1680\u2000-\u200a\u202f\u205f\u2800\u3000]")


def _flat(text: str) -> str:
    text = _UNDERLINE.sub(lambda m: m[1] or m[2], _BOLD.sub(r"\1", text))
    return _BLANK.sub(" ", text)


def plain(text: str) -> str:
    """`text` as a reader sees it. A backspace is dropped and erases nothing, because the
    erased part can be the key name that makes a rule match."""
    return _CONTROL.sub("", _flat(_ESCAPE.sub("", _HIDDEN.sub("", text))))


def spaced(text: str) -> str:
    """`text` with a space for each part that `plain` drops. Such a part can also stand
    between two words, and a rule that needs a word's edge then matches only here."""
    return _CONTROL.sub(" ", _HIDDEN.sub(" ", _flat(_ESCAPE.sub(" ", text))))
