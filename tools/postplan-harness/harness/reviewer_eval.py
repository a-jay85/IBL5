"""Reviewer eval: score the post-plan PR reviewer against a corpus of known bugs.

Scores the reviewer over a corpus of known bugs and prints a
one-line score (recall on confirmed bug cases, false alarms on clean cases).
The per-case baseline is tools/postplan-harness/fixtures/reviewer-eval/baseline.json, which
the weekly corpus-growth job updates.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import inspect
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence, TextIO

from . import slim_review
from .adapters import llm as llm_adapter
from .adapters.llm import ClaudeCli
from .state import Finding, HarnessError, UsageLedger

# ---------------------------------------------------------------------------
# Phase 1: pure scoring core
# ---------------------------------------------------------------------------

LINE_WINDOW = 5
SCORE_LINE_PREFIX = "reviewer-eval"
# Inherited, these override `git -C` and point git at the caller's repo.
GIT_LOCATION_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                    "GIT_OBJECT_DIRECTORY")


class EvalUsageError(ValueError):
    """Bad input or corpus; CLI maps this to exit 2."""


def _base_env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_ENV}


def normalize_path(p: str) -> str:
    p = p.strip()
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


@dataclass(frozen=True)
class ExpectedRange:
    path: str
    start: int
    end: int


def finding_matches(path: str, line: int, rng: ExpectedRange) -> bool:
    if line <= 0:
        return False
    return (normalize_path(path) == normalize_path(rng.path)
            and rng.start - LINE_WINDOW <= line <= rng.end + LINE_WINDOW)


def case_hit(findings: Sequence[Finding], expected: Sequence[ExpectedRange]) -> bool:
    return any(finding_matches(f.path, f.line, r) for f in findings for r in expected)


# Category of a case, read from its first expected path. `bin/` keeps its slash so
# `binary/x` stays `other`; `.php` wins over the `bin/` prefix.
CATEGORY_FLOOR = {"shell": 2, "docs": 1}
CATEGORIES = ("php", "shell", "docs")


def path_category(path: str) -> str:
    p = normalize_path(path)
    if p.endswith(".md"):
        return "docs"
    if p.endswith(".php"):
        return "php"
    if p.startswith("bin/") or p.endswith(".sh") or p.startswith(".github/workflows/"):
        return "shell"
    return "other"


def case_category(case: dict) -> str:
    return path_category(case["expected"][0]["path"])


def floor_errors(corpus: dict) -> list[str]:
    """One message per category whose confirmed bug-case count is under CATEGORY_FLOOR."""
    counts: dict[str, int] = {}
    for c in corpus["cases"]:
        if c["status"] == "confirmed":
            cat = case_category(c)
            counts[cat] = counts.get(cat, 0) + 1
    return [f"corpus floor: {cat} has {counts.get(cat, 0)} bug case(s), needs {need}"
            for cat, need in sorted(CATEGORY_FLOOR.items()) if counts.get(cat, 0) < need]


def file_only_count(findings: Sequence[Finding], expected: Sequence[ExpectedRange]) -> int:
    paths = {normalize_path(r.path) for r in expected}
    return sum(1 for f in findings if f.line <= 0 and normalize_path(f.path) in paths)


def accepted_ranges(case: dict) -> list[ExpectedRange]:
    """Ranges a finding may land near to score a hit: `expected` plus optional `also_accept`."""
    return [ExpectedRange(e["path"], e["start"], e["end"])
            for e in [*case["expected"], *case.get("also_accept", [])]]


@dataclass(frozen=True)
class Score:
    v: str
    c: str
    hits: int
    scored: int
    false_alarms: int
    clean_flagged: int
    clean_total: int
    degraded: int


@dataclass(frozen=True)
class CaseOutcome:
    id: str
    kind: str                         # "bug" | "clean"
    findings: tuple[Finding, ...]
    degraded_agents: tuple[str, ...]
    hit: Optional[bool]               # None for clean


def compute_score(bug: Sequence[CaseOutcome], clean: Sequence[CaseOutcome], *,
                  v: str, c: str) -> Score:
    if len(bug) == 0:
        raise EvalUsageError("no confirmed bug cases to score")
    return Score(
        v=v, c=c,
        hits=sum(1 for o in bug if o.hit),
        scored=len(bug),
        false_alarms=sum(len(o.findings) for o in clean),
        clean_flagged=sum(1 for o in clean if o.findings),
        clean_total=len(clean),
        degraded=sum(1 for o in (*bug, *clean) if o.degraded_agents),
    )


def format_score_line(s: Score) -> str:
    return (f"{SCORE_LINE_PREFIX} v={s.v} c={s.c} recall={s.hits}/{s.scored} "
            f"false_alarms={s.false_alarms} clean_flagged={s.clean_flagged}/{s.clean_total} "
            f"degraded={s.degraded}")


SCORE_LINE_RE = re.compile(
    r"^reviewer-eval v=([0-9a-f]{12}) c=([0-9a-f]{12}) recall=(\d+)/(\d+) "
    r"false_alarms=(\d+) clean_flagged=(\d+)/(\d+) degraded=(\d+)$")


def parse_score_line(text: str) -> Score:
    m = SCORE_LINE_RE.fullmatch(text.strip())
    if not m:
        raise EvalUsageError(f"malformed score line: {text!r}")
    v, c = m.group(1), m.group(2)
    hits, scored, fa, cf, ct, deg = (int(m.group(i)) for i in range(3, 9))
    if hits > scored or cf > ct or scored == 0:
        raise EvalUsageError(f"malformed score line: {text!r}")
    return Score(v=v, c=c, hits=hits, scored=scored, false_alarms=fa,
                 clean_flagged=cf, clean_total=ct, degraded=deg)


def is_worse(before: Score, after: Score) -> bool:
    if before.scored != after.scored or before.clean_total != after.clean_total:
        raise EvalUsageError("scores not comparable: denominators differ")
    return after.hits < before.hits or after.false_alarms > before.false_alarms


# ---------------------------------------------------------------------------
# Phase 2: review-surface hash (v=) and corpus digest (c=)
# ---------------------------------------------------------------------------

# Paths are relative to the repo root.
REVIEW_SURFACE_PATHS = (
    ".claude/agents/pr-slim-reviewer.md",
    "tools/postplan-harness/harness/slim_review.py",
)
MODEL_MAP_SOURCE = "tools/postplan-harness/harness/adapters/llm.py"
MODEL_MAP_RE = re.compile(r"^MODEL_MAP = \{\n.*?^\}", re.M | re.S)
ABSENT = b"<absent>"


class SurfaceError(RuntimeError):
    """A surface file is unreadable, a ref is invalid, or MODEL_MAP is missing. CLI exit 2."""


def read_worktree(root: Path, rel: str) -> Optional[bytes]:
    try:
        return (Path(root) / rel).read_bytes()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise SurfaceError(f"unreadable surface file: {rel}") from e


def _git(root: Path, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *argv], capture_output=True, check=False,
                          env=_base_env())


def read_git_ref(root: Path, ref: str, rel: str) -> Optional[bytes]:
    if _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        raise SurfaceError(f"bad ref: {ref}")
    if _git(root, "cat-file", "-e", f"{ref}:{rel}").returncode != 0:
        return None
    shown = _git(root, "show", f"{ref}:{rel}")
    if shown.returncode != 0:
        raise SurfaceError(f"git show failed: {ref}:{rel}")
    return shown.stdout


def extract_model_map(src: bytes) -> bytes:
    m = MODEL_MAP_RE.search(src.decode("utf-8"))
    if not m:
        raise SurfaceError("MODEL_MAP block not found in llm.py")
    return m.group(0).encode("utf-8")


def surface_hash(reader: Callable[[str], Optional[bytes]]) -> str:
    h = hashlib.sha256()
    entries: list[tuple[str, Optional[bytes]]] = [(rel, reader(rel)) for rel in REVIEW_SURFACE_PATHS]
    llm_src = reader(MODEL_MAP_SOURCE)
    entries.append((MODEL_MAP_SOURCE + "#MODEL_MAP",
                    None if llm_src is None else extract_model_map(llm_src)))
    for rel, content in entries:
        digest = ABSENT if content is None else hashlib.sha256(content).hexdigest().encode()
        h.update(rel.encode() + b"\0" + digest + b"\n")
    return h.hexdigest()[:12]


def surface_hash_worktree(root: Path) -> str:
    return surface_hash(lambda r: read_worktree(root, r))


def surface_hash_ref(root: Path, ref: str) -> str:
    return surface_hash(lambda r: read_git_ref(root, ref, r))


def _digest_case(c: dict) -> dict:
    d = {"id": c["id"], "commit": c["commit"],
         "expected": sorted([[e["path"], e["start"], e["end"]] for e in c["expected"]])}
    if "also_accept" in c:
        d["also_accept"] = sorted([[e["path"], e["start"], e["end"]] for e in c["also_accept"]])
    return d


def corpus_digest(corpus: dict) -> str:
    proj = {
        "bugs": sorted(
            [_digest_case(c) for c in corpus["cases"] if c["status"] == "confirmed"],
            key=lambda d: d["id"]),
        "clean": sorted([{"id": c["id"], "commit": c["commit"]} for c in corpus["clean"]],
                        key=lambda d: d["id"]),
    }
    blob = json.dumps(proj, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()[:12]


# ---------------------------------------------------------------------------
# Phase 3: corpus schema, loader, git-backed validation, `validate` subcommand
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 1
DEFAULT_CORPUS = "tools/postplan-harness/fixtures/reviewer-eval/corpus.json"

_TOP_KEYS = {"schema_version", "window_days", "cases", "clean"}
_BUG_KEYS = {"id", "kind", "status", "pr", "commit", "fix_pr", "fix_commit",
             "expected", "description"}
_BUG_OPTIONAL_KEYS = frozenset({"also_accept"})
_RANGE_KEYS = {"path", "start", "end"}
_CLEAN_KEYS = {"id", "pr", "commit", "checked_through"}
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STATUSES = {"confirmed", "unconfirmed"}


def load_corpus(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise EvalUsageError(f"cannot read corpus {path}: {e}") from e


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_pos_int(v: object) -> bool:
    return _is_int(v) and v >= 1  # type: ignore[operator]


def _key_error(label: str, obj: dict, keys: set,
               optional: frozenset = frozenset()) -> Optional[str]:
    present = set(obj)
    missing = sorted(keys - present)
    extra = sorted(present - keys - optional)
    if not missing and not extra:
        return None
    return f"{label}: bad keys (missing={missing}, unknown={extra})"


def _check_expected(label: str, expected: object, errors: list[str],
                    field: str = "expected") -> None:
    if not isinstance(expected, list) or not expected:
        errors.append(f"{label}: {field} must be a non-empty list")
        return
    for i, r in enumerate(expected):
        rl = f"{label}: {field}[{i}]"
        if not isinstance(r, dict):
            errors.append(f"{rl} must be an object")
            continue
        ke = _key_error(rl, r, _RANGE_KEYS)
        if ke:
            errors.append(ke)
            continue
        path = r["path"]
        if (not isinstance(path, str) or not path or path.startswith("/")
                or path.startswith("./") or ".." in path.split("/")):
            errors.append(f"{rl} bad path {path!r}")
        start, end = r["start"], r["end"]
        if not _is_pos_int(start):
            errors.append(f"{rl} start must be an int >= 1")
        if not _is_int(end) or (_is_pos_int(start) and end < start):
            errors.append(f"{rl} end must be an int >= start")


def validate_schema(corpus: dict) -> list[str]:
    if not isinstance(corpus, dict):
        return ["corpus: top level must be an object"]
    ke = _key_error("corpus", corpus, _TOP_KEYS)
    if ke:
        return [ke]
    errors: list[str] = []
    if not _is_int(corpus["schema_version"]) or corpus["schema_version"] != SCHEMA_VERSION:
        errors.append(f"corpus: schema_version must be {SCHEMA_VERSION}")
    if not _is_pos_int(corpus["window_days"]):
        errors.append("corpus: window_days must be an int >= 1")
    if not isinstance(corpus["cases"], list) or not isinstance(corpus["clean"], list):
        errors.append("corpus: cases and clean must be lists")
        return errors

    seen: set[str] = set()

    def check_id(label: str, c: dict) -> None:
        cid = c.get("id")
        if not isinstance(cid, str) or not _ID_RE.match(cid):
            errors.append(f"{label}: bad id {cid!r}")
        elif cid in seen:
            errors.append(f"{label}: duplicate id")
        else:
            seen.add(cid)

    def label_of(prefix: str, i: int, c: object) -> str:
        if isinstance(c, dict) and isinstance(c.get("id"), str):
            return c["id"]
        return f"{prefix}[{i}]"

    for i, c in enumerate(corpus["cases"]):
        label = label_of("cases", i, c)
        if not isinstance(c, dict):
            errors.append(f"{label}: case must be an object")
            continue
        ke = _key_error(label, c, _BUG_KEYS, _BUG_OPTIONAL_KEYS)
        if ke:
            errors.append(ke)
            continue
        check_id(label, c)
        if c["kind"] != "bug":
            errors.append(f"{label}: kind must be 'bug'")
        if c["status"] not in _STATUSES:
            errors.append(f"{label}: status must be one of {sorted(_STATUSES)}")
        for k in ("pr", "fix_pr"):
            if not _is_pos_int(c[k]):
                errors.append(f"{label}: {k} must be a positive int")
        for k in ("commit", "fix_commit"):
            if not isinstance(c[k], str) or not _SHA_RE.match(c[k]):
                errors.append(f"{label}: {k} must be 40 lowercase hex chars")
        _check_expected(label, c["expected"], errors)
        if "also_accept" in c:
            _check_expected(label, c["also_accept"], errors, field="also_accept")
        d = c["description"]
        if not isinstance(d, str) or not d or len(d) > 300:
            errors.append(f"{label}: description must be a non-empty str of at most 300 chars")
        elif "@" in d:
            errors.append(f"{label}: description must not contain '@'")

    for i, c in enumerate(corpus["clean"]):
        label = label_of("clean", i, c)
        if not isinstance(c, dict):
            errors.append(f"{label}: clean case must be an object")
            continue
        ke = _key_error(label, c, _CLEAN_KEYS)
        if ke:
            errors.append(ke)
            continue
        check_id(label, c)
        if not _is_pos_int(c["pr"]):
            errors.append(f"{label}: pr must be a positive int")
        if not isinstance(c["commit"], str) or not _SHA_RE.match(c["commit"]):
            errors.append(f"{label}: commit must be 40 lowercase hex chars")
        ct = c["checked_through"]
        ok = isinstance(ct, str) and bool(_DATE_RE.match(ct))
        if ok:
            try:
                datetime.date.fromisoformat(ct)
            except ValueError:
                ok = False
        if not ok:
            errors.append(f"{label}: checked_through must be a YYYY-MM-DD date")
    return errors


# --- git helpers -----------------------------------------------------------

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_BLAME_HDR_RE = re.compile(r"^([0-9a-f]{40}) (\d+) (\d+)")
_FIX_SUBJECT_RE = re.compile(r"^(fix|revert|Revert)")


def _gitt(root: Path, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *argv],
                          capture_output=True, text=True, errors="replace", check=False,
                          env=_base_env())


def diff_line_sets(root: Path, commit: str, path: str,
                   ignore_whitespace: bool = False) -> tuple[set[int], set[int]]:
    """(removed_old_lines, added_new_lines) of `commit` for `path`.

    `ignore_whitespace` drops lines the commit only re-indented."""
    ws = ["-w"] if ignore_whitespace else []
    r = _gitt(root, "diff", "-U0", "--no-color", "--no-ext-diff", *ws,
              f"{commit}^", commit, "--", path)
    removed: set[int] = set()
    added: set[int] = set()
    if r.returncode != 0:
        return removed, added
    for line in r.stdout.splitlines():
        m = HUNK_RE.match(line)
        if not m:
            continue
        old_start = int(m.group(1))
        old_count = 1 if m.group(2) is None else int(m.group(2))
        new_start = int(m.group(3))
        new_count = 1 if m.group(4) is None else int(m.group(4))
        removed.update(range(old_start, old_start + old_count))
        added.update(range(new_start, new_start + new_count))
    return removed, added


def blame_origins(root: Path, rev: str, path: str,
                  lines: Iterable[int]) -> list[tuple[str, int]]:
    """(origin sha, line number in the origin commit) for each blamed line."""
    out: list[tuple[str, int]] = []
    runs: list[tuple[int, int]] = []
    for n in sorted(set(lines)):
        if runs and n == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], n)
        else:
            runs.append((n, n))
    for a, b in runs:
        r = _gitt(root, "blame", "--porcelain", "-L", f"{a},{b}", rev, "--", path)
        if r.returncode != 0:
            continue
        for line in r.stdout.splitlines():
            m = _BLAME_HDR_RE.match(line)
            if m:
                out.append((m.group(1), int(m.group(2))))
    return out


def blame_records(root: Path, rev: str, path: str,
                  lines: Iterable[int]) -> list[tuple[str, int, str]]:
    """(origin sha, line number in the origin commit, path in the origin commit).

    Same porcelain parse as `blame_origins`; the `filename` line maps a renamed
    file to its path in the introducing commit.
    """
    out: list[tuple[str, int, str]] = []
    runs: list[tuple[int, int]] = []
    for n in sorted(set(lines)):
        if runs and n == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], n)
        else:
            runs.append((n, n))
    for a, b in runs:
        r = _gitt(root, "blame", "--porcelain", "-L", f"{a},{b}", rev, "--", path)
        if r.returncode != 0:
            continue
        names: dict[str, str] = {}
        pending: list[tuple[str, int]] = []
        for line in r.stdout.splitlines():
            m = _BLAME_HDR_RE.match(line)
            if m:
                pending.append((m.group(1), int(m.group(2))))
            elif line.startswith("filename ") and pending:
                names[pending[-1][0]] = line[len("filename "):]
        out.extend((sha, orig, names.get(sha, path)) for sha, orig in pending)
    return out


def subject(root: Path, sha: str) -> str:
    r = _gitt(root, "log", "-1", "--format=%s", sha)
    if r.returncode != 0:
        raise EvalUsageError(f"git log failed for {sha}: {r.stderr.strip()}")
    return r.stdout.strip()


def commit_time(root: Path, sha: str) -> int:
    r = _gitt(root, "log", "-1", "--format=%ct", sha)
    if r.returncode != 0:
        raise EvalUsageError(f"git log failed for {sha}: {r.stderr.strip()}")
    return int(r.stdout.strip())


def is_ancestor(root: Path, a: str, b: str) -> bool:
    return _gitt(root, "merge-base", "--is-ancestor", a, b).returncode == 0


def fix_commits_between(root: Path, since_ts: int, until_ts: int, ref: str) -> list[str]:
    r = _gitt(root, "log", "--format=%H%x09%s", f"--since=@{int(since_ts)}",
              f"--until=@{int(until_ts)}", ref)
    if r.returncode != 0:
        return []
    shas: list[str] = []
    for line in r.stdout.splitlines():
        sha, _, subj = line.partition("\t")
        if _FIX_SUBJECT_RE.match(subj):
            shas.append(sha)
    return shas


def blamed_by_fix_within(root: Path, commit: str, window_days: int, ref: str) -> list[str]:
    r = _gitt(root, "diff", "-z", "--name-only", f"{commit}^", commit)
    touched = [p for p in r.stdout.split("\0") if p] if r.returncode == 0 else []
    t0 = commit_time(root, commit)
    blamed: list[str] = []
    for fix in fix_commits_between(root, t0, t0 + window_days * 86400, ref):
        for f in touched:
            removed, _ = diff_line_sets(root, fix, f)
            if any(sha == commit for sha, _ in blame_origins(root, f"{fix}^", f, removed)):
                blamed.append(fix)
                break
    return blamed


def case_blame_errors(case: dict, repo_root: Path, ref: str = "HEAD") -> list[str]:
    """The git checks one confirmed bug case must pass. `validate` and `grow` share them."""
    errors: list[str] = []
    cid, commit, fix = case["id"], case["commit"], case["fix_commit"]
    anc_ok = True
    for k, sha in (("commit", commit), ("fix_commit", fix)):
        if not is_ancestor(repo_root, sha, ref):
            errors.append(f"{cid}: {k} is not an ancestor of {ref}")
            anc_ok = False
    if not anc_ok:
        return errors
    if not subject(repo_root, commit).endswith(f"(#{case['pr']})"):
        errors.append(f"{cid}: commit subject does not end with (#{case['pr']})")
    if not subject(repo_root, fix).endswith(f"(#{case['fix_pr']})"):
        errors.append(f"{cid}: fix_commit subject does not end with (#{case['fix_pr']})")
    if commit == fix or not is_ancestor(repo_root, commit, fix):
        errors.append(f"{cid}: fix_commit must be later than commit")
    added_cache: dict[str, set[int]] = {}
    for field in ("expected", "also_accept"):
        for r in case.get(field, []):
            if r["path"] not in added_cache:
                added_cache[r["path"]] = diff_line_sets(repo_root, commit, r["path"])[1]
            if not set(range(r["start"], r["end"] + 1)) <= added_cache[r["path"]]:
                errors.append(f"{cid}: {field} range {r['path']}:{r['start']}-{r['end']} "
                              f"is outside the lines added by commit")
    corroborated = False
    for path in sorted({r["path"] for r in case["expected"]}):
        removed, _ = diff_line_sets(repo_root, fix, path)
        for sha, orig in blame_origins(repo_root, f"{fix}^", path, removed):
            if sha == commit and any(r["path"] == path and r["start"] <= orig <= r["end"]
                                     for r in case["expected"]):
                corroborated = True
    if not corroborated:
        errors.append(f"{cid}: blame does not corroborate: fix_commit removes no line "
                      f"originating from commit inside the expected ranges")
    return errors


def validate_git(root: Path, corpus: dict, *, ref: str = "HEAD", now: float) -> list[str]:
    errors: list[str] = []
    window_days = corpus["window_days"]
    confirmed = [c for c in corpus["cases"] if c["status"] == "confirmed"]
    if not confirmed:
        errors.append("no confirmed bug cases")
    for c in confirmed:
        errors.extend(case_blame_errors(c, root, ref))
    for c in corpus["clean"]:
        cid, commit = c["id"], c["commit"]
        if not is_ancestor(root, commit, ref):
            errors.append(f"{cid}: commit is not an ancestor of {ref}")
            continue
        if not subject(root, commit).endswith(f"(#{c['pr']})"):
            errors.append(f"{cid}: commit subject does not end with (#{c['pr']})")
        if commit_time(root, commit) + window_days * 86400 > now:
            errors.append(f"{cid}: too young: {window_days}-day window has not elapsed")
            continue
        for fix in blamed_by_fix_within(root, commit, window_days, ref):
            errors.append(f"{cid}: blamed by fix {fix[:12]}")
    return errors


# --- CLI -------------------------------------------------------------------

def _repo_root(arg: Optional[str]) -> Path:
    # Module-relative, so a base tree's own copy of this module resolves to that tree.
    return Path(arg) if arg else Path(__file__).resolve().parents[3]


def _cmd_validate(args: argparse.Namespace) -> int:
    root = _repo_root(args.repo)
    corpus_path = Path(args.corpus) if args.corpus else root / DEFAULT_CORPUS
    corpus = load_corpus(corpus_path)
    errors = validate_schema(corpus)
    if not errors:
        if _gitt(root, "rev-parse", "--verify", "--quiet", f"{args.ref}^{{commit}}").returncode != 0:
            raise EvalUsageError(f"bad ref: {args.ref}")
        for c in corpus["cases"]:
            if c["status"] == "unconfirmed":
                print(f"skip {c['id']} (unconfirmed)")
        errors = validate_git(root, corpus, ref=args.ref, now=time.time())
    if errors:
        for e in errors:
            print(f"FAIL {e}")
        return 1
    floor = floor_errors(corpus)
    if floor:
        for e in floor:
            print(f"error: {e}", file=sys.stderr)
        return 1
    n_conf = sum(1 for c in corpus["cases"] if c["status"] == "confirmed")
    n_unconf = len(corpus["cases"]) - n_conf
    print(f"validate ok: {n_conf} confirmed, {n_unconf} unconfirmed, "
          f"{len(corpus['clean'])} clean")
    return 0


# ---------------------------------------------------------------------------
# Phase 4: run and smoke
# ---------------------------------------------------------------------------

_TRAILING_PR_RE = re.compile(r"\s*\(#(\d+)\)\s*$")
SEAT_DEF = ".claude/agents/pr-slim-reviewer.md"
TMP_PREFIX = "reviewer-eval-"
# One important item: "`path:line` text", "`path:12-15` text", "`path` text" or bare "path:line".
_ITEM_RE = re.compile(r"^`?(?P<path>[^`\s:]+)(?::(?P<line>\d+)(?:[-\u2013]\d+)?)?`?")


def case_input(root: Path, commit: str) -> tuple[dict, str]:
    r = _gitt(root, "diff", "--no-color", "--no-ext-diff", f"{commit}^", commit)
    if r.returncode != 0:
        raise EvalUsageError(f"git diff failed for {commit}: {r.stderr.strip()}")
    diff = r.stdout
    if not diff.strip():
        raise EvalUsageError(f"empty diff for {commit}")
    subj = subject(root, commit)
    m = _TRAILING_PR_RE.search(subj)
    meta = {"number": int(m.group(1)) if m else 0,
            "title": _TRAILING_PR_RE.sub("", subj),
            "headRefOid": commit}
    return meta, diff


def extract_tree(root: Path, commit: str, dest: Path) -> None:
    """Write `commit`'s tree into `dest` with `git archive`; it reads the object store only."""
    p = subprocess.Popen(["git", "-C", str(root), "archive", "--format=tar", commit],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_base_env())
    try:
        with tarfile.open(fileobj=p.stdout, mode="r|") as tar:
            if hasattr(tarfile, "data_filter"):
                tar.extractall(dest, filter="data")
            else:  # pragma: no cover - Python without PEP 706 filters
                tar.extractall(dest)
    except tarfile.TarError as e:
        p.kill()
        p.wait()
        raise EvalUsageError(f"git archive failed for {commit}: {e}") from e
    finally:
        if p.stdout is not None:
            p.stdout.close()
    stderr = p.stderr.read().decode(errors="replace") if p.stderr is not None else ""
    if p.stderr is not None:
        p.stderr.close()
    if p.wait() != 0:
        raise EvalUsageError(f"git archive failed for {commit}: {stderr.strip()}")


