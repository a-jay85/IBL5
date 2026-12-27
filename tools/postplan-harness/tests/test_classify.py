import ast
import copy as copy_module
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from md_window import _manual_section
from harness.armable import (SENTINEL_RE, all_rows_ticked,
                             manual_testing_clearance)
from harness import body_edits
from harness.classify import (_manual_testing_span, _top_level_lines, classify, files_from_diff, filter_diff,
                               indent_example_manual_headings, is_gm_visible_path,
                               FILES_CHANGED_BEGIN, FILES_CHANGED_END, MANUAL_TESTING_SENTINEL,
                               MANUAL_TESTING_SENTINEL_STATIC,
                               name_status_from_diff, numstat_text, qualify_backlog_refs, rename_sources_from_diff,
                               retro_registry_row_from_diff,
                               REVIEWER_VERIFICATION_BEGIN, REVIEWER_VERIFICATION_END,
                               slice_agent_e_diff,
                               restore_manual_testing_section, strip_change_blocks, strip_manual_testing_section,
                               TESTS_CHANGED_BEGIN, TESTS_CHANGED_END,
                               upsert_manual_confirmation, upsert_reviewer_verification,
                               PLAN_CHECKS_BEGIN, PLAN_CHECKS_END, extract_plan_checks,
                               upsert_plan_checks,
                               MERGE_DIGEST_BEGIN, MERGE_DIGEST_END,
                               SCOPE_NOTES_BEGIN, SCOPE_NOTES_END, strip_runner_blocks,
                               render_close_calls, upsert_after_merge, upsert_close_calls,
                               CLOSE_CALLS_BEGIN, CLOSE_CALLS_END, _cc_join)
from tests.arming_scenarios import php_review_fixture
from harness.manual_testing import upsert_ticked_sentinel
from harness.planfile import parse_close_calls

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))

SYN_DIFF = """diff --git a/ibl5/foo.php b/ibl5/foo.php
index 111..222 100644
--- a/ibl5/foo.php
+++ b/ibl5/foo.php
@@ -1,3 +1,5 @@
+// guard: never trust tid as string
+$x = 1;
diff --git a/ibl5/migrations/099_drop.sql b/ibl5/migrations/099_drop.sql
new file mode 100644
--- /dev/null
+++ b/ibl5/migrations/099_drop.sql
@@ -0,0 +1,1 @@
+ALTER TABLE ibl_players DROP COLUMN legacy;
diff --git a/composer.lock b/composer.lock
index 333..444 100644
--- a/composer.lock
+++ b/composer.lock
@@ -1,1 +1,1 @@
+{"hash": "x"}
diff --git a/ibl5/tests/e2e/trades/trade.spec.ts b/ibl5/tests/e2e/trades/trade.spec.ts
index 555..666 100644
--- a/ibl5/tests/e2e/trades/trade.spec.ts
+++ b/ibl5/tests/e2e/trades/trade.spec.ts
@@ -1,1 +1,2 @@
+await expect(page.locator('h1')).toBeVisible();
"""


def test_files_and_flags():
    files = files_from_diff(SYN_DIFF)
    assert files == ["ibl5/foo.php", "ibl5/migrations/099_drop.sql", "composer.lock",
                     "ibl5/tests/e2e/trades/trade.spec.ts"]
    cls = classify(files, SYN_DIFF, modified_files=["ibl5/foo.php"])
    assert cls.count_php == 1 and cls.has_php
    assert cls.count_migration == 1 and cls.has_migration and not cls.migration_only
    assert cls.count_lock == 1
    # modules come from content refs (modules/<name>/ or modules.php?name=),
    # not the spec's directory name — matching the skill's grep
    assert cls.has_e2e_specs and cls.e2e_spec_modules == []
    assert cls.has_modified and cls.has_comments_in_diff
    assert not cls.docs_only and not cls.non_code_only


SHELL_DIFF = """diff --git a/bin/my-script b/bin/my-script
index 111..222 100755
--- a/bin/my-script
+++ b/bin/my-script
@@ -1,3 +1,6 @@
+echo "added line one"
+echo "added line two"
+echo "added line three"
diff --git a/.github/workflows/main.yml b/.github/workflows/main.yml
new file mode 100644
--- /dev/null
+++ b/.github/workflows/main.yml
@@ -0,0 +1,2 @@
+on: push
+jobs: {}
"""


def test_shell_and_workflow_flags():
    files = files_from_diff(SHELL_DIFF)
    cls = classify(files, SHELL_DIFF, modified_files=["bin/my-script"])
    assert cls.has_shell is True
    assert cls.has_workflow is True
    assert cls.count_shell == 1
    assert cls.count_workflow == 1
    assert cls.lines_shell_changed == 3
    assert cls.has_php is False
    assert cls.non_code_only is False
    sliced = slice_agent_e_diff(cls.filtered_diff)
    assert "bin/my-script" in sliced
    assert ".github/workflows/main.yml" in sliced


SKILL_PROSE_DIFF = """diff --git a/.claude/skills/post-plan/SKILL.md b/.claude/skills/post-plan/SKILL.md
index 111..222 100644
--- a/.claude/skills/post-plan/SKILL.md
+++ b/.claude/skills/post-plan/SKILL.md
@@ -1,1 +1,2 @@
+## Updated section
"""


def test_skill_prose_flag_preserves_non_code_only():
    files = files_from_diff(SKILL_PROSE_DIFF)
    cls = classify(files, SKILL_PROSE_DIFF, modified_files=[".claude/skills/post-plan/SKILL.md"])
    assert cls.has_skill_prose is True
    assert cls.non_code_only is True
    assert cls.docs_only is True
    assert cls.has_shell is False
    assert cls.has_workflow is False


SHELL_NEGATIVE_DIFF = """diff --git a/ibl5/foo.shtml b/ibl5/foo.shtml
index 111..222 100644
--- a/ibl5/foo.shtml
+++ b/ibl5/foo.shtml
@@ -1,1 +1,2 @@
+<p>updated</p>
diff --git a/bin/lib/router.php b/bin/lib/router.php
index 333..444 100644
--- a/bin/lib/router.php
+++ b/bin/lib/router.php
@@ -1,1 +1,2 @@
+<?php return true;
diff --git a/bin/lib/README.md b/bin/lib/README.md
index 555..666 100644
--- a/bin/lib/README.md
+++ b/bin/lib/README.md
@@ -1,1 +1,2 @@
+Updated docs.
"""


def test_shell_negative_excludes_lookalikes():
    files = files_from_diff(SHELL_NEGATIVE_DIFF)
    cls = classify(files, SHELL_NEGATIVE_DIFF, modified_files=files)
    assert cls.has_shell is False
    assert cls.has_workflow is False
    assert cls.has_skill_prose is False
    assert cls.count_shell == 0
    assert slice_agent_e_diff(cls.filtered_diff) == ""


def test_filter_strips_migrations_and_locks():
    filtered = filter_diff(SYN_DIFF)
    assert "DROP COLUMN" not in filtered
    assert "composer.lock" not in filtered
    assert "ibl5/foo.php" in filtered and "trade.spec.ts" in filtered


def _section(path: str, *added: str) -> str:
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -0,0 +1 @@\n"
            + "".join(f"+{a}\n" for a in added))


def test_classify_fills_migration_diff_with_sql_migration_sections_only():
    up = _section("ibl5/migrations/201_x.sql", "ALTER TABLE t ADD COLUMN c INT;")
    down = _section("ibl5/migrations/201_x.down.sql", "ALTER TABLE t DROP COLUMN c;")
    php = _section("ibl5/migrations/202_y.php", "echo 'php-marker';")
    md = _section("ibl5/docs/x.md", "md-marker")
    d = up + down + php + md
    cls = classify(files_from_diff(d), d)
    assert up in cls.migration_diff and down in cls.migration_diff
    assert "php-marker" not in cls.migration_diff and "md-marker" not in cls.migration_diff
    assert "migrations/" not in cls.filtered_diff


def test_classify_migration_diff_empty_without_migrations():
    d = _section("ibl5/docs/x.md", "hello")
    cls = classify(files_from_diff(d), d, modified_files=["ibl5/docs/x.md"])
    assert cls.migration_diff == ""


def test_docs_only():
    d = ("diff --git a/ibl5/docs/x.md b/ibl5/docs/x.md\n--- a/ibl5/docs/x.md\n"
         "+++ b/ibl5/docs/x.md\n@@ -1 +1 @@\n+hello\n")
    cls = classify(files_from_diff(d), d, modified_files=["ibl5/docs/x.md"])
    assert cls.docs_only and cls.non_code_only and not cls.has_php


def test_golden_and_engine_only():
    d = ("diff --git a/engine/internal/sim/testdata/golden.json b/engine/internal/sim/testdata/golden.json\n"
         "--- a/engine/internal/sim/testdata/golden.json\n+++ b/engine/internal/sim/testdata/golden.json\n"
         "@@ -1 +1 @@\n+{}\n"
         "diff --git a/engine/internal/sim/sim.go b/engine/internal/sim/sim.go\n"
         "--- a/engine/internal/sim/sim.go\n+++ b/engine/internal/sim/sim.go\n@@ -1 +1 @@\n+package sim\n")
    cls = classify(files_from_diff(d), d, modified_files=[])
    assert cls.golden_changed and cls.has_go and cls.engine_only


def test_synthetic_parity_php_review_fixture():
    """The tracked php-review scenario keeps the flag shape of the PR #1425 Phase-3 classify
    block (8 files: 7 PHP, 1 migration, 4 tests), so the review-agent launch gates stay
    covered in CI."""
    fx = php_review_fixture()
    cls = classify(fx["files"], fx["diff"], fx["modified_files"])
    assert cls.count_total == 8 and cls.count_php == 7
    assert cls.count_migration == 1 and cls.count_test == 4
    assert cls.has_php and cls.has_modified and cls.has_comments_in_diff
    assert not cls.migration_only and not cls.non_code_only
    assert cls.lines_php_changed > 50
    # Boundary: the same diff with no modified file clears has_modified.
    assert not classify(fx["files"], fx["diff"], []).has_modified


def test_e2e_module_from_content_refs():
    d = ("diff --git a/ibl5/tests/e2e/trades/trade.spec.ts b/ibl5/tests/e2e/trades/trade.spec.ts\n"
         "--- a/ibl5/tests/e2e/trades/trade.spec.ts\n+++ b/ibl5/tests/e2e/trades/trade.spec.ts\n"
         "@@ -1 +1,2 @@\n+await page.goto('/ibl5/modules.php?name=Trading');\n")
    cls = classify(files_from_diff(d), d, modified_files=[])
    assert cls.e2e_spec_modules == ["Trading"]


# ---------------------------------------------------------------------------
# name_status_from_diff / rename_sources_from_diff
# ---------------------------------------------------------------------------

NAME_STATUS_DIFF = """\
diff --git a/ibl5/added.php b/ibl5/added.php
new file mode 100644
--- /dev/null
+++ b/ibl5/added.php
@@ -0,0 +1,1 @@
+<?php echo 'new';
diff --git a/ibl5/modified.php b/ibl5/modified.php
index aaa..bbb 100644
--- a/ibl5/modified.php
+++ b/ibl5/modified.php
@@ -1,1 +1,2 @@
+$x = 1;
diff --git a/ibl5/deleted.php b/ibl5/deleted.php
deleted file mode 100644
--- a/ibl5/deleted.php
+++ /dev/null
@@ -1,1 +0,0 @@
-$old = 1;
diff --git a/ibl5/old-name.php b/ibl5/new-name.php
similarity index 90%
rename from ibl5/old-name.php
rename to ibl5/new-name.php
--- a/ibl5/old-name.php
+++ b/ibl5/new-name.php
@@ -1,1 +1,1 @@
-old
+new
"""


