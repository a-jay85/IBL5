"""The docs-refresh shell helpers in `bin/lib/pr-armable.sh`.

`bin/docfix-split` calls `pr_docs_refresh_rules_date_only` to pick a changed rules file's
pile, so every reject case runs through `bash`, next to its Python twin in armable.py.
`pr_docs_refresh_hold` has no Python twin since ADR-0364 retired arming condition (7); its
clause tests run the shell only. The path allowlist tests live in test_armable.py."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.armable import docs_refresh_rules_date_only
from harness.planfile import frontmatter_auto_merge_false, frontmatter_auto_merge_value

REPO_ROOT = Path(__file__).resolve().parents[3]
PR_ARMABLE = REPO_ROOT / "bin" / "lib" / "pr-armable.sh"

REFRESH_BRANCH = "docs-stale-refresh-20261015"
REVIEW_BRANCH = "docs-content-review-20990101"
QUALIFYING_FILES = [
    "ibl5/docs/decisions/0086-x.md",
    "ibl5/docs/guide.md",
    "ibl5/classes/Foo/README.md",
    "ibl5/classes/A/B/README.md",
    "README.md",
]

# (name, head_ref, files, md_state, verdict, expected)
CASES = [
    ("qualifying", REFRESH_BRANCH, QUALIFYING_FILES, "TWO-WAY", "READY", []),
    ("branch-feature", "feature-x", QUALIFYING_FILES, "TWO-WAY", "READY",
     ["docs-refresh:branch:feature-x"]),
    ("branch-empty", "", QUALIFYING_FILES, "TWO-WAY", "READY",
     ["docs-refresh:branch:<empty>"]),
    ("paths-empty", REFRESH_BRANCH, [], "TWO-WAY", "READY",
     ["docs-refresh:paths:empty"]),
    ("paths-claude-rules-no-diff", REFRESH_BRANCH, ["ibl5/docs/a.md", ".claude/rules/x.md"],
     "TWO-WAY", "READY", ["docs-refresh:paths:.claude/rules/x.md"]),  # no diff supplied: a rules path fails closed
    ("paths-claude-skill", REFRESH_BRANCH, [".claude/skills/post-plan/SKILL.md"],
     "TWO-WAY", "READY", ["docs-refresh:paths:.claude/skills/post-plan/SKILL.md"]),
    ("paths-bin", REFRESH_BRANCH, ["bin/docfix-run"], "TWO-WAY", "READY",
     ["docs-refresh:paths:bin/docfix-run"]),
    ("paths-workflow", REFRESH_BRANCH, [".github/workflows/doc-freshness-audit.yml"],
     "TWO-WAY", "READY", ["docs-refresh:paths:.github/workflows/doc-freshness-audit.yml"]),
    ("paths-sql-under-docs", REFRESH_BRANCH, ["ibl5/docs/schema/current-schema.sql"],
     "TWO-WAY", "READY", ["docs-refresh:paths:ibl5/docs/schema/current-schema.sql"]),
    ("paths-tests", REFRESH_BRANCH, ["ibl5/tests/Foo/BarTest.php"], "TWO-WAY", "READY",
     ["docs-refresh:paths:ibl5/tests/Foo/BarTest.php"]),
    ("paths-tools-readme", REFRESH_BRANCH, ["tools/postplan-harness/README.md"],
     "TWO-WAY", "READY", ["docs-refresh:paths:tools/postplan-harness/README.md"]),
    ("paths-nested-readme-not-class", REFRESH_BRANCH, ["ibl5/modules/x/README.md"],
     "TWO-WAY", "READY", ["docs-refresh:paths:ibl5/modules/x/README.md"]),
    ("paths-first-bad-wins", REFRESH_BRANCH, ["bin/x.md", ".claude/y.md"], "TWO-WAY",
     "READY", ["docs-refresh:paths:bin/x.md"]),
    ("merge-danger-one-way", REFRESH_BRANCH, QUALIFYING_FILES, "ONE-WAY", "READY",
     ["docs-refresh:merge-danger:ONE-WAY"]),
    ("merge-danger-missing", REFRESH_BRANCH, QUALIFYING_FILES, "MISSING", "READY",
     ["docs-refresh:merge-danger:MISSING"]),
    ("merge-danger-malformed", REFRESH_BRANCH, QUALIFYING_FILES, "MALFORMED", "READY",
     ["docs-refresh:merge-danger:MALFORMED"]),
    ("merge-danger-empty", REFRESH_BRANCH, QUALIFYING_FILES, "", "READY",
     ["docs-refresh:merge-danger:MISSING"]),
    ("verdict-ready-with-notes", REFRESH_BRANCH, QUALIFYING_FILES, "TWO-WAY",
     "READY WITH NOTES", ["docs-refresh:verdict:READY WITH NOTES"]),
    ("verdict-not-ready", REFRESH_BRANCH, QUALIFYING_FILES, "TWO-WAY", "NOT READY",
     ["docs-refresh:verdict:NOT READY"]),
    ("verdict-empty", REFRESH_BRANCH, QUALIFYING_FILES, "TWO-WAY", "",
     ["docs-refresh:verdict:<none>"]),
    ("verdict-padded-ready", REFRESH_BRANCH, QUALIFYING_FILES, "TWO-WAY", "  READY \n", []),
    ("all-fail", "feature-x", [], "ONE-WAY", "READY WITH NOTES",
     ["docs-refresh:branch:feature-x",
      "docs-refresh:paths:empty",
      "docs-refresh:merge-danger:ONE-WAY",
      "docs-refresh:verdict:READY WITH NOTES"]),
]

CASE_IDS = [c[0] for c in CASES]


def _shell_date_only(path, diff_file):
    """True when the shell helper bin/docfix-split calls accepts `path` in `diff_file`."""
    proc = subprocess.run(
        ["bash", "-c", 'source "$1"; pr_docs_refresh_rules_date_only "$2" "$3"', "_",
         str(PR_ARMABLE), path, str(diff_file)], capture_output=True, text=True)
    assert proc.returncode in (0, 1) and not proc.stderr, proc.stderr
    return proc.returncode == 0


def _section(diff, path):
    """`path`'s section of a unified diff, or None."""
    for part in ("\n" + diff).split("\ndiff --git ")[1:]:
        if part.startswith(f"a/{path} b/{path}\n"):
            return "diff --git " + part.removesuffix("\n")
    return None