def overlay_seat(root: Path, dest: Path) -> None:
    """Copy the current agent def into `dest`, so the def that runs is the def `v=` hashes."""
    try:
        data = (Path(root) / SEAT_DEF).read_bytes()
    except OSError as e:
        raise EvalUsageError(f"cannot read the seat def {SEAT_DEF}: {e}") from e
    target = Path(dest) / SEAT_DEF
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def _item_finding(item: str, prefixes: Sequence[str]) -> Finding:
    m = _ITEM_RE.match(item.strip())
    path = m.group("path") if m else ""
    line = int(m.group("line")) if m and m.group("line") else 0   # 0: no line, never a hit
    for pre in prefixes:
        pre = pre.rstrip("/")
        if pre and path.startswith(pre + "/"):
            path = path[len(pre) + 1:]
            break
    return Finding(source="slim-review", agent=slim_review.AGENT, path=normalize_path(path),
                   line=line, body=item, severity_hint="important")


def slim_findings(result: object, prefixes: Sequence[str] = ()) -> list[Finding]:
    """Important items only, as Findings. Nits never count. Any other shape raises."""
    if isinstance(result, dict) and isinstance(result.get("important"), list):
        items = result["important"]
    elif isinstance(result, list):
        items = result
    else:
        raise EvalUsageError("unparseable seat output")
    if not all(isinstance(i, str) for i in items):
        raise EvalUsageError("unparseable seat output")
    return [_item_finding(i, prefixes) for i in items]