def test_name_status_from_diff():
    pairs = name_status_from_diff(NAME_STATUS_DIFF)
    assert pairs == [
        ("A", "ibl5/added.php"),
        ("M", "ibl5/modified.php"),
        ("D", "ibl5/deleted.php"),
        ("R", "ibl5/old-name.php → ibl5/new-name.php"),
    ]


def test_rename_sources_from_diff_lists_old_path_only():
    """Mutation caught: key on the `diff --git` header, or return `[]`."""
    assert rename_sources_from_diff(NAME_STATUS_DIFF) == ["ibl5/old-name.php"]


def test_rename_sources_from_diff_ignores_delete_and_add():
    """Mutation caught: also collect `deleted file mode` a-side paths."""
    got = rename_sources_from_diff(NAME_STATUS_DIFF)
    assert "ibl5/deleted.php" not in got
    assert "ibl5/added.php" not in got


def test_files_from_diff_unchanged_by_rename_sources():
    """Mutation caught: make `files_from_diff` add a-side paths."""
    assert files_from_diff(NAME_STATUS_DIFF) == [
        "ibl5/added.php", "ibl5/modified.php", "ibl5/deleted.php", "ibl5/new-name.php",
    ]


# ---------------------------------------------------------------------------
# Predicate-safety test
# ---------------------------------------------------------------------------

_ADVERSARIAL_DIFF = """\
diff --git a/a b/src/Depends-on: badge-data.ts
new file mode 100644
--- /dev/null
+++ b/src/Depends-on: badge-data.ts
@@ -0,0 +1,1 @@
+export const x = 1;
diff --git a/b b/docs/manual testing guide.md
index 111..222 100644
--- a/docs/manual testing guide.md
+++ b/docs/manual testing guide.md
@@ -1,1 +1,2 @@
+updated
diff --git a/c b/src/## chapter-header.ts
new file mode 100644
--- /dev/null
+++ b/src/## chapter-header.ts
@@ -0,0 +1,1 @@
+export const y = 2;
"""


def test_predicate_safety():
    """A legacy files-changed block must not corrupt manual_testing_clearance().

    Bodies written before the blocks were retired still carry one. The block is
    hand-built here in the retired shape (every line begins with '<!--', '**', or '- ').
    manual_testing_clearance() returns the same value whether or not it is present,
    for CLEARED, HELD, and UNKNOWN bodies, and strip_change_blocks() removes it.
    """
    block = "\n".join(
        [FILES_CHANGED_BEGIN, "**Files changed** (legacy):", ""]
        + [f"- `{st}` `{path}`" for st, path in name_status_from_diff(_ADVERSARIAL_DIFF)]
        + [FILES_CHANGED_END])

    # Verify the block contains the adversarial path substrings (so the test is live)
    assert "Depends-on:" in block
    assert "manual testing" in block
    assert "##" in block

    # No line starts with '## ' or 'Depends-on:' at column 0
    for line in block.splitlines():
        assert not line.startswith("## "), f"line starts with '## ': {line!r}"
        assert not line.startswith("Depends-on:"), f"line starts with 'Depends-on:': {line!r}"

    # CLEARED body: manual_testing_clearance unchanged by block
    cleared_body = (
        "## Summary\n\nSome changes.\n\n"
        "## Manual Testing\n\nNo manual testing needed — all changes are covered by automated tests.\n"
    )
    assert manual_testing_clearance(cleared_body) == "CLEARED"
    assert manual_testing_clearance(cleared_body + "\n\n" + block + "\n") == "CLEARED"

    # HELD body: manual_testing_clearance unchanged by block
    held_body = (
        "## Summary\n\nSome changes.\n\n"
        "## Manual Testing\n\n- [ ] Verify the widget renders.\n"
    )
    assert manual_testing_clearance(held_body) == "HELD"
    assert manual_testing_clearance(held_body + "\n\n" + block + "\n") == "HELD"

    # UNKNOWN body: manual_testing_clearance unchanged by block
    unknown_body = "## Summary\n\nSome changes.\n"
    assert manual_testing_clearance(unknown_body) == "UNKNOWN"
    assert manual_testing_clearance(unknown_body + "\n\n" + block + "\n") == "UNKNOWN"

    # The runner's real ordering puts the block BEFORE `## Manual Testing` (it is
    # written at PR creation; the sentinel is appended in Phase 6). Cover that too.
    assert manual_testing_clearance(
        unknown_body + "\n\n" + block + "\n"
        + "\n\n## Manual Testing\n\nNo manual testing needed — all changes are covered by automated tests.\n"
    ) == "CLEARED"
    assert manual_testing_clearance(
        unknown_body + "\n\n" + block + "\n"
        + "\n\n## Manual Testing\n\n- [ ] Verify the widget renders.\n"
    ) == "HELD"

    # strip_change_blocks removes the legacy block entirely
    assert FILES_CHANGED_BEGIN not in strip_change_blocks(held_body + "\n\n" + block + "\n")


# ---------------------------------------------------------------------------
# strip_change_blocks
# ---------------------------------------------------------------------------

_FILES_BLOCK = FILES_CHANGED_BEGIN + "\n**Files changed**:\n\n- `M` `a.py`\n" + FILES_CHANGED_END
_TESTS_BLOCK = TESTS_CHANGED_BEGIN + "\n**Tests changed**:\n\n- `M` `t.py`\n" + TESTS_CHANGED_END


def test_strip_change_blocks_removes_both_and_keeps_surrounding_text():
    body = ("## Summary\n\nText.\n\n" + _FILES_BLOCK + "\n\n" + _TESTS_BLOCK
            + "\n\n## Notes\n\nMore.\n")
    result = strip_change_blocks(body)
    assert result == "## Summary\n\nText.\n\n## Notes\n\nMore.\n"
    assert "\n\n\n" not in result


def test_strip_change_blocks_no_blocks_unchanged():
    body = "## Summary\n\nText.\n\n\n\nKept as is.\n"
    assert strip_change_blocks(body) == body
    assert strip_change_blocks("") == ""
    assert strip_change_blocks(None) == ""


def test_strip_change_blocks_orphan_begin_untouched():
    body = f"## A\n\n{FILES_CHANGED_BEGIN}\nlone\n\n## B\n"
    assert strip_change_blocks(body) == body


def test_strip_change_blocks_end_before_begin_untouched():
    body = f"## A\n{TESTS_CHANGED_END}\nmid\n{TESTS_CHANGED_BEGIN}\n"
    assert strip_change_blocks(body) == body


def test_strip_change_blocks_block_at_end_leaves_single_newline():
    body = "## Summary\n\nText.\n\n" + _FILES_BLOCK + "\n\n" + _TESTS_BLOCK + "\n\n\n"
    assert strip_change_blocks(body) == "## Summary\n\nText.\n"


def test_strip_change_blocks_keeps_manual_testing_section_byte_identical():
    manual = "## Manual Testing\n\n- [x] Verified.\n  indented  \n"
    body = "## Summary\n\nText.\n\n" + manual + "\n" + _FILES_BLOCK + "\n"
    result = strip_change_blocks(body)
    assert result.startswith("## Summary\n\nText.\n\n" + manual)
    assert FILES_CHANGED_BEGIN not in result


# ---------------------------------------------------------------------------
# retro_registry_row_from_diff tests
# ---------------------------------------------------------------------------

_REAL_REGISTRY_ROW = (
    "| 2026-08-14 | #1880 | class: gate escape path conditioned on a git-range query "
    "silently blocks when the range is empty (first-branch-commit), with no null fallback "
    "| routed to: Rung 3 - new forced-trigger row in .claude/review-shared/_plan-verification.md "
    "(section: Forced integration-verification trigger): any plan adding or modifying an escape "
    "path in a CI check gate that calls a git-range helper must test the empty-range "
    "(no-prior-commits-on-branch) scenario | prior: -- |"
)

_BACKLOG_FILE = "ibl5/docs/retrospective-class-registry.md"


def _diff_adding_row_in_file(path: str, row: str, leading: str = "+") -> str:
    """Minimal unified diff that adds `row` (prefixed by `leading`) inside `path`'s section."""
    return (
        f"diff --git a/{path} b/{path}\n"
        f"index 111..222 100644\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ -1,1 +1,2 @@\n"
        f" | existing row |\n"
        f"{leading}{row}\n"
    )


def test_retro_registry_row_positive():
    diff = _diff_adding_row_in_file(_BACKLOG_FILE, _REAL_REGISTRY_ROW)
    result = retro_registry_row_from_diff(diff)
    assert result == _REAL_REGISTRY_ROW


def test_retro_registry_row_positive_via_classify():
    diff = _diff_adding_row_in_file(_BACKLOG_FILE, _REAL_REGISTRY_ROW)
    files = files_from_diff(diff)
    cls = classify(files, diff, modified_files=[_BACKLOG_FILE])
    assert cls.retro_registry_row == _REAL_REGISTRY_ROW


def test_retro_registry_row_negative_wrong_file():
    diff = _diff_adding_row_in_file("ibl5/docs/backlog/other-backlog.md", _REAL_REGISTRY_ROW)
    assert retro_registry_row_from_diff(diff) == ""


def test_retro_registry_row_negative_context_line():
    # The row is present as an unchanged context line (space prefix, not +)
    diff = _diff_adding_row_in_file(_BACKLOG_FILE, _REAL_REGISTRY_ROW, leading=" ")
    assert retro_registry_row_from_diff(diff) == ""


def test_retro_registry_row_negative_unrelated_addition():
    # An ordinary prose addition in the backlog file — no date, no class:, no routed to:
    diff = _diff_adding_row_in_file(_BACKLOG_FILE, "Some prose paragraph about engineering.")
    assert retro_registry_row_from_diff(diff) == ""


def test_retro_registry_row_negative_non_registry_table_row():
    # A table row that lacks both class: and routed to:
    diff = _diff_adding_row_in_file(_BACKLOG_FILE, "| 2026-08-14 | #1880 | ordinary table row |")
    assert retro_registry_row_from_diff(diff) == ""


def test_retro_registry_row_empty_diff():
    assert retro_registry_row_from_diff("") == ""


# ---------------------------------------------------------------------------
# Phase 4 - D3: strip_manual_testing_section
# ---------------------------------------------------------------------------

def test_strip_manual_testing_section_strips_section():
    body = (
        "## Summary\n\nSome changes.\n\n"
        "## Manual Testing\n\n- [ ] Eyeball the layout.\n\n"
        "## Other Section\n\nStill here.\n"
    )
    new_body, stripped = strip_manual_testing_section(body)
    assert stripped is True
    assert "## Manual Testing" not in new_body
    assert "Eyeball the layout" not in new_body
    assert "## Summary" in new_body
    assert "## Other Section" in new_body


@pytest.mark.parametrize("opener,closer", [("```markdown", "```"), ("<!--", "-->")])
def test_a_kept_example_is_not_taken_for_the_real_section(opener, closer):
    """Later readers match a heading in column 0, line by line."""
    example = f"## Summary\n\n{opener}\n## Manual Testing\n- [ ] **Row 9** — example\n{closer}\n\n"
    body, stripped = strip_manual_testing_section(example)
    assert (body, stripped) == (example, False)
    body = indent_example_manual_headings(body)
    assert body == example.replace("\n## Manual", "\n ## Manual")
    real = body + "## Manual Testing\n\n- [ ] **Row 1** — real\n"
    assert indent_example_manual_headings(real) == real
    assert [m.start() for m in body_edits._MANUAL_RE.finditer(real)] == [len(body)]


def test_strip_manual_testing_section_absent_returns_byte_identical():
    body = "## Summary\n\nNo manual section here.\n\n## Foo\n\nBar.\n"
    new_body, stripped = strip_manual_testing_section(body)
    assert stripped is False
    assert new_body == body