def _shell(head_ref, files, md_state, verdict, diff_file=None):
    if shutil.which("jq") is None:
        raise RuntimeError("jq is required: pr_docs_refresh_hold is dead without it")
    args = [head_ref, json.dumps([{"filename": p, "status": "modified"} for p in files]), md_state, verdict]
    if diff_file is not None:
        args.append(str(diff_file))
    proc = subprocess.run(
        ["bash", "-c", 'source "$1"; shift; pr_docs_refresh_hold "$@"', "_", str(PR_ARMABLE),
         *args],
        capture_output=True, text=True, check=True,
    )
    return proc.stdout.splitlines()


@pytest.mark.parametrize("name,head,files,md,verdict,expected", CASES, ids=CASE_IDS)
def test_docs_refresh_shell_each_clause(name, head, files, md, verdict, expected):
    assert _shell(head, files, md, verdict) == expected


# --- Rules files: a date-only `last_verified:` bump passes ----------------------------------

def _rules_diff(path, body, header=None):
    """One unified-diff section for `path`. body=None omits the hunk entirely."""
    if header is None:
        header = ["index 1111111..2222222 100644", f"--- a/{path}", f"+++ b/{path}"]
    lines = [f"diff --git a/{path} b/{path}", *header]
    if body is not None:
        lines.append("@@ -1,6 +1,6 @@")
        lines.extend(body)
    return "\n".join(lines) + "\n"


RULES_X = ".claude/rules/x.md"
DOCS_FILE = "ibl5/docs/decisions/0038-smoke-inconclusive-state.md"
BUMP_BODY = [" ---", " description: X.", "-last_verified: 2026-09-16",
             "+last_verified: 2026-11-15", " ---", " ", " # X"]