def _tree_mb(dest: Path) -> float:
    total = 0
    for dirpath, _dirs, files in os.walk(dest):
        for f in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(dirpath, f)).st_size
    return total / 1_000_000


def run_case(root: Path, case: dict, llm: object, log: Optional[Callable[[str], None]], *,
             err: Optional[TextIO] = None) -> tuple[list[Finding], str]:
    """Review one case commit with the live seat. Returns (important findings, degraded reason)."""
    err = err if err is not None else sys.stderr
    meta, diff = case_input(root, case["commit"])
    body_r = _gitt(root, "log", "-1", "--format=%b", case["commit"])
    body = body_r.stdout if body_r.returncode == 0 else ""
    with tempfile.TemporaryDirectory(prefix=TMP_PREFIX) as tmp:
        t0 = time.monotonic()
        extract_tree(root, case["commit"], Path(tmp))
        t1 = time.monotonic()
        overlay_seat(root, Path(tmp))
        mb = _tree_mb(Path(tmp))
        rec = slim_review.run(llm, tmp, diff, "", meta["number"], meta["title"], body, None, log)
        t2 = time.monotonic()
        prefixes = (tmp, os.path.realpath(tmp))
    print(f"case {case['id']}: archive {mb:.1f} MB in {t1 - t0:.1f}s, review {t2 - t1:.1f}s",
          file=err)
    if not isinstance(rec, dict):
        raise EvalUsageError("unparseable seat output")
    degraded = str(rec.get("degraded") or "")
    return slim_findings(rec, prefixes), degraded