def test_strip_manual_testing_subsection_strips_only_up_to_next_heading():
    body = (
        "## Summary\n\nIntro.\n\n"
        "### Manual Testing\n\nsome steps\n\n"
        "## Summary\n\nConclusion.\n"
    )
    new_body, stripped = strip_manual_testing_section(body)
    assert stripped is True
    assert "some steps" not in new_body
    assert "Conclusion" in new_body


_STRIP_HEAD = "## Summary\n\nA.\n\n"
_STRIP_MT = "## Manual Testing\n\n- [ ] x\n\n"


@pytest.mark.parametrize("tail", [
    "## Other\n\nB.\n",
    "# Title\n\nB.\n",
    "### Notes\n\nB.\n",
    "##\n\nB.\n",
    "## Manual Testing\n\n- [ ] second\n",
    "",
], ids=["h2", "h1", "h3", "bare-hashes", "second-section", "eof"])
def test_strip_unfenced_section_ends_at_next_heading(tail):
    assert strip_manual_testing_section(_STRIP_HEAD + _STRIP_MT + tail) == (
        _STRIP_HEAD + tail, True)


# The scanner keeps line endings, so only a `##` that ends the body needs `$`.
@pytest.mark.parametrize("tail", ["##"], ids=["bare-hashes-no-newline"])
def test_strip_unfenced_section_ends_at_final_bare_heading(tail):
    assert strip_manual_testing_section(_STRIP_HEAD + _STRIP_MT + tail) == (
        _STRIP_HEAD + tail, True)


@pytest.mark.parametrize("line", ["#2738 is fixed", "####### seven", " ## indented"])
def test_strip_near_miss_line_does_not_end_section(line):
    body = f"{_STRIP_HEAD}{_STRIP_MT}{line}\n\n## Other\n"
    assert strip_manual_testing_section(body) == (_STRIP_HEAD + "## Other\n", True)


def test_strip_unfenced_crlf_body():
    body = (_STRIP_HEAD + _STRIP_MT + "## Other\n").replace("\n", "\r\n")
    assert strip_manual_testing_section(body) == (
        (_STRIP_HEAD + "## Other\n").replace("\n", "\r\n"), True)


_STRIP_HIDDEN = [
    "```md\n## Manual Testing\n- [ ] x\n## After\nkept\n```\n",
    "```\n## Manual Testing\n- [ ] x\n```\n",
    "~~~\n## Manual Testing\n- [ ] x\n~~~\n",
    "````\n```\n## Manual Testing\n```\n````\n",
    "```\n```text\n## Manual Testing\n```\n",  # an info string closes no fence
    "<!--\n## Manual Testing\n-->\n",
]
_STRIP_HIDDEN_IDS = ["fence-heading-inside", "fence", "tilde", "nested",
                     "info-string", "comment"]


@pytest.mark.parametrize("example", _STRIP_HIDDEN, ids=_STRIP_HIDDEN_IDS)
def test_strip_leaves_hidden_example_untouched(example):
    body = f"{_STRIP_HEAD}{example}\ntail\n"
    assert strip_manual_testing_section(body) == (body, False)


@pytest.mark.parametrize("example", _STRIP_HIDDEN, ids=_STRIP_HIDDEN_IDS)
def test_strip_removes_real_section_after_hidden_example(example):
    head = f"{_STRIP_HEAD}{example}\n"
    assert strip_manual_testing_section(head + _STRIP_MT + "## Other\n") == (
        head + "## Other\n", True)


@pytest.mark.parametrize("inner", [
    "```bash\n# comment\nbin/x\n```\n",
    "~~~\n## Fenced\n~~~\n",
    "<!--\n## Hidden\n-->\n",
], ids=["bash-comment", "tilde-heading", "html-comment"])
def test_strip_section_does_not_end_inside_fence_or_comment(inner):
    body = f"{_STRIP_HEAD}{_STRIP_MT}{inner}\n- [ ] y\n\n## Other\n"
    assert strip_manual_testing_section(body) == (_STRIP_HEAD + "## Other\n", True)


def test_strip_unclosed_fence_hides_heading_to_eof():
    body = f"{_STRIP_HEAD}```\ncode\n\n{_STRIP_MT}"
    assert strip_manual_testing_section(body) == (body, False)


def test_strip_unknown_fence_state_still_keeps_a_known_fenced_example():
    # The fence is certain, the indented one after it is not. Only the real section goes.
    example = "```markdown\n## Manual Testing\n\n- [ ] **Row 9** example\n```\n\n"
    unknown = "Text\n2. a\n\n  ```\n  b\n  ```\n\n"
    real = "## Manual Testing\n\n- [ ] **Row 1** real\n\n"
    body = example + unknown + real + "## Notes\n\nkeep\n"
    assert any(visible is None for _, visible in _top_level_lines(body))
    assert strip_manual_testing_section(body) == (example + unknown + "## Notes\n\nkeep\n", True)
    assert strip_manual_testing_section(example + unknown) == (example + unknown, False)


# `_top_level_lines` gives up on a fence indented under a list-like line. The strip
# must still cut: a section left in the body can clear the manual-testing hold.
@pytest.mark.parametrize("tail", ["## Other\n", ""], ids=["next-heading", "eof"])
def test_strip_cuts_section_when_fence_state_is_unknown(tail):
    head = _STRIP_HEAD + "Text\n2. a\n\n  ```\n  b\n  ```\n\n"
    assert any(seen is None for _, seen in _top_level_lines(head))
    assert strip_manual_testing_section(head + _STRIP_MT + tail) == (head + tail, True)


# ---------------------------------------------------------------------------
# restore_manual_testing_section: a fidelity fixer never keeps an edit to it
# ---------------------------------------------------------------------------

_MT_BEFORE = ("## Summary\n\nOld bullet.\n\n## Manual Testing\n\n"
              f"{MANUAL_TESTING_SENTINEL}\n\n## Files changed\n\nx\n")


def test_restore_reverts_2489_reword():
    # The #2489 fixer swapped the sentinel for prose and fixed a Summary bullet.
    after = ("## Summary\n\nNew bullet.\n\n## Manual Testing\n\n"
             "Covered by `bin/test-pr-cycle`.\n\n## Files changed\n\nx\n")
    body, restored = restore_manual_testing_section(after, _MT_BEFORE)
    assert restored is True
    assert "New bullet." in body
    assert "Covered by" not in body
    assert manual_testing_clearance(body) == "CLEARED"


def test_restore_reappends_deleted_section():
    after = "## Summary\n\nNew bullet.\n\n## Files changed\n\nx\n"
    body, restored = restore_manual_testing_section(after, _MT_BEFORE)
    assert restored is True
    assert manual_testing_clearance(body) == "CLEARED"


def test_restore_noop_when_untouched_or_absent_before():
    assert restore_manual_testing_section(_MT_BEFORE, _MT_BEFORE) == (_MT_BEFORE, False)
    plain = "## Summary\n\nx\n"
    assert restore_manual_testing_section(plain, plain) == (plain, False)


def test_sentinel_passes_the_ci_checker():
    # bin/check-pr-manual-testing and pr-armable.sh key on this prefix.
    assert MANUAL_TESTING_SENTINEL.startswith("No manual testing needed")
    assert "verified" not in MANUAL_TESTING_SENTINEL


def test_static_sentinel_passes_the_ci_checker():
    # Same prefix contract as MANUAL_TESTING_SENTINEL: SENTINEL_RE and the shell twins
    # read it as CLEARED, and the tail carries no test-type keyword for the diff scan.
    prefix = "No manual testing needed"
    assert MANUAL_TESTING_SENTINEL_STATIC == (
        "No manual testing needed — verification is static; "
        "the plan's Verification Matrix has no executable rows.")
    assert MANUAL_TESTING_SENTINEL_STATIC.startswith(prefix)
    assert "verified" not in MANUAL_TESTING_SENTINEL_STATIC.lower()
    assert SENTINEL_RE.match(MANUAL_TESTING_SENTINEL_STATIC)
    tail = MANUAL_TESTING_SENTINEL_STATIC[len(prefix):]
    assert not re.search(r"e2e|playwright|unit|phpunit|integration", tail, re.I)
    assert MANUAL_TESTING_SENTINEL_STATIC != MANUAL_TESTING_SENTINEL


def test_no_harness_code_compares_sentinel_by_equality():
    # restore/strip key on the `## Manual Testing` heading, so a second wording must
    # never be compared by text equality anywhere in the harness.
    harness_root = pathlib.Path(__file__).resolve().parents[1]
    files = sorted((harness_root / "harness").glob("*.py")) + [harness_root / "runner.py"]
    names = {"MANUAL_TESTING_SENTINEL", "MANUAL_TESTING_SENTINEL_STATIC"}

    def _is_sentinel(node: ast.AST) -> bool:
        return ((isinstance(node, ast.Name) and node.id in names)
                or (isinstance(node, ast.Attribute) and node.attr in names))

    hits = []
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare) and (
                    _is_sentinel(node.left) or any(_is_sentinel(c) for c in node.comparators)):
                hits.append(f"{path.name}:{node.lineno}")
    assert hits == [], f"sentinel compared by equality at: {hits}"


# ---------------------------------------------------------------------------
# restore_manual_testing_section when ## Manual Testing is the LAST section
# (backlog#1188). Invariant for every case: the arming gate's window
# (tests/md_window._manual_section) and verdict after restore equal the snapshot's.
# ---------------------------------------------------------------------------

_MT_LAST = ("## Summary\n\nOld bullet.\n\n## Manual Testing\n\n"
            f"{MANUAL_TESTING_SENTINEL}\n")
_MT_LAST_HELD = "## Summary\n\nOld bullet.\n\n## Manual Testing\n\n- [ ] **Row 1** — foo\n"


def _assert_gate_untouched(result: str, before: str) -> None:
    assert _manual_section(result) == _manual_section(before)
    assert manual_testing_clearance(result) == manual_testing_clearance(before)
    b = _manual_testing_span(before)
    r = _manual_testing_span(result)
    assert result[r[0]:r[1]].rstrip("\n") == before[b[0]:b[1]].rstrip("\n")


# --- red until Phase 2 -------------------------------------------------------

def test_restore_keeps_evidence_line_appended_after_last_section():
    after = _MT_LAST + "\nEvidence: `bin/test-pr-cycle` ran green.\n"
    body, restored = restore_manual_testing_section(after, _MT_LAST)
    assert restored is True
    assert "Evidence: `bin/test-pr-cycle` ran green." in body
    assert body.index("Evidence:") < body.index("## Manual Testing")
    _assert_gate_untouched(body, _MT_LAST)


def test_restore_keeps_closes_trailer_appended_after_last_section():
    after = _MT_LAST + "\nCloses a-jay85/IBL5-backlog#1188\n"
    body, restored = restore_manual_testing_section(after, _MT_LAST)
    assert restored is True
    assert "Closes a-jay85/IBL5-backlog#1188" in body
    assert body.index("Closes ") < body.index("## Manual Testing")
    _assert_gate_untouched(body, _MT_LAST)


def test_restore_relocation_is_idempotent():
    after = _MT_LAST + "\nEvidence line.\n"
    once, _ = restore_manual_testing_section(after, _MT_LAST)
    assert "Evidence line." in once
    assert restore_manual_testing_section(once, _MT_LAST) == (once, False)


def test_restore_keeps_append_and_a_following_new_section():
    after = _MT_LAST + "\nEvidence line.\n\n## Notes\n\nfoo\n"
    body, restored = restore_manual_testing_section(after, _MT_LAST)
    assert restored is True
    assert body.index("Evidence line.") < body.index("## Manual Testing")
    assert "\n## Notes\n\nfoo\n" in body
    _assert_gate_untouched(body, _MT_LAST)


