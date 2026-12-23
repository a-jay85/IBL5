"""Decide whether a merged PR means an open PR has to be tested again.

All the policy lives here, so the live gate (bin/lib/overlap-retest.sh) and the
backtest cannot drift apart. Always run as `python3 -I`.
"""

import argparse
import json
import sys
from datetime import datetime

MARGIN_S = 120          # the merge ref can lag a merge by this much
HOLD_MAX_S = 90 * 60    # a hold on one head never outlives this
UPDATE_CAP = 3          # master merges into the branch per 24 h

EXEMPT_FILES = {
    "ibl5/phpstan-baseline-counts.json": "counter file rewritten by a master bot after merges",
    "ibl5/coverage-baseline.json": "counter file rewritten by a master bot after merges",
}


def overlaps(pr_files, commits, tested_at=None):
    mine = set(pr_files) - set(EXEMPT_FILES)
    out = []
    for c in sorted(commits, key=lambda c: c["at"]):
        if tested_at is not None and c["at"] <= tested_at - MARGIN_S:
            continue
        shared = sorted(mine & set(c["files"]))
        if shared:
            out.append((c["sha"], shared[0]))
    return out


def decide(pr_files, commits, now, tested_at=None, hold_since=None, updates=0, hotfix=False):
    found = overlaps(pr_files, commits, tested_at)
    if not found:
        return ("clear", "no-overlap", "-", "-")
    sha, path = found[0]
    if hotfix:
        return ("clear", "hotfix", sha, path)
    if hold_since is not None and now - hold_since >= HOLD_MAX_S:
        return ("released", "expired", sha, path)
    if updates >= UPDATE_CAP:
        return ("released", "cap", sha, path)
    return ("hold", "overlap", sha, path)


def log_exempt(pr_files, commits, tested_at=None):
    """Say on stderr when a shared file is ignored only because it is exempt."""
    exempt = set(pr_files) & set(EXEMPT_FILES)
    if not exempt:
        return
    for c in sorted(commits, key=lambda c: c["at"]):
        if tested_at is not None and tested_at - c["at"] >= MARGIN_S:
            continue
        files = set(c["files"])
        if (set(pr_files) - set(EXEMPT_FILES)) & files:
            continue
        for path in sorted(exempt & files):
            print(
                f"OVERLAP: exempt file {path} shared with {c['sha'][:7]} "
                f"({EXEMPT_FILES[path]}); not a reason to hold",
                file=sys.stderr,
            )


def read_lines(path):
    with open(path, encoding="utf-8", errors="surrogateescape") as fh:
        return [line.rstrip("\n") for line in fh]


def parse_log(path):
    """Read `git log --format='%x01%H%x09%ct' --name-only` output."""
    commits = []
    for line in read_lines(path):
        if line.startswith("\x01"):
            sha, at = line[1:].split("\t")
            commits.append({"sha": sha, "at": int(at), "files": []})
        elif line:
            if not commits:
                raise ValueError("file line before the first commit line")
            commits[-1]["files"].append(line)
    return commits


def epoch(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def cmd_decide(args):
    pr_files = [line for line in read_lines(args.pr_files) if line]
    commits = parse_log(args.log)
    log_exempt(pr_files, commits, args.tested_at)
    print("\t".join(decide(
        pr_files, commits, args.now,
        tested_at=args.tested_at, hold_since=args.hold_since,
        updates=args.updates, hotfix=args.hotfix,
    )))


def cmd_backtest(args):
    with open(args.path, encoding="utf-8") as fh:
        data = json.load(fh)
    commits = [dict(c, at=epoch(c["at"])) for c in data["commits"]]
    held = 0
    pairs = 0
    for pr in data["prs"]:
        merged_at = epoch(pr["merged_at"])
        tested_at = epoch(pr["tested_at"])
        others = [c for c in commits if c["pr"] != pr["number"] and c["at"] < merged_at]
        state, _, sha, path = decide(
            pr["files"], others, merged_at, tested_at=tested_at, hotfix=pr["hotfix"],
        )
        if state != "hold":
            continue
        held += 1
        pairs += len(overlaps(pr["files"], others, tested_at))
        by = next(c["pr"] for c in others if c["sha"] == sha)
        print(f"HELD #{pr['number']} by #{by}: {path}")
    total = len(data["prs"])
    pct = 100.0 * held / total if total else 0.0
    print(f"held {held}/{total} ({pct:.1f}%) pairs {pairs}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="overlap_retest")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("decide")
    p.add_argument("--pr-files", required=True)
    p.add_argument("--log", required=True)
    p.add_argument("--now", required=True, type=int)
    p.add_argument("--tested-at", type=int)
    p.add_argument("--hold-since", type=int)
    p.add_argument("--updates", type=int, default=0)
    p.add_argument("--hotfix", action="store_true")
    p.set_defaults(func=cmd_decide)

    p = sub.add_parser("backtest")
    p.add_argument("path")
    p.set_defaults(func=cmd_backtest)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
        print(f"overlap_retest: bad input: {type(err).__name__}: {err}".replace("\n", " "), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