def format_category_line(bug: Sequence[tuple[str, CaseOutcome]], score: Score) -> str:
    parts = []
    for cat in CATEGORIES:
        outs = [o for c, o in bug if c == cat]
        parts.append(f"{cat}={sum(1 for o in outs if o.hit)}/{len(outs)}")
    return (f"by-category {' '.join(parts)} "
            f"clean-false-alarms={score.clean_flagged}/{score.clean_total}")


def run_eval(root: Path, corpus: dict, llm: object, out: TextIO,
             log: Optional[Callable[[str], None]], *, err: Optional[TextIO] = None,
             result: Optional[dict] = None, deadline: Optional[float] = None,
             first: Iterable[str] = (), cache: Optional[dict] = None) -> int:
    """Score the live slim seat over the corpus. Writes nothing in the repo tree.

    An errored or degraded case is a miss on a bug case and a degraded run on a clean case.
    It is listed on stderr and makes the exit code 1 after the score line prints.

    `deadline` is a `time.monotonic()` value. A case that would start at or after it is
    not reviewed: it joins `unscored`, adds no outcome, and also makes the exit code 1.
    Bug cases named in `first` are reviewed before the others, so a deadline cuts the
    old cases. When `result` is given it also gets `errored` and `unscored` id lists,
    and `case_hits` leaves out both.

    `cache` holds saved results in the `load_case_cache` shape. A usable entry replaces the
    review and costs no time budget. `result` then also gets `reused` ids and
    `case_results`, which holds every scored case and no errored one. None turns this off."""
    err = err if err is not None else sys.stderr
    errored: list[tuple[str, str]] = []
    unscored: list[str] = []
    first_ids = set(first)
    key = review_key(root) if cache is not None else ""
    case_results: dict = {"cases": {}, "clean": {}}
    reused: list[str] = []

    def reuse(group: str, case: dict) -> Optional[list[Finding]]:
        if cache is None:
            return None
        findings = cached_findings(cache, group, case, key, time.time())
        if findings is not None:
            case_results[group][case["id"]] = cache[group][case["id"]]
            reused.append(case["id"])
        return findings

    def out_of_time(case: dict) -> bool:
        if deadline is not None and time.monotonic() >= deadline:
            unscored.append(case["id"])
            return True
        return False

    def review(group: str, case: dict) -> tuple[list[Finding], str]:
        try:
            findings, degraded = run_case(root, case, llm, log, err=err)
        except EvalUsageError as e:
            findings, degraded = [], f"error: {e}"
        except HarnessError as e:
            # A refusal is about this case's input, so a re-run would stop here again. A usage
            # limit or an expired login hits every case and still ends the run.
            if e.kind != "llm-refusal":
                raise
            findings, degraded = [], e.kind
        if degraded:
            errored.append((case["id"], degraded))
        elif cache is not None:
            case_results[group][case["id"]] = cache_entry(key, case["commit"], findings,
                                                          int(time.time()))
        return findings, degraded

    bug: list[tuple[str, CaseOutcome]] = []
    confirmed = [x for x in corpus["cases"] if x["status"] == "confirmed"]
    confirmed.sort(key=lambda x: x["id"] not in first_ids)
    for case in confirmed:
        findings, degraded = reuse("cases", case), ""
        if findings is None:
            if out_of_time(case):
                continue
            findings, degraded = review("cases", case)
        hit = not degraded and case_hit(findings, accepted_ranges(case))
        bug.append((case_category(case), CaseOutcome(case["id"], "bug", tuple(findings),
                                                     (degraded,) if degraded else (), hit)))
    clean: list[CaseOutcome] = []
    for case in corpus["clean"]:
        findings, degraded = reuse("clean", case), ""
        if findings is None:
            if out_of_time(case):
                continue
            findings, degraded = review("clean", case)
        clean.append(CaseOutcome(case["id"], "clean", tuple(findings),
                                 (degraded,) if degraded else (), None))
    score = compute_score([o for _, o in bug], clean,
                          v=surface_hash_worktree(root), c=corpus_digest(corpus))
    if result is not None:
        result["score_line"] = format_score_line(score)
        result["errored"] = [cid for cid, _ in errored]
        result["unscored"] = list(unscored)
        skipped = set(result["errored"]) | set(unscored)
        result["case_hits"] = {o.id: o.hit for _, o in bug if o.id not in skipped}
        if cache is not None:
            result["case_results"] = case_results
            result["reused"] = list(reused)
    print(format_score_line(score), file=out)
    print(format_category_line(bug, score), file=out)
    if cache is not None:
        print(f"case cache: reused {len(reused)} saved results", file=err)
    for cid, why in errored:
        print(f"errored {cid}: {why}", file=err)
    for cid in unscored:
        print(f"unscored {cid}: time budget reached", file=err)
    return 1 if errored or unscored else 0


