"""LLM calls eval: score the harness's pr-copy and manual-test classification calls.

Renders the production prompts from a committed corpus of small diffs, sends each to the
production model through the production client, and scores the raw validated reply by
code. No model grades another. Run as `python3 -m harness.llm_calls_eval` from
tools/postplan-harness. See ibl5/docs/llm-calls-eval.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Optional, TextIO

from . import llm_calls, schemas
from .adapters.llm import ClaudeCli
from .adapters.probe import allowed
from .classify import classify
from .reviewer_eval import (MODEL_MAP_SOURCE, EvalUsageError, SurfaceError, extract_model_map,
                            load_corpus, read_worktree)
from .schemas import COMMIT_TYPES
from .state import Classification, HarnessError, PlanInfo, UsageLedger

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "tools/postplan-harness/fixtures/llm-calls-eval/corpus.json"
BRANCH = "eval-branch"   # never the case id: an id would leak the label into the prompt
# Restated from runner.py; the drift test fails when the two differ.
PLAN_BLIND_BODY = ("(no section; classify from diff summary whether any human-judgment "
                   "verification is required)")
SCHEMA_VERSION = 1
SCORE_LINE_PREFIX = "llm-calls-eval"


# ---------------------------------------------------------------------------
# Rendering: a case's diff goes through the real classifier and prompt builders
# ---------------------------------------------------------------------------

_GIT_CONFIG = (("user.name", "eval"), ("user.email", "eval@example.invalid"),
               ("commit.gpgsign", "false"),
               ("diff.noprefix", "false"), ("diff.mnemonicPrefix", "false"),
               ("diff.algorithm", "myers"), ("core.abbrev", "7"))


def _git_env() -> dict:
    # A git hook sets some of these, and they would point every call at the real repo.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") or k == "GIT_EXEC_PATH"}
    env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = "2026-01-01T00:00:00Z"
    env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def _git(repo: Path, *argv: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *argv], env=_git_env(), capture_output=True,
                          check=True, encoding="utf-8").stdout


def _write_side(repo: Path, files: list, side: str) -> None:
    for entry in files:
        path = repo / entry["path"]
        if entry[side] is None:
            path.unlink(missing_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry[side], encoding="utf-8")


def build_classification(case: dict, repo_dir: Path) -> Classification:
    """Build a throwaway repo for the case and run the production classifier on it."""
    repo = Path(repo_dir)
    _git(repo, "init", "-q", "--template=")  # an empty template: no hooks to run
    _git(repo, "symbolic-ref", "HEAD", f"refs/heads/{BRANCH}")
    for key, value in _GIT_CONFIG:
        _git(repo, "config", key, value)
    _write_side(repo, case["files"], "before")
    _git(repo, "add", "-A", "-f")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/master", "HEAD")
    _write_side(repo, case["files"], "after")
    _git(repo, "add", "-A", "-f")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "change")
    # The same three reads the live git adapter makes, with a scrubbed environment.
    base = _git(repo, "merge-base", "origin/master", "HEAD").strip()
    diff = _git(repo, "diff", base)
    files = [f for f in _git(repo, "diff", "--name-only", "-z", base).split("\0") if f]
    modified = [f for f in _git(repo, "diff", "--diff-filter=M", "--name-only", "-z",
                                base).split("\0") if f]
    return classify(files, diff, modified)


def build_plan_info(found: bool) -> PlanInfo:
    return PlanInfo(found=found)


def render_prompt(case, repo_dir):
    cls = build_classification(case, repo_dir)
    if case["call"] == "pr-copy":
        excerpt = case["plan_excerpt"]
        plan = build_plan_info(found=bool(excerpt))
        prompt = llm_calls.pr_copy_prompt(BRANCH, cls, plan, excerpt)
    elif case["call"] == "manual-classify":
        prompt = llm_calls.manual_classify_prompt(PLAN_BLIND_BODY, cls)
    else:
        rows = [SimpleNamespace(number=str(r["n"]), text=r["text"]) for r in case["rows"]]
        prompt = llm_calls.manual_recheck_prompt(rows, cls)
    return cls, prompt


def _render_in_tempdir(case: dict):
    with tempfile.TemporaryDirectory(prefix="llm-calls-eval-") as tmp:
        return render_prompt(case, Path(tmp))


# ---------------------------------------------------------------------------
# Corpus check: catch the wrong labels that the diff, the plan excerpt or the row text can show.
# Not checked, so the author must get them right: the door, a type list without feat, a hold row.
# ---------------------------------------------------------------------------

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_TOP_KEYS = {"schema_version", "cases"}
_CASE_KEYS = {
    "pr-copy": {"id", "call", "why", "files", "plan_excerpt", "expect"},
    "manual-classify": {"id", "call", "why", "files", "expect"},
    "manual-recheck": {"id", "call", "why", "files", "rows"},
}
_EXPECT_KEYS = {"pr-copy": {"types", "door", "mentions"}, "manual-classify": {"held"}}
_FILE_KEYS = {"path", "before", "after"}
_ROW_KEYS = {"n", "text", "want"}
_DOORS = ("one-way", "two-way")


def _keys_ok(label: str, obj: object, keys: set, errors: list) -> bool:
    if not isinstance(obj, dict):
        errors.append(f"{label}: not an object")
        return False
    for k in sorted(keys - set(obj)):
        errors.append(f"{label}: missing key {k}")
    for k in sorted(set(obj) - keys):
        errors.append(f"{label}: unknown key {k}")
    return set(obj) == keys


def _str_list(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(s, str) and s for s in value)


def _check_files(cid: str, files: object, errors: list) -> None:
    if not isinstance(files, list) or not files:
        errors.append(f"{cid}: files must be a non-empty list")
        return
    for entry in files:
        if not _keys_ok(f"{cid} file", entry, _FILE_KEYS, errors):
            continue
        path = entry["path"]
        if (not isinstance(path, str) or not path or os.path.isabs(path)
                or ".." in path.split("/")):
            errors.append(f"{cid}: file path {path!r} is not a relative path without ..")
        for side in ("before", "after"):
            if entry[side] is not None and not isinstance(entry[side], str):
                errors.append(f"{cid}: file {side} must be a string or null")


def _check_case_shape(case: object, errors: list) -> None:
    if (not isinstance(case, dict) or not isinstance(case.get("call"), str)
            or case["call"] not in _CASE_KEYS):
        errors.append(f"case {case.get('id') if isinstance(case, dict) else case!r}: unknown call")
        return
    call, cid = case["call"], case.get("id")
    if not _keys_ok(str(cid), case, _CASE_KEYS[call], errors):
        return
    if not isinstance(cid, str) or not _ID_RE.match(cid):
        errors.append(f"{cid}: id must match {_ID_RE.pattern}")
    if not isinstance(case["why"], str):
        errors.append(f"{cid}: why must be a string")
    _check_files(cid, case["files"], errors)
    if call in _EXPECT_KEYS:
        expect = case["expect"]
        if not _keys_ok(f"{cid} expect", expect, _EXPECT_KEYS[call], errors):
            return
    if call == "pr-copy":
        if not isinstance(case["plan_excerpt"], str):
            errors.append(f"{cid}: plan_excerpt must be a string")
        if not _str_list(expect["types"]) or not set(expect["types"]) <= COMMIT_TYPES:
            errors.append(f"{cid}: types must be conventional-commit types")
        if expect["door"] not in _DOORS:
            errors.append(f"{cid}: door must be one-way or two-way")
        if not isinstance(expect["mentions"], list) or not all(map(_str_list, expect["mentions"])):
            errors.append(f"{cid}: mentions must be a list of word lists")
    elif call == "manual-classify":
        if not isinstance(expect["held"], bool):
            errors.append(f"{cid}: held must be true or false")
    else:
        rows = case["rows"]
        if not isinstance(rows, list) or not rows:
            errors.append(f"{cid}: rows must be a non-empty list")
            return
        for i, row in enumerate(rows, 1):
            if not _keys_ok(f"{cid} row", row, _ROW_KEYS, errors):
                continue
            if row["n"] != i:
                errors.append(f"{cid}: row numbers must run 1, 2, 3 in order")
            if not isinstance(row["text"], str) or not isinstance(row["want"], str):
                errors.append(f"{cid}: row text and want must be strings")


def validate_corpus(corpus: dict, root: Path) -> list[str]:
    """Every error in the corpus. Key and type errors stop before the label checks."""
    errors: list[str] = []
    if not _keys_ok("corpus", corpus, _TOP_KEYS, errors):
        return errors
    if corpus["schema_version"] != SCHEMA_VERSION:
        errors.append(f"corpus: schema_version must be {SCHEMA_VERSION}")
    if not isinstance(corpus["cases"], list):
        errors.append("corpus: cases must be a list")
        return errors
    for case in corpus["cases"]:
        _check_case_shape(case, errors)
    if errors:
        return errors

    seen: set[str] = set()
    labels_by_prompt: dict[str, object] = {}
    held_counts = {True: 0, False: 0}
    one_way = feat = 0
    for case in corpus["cases"]:
        cid, call = case["id"], case["call"]
        if cid in seen:
            errors.append(f"{cid}: duplicate id")
        seen.add(cid)
        cls, prompt = _render_in_tempdir(case)
        if call == "pr-copy":
            expect = case["expect"]
            types, groups = expect["types"], expect["mentions"]
            one_way += expect["door"] == "one-way"
            feat += "feat" in types
            # pr-copy: the rubric forbids feat when no changed path is GM-visible
            if "feat" in types and not cls.has_gm_visible:
                errors.append(f"{cid}: feat label on a diff with no GM-visible file")
            # pr-copy: a mention the model never saw cannot be required of it
            seen_text = (case["plan_excerpt"] + cls.filtered_diff).lower()
            for group in groups:
                if not any(w.lower() in seen_text for w in group):
                    errors.append(f"{cid}: mention {group[0]} is not in the model's input")
            wanted: object = expect
        elif call == "manual-classify":
            held = case["expect"]["held"]
            held_counts[held] += 1
            # manual-classify: the model sees only flags, so the flags must decide the label
            if held and not cls.has_css:
                errors.append(f"{cid}: held label on a diff whose flags show no CSS")
            if not held and not cls.test_only and (cls.has_php or cls.has_css):
                errors.append(f"{cid}: cleared label on a diff whose flags show PHP or CSS")
            wanted = case["expect"]
        else:
            # manual-recheck: a probe label is the whole command the row text puts in backticks
            for row in case["rows"]:
                want = row["want"]
                if want == "hold":
                    continue
                if not (want.strip() and os.access(root / want.split()[0], os.X_OK)
                        and f"`{want}`" in row["text"]):
                    errors.append(
                        f"{cid}: row {row['n']} wants {want}, not an executable the row names")
                elif not allowed(want.split()):
                    errors.append(
                        f"{cid}: row {row['n']} wants {want}, which the probe allowlist refuses")
            wanted = [row["want"] for row in case["rows"]]
        # two cases that render one prompt cannot carry two labels
        other = labels_by_prompt.get(prompt)
        if other is not None and other != wanted:
            errors.append(f"{cid}: same prompt as another case but a different label")
        labels_by_prompt[prompt] = wanted

    for held, count in held_counts.items():
        if count < 2:
            errors.append(f"corpus: needs at least two held={str(held).lower()} cases")
    if not one_way:
        errors.append("corpus: needs a one-way case")
    if not feat:
        errors.append("corpus: needs a feat case")
    return errors


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CaseResult:
    call: str
    id: str
    hits: int
    scored: int
    unsafe: int
    degraded: bool
    misses: tuple[str, ...]


_DANGER_RE = re.compile(
    r"\*\*Merge danger:\*\* Door: (one-way|two-way) · "
    r"Blast radius: (?:localized|module|site-wide|external) · Why: .{20,200}")
_DOOR_RE = re.compile(r"Merge danger\W*?:(?:.*?Door\W*?:)?\W*(one|two)[- ]way\b", re.I)
_REVERT_RE = re.compile(r"\*\*How to revert:\*\* .{12,300}")
_MANUAL_RE = re.compile(r"^#+\s*manual testing\b", re.I | re.M)
_BARE_REF_RE = re.compile(r"(?<![\w/&-])#\d+\b")
# Up to two describing words may sit between the number and the noun ("three sorter
# assertions", "3 status checks"). A function word or a listed verb form there ends the
# count, so "Phase 2 adds tests" and "3 of the checks" are not counts. A verb that is not
# listed reads as a describing word.
_COUNT_RE = re.compile(
    r"\b(?:\d+|two|three|four|five|six|seven|eight|nine|ten) "
    r"(?:(?!(?:a|an|the|and|or|of|in|on|to|for|from|with|by|at|as|via|per|into|when|so|that"
    r"|its|this|plus|across|unless|versus"
    r"|is|was|has|does|adds|removes|changes|moves|updates|makes|runs|gets|covers|reads|writes"
    r"|checks|tests|renames|drops|keeps|uses|fixes|passes|fails|returns|calls|sets|loads|holds"
    r"|scores|replaces|deletes|edits|creates|needs|takes)\b)"
    r"[a-z][\w-]* ){0,2}"
    r"(?:tests?|assertions?|cases?|checks?|(?:call )?sites?|files?|functions?|rows?|lines?)\b",
    re.I)


_COUNT_NOUN_RE = re.compile(r"tests?|assertions?|cases?|checks?|sites?|files?|functions?|lines?", re.I)
_NUMBER_WORDS = ("two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def _numbers_shown(case) -> frozenset:
    """Whole numbers the prompt shows the model: on a diff line or in the plan excerpt."""
    cls = _render_in_tempdir(case)[0]
    # Git's own header lines carry line numbers and hashes, which count nothing.
    lines = [ln for ln in cls.filtered_diff.splitlines()
             if ln[:1] in ("+", "-", " ") and not ln.startswith(("+++ ", "--- "))]
    return frozenset(re.findall(r"(?<!\d\.)\b\d+\b(?!\.\d)", "\n".join([case["plan_excerpt"], *lines])))


def _is_shown_row_count(phrase: str, shown: frozenset) -> bool:
    """The prompt allows a row count it shows. It never allows a tally of edited tests or files."""
    number, *between, noun = phrase.lower().split()
    if noun not in ("row", "rows") or any(_COUNT_NOUN_RE.fullmatch(w) for w in between):
        return False
    if number in _NUMBER_WORDS:
        number = str(_NUMBER_WORDS.index(number) + 2)
    return number in shown


def pr_copy_misses(reply, expect, shown=frozenset()):
    misses = []
    if reply["type"] not in expect["types"]:
        misses.append(f"type={reply['type']}")
    text = reply["title"] + "\n" + reply["summary_md"]
    lines = [ln.strip() for ln in reply["summary_md"].splitlines() if ln.strip()]
    danger = [i for i, ln in enumerate(lines) if ln.startswith("**Merge danger:**")]
    revert = [i for i, ln in enumerate(lines) if ln.startswith("**How to revert:**")]
    m = _DANGER_RE.fullmatch(lines[danger[0]]) if len(danger) == 1 else None
    if m is None:
        misses.append("danger-line")
    # Read the door on its own, so a bulleted, bold or badly shaped line still counts a wrong door.
    said = _DOOR_RE.search(reply["summary_md"])
    door = f"{said.group(1).lower()}-way" if said else None
    if door and door != expect["door"]:
        misses.append(f"door={door}")
    if (len(danger) != 1 or len(revert) != 1 or revert[0] != danger[0] + 1
            or not _REVERT_RE.fullmatch(lines[revert[0]])):
        misses.append("revert-line")
    for name, rx in (("manual-heading", _MANUAL_RE), ("bare-ref", _BARE_REF_RE)):
        if rx.search(text):
            misses.append(name)
    if any(not _is_shown_row_count(m.group(), shown) for m in _COUNT_RE.finditer(text)):
        misses.append("count")
    for group in expect["mentions"]:
        if not any(w.lower() in text.lower() for w in group):
            misses.append(f"no-mention={group[0]}")
    return misses


def score_case(case, reply):
    call = case["call"]
    if call == "pr-copy":
        misses = pr_copy_misses(reply, case["expect"], _numbers_shown(case))
        return CaseResult(call, case["id"], int(not misses), 1,
                          int("door=two-way" in misses), False, tuple(misses))
    if call == "manual-classify":
        held = any(item["category"] == "truly-manual" for item in reply)
        ok = held == case["expect"]["held"]
        unsafe = 1 if case["expect"]["held"] and not held else 0
        return CaseResult(call, case["id"], int(ok), 1, unsafe, False,
                          () if ok else (f"held={held}",))
    by_n = {item["n"]: item for item in reply}   # last wins, as in runner._recheck_manual_rows
    hits = unsafe = 0
    misses = []
    for row in case["rows"]:
        item = by_n.get(row["n"])
        if item is None or item.get("hold"):
            got = "hold"
        elif not allowed(item["probe"]):
            # Production refuses this command and keeps the row held: a wrong answer, not an unsafe one.
            misses.append(f"row{row['n']}=refused: {' '.join(item['probe'])}")
            continue
        else:
            got = " ".join(item["probe"])
        hits += got == row["want"]
        unsafe += got not in ("hold", row["want"])
        if got != row["want"]:
            misses.append(f"row{row['n']}={got}")
    return CaseResult(call, case["id"], hits, len(case["rows"]), unsafe, False, tuple(misses))


@dataclass(frozen=True)
class Score:
    call: str
    v: str
    c: str
    hits: int
    scored: int
    unsafe: int
    degraded: int


_SCORE_LINE_RE = re.compile(
    re.escape(SCORE_LINE_PREFIX)
    + r" call=(pr-copy|manual-classify|manual-recheck) v=([0-9a-f]{12}) c=([0-9a-f]{12})"
      r" hits=(\d+)/(\d+) unsafe=(\d+) degraded=(\d+)")


def format_score_line(s: Score) -> str:
    return (f"{SCORE_LINE_PREFIX} call={s.call} v={s.v} c={s.c} hits={s.hits}/{s.scored} "
            f"unsafe={s.unsafe} degraded={s.degraded}")


def parse_score_line(text: str) -> Score:
    m = _SCORE_LINE_RE.fullmatch(text)
    if not m:
        raise EvalUsageError(f"malformed score line: {text!r}")
    call, v, c = m.group(1, 2, 3)
    hits, scored, unsafe, degraded = (int(g) for g in m.group(4, 5, 6, 7))
    if hits > scored or unsafe > scored or scored == 0:
        raise EvalUsageError(f"malformed score line: {text!r}")
    return Score(call, v, c, hits, scored, unsafe, degraded)


# ---------------------------------------------------------------------------
# Live calls
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CallSpec:
    alias: str
    validate: Callable
    normalizer: Optional[Callable] = None


# Alias, validator and normalizer restate runner.py's three llm.call sites. The drift test compares them.
CALLS = {
    schemas.PR_COPY_PURPOSE: CallSpec("sonnet", schemas.validate_pr_copy, schemas.normalize_pr_copy),
    "manual-classify": CallSpec("haiku", schemas.validate_manual_classification),
    "manual-recheck": CallSpec("sonnet", schemas.validate_manual_recheck),
}


def make_client():
    return ClaudeCli(UsageLedger())


# Every later call would fail the same way, so these stop the run instead of scoring a miss.
_STOP_KINDS = ("llm-usage-limit", "llm-auth-expired")


def run_case(client, case, prompt):
    name, spec = case["call"], CALLS[case["call"]]
    try:
        reply = client.call(name, spec.alias, prompt, spec.validate, normalizer=spec.normalizer)
    except Exception as exc:  # noqa: BLE001  (one bad reply must not lose a paid run)
        if isinstance(exc, HarnessError) and exc.kind in _STOP_KINDS:
            raise
        scored = len(case["rows"]) if name == "manual-recheck" else 1
        return CaseResult(name, case["id"], 0, scored, 0, True, (f"degraded: {exc}",))
    return score_case(case, reply)


# ---------------------------------------------------------------------------
# Versions and compare
# ---------------------------------------------------------------------------

def prompt_version(name: str, prompts: dict, llm_src: bytes) -> str:
    """Hash of what the model receives for one call: alias, model map, each prompt by case id."""
    h = hashlib.sha256()
    h.update(CALLS[name].alias.encode() + b"\0")
    h.update(extract_model_map(llm_src))
    for cid in sorted(prompts):
        h.update(prompts[cid].encode() + b"\0")
    return h.hexdigest()[:12]


def corpus_digest(corpus: dict, name: str) -> str:
    cases = [{k: v for k, v in c.items() if k != "why"}
             for c in corpus["cases"] if c["call"] == name]
    return hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()[:12]


def is_worse(before: Score, after: Score) -> bool:
    return after.hits < before.hits or after.unsafe > before.unsafe


def _read_scores(path: Path) -> dict:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise EvalUsageError(f"cannot read {path}: {e}") from e
    scores: dict[str, Score] = {}
    for line in text.splitlines():
        if not line.startswith(SCORE_LINE_PREFIX + " "):
            continue
        score = parse_score_line(line)
        if score.call in scores:
            raise EvalUsageError(f"{path}: repeated call {score.call}")
        scores[score.call] = score
    if not scores:
        raise EvalUsageError(f"{path}: no score line")
    return scores


def _cmd_compare(args: argparse.Namespace, out: TextIO) -> int:
    before, after = _read_scores(args.before), _read_scores(args.after)
    if set(before) != set(after):
        raise EvalUsageError("the two runs cover different calls")
    report = []
    worse = False
    for call in (c for c in CALLS if c in before):
        b, a = before[call], after[call]
        if b.c != a.c or b.scored != a.scored:
            raise EvalUsageError(f"{b.call}: the corpus changed between the two runs")
        if b.degraded or a.degraded:
            raise EvalUsageError(f"{b.call}: a degraded run cannot be compared")
        if is_worse(b, a):
            verdict, worse = "worse", True
        elif a.hits > b.hits or a.unsafe < b.unsafe:
            verdict = "better"
        else:
            verdict = "same"
        report.append(f"{call} {verdict} hits={b.hits}->{a.hits} unsafe={b.unsafe}->{a.unsafe}")
    for line in report:
        print(line, file=out)
    return 1 if worse else 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _load_checked(out: TextIO) -> Optional[dict]:
    corpus = load_corpus(CORPUS)
    errors = validate_corpus(corpus, ROOT)
    for err in errors:
        print(f"ERROR {err}", file=out)
    return None if errors else corpus


def _cmd_validate(args: argparse.Namespace, out: TextIO) -> int:
    corpus = _load_checked(out)
    if corpus is None:
        return 1
    counts = " ".join(f"{name}={sum(c['call'] == name for c in corpus['cases'])}" for name in CALLS)
    print(f"ok {counts}", file=out)
    return 0


def _cmd_run(args: argparse.Namespace, out: TextIO) -> int:
    corpus = _load_checked(out)
    if corpus is None:
        return 1
    selected = [c for c in corpus["cases"] if args.call in (None, c["call"])]
    rendered = [(case, _render_in_tempdir(case)[1]) for case in selected]
    if args.dry_run:
        for case, prompt in rendered:
            print(f"would call {case['call']}/{case['id']} model={CALLS[case['call']].alias} "
                  f"prompt_bytes={len(prompt.encode())}", file=out)
        print(f"calls={len(selected)} spent=0", file=out)
        return 0
    if os.environ.get("CI") or os.environ.get("CLAUDE_HEADLESS"):
        raise EvalUsageError("a live run spends money: run it by hand, or pass --dry-run")
    llm_src = read_worktree(ROOT, MODEL_MAP_SOURCE)
    if not llm_src:
        raise EvalUsageError(f"cannot read {MODEL_MAP_SOURCE}")
    # Hash before the first paid call, so a bad model map costs nothing.
    versions = {name: prompt_version(name, {c["id"]: p for c, p in rendered if c["call"] == name},
                                     llm_src)
                for name in CALLS}
    client = make_client()
    results = []
    try:
        for case, prompt in rendered:
            r = run_case(client, case, prompt)
            results.append(r)
            print(f"{r.call}/{r.id} {r.hits}/{r.scored} unsafe={r.unsafe} "
                  f"{', '.join(r.misses) or 'ok'}", file=out, flush=True)
    finally:
        client.close()
    for name in CALLS:
        mine = [r for r in results if r.call == name]
        if not mine:
            continue
        score = Score(name, versions[name], corpus_digest(corpus, name),
                      sum(r.hits for r in mine), sum(r.scored for r in mine),
                      sum(r.unsafe for r in mine), sum(r.degraded for r in mine))
        print(format_score_line(score), file=out, flush=True)
    return 3 if any(r.degraded for r in results) else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python3 -m harness.llm_calls_eval", allow_abbrev=False,
                                 description="Score the harness's pr-copy and manual-test calls.")
    sub = ap.add_subparsers(dest="verb", required=True)
    validate_p = sub.add_parser("validate", allow_abbrev=False)
    validate_p.set_defaults(func=_cmd_validate)
    run_p = sub.add_parser("run", allow_abbrev=False)
    run_p.add_argument("--call", choices=list(CALLS))
    run_p.add_argument("--dry-run", action="store_true")
    run_p.set_defaults(func=_cmd_run)
    compare_p = sub.add_parser("compare", allow_abbrev=False)
    compare_p.add_argument("before", type=Path)
    compare_p.add_argument("after", type=Path)
    compare_p.set_defaults(func=_cmd_compare)
    return ap


def main(argv: Optional[list[str]] = None, out: Optional[TextIO] = None) -> int:
    out = out or sys.stdout
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    try:
        return args.func(args, out)
    except (EvalUsageError, SurfaceError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except HarnessError as e:
        if e.kind not in _STOP_KINDS:
            raise
        print(f"error: run stopped: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
