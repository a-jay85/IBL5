"""The proof-level classifier and the CLI every shell caller reads proof state through.

A script picks the proof level from the diff. No model ever picks it. The path rules live in
bin/lib/proof-levels.tsv, and the live detectors below read each app file's hunks.

Levels: `tool`, `test` and `live` need a run. `exempt` and `wording` need none. An unknown
path, a binary app file and an unreadable diff are all `live` (fail closed).

The proof comment itself belongs to harness/proof_receipt.py.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional, Sequence

LEVELS_FILE = Path(__file__).resolve().parents[3] / "bin/lib/proof-levels.tsv"
RUN_LEVELS = ("tool", "test", "live")
_TSV_LEVELS = ("wording", "exempt", "tool", "app", "live")
UNREADABLE = "(unreadable diff)"

# Detector A reads added lines of any app file.
_DETECT_A = re.compile(
    r"""\$_POST|REQUEST_METHOD|(?i:method=["']post["'])|hx-post|method:\s*['"]POST|CsrfGuard::""")
# Detector B reads the whole changed hunk: context, added and removed lines. Reading added
# lines alone misses PRs #4733, #4670 and #4671.
_DETECT_B = re.compile(
    r"INSERT\s+(IGNORE\s+)?INTO|UPDATE\s+[`\w.]+\s+(AS\s+\w+\s+)?SET|DELETE\s+FROM"
    r"|REPLACE\s+INTO|ON\s+DUPLICATE\s+KEY|->execute\w*\(|^\s*SET\s+[`\w.]+\s*=", re.M)
# Detector C reads added lines of a migration. A bare REPLACE is left out on purpose:
# CREATE OR REPLACE VIEW changes no row.
_DETECT_C = re.compile(r"^\s*(INSERT|UPDATE|DELETE|ALTER)\b", re.M)
# Detector D reads the path.
_DETECT_D = re.compile(
    r"^ibl5/classes/Updater/|^ibl5/classes/[^/]+/[^/]*(Import|Exporter|Updater)|^ibl5/scripts/")
_B_PATH = re.compile(r"\.(php|py|sh|go)$|^bin/")
_MIGRATION = re.compile(r"^ibl5/migrations/.*\.sql$")

_SLASH_COMMENT = re.compile(r"^\s*(//|/\*|\*|\*/)")   # picks _slash_code over a line test
_HASH_COMMENT = re.compile(r"^\s*#(?!!)")
_SQL_COMMENT = re.compile(r"^\s*--")
_COMMENT_BY_EXT = {
    **dict.fromkeys((".php", ".js", ".ts", ".go", ".css"), _SLASH_COMMENT),
    **dict.fromkeys((".py", ".sh", ".yml"), _HASH_COMMENT),
    ".sql": _SQL_COMMENT,
}
_TEST_FILE = re.compile(
    r"^ibl5/tests/.*(Test\.php|\.spec\.ts)$|^tools/[^/]+/tests/.*\.py$|(^|/)test_[^/]+\.py$"
    r"|(^|/)[^/]+_test\.(py|go)$|^bin/test-")


@dataclass(frozen=True)
class FileLevel:
    level: str
    detectors: tuple[str, ...] = ()


@dataclass(frozen=True)
class LevelReport:
    """`levels` is the subset of tool, test and live this change needs, or empty."""
    levels: tuple[str, ...] = ()
    per_file: dict[str, FileLevel] = field(default_factory=dict)
    controls: tuple[str, ...] = ()   # app paths where a detector fired, sorted

    @property
    def wording(self) -> bool:
        return any(f.level == "wording" for f in self.per_file.values())

    @property
    def label(self) -> str:
        return ",".join(self.levels) or ("wording" if self.wording else "exempt")

    @property
    def proof_paths(self) -> tuple[str, ...]:
        return tuple(sorted(p for p, f in self.per_file.items() if f.level in RUN_LEVELS))

    def to_dict(self) -> dict:
        return {"levels": list(self.levels), "label": self.label,
                "controls": list(self.controls),
                "per_file": {p: {"level": f.level, "detectors": list(f.detectors)}
                             for p, f in sorted(self.per_file.items())}}


@dataclass(frozen=True)
class DiffFile:
    """One `diff --git` section."""
    path: str
    old_path: str          # differs from `path` only on a rename
    text: str              # the whole section, header included
    hunks: tuple[tuple[str, ...], ...]
    binary: bool

    @property
    def changed(self) -> list[str]:
        return [ln[1:] for h in self.hunks for ln in h if ln[:1] in "+-" and ln]

    @property
    def added(self) -> list[str]:
        return [ln[1:] for h in self.hunks for ln in h if ln.startswith("+")]


def is_test_file(path: str) -> bool:
    return bool(_TEST_FILE.search(path))


# ---------------------------------------------------------------- paths

def _level_rules(path: Path | None = None) -> list[tuple[str, re.Pattern]]:
    text = (path or LEVELS_FILE).read_text(encoding="utf-8")  # missing/unreadable raises
    rules = []
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.startswith("#"):
            continue
        level, sep, pattern = raw.partition("\t")
        if not sep or level not in _TSV_LEVELS:
            raise ValueError(f"proof-levels.tsv:{n}: bad line")
        rules.append((level, re.compile(pattern)))
    return rules


def _path_level(path: str, rules) -> str:
    return next((lvl for lvl, pat in rules if pat.search(path)), "live")


def _report(per_file: dict[str, FileLevel]) -> LevelReport:
    seen = {f.level for f in per_file.values()}
    return LevelReport(tuple(lv for lv in RUN_LEVELS if lv in seen), per_file,
                       tuple(sorted(p for p, f in per_file.items() if f.detectors)))


_FENCE = re.compile(r"^(`{3,}|~{3,})[^\n]*\n(.*?)^\1", re.M | re.S)


def classify_paths(paths: Iterable[str], text: str = "",
                   levels_file: Path | None = None) -> LevelReport:
    """Level of each path with no diff to read, which is the shape a plan has.

    Detector D reads the path. With `text`, detectors A to C read its fenced code blocks.
    """
    rules = _level_rules(levels_file)
    code = "\n".join(m.group(2) for m in _FENCE.finditer(text))
    per_file: dict[str, FileLevel] = {}
    for path in (p.strip() for p in paths if p and p.strip()):
        level, fired = _path_level(path, rules), []
        if level == "app":
            if _DETECT_A.search(code):
                fired.append("A")
            if _B_PATH.search(path) and _DETECT_B.search(code):
                fired.append("B")
            if _MIGRATION.search(path) and _DETECT_C.search(code):
                fired.append("C")
            if _DETECT_D.search(path):
                fired.append("D")
            level = "live" if fired else "test"
        per_file[path] = FileLevel(level, tuple(fired))
    return _report(per_file)


# ---------------------------------------------------------------- diffs

def _strip_side(line: str, prefix: str) -> str:
    value = line[4:].rstrip("\t\r")
    return value[len(prefix):] if value.startswith(prefix) else value


def split_diff(diff_text: str) -> list[DiffFile]:
    """Sections of `git diff --no-color -U3` output. A quoted path stays quoted, so it
    matches no rule and reads `live`."""
    out = []
    for section in re.split(r"(?m)^(?=diff --git )", diff_text):
        if not section.startswith("diff --git "):
            continue
        lines = section.split("\n")
        first = next((i for i, ln in enumerate(lines) if ln.startswith("@@ ")), len(lines))
        old = new = ""
        binary = False
        for ln in lines[1:first]:
            if ln.startswith("--- "):
                old = _strip_side(ln, "a/")
            elif ln.startswith("+++ "):
                new = _strip_side(ln, "b/")
            elif ln.startswith("rename from "):
                old = ln[len("rename from "):]
            elif ln.startswith("rename to "):
                new = ln[len("rename to "):]
            elif ln.startswith(("Binary files ", "GIT binary patch")):
                binary = True
        if not (old or new):      # mode change, binary or empty file: no ---/+++ lines
            rest = lines[0][len("diff --git "):]
            half = (len(rest) - 1) // 2
            old = rest[:half].removeprefix("a/")
            new = rest[half + 1:].removeprefix("b/")
        path = new if new and new != "/dev/null" else old
        if not old or old == "/dev/null":
            old = path
        hunks, cur = [], None
        for ln in lines[first:]:
            if ln.startswith("@@ "):
                cur = []
                hunks.append(cur)
            elif cur is not None and ln[:1] in (" ", "+", "-"):
                cur.append(ln)
        out.append(DiffFile(path, old, section, tuple(tuple(h) for h in hunks), binary))
    return out


def _starts_in_block(lines: Sequence[str]) -> bool:
    """True when a hunk side opens partway through a block comment: every line up to the
    first closing `*/` is blank or starts with `*`."""
    for ln in (x.strip() for x in lines):
        if ln and (not ln.startswith("*") or "/*" in ln):
            return False
        if "*/" in ln:
            return True
    return False


def _slash_code(lines: Sequence[str], line_comments: bool) -> tuple[list[str], bool]:
    """The code left after dropping comments, and whether the side ends inside a block.

    A comment counts only when it opens a line. A marker later in a line may sit inside a
    string or a regex, so that text stays code.
    """
    code, inside = [], _starts_in_block(lines)
    for rest in lines:
        while rest.strip():
            if inside:
                _, closer, rest = rest.partition("*/")
                inside = not closer
            elif rest.lstrip().startswith("/*"):
                rest, inside = rest.lstrip()[2:], True
            else:
                if not (line_comments and rest.lstrip().startswith("//")):
                    code.append(rest)
                break
    return code, inside


def _comment_only(f: DiffFile) -> bool:
    suffix = Path(f.path).suffix
    shape = _COMMENT_BY_EXT.get(suffix)
    if shape is None and not suffix and f.path.startswith("bin/"):
        shape = _HASH_COMMENT
    lines = f.changed
    if shape is None or not lines or f.binary or f.path != f.old_path:
        return False
    if shape is not _SLASH_COMMENT:
        return all(not ln.strip() or shape.search(ln) for ln in lines)
    # A line's look cannot tell `* 0;` from a docblock line, so compare the code each
    # side of a hunk leaves behind.
    return all(
        _slash_code([ln[1:] for ln in h if ln[0] != "+"], suffix != ".css")
        == _slash_code([ln[1:] for ln in h if ln[0] != "-"], suffix != ".css")
        for h in f.hunks)


def _detectors(f: DiffFile) -> tuple[str, ...]:
    added = "\n".join(f.added)
    fired = []
    if _DETECT_A.search(added):
        fired.append("A")
    if _B_PATH.search(f.path) and any(
            _DETECT_B.search("\n".join(ln[1:] for ln in h)) for h in f.hunks):
        fired.append("B")
    if _MIGRATION.search(f.path) and _DETECT_C.search(added):
        fired.append("C")
    if _DETECT_D.search(f.path):
        fired.append("D")
    return tuple(fired)


def classify_diff(diff_text: str | None, levels_file: Path | None = None) -> LevelReport:
    """Level of a PR diff. None, or text with no file section, reads `live`."""
    files = split_diff(diff_text or "")
    if not files:
        return _report({UNREADABLE: FileLevel("live")})
    rules = _level_rules(levels_file)
    per_file: dict[str, FileLevel] = {}
    for f in files:
        level, fired = _path_level(f.path, rules), ()
        if level in ("tool", "app", "live"):
            if _comment_only(f):
                level = "exempt"
            elif level == "app":
                fired = _detectors(f)
                level = "live" if (fired or f.binary) else "test"
        per_file[f.path] = FileLevel(level, fired)
        if f.old_path != f.path:
            # A rename removes the old path, so that path's own rule still counts.
            old = _path_level(f.old_path, rules)
            per_file.setdefault(f.old_path, FileLevel("test" if old == "app" else old))
    return _report(per_file)


# ---------------------------------------------------------------- CLI

class _Parser(argparse.ArgumentParser):
    def error(self, message):  # usage errors exit 2 (argparse default, kept explicit)
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        sys.exit(2)


def fetch_pr_diff(pr: int) -> str | None:
    """The PR's diff, or None when gh cannot give one (the caller then reads `live`)."""
    try:
        out = subprocess.run(["gh", "pr", "diff", str(pr), "--color", "never"],
                             capture_output=True, text=True, errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def _read_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def _cmd_level(a) -> int:
    if a.paths:
        report = classify_paths(a.paths, _read_text(a.text_file) if a.text_file else "")
    else:
        report = classify_diff(_read_text(a.diff_file) if a.diff_file else fetch_pr_diff(a.pr))
    print(json.dumps(report.to_dict(), indent=1) if a.json else report.label)
    return 0


def _cmd_state(a) -> int:
    from . import proof_receipt as receipt
    if a.gate and not receipt.enforce_on():
        return 0     # report-only: no hold, so nothing to read
    diff = _read_text(a.diff_file) if a.diff_file else fetch_pr_diff(a.pr)
    report = classify_diff(diff)
    key = receipt.patch_key(diff or "", report)
    if not report.levels:
        comments = []
    elif a.comments_file:
        comments = json.loads(_read_text(a.comments_file))
    else:
        comments = receipt.fetch_comments(a.pr)
    state, reason, summary = receipt.read_state(
        comments, key, report, lambda: receipt.fetch_workflow_runs(a.head))
    ok = state in receipt.OK_STATES
    if a.gate:
        if ok:
            return 0
        print(f"Not tested yet: {reason or state}")
        return 4
    if a.json:
        print(json.dumps({"state": state, "reason": reason, "levels": list(report.levels),
                          "patch_key": key, "enforce": receipt.enforce_on(), "ok": ok}))
    elif a.card:
        print(receipt.card_line(state, report, summary))
    else:
        print(f"{state}: {reason}" if reason else state)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = _Parser(prog="outcome-verdict",
                description="Pick a change's proof level and read a PR's proof state.")
    sub = p.add_subparsers(dest="cmd", parser_class=_Parser)
    sub.required = True

    lv = sub.add_parser("level", help="print the proof level of a diff, a PR or a path list")
    src = lv.add_mutually_exclusive_group(required=True)
    src.add_argument("--diff-file")
    src.add_argument("--pr", type=int)
    src.add_argument("--paths", nargs="+")
    lv.add_argument("--text-file", help="with --paths: plan text whose code blocks are read")
    lv.add_argument("--json", action="store_true")

    st = sub.add_parser("state", help="print whether a PR carries a current proof")
    st.add_argument("--pr", type=int, required=True)
    st.add_argument("--head", required=True)
    how = st.add_mutually_exclusive_group()
    how.add_argument("--card", action="store_true")
    how.add_argument("--gate", action="store_true",
                     help="exit 0 to go on, 4 to hold; always 0 while report-only")
    how.add_argument("--json", action="store_true")
    st.add_argument("--comments-file")
    st.add_argument("--diff-file")

    pk = sub.add_parser("patch-key", help="print the freshness key of a PR's behavior patch")
    pk.add_argument("--pr", type=int, required=True)
    sub.add_parser("enforce", help="print 1 when an untested PR is held, 0 when report-only")

    a = p.parse_args(argv)
    from . import proof_receipt as receipt
    try:
        if a.cmd == "level":
            return _cmd_level(a)
        if a.cmd == "state":
            if not re.fullmatch(r"[0-9a-f]{40}", a.head):
                p.error("--head must be a full commit sha")
            return _cmd_state(a)
        if a.cmd == "patch-key":
            diff = fetch_pr_diff(a.pr)
            if diff is None:
                print("outcome-verdict: cannot read the PR diff", file=sys.stderr)
                return 2
            print(receipt.patch_key(diff, classify_diff(diff)))
            return 0
        print("1" if receipt.enforce_on() else "0")
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"outcome-verdict {a.cmd}: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
