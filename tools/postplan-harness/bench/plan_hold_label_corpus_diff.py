#!/usr/bin/env python3
"""Corpus diff for the plan-hold label's JSB parity lane rule (backlog#2153).

Reads every ~/claude-plans/jsb-*.md, keeps the plans whose line-1 frontmatter says
auto_merge: false, and compares the label rule before the lane (plan_holds_for_owner)
with the rule after it (plan_holds_for_owner and not lane_lifts). The branch is the
plan's file stem. The changed-file list is one in-lane path per branch kind, so the
output is the most the lane can flip. A flip is expected only on a jsb-port-* or
jsb-capture-* plan whose hold_trigger tokens are non-empty and all in LANE_PLAN_TOKENS.
Exit 1 on any other flip, else 0.

Run: cd tools/postplan-harness && python3 bench/plan_hold_label_corpus_diff.py
"""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness import plan_hold_label as phl  # noqa: E402
from harness.armable import LANE_PLAN_TOKENS, is_parity_branch  # noqa: E402
from harness.parity_lane import CAPTURE_DIR  # noqa: E402
from harness.planfile import (frontmatter_auto_merge_false,  # noqa: E402
                              frontmatter_auto_merge_value, frontmatter_hold_triggers)

PORT_FILE = "engine/internal/sim/corpus_probe.go"
CAPTURE_NAME = "corpus_probe.jsonl"


def main() -> int:
    paths = sorted((Path.home() / "claude-plans").glob("jsb-*.md"))
    held = flips = bad = 0
    with tempfile.TemporaryDirectory() as root:
        cap = Path(root) / CAPTURE_DIR / CAPTURE_NAME
        cap.parent.mkdir(parents=True)
        cap.write_bytes(b"{}\n")
        for path in paths:
            content = path.read_text(encoding="utf-8", errors="replace")
            if not frontmatter_auto_merge_false(content):
                continue
            held += 1
            tokens = frontmatter_hold_triggers(content)
            plan = SimpleNamespace(found=True, auto_merge_false=True,
                                   auto_merge_value=frontmatter_auto_merge_value(content),
                                   hold_triggers=tokens)
            branch = path.stem
            files = ([f"{CAPTURE_DIR}/{CAPTURE_NAME}"] if branch.startswith("jsb-capture-")
                     else [PORT_FILE])
            before = phl.plan_holds_for_owner(plan)
            after = before and not phl.lane_lifts(branch, root, plan, lambda: list(files))
            if before == after:
                continue
            flips += 1
            expected = bool(is_parity_branch(branch) and tokens
                            and set(tokens) <= LANE_PLAN_TOKENS)
            bad += 0 if expected else 1
            tag = "FLIP" if expected else "UNEXPECTED-FLIP"
            print(f"{tag} {branch} tokens={','.join(tokens) or '-'}")
    print(f"corpus: {len(paths)} jsb plans, {held} auto_merge: false, "
          f"{flips} flips, {bad} unexpected")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