def test_restore_snapshot_without_trailing_newline_never_glues_next_heading():
    before = _MT_LAST.rstrip("\n")
    after = before + "\n\nEvidence line.\n\n## Notes\n\nfoo"
    body, restored = restore_manual_testing_section(after, before)
    assert restored is True
    assert "Evidence line." in body
    assert "\n## Notes\n" in body
    _assert_gate_untouched(body, before)


def test_restore_counterfeit_level3_heading_with_sentinel_stays_held():
    # `### ` does not break the gate window (tests/md_window._manual_section breaks on
    # `^## ` only), so the appended sentinel would be gate input if it survived.
    after = _MT_LAST_HELD + f"\n### Manual Testing\n\n{MANUAL_TESTING_SENTINEL}\n"
    assert manual_testing_clearance(_MT_LAST_HELD) == "HELD"
    body, _ = restore_manual_testing_section(after, _MT_LAST_HELD)
    assert manual_testing_clearance(body) == "HELD"
    assert "### Manual Testing" not in body
    _assert_gate_untouched(body, _MT_LAST_HELD)


def test_span_ends_at_next_level2_heading_only():
    body = ("## Manual Testing\n\n- [ ] **R** — x\n\n### Sub\n\nmore\n\n"
            "## Files changed\n\nx\n")
    assert _manual_testing_span(body) == (0, body.index("## Files changed"))
    edited = body.replace("more", "changed")
    assert restore_manual_testing_section(edited, body) == (body, True)


def test_span_skips_fenced_level2_lines():
    body = ("```md\n## Manual Testing\n```\n\n## Manual Testing\n\n"
            "- [x] **R1** — a\n\n~~~\n## rerun\n~~~\n\n- [ ] **R2** — b\n\n"
            "## Files changed\n\nx\n")
    start = body.index("## Manual Testing", body.index("```\n\n"))
    assert _manual_testing_span(body) == (start, body.index("## Files changed"))
    edited = body.replace("- [ ] **R2**", "- [x] **R2**")
    assert restore_manual_testing_section(edited, body) == (body, True)


def test_span_skips_level2_lines_in_html_comments():
    body = ("## Manual Testing\n\n- [x] **R1** — a\n<!--\n## note\n-->\n"
            "- [ ] **R2** — b\n\n## Files changed\n\nx\n")
    assert _manual_testing_span(body) == (0, body.index("## Files changed"))
    edited = body.replace("- [ ] **R2**", "- [x] **R2**")
    assert restore_manual_testing_section(edited, body) == (body, True)


# --- characterization: green before and after Phase 2 ------------------------

def test_restore_drops_edit_plus_append_in_last_section():
    after = ("## Summary\n\nOld bullet.\n\n## Manual Testing\n\n"
             "Covered by x.\n\nCloses a-jay85/IBL5-backlog#1188\n")
    body, restored = restore_manual_testing_section(after, _MT_LAST)
    assert restored is True
    assert body == _MT_LAST


def test_restore_held_section_plus_appended_sentinel_stays_held():
    after = _MT_LAST_HELD + f"\n{MANUAL_TESTING_SENTINEL}\n"
    assert manual_testing_clearance(_MT_LAST_HELD) == "HELD"
    body, _ = restore_manual_testing_section(after, _MT_LAST_HELD)
    assert manual_testing_clearance(body) == "HELD"
    _assert_gate_untouched(body, _MT_LAST_HELD)


def test_restore_held_section_plus_appended_ticked_row_stays_held():
    after = _MT_LAST_HELD + "\n- [x] **Row 2** — bar\n"
    body, _ = restore_manual_testing_section(after, _MT_LAST_HELD)
    assert manual_testing_clearance(body) == "HELD"
    assert all_rows_ticked(body) is False
    _assert_gate_untouched(body, _MT_LAST_HELD)


def test_restore_counterfeit_nospace_heading_in_append_is_dropped():
    # `##Manual Testing` matches classify._MANUAL_HEADING_RE (`\s*`) but is not a
    # `_NEXT_HEADING_RE` line; relocated above the real heading it would become
    # the FIRST span match on the next round. It must be dropped, never moved.
    after = _MT_LAST_HELD + f"\n##Manual Testing\n\n{MANUAL_TESTING_SENTINEL}\n"
    body, _ = restore_manual_testing_section(after, _MT_LAST_HELD)
    assert body == _MT_LAST_HELD
    assert _manual_testing_span(body)[0] == _MT_LAST_HELD.index("## Manual Testing")
    _assert_gate_untouched(body, _MT_LAST_HELD)


def test_restore_duplicate_level2_heading_after_section_is_outside_gate():
    after = _MT_LAST_HELD + f"\n## Manual Testing\n\n{MANUAL_TESTING_SENTINEL}\n"
    body, _ = restore_manual_testing_section(after, _MT_LAST_HELD)
    assert manual_testing_clearance(body) == "HELD"
    _assert_gate_untouched(body, _MT_LAST_HELD)


def test_restore_whitespace_only_append_collapses_to_snapshot():
    body, restored = restore_manual_testing_section(_MT_LAST + "\n\n\n", _MT_LAST)
    assert (body, restored) == (_MT_LAST, True)


def test_restore_in_section_insert_when_not_last_is_reverted():
    after = _MT_BEFORE.replace("## Files changed", "Extra line.\n\n## Files changed")
    body, restored = restore_manual_testing_section(after, _MT_BEFORE)
    assert restored is True
    assert body == _MT_BEFORE


# ---------------------------------------------------------------------------
# commit_subject: coercion (decoration layer) and schema validation
# ---------------------------------------------------------------------------

from harness.schemas import (
    coerce_commit_subject, coerce_copy_type, coerce_pr_copy, retype_tooling_feat,
    validate_pr_copy,
)
from harness.state import Classification, HarnessError


def _flagged(**flags) -> Classification:
    c = Classification()
    for k, v in flags.items():
        setattr(c, k, v)
    return c


def test_coerce_commit_subject_table():
    """The three flag checks are order-sensitive — docs_only MUST be tested first.

    classify.py computes count_non_code = count_md + count_lock + count_snapshot, so a
    docs-only working set ALSO satisfies non_code_only. The `chore:` + docs_only row below
    is the one that fails if the checks are reordered: on the non_code_only branch `chore`
    is already an allowed type and the subject would be waved through as-is.
    """
    cases = [
        ("feat: add roster cache", _flagged(test_only=True), "test: add roster cache"),
        ("test: add roster cache", _flagged(test_only=True), "test: add roster cache"),
        ("feat: add roster cache", _flagged(), "feat: add roster cache"),
        ("chore: update backlog", _flagged(docs_only=True, non_code_only=True), "docs: update backlog"),
        ("feat: bump lockfile", _flagged(non_code_only=True), "chore: bump lockfile"),
    ]
    for subject, cls, expected in cases:
        assert coerce_commit_subject(subject, cls) == expected, (
            f"{subject!r} under docs={cls.docs_only} test={cls.test_only} "
            f"non_code={cls.non_code_only}")


def test_coerce_commit_subject_preserves_scope_and_bang():
    out = coerce_commit_subject("feat(harness)!: x", _flagged(test_only=True))
    assert out == "test(harness)!: x"


def test_coerce_commit_subject_unparseable_returns_unchanged():
    for subject in ("no type prefix here", "FEAT: uppercase type"):
        assert coerce_commit_subject(subject, _flagged(test_only=True)) == subject


# has_gm_visible: non-runtime denylist (Phase 1 of pr-copy-tooling-not-feat)

def test_is_gm_visible_path_denylist_table():
    """Every `_NON_RUNTIME` alternative is pinned: dropping `*.md` handling (`\\.md$`) flips the
    SimRecap README row, dropping `^[^/]+$` flips README.md."""
    cases = [
        ("bin/post-plan-now", False),
        ("bin/test-burndown", False),
        ("tools/postplan-harness/runner.py", False),
        (".claude/rules/x.md", False),
        (".github/workflows/ci.yml", False),
        ("README.md", False),
        (".gitignore", False),
        ("ibl5/tests/Foo/BarTest.php", False),
        ("ibl5/docs/decisions/0106-x.md", False),
        ("ibl5/bin/x", False),
        ("ibl5/phpstan-rules/Foo.php", False),
        ("ibl5/phpstan.neon", False),
        ("ibl5/phpunit.xml", False),
        ("ibl5/playwright.config.ts", False),
        ("ibl5/package.json", False),
        ("ibl5/composer.lock", False),
        ("ibl5/bun.lock", False),
        ("ibl5/vendor/x.php", False),
        ("ibl5/classes/SimRecap/README.md", False),
        ("engine/internal/sim/a_test.go", False),
        ("", False),
        ("  ", False),
        ("ibl5/classes/SimRecap/RecapPhasePolicy.php", True),
        ("ibl5/modules/Trades/index.php", True),
        ("ibl5/scripts/import.php", True),
        ("ibl5/shellScripts/sim.sh", True),
        ("ibl5/migrations/001_x.sql", True),
        ("ibl5/design/x.css", True),
        ("engine/internal/sim/a.go", True),
        ("engine/internal/sim/testdata/golden.json", True),
        ("newroot/whatever.txt", True),
    ]
    for path, expected in cases:
        assert is_gm_visible_path(path) is expected, path


def test_classify_sets_has_gm_visible_and_summary_prints_it():
    c = classify(["bin/x", ".claude/rules/y.md"], "")
    assert c.has_gm_visible is False
    assert "HAS_GM_VISIBLE=False" in c.summary()
    c = classify(["bin/x", "ibl5/classes/A.php"], "")
    assert c.has_gm_visible is True
    assert "HAS_GM_VISIBLE=True" in c.summary()


def test_has_gm_visible_is_independent_of_only_flag_ladder():
    """has_gm_visible is derived outside the `*_only` ladder (docs_only/test_only/non_code_only),
    so the order-sensitive `*_only` flags and `coerce_commit_subject` stay untouched."""
    c = classify(["ibl5/tests/ATest.php"], "")
    assert c.test_only is True and c.has_gm_visible is False
    c = classify(["ibl5/classes/A.php", "ibl5/tests/ATest.php"], "")
    assert c.test_only is False and c.has_gm_visible is True
    assert classify([], "").has_gm_visible is False


# tooling rule: feat -> chore when no GM-visible file (Phase 2 of pr-copy-tooling-not-feat)

def test_retype_tooling_feat_table():
    tooling = _flagged(count_total=2)
    mixed = _flagged(count_total=3, has_gm_visible=True)
    cases = [
        ("feat: add fleet status", tooling, "chore: add fleet status"),
        ("feat: add fleet status", mixed, "feat: add fleet status"),
        ("fix: x", _flagged(count_total=1), "fix: x"),
        ("chore: x", _flagged(count_total=1), "chore: x"),
        ("refactor: x", _flagged(count_total=1), "refactor: x"),
        ("feat: x", _flagged(count_total=0), "feat: x"),
        ("feat(harness)!: x", _flagged(count_total=1), "chore(harness)!: x"),
        ("FEAT: x", _flagged(count_total=1), "FEAT: x"),
        ("no type here", _flagged(count_total=1), "no type here"),
    ]
    for subject, cls, expected in cases:
        assert retype_tooling_feat(subject, cls) == expected, (
            f"{subject!r} count_total={cls.count_total} gm_visible={cls.has_gm_visible}")


def test_coerce_copy_type_runs_ladder_before_tooling_rule():
    cases = [
        (_flagged(test_only=True, count_total=1), "test: x"),
        (_flagged(docs_only=True, non_code_only=True, count_total=1), "docs: x"),
        (_flagged(non_code_only=True, count_total=1), "chore: x"),
        (_flagged(count_total=1), "chore: x"),
        (_flagged(count_total=1, has_gm_visible=True), "feat: x"),
    ]
    for cls, expected in cases:
        assert coerce_copy_type("feat: x", cls) == expected, vars(cls)


