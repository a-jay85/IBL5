"""Weekly corpus growth: add mined bug cases, score them, compare with the committed baseline.

`grow` appends candidates that pass the same blame check `validate` runs. `compare` judges a
drop on the case ids both runs scored. `weekly` chains mine, grow, the paid run and compare."""

from __future__ import annotations

import dataclasses
import io
import json
import time
from pathlib import Path
from typing import Callable, Optional

from .reviewer_eval import (
    AFTER_LABEL, BASELINE_PATH, BEFORE_LABEL, CASE_CACHE_PATH, DEFAULT_CORPUS, EvalUsageError,
    _repo_root, case_blame_errors, commit_time, corpus_digest, dump_baseline, floor_errors,
    format_score_line, load_corpus, parse_baseline, parse_score_line, path_category,
    validate_git, validate_schema, write_case_cache,
)
from .reviewer_eval_mine import mine_bugs

MINE_LIMIT = 500
MAX_DESCRIPTION = 300


class GrowError(RuntimeError):
    """The corpus would not pass `validate` after growing it; nothing may be written."""


def mined_candidates(root: Path, ref: str, since: str, limit: int = MINE_LIMIT) -> list[dict]:
    buf = io.StringIO()
    mine_bugs(root, ref=ref, since=since, limit=limit, out=buf)
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


def default_since(window_days: int, now: Optional[float] = None) -> str:
    """The oldest fix date worth mining: `window_days` before today (UTC)."""
    when = (time.time() if now is None else now) - window_days * 86400
    return time.strftime("%Y-%m-%d", time.gmtime(when))


def check_corpus(corpus: dict, repo_root: Path, ref: str = "HEAD") -> list[str]:
    """Every error `validate` would report for this in-memory corpus."""
    errors = validate_schema(corpus)
    if errors:
        return errors
    errors = validate_git(repo_root, corpus, ref=ref, now=time.time())
    return errors + floor_errors(corpus)


def _free_id(wanted: str, taken: set) -> str:
    if wanted not in taken:
        return wanted
    n = 2
    while f"{wanted}-{n}" in taken:
        n += 1
    return f"{wanted}-{n}"


def _without_doc_ranges(expected: list) -> list[dict]:
    """Drop `.md` ranges. A later fix often rewrites a doc line because the code moved on
    (a count, a date), not because the line was wrong, and blame cannot tell the two apart.
    Docs cases stay hand-curated."""
    return [r for r in expected if path_category(r["path"]) != "docs"]


def grow_corpus(corpus: dict, candidates: list, max_new: int, window_days: int,
                repo_root: Path, ref: str = "HEAD") -> tuple[dict, dict]:
    """Return (new corpus, report). The input corpus is not changed."""
    existing_pairs = {(c["commit"], c["fix_commit"]): c["id"] for c in corpus["cases"]}
    clean_commits = {c["commit"] for c in corpus["clean"]}
    taken = {c["id"] for c in corpus["cases"]} | {c["id"] for c in corpus["clean"]}
    added: list[dict] = []
    skipped: list[dict] = []
    for candidate in sorted(candidates, key=lambda c: commit_time(repo_root, c["fix_commit"])):
        def skip(reason: str) -> None:
            skipped.append({"intro_pr": candidate["pr"],
                            "fix_commit": candidate["fix_commit"], "reason": reason})

        pair = (candidate["commit"], candidate["fix_commit"])
        if pair in existing_pairs:
            skip(f"duplicate of {existing_pairs[pair]}")
            continue
        if candidate["commit"] in clean_commits:
            skip("commit is a clean case")
            continue
        if candidate["_gap_days"] > window_days:
            skip(f"introducing PR older than window ({candidate['_gap_days']} days)")
            continue
        case = {k: v for k, v in candidate.items() if not k.startswith("_")}
        case["status"] = "confirmed"
        # The schema rejects '@' and long text, so a fix subject cannot fail the whole run.
        description = "Fixed by: " + candidate["_fix_subject"].replace("@", "(at)")
        case["description"] = description[:MAX_DESCRIPTION]
        case["id"] = _free_id(case["id"], taken)
        case["expected"] = _without_doc_ranges(case["expected"])
        if not case["expected"]:
            skip("only doc lines (docs cases are hand-curated)")
            continue
        errors = case_blame_errors(case, repo_root, ref)
        if errors:
            skip(f"blame: {errors[0]}")
            continue
        if len(added) >= max_new:
            skip(f"weekly cap of {max_new} reached")
            continue
        added.append(case)
        taken.add(case["id"])
        existing_pairs[pair] = case["id"]

    new_corpus = {**corpus, "cases": list(corpus["cases"]) + added}
    if added:
        corpus_errors = check_corpus(new_corpus, repo_root, ref)
        if corpus_errors:
            raise GrowError(f"grown corpus fails validate: {corpus_errors[0]}")
    report = {"added": [{k: c[k] for k in ("id", "pr", "commit", "fix_pr", "fix_commit",
                                           "expected")} for c in added],
              "skipped": skipped}
    return new_corpus, report