def run_corpus(corpus_path: Optional[Path], json_out: Optional[Path] = None,
               repo: Optional[str] = None, *, budget_s: Optional[float] = None,
               first: Iterable[str] = (), partial: bool = False,
               cache_path: Optional[Path] = None) -> int:
    """One paid scoring run. `json_out` gets the baseline-shaped result on exit 0.

    With `partial`, exit 1 (errored or unscored cases) also writes it, plus sorted
    `errored` and `unscored` id lists. `budget_s` stops new reviews after that many seconds.
    `cache_path` names saved case results to reuse. This function reads the file and never
    writes it. The result doc then carries `case_results` and `reused`."""
    root = _repo_root(repo)
    corpus_path = Path(corpus_path) if corpus_path else root / DEFAULT_CORPUS
    corpus = load_corpus(corpus_path)
    errors = validate_schema(corpus)
    if errors:
        raise EvalUsageError(f"corpus schema: {errors[0]}")
    llm = ClaudeCli(UsageLedger())

    def log(msg: str) -> None:
        print(msg, file=sys.stderr)

    result: dict = {}
    deadline = time.monotonic() + budget_s if budget_s is not None else None
    cache = load_case_cache(Path(cache_path)) if cache_path is not None else None
    try:
        rc = run_eval(root, corpus, llm, sys.stdout, log, result=result,
                      deadline=deadline, first=first, cache=cache)
    except HarnessError as e:
        print(f"error: {e.kind}: stopped; re-run once it clears", file=sys.stderr)
        return 3
    if json_out is not None and (rc == 0 or (partial and rc == 1)):
        doc = baseline_doc(result["score_line"], result["case_hits"])
        if partial:
            doc["errored"] = sorted(result["errored"])
            doc["unscored"] = sorted(result["unscored"])
        if cache is not None:
            doc["case_results"] = result["case_results"]
            doc["reused"] = sorted(result["reused"])
        Path(json_out).write_text(dump_baseline(doc), encoding="utf-8")
    return rc


def _cmd_run(args: argparse.Namespace) -> int:
    return run_corpus(args.corpus, json_out=args.json_out, repo=args.repo)


CASE_CACHE_PATH = "tools/postplan-harness/fixtures/reviewer-eval/case-results.json"
# The cron runs every 7 days. 27 days reuses an entry on the next three weekly runs and
# reviews the case again on the fourth, so model or CLI drift still shows up monthly.
CASE_CACHE_MAX_AGE_S = 27 * 86400


def review_key(root: Path) -> str:
    """Names everything but the case that shapes a review: the surface hash plus the source
    of the functions that build the seat's input, call the CLI and read its answer, plus
    the call limits. The "surface:" prefix keeps gitleaks from reading the saved hash as a
    secret: its generic rule takes no colon in a value."""
    cli = llm_adapter.ClaudeCli
    builders = (run_case, case_input, _gitt, extract_tree, overlay_seat, subject,
                normalize_path, _item_finding, slim_findings,
                llm_adapter._tooled_argv, llm_adapter._tooled_env,
                llm_adapter._apply_extra_env, llm_adapter._inherited_env,
                llm_adapter._run_reaped, cli._child_env, cli.call_tooled)
    src = "".join(inspect.getsource(f) for f in builders)
    src += _ITEM_RE.pattern + _TRAILING_PR_RE.pattern
    src += repr((llm_adapter.TOOLED_MAX_TURNS, llm_adapter.TOOLED_TIMEOUT,
                 llm_adapter.MAX_PROMPT_BYTES, llm_adapter.PERSIST_TOOLS,
                 llm_adapter.GIT_LOCATION_ENV))
    return f"surface:{surface_hash_worktree(root)}-{hashlib.sha256(src.encode()).hexdigest()[:12]}"


