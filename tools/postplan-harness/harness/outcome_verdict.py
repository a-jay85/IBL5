from __future__ import annotations

"""The path classifier behind the outcome line.

A behavior PR (one that changes a path not listed in bin/lib/outcome-exempt.txt)
needs an outcome line in its plan. This module owns the exempt-path loader and
the classifier. bin/check-plan and bin/outcome-verdict go through it; nothing
else decides which paths need a line.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

EXEMPT_FILE = Path(__file__).resolve().parents[3] / "bin/lib/outcome-exempt.txt"

# ---------------------------------------------------------------- paths

def _exempt_patterns(path: Path = EXEMPT_FILE) -> List[re.Pattern]:
    text = path.read_text(encoding="utf-8")  # missing/unreadable raises
    pats = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        pats.append(re.compile(line))
    return pats


def needs_outcome(paths: Iterable[str], exempt_file: Path = EXEMPT_FILE) -> bool:
    """True when any path matches no exempt pattern (unknown = behavior)."""
    pats = _exempt_patterns(exempt_file)
    paths = [p.strip() for p in paths if p and p.strip()]

    def _exempt(p: str) -> bool:
        return any(pat.search(p) for pat in pats)

    return any(not _exempt(p) for p in paths)


# ---------------------------------------------------------------- CLI

class _Parser(argparse.ArgumentParser):
    def error(self, message):  # usage errors exit 2 (argparse default, kept explicit)
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        sys.exit(2)


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = _Parser(prog="outcome-verdict",
                description="Classify paths: which ones need an outcome line.")
    sub = p.add_subparsers(dest="cmd", parser_class=_Parser)
    sub.required = True

    ne = sub.add_parser("needs", help="exit 0 when the paths need an outcome line, 3 when not")
    ne.add_argument("paths", nargs="*")

    a = p.parse_args(argv)

    if not a.paths:
        print("outcome-verdict needs: no paths given", file=sys.stderr)
        return 2
    return 0 if needs_outcome(a.paths) else 3


if __name__ == "__main__":
    sys.exit(main())
