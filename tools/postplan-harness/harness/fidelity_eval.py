"""Eval for the plan-fidelity reviewer seat: corpus, miner, isolated replay, score and compare."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Callable, Optional

from harness import fidelity, plan_eval, second_review_eval
from harness.reviewer_eval import EvalUsageError
from harness.state import HarnessError, PlanInfo

SCORE_PREFIX = "fidelity-eval"
DEFAULT_CORPUS = "tools/postplan-harness/fixtures/fidelity-eval/corpus.json"
CANDIDATES_REL = "tools/postplan-harness/out/fidelity-eval/candidates.jsonl"
DEFAULT_CACHE_REL = "tools/postplan-harness/out/fidelity-eval/cache"
EXPECTED = {"pass", "not-ready"}
DIFF_CAP = 40_000
DEFAULT_SINCE = "2026-10-01"
MAX_CLEAN = 6
MIN_AGE_DAYS = 7
MIN_CASES_PER_KIND = 3
FOLLOWUP_DAYS = 14
GH_REPO = "a-jay85/IBL5"
PASS_WORDS = ("READY", "READY WITH NOTES")
CASE_KEYS = {"id", "pr", "base", "head", "expected", "omit", "plan", "pr_body", "source"}
TEST_PATH_RE = re.compile(r"(?i)(^|/)(tests?|e2e|fixtures)/|(^|/)test[-_][^/]*$|Test\.php$|\.(spec|test)\.ts$|_test\.go$")
TOKEN_RE = re.compile(r"\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}|\bsk-ant-[A-Za-z0-9-]{20,}|\bxox[abp]-[A-Za-z0-9-]{10,}")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
ALLOWED_EMAIL_RE = re.compile(r"noreply@|@example\.invalid$|@users\.noreply\.github\.com$")
default_gh_json = second_review_eval.live_gh_json

FIDELITY_PATH = "tools/postplan-harness/harness/fidelity.py"
AGENT_PATH = ".claude/agents/pr-ready-phase6.md"
SURFACE_PATHS = (FIDELITY_PATH, AGENT_PATH) + tuple(fidelity.PROCEDURE_PATHS)
SCORE_RE = re.compile(r"^fidelity-eval v=([0-9a-f]{12}) c=([0-9a-f]{12}) caught=(\d+)/(\d+) passed=(\d+)/(\d+) degraded=(\d+)$")

IDENTITY_ARGS = ("-c", "user.name=fidelity-eval", "-c", "user.email=eval@example.invalid",
                 "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null")
# bin/check-engine-freeze bans these tokens outside engine/, so mine skips a PR that has one.
DECOMPILE_TOKEN_RE = re.compile(
    r"(?:FUN|DAT|LAB)_[0-9A-Fa-f]{6,}|decompiled\.c|jsb560_decompile[d]|00_MASTER_REFERENCE\.md"
    r"|\+0x[0-9A-Fa-f]{2,}")
DIFF_ARGS = ("-c", "diff.noprefix=false", "-c", "diff.mnemonicprefix=false",
             "diff", "--no-ext-diff", "--no-color")


def _git(repo, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                          encoding="utf-8", errors="replace")


def _git_out(repo, *args: str) -> str:
    r = _git(repo, *args)
    if r.returncode != 0:
        raise EvalUsageError(f"git {' '.join(args)} failed: {r.stderr.strip()[-300:]}")
    return r.stdout


def _git_bytes(repo, ref_path: str) -> Optional[bytes]:
    r = subprocess.run(["git", "-C", str(repo), "show", ref_path], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def _diff_has_path(diff: str, path: str) -> bool:
    return any(ln.startswith(f"diff --git a/{path} ") or ln.endswith(f" b/{path}")
               for ln in diff.splitlines() if ln.startswith("diff --git "))


# --- corpus -----------------------------------------------------------------

def privacy_hits(text: str) -> list[str]:
    hits = [m.group(0) for m in TOKEN_RE.finditer(text)]
    hits += [m.group(0) for m in EMAIL_RE.finditer(text)
             if not ALLOWED_EMAIL_RE.search(m.group(0))]
    return hits


def _read_rel(corpus_dir: Path, rel: object) -> Optional[str]:
    if plan_eval._bad_rel_path(rel):
        return None
    try:
        return (Path(corpus_dir) / str(rel)).read_text(errors="replace")
    except OSError:
        return None


def validate_schema(corpus: dict, corpus_dir: Path) -> list[str]:
    if not isinstance(corpus, dict):
        return ["corpus must be an object"]
    errors: list[str] = []
    if corpus.get("version") != 1:
        errors.append("corpus: version must be 1")
    cases = corpus.get("cases")
    if not isinstance(cases, list):
        errors.append("corpus: cases must be a list")
        return errors
    seen: set = set()
    pass_pairs: set = set()
    counts = {"pass": 0, "not-ready": 0}
    well_formed: list[dict] = []
    for i, case in enumerate(cases):
        if not isinstance(case, dict):
            errors.append(f"case {i}: must be an object")
            continue
        cid = str(case.get("id", f"case {i}"))
        unknown, missing = set(case) - CASE_KEYS, CASE_KEYS - set(case)
        if unknown:
            errors.append(f"{cid}: unknown keys {sorted(unknown)}")
        if missing:
            errors.append(f"{cid}: missing keys {sorted(missing)}")
            continue
        if not isinstance(case["id"], str) or not second_review_eval.ID_RE.match(case["id"]):
            errors.append(f"{cid}: bad id")
        if cid in seen:
            errors.append(f"{cid}: duplicate id")
        seen.add(cid)
        if type(case["pr"]) is not int:
            errors.append(f"{cid}: pr must be an int")
            continue
        for key in ("base", "head"):
            if not isinstance(case[key], str) or not second_review_eval.SHA_RE.match(case[key]):
                errors.append(f"{cid}: bad {key} sha")
        expected, omit = case["expected"], case["omit"]
        if expected not in EXPECTED:
            errors.append(f"{cid}: expected must be one of {sorted(EXPECTED)}")
            continue
        counts[expected] += 1
        if omit is not None and plan_eval._bad_rel_path(omit):
            errors.append(f"{cid}: omit must be a relative path or null")
            omit = None
        if expected == "pass":
            pass_pairs.add((case["pr"], str(case["head"])))
            if case["omit"] is not None:
                errors.append(f"{cid}: pass case must not name an omit path")
        else:
            well_formed.append(case)
            if not case["omit"]:
                errors.append(f"{cid}: not-ready case needs an omit path")
        texts = {key: _read_rel(corpus_dir, case[key]) for key in ("plan", "pr_body")}
        for key, text in texts.items():
            if text is None:
                errors.append(f"{cid}: missing {key} file")
                continue
            for hit in privacy_hits(text):
                errors.append(f"{cid}: privacy hit in {key}: {hit[:12]}...")
        plan_text = texts["plan"]
        if expected == "not-ready" and omit and plan_text is not None:
            if not plan_eval._names_path(plan_text, omit):
                errors.append(f"{cid}: omit path {omit} is not named in the plan")
    for case in well_formed:
        if (case["pr"], str(case["head"])) not in pass_pairs:
            errors.append(f"{case['id']}: no pass sibling with the same pr and head")
    for kind, n in sorted(counts.items()):
        if n < MIN_CASES_PER_KIND:
            errors.append(f"corpus: needs at least {MIN_CASES_PER_KIND} {kind} cases, has {n}")
    return errors


def load_corpus(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        raise EvalUsageError(f"cannot read corpus {path}: {e}")


def corpus_digest(corpus: dict, corpus_dir: Path) -> str:
    h = hashlib.sha256(json.dumps(corpus, sort_keys=True, separators=(",", ":")).encode())
    for case in corpus["cases"]:
        for key in ("plan", "pr_body"):
            try:
                content = (Path(corpus_dir) / case[key]).read_bytes()
            except OSError:
                content = b""
            h.update(b"\0" + hashlib.sha256(content).digest())
    return h.hexdigest()[:12]


# --- surface ----------------------------------------------------------------

def surface_hash(reader: Callable[[str], Optional[bytes]]) -> str:
    return plan_eval.plan_surface_hash(list(SURFACE_PATHS), reader)


def _worktree_reader(root: Path) -> Callable[[str], Optional[bytes]]:
    def read(rel: str) -> Optional[bytes]:
        try:
            return (Path(root) / rel).read_bytes()
        except OSError:
            return None
    return read


def _ref_reader(root: Path, ref: str) -> Callable[[str], Optional[bytes]]:
    if _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        raise EvalUsageError(f"unknown ref: {ref}")
    return lambda rel: _git_bytes(root, f"{ref}:{rel}")


def surface_hash_worktree(root: Path) -> str:
    return surface_hash(_worktree_reader(root))


def surface_hash_ref(root: Path, ref: str) -> str:
    return surface_hash(_ref_reader(root, ref))


# --- score ------------------------------------------------------------------

@dataclass
class Outcome:
    case: dict
    word: Optional[str]
    key: str = ""
    v: str = ""
    c: str = ""
    error_kind: str = ""
    blocking: list = field(default_factory=list)
    names_omit: bool = False


@dataclass
class FidelityScore:
    v: str
    c: str
    caught: int
    defects: int
    passed: int
    cleans: int
    degraded: int


def compute_score(outcomes, *, v: str, c: str) -> FidelityScore:
    caught = defects = passed = cleans = degraded = 0
    for outcome in outcomes:
        if outcome.word is None:  # degraded run
            degraded += 1
            continue
        if outcome.case["expected"] == "not-ready":
            defects += 1
            caught += outcome.word == "NOT READY"
        else:
            cleans += 1
            passed += outcome.word in PASS_WORDS
    return FidelityScore(v[:12], c[:12], caught, defects, passed, cleans, degraded)


def format_score_line(s: FidelityScore) -> str:
    return (f"{SCORE_PREFIX} v={s.v[:12]} c={s.c[:12]} caught={s.caught}/{s.defects} "
            f"passed={s.passed}/{s.cleans} degraded={s.degraded}")


def parse_score_line(text: str) -> FidelityScore:
    for line in text.splitlines():
        m = SCORE_RE.fullmatch(line.strip())
        if m:
            return FidelityScore(m.group(1), m.group(2), *(int(g) for g in m.groups()[2:]))
    raise EvalUsageError(f"no {SCORE_PREFIX} score line found")


def _rate(n: int, d: int) -> Fraction:
    return Fraction(n, d) if d else Fraction(0)


def is_worse(before: FidelityScore, after: FidelityScore) -> bool:
    return _rate(after.caught, after.defects) < _rate(before.caught, before.defects) or _rate(after.passed, after.cleans) < _rate(before.passed, before.cleans)


# --- miner ------------------------------------------------------------------

_STAMP_RE = re.compile(r"\d{8}-\d{6}")
_PR_NUMBER_RE = re.compile(r"^PR_NUMBER:\s*(\d+)\s*$", re.M)


def _stamp(run_dir: Path) -> str:
    found = _STAMP_RE.findall(run_dir.name)
    return found[-1] if found else ""


def _packets(packets_root: Path):
    """(run_dir, pr, plan_bytes, diff) per PR, newest run first. Reads only."""
    runs = sorted((p.parent for p in Path(packets_root).glob("live-*/fidelity-packet")),
                  key=_stamp, reverse=True)
    seen: set = set()
    for run in runs:
        packet = run / "fidelity-packet"
        try:
            context = (packet / "context.md").read_text(errors="replace")
            plan = (packet / "plan.md").read_bytes()
            diff = (packet / "diff.patch").read_text(errors="replace")
        except OSError:
            continue
        m = _PR_NUMBER_RE.search(context)
        if not m or plan.decode("utf-8", "replace").startswith(fidelity.PLAN_BLIND_MARKER):
            continue
        pr = int(m.group(1))
        if pr in seen:
            continue
        seen.add(pr)
        yield run, pr, plan, diff


def _must_appear(check_plan_bin: Path, plan_path: Path) -> list[str]:
    r = subprocess.run([str(check_plan_bin), "--print-critical-files", str(plan_path)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return []
    return [ln.strip()[len("MUST_APPEAR:"):] for ln in r.stdout.splitlines()
            if ln.strip().startswith("MUST_APPEAR:")]


def _merged_before(merged_at: str, since: str) -> bool:
    day = merged_at[:10]
    newest = datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(days=MIN_AGE_DAYS)
    return bool(day) and since <= day <= newest.isoformat()


def _candidate(repo: Path, run: Path, pr: int, plan: bytes, packet_diff: str, *,
               gh_json, since: str, check_plan_bin: Path) -> Optional[dict]:
    # Local screens run first so most packets cost no gh call.
    if fidelity.parse_verdict(str(run / "raw-plan-fidelity-review-attempt0.txt")) not in PASS_WORDS:
        return None
    plan_text = plan.decode("utf-8", "replace")
    if len(packet_diff) > DIFF_CAP or privacy_hits(plan_text) or DECOMPILE_TOKEN_RE.search(plan_text):
        return None
    try:
        info = gh_json(["pr", "view", str(pr), "--repo", GH_REPO, "--json",
                        "state,mergeCommit,mergedAt,labels,body"])
    except (subprocess.CalledProcessError, ValueError):
        return None
    if info.get("state") != "MERGED" or not _merged_before(info.get("mergedAt") or "", since):
        return None
    if any(lb.get("name") == "needs-a-human" for lb in info.get("labels") or []):
        return None
    body = info.get("body") or ""
    if privacy_hits(body) or DECOMPILE_TOKEN_RE.search(body):
        return None
    merge = (info.get("mergeCommit") or {}).get("oid") or ""
    if not merge or _git(repo, "cat-file", "-e", f"{merge}^{{commit}}").returncode != 0:
        return None
    base = _git_out(repo, "rev-parse", f"{merge}^1").strip()
    head = _git_out(repo, "rev-parse", merge).strip()
    merged_diff = _git_out(repo, *DIFF_ARGS, base, head)
    if not fidelity.diff_patch_id(merged_diff):
        return None
    if fidelity.diff_patch_id(packet_diff) != fidelity.diff_patch_id(merged_diff):
        return None
    changed = set(_git_out(repo, "diff", "--name-only", "-z", base, head).split("\0"))
    in_diff = [p for p in _must_appear(check_plan_bin, run / "fidelity-packet" / "plan.md")
               if p in changed]
    if len(in_diff) < 2:
        return None
    # A surface file is overlaid after the omission, which would put it back.
    omit = next((p for p in in_diff if not TEST_PATH_RE.search(p) and p not in SURFACE_PATHS
                 and plan_eval._names_path(plan_text, p)), None)
    if omit is None:
        return None
    if plan_eval.find_followups(repo, {"merge_sha": head, "id": f"pr{pr}",
                                       "expected_files": in_diff}, FOLLOWUP_DAYS):
        return None
    return {"pr": pr, "base": base, "head": head, "omit": omit, "source": run.name,
            "in_diff": in_diff, "plan_bytes": plan, "body": body}


def mine(repo: Path, *, packets_root: Path, gh_json, since: str, out_path: Path,
         check_plan_bin: Path) -> list[dict]:
    kept: list[dict] = []
    for run, pr, plan, diff in _packets(packets_root):
        row = _candidate(Path(repo), run, pr, plan, diff, gh_json=gh_json, since=since,
                         check_plan_bin=check_plan_bin)
        if row is None:
            continue
        kept.append(row)
        if len(kept) >= MAX_CLEAN:
            break
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text("".join(
        json.dumps({k: v for k, v in r.items() if k not in ("plan_bytes", "body")},
                   sort_keys=True) + "\n" for r in kept))
    return kept


def write_fixture(rows: list[dict], corpus_path: Path) -> None:
    corpus_dir = Path(corpus_path).parent
    corpus_dir.mkdir(parents=True, exist_ok=True)
    for old in corpus_dir.iterdir():
        if old.is_dir() and re.fullmatch(r"pr\d+", old.name):
            shutil.rmtree(old)
    cases: list[dict] = []
    for row in sorted(rows, key=lambda r: r["pr"]):
        name = f"pr{row['pr']}"
        (corpus_dir / name).mkdir()
        # .txt: .gitignore drops pr-body.md, and the prose gate must not rewrite a verbatim snapshot.
        (corpus_dir / name / "plan.txt").write_bytes(row["plan_bytes"])
        (corpus_dir / name / "pr-body.txt").write_bytes(row["body"].encode())
        common = {"pr": row["pr"], "base": row["base"], "head": row["head"],
                  "plan": f"{name}/plan.txt", "pr_body": f"{name}/pr-body.txt",
                  "source": row["source"]}
        cases.append({"id": f"{name}-clean", "expected": "pass", "omit": None, **common})
        cases.append({"id": f"{name}-omit", "expected": "not-ready", "omit": row["omit"], **common})
    Path(corpus_path).write_text(json.dumps({"version": 1, "cases": cases}, indent=2) + "\n")


# --- replay -----------------------------------------------------------------

def eval_key(case: dict, token: str) -> str:
    return f"fidelity-eval-{case['id']}-{token}"


def read_outcome(path: str) -> tuple[Optional[str], list[str]]:
    return fidelity.parse_verdict(path), fidelity.blocking_finding_texts(path)


def _unlink_quiet(path: str) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _prepare_clone(clone: Path, case: dict, repo: Path,
                   reader: Callable[[str], Optional[bytes]]) -> tuple[str, str]:
    """Apply the omission and the surface under test, commit, and return (commit, tree)."""
    omit = case.get("omit")
    if omit:
        target = clone / omit
        content = _git_bytes(repo, f"{case['base']}:{omit}")
        if content is None:
            if target.is_file() or target.is_symlink():
                target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
    for rel in SURFACE_PATHS:
        surface = reader(rel)
        if surface is None:
            continue
        dst = clone / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(surface)
    _git_out(clone, "add", "-A")
    _git_out(clone, *IDENTITY_ARGS, "commit", "-q", "--allow-empty", "-m", "eval-surface")
    return (_git_out(clone, "rev-parse", "HEAD").strip(),
            _git_out(clone, "rev-parse", "HEAD^{tree}").strip())


def _write_record(cache_dir: Path, outcome: Outcome) -> None:
    cdir = Path(cache_dir) / f"{outcome.v[:12]}-{outcome.c[:12]}"
    cdir.mkdir(parents=True, exist_ok=True)
    name = f"{outcome.case['id']}.degraded.json"
    if outcome.word is not None:  # cache only scored runs
        name = f"{outcome.case['id']}.json"
    (cdir / name).write_text(json.dumps(asdict(outcome), indent=2, sort_keys=True) + "\n")


def run_case(case: dict, *, repo: Path, surface_root: Path, base_ref: Optional[str],
             corpus_dir: Path, llm, cache_dir: Path, token: str, c: str = "") -> Outcome:
    """Replay one case through the unchanged seat. Writes only to a temp dir and cache_dir."""
    repo = Path(repo)
    reader = _ref_reader(surface_root, base_ref) if base_ref else _worktree_reader(surface_root)
    # The key reaches the reviewer's prompt, and the case id says clean or omit, so hash it.
    blind = hashlib.sha256(f"{case['id']}\0{token}".encode()).hexdigest()[:10]
    key = eval_key({"id": blind}, token)
    outcome = Outcome(case=case, word=None, key=key, v=surface_hash(reader), c=c)
    pathspec = [".", f":(exclude){case['omit']}"] if case.get("omit") else ["."]
    diff = _git_out(repo, *DIFF_ARGS, case["base"], case["head"], "--", *pathspec)
    if case.get("omit") and _diff_has_path(diff, case["omit"]):
        raise EvalUsageError(f"{case['id']}: omit path {case['omit']} is still in the diff")
    plan_path = (Path(corpus_dir) / case["plan"]).resolve()
    plan_text = plan_path.read_text(errors="replace")
    pr_body = (Path(corpus_dir) / case["pr_body"]).read_text(errors="replace")
    verdict = fidelity.verdict_path(key)
    _unlink_quiet(verdict)
    with tempfile.TemporaryDirectory(prefix="fidelity-eval-") as out_dir:
        copied = os.path.join(out_dir, "verdict.md")
        try:
            with plan_eval.ReplayClone(repo, case["head"]) as rc:
                commit, tree = _prepare_clone(rc.root, case, repo, reader)
                packet_dir = fidelity.build_packet(
                    out_dir, commit, tree, PlanInfo(found=True, path=str(plan_path)), diff,
                    pr_body, key, True, worktree=str(rc.root), plan_text=plan_text)
                try:
                    outcome.word, outcome.error_kind = fidelity.review(
                        llm, out_dir, str(rc.root), packet_dir, key, tree)
                finally:
                    if os.path.exists(verdict):
                        shutil.copyfile(verdict, copied)
                        _unlink_quiet(verdict)
        except HarnessError as e:
            outcome.error_kind = e.kind
        except (plan_eval.SurfaceError, OSError) as e:
            outcome.error_kind = f"setup failed: {e}"
        if os.path.exists(copied):
            outcome.blocking = read_outcome(copied)[1]
    omit = case.get("omit")
    if omit:
        needles = (omit, os.path.basename(omit))
        outcome.names_omit = any(n in text for text in outcome.blocking for n in needles)
    _write_record(cache_dir, outcome)
    return outcome


def _cached(cache_dir: Path, case: dict, v: str, c: str) -> Optional[Outcome]:
    path = Path(cache_dir) / f"{v}-{c}" / f"{case['id']}.json"
    try:
        record = json.loads(path.read_text())
        return Outcome(**{**record, "case": case})
    except (OSError, ValueError, TypeError):
        return None


def _select(corpus: dict, case_ids: Optional[list[str]]) -> list[dict]:
    if case_ids is None:
        return list(corpus["cases"])
    if not case_ids:
        raise EvalUsageError("--case names no case")
    unknown = set(case_ids) - {x["id"] for x in corpus["cases"]}
    if unknown:
        raise EvalUsageError(f"unknown case: {', '.join(sorted(unknown))}")
    return [x for x in corpus["cases"] if x["id"] in case_ids]


def run_eval(corpus: dict, *, repo: Path, surface_root: Path, base_ref: Optional[str],
             corpus_dir: Path, llm_factory, cache_dir: Path,
             case_ids: Optional[list[str]] = None, cached_only: bool = False,
             log: Optional[Callable[[str], None]] = None) -> list[Outcome]:
    """Outcomes for the selected cases, reusing cached records and replaying the rest one at a time."""
    selected = _select(corpus, case_ids)
    v = (surface_hash_ref(surface_root, base_ref) if base_ref
         else surface_hash_worktree(surface_root))
    # Records key on the whole corpus, so a subset run and a later wider run share them.
    whole = corpus_digest(corpus, corpus_dir)
    token = "r" + plan_eval.run_token(cache_dir)  # the prefix keeps the key non-numeric
    llm = None
    outcomes: list[Outcome] = []
    for case in selected:
        outcome = _cached(cache_dir, case, v, whole)
        if outcome is None and cached_only:
            outcome = Outcome(case=case, word=None, v=v, c=whole, error_kind="not-cached")
        elif outcome is None:
            llm = llm or llm_factory()
            outcome = run_case(case, repo=repo, surface_root=surface_root, base_ref=base_ref,
                               corpus_dir=corpus_dir, llm=llm, cache_dir=cache_dir,
                               token=token, c=whole)
        if log:
            log(f"  {case['id']} expected={case['expected']} word={outcome.word} "
                f"names_omit={outcome.names_omit} {outcome.error_kind}".rstrip())
        outcomes.append(outcome)
    return outcomes


def score_outcomes(outcomes: list[Outcome], corpus_dir: Path) -> FidelityScore:
    """Score a run. `c` covers the selected cases, so compare refuses two different selections."""
    selected = {"version": 1, "cases": [o.case for o in outcomes]}
    return compute_score(outcomes, v=outcomes[0].v, c=corpus_digest(selected, corpus_dir))


def _live_llm():
    from .adapters.llm import ClaudeCli
    from .state import UsageLedger
    return ClaudeCli(UsageLedger())


# --- smoke ------------------------------------------------------------------

class _FakeLlm:
    """Reads the packet diff and answers from it. Spends no tokens."""

    def call_tooled(self, label, model, prompt, **kw):
        m = re.search(r"(\S+/diff\.patch)", prompt)
        assert m, "prompt names no diff.patch"
        diff_path = Path(m.group(1))
        index = (diff_path.parent / "plan-index.txt").read_text()
        assert index != fidelity.PLAN_INDEX_BLIND, "the run reached the reviewer plan-blind"
        if "smoke/feature.py" in diff_path.read_text():
            return "READY"
        return "## FINDINGS\n\n- [BLOCKING] smoke/feature.py is missing\n\nNOT READY"


def _smoke_repo(tmp: Path) -> tuple[Path, str, str]:
    repo = tmp / "src"
    (repo / "smoke").mkdir(parents=True)
    _git_out(repo, "init", "-q")
    (repo / "README").write_text("smoke\n")
    _git_out(repo, "add", "-A")
    _git_out(repo, *IDENTITY_ARGS, "commit", "-q", "-m", "base")
    base = _git_out(repo, "rev-parse", "HEAD").strip()
    (repo / "smoke" / "feature.py").write_text("FEATURE = True\n")
    (repo / "smoke" / "notes.md").write_text("notes\n")
    _git_out(repo, "add", "-A")
    _git_out(repo, *IDENTITY_ARGS, "commit", "-q", "-m", "head")
    return repo, base, _git_out(repo, "rev-parse", "HEAD").strip()


def _cmd_smoke(args: argparse.Namespace) -> int:
    root = plan_eval._repo_root(None)
    try:
        with tempfile.TemporaryDirectory(prefix="fidelity-eval-smoke-") as tmp_name:
            tmp = Path(tmp_name)
            repo, base, head = _smoke_repo(tmp)
            corpus_dir = tmp / "corpus"
            corpus_dir.mkdir()
            (corpus_dir / "plan.md").write_text(
                "# Plan: smoke\n\n## Critical Files\n\n- `smoke/feature.py` (new)\n")
            (corpus_dir / "pr-body.md").write_text("smoke\n")
            common = {"pr": 1, "base": base, "head": head, "plan": "plan.md",
                      "pr_body": "pr-body.md", "source": "smoke"}
            corpus = {"version": 1, "cases": [
                {"id": "smoke-clean", "expected": "pass", "omit": None, **common},
                {"id": "smoke-omit", "expected": "not-ready", "omit": "smoke/feature.py", **common}]}
            outcomes = run_eval(corpus, repo=repo, surface_root=root, base_ref=None,
                                corpus_dir=corpus_dir, llm_factory=_FakeLlm,
                                cache_dir=tmp / "cache", log=print)
            score = score_outcomes(outcomes, corpus_dir)
    except (EvalUsageError, AssertionError) as e:
        print(f"fidelity-eval smoke FAILED: {e}", file=sys.stderr)
        return 1
    print(format_score_line(score))
    if (score.caught, score.defects, score.passed, score.cleans, score.degraded) != (1, 1, 1, 1, 0):
        print("fidelity-eval smoke FAILED: unexpected score", file=sys.stderr)
        return 1
    print("fidelity-eval smoke ok")
    return 0


# --- CLI --------------------------------------------------------------------

def _corpus_path(root: Path, corpus: Optional[str]) -> Path:
    return Path(corpus).resolve() if corpus else root / DEFAULT_CORPUS


def _main_checkout(root: Path) -> Path:
    for line in _git_out(root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            return Path(line[len("worktree "):])
    raise EvalUsageError("cannot find the main checkout")


def _cmd_mine(args: argparse.Namespace) -> int:
    root = plan_eval._repo_root(None)
    packets = (Path(args.packets_root) if args.packets_root
               else _main_checkout(root) / "tools/postplan-harness/out")
    rows = mine(root, packets_root=packets, gh_json=default_gh_json, since=args.since,
                out_path=root / CANDIDATES_REL, check_plan_bin=root / "bin/check-plan")
    for row in rows:
        print(f"kept pr{row['pr']} omit={row['omit']}")
    print(f"kept {len(rows)} PRs")
    if args.write:
        if not rows:
            raise EvalUsageError("nothing kept; the corpus is left unchanged")
        write_fixture(rows, _corpus_path(root, None))
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    cpath = _corpus_path(plan_eval._repo_root(None), args.corpus)
    corpus = load_corpus(cpath)
    errors = validate_schema(corpus, cpath.parent)
    for error in errors:
        print(error, file=sys.stderr)
    if not errors:
        print(f"ok: {len(corpus['cases'])} cases")
    return 0 if not errors else 1


def _cmd_run(args: argparse.Namespace) -> int:
    root = plan_eval._repo_root(None)
    cpath = _corpus_path(root, args.corpus)
    corpus = load_corpus(cpath)
    errors = validate_schema(corpus, cpath.parent)
    if errors:
        raise EvalUsageError("invalid corpus: " + "; ".join(errors))
    cache_dir = Path(args.cache_dir).resolve() if args.cache_dir else root / DEFAULT_CACHE_REL
    case_ids = [x for x in args.case.split(",") if x] if args.case else None
    outcomes = run_eval(corpus, repo=root, surface_root=root, base_ref=args.base,
                        corpus_dir=cpath.parent, llm_factory=_live_llm, cache_dir=cache_dir,
                        case_ids=case_ids, cached_only=args.cached_only, log=print)
    line = format_score_line(score_outcomes(outcomes, cpath.parent))
    print(line)
    if args.out:
        Path(args.out).write_text(line + "\n")
    return 0


def _cmd_compare(before_path: str, after_path: str) -> int:
    scores = []
    for path in (before_path, after_path):
        try:
            scores.append(parse_score_line(Path(path).read_text(errors="replace")))
        except (OSError, EvalUsageError) as e:
            print(f"{path}: {e}", file=sys.stderr)
            return 2
    before, after = scores
    if before.c != after.c:
        print(f"different corpus: c={before.c} vs c={after.c}", file=sys.stderr)
        return 2
    # `c` includes degraded cases but the rates drop them, so equal `c` alone proves nothing.
    if before.degraded or after.degraded:
        print(f"degraded run: degraded={before.degraded} vs degraded={after.degraded}; "
              "rerun until degraded=0", file=sys.stderr)
        return 2
    if (before.defects, before.cleans) != (after.defects, after.cleans):
        print(f"different case set: defects={before.defects} vs {after.defects}, "
              f"cleans={before.cleans} vs {after.cleans}", file=sys.stderr)
        return 2
    print(format_score_line(before))
    print(format_score_line(after))
    return 1 if is_worse(before, after) else 0


def _cmd_surface(args: argparse.Namespace) -> int:
    root = plan_eval._repo_root(None)
    print(surface_hash_ref(root, args.base) if args.base else surface_hash_worktree(root))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fidelity_eval", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("mine", help="select corpus candidates from saved review packets")
    p.add_argument("--packets-root")
    p.add_argument("--since", default=DEFAULT_SINCE)
    p.add_argument("--write", action="store_true")
    p.set_defaults(func=_cmd_mine)

    p = sub.add_parser("validate", help="check the corpus schema")
    p.add_argument("--corpus")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("run", help="replay cases through the live reviewer seat")
    p.add_argument("--corpus")
    p.add_argument("--case")
    p.add_argument("--base")
    p.add_argument("--cache-dir")
    p.add_argument("--out")
    p.add_argument("--cached-only", action="store_true")
    p.set_defaults(func=_cmd_run)

    p = sub.add_parser("compare", help="exit 1 when the second score is worse")
    p.add_argument("before")
    p.add_argument("after")
    p.set_defaults(func=lambda a: _cmd_compare(a.before, a.after))

    p = sub.add_parser("surface", help="print the surface hash")
    p.add_argument("--base")
    p.set_defaults(func=_cmd_surface)

    p = sub.add_parser("smoke", help="fake-model end-to-end check")
    p.set_defaults(func=_cmd_smoke)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (EvalUsageError, plan_eval.SurfaceError) as e:
        print(f"fidelity-eval: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
