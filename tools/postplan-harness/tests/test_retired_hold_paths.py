"""Keep the retired post-plan hold paths out (backlog#2260).

Nothing writes a hold record since CI decides merges (ADR-0323), so the paths that read
one were removed. This scan fails when a retired name returns to a live file.
"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
ROOT = HARNESS.parents[1]
RETIRED = re.compile(
    r"hold[-_]?repeat|heldmarker|held[-_]unfixable|held[-_]unchanged|human[-_]only[-_](?:names|eligible)"
    r"|rebase[-_]only|red[-_ ]ci[-_ ]rescue", re.I)
REFUSED = (
    ("bin/post-plan-now", "--rebase-only"),
    ("bin/post-plan-now", "--red-ci-rescue"),
    ("bin/post-plan-fleet", "--rebase-only-prs=1"),
    ("bin/post-plan-fleet", "--red-ci-rescue-prs=1"),
    ("bin/post-plan-fleet", "--holdrepeat-fix-prs=1"),
    ("bin/postplan-fix", "--holdrepeat"),
)


def live_files():
    for p in sorted((ROOT / "bin").rglob("*")):
        if p.is_file() and not p.name.startswith("test-") \
                and not {"fixtures", "__pycache__"} & set(p.parts):
            yield p
    yield from sorted((HARNESS / "harness").rglob("*.py"))
    yield HARNESS / "runner.py"
    yield HARNESS / "README.md"
    yield from sorted((ROOT / ".claude" / "rules").glob("*.md"))


class RetiredHoldPaths(unittest.TestCase):
    def test_no_live_file_names_a_retired_path(self):
        files = list(live_files())
        self.assertIn(ROOT / "bin" / "pr-cycle", files)
        hits = []
        for p in files:
            text = p.read_text(encoding="utf-8", errors="replace")
            hits += [f"{p.relative_to(ROOT)}:{n}: {line.strip()[:100]}"
                     for n, line in enumerate(text.splitlines(), 1) if RETIRED.search(line)]
        self.assertEqual(hits, [])

    def test_scan_ignores_live_neighbours(self):
        for text in ("aborts a rebase only when one is in progress", "red-ci-check",
                     "0099-required-ci-aggregator.md", "shipped-held", "rebased-held", "--thread-rescue-prs="):
            self.assertIsNone(RETIRED.search(text), text)
        for text in ("harness.holdrepeat", "HOLD_REPEAT_DECLINED", "--rebase-only", "red-CI rescue:"):
            self.assertIsNotNone(RETIRED.search(text), text)

    def test_retired_flags_are_refused(self):
        # --help follows the flag, so an accepted flag prints help and starts nothing.
        for script, flag in REFUSED:
            with self.subTest(script=script, flag=flag):
                r = subprocess.run(["bash", str(ROOT / script), flag, "--help"], cwd=ROOT,
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(flag.split("=")[0], r.stdout + r.stderr)

    def test_runner_help_keeps_only_the_live_rescue(self):
        r = subprocess.run([sys.executable, "runner.py", "--help"], cwd=HARNESS,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0)
        self.assertIn("--thread-rescue", r.stdout)
        self.assertNotIn("--rebase-only", r.stdout)
        self.assertNotIn("--red-ci-rescue", r.stdout)


if __name__ == "__main__":
    unittest.main()
