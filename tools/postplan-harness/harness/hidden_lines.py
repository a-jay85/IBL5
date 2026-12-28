"""stdin to stdout: put V before each line, or H when the line is in a code fence or HTML block.

GitHub shows an H line as text, so a checkbox row on it is an example. manual-rows.sh and
tick-rows.sh run this, so they skip the same lines as `manual_testing.pending_rows`.
"""
from __future__ import annotations

import sys

from harness.classify import hidden_line_starts


def mark(body: str) -> str:
    hidden = hidden_line_starts(body)
    out: list[str] = []
    pos = 0
    for line in body.split("\n"):
        if pos < len(body):
            out.append(("H" if pos in hidden else "V") + line + "\n")
        pos += len(line) + 1
    return "".join(out)


if __name__ == "__main__":
    text = sys.stdin.buffer.read().decode("utf-8", "surrogateescape")
    sys.stdout.buffer.write(mark(text).encode("utf-8", "surrogateescape"))