def load_case_cache(path: Path) -> dict:
    """Saved case results by group. A missing or malformed file reads as empty, so every
    case is reviewed."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc["schema_version"] != 1:
            raise ValueError("unknown case cache schema")
        return {"cases": dict(doc["cases"]), "clean": dict(doc["clean"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"cases": {}, "clean": {}}


def cached_findings(cache: dict, group: str, case: dict, key: str,
                    now: float) -> Optional[list[Finding]]:
    """The saved findings for this case, or None when it must be reviewed again."""
    try:
        entry = cache[group][case["id"]]
        if entry["key"] != key:
            return None
        if entry["commit"] != case["commit"]:
            return None
        if not 0 <= now - entry["reviewed_at"] <= CASE_CACHE_MAX_AGE_S:
            return None
        findings, _scored, degraded = parse_entry(entry)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return None if degraded else findings


def parse_entry(data: dict) -> tuple[list[Finding], list[dict], list[str]]:
    """One saved case result in the `cache_entry` shape. Raises on a malformed entry."""
    raw = data["findings"]
    if not isinstance(raw, list) or not all(isinstance(f["path"], str) for f in raw):
        raise ValueError("malformed findings")
    findings = [Finding(source=f["source"], agent=f["agent"], path=f["path"],
                        line=int(f["line"]), body="", score=f["score"])
                for f in raw]
    scored = [dict(s) for s in data["scored"]]
    degraded = [str(d) for d in data["degraded"]]
    return findings, scored, degraded


def case_outcome(case: dict, kind: str, per_run: Sequence[Sequence[Finding]],
                 degraded: Sequence[str]) -> CaseOutcome:
    """A bug case hits only when every run hits; a clean case keeps its worst run."""
    worst = max(per_run, key=len)
    if kind == "bug":
        expected = accepted_ranges(case)
        hit = all(case_hit(f, expected) for f in per_run)
        return CaseOutcome(case["id"], "bug", tuple(worst), tuple(degraded), hit)
    return CaseOutcome(case["id"], "clean", tuple(worst), tuple(degraded), None)


def score_from_entries(corpus: dict, entries: dict, *, v: str,
                       c: Optional[str] = None) -> Score:
    """Score the whole corpus from one run-1 cache entry per case. `entries` is
    {"cases": {cid: entry}, "clean": {cid: entry}}. `run_eval` and the reviewer bar
    both score through `case_outcome` and `compute_score`."""
    bug_out: list[CaseOutcome] = []
    clean_out: list[CaseOutcome] = []
    for group, kind, cases, out in (
            ("cases", "bug", [x for x in corpus["cases"] if x["status"] == "confirmed"], bug_out),
            ("clean", "clean", list(corpus["clean"]), clean_out)):
        table = entries.get(group) or {}
        for case in cases:
            if case["id"] not in table:
                raise EvalUsageError(f"missing cache entry {case['id']}")
            findings, _scored, degraded = parse_entry(table[case["id"]])
            out.append(case_outcome(case, kind, [findings], degraded))
    return compute_score(bug_out, clean_out, v=v,
                         c=corpus_digest(corpus) if c is None else c)


def cache_entry(key: str, commit: str, findings: Sequence[Finding], reviewed_at: int) -> dict:
    """One scored review. The finding text is left out, because scoring reads path and line."""
    return {"key": key, "commit": commit, "reviewed_at": reviewed_at,
            "findings": [{"source": f.source, "agent": f.agent, "path": f.path,
                          "line": f.line, "score": f.score} for f in findings],
            "scored": [],
            "degraded": []}


def write_case_cache(path: Path, results: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema_version": 1, "cases": results["cases"], "clean": results["clean"]}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _cmd_bar(args: argparse.Namespace) -> int:
    from . import reviewer_bar
    path = args.record_path or reviewer_bar.default_record_path()
    verdict = reviewer_bar.check(_repo_root(args.repo), path)
    if verdict.passed:
        print(f"reviewer-bar: PASS {verdict.reason}")
        return 0
    print(f"reviewer-bar: FAIL {verdict.reason}")
    return 1


# ---------------------------------------------------------------------------
# Phase 5: mine (the miner lives in reviewer_eval_mine.py)
# ---------------------------------------------------------------------------

def _cmd_mine(args: argparse.Namespace) -> int:
    from . import reviewer_eval_mine as mine
    root = _repo_root(args.repo)
    now = time.time()
    if args.mine_cmd == "bugs":
        since = args.since or datetime.datetime.fromtimestamp(
            now - 180 * 86400, datetime.timezone.utc).date().isoformat()
        return mine.mine_bugs(root, ref=args.ref, since=since, limit=args.limit,
                              out=sys.stdout)
    return mine.mine_clean(root, ref=args.ref, window_days=args.window_days,
                           limit=args.limit, now=now, out=sys.stdout)


# ---------------------------------------------------------------------------
# grow, compare, weekly (the logic lives in reviewer_eval_grow.py)
# ---------------------------------------------------------------------------

def _cmd_grow(args: argparse.Namespace) -> int:
    from . import reviewer_eval_grow as grow
    root = _repo_root(args.repo)
    corpus_path = Path(args.corpus) if args.corpus else root / DEFAULT_CORPUS
    try:
        corpus = grow.load_corpus(corpus_path)
        window_days = corpus["window_days"]
        since = args.since or grow.default_since(window_days)
        candidates = grow.mined_candidates(root, args.ref, since)
        new_corpus, report = grow.grow_corpus(corpus, candidates, args.max_new, window_days,
                                              root, args.ref)
    except grow.GrowError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except grow.EvalUsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                     encoding="utf-8")
    if report["added"] and not args.dry_run:
        corpus_path.write_text(grow.dump_corpus(new_corpus), encoding="utf-8")
    for item in report["skipped"]:
        print(f"skip #{item['intro_pr']} {item['fix_commit'][:12]}: {item['reason']}")
    print(f"added={len(report['added'])} skipped={len(report['skipped'])}")
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    from . import reviewer_eval_grow as grow
    baseline_path = Path(args.baseline) if args.baseline else _repo_root(None) / BASELINE_PATH
    try:
        baseline = grow.read_baseline(baseline_path)
        current = grow.read_baseline(Path(args.current))
    except grow.EvalUsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    result = grow.compare_runs(baseline, current)
    if args.write:
        baseline_path.write_text(dump_baseline(current), encoding="utf-8")
    if args.report:
        Path(args.report).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                                     encoding="utf-8")
    print(grow.compare_line(result))
    return 1 if result["drop"] else 0


# The job limit is 180 minutes; 90 minutes of budget plus one worst-case case (2400s seat
# ceiling plus one retry) still fits.
WEEKLY_BUDGET_S = 5400


def _cmd_weekly(args: argparse.Namespace) -> int:
    from . import reviewer_eval_grow as grow

    def run_fn(corpus_path: Path, json_out: Path, first: Iterable[str] = ()) -> int:
        return run_corpus(corpus_path, json_out=json_out, repo=args.repo,
                          budget_s=WEEKLY_BUDGET_S, first=first, partial=True,
                          cache_path=_repo_root(args.repo) / CASE_CACHE_PATH)

    try:
        return grow.run_weekly(Path(args.out_dir), args.dry_run, args.max_new, run_fn,
                               args.bot_pr_open, repo=args.repo)
    except grow.EvalUsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


# ---------------------------------------------------------------------------
# Phase 6: hash and check-claim (the CI binding of a PR-body score to the surface)
# ---------------------------------------------------------------------------

SKIP_RE = re.compile(r"<!--\s*reviewer-eval-skip:\s*(.*?)\s*-->")
REGRESSION_RE = re.compile(r"<!--\s*reviewer-eval-regression-ok:\s*(.*?)\s*-->")
BEFORE_LABEL = "Reviewer eval before:"
AFTER_LABEL = "Reviewer eval after:"
_BEFORE_RE = re.compile("^" + re.escape(BEFORE_LABEL) + r"[ \t]*(.+)$", re.M)
_AFTER_RE = re.compile("^" + re.escape(AFTER_LABEL) + r"[ \t]*(.+)$", re.M)
MIN_WAIVER_REASON = 15
# check-claim compares before.c with the head corpus, so the base run must score this
# branch's corpus file. `run` prints the score line first and a by-category line after it.
CLAIM_HOWTO = (f"run `bin/reviewer-eval run --corpus <absolute path to this branch's "
               f"{DEFAULT_CORPUS}>` on a checkout of the base and `bin/reviewer-eval run` "
               f"on this branch, then paste each first output line (`reviewer-eval v=...`) "
               f"into the PR body as 'Reviewer eval before: <base line>' and "
               f"'Reviewer eval after: <branch line>'")


def _corpus_at_ref(root: Path, ref: str) -> dict:
    raw = read_git_ref(root, ref, DEFAULT_CORPUS)
    if raw is None:
        raise EvalUsageError(f"corpus absent at {ref}: {DEFAULT_CORPUS}")
    try:
        corpus = json.loads(raw.decode("utf-8"))
        corpus_digest(corpus)
    except (ValueError, KeyError, TypeError) as e:
        raise EvalUsageError(f"corpus at {ref} is not a valid corpus: {e}") from e
    return corpus


def _cmd_hash(args: argparse.Namespace) -> int:
    root = _repo_root(args.repo)
    if args.ref:
        v = surface_hash_ref(root, args.ref)
        c = corpus_digest(_corpus_at_ref(root, args.ref))
    else:
        v = surface_hash_worktree(root)
        c = corpus_digest(load_corpus(root / DEFAULT_CORPUS))
    print(f"v={v} c={c}")
    return 0


BASELINE_PATH = "tools/postplan-harness/fixtures/reviewer-eval/baseline.json"


def baseline_doc(score_line: Optional[str], case_hits: dict) -> dict:
    """The one baseline/run-result shape. case_hits: {case_id: bool}."""
    return {"schema_version": 1, "score_line": score_line,
            "cases": {cid: {"hit": bool(h)} for cid, h in sorted(case_hits.items())}}


def parse_baseline(text: str) -> Optional[dict]:
    """Parse baseline JSON text. Returns the dict, or None when unparseable or wrong shape."""
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    if not isinstance(doc, dict) or doc.get("schema_version") != 1 or not isinstance(doc.get("cases"), dict):
        return None
    if not all(isinstance(c, dict) for c in doc["cases"].values()):
        return None
    return doc


def dump_baseline(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def baseline_hits(root: Path, ref: str) -> Optional[int]:
    """Recall hits of the committed baseline at `ref`; None when absent or never scored."""
    raw = read_git_ref(root, ref, BASELINE_PATH)
    if raw is None:
        return None
    doc = parse_baseline(raw.decode("utf-8", errors="replace"))
    if doc is None or not doc["cases"]:
        return None
    return sum(1 for c in doc["cases"].values() if c.get("hit") is True)


def check_claim(root: Path, base: str, head: str, body_loader: Callable[[], str], *,
                out: Optional[TextIO] = None, err: Optional[TextIO] = None) -> int:
    """Strict check, softened to a warning while the base ref's baseline recall is 0.
    The baseline is read at base so a PR cannot loosen its own gate."""
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    rc = _check_claim_strict(root, base, head, body_loader, out=out, err=err)
    if rc != 1:
        return rc
    try:
        hits = baseline_hits(root, base)
    except SurfaceError as e:
        print(f"check-reviewer-eval: {e}", file=err)
        return 2
    if hits:
        return 1
    print(f"check-reviewer-eval: WARNING: not blocking, because the baseline recall at {base} "
          f"is {'absent' if hits is None else '0'} ({BASELINE_PATH}); the gate blocks once "
          f"the baseline recall is above 0", file=err)
    return 0


def _check_claim_strict(root: Path, base: str, head: str, body_loader: Callable[[], str], *,
                        out: TextIO, err: TextIO) -> int:
    """Bind a PR body's before/after score lines to the surface at base/head and the corpus at head."""
    try:
        v_base = surface_hash_ref(root, base)
        v_head = surface_hash_ref(root, head)
    except SurfaceError as e:
        print(f"check-reviewer-eval: {e}", file=err)
        return 2
    try:
        c_head = corpus_digest(_corpus_at_ref(root, head))
    except (EvalUsageError, SurfaceError) as e:
        print(f"check-reviewer-eval: {e}", file=err)
        return 2
    try:
        c_base: Optional[str] = corpus_digest(_corpus_at_ref(root, base))
    except EvalUsageError:
        c_base = None   # a base with no readable corpus counts as a corpus change
    if v_base == v_head and c_base == c_head:
        print(f"reviewer-eval: review surface unchanged (v={v_base} c={c_head})", file=out)
        return 0
    try:
        body = body_loader()
    except (EvalUsageError, SurfaceError) as e:
        print(f"check-reviewer-eval: {e}", file=err)
        return 2
    body = body.replace("\r\n", "\n")

    skip = SKIP_RE.search(body)
    if skip:
        reason = skip.group(1)
        if len(reason) >= MIN_WAIVER_REASON:
            print(f"reviewer-eval-skip: {reason}", file=out)
            return 0
        print("check-reviewer-eval: malformed reviewer-eval-skip waiver (reason < 15 chars)",
              file=err)
        return 1

    hint = CLAIM_HOWTO
    befores, afters = _BEFORE_RE.findall(body), _AFTER_RE.findall(body)
    if len(befores) != 1 or len(afters) != 1:
        print(f"check-reviewer-eval: review surface or corpus changed (v {v_base} -> {v_head}, "
              f"c {c_base} -> {c_head}); the PR body "
              f"needs exactly one 'Reviewer eval before:' and one 'Reviewer eval after:' line "
              f"(found {len(befores)} and {len(afters)}); {hint}", file=err)
        return 1
    try:
        before, after = parse_score_line(befores[0]), parse_score_line(afters[0])
    except EvalUsageError as e:
        print(f"check-reviewer-eval: {e}; {hint}", file=err)
        return 1

    bad = False
    for label, claimed, expected in (("before.v", before.v, v_base), ("after.v", after.v, v_head),
                                     ("before.c", before.c, c_head), ("after.c", after.c, c_head)):
        if claimed != expected:
            print(f"check-reviewer-eval: {label} mismatch: expected {expected}, claimed {claimed}",
                  file=err)
            bad = True
    for label, sc in (("before", before), ("after", after)):
        if sc.degraded != 0:
            print(f"check-reviewer-eval: {label} score is degraded (degraded={sc.degraded}); "
                  f"rerun until degraded=0", file=err)
            bad = True
    if bad:
        return 1

    try:
        worse = is_worse(before, after)
    except EvalUsageError as e:
        print(f"check-reviewer-eval: {e}", file=err)
        return 1
    if worse:
        reg = REGRESSION_RE.search(body)
        if reg and len(reg.group(1)) >= MIN_WAIVER_REASON:
            print(f"reviewer-eval-regression-ok: {reg.group(1)}", file=out)
            return 0
        print("check-reviewer-eval: the review got worse (fewer hits or more false alarms) and "
              "the PR body has no valid '<!-- reviewer-eval-regression-ok: <reason, 15+ chars> -->'",
              file=err)
        return 1
    print("reviewer-eval: before/after claim matches base and head", file=out)
    return 0