DOCS_SECTION = _rules_diff(DOCS_FILE, [" ---", "-description: Old.", "+description: New."])


def _hold(path):
    return [f"docs-refresh:paths:{path}"]


# (id, files, diff text or None, expected holds)
RULES_CASES = [
    ("rules_date_bump", [RULES_X, DOCS_FILE], _rules_diff(RULES_X, BUMP_BODY) + DOCS_SECTION, []),
    ("rules_engine_date_bump", ["engine/.claude/rules/y.md"],
     _rules_diff("engine/.claude/rules/y.md", BUMP_BODY), []),
    ("rules_text_change", [RULES_X],
     _rules_diff(RULES_X, [" ---", "-description: Alpha.", "+description: Beta.",
                           " last_verified: 2026-11-15", " ---", " ", " # X"]),
     _hold(RULES_X)),
    ("rules_date_backward", [RULES_X],
     _rules_diff(RULES_X, [" ---", " description: X.", "-last_verified: 2026-11-15",
                           "+last_verified: 2026-09-16", " ---", " ", " # X"]),
     _hold(RULES_X)),
    ("rules_date_same", [RULES_X],
     _rules_diff(RULES_X, [" ---", " description: X.", "-last_verified: 2026-11-15",
                           "+last_verified: 2026-11-15", " ---", " ", " # X"]),
     _hold(RULES_X)),
    ("rules_date_plus_extra_line", [RULES_X],
     _rules_diff(RULES_X, [" ---", " description: X.", "-last_verified: 2026-09-16",
                           "+last_verified: 2026-11-15", "+owner: someone", " ---", " ", " # X"]),
     _hold(RULES_X)),
    ("rules_date_outside_frontmatter", [RULES_X],
     _rules_diff(RULES_X, [" ---", " description: X.", " ---", "-last_verified: 2026-09-16",
                           "+last_verified: 2026-11-15", " "]),
     _hold(RULES_X)),
    ("rules_date_trailing_comment", [RULES_X],
     _rules_diff(RULES_X, [" ---", " description: X.", "-last_verified: 2026-09-16",
                           "+last_verified: 2026-11-15 # bumped", " ---", " ", " # X"]),
     _hold(RULES_X)),
    ("rules_mode_change", [RULES_X],
     _rules_diff(RULES_X, BUMP_BODY,
                 header=["old mode 100644", "new mode 100755", "index 1111111..2222222",
                         f"--- a/{RULES_X}", f"+++ b/{RULES_X}"]),
     _hold(RULES_X)),
    ("rules_binary", [RULES_X],
     _rules_diff(RULES_X, None,
                 header=["index 1111111..2222222 100644",
                         f"Binary files a/{RULES_X} and b/{RULES_X} differ"]),
     _hold(RULES_X)),
    ("rules_second_hunk", [RULES_X],
     _rules_diff(RULES_X, BUMP_BODY + ["@@ -40,3 +40,3 @@", " a", " b", " c"]),
     _hold(RULES_X)),
    ("rules_section_missing", [RULES_X, DOCS_FILE], DOCS_SECTION, _hold(RULES_X)),
    ("rules_non_md", [".claude/rules/x.txt"], _rules_diff(".claude/rules/x.txt", BUMP_BODY),
     _hold(".claude/rules/x.txt")),
]

RULES_CASE_IDS = [c[0] for c in RULES_CASES]


@pytest.mark.parametrize("name,files,diff,expected", RULES_CASES, ids=RULES_CASE_IDS)
def test_rules_case_shell_parity(name, files, diff, expected, tmp_path):
    """files[0] is the rules file: the shell and the Python helper give the same answer."""
    diff_file = tmp_path / "pr.diff"
    diff_file.write_text(diff)
    assert _shell_date_only(files[0], diff_file) is (expected == [])
    assert docs_refresh_rules_date_only(files[0], _section(diff, files[0])) is (expected == [])