def dump_corpus(corpus: dict) -> str:
    """The corpus file's hand layout: one line per bug-case key and per clean case."""
    def inline(value: object) -> str:
        return json.dumps(value, ensure_ascii=False)

    cases = ",\n".join(
        "    {\n" + ",\n".join(f"      {inline(k)}: {inline(v)}" for k, v in case.items())
        + "\n    }" for case in corpus["cases"])
    clean = ",\n".join(f"    {inline(case)}" for case in corpus["clean"])
    return ("{\n"
            f'  "schema_version": {inline(corpus["schema_version"])},\n'
            f'  "window_days": {inline(corpus["window_days"])},\n'
            '  "cases": [\n' + cases + "\n  ],\n"
            '  "clean": [\n' + clean + "\n  ]\n"
            "}\n")


def compare_runs(baseline: dict, current: dict) -> dict:
    """Judge a drop on the ids both runs scored; report new ids apart."""
    shared = sorted(set(baseline["cases"]) & set(current["cases"]))

    def hit(doc: dict, cid: str) -> bool:
        return doc["cases"][cid].get("hit") is True

    baseline_hits = sum(1 for cid in shared if hit(baseline, cid))
    current_hits = sum(1 for cid in shared if hit(current, cid))
    return {"shared": shared, "baseline_hits": baseline_hits, "current_hits": current_hits,
            "lost": [c for c in shared if hit(baseline, c) and not hit(current, c)],
            "gained": [c for c in shared if hit(current, c) and not hit(baseline, c)],
            "new": [{"id": c, "hit": hit(current, c)}
                    for c in sorted(set(current["cases"]) - set(baseline["cases"]))],
            "drop": current_hits < baseline_hits}


def compare_line(result: dict) -> str:
    return (f"shared={len(result['shared'])} hits {result['baseline_hits']}->"
            f"{result['current_hits']} lost={len(result['lost'])} new={len(result['new'])}")


