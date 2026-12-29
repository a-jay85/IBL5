"""The scan reads text without the characters no reader sees, and that text is what is posted."""
import os
import sys
import time
import unicodedata

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.visible_text import plain, spaced  # noqa: E402


def test_no_invisible_character_survives():
    """Every control, format and surrogate character, by the category Python gives it."""
    hidden = [chr(c) for c in range(sys.maxunicode + 1)
              if unicodedata.category(chr(c)) in ("Cc", "Cf", "Cs") and chr(c) not in "\t\n\r"]
    assert len(hidden) > 2000
    assert plain("a" + "a".join(hidden) + "a").strip("a") == ""


@pytest.mark.parametrize("text,expected", [
    ("\x1b[1;31mred\x1b[0m", "red"),
    ("\x1b\0[31mred", "red"),                     # a NUL inside the color code
    ("\x9b31mred", "red"),
    ("\x1b]8;;https://x.test\x1b\\link\x1b]8;;\x07", "link"),
    ("\x1b]0;never ended\nnext", "0;never ended\nnext"),
    ("a\ba\bab\bb", "ab"),
    ("_\bM_\bY", "MY"),
    ("K\b_E\b_", "KE"),
    ("MYSQL_\b_PWD", "MYSQL_PWD"),
    ("KEY\b\b\b=v", "KEY=v"),                    # erases nothing
    ("a\u00a0=\u2003b", "a = b"),
    ("one\r\ntwo\tthree\rfour\n", "one\r\ntwo\tthree\rfour\n"),
    ("plain é 漢 ~ text", "plain é 漢 ~ text"),
])
def test_plain(text, expected):
    assert plain(text) == expected
    assert plain(expected) == expected


def test_spaced_puts_a_blank_where_plain_joins():
    assert spaced("A=1\0B=2\x1b[0mC") == "A=1 B=2 C"
    assert spaced("no hidden part") == "no hidden part"


@pytest.mark.parametrize("unit", ["\x1b", "\x1b[", "\x1b]", "\x1b]0;", "\x9b", "a\b", "_\b", "\0", "[0"])
def test_long_lines_are_fast(unit):
    text = unit * (80_000 // len(unit))
    start = time.process_time()
    plain(text), spaced(text)
    assert time.process_time() - start < 2