def test_coerce_pr_copy_retypes_title_subject_and_type():
    copy = {"type": "feat", "title": "feat: add fleet status",
            "commit_subject": "feat: add fleet status", "summary_md": "## Summary\n- x\n"}
    out = coerce_pr_copy(copy, _flagged(count_total=2))
    assert out["type"] == "chore"
    assert out["title"].startswith("chore: ")
    assert out["commit_subject"].startswith("chore: ")
    assert out["summary_md"] == "## Summary\n- x\n"
    validate_pr_copy(out)


def test_coerce_pr_copy_leaves_mixed_diff_and_typeless_dicts_alone():
    copy = {"type": "feat", "title": "feat: add fleet status",
            "commit_subject": "feat: add fleet status", "summary_md": "## Summary\n- x\n"}
    before = copy_module.deepcopy(copy)
    out = coerce_pr_copy(copy, _flagged(count_total=2, has_gm_visible=True))
    assert out == before

    typeless = {"title": "feat: x", "commit_subject": "feat: x", "summary_md": ""}
    out = coerce_pr_copy(typeless, _flagged(count_total=1))
    assert out["title"] == "chore: x"
    assert out["commit_subject"] == "chore: x"
    assert "type" not in out


def _valid_pr_copy() -> dict:
    return {"type": "chore", "title": "chore: a title",
            "commit_subject": "chore: a commit subject",
            "summary_md": "## Summary\n- x\n"}


def test_validate_pr_copy_requires_commit_subject():
    validate_pr_copy(_valid_pr_copy())          # control: the four-field object validates

    absent = _valid_pr_copy()
    absent.pop("commit_subject")
    non_string = _valid_pr_copy()
    non_string["commit_subject"] = 123
    wrong_type = _valid_pr_copy()
    wrong_type["commit_subject"] = "feat: disagrees with the type field"

    for bad in (absent, non_string, wrong_type):
        with pytest.raises(HarnessError) as ei:
            validate_pr_copy(bad)
        assert ei.value.kind == "schema"


def test_validate_pr_copy_rejects_envelope_wrapped_payload():
    """No envelope tolerance here — tolerance stays in the decoration layer.

    An envelope-wrapped payload must fail loudly rather than validating an object the
    validator never actually inspected.
    """
    with pytest.raises(HarnessError) as ei:
        validate_pr_copy({"pr_copy": _valid_pr_copy()})
    assert ei.value.kind == "schema"


# ---------------------------------------------------------------------------
# Phase 6: reviewer verification render + upsert
# ---------------------------------------------------------------------------

_RV_BODY = (
    "## Summary\n\nStuff happened.\n\n"
    "## Manual Testing\n\n"
    "- [ ] Check the layout looks correct\n"
    "- [ ] Verify the form submits\n\n"
    "## Notes\n\nSome notes.\n"
)

_RV_BLOCK = (
    REVIEWER_VERIFICATION_BEGIN + "\n"
    "## Reviewer verification\n\n"
    '- "Verify links resolve." \u2014 `cli-executable`: settleable\n'
    + REVIEWER_VERIFICATION_END
)


def test_reviewer_verification_lands_after_manual_testing():
    """The block inserts between the last checkbox and ## Notes.

    Negative assertion (same test): the substring between ## Manual Testing and
    the next ## heading still contains every original checkbox — the verification
    block does NOT overwrite the checkboxes.
    """
    block = _RV_BLOCK
    result = upsert_reviewer_verification(_RV_BODY, block)

    rv_start = result.index(REVIEWER_VERIFICATION_BEGIN)
    notes_start = result.index("## Notes")
    manual_start = result.index("## Manual Testing")

    # Block must be after Manual Testing and before Notes
    assert manual_start < rv_start < notes_start, (
        "reviewer-verification block must land after Manual Testing and before Notes"
    )

    # Original checkboxes must still be in the Manual Testing window
    between = result[manual_start:notes_start]
    assert "- [ ] Check the layout looks correct" in between
    assert "- [ ] Verify the form submits" in between


def test_reviewer_verification_appends_when_no_following_heading():
    """Manual Testing is the last section: block appends at end."""
    body = (
        "## Summary\n\nStuff happened.\n\n"
        "## Manual Testing\n\n"
        "- [ ] Verify the layout\n"
    )
    block = _RV_BLOCK
    result = upsert_reviewer_verification(body, block)

    assert REVIEWER_VERIFICATION_BEGIN in result
    # Block is at end — nothing follows END
    end_pos = result.index(REVIEWER_VERIFICATION_END)
    after = result[end_pos + len(REVIEWER_VERIFICATION_END):].strip()
    assert after == "", f"expected nothing after block end, got: {after!r}"

    # Checkboxes still in Manual Testing window
    manual_start = result.index("## Manual Testing")
    assert "- [ ] Verify the layout" in result[manual_start:]


def test_reviewer_verification_empty_block_removes_pair():
    """Idempotent cleanup: upserting an empty block removes the pair."""
    block = _RV_BLOCK
    with_block = upsert_reviewer_verification(_RV_BODY, block)
    assert REVIEWER_VERIFICATION_BEGIN in with_block

    cleaned = upsert_reviewer_verification(with_block, "")
    assert REVIEWER_VERIFICATION_BEGIN not in cleaned
    assert REVIEWER_VERIFICATION_END not in cleaned
    assert "## Notes" in cleaned  # rest of body preserved


# Each example holds a Manual Testing heading that GitHub does not render as one.
_HIDDEN_MT = [
    "```\n## Manual Testing\nexample\n```\n",
    "~~~\n## Manual Testing\nexample\n~~~\n",
    "````\n```\n## Manual Testing\n```\n````\n",
    "```\n```text\n## Manual Testing\n```\n",  # an info string closes no fence
    "<!--\n## Manual Testing\n-->\n",
]


@pytest.mark.parametrize("example", _HIDDEN_MT)
def test_manual_confirmation_skips_hidden_manual_testing_heading(example):
    head, tail = f"## Summary\n\n{example}\n", "## Manual Testing\n\n- [ ] real\n"
    assert upsert_manual_confirmation(head + tail, "HOLD") == (
        f"{head}HOLD\n\n{tail}")


@pytest.mark.parametrize("example", _HIDDEN_MT)
def test_manual_confirmation_appends_when_only_heading_is_hidden(example):
    body = f"## Summary\n\n{example}"
    assert upsert_manual_confirmation(body, "HOLD") == f"{body}\nHOLD\n"


@pytest.mark.parametrize("example", _HIDDEN_MT)
def test_reviewer_verification_skips_hidden_manual_testing_heading(example):
    body = f"## Summary\n\n{example}\n## Manual Testing\n\n- [ ] real\n"
    assert upsert_reviewer_verification(body, "RV") == f"{body}\nRV\n"


def test_reviewer_verification_ends_section_at_unfenced_subheading():
    section = "## Manual Testing\n\n- [ ] a\n\n```\n### fenced\n```\n\n- [ ] b\n\n"
    assert upsert_reviewer_verification(section + "### Notes\n", "RV") == (
        section + "RV\n\n### Notes\n")


@pytest.mark.parametrize("src,want,n", [
    ("Closes harness half of backlog issue #160 (skill half landed in PR #2158).",
     "Closes harness half of backlog issue a-jay85/IBL5-backlog#160 (skill half landed in PR #2158).", 1),
    ("See backlog items #12 and #13.", "See backlog items a-jay85/IBL5-backlog#12 and a-jay85/IBL5-backlog#13.", 2),
    ("Backlog #7, #8", "Backlog a-jay85/IBL5-backlog#7, a-jay85/IBL5-backlog#8", 2),
    ("Filed a-jay85/IBL5-backlog#9 from backlog housekeeping.", "Filed a-jay85/IBL5-backlog#9 from backlog housekeeping.", 0),
    ("Fixes #2311 and backlog", "Fixes #2311 and backlog", 0),
    ("See backlog: #160.", "See backlog: a-jay85/IBL5-backlog#160.", 1),
    ("Tracked (backlog) #5 here.", "Tracked (backlog) a-jay85/IBL5-backlog#5 here.", 1),
    ("backlog - #7", "backlog - a-jay85/IBL5-backlog#7", 1),
    ("backlog: #160, #161", "backlog: a-jay85/IBL5-backlog#160, a-jay85/IBL5-backlog#161", 2),
    ("See IBL5-backlog#9 now.", "See IBL5-backlog#9 now.", 0),
    ("Plain #42 only.", "Plain #42 only.", 0),
])
def test_qualify_backlog_refs(src, want, n):
    assert qualify_backlog_refs(src) == (want, n)


# ---------------------------------------------------------------------------
# Phase 4a: render_residual_phases / upsert_residual_phases (post-impl)
# ---------------------------------------------------------------------------

from harness.classify import (render_residual_phases, upsert_residual_phases,
                               RESIDUAL_PHASES_BEGIN, RESIDUAL_PHASES_END)


def test_render_residual_phases_empty_and_nonempty():
    """render([]) == ""; nonempty output has both markers, heading, and stripped bullets.

    Mutation caught: dropping removeprefix leaves the MISSING-PHASE: prefix in bullets.
    """
    assert render_residual_phases([]) == ""
    items = [
        "MISSING-PHASE: 2 — Phase 2: B (phase cites harness/b.py; none appeared in the diff)",
        "MISSING-PHASE: 3 — Phase 3: C (phase cites bin/c; none appeared in the diff)",
    ]
    out = render_residual_phases(items)
    assert out.startswith(RESIDUAL_PHASES_BEGIN)
    assert out.endswith(RESIDUAL_PHASES_END)
    assert "## Residual Phases" in out
    assert "- 2 — Phase 2: B" in out
    assert "- 3 — Phase 3: C" in out
    assert "MISSING-PHASE:" not in out


def test_render_residual_phases_says_it_does_not_hold_the_merge():
    """Arming reads only the slim review verdict, so the block must not claim a hold.

    Mutation caught: restoring the "Auto-merge is held (arming condition 3)" sentence.
    """
    out = render_residual_phases(["MISSING-PHASE: 2 — Phase 2: B (phase cites harness/b.py)"])
    assert "This list is information only and does not hold the merge." in out
    assert "Auto-merge is held" not in out
    assert "arming condition" not in out


def test_upsert_residual_phases_append_replace_remove():
    """Append, replace, and remove the marker block.

    Mutation caught: dropping the `if not block:` removal branch leaves v1 in place.
    """
    body = "## Summary\n- x"
    block_v1 = render_residual_phases(["MISSING-PHASE: 2 — B (...)"])
    block_v2 = render_residual_phases(["MISSING-PHASE: 3 — C (...)"])

    # append: body unchanged before the block
    appended = upsert_residual_phases(body, block_v1)
    assert body in appended
    assert RESIDUAL_PHASES_BEGIN in appended

    # replace: surrounding text is byte-identical
    replaced = upsert_residual_phases(appended, block_v2)
    assert body in replaced
    assert "3 — C" in replaced
    assert "2 — B" not in replaced

    # remove: upsert re-terminates the head with exactly one "\n" (body.rstrip() + "\n"),
    # so the restored body is the original plus a single trailing newline, not byte-identical.
    removed = upsert_residual_phases(replaced, "")
    assert removed == body.rstrip() + "\n"


def test_upsert_residual_phases_noop_without_items_or_markers():
    """Empty block + no markers → body unchanged; orphan END is left, nonempty block appended.

    Mutation caught: treating an orphan as well-formed slices the body.
    """
    body = "## Summary\n- x"
    assert upsert_residual_phases(body, "") == body

    orphan_body = f"## Summary\n{RESIDUAL_PHASES_END}\n- x"
    block = render_residual_phases(["MISSING-PHASE: 2 — B (...)"])
    result = upsert_residual_phases(orphan_body, block)
    assert RESIDUAL_PHASES_END in result
    assert RESIDUAL_PHASES_BEGIN in result
    assert "2 — B" in result