def read_baseline(path: Path) -> dict:
    try:
        doc = parse_baseline(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise EvalUsageError(f"cannot read {path}: {e}") from e
    if doc is None:
        raise EvalUsageError(f"not a baseline file: {path}")
    return doc


def _expected_text(case: dict) -> str:
    return ", ".join(f"{r['path']}:{r['start']}-{r['end']}" for r in case["expected"])


def render_body(report: dict, score_lines: list) -> str:
    out = ["## Added cases", "", "| Case | Introduced by | Fix | Expected |",
           "|------|---------------|-----|----------|"]
    for c in report["added"]:
        out.append(f"| {c['id']} | #{c['pr']} | {c['fix_commit'][:12]} | {_expected_text(c)} |")
    out += ["", "## Skipped candidates", ""]
    for s in report["skipped"]:
        out.append(f"- #{s['intro_pr']} fixed by {s['fix_commit'][:12]}: {s['reason']}")
    if not report["skipped"]:
        out.append("None.")
    out += ["", "## Not scored this week", ""]
    for n in report.get("not_scored", []):
        out.append(f"- {n['id']}: {n['why']}")
    if not report.get("not_scored"):
        out.append("None.")
    out += ["", "## Score", ""] + score_lines
    return "\n".join(out) + "\n"


def _score_lines(result: dict, current: dict) -> list:
    lines = [compare_line(result), "",
             "Lost: " + (", ".join(result["lost"]) or "none"), ""]
    lines += [f"- {n['id']}: {'hit' if n['hit'] else 'miss'}" for n in result["new"]]
    lines += ["", f"{BEFORE_LABEL} {current['score_line']}",
              f"{AFTER_LABEL} {current['score_line']}"]
    return lines


def _write_json(path: Path, doc: dict) -> None:
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _score_without(line: str, corpus: dict, errored_bug: set) -> str:
    """The score line for the corpus that gets committed. A dropped new case that errored was
    scored as a degraded miss, so it leaves `scored` and `degraded`. An unscored case never
    entered the line. `c=` names the committed corpus so check-claim binds it."""
    s = parse_score_line(line)
    n = len(errored_bug)
    return format_score_line(dataclasses.replace(
        s, c=corpus_digest(corpus), scored=s.scored - n, degraded=s.degraded - n))


def run_weekly(out_dir: Path, dry_run: bool, max_new: int, run_fn: Callable[..., int],
               bot_pr_open: bool = False, *, repo: Optional[str] = None,
               ref: str = "HEAD") -> int:
    """Exit 0 ok or nothing to do, 1 score drop, 2 error, 3 paid run stopped.

    New cases go first in the paid run, which keeps every case it scored. It may exit 1
    with a run doc listing `errored` and `unscored` ids. A new case in either list leaves
    the corpus and the PR and is named under "Not scored this week". An already-baselined
    case in either list keeps its old baseline entry and never counts as lost. When no new
    case is left the corpus is restored and nothing is committed, but a recall drop on the
    already-baselined cases still exits 1. outcome.json lists every case not scored, so the
    workflow can alert on errored ones.

    Saved case results are written only next to the new baseline. Every other exit leaves that
    file as it was."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    outcome = {"added": 0, "ran": False, "drop": False, "lost": []}

    def save() -> None:
        _write_json(out_dir / "outcome.json", outcome)

    save()
    if bot_pr_open:
        print("bot PR open; week skipped")
        outcome["skipped_week"] = "bot-pr-open"
        save()
        return 0

    root = _repo_root(repo)
    corpus_path = root / DEFAULT_CORPUS
    baseline_path = root / BASELINE_PATH
    corpus = load_corpus(corpus_path)
    window_days = corpus["window_days"]
    candidates = mined_candidates(root, ref, default_since(window_days))
    try:
        grown, report = grow_corpus(corpus, candidates, max_new, window_days, root, ref)
    except GrowError as e:
        print(f"error: {e}")
        return 2
    _write_json(out_dir / "grow.json", report)
    for item in report["skipped"]:
        print(f"skip #{item['intro_pr']} {item['fix_commit'][:12]}: {item['reason']}")
    if not report["added"]:
        print("added=0; paid run skipped")
        return 0

    body_path = out_dir / "pr-body.md"
    if dry_run:
        body_path.write_text(render_body(report, ["Dry run: no paid run, no scores."]),
                             encoding="utf-8")
        outcome["added"] = len(report["added"])
        save()
        print(f"added={len(report['added'])}")
        return 0

    baseline = read_baseline(baseline_path)
    saved = corpus_path.read_bytes()

    def restore() -> None:
        corpus_path.write_bytes(saved)

    run_path = out_dir / "run.json"
    run_path.unlink(missing_ok=True)
    ok = False
    try:
        corpus_path.write_text(dump_corpus(grown), encoding="utf-8")
        rc = run_fn(corpus_path, json_out=run_path, first=[c["id"] for c in report["added"]])
        ok = rc in (0, 1) and run_path.exists()
    finally:
        if not ok:
            restore()
    if not ok:
        outcome["run_exit"] = rc
        save()
        return 3 if rc == 3 else 2

    current = read_baseline(run_path)
    why: dict = {cid: "errored" for cid in current.get("errored", [])}
    why.update({cid: "time budget reached" for cid in current.get("unscored", [])})
    not_scored = [{"id": cid, "why": w} for cid, w in sorted(why.items())]
    new_ids = {c["id"] for c in report["added"]}
    dropped_new = new_ids & set(why)
    if dropped_new:
        grown = {**grown, "cases": [c for c in grown["cases"] if c["id"] not in dropped_new]}
        report["added"] = [c for c in report["added"] if c["id"] not in dropped_new]
    report["not_scored"] = not_scored
    if dropped_new == new_ids:
        restore()
        # The already-baselined cases were still scored, so a recall drop on them still alerts.
        result = compare_runs(baseline, current)
        outcome.update(drop=result["drop"], lost=result["lost"], not_scored=not_scored)
        save()
        print("added=0 after scoring; nothing to commit")
        print(compare_line(result))
        return 1 if result["drop"] else 0
    if dropped_new:
        corpus_path.write_text(dump_corpus(grown), encoding="utf-8")
        current["score_line"] = _score_without(current["score_line"], grown,
                                               dropped_new & set(current.get("errored", [])))

    result = compare_runs(baseline, current)
    committed = {"schema_version": current["schema_version"],
                 "score_line": current["score_line"], "cases": dict(current["cases"])}
    for cid in why:
        if cid in baseline["cases"] and cid not in committed["cases"]:
            committed["cases"][cid] = baseline["cases"][cid]
    committed["cases"] = dict(sorted(committed["cases"].items()))
    baseline_path.write_text(dump_baseline(committed), encoding="utf-8")
    if "case_results" in current:
        write_case_cache(root / CASE_CACHE_PATH, current["case_results"])
    score_lines = _score_lines(result, current)
    reused_count = len(current.get("reused", []))
    if reused_count:
        score_lines += ["", f"Case results reused from earlier runs: {reused_count}"]
    _write_json(out_dir / "compare.json", result)
    body_path.write_text(render_body(report, score_lines), encoding="utf-8")
    outcome.update(added=len(report["added"]), ran=True, drop=result["drop"],
                   lost=result["lost"], not_scored=not_scored)
    save()
    print(f"added={len(report['added'])}")
    print(compare_line(result))
    return 1 if result["drop"] else 0
