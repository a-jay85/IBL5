#!/usr/bin/env python3
"""Old-versus-new corpus diff for the plan guard (backlog#2426).

Usage: plan_guard_corpus_diff.py {tools|bodies|plans|keys} [--base REV]

Read-only. Exit 0 when the new code only adds holds. The `tools`, `bodies` and `plans`
sets run the harness at REV (default origin/master) and the harness here on the same
input; `keys` runs the new hold key over the last 200 commits of REV.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(os.path.dirname(HERE))
BLOCK = ("\n<!-- plan" "-checks:begin -->\n~~~text\nplan-checks v1 x\n~~~\n"
         "<!-- plan" "-checks:end -->\n")
WAIVER = "\n<!-- no" "-adr: x -->\n"


def git(*args) -> str:
    return subprocess.run(["git", "-C", REPO, *args], check=True, capture_output=True, text=True,
                          errors="replace").stdout


def measure(root, what, data):
    """Runs in a child process, so `harness` is the copy under `root`."""
    sys.path.insert(0, root)
    from harness import cifix_ship, planfile, usage_pause
    if what == "tools":
        return [usage_pause.tools_can_write(a, d) for _site, a, d, _w in data]
    if what == "bodies":
        out = []
        for current, proposed in data:
            v = cifix_ship.judge_proposal(current, proposed)
            out.append([v.action, v.reason])
        return out
    with contextlib.redirect_stderr(io.StringIO()):
        return [[planfile._resolve_variant(s, planfile._plans_base(), planfile.PlanInfo()),
                 planfile.blind_is_clean(s)] for s in data]


def both(base, what, data):
    with tempfile.TemporaryDirectory() as tmp:
        tar = subprocess.run(["git", "-C", REPO, "archive", base, "tools/postplan-harness/harness"],
                             check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", tmp], input=tar, check=True)
        roots = (os.path.join(tmp, "tools", "postplan-harness"), HERE)
        return [json.loads(subprocess.run(
            [sys.executable, os.path.abspath(__file__), "--measure", root, what],
            input=json.dumps(data), check=True, capture_output=True, text=True).stdout)
            for root in roots]


def tools(base):
    sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
    from test_usage_pause import real_tool_sets
    sets = real_tool_sets()
    old, new = both(base, "tools", sets)
    return len(sets), [(s[0], o, n) for s, o, n in zip(sets, old, new) if o != n]


def bodies(base):
    with open(os.path.join(HERE, "tests", "fixtures", "pr-bodies-corpus.json")) as fh:
        real = [b["body"] for b in json.load(fh)]
    pairs = []
    for body in real:
        cur = body + BLOCK
        for proposed in (cur, cur + "\nA new line.\n", cur + WAIVER, body,
                         cur.replace("v1 x", "v1 y") + WAIVER):
            pairs.append([cur, proposed])
    old, new = both(base, "bodies", pairs)
    return len(pairs), [(i, o, n) for i, (o, n) in enumerate(zip(old, new)) if o != n]


def plans(base):
    sys.path.insert(0, HERE)
    from harness import planfile
    names = [n[:-3] for n in os.listdir(planfile._plans_base()) if n.endswith(".md")]
    stems = {re.sub(r"-\d+$", "", n) for n in names}
    slugs = sorted(stems)[::20] + sorted(stems - set(names)) + ["no-such-branch-2426"]
    old, new = both(base, "plans", slugs)
    bad = [(s, o, n) for s, o, n in zip(slugs, old, new) if o != n]
    for slug, (picked, _clean) in zip(slugs, new):
        own, drifted = planfile.plan_candidates(slug)
        if picked not in own + drifted:
            bad.append((slug, "picked but not watched", picked))
    return len(slugs), bad


def keys(base):
    sys.path.insert(0, HERE)
    from harness import plan_guard
    shas, bad = git("log", "--no-merges", "-200", "--format=%H", base).split(), []
    for sha in shas:
        diff = git("diff", f"{sha}^", sha)
        if not diff:
            continue
        cid = plan_guard.change_id(diff)
        rebased = re.sub(r"(?m)^ (?=.*\S)", " moved ", diff)
        added = re.sub(r"(?m)^(\+(?!\+\+ ).*\S.*)$", r"\1 changed", diff, count=1)
        if not cid or plan_guard.change_id(rebased) != cid:
            bad.append((sha, "empty, or moved by context"))
        if added != diff and plan_guard.change_id(added) == cid:
            bad.append((sha, "not moved by a changed line"))
    return len(shas), bad


def main() -> int:
    if sys.argv[1:2] == ["--measure"]:
        json.dump(measure(sys.argv[2], sys.argv[3], json.load(sys.stdin)), sys.stdout)
        return 0
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("what", choices=("tools", "bodies", "plans", "keys"))
    ap.add_argument("--base", default="origin/master")
    args = ap.parse_args()
    n, bad = globals()[args.what](args.base)
    for row in bad:
        print("DIFF", *row)
    print(f"{args.what}: {n} inputs, {len(bad)} differences")
    return 1 if bad or not n else 0


if __name__ == "__main__":
    sys.exit(main())
