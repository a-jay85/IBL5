"""stdin -> masked text on stdout, for shell scripts that post in public (backlog#2127).

Exit 0: stdout is safe to post. Any other exit: post nothing from this text.
"""
from __future__ import annotations

import argparse
import re
import sys

EXIT_WITHHELD = 3
LONG_LINE_NOTE = "(not shown: the text ends in one very long line)"
_CONTEXT_CHARS = 1000


def _decode(raw: bytes) -> str:
    """A byte that is not UTF-8 becomes a NUL, which the mask drops like the rest that no
    reader sees. A "?" would stay between the characters of a value and hide it."""
    return raw.decode("utf-8", errors="replace").replace("\ufffd", "\0")


def _split(raw: bytes, max_bytes: int) -> tuple[bytes, bytes]:
    """What the cut takes away, and the last `max_bytes` without a line that lost its start.
    That line goes also when it is the only one: the cut can take the key name off a value,
    and the bare value matches no rule."""
    start = len(raw) - max_bytes
    if raw[start - 1:start] != b"\n":
        start = raw.find(b"\n", start) + 1 or len(raw)
    return raw[:start], raw[start:]


def _context(before: str) -> str:
    """What the mask needs of the cut-away text to judge what follows, as one line: the first
    line of a private key that is still open, and the last line, which can end in a key name."""
    from harness import secret_scan, visible_text
    before = visible_text.plain(before)
    last = before.rstrip().rpartition("\n")[2][-_CONTEXT_CHARS:]
    return f"{secret_scan.open_private_key(before)} {last}".strip()


def _mask_after(before: str, text: str, redact) -> str:
    """`text` masked as the text that follows `before`, of which nothing is returned."""
    from harness import cifix_ship, secret_scan
    # The mask keeps the first line and its line end, so the first line end marks the border.
    first = re.compile(r"\A[^\n]*\n")
    masked = cifix_ship.mask_public(f"{_context(before)}\n{text}", redact,
                                    lambda t: secret_scan.mask_secrets(t, keep=first))
    return masked.partition("\n")[2]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="public_text", allow_abbrev=False)
    parser.add_argument("--tail", type=int, default=0, metavar="N",
                        help="print only the last N lines, cut after masking")
    parser.add_argument("--max-chars", type=int, default=0, metavar="N",
                        help="print a note and only the last N characters, cut after masking")
    parser.add_argument("--max-bytes", type=int, default=0, metavar="N",
                        help="print from the last N bytes only, without the line that this "
                             "cuts; give the whole text, because the mask reads the line before")
    args = parser.parse_args(argv)
    try:
        # Never import runner here: this text explains a run whose runner may not load.
        from harness import cifix_ship, public_cut
        raw = sys.stdin.buffer.read()
        if 0 < args.max_bytes < len(raw):
            before, raw = _split(raw, args.max_bytes)
            masked = _mask_after(_decode(before), _decode(raw), public_cut.redact)
            if not masked.strip():
                masked = LONG_LINE_NOTE
        else:
            masked = cifix_ship.mask_public(_decode(raw), public_cut.redact)
        # Not splitlines(): it also breaks on the carriage returns of a progress bar.
        lines = masked.split("\n")
        if not lines[-1]:
            lines.pop()
        if args.tail > 0:
            lines = lines[-args.tail:]
        out = "".join(line + "\n" for line in lines)
        # Cut only what is already masked: a cut secret matches no rule.
        if 0 < args.max_chars < len(out):
            out = f"(shortened to the last {args.max_chars:,} characters)\n" + out[-args.max_chars:]
        payload = out.encode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001 - every failure withholds the text
        print(f"public_text: withheld ({type(e).__name__})", file=sys.stderr)
        return EXIT_WITHHELD
    sys.stdout.buffer.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