@pytest.mark.parametrize("name,files,diff,expected", RULES_CASES, ids=RULES_CASE_IDS)
def test_rules_case_shell_hold(name, files, diff, expected, tmp_path):
    diff_file = tmp_path / "pr.diff"
    diff_file.write_text(diff)
    assert _shell(REFRESH_BRANCH, files, "TWO-WAY", "READY", diff_file=diff_file) == expected


def test_shell_unreadable_diff_file_holds(tmp_path):
    empty = tmp_path / "empty.diff"
    empty.write_text("")
    for diff_file in (tmp_path / "absent.diff", empty, ""):
        assert not _shell_date_only(RULES_X, diff_file)


def test_shell_hold_unreadable_diff_file(tmp_path):
    empty = tmp_path / "empty.diff"
    empty.write_text("")
    for diff_file in (tmp_path / "absent.diff", empty, None):
        assert _shell(REFRESH_BRANCH, [RULES_X], "TWO-WAY", "READY",
                      diff_file=diff_file) == _hold(RULES_X)


# --- PR 3991 replay: five rules files with date-only bumps, three docs files ---------------

PR3991 = Path(__file__).parent / "fixtures" / "docs_refresh" / "pr3991.diff"
PR3991_RULES = [
    ".claude/rules/adr-append-only.md",
    ".claude/rules/htmx-history-cache.md",
    ".claude/rules/migrations.md",
    ".claude/rules/refactor-flag.md",
    "engine/.claude/rules/engine-context.md",
]


def _pr3991_files(text):
    out = []
    for ln in text.split("\n"):
        if ln.startswith("diff --git a/"):
            out.append(ln.split(" b/", 1)[1])
    return out


def test_pr3991_fixture_shell():
    text = PR3991.read_text()
    assert set(PR3991_RULES) <= set(_pr3991_files(text))
    for path in PR3991_RULES:
        assert _shell_date_only(path, PR3991), path
        assert docs_refresh_rules_date_only(path, _section(text, path)), path


def test_pr3991_fixture_shell_hold():
    files = _pr3991_files(PR3991.read_text())
    assert _shell(REFRESH_BRANCH, files, "TWO-WAY", "READY", diff_file=PR3991) == []


def test_review_branch_with_allowlisted_paths_holds_on_branch_clause():
    """bin/docfix-split's review pile: only allowlisted paths, held by the branch clause alone."""
    assert _shell(REVIEW_BRANCH, ["ibl5/docs/x.md"], "TWO-WAY", "READY") == [
        f"docs-refresh:branch:{REVIEW_BRANCH}"]


# --- `auto_merge:` frontmatter reader ------------------------------------------------------

def test_frontmatter_auto_merge_value_absent_false_true_token():
    assert frontmatter_auto_merge_value("# no frontmatter\n") is None
    assert frontmatter_auto_merge_value("") is None
    assert frontmatter_auto_merge_value("---\ntitle: x\n---\nbody\n") is None
    assert frontmatter_auto_merge_value("---\nauto_merge: false\n---\n") == "false"
    assert frontmatter_auto_merge_value("---\nauto_merge: true\n---\n") == "true"
    assert frontmatter_auto_merge_value(
        "---\nauto_merge: docs-only-ready\n---\n") == "docs-only-ready"
    assert frontmatter_auto_merge_value("---\nauto_merge:   docs-only-ready  \n---\n") \
        == "docs-only-ready"
    # never lowercased: `False` is an unknown value
    assert frontmatter_auto_merge_value("---\nauto_merge: False\n---\n") == "False"
    # a body line after the closing fence cannot self-select
    assert frontmatter_auto_merge_value("---\ntitle: x\n---\nauto_merge: false\n") is None
    assert frontmatter_auto_merge_value("# h\n---\nauto_merge: false\n---\n") is None
    assert frontmatter_auto_merge_false("---\nauto_merge: false\n---\n") is True
    assert frontmatter_auto_merge_false("---\nauto_merge: true\n---\n") is False
    assert frontmatter_auto_merge_false("---\nauto_merge: False\n---\n") is False
    assert frontmatter_auto_merge_false("---\nauto_merge: docs-only-ready\n---\n") is False
    assert frontmatter_auto_merge_false("no frontmatter") is False