_NUMSTAT_DIFF = (
    "diff --git a/q.sql b/q.sql\n"
    "index 111..222 100644\n"
    "--- a/q.sql\n"
    "+++ b/q.sql\n"
    "@@ -1,3 +1,3 @@\n"
    " keep\n"
    "--- sql comment\n"
    "+++x\n"
    "-gone\n"
    "+new\n"
    "diff --git a/n.txt b/n.txt\n"
    "new file mode 100644\n"
    "--- /dev/null\n"
    "+++ b/n.txt\n"
    "@@ -0,0 +1 @@\n"
    "+line\n"
)


def test_numstat_text_counts_dash_prefixed_content_inside_hunks():
    # Deleted '-- sql comment' renders as '--- sql comment'; added '++x' as '+++x'.
    assert numstat_text(_NUMSTAT_DIFF).splitlines() == ["2\t2\tq.sql", "1\t0\tn.txt"]


def test_numstat_text_does_not_count_file_headers():
    diff = ("diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1 +1 @@\n-x\n+y\n")
    assert numstat_text(diff) == "1\t1\ta"


def test_strip_runner_blocks_removes_merge_digest():
    body = f"A\n{MERGE_DIGEST_BEGIN}\nstale quote\n{MERGE_DIGEST_END}\nB\n"
    assert strip_runner_blocks(body) == "A\n\nB\n"


def test_strip_runner_blocks_removes_files_changed():
    body = f"A\n{FILES_CHANGED_BEGIN}\n- x.py\n{FILES_CHANGED_END}\nB\n"
    assert strip_runner_blocks(body) == "A\n\nB\n"


def test_strip_runner_blocks_keeps_other_marker_blocks():
    body = f"A\n{SCOPE_NOTES_BEGIN}\nnote\n{SCOPE_NOTES_END}\nB\n"
    assert strip_runner_blocks(body) == body


@pytest.mark.parametrize("body", [
    f"x {MERGE_DIGEST_BEGIN} y",
    f"x {MERGE_DIGEST_END} y {MERGE_DIGEST_BEGIN} z",
])
def test_strip_runner_blocks_leaves_unbalanced_pair_intact(body):
    assert strip_runner_blocks(body) == body


def test_strip_runner_blocks_treats_none_as_empty():
    assert strip_runner_blocks(None) == ""


def _pc_block(text="rows=1"):
    return f"{PLAN_CHECKS_BEGIN}\n{text}\n{PLAN_CHECKS_END}"


def test_upsert_plan_checks_appends_when_absent():
    out = upsert_plan_checks("Intro text.", _pc_block())
    assert out == "Intro text.\n\n" + _pc_block() + "\n"
    assert extract_plan_checks(out) == _pc_block()


def test_upsert_plan_checks_replaces_existing_block():
    body = "Head text.\n\n" + _pc_block("OLD-TEXT") + "\n\nTail text.\n"
    out = upsert_plan_checks(body, _pc_block("NEW-TEXT"))
    assert "OLD-TEXT" not in out
    assert out == "Head text.\n\n" + _pc_block("NEW-TEXT") + "\n\nTail text.\n"


def test_upsert_plan_checks_repairs_duplicate_markers():
    body = "Intro.\n" + _pc_block("A") + "\nmid\n" + _pc_block("B") + "\n"
    out = upsert_plan_checks(body, _pc_block("NEW"))
    assert out.count(PLAN_CHECKS_BEGIN) == 1
    assert out.count(PLAN_CHECKS_END) == 1
    assert extract_plan_checks(out) == _pc_block("NEW")
    assert "Intro." in out


def test_extract_plan_checks_returns_none_on_missing_end_marker():
    assert extract_plan_checks(f"x\n{PLAN_CHECKS_BEGIN}\nrows\n") is None


def test_extract_plan_checks_returns_none_when_end_precedes_begin():
    assert extract_plan_checks(f"{PLAN_CHECKS_END}\nrows\n{PLAN_CHECKS_BEGIN}\n") is None


def test_strip_truncation_hedge_drops_only_truncated_diff_sentences():
    from harness.classify import strip_truncation_hedge
    body = ("## Summary\n"
            "- Adds the watch loop. The diff was truncated, so this covers only the files shown.\n"
            "- The summary covers only a truncated diff.\n"
            "- Keeps the TRUNCATE guard on the down file.\n"
            "Unrelated diff note stays.\n")
    out, n = strip_truncation_hedge(body)
    assert n == 2
    assert "- Adds the watch loop." in out
    assert "truncated diff" not in out and "diff was truncated" not in out
    assert "- Keeps the TRUNCATE guard on the down file." in out
    assert "Unrelated diff note stays." in out
    assert "\n- \n" not in out


@pytest.mark.parametrize("prefix", ["- ", "  * ", "12. ", "- [ ] ", "  "])
def test_strip_truncation_hedge_keeps_prefix_when_first_sentence_dropped(prefix):
    from harness.classify import strip_truncation_hedge
    body = f"{prefix}The diff was truncated. Adds the watch loop."
    assert strip_truncation_hedge(body) == (f"{prefix}Adds the watch loop.", 1)
    assert strip_truncation_hedge(f"{prefix}The diff was truncated. ") == ("", 1)


@pytest.mark.parametrize("first", [
    "Adds **the watch loop.**",
    "Adds the watch loop (see the runner.)",
    "Adds the `watch.`",
    "Adds _the watch loop!_",
    "Adds the loop (**`watch`?**)",
    "Adds **the loop (watch.)**",
])
def test_strip_truncation_hedge_splits_after_closing_characters(first):
    from harness.classify import strip_truncation_hedge
    body = f"- {first} The summary covers only the files shown because the diff was truncated."
    assert strip_truncation_hedge(body) == (f"- {first}", 1)


@pytest.mark.parametrize("sentence", [
    "The diff was truncated, so this summary names nothing beyond the files shown.",
    "Because the diff was truncated, this description names the visible portion.",
])
def test_strip_truncation_hedge_drops_self_referential_hedges(sentence):
    from harness.classify import strip_truncation_hedge
    assert strip_truncation_hedge(sentence) == ("", 1)


@pytest.mark.parametrize("sentence", [
    "This summary covers only the first part of a truncated diff.",
    "This summary only covers part of the truncated diff.",
    "Because the diff was truncated, this summary only reflects part of the change.",
    "This description is based on the truncated diff.",
])
def test_strip_truncation_hedge_drops_this_summary_hedges(sentence):
    from harness.classify import strip_truncation_hedge
    assert strip_truncation_hedge(sentence) == ("", 1)


def test_strip_truncation_hedge_keeps_claim_joined_to_hedge_by_semicolon():
    from harness.classify import strip_truncation_hedge
    body = ("- Adds the watch loop; the summary covers only the files shown"
            " because the diff was truncated.")
    assert strip_truncation_hedge(body) == ("- Adds the watch loop.", 1)
    body = "- The diff was truncated; this summary covers only the files shown."
    assert strip_truncation_hedge(body) == ("", 2)


@pytest.mark.parametrize("line", [
    "- Raises the cap so the reviewer's diff is no longer truncated.",
    "- Warns the reviewer when the diff is truncated.",
    "- Handles a truncated diff in the fidelity packet.",
    "- Adds a note listing the files shown when the diff is truncated.",
    "- Marks the visible portion of a truncated diff in the packet.",
    "- The truncation note now covers only diffs over the cap.",
    "- The diff was truncated before this fix; it now passes in full.",
    "- The diff is truncated at 60000 characters before the security call.",
    "- The review packet covers only the first 60000 characters of a truncated diff.",
    "- Lists the files shown to the reviewer when the diff is truncated.",
    "- Adds a truncated-diff note to the review packet; this only covers the pr-copy call.",
    "- Ensures the summary covers only visible changes when the diff is truncated.",
    "- Checks that the description is based on the full diff when the diff is truncated.",
])
def test_strip_truncation_hedge_keeps_real_changes_about_diff_truncation(line):
    from harness.classify import strip_truncation_hedge
    body = f"## Summary\n{line}\n"
    assert strip_truncation_hedge(body) == (body, 0)


def test_strip_truncation_hedge_leaves_clean_body_alone():
    from harness.classify import strip_truncation_hedge
    body = "## Summary\n- Truncates long log lines.\n"
    assert strip_truncation_hedge(body) == (body, 0)


def test_span_ignores_mid_line_comment_opener():
    body = ("## Manual Testing\n\n- [x] **R1** — strip `<!--` markers\n"
            "- [ ] **R2** — b\n\n## Files changed\n\nx\n")
    assert _manual_testing_span(body) == (0, body.index("## Files changed"))


# --- Close calls block ------------------------------------------------------

_CC_BODY = "## Summary\n\ntext\n\n## Manual Testing\n\n- [x] a\n"
_CC_ITEMS = [("A", "B", "C.")]


def test_render_close_calls_escapes_comment_marker():
    marker = "<!-- no-adr: skip it -->"
    block = render_close_calls([(marker, f"`{marker}`", "r")])
    assert "<!-- no-adr" not in block
    assert block.count("<!--") == 2  # the two block markers
    block = render_close_calls([("a", "b", "<details> keeps `list<int>`")])
    assert "&lt;details>" in block
    assert "keeps \\`list&lt;int>\\`" in block
    block = render_close_calls([("a", "b", "`` then <details>")])
    assert "&lt;details>" in block


def _outside_code_spans(line):
    """The line minus its code spans, paired across the whole line as GitHub does."""
    tokens = re.findall(r"\\.|`+|[^\\`]+|\\", line)
    out, i = [], 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("`"):
            # a closer is a same-length run; a backslash does not escape it inside a span
            rest = "".join(tokens[i + 1:])
            close = re.search(rf"(?<!`){tok}(?!`)", rest)
            if close:
                tokens[i + 1:] = re.findall(r"\\.|`+|[^\\`]+|\\", rest[close.end():])
                i += 1
                continue
        out.append(tok)
        i += 1
    return "".join(out)


@pytest.mark.parametrize("item", [
    ("strip a ` char", "use a `<table>` layout", "r"),
    ("`<table> " + "x" * 400 + "`", "use a `<b>` layout", "r"),  # 300-char cut in a span
    ("x" * 290 + " `<i>` `<table>`", "use a `<b>` layout", "r"),
    ("a \\` b", "use a `<table>` layout", "r"),
    ("`` then", "use a `<table>` layout", "\\\\` <details>"),
    ("use a `<table>` layout", "`<b>`", "a lone ` <details>"),
    # GitHub reads a URL, a link target or a link title before any code span
    ("see http://x.co/` <details> `", "b", "r"),
    ("see www.x.co/` <details> `", "b", "r"),
    ("see ftp://x.co/` <details> `", "b", "r"),
    ('[a](u ")`") <details> `', "b", "r"),
    ("see http://x.co/` and `", "use a ` <details> `", "r"),  # taken in another field
    ('[a](u "', '`x") <details> `', "r"),
])
def test_render_close_calls_leaves_no_raw_tag_across_fields(item):
    line = next(ln for ln in render_close_calls([item]).splitlines()
                if ln.startswith("> "))
    assert "<" not in _outside_code_spans(line)
    assert "<" not in line  # holds whichever backticks GitHub pairs


def test_render_close_calls_keeps_code_spans_without_a_tag():
    block = render_close_calls([("run `bin/x` at http://x.co/a", "`b > c`", "`<b>` d")])
    assert "**Chose:** run `bin/x` at http://x.co/a **Other option:** `b > c` **" in block
    assert "**Reason:** \\`&lt;b>\\` d" in block  # readable, with no literal `&lt;`


