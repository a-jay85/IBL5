"""Weekly corpus growth: add mined bug cases, score them, compare with the committed baseline.

`grow` appends candidates that pass the same blame check `validate` runs. `compare` judges a
drop on the case ids both runs scored. `weekly` chains mine, grow, the paid run and compare."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path
from typing import Callable, Optional

from .reviewer_eval import (
    AFTER_LABEL, BASELINE_PATH, BEFORE_LABEL, DEFAULT_CORPUS, EvalUsageError, _repo_root,
    case_blame_errors, commit_time, dump_baseline, floor_errors, load_corpus, parse_baseline,
    read_git_ref, validate_git, validate_schema,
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


def _without_date_lines(expected: list, repo_root: Path, commit: str) -> list[dict]:
    """Drop `last_verified:` frontmatter lines. Every doc edit bumps that date, so blame
    ties a later bump to the earlier PR although neither one holds a bug."""
    kept: list[dict] = []
    for r in expected:
        blob = read_git_ref(repo_root, commit, r["path"])
        lines = blob.split(b"\n") if blob is not None else []
        start = None
        for n in range(r["start"], r["end"] + 2):
            wanted = n <= r["end"] and not (
                n <= len(lines) and lines[n - 1].startswith(b"last_verified:"))
            if wanted and start is None:
                start = n
            elif not wanted and start is not None:
                kept.append({"path": r["path"], "start": start, "end": n - 1})
                start = None
    return kept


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
        case["expected"] = _without_date_lines(case["expected"], repo_root, case["commit"])
        if not case["expected"]:
            skip("only a last_verified date line")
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


def run_weekly(out_dir: Path, dry_run: bool, max_new: int, run_fn: Callable[..., int],
               bot_pr_open: bool = False, *, repo: Optional[str] = None,
               ref: str = "HEAD") -> int:
    """Exit 0 ok or nothing to do, 1 score drop, 2 error, 3 paid run stopped."""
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
    run_path = out_dir / "run.json"
    ok = False
    try:
        corpus_path.write_text(dump_corpus(grown), encoding="utf-8")
        rc = run_fn(corpus_path, json_out=run_path)
        ok = rc == 0
    finally:
        if not ok:
            corpus_path.write_bytes(saved)
    if not ok:
        outcome["run_exit"] = rc
        save()
        return 3 if rc == 3 else 2

    current = read_baseline(run_path)
    result = compare_runs(baseline, current)
    baseline_path.write_text(dump_baseline(current), encoding="utf-8")
    _write_json(out_dir / "compare.json", result)
    body_path.write_text(render_body(report, _score_lines(result, current)), encoding="utf-8")
    outcome.update(added=len(report["added"]), ran=True, drop=result["drop"],
                   lost=result["lost"])
    save()
    print(f"added={len(report['added'])}")
    print(compare_line(result))
    return 1 if result["drop"] else 0
