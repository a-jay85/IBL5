"""Count gate-path declines a pre-fire review could have found (ADR-0316).

  python3 replay_prefire_gatepath.py --out-dir DIR --since YYYY-MM-DD

Walks `<out-dir>/live-*` run dirs modified on or after --since and makes zero LLM calls.
For each `thread <cid>: gate-path decline` line in a run's audit.log it finds the declined
path. A comment id joins to a `path` on an actions.jsonl entry or on a thread in
thread-ingestion*.json. When neither has one and the run has exactly one decline, the repo
paths named in the `reason` of the last JSON object in raw-thread-remediation-attempt0.txt
stand in. Any other decline counts as unresolved.

A decline is prefire-findable when a Phase 4B finding sits on a declined path, compared
exactly. Findings come from the actions.jsonl `Code review` post, else from
raw-review-agent-a-attempt0.txt. That file is overwritten per call, so it holds only the
run's last agent-A transcript, and the output says so.

Exit 2 on a bad flag. Stdlib only.
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys

DECLINE_RE = re.compile(r"thread (\d+): gate-path decline")
PATH_RE = re.compile(r"(?<![\w./-])((?:\.?[\w-]+/)+[\w.-]*[\w-])")
APPROXIMATION = "approximation: last agent-A transcript"


def _read_jsonl(path):
    rows = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        pass
    return rows


def _read_json(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def decline_ids(run_dir):
    """Comment ids of the run's gate-path declines, in audit order, once each."""
    seen = []
    for m in DECLINE_RE.finditer(_read_text(os.path.join(run_dir, "audit.log"))):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def last_json_object(text):
    """The last top-level JSON object in a transcript, or None."""
    dec = json.JSONDecoder()
    found = None
    i = text.find("{")
    while i != -1:
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i = text.find("{", i + 1)
            continue
        if isinstance(obj, dict):
            found = obj
        i = text.find("{", end)
    return found


def reason_paths(reason):
    """Repo paths named in a decline reason, trailing punctuation dropped."""
    return [m.rstrip(".,;:") for m in PATH_RE.findall(reason or "")]


def _joined_paths(run_dir, actions):
    """comment id -> path, from actions.jsonl entries and thread-ingestion threads."""
    out = {}
    for row in actions:
        if row.get("comment_id") is not None and row.get("path"):
            out.setdefault(str(row["comment_id"]), row["path"])
    for fn in sorted(glob.glob(os.path.join(run_dir, "thread-ingestion*.json"))):
        doc = _read_json(fn)
        threads = doc.get("threads") if isinstance(doc, dict) else None
        for t in threads if isinstance(threads, list) else []:
            if isinstance(t, dict) and t.get("commentId") is not None and t.get("path"):
                out.setdefault(str(t["commentId"]), t["path"])
    return out


def declined_paths(run_dir, cids, actions):
    """cid -> list of declined paths, or None when the decline cannot be resolved."""
    joined = _joined_paths(run_dir, actions)
    out = {}
    for cid in cids:
        if cid in joined:
            out[cid] = [joined[cid]]
            continue
        paths = None
        if len(cids) == 1:  # reason fallback only when the run has one decline
            obj = last_json_object(_read_text(os.path.join(run_dir, "raw-thread-remediation-attempt0.txt")))
            if obj is not None:
                paths = reason_paths(str(obj.get("reason", ""))) or None
        out[cid] = paths
    return out


def phase4b_findings(run_dir, actions):
    """(finding paths, used_fallback). The Code review post wins; else agent A's transcript."""
    posts = [r for r in actions if r.get("action") == "pr_review_findings" and r.get("title") == "Code review"]
    if posts:
        paths = []
        for r in posts:
            for f in r.get("findings") or []:
                if isinstance(f, dict) and f.get("path"):
                    paths.append(f["path"])
        return paths, False
    doc = _read_json(os.path.join(run_dir, "raw-review-agent-a-attempt0.txt"))
    if not isinstance(doc, list):
        return [], False
    return [f["path"] for f in doc if isinstance(f, dict) and f.get("path")], True


def path_matches(reason_paths, fp):
    return any(p == fp for p in reason_paths)  # replay-exact-path


def scan(out_dir, since):
    """Counts and the per-slug findable list over every live run on or after `since`."""
    cutoff = datetime.datetime.combine(since, datetime.time()).timestamp()
    tally = {"runs scanned": 0, "gate-path declines": 0, "prefire-findable": 0,
             "not-findable": 0, "unresolved": 0}
    findable, approximated = [], False
    for run_dir in sorted(glob.glob(os.path.join(out_dir, "live-*"))):
        if not os.path.isdir(run_dir) or os.path.getmtime(run_dir) < cutoff:
            continue
        tally["runs scanned"] += 1
        cids = decline_ids(run_dir)
        if not cids:
            continue
        actions = _read_jsonl(os.path.join(run_dir, "actions.jsonl"))
        resolved = declined_paths(run_dir, cids, actions)
        found, fallback = phase4b_findings(run_dir, actions)
        approximated = approximated or fallback
        slug = os.path.basename(run_dir)[len("live-"):]
        for cid in cids:
            tally["gate-path declines"] += 1
            paths = resolved[cid]
            if paths is None:
                tally["unresolved"] += 1
            elif any(path_matches(paths, fp) for fp in found):
                tally["prefire-findable"] += 1
                findable.append((slug, cid, paths))
            else:
                tally["not-findable"] += 1
    return tally, findable, approximated


def _date(s):
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"--since must be YYYY-MM-DD, got {s!r}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--since", required=True, type=_date)
    args = ap.parse_args(argv)
    if not os.path.isdir(args.out_dir):
        print(f"--out-dir is not a directory: {args.out_dir}", file=sys.stderr)
        return 2
    tally, findable, approximated = scan(args.out_dir, args.since)
    for key, n in tally.items():
        print(f"{key} {n}")
    if approximated:
        print(APPROXIMATION)
    for slug, cid, paths in findable:
        print(f"findable: {slug} thread {cid} {', '.join(paths)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