def test_render_close_calls_does_not_revive_an_escaped_backtick():
    block = render_close_calls([("a \\` b \\\\` c ` d", "b", "c")])
    assert "**Chose:** a \\` b \\\\\\` c \\` d **Other" in block


def test_render_close_calls_shows_an_escaped_tag_opener_as_written():
    block = render_close_calls([("match `\\<id` as a word", "`\\\\<b`", "c")])
    # an even backslash run leaves `&lt;` a live entity, so the reader sees `\<id`
    assert "match \\`\\\\&lt;id\\` as" in block
    assert "\\`\\\\\\\\&lt;b\\`" in block


def test_render_close_calls_links_nothing_from_an_escaped_code_span():
    block = render_close_calls([
        ("add `/** @var list<int> */` and keep `#12`", "a lone ` by @who, closes #7",
         "`<b>` at https://x.co/@me/a#12")])
    assert not re.search(r"@var|@who|#12`|#12\\|#7", block)
    assert "@\u200bvar list&lt;int>" in block
    assert "keep \\`#\u200b12\\`" in block
    assert "closes ref #\u200b7" in block
    assert "https://x.co/@me/a#12" in block  # a URL still works


@pytest.mark.parametrize("ref,shown", [
    ("closes GH-12", "closes ref GH-\u200b12"),
    ("gh-12", "gh-\u200b12"),
    ("&#64;who", "&#64;\u200bwho"),  # GitHub decodes the entity, then links the name
    ("&num;12", "&num;\u200b12"),
    ("\\[a](@who)", "\\[a](@\u200bwho)"),  # neither of these is a link, so the name is live
    ("[a\\](@who)", "[a\\](@\u200bwho)"),
    ("[a](@who\\)", "[a](@\u200bwho\\)"),
    ("awww.x.co @who", "awww.x.co @\u200bwho"),
    ("_@who_", "_@\u200bwho_"),
    ("(@who)", "(@\u200bwho)"),
    # GitHub links no `ftp://` URL, so a ref inside one is live
    ("ftp://user@host.com/a#1", "ftp://user@host.com/a#\u200b1"),
    ("FTP://host.com/@me/#12", "FTP://host.com/@\u200bme/#\u200b12"),
    ("sftp://x.co/@octocat", "sftp://x.co/@\u200boctocat"),
])
def test_render_close_calls_breaks_every_ref_form_in_an_escaped_field(ref, shown):
    assert f"\\`&lt;b>\\` {shown} **Other" in render_close_calls([(f"`<b>` {ref}", "b", "c")])


@pytest.mark.parametrize("text", [
    "www.npmjs.com/package/@types/node",
    "(www.x.co/#12)",
    "[doc](#3-setup)",
    '[doc](#3-setup "part 3")',
    "[@who](https://x.co/#12)",
    "&#60;",
    "HTTPS://x.co/@me",
    "actions/checkout@v4",  # GitHub links no name right after a letter or a digit
    "git@github.com:o/r",
    "v2@who",
])
def test_render_close_calls_leaves_links_and_entities_whole_in_an_escaped_field(text):
    assert f"\\`&lt;b>\\` {text} **Other" in render_close_calls([(f"`<b>` {text}", "b", "c")])


def test_render_close_calls_keeps_refs_when_spans_are_kept():
    block = render_close_calls([("run `@var` after #12", "b", "c")])
    assert "run `@var` after #12 **Other" in block


def test_render_close_calls_breaks_closing_keyword():
    block = render_close_calls(
        [("a", "b", "closes #12 and fixes a-jay85/IBL5-backlog#3")])
    assert "closes ref #12" in block
    assert "fixes ref a-jay85/IBL5-backlog#3" in block
    assert "resolves ref GH-12" in render_close_calls([("a", "b", "resolves GH-12")])
    link = "[backlog#2208](https://github.com/a-jay85/IBL5-backlog/issues/2208)"
    linked = render_close_calls([("a", "b", f"this closes {link}")])
    assert f"this closes ref {link}" in linked


@pytest.mark.parametrize("field,want", [
    ("open http://main.localhost/ibl5/`@name`",
     "open http://main.localhost/ibl5/ `@name`"),
    ("(HTTP://x.localhost)`@name`", "(HTTP://x.localhost) `@name`"),
    ("https://x.com/a`@name`", "https://x.com/a `@name`"),
    ("ftp://x.com/`@name`", "ftp://x.com/ `@name`"),
    ("www.example.com/`@name`", "www.example.com/ `@name`"),
    ("`a`http://x.com/`b`", "`a`http://x.com/ `b`"),
    # a `<` field escapes its backticks, and the URL must still stop before them
    ("open http://x.localhost/ibl5/`<table>`",
     "open http://x.localhost/ibl5/ \\`&lt;table>\\`"),
])
def test_render_close_calls_splits_url_from_glued_code_span(field, want):
    block = render_close_calls([(field, "b", "c")])
    assert f"**Chose:** {want} **Other option:**" in block


@pytest.mark.parametrize("field", [
    "see `http://x.com/` then",
    "http://x.com/ `b`",
    "mailto:a@b.co/`b`",
    "foo@example.com`b`",
    "call http.get`b`",
    "a plain http://x.com/ link",
])
def test_render_close_calls_leaves_unglued_field_unchanged(field):
    block = render_close_calls([(field, "b", "c")])
    assert f"**Chose:** {field} **Other option:**" in block


def test_render_close_calls_adds_no_space_before_escaped_backtick():
    # a space between the backslash and the backtick would revive the code span
    block = render_close_calls([("http://x.com/\\`<b>`", "b", "c")])
    assert "http://x.com/\\`&lt;b>" in block


@pytest.mark.parametrize("field, want", [
    # a stray backtick pairs with the glued one, so the field keeps no spans
    ("it`s at http://x.com/`<table>`", "it\\`s at http://x.com/ \\`&lt;table>\\`"),
    ("it`s at http://x.com/`b`", "it\\`s at http://x.com/ \\`b\\`"),
    ("see `http://x.com/` <b>", "see \\`http://x.com/ \\` &lt;b>"),
    ("see http://x.com/<b>", "see http://x.com/ &lt;b>"),
    ("see http://x.com/\\<b>", "see http://x.com/\\ &lt;b>"),
    ("see www.x.com<`b`", "see www.x.com &lt;\\`b\\`"),
    ("use https://<host>/a", "use https://&lt;host>/a"),  # no host, so GitHub links nothing
])
def test_render_close_calls_escaped_field_ends_url_before_escape(field, want):
    """A URL runs through an escaped backtick or `&lt;`, so a space ends it first."""
    assert f"**Chose:** {want} **Other option:**" in render_close_calls([(field, "b", "c")])


def test_render_close_calls_keeps_text_on_one_line():
    block = render_close_calls([("x\n## Manual Testing\n- [ ] y", "b", "c")])
    headings = [ln for ln in block.splitlines() if ln.startswith("#")]
    assert headings == ["## Close calls"]
    assert "- [ ]" not in block


def test_render_close_calls_is_hidden_from_after_merge_prose_gate(tmp_path):
    step = "the owner runs the backfill script by hand after merge"
    block = render_close_calls([(step, step, step)])
    body = tmp_path / "body.md"
    body.write_text(f"## Summary\n\ntext\n\n{block}\n", encoding="utf-8")
    lib = os.path.join(REPO_ROOT, "bin", "lib", "post-merge-rows.sh")
    proc = subprocess.run(
        ["bash", "-c", 'source "$1"; pmr_prose_hits "$2"', "_", lib, str(body)],
        capture_output=True, text=True)
    assert (proc.returncode, proc.stdout) == (1, "")


def test_upsert_close_calls_inserts_before_manual_testing():
    out = upsert_close_calls(_CC_BODY, render_close_calls(_CC_ITEMS))
    assert out.index("## Summary") < out.index("## Close calls")
    assert out.index("## Close calls") < out.index("## Manual Testing")


@pytest.mark.parametrize("body", [_CC_BODY, "## Summary\n\ntext\n"])
def test_upsert_close_calls_is_idempotent(body):
    block = render_close_calls(_CC_ITEMS)
    once = upsert_close_calls(body, block)
    assert upsert_close_calls(once, block) == once
    assert once.count(CLOSE_CALLS_BEGIN) == 1


@pytest.mark.parametrize("fence", ["```", "~~~"])
def test_upsert_close_calls_skips_fenced_manual_testing_heading(fence):
    example = f"{fence}markdown\n## Manual Testing\n\n- [ ] example\n{fence}\n"
    block = render_close_calls(_CC_ITEMS)
    out = upsert_close_calls(f"## Summary\n\n{example}\n## Manual Testing\n\n- [x] a\n", block)
    assert example in out
    assert out.index(example) < out.index(block) < out.index("- [x] a")
    # only a fenced heading: append, never split the example
    out = upsert_close_calls(f"## Summary\n\n{example}", block)
    assert example in out
    assert out.index(example) < out.index(block)


def test_upsert_close_calls_moves_block_above_manual_testing():
    block = render_close_calls(_CC_ITEMS)
    out = upsert_close_calls(f"{_CC_BODY}\n{block}\n", block)
    assert out.count(CLOSE_CALLS_BEGIN) == 1
    assert out.index("## Close calls") < out.index("## Manual Testing")


def test_upsert_close_calls_leaves_orphan_marker():
    block = render_close_calls(_CC_ITEMS)
    body = f"## Summary\n\ntext\n\n{CLOSE_CALLS_BEGIN}\ntail text\n"
    once = upsert_close_calls(body, block)
    assert "tail text" in once
    assert once.count(block) == 1
    assert once.count(CLOSE_CALLS_END) == 1
    twice = upsert_close_calls(once, block)
    assert "tail text" in twice
    assert twice == once


