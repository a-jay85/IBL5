#!/usr/bin/env python3
"""Replay fidelity_version_hash on seven master commits, parent vs commit.

python3 -I bench/fidelity_cache_key_replay.py --harness-root . [--check]

Exit 0 clean (or always, without --check), 1 on any MISMATCH with --check, 2 on a usage error.
"""
import argparse
import io
import os
import subprocess
import sys
import tarfile
import tempfile

PROCEDURE = ".claude/review-shared/_plan-fidelity-review.md"  # fidelity.PROCEDURE_PATHS[0]
HARNESS = "tools/postplan-harness/harness"
# (pr, sha, expect, doc whose body edit is the expected cause or None)
CASES = (
    ("#4524", "9c0aec22d", "equal", None),
    ("#4448", "92640892b", "equal", None),
    ("#4480", "7fba1e772", "changed", ".claude/skills/post-plan/_pr-body-claims.md"),
    ("#4314", "8cacf7ed6", "changed", ".claude/rules/prose-style.md"),
    ("#4355", "85cb60e60", "changed", None),
    ("#4330", "393e40fe3", "changed", None),
    ("#4298", "8c7a86ef3", "changed", None),
)


def _show(repo, rev, rel):
    p = subprocess.run(["git", "-C", repo, "show", f"{rev}:{rel}"], capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else None


def _tree(repo, rev, tmp):
    data = subprocess.run(["git", "-C", repo, "archive", rev, HARNESS],
                          capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(tmp)
    return os.path.join(tmp, "tools", "postplan-harness")


def _hash(rc, repo, rev, docs_rev, override=None):
    with tempfile.TemporaryDirectory() as tmp:
        docs = {rel: _show(repo, docs_rev.get(rel, rev), rel) for rel in rc.FIDELITY_DOC_PATHS}
        if override:
            docs[override[0]] = _show(repo, override[1], override[0])
        return rc.fidelity_version_hash(_tree(repo, rev, tmp), _show(repo, rev, PROCEDURE), docs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--harness-root", required=True)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.harness_root)
    sys.path.insert(0, root)
    p = subprocess.run(["git", "-C", root, "rev-parse", "--show-toplevel"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        print("not a git checkout", file=sys.stderr)
        return 2
    repo = p.stdout.strip()
    from harness import reviewcache as rc

    bad = 0
    for pr, sha, expect, cause in CASES:
        old = _hash(rc, repo, f"{sha}^", {})
        new = _hash(rc, repo, sha, {})
        result = "equal" if old == new else "changed"
        attributed = "-"
        ok = bool(old) and bool(new) and result == expect
        if cause:
            attr = _hash(rc, repo, sha, {}, override=(cause, f"{sha}^"))
            attributed = "yes" if attr == old else "no"
            ok = ok and attributed == "yes"
        bad += not ok
        print(f"{pr} {sha} parent={old[:12]} commit={new[:12]} result={result} "
              f"expect={expect} attributed={attributed} {'OK' if ok else 'MISMATCH'}")
    return 1 if (args.check and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
