"""Tracked arming scenarios for the replay tests (backlog#2145).

The real replay fixtures under fixtures/scenarios/ are gitignored, so a test that loads
them skips in CI and in fresh worktrees. These synthetic scenarios are tracked, so the
arming tests built on them run everywhere. Each input names the condition it decides.
"""
import copy
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness.adapters.llm import FixtureLlm
from harness.adapters.probe import FixtureProbe
from harness.state import UsageLedger

# Clears condition (1). A body with no section also clears it, because the runner writes
# its own sentinel section when none is there.
MANUAL_TESTING_SECTION = "## Manual Testing\n\nNo manual testing needed\n"
# Holds condition (1): an unticked manual row and no sentinel line.
UNTICKED_MANUAL_SECTION = "## Manual Testing\n\n- [ ] Open the page and judge the layout\n"
# Clears condition (18): a well-formed two-way merge-danger line.
MERGE_DANGER_LINE = ("**Merge danger:** Door: two-way · Blast radius: localized · "
                     "Why: mechanical: no one-way trigger in the realized diff\n")

_DOCS_DIFF = ("diff --git a/ibl5/docs/arming-scenario.md b/ibl5/docs/arming-scenario.md\n"
              "+Arming scenario doc line.\n")

_PHP_DIFF = ("diff --git a/ibl5/classes/Trade/TradeService.php b/ibl5/classes/Trade/TradeService.php\n"
             "+    $total = $a + $b;\n"
             "diff --git a/ibl5/tests/Trade/TradeServiceTest.php b/ibl5/tests/Trade/TradeServiceTest.php\n"
             "+    public function testTotalIsSummed(): void {}\n")

# Holds condition (7) through `auto_merge: false`. The matrix's only test token is in
# _PHP_DIFF, so condition (3) finds no MISSING item. Built line by line so no source
# line looks like a markdown heading or table row.
_PHP_PLAN = "\n".join([
    "---",
    "auto_merge: false",
    "---",
    "# Arming scenario plan",
    "",
    "## Work: sum the trade total",
    "",
    "## Verification Matrix",
    "",
    "| # | What to verify | Test type | Timing | Test file / location |",
    "|---|---------------|-----------|--------|---------------------|",
    "| 1 | Trade total is summed | PHPUnit | post-impl | `ibl5/tests/Trade/TradeServiceTest.php` |",
    "",
])


def _body(manual_section=MANUAL_TESTING_SECTION, merge_danger=True):
    # The merge-danger line goes first so it never sits inside the manual-testing section.
    parts = [MERGE_DANGER_LINE] if merge_danger else []
    parts.append(manual_section)
    return "\n".join(parts)


def _base(slug, diff, body, verify):
    return {
        "slug": slug,
        "diff": diff,
        "pr_number": 999,
        "pr_meta": {"number": 999, "title": "chore: arming scenario", "body": body,
                    "headRefOid": "abc123"},
        "labels": [],
        "final_state": "OPEN",
        "checks_outcome": {"exit": 0, "failed": []},
        "verify": verify,
        "probes": {},
    }


def docs_only_fixture(*, manual_section=MANUAL_TESTING_SECTION, merge_danger=True):
    """Docs-only diff, no plan. With the default body, every condition clears."""
    return _base("arming-docs-only", _DOCS_DIFF, _body(manual_section, merge_danger),
                 {"phpunit": None, "phpstan": None, "go": None})


def php_auto_merge_false_fixture():
    """PHP diff whose plan says auto_merge: false. Only condition (7) should hold."""
    fx = _base("arming-php-auto-merge-false", _PHP_DIFF, _body(),
               {"phpunit": "OK (1 test)", "phpstan": "[OK] No errors", "go": None})
    fx["plan_content"] = _PHP_PLAN
    return fx


def run_scenario(fixture, canned):
    """Replay one scenario; same wiring as test_runner_replay._run_inline."""
    out = tempfile.mkdtemp(prefix=f"postplan-test-{fixture['slug']}-")
    # Deep copy: FixtureLlm hands back the canned object itself, and runner.py rewrites
    # copy["commit_subject"] in place. A docs-only run would change the shared CANNED.
    llm = FixtureLlm(UsageLedger(), copy.deepcopy(canned))
    res = runner.run(fixture, out, llm, mode="replay", headless=True,
                     probe=FixtureProbe(fixture))
    return res, out
