import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from harness.llm_calls import (
    PR_COPY_DIFF_CAP,
    pr_copy_prompt,
    retrospective_prompt,
)
from harness.state import Classification, HarnessError, PlanInfo

_REAL_REGISTRY_ROW = (
    "| 2026-08-14 | #1880 | class: gate escape path conditioned on a git-range query "
    "silently blocks when the range is empty (first-branch-commit), with no null fallback "
    "| routed to: Rung 3 - new forced-trigger row in .claude/review-shared/_plan-verification.md "
    "(section: Forced integration-verification trigger): any plan adding or modifying an escape "
    "path in a CI check gate that calls a git-range helper must test the empty-range "
    "(no-prior-commits-on-branch) scenario | prior: -- |"
)


def _cls(retro_row: str = "") -> Classification:
    c = Classification()
    c.retro_registry_row = retro_row
    return c


def test_pr_copy_prompt_with_retro_row_contains_required_elements():
    prompt = pr_copy_prompt("some-slug", _cls(_REAL_REGISTRY_ROW), PlanInfo(), "")
    assert _REAL_REGISTRY_ROW in prompt
    assert "## Why this PR exists" in prompt


def test_pr_copy_prompt_requests_commit_subject():
    """The model is only told to emit commit_subject by this template.

    validate_pr_copy requires the field, so reverting the template line would make every
    live run raise HarnessError("schema", ...) with nothing in the suite noticing.
    """
    prompt = pr_copy_prompt("some-slug", _cls(), PlanInfo(), "")
    assert "commit_subject" in prompt
    assert "must NOT be" in prompt      # the two-artifacts instruction, not just the key


def test_pr_copy_prompt_without_retro_row_omits_retro_block():
    prompt = pr_copy_prompt("some-slug", _cls(""), PlanInfo(), "")
    assert _REAL_REGISTRY_ROW not in prompt
    assert "## Why this PR exists" not in prompt


def test_pr_copy_prompt_contains_manual_testing_prohibition():
    prompt = pr_copy_prompt("some-slug", _cls(""), PlanInfo(), "")
    assert '## Manual Testing' in prompt
    assert "corrupts the arming gate" in prompt


def test_pr_copy_prompt_states_no_gm_visible_files_forbids_feat():
    c = _cls()
    c.has_gm_visible = False
    c.count_total = 3
    prompt = pr_copy_prompt("some-slug", c, PlanInfo(), "")
    assert "GM-VISIBLE FILES: none" in prompt
    assert "MUST NOT be feat" in prompt
    assert "HAS_GM_VISIBLE=False" in prompt
    assert "Would a league GM notice a new ability" in prompt


def test_pr_copy_prompt_states_gm_visible_files_and_keeps_feat_available():
    c = _cls()
    c.has_gm_visible = True
    prompt = pr_copy_prompt("some-slug", c, PlanInfo(), "")
    assert "GM-VISIBLE FILES: yes" in prompt
    assert "MUST NOT be feat" not in prompt
    assert "HAS_GM_VISIBLE=True" in prompt


def test_pr_copy_prompt_forbids_counts_absent_from_packet():
    prompt = pr_copy_prompt("some-slug", _cls(), PlanInfo(), "")
    assert "COUNTS: state no exact count" in prompt
    assert "Describe the change in words instead" in prompt


def test_pr_copy_prompt_forbids_hand_tallied_edit_counts():
    prompt = pr_copy_prompt("some-slug", _cls(), PlanInfo(), "")
    assert "EDIT COUNTS: never state how many existing assertions" in prompt
    assert "even when the DIFF shows them" in prompt
    assert "Name the items instead" in prompt
    assert "subject of the change (a threshold value, a row count the plan asks for) is allowed" in prompt


def test_pr_copy_prompt_limits_claims_to_the_diff():
    prompt = pr_copy_prompt("some-slug", _cls(), PlanInfo(), "")
    assert "CLAIMS: every summary_md bullet claims only what the DIFF above shows" in prompt
    assert "do not claim it" in prompt


def test_pr_copy_prompt_notes_truncation_when_diff_exceeds_cap():
    c = _cls()
    c.filtered_diff = "x" * (PR_COPY_DIFF_CAP + 1)
    prompt = pr_copy_prompt("some-slug", c, PlanInfo(), "")
    assert "DIFF TRUNCATED" in prompt
    assert "State no count that spans the full diff" in prompt
    assert prompt.count("x" * PR_COPY_DIFF_CAP) == 1          # the slice is still applied
    assert ("x" * (PR_COPY_DIFF_CAP + 1)) not in prompt


def test_pr_copy_prompt_omits_truncation_note_at_or_below_cap():
    c = _cls()
    c.filtered_diff = "x" * PR_COPY_DIFF_CAP                  # exactly at the cap: shown whole
    prompt = pr_copy_prompt("some-slug", c, PlanInfo(), "")
    assert "DIFF TRUNCATED" not in prompt
    assert ("x" * PR_COPY_DIFF_CAP) in prompt
    short = pr_copy_prompt("some-slug", _cls(), PlanInfo(), "")
    assert "DIFF TRUNCATED" not in short


def test_retrospective_prompt_carries_fidelity_outcome():
    fidelity = {"verdict_1": "NOT READY", "verdict_2": "READY", "remediation_sha": "abc"}
    prompt = retrospective_prompt("my-slug", "shipped-armed", None, 0, None, fidelity)
    assert "fidelity=NOT READY->READY remediated=True" in prompt

    prompt_none = retrospective_prompt("my-slug", "shipped-armed", None, 0, None, None)
    assert "fidelity=none" in prompt_none


def test_pr_copy_prompt_lists_unplanned_paths():
    prompt = pr_copy_prompt("s", _cls(), PlanInfo(), "", unplanned_paths=["ibl5/rogue.php"])
    assert "## Unplanned change reasons" in prompt
    assert "- `ibl5/rogue.php`" in prompt


def test_pr_copy_prompt_omits_reasons_block_without_paths():
    for paths in (None, []):
        prompt = pr_copy_prompt("s", _cls(), PlanInfo(), "", unplanned_paths=paths)
        assert "UNPLANNED PATHS" not in prompt


def test_pr_copy_prompt_caps_unplanned_paths():
    paths = [f"ibl5/p{i:02d}.php" for i in range(61)]
    prompt = pr_copy_prompt("s", _cls(), PlanInfo(), "", unplanned_paths=paths)
    assert "ibl5/p59.php" in prompt
    assert "ibl5/p60.php" not in prompt


def test_pr_copy_prompt_tells_writer_the_truncation_note_is_private():
    c = _cls()
    c.filtered_diff = "x" * (PR_COPY_DIFF_CAP + 1)
    prompt = pr_copy_prompt("some-slug", c, PlanInfo(), "")
    assert "never mention the truncation" in prompt
