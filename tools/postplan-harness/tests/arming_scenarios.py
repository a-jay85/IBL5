"""Tracked arming scenarios for the replay tests (backlog#2145).

The real replay fixtures under fixtures/scenarios/ are gitignored, so a test that loads
them skips in CI and in fresh worktrees. These synthetic scenarios are tracked, so the
arming tests built on them run everywhere. Each input names the condition it decides.
"""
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


_PHP_REVIEW_PATHS = [
    "ibl5/classes/Arming/ArmingEventBootstrap.php",
    "ibl5/classes/Arming/ArmingEventFactory.php",
    "ibl5/classes/Arming/ArmingEventRepository.php",
    "ibl5/migrations/999_create_arming_events.sql",
    "ibl5/tests/Arming/ArmingEventBootstrapTest.php",
    "ibl5/tests/Arming/ArmingEventFactoryTest.php",
    "ibl5/tests/DatabaseIntegration/Arming/ArmingEventRepositoryTest.php",
    "ibl5/tests/DatabaseIntegration/Arming/ArmingEventMigrationTest.php",
]
_PHP_REVIEW_MODIFIED = ["ibl5/classes/Arming/ArmingEventFactory.php"]


def _file_diff(path, added):
    head = f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1,{len(added)} @@\n"
    return head + "".join(f"+{line}\n" for line in added)


# 60 added lines in one class keep lines_php_changed over the >50 agent-A launch gate.
# The // and /** lines set has_comments_in_diff.
_PHP_REVIEW_DIFF = "".join([
    _file_diff(_PHP_REVIEW_PATHS[0], ["    // Record one arming event per request."]
               + [f"    $step{i} = {i};" for i in range(60)]),
    _file_diff(_PHP_REVIEW_PATHS[1], ["    /** Build the arming event bootstrap. */",
                                      "    return new ArmingEventBootstrap();"]),
    _file_diff(_PHP_REVIEW_PATHS[2], ["    $stmt->bind_param('s', $name);"]),
    _file_diff(_PHP_REVIEW_PATHS[3], ["CREATE TABLE arming_events (id INT PRIMARY KEY);"]),
    _file_diff(_PHP_REVIEW_PATHS[4], ["    public function testBootstrapRecordsEvent(): void {}"]),
    _file_diff(_PHP_REVIEW_PATHS[5], ["    public function testFactoryBuildsBootstrap(): void {}"]),
    _file_diff(_PHP_REVIEW_PATHS[6], ["    public function testRepositoryInsertsRow(): void {}"]),
    _file_diff(_PHP_REVIEW_PATHS[7], ["    public function testMigrationCreatesTable(): void {}"]),
])

# Holds condition (7). The only matrix token is in _PHP_REVIEW_DIFF, so (3) finds no MISSING item.
_PHP_REVIEW_PLAN = "\n".join([
    "---",
    "auto_merge: false",
    "---",
    "# Arming scenario plan: record arming events",
    "",
    "## Work: add the arming event table and bootstrap",
    "",
    "## Verification Matrix",
    "",
    "| # | What to verify | Test type | Timing | Test file / location |",
    "|---|---------------|-----------|--------|---------------------|",
    "| 1 | Factory builds the bootstrap | PHPUnit | post-impl | `ibl5/tests/Arming/ArmingEventFactoryTest.php` |",
    "",
])

_VISUAL_DIFF = (
    _file_diff("ibl5/design/components/arming-scenario.css", ["  min-height: 44px;"])
    + _file_diff("ibl5/tests/e2e/smoke/arming-scenario.spec.ts",
                 ["  await expect(page.locator('.arming')).toBeVisible();"]))

_VISUAL_PLAN = "\n".join([
    "---",
    "auto_merge: false",
    "---",
    "# Arming scenario plan: larger tap targets",
    "",
    "## Verification Matrix",
    "",
    "| # | What to verify | Test type | Timing | Test file / location |",
    "|---|---------------|-----------|--------|---------------------|",
    "| 1 | Tap target is visible | E2E | post-impl | `ibl5/tests/e2e/smoke/arming-scenario.spec.ts` |",
    "",
])


def php_review_fixture():
    """Planned PHP feature diff: 3 classes, 1 migration, 4 tests, 1 modified file.
    Fires review agent A and the security audit; `auto_merge: false` holds (7)."""
    fx = _base("arming-php-review", _PHP_REVIEW_DIFF, _body(),
               {"phpunit": "OK (4 tests)", "phpstan": "[OK] No errors", "go": None})
    fx["files"] = list(_PHP_REVIEW_PATHS)
    fx["modified_files"] = list(_PHP_REVIEW_MODIFIED)
    fx["plan_content"] = _PHP_REVIEW_PLAN
    return fx


def visual_manual_fixture():
    """CSS plus smoke-spec diff with an unticked manual row and an auto_merge: false plan.
    Holds (1) and (7)."""
    fx = _base("arming-visual-manual", _VISUAL_DIFF,
               _body(manual_section=UNTICKED_MANUAL_SECTION),
               {"phpunit": None, "phpstan": None, "go": None})
    fx["plan_content"] = _VISUAL_PLAN
    return fx


def run_scenario(fixture, canned):
    """Replay one scenario; same wiring as test_runner_replay._run_inline."""
    out = tempfile.mkdtemp(prefix=f"postplan-test-{fixture['slug']}-")
    llm = FixtureLlm(UsageLedger(), canned)
    res = runner.run(fixture, out, llm, mode="replay", headless=True,
                     probe=FixtureProbe(fixture))
    return res, out