def _gh_body_loader(gh: str, pr: str, root: Path) -> Callable[[], str]:
    def load() -> str:
        try:
            r = subprocess.run([gh, "pr", "view", pr, "--json", "body", "-q", ".body"],
                               cwd=root, capture_output=True, text=True, check=False,
                               env=_base_env())
        except OSError as e:
            raise EvalUsageError(f"gh failed for PR {pr}: {e}") from e
        if r.returncode != 0:
            raise EvalUsageError(f"gh pr view failed for PR {pr}")
        return r.stdout
    return load


def _file_body_loader(path: str) -> Callable[[], str]:
    def load() -> str:
        try:
            return Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise EvalUsageError(f"cannot read body file {path}: {e}") from e
    return load


ADVISORY_ADVICE = (CLAIM_HOWTO[0].upper() + CLAIM_HOWTO[1:]
                   + ", or add a reviewer-eval-skip waiver.")


def check_claim_advisory(root: Path, base: str, head: str, body_loader: Callable[[], str], *,
                         out: Optional[TextIO] = None, err: Optional[TextIO] = None,
                         summary_path: Optional[str] = None) -> int:
    """The strict check as a CI warning that never fails the job.

    It skips check_claim's zero-baseline softening: that softening only exists so the gate
    never blocks, and this mode never blocks anyway."""
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    buf = io.StringIO()
    rc = _check_claim_strict(root, base, head, body_loader, out=out, err=buf)
    text = buf.getvalue()
    err.write(text)
    if rc == 0:
        return 0
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    reason = lines[-1].removeprefix("check-reviewer-eval: ") if lines else f"check-claim exit {rc}"
    reason = reason.rstrip(".")
    if rc == 1:
        title, sentence = "Reviewer eval score owed", f"{reason}. {ADVISORY_ADVICE}"
    else:
        # rc 2: the check itself failed (bad ref, unreadable corpus or body); no score is owed yet.
        title = "Reviewer eval check broke"
        sentence = (f"the reviewer-eval claim check could not run (exit {rc}): {reason}. "
                    f"Fix the error and re-run the job.")
    print(f"::warning title={title}::{sentence}", file=out)
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write(f"{title}: {sentence}\n")
    return 0