def _heading_renders(out: str, heading: str) -> bool:
    """True when `heading` is outside every code fence. A run indented 4+ columns opens none."""
    fence = ""
    for raw in out.splitlines():
        line = raw.expandtabs(4)
        m = re.match(r" {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if m and m[1].startswith(fence) and not m[2].strip():
                fence = ""
        elif m and not (m[1][0] == "`" and "`" in m[2]):
            fence = m[1]
        elif line == heading:
            return True
    return False


_INDENTED_FIRST_LINE = ["    ```\n    code\n\n", "\t~~~\n\tcode\n\n", "\n \t\n    ```\n    code\n\n"]


@pytest.mark.parametrize("before", _INDENTED_FIRST_LINE)
def test_upsert_close_calls_keeps_first_line_indent(before):
    block = render_close_calls(_CC_ITEMS)
    out = upsert_close_calls(before + "## Manual Testing\n- x\n", block)
    assert _heading_renders(out, "## Close calls")
    assert _heading_renders(out, "## Manual Testing")
    assert out.index("## Close calls") < out.index("## Manual Testing")


@pytest.mark.parametrize("before", _INDENTED_FIRST_LINE)
def test_upsert_close_calls_with_indented_first_line_is_idempotent(before):
    block = render_close_calls(_CC_ITEMS)
    once = upsert_close_calls(before + "## Manual Testing\n- x\n", block)
    assert upsert_close_calls(once, block) == once


def test_cc_join_strips_only_edge_blank_lines():
    assert _cc_join("\n \t\n  a\n\n", "", " \n", "b\n") == "  a\n\nb\n"
    assert _cc_join("\r\n  a\r\n") == "  a\n"
    assert _cc_join("", " \n") == ""


def test_heading_renders_rejects_a_fenced_heading():
    assert not _heading_renders("```\ncode\n\n## Manual Testing\n", "## Manual Testing")
    assert _heading_renders("```\ncode\n```\n\n## Manual Testing\n", "## Manual Testing")


def test_close_calls_plan_with_one_close_call_yields_section():
    plan = "# Plan\n\n- **Close call:** A **Other option:** B **Reason:** C.\n"
    out = upsert_close_calls(_CC_BODY, render_close_calls(parse_close_calls(plan)))
    line = "- **Chose:** A **Other option:** B **Reason:** C."
    assert line in out
    assert out.index(line) < out.index("## Manual Testing")


def test_close_calls_clear_and_bare_forks_yield_no_section():
    plan = ("# Plan\n\n"
            "- **Clear:** reuse the helper **Reason:** it exists\n"
            "- **Reuse the helper** (self-resolved): it exists.\n\n"
            "```text\n"
            "- **Close call:** A **Other option:** B **Reason:** C.\n"
            "```\n")
    out = upsert_close_calls(_CC_BODY, render_close_calls(parse_close_calls(plan)))
    assert "## Close calls" not in out
    assert "close-calls-begin" not in out
    assert out == _CC_BODY


# ---------------------------------------------------------------------------
# Manual-confirmation block: render / upsert (moved from the retired hold-justification tests)
# ---------------------------------------------------------------------------

from harness.armable import manual_testing_clearance as _mt_clearance
from harness.classify import (render_manual_confirmation, upsert_manual_confirmation)

_MC_BASE = "## Summary\nstuff\n\n## Manual Testing\n\n- [x] ok\n"

_HOSTILE_CONFIRMATION = (
    "this plan documents the `## Manual Testing` heading and a - [x] checklist row."
)


def test_render_manual_confirmation_empty_returns_empty():
    assert render_manual_confirmation("") == ""
    assert render_manual_confirmation("   ") == ""


def test_render_manual_confirmation_nonempty_contains_markers_and_heading():
    block = render_manual_confirmation("some justification text")
    assert "<!-- manual-confirmation:begin -->" in block
    assert "<!-- manual-confirmation:end -->" in block
    assert "## Manual confirmation needed" in block
    assert "some justification text" in block


def test_upsert_manual_confirmation_no_empty_heading():
    assert "Manual confirmation needed" not in upsert_manual_confirmation(_MC_BASE, "")


def test_upsert_manual_confirmation_idempotent():
    block = render_manual_confirmation("hold text")
    once = upsert_manual_confirmation(_MC_BASE, block)
    twice = upsert_manual_confirmation(once, block)
    assert twice.count("## Manual confirmation needed") == 1


def test_upsert_manual_confirmation_ordering():
    block = render_manual_confirmation("hold text")
    result = upsert_manual_confirmation(_MC_BASE, block)
    assert result.index("## Manual confirmation needed") < result.index("## Manual Testing")


def test_upsert_manual_confirmation_removal():
    block = render_manual_confirmation("hold text")
    with_block = upsert_manual_confirmation(_MC_BASE, block)
    removed = upsert_manual_confirmation(with_block, "")
    assert "Manual confirmation needed" not in removed
    assert "## Summary" in removed
    assert "## Manual Testing" in removed


def test_hostile_confirmation_does_not_manufacture_cleared():
    block = render_manual_confirmation(_HOSTILE_CONFIRMATION)
    body = upsert_manual_confirmation("## Summary\nstuff\n", block)
    assert _mt_clearance(body) != "CLEARED"


def test_hostile_confirmation_does_not_truncate_real_held_window():
    base = "## Summary\nstuff\n\n## Manual Testing\n\n- [ ] eyeball the layout\n"
    body = upsert_manual_confirmation(base, render_manual_confirmation(_HOSTILE_CONFIRMATION))
    assert _mt_clearance(body) == "HELD"


@pytest.mark.parametrize("false_opener", [
    "``` x ``` is inline code", "    ```", "\t~~~", "```a`b"])
def test_close_calls_lands_above_manual_testing_after_a_false_fence_opener(false_opener):
    body = f"{false_opener}\n\n## Manual Testing\n\n- [ ] row\n"
    out = upsert_close_calls(body, _CC_FALSE_OPENER_BLOCK)
    assert out.index(_CC_FALSE_OPENER_BLOCK) < out.index("## Manual Testing")


@pytest.mark.parametrize("before", [
    "- ```\n  code\n  ```",
    "1. ```bash\n   code\n   ```",
    "- a\n  - ~~~\n    code\n    ~~~",
    "- item\n\n  ```\n  never closed",
    "- ```\n  never closed",
    "- item\nlazy text\n\n    ```\n    code\n  ```",
])
def test_close_calls_lands_above_manual_testing_after_a_list_fence(before):
    body = f"{before}\n\n## Manual Testing\n\n- [ ] row\n"
    assert _manual_testing_span(body)[0] == body.index("## Manual Testing")
    out = upsert_close_calls(body, _CC_FALSE_OPENER_BLOCK)
    assert out.index(_CC_FALSE_OPENER_BLOCK) < out.index("## Manual Testing")


@pytest.mark.parametrize("before", [
    "- ```\n  code\n```",  # the dedented run ends the item and opens a new fence
    "text\n2. ```\n```",  # a 2. line cannot interrupt a paragraph
    "```\n    ```",  # a run indented 4+ columns closes nothing
    "-\n\n  ```",  # a blank line ends an empty item
])
def test_manual_testing_span_skips_a_heading_a_later_fence_hides(before):
    assert _manual_testing_span(f"{before}\n\n## Manual Testing\n\n- [ ] row\n") is None


def test_render_close_calls_escapes_a_tag_after_a_backtick_link_destination():
    block = render_close_calls([("[a](`) <details> `", "b", "c")])
    assert "<details>" not in block


@pytest.mark.parametrize("opener,closer", [
    ("```", "```"), ("   ```text", "```"), ("````", "````"), ("~~~ a`b", "~~~"),
    ("  ```", "   ```")])
def test_manual_testing_span_still_skips_a_fenced_heading(opener, closer):
    body = f"{opener}\n## Manual Testing\n{closer}\n\n## Manual Testing\n\n- [ ] row\n"
    assert _manual_testing_span(body)[0] == body.rindex("## Manual Testing")


@pytest.mark.parametrize("prefix", [
    "- item\n\n    ```\n    code\n  ```\n",
    "- item\n    ~~~\n    code\n  ~~~\n",
    "1. item\n\n\t```\n\tcode\n   ```\n",
    "- a\n  - b\n\n      ```\n      ## Manual Testing\n    ```\n",
    "- - a\n\n       ```\n       code\n    ```\n",
    "- item\n\n        ```\n",  # 6 columns past the item: indented code
    "- item\n\ntext\n\n    ```\n",  # the item ended, so this is indented code
    "* * *\n\n    ```\n",  # a rule opens no item
    "<!--\n```\n-->\n\n``` x ``` is inline code\n",
    "<!-- ``` -->\n\n    ```\n",
])
def test_close_calls_land_above_manual_testing_after_a_list_or_comment_fence(prefix):
    body = f"{prefix}\n## Manual Testing\n\n- [ ] row\n"
    assert _manual_testing_span(body) == (body.rindex("## Manual Testing"), len(body))
    out = upsert_close_calls(body, _CC_FALSE_OPENER_BLOCK)
    assert out.index(_CC_FALSE_OPENER_BLOCK) < out.rindex("## Manual Testing")


def test_commented_heading_after_a_false_opener_stays_hidden():
    body = "    ```\n\n<!--\n## Manual Testing\n-->\n\n## Manual Testing\n\n- [ ] row\n"
    assert _manual_testing_span(body)[0] == body.rindex("## Manual Testing")


_CC_FALSE_OPENER_BLOCK = "<!-- test-close-calls -->"


@pytest.mark.parametrize("before", [
    "- item\n-     x\nTitle\n  ```\n",  # indented code opens the second item
    "text\n-      code\nmore\n  ```",
    "- item\n-\tx\n\nTitle\n  ~~~",
    "<div>\n- a\n\n  ```",  # a marker in raw HTML opens no item
    "- a\n  - b\n\ntext\n   ````\n   ```",  # a shorter run closes nothing
    "- a\n\n<!--\n",  # the open comment hides the rest
    "<pre>\n",
    # GitHub passes raw HTML on, so an open comment or tag hides the rest of the page
    "- <!--\n\ntext\n",
    "> <!--\n-->\n",
    "<!-- a --> <!-- b\n",
    "<!--\n--> <!-- b\n",
    "<div title='\n",
    "- item\n  <div title='\n<!-- c -->\n",
    "- <div a\n- <!--\n > q\n",
    "<pre>\n<!--\n</pre>\n",
    "- a\n</details>",  # the tag line runs on to the next blank line
    "<details><summary>Log</summary>\n`<!-- a` is the marker\n",  # raw HTML, not code
])
def test_manual_testing_span_is_none_when_the_heading_is_hidden(before):
    # Checked against cmark-gfm, GitHub's parser: none of these renders the heading.
    body = f"{before}\n## Manual Testing\n\n- [ ] row\n"
    assert _manual_testing_span(body) is None
    block = _CC_FALSE_OPENER_BLOCK
    assert upsert_close_calls(body, block) == f"{body.strip()}\n\n{block}\n"
    assert upsert_after_merge(body, block) == f"{body.rstrip()}\n\n{block}\n"
    assert upsert_ticked_sentinel(body.replace("[ ]", "[x]"))[1] is False
    assert restore_manual_testing_section(body + "more\n", body) == (body + "more\n", False)


@pytest.mark.parametrize("before", [
    "text\n2. b\n\n   ```\n   code\n   ```",  # `2.` may or may not open an item
    "- a\n*b*\n  ```\n  code\n  ```",  # `*b*` may or may not stay in the item
])
def test_manual_testing_span_gives_up_when_a_fence_owner_is_unsure(before):
    assert _manual_testing_span(f"{before}\n\n## Manual Testing\n\n- [ ] row\n") is None


@pytest.mark.parametrize("before", [
    "-\titem\n\n\t```\n\tcode\n\t```",  # tabs
    "- a\n  - b\n    - c\n\n      ~~~\n      ## Manual Testing\n      ~~~",
    "- item\nlazy one\nlazy two\n\n  ```\n  code\n  ```",
    "text\n\n    ```\n    ## Manual Testing",  # indented code after a blank line
    "~~~~md\n~~~\n## Manual Testing\n~~~~",
    "`````\n```\n## Manual Testing\n````\n`````",
    "<!--\n\n## Manual Testing\n\n-->",
    "<!-->\n\ntext",  # GitHub closes this comment at once
    "- <!-- a -->\n\ntext",
    "- <img\n  src='a'>\n\n`<!--` in code",
    "<details><summary>s</summary>\n`<!-- a -->` ends here\n\n</details>",
    "- <b>a</b>\n\ntext\n`<!-- a` is code",
    "<details>\n<summary>s</summary>\n\n```\ncode\n```\n\n</details>\n<!-- end -->",
    "<pre>\n\n## Manual Testing\n</pre>",
    "> ```\n> code",  # a quoted fence ends with its quote
    "10. a\n\n    ```\n    code\n    ```\n2. b",
    "```\x0cx\n## Manual Testing\n```",
    "```\n```\u2028\n## Manual Testing\n```",  # U+2028 ends no line on GitHub
])
@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_manual_testing_span_finds_the_rendered_heading_in_odd_bodies(before, eol):
    body = f"{before}\n\n## Manual Testing\n\n- [ ] row\n\n## Files\n".replace("\n", eol)
    assert _manual_testing_span(body) == (
        body.rindex("## Manual Testing"), body.rindex("## Files"))


def test_manual_testing_span_gives_up_when_the_section_end_is_unsure():
    body = "## Manual Testing\n\ntext\n2. b\n\n   ```\n\n## Files\n"
    assert _manual_testing_span(body) is None
