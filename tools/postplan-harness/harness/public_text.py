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
    args = parser.parse_args(argv)
    try:
        import runner                       # late: runner imports the harness package
        from harness import cifix_ship
        text = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        lines = cifix_ship.mask_public(text, runner._redact).splitlines()
        if args.tail > 0:
            lines = lines[-args.tail:]
        payload = "".join(line + "\n" for line in lines).encode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001 - every failure withholds the text
        print(f"public_text: withheld ({type(e).__name__})", file=sys.stderr)
        return EXIT_WITHHELD
    sys.stdout.buffer.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