def _cmd_check_claim(args: argparse.Namespace) -> int:
    root = _repo_root(args.repo)
    loader = _gh_body_loader(args.gh, args.pr, root) if args.pr else _file_body_loader(args.body_file)
    if args.advisory:
        return check_claim_advisory(root, args.base, args.head, loader,
                                    summary_path=os.environ.get("GITHUB_STEP_SUMMARY") or None)
    return check_claim(root, args.base, args.head, loader)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="reviewer_eval")
    sub = parser.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="validate the corpus offline against git history")
    v.add_argument("--corpus", metavar="PATH", default=None)
    v.add_argument("--repo", metavar="DIR", default=None)
    v.add_argument("--ref", metavar="REF", default="HEAD")
    v.set_defaults(func=_cmd_validate)
    rn = sub.add_parser("run", help="score the live slim seat over the corpus (paid Opus calls)")
    rn.add_argument("--corpus", metavar="PATH", default=None)
    rn.add_argument("--repo", metavar="DIR", default=None)
    rn.add_argument("--json-out", metavar="PATH", default=None,
                    help="also write the per-case result as JSON (exit 0 only)")
    rn.set_defaults(func=_cmd_run)
    gr = sub.add_parser("grow", help="append mined cases that pass the blame check")
    gr.add_argument("--corpus", metavar="PATH", default=None)
    gr.add_argument("--repo", metavar="DIR", default=None)
    gr.add_argument("--ref", metavar="REF", default="HEAD")
    gr.add_argument("--since", metavar="YYYY-MM-DD", default=None)
    gr.add_argument("--max-new", type=int, default=5)
    gr.add_argument("--report", metavar="PATH", default=None)
    gr.add_argument("--dry-run", action="store_true")
    gr.set_defaults(func=_cmd_grow)
    cp = sub.add_parser("compare", help="compare a run result with the committed baseline")
    cp.add_argument("--baseline", metavar="PATH", default=None)
    cp.add_argument("--current", metavar="PATH", required=True)
    cp.add_argument("--write", action="store_true", help="replace the baseline with --current")
    cp.add_argument("--report", metavar="PATH", default=None)
    cp.set_defaults(func=_cmd_compare)
    wk = sub.add_parser("weekly", help="grow, score and compare (paid when cases are added)")
    wk.add_argument("--out-dir", metavar="DIR", required=True)
    wk.add_argument("--repo", metavar="DIR", default=None)
    wk.add_argument("--dry-run", action="store_true")
    wk.add_argument("--max-new", type=int, default=5)
    wk.add_argument("--bot-pr-open", action="store_true")
    wk.set_defaults(func=_cmd_weekly)
    mn = sub.add_parser("mine", help="print corpus candidates from history (writes nothing)")
    msub = mn.add_subparsers(dest="mine_cmd", required=True)
    mb = msub.add_parser("bugs", help="fixes that blame back to an introducing PR")
    mb.add_argument("--since", metavar="YYYY-MM-DD", default=None)
    mb.add_argument("--ref", metavar="REF", default="HEAD")
    mb.add_argument("--limit", type=int, default=40)
    mb.add_argument("--repo", metavar="DIR", default=None)
    mb.set_defaults(func=_cmd_mine)
    mc = msub.add_parser("clean", help="settled PRs no later fix blamed")
    mc.add_argument("--window-days", type=int, default=30)
    mc.add_argument("--ref", metavar="REF", default="HEAD")
    mc.add_argument("--limit", type=int, default=20)
    mc.add_argument("--repo", metavar="DIR", default=None)
    mc.set_defaults(func=_cmd_mine)
    h = sub.add_parser("hash", help="print v=<surface hash> c=<corpus digest> for the tree or a ref")
    h.add_argument("--ref", metavar="REF", default=None)
    h.add_argument("--repo", metavar="DIR", default=None)
    h.set_defaults(func=_cmd_hash)
    cc = sub.add_parser("check-claim", help="check a PR body's before/after claim (CI gate)")
    cc.add_argument("--repo", metavar="DIR", default=None)
    cc.add_argument("--base", metavar="REF", required=True)
    cc.add_argument("--head", metavar="REF", default="HEAD")
    grp = cc.add_mutually_exclusive_group(required=True)
    grp.add_argument("--pr", metavar="N", default=None)
    grp.add_argument("--body-file", metavar="PATH", default=None)
    cc.add_argument("--gh", metavar="CMD", default="gh")
    cc.add_argument("--advisory", action="store_true",
                    help="print a CI warning instead of failing; always exits 0")
    cc.set_defaults(func=_cmd_check_claim)
    b = sub.add_parser("bar", help="pass/fail on the owner's reviewer bar for the current v and c")
    b.add_argument("--record-path", default=None)
    b.add_argument("--repo", metavar="DIR", default=None)
    b.set_defaults(func=_cmd_bar)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (EvalUsageError, SurfaceError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
