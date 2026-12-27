"""stdin -> masked text on stdout, for shell scripts that post in public (backlog#2127).

Exit 0: stdout is safe to post. Any other exit: post nothing from this text.
"""
from __future__ import annotations

import argparse
import sys

EXIT_WITHHELD = 3


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="public_text", allow_abbrev=False)
    parser.add_argument("--tail", type=int, default=0, metavar="N",
                        help="print only the last N lines, cut after masking")
    parser.add_argument("--max-chars", type=int, default=0, metavar="N",
                        help="print a note and only the last N characters, cut after masking")
    parser.add_argument("--max-bytes", type=int, default=0, metavar="N",
                        help="read only the last N bytes, without the line that this cuts")
    args = parser.parse_args(argv)
    try:
        # Never import runner here: this text explains a run whose runner may not load.
        from harness import cifix_ship, public_cut
        raw = sys.stdin.buffer.read()
        if 0 < args.max_bytes < len(raw):
            raw, before = raw[-args.max_bytes:], raw[-args.max_bytes - 1:-args.max_bytes]
            # The cut can take the key name off a value, and the bare value matches no rule.
            if before != b"\n":
                raw = raw.partition(b"\n")[2] or raw
        # A byte that is not UTF-8 becomes a NUL, which the mask drops like the rest that no
        # reader sees. A "?" would stay between the characters of a value and hide it.
        text = raw.decode("utf-8", errors="replace").replace("\ufffd", "\0")
        # Not splitlines(): it also breaks on the carriage returns of a progress bar.
        lines = cifix_ship.mask_public(text, public_cut.redact).split("\n")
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
