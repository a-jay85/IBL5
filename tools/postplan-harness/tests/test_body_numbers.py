import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.body_numbers import BodyNumberFacts, body_number_facts, correct_body_numbers
from harness.classify import FILES_CHANGED_BEGIN, FILES_CHANGED_END

_NAME_STATUS = """\
A\tibl5/migrations/047_add_x.sql
A\tibl5/docs/decisions/ADR-0131-foo.md
M\ttools/postplan-harness/runner.py
"""

_NUMSTAT = """\
0\t0\tibl5/migrations/047_add_x.sql
5\t2\tibl5/docs/decisions/ADR-0131-foo.md
120\t30\ttools/postplan-harness/runner.py
"""

# Fixture gives: files_changed=3, lines_added=125, lines_deleted=32,
#                migration_numbers=("047",), adr_numbers=("0131",)


def test_wrong_file_count_is_corrected():
    body = "2 files changed"
    result = correct_body_numbers(body, _NAME_STATUS, _NUMSTAT)
    assert "3 files changed" in result
    assert "2 files changed" not in result


def test_wrong_line_delta_is_corrected():
    body = "10 lines added, 5 lines deleted"
    result = correct_body_numbers(body, _NAME_STATUS, _NUMSTAT)
    assert "125 lines added" in result
    assert "32 lines deleted" in result
    assert "10 lines added" not in result
    assert "5 lines deleted" not in result


def test_wrong_migration_number_is_corrected():
    body = "migration #999 was added"
    result = correct_body_numbers(body, _NAME_STATUS, _NUMSTAT)
    assert "migration #047" in result
    assert "migration #999" not in result


def test_wrong_adr_number_is_corrected():
    body = "See ADR-9999 for details"
    result = correct_body_numbers(body, _NAME_STATUS, _NUMSTAT)
    assert "ADR-0131" in result
    assert "ADR-9999" not in result


def test_two_added_migrations_leave_the_cited_number_alone():
    name_status_two_migrations = """\
A\tibl5/migrations/047_add_x.sql
A\tibl5/migrations/048_add_y.sql
M\ttools/postplan-harness/runner.py
"""
    numstat_two = """\
0\t0\tibl5/migrations/047_add_x.sql
0\t0\tibl5/migrations/048_add_y.sql
120\t30\ttools/postplan-harness/runner.py
"""
    body = "migration #999 was added"
    result = correct_body_numbers(body, name_status_two_migrations, numstat_two)
    assert result == body


def test_body_already_agreeing_is_returned_byte_identical():
    body = "3 files changed and 125 lines added"
    result = correct_body_numbers(body, _NAME_STATUS, _NUMSTAT)
    assert result == body


def test_files_changed_block_numbers_are_never_rewritten():
    inner = "2 files changed"
    body = f"{FILES_CHANGED_BEGIN}{inner}{FILES_CHANGED_END}"
    result = correct_body_numbers(body, _NAME_STATUS, _NUMSTAT)
    assert inner in result
    assert FILES_CHANGED_BEGIN in result
    assert FILES_CHANGED_END in result


def test_manual_testing_section_numbers_are_never_rewritten():
    body = "## Manual Testing\n2 files changed\nSome steps here\n"
    result = correct_body_numbers(body, _NAME_STATUS, _NUMSTAT)
    assert "2 files changed" in result
    assert "3 files changed" not in result


def test_real_manual_testing_section_is_protected_after_a_fenced_example():
    body = ("```markdown\n## Manual Testing\n\n## Example\n```\n\n"
            "## Manual Testing\n2 files changed\n\n## Summary\n2 files changed\n")
    result = correct_body_numbers(body, _NAME_STATUS, _NUMSTAT)
    assert "## Manual Testing\n2 files changed\n" in result
    assert "## Summary\n3 files changed\n" in result


def test_body_number_facts_extracts_all_fields():
    facts = body_number_facts(_NAME_STATUS, _NUMSTAT)
    assert isinstance(facts, BodyNumberFacts)
    assert facts.files_changed == 3
    assert facts.lines_added == 125
    assert facts.lines_deleted == 32
    assert facts.migration_numbers == ("047",)
    assert facts.adr_numbers == ("0131",)


def test_merge_digest_block_is_protected():
    from harness.body_numbers import _protected_spans
    from harness.classify import MERGE_DIGEST_BEGIN, MERGE_DIGEST_END
    body = (f"{MERGE_DIGEST_BEGIN}\n## Merge digest\n\n**What changed:** 3 files\n"
            f"{MERGE_DIGEST_END}\n\n## Summary\n3 files\n")
    spans = _protected_spans(body)
    assert (0, body.index(MERGE_DIGEST_END) + len(MERGE_DIGEST_END)) in spans


def test_adr_in_files_changed_block_does_not_suppress_prose_correction():
    block = f"{FILES_CHANGED_BEGIN}ibl5/docs/decisions/ADR-0042-other.md{FILES_CHANGED_END}"
    body = f"See ADR-9999 for details\n{block}\n"
    result = correct_body_numbers(body, _NAME_STATUS, _NUMSTAT)
    assert "See ADR-0131 for details" in result
    assert "ADR-0042-other.md" in result


@pytest.mark.parametrize("body", [
    "The 20 files add valuation math, its tests and a codebase-map entry",
    "20 new files",
    "the 3 test files",
    "Phase 2 touches 4 files.",
])
def test_subset_file_phrasings_are_never_rewritten(body):
    assert correct_body_numbers(body, _NAME_STATUS, _NUMSTAT) == body


@pytest.mark.parametrize("body, expected", [
    ("2 files in this PR.", "3 files in this PR."),
    ("- 2 files in this PR", "- 3 files in this PR"),
    ("Scope (2 files in this PR)", "Scope (3 files in this PR)"),
    ("2 FILES IN THIS PR.", "3 FILES IN THIS PR."),
])
def test_file_total_opening_a_line_is_corrected(body, expected):
    assert correct_body_numbers(body, _NAME_STATUS, _NUMSTAT) == expected


def test_file_total_in_the_diff_is_corrected():
    assert correct_body_numbers("2 files in the diff", _NAME_STATUS, _NUMSTAT) == "3 files in the diff"


def test_this_pr_touches_total_is_corrected():
    result = correct_body_numbers("This PR touches 2 files.", _NAME_STATUS, _NUMSTAT)
    assert result == "This PR touches 3 files."


def test_file_total_with_several_numbers_rewrites_only_the_total():
    result = correct_body_numbers("2 files in this PR, 1 in tests.", _NAME_STATUS, _NUMSTAT)
    assert result == "3 files in this PR, 1 in tests."


@pytest.mark.parametrize("body", [
    "5 files in this PR are tests",
    "2 files in the diff are migrations",
])
def test_file_count_followed_by_more_clause_is_not_rewritten(body):
    assert correct_body_numbers(body, _NAME_STATUS, _NUMSTAT) == body


@pytest.mark.parametrize("body", [
    "The tests cover 2 files in this PR.",
    "Phase 2 edits 5 files in the diff.",
])
def test_file_count_mid_sentence_is_not_rewritten(body):
    assert correct_body_numbers(body, _NAME_STATUS, _NUMSTAT) == body


def test_this_pr_subject_with_more_clause_is_not_rewritten():
    body = "This PR touches 2 files under classes/."
    assert correct_body_numbers(body, _NAME_STATUS, _NUMSTAT) == body
