import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adapters.ghad import LiveGh
from harness.body_edits import CI_OWNED_BLOCKS, carry_ci_blocks
from test_ghad_live import _sent, shim  # noqa: F401  (shim is a pytest fixture)

NEW = "<!-- vr-new-screens:begin -->\n### New · standings\n<!-- vr-new-screens:end -->"
MANUAL = "<!-- vr-manual-shots:begin -->\n## Screenshots for the Manual Testing rows\n<!-- vr-manual-shots:end -->"
BODY = "## Summary\n\nHuman text.\n\n## Manual Testing\n\n- [ ] **Row 1** look. vr: label=a\n\n## Notes\n\nTail.\n"


def test_constant_names_both_blocks():
    assert CI_OWNED_BLOCKS == ("vr-new-screens", "vr-manual-shots")


def test_reinserts_live_new_screens_block_at_offset_zero():
    live = NEW + "\n\n" + BODY
    assert carry_ci_blocks(BODY, live) == NEW + "\n\n" + BODY


def test_reinserts_live_manual_block_before_next_h2():
    live = BODY.replace("## Notes", MANUAL + "\n\n## Notes")
    out = carry_ci_blocks(BODY, live)
    assert out == live
    assert out.index(MANUAL) > out.index("## Manual Testing")
    assert out.index(MANUAL) < out.index("## Notes")


def test_manual_block_goes_in_the_real_section_not_a_fenced_example():
    body = "```markdown\n## Manual Testing\n\n## Example\n```\n\n" + BODY
    out = carry_ci_blocks(body, body + "\n" + MANUAL + "\n")
    assert out == body.replace("## Notes", MANUAL + "\n\n## Notes")


def test_reinserts_live_manual_block_at_end_without_later_h2():
    body = "## Summary\n\nx\n\n## Manual Testing\n\n- [ ] **Row 1** look. vr: label=a\n"
    out = carry_ci_blocks(body, body + "\n" + MANUAL + "\n")
    assert out.rstrip().endswith("<!-- vr-manual-shots:end -->")
    assert out.count("vr-manual-shots:begin") == 1


def test_reinserts_live_manual_block_at_end_without_manual_section():
    body = "## Summary\n\nx\n"
    out = carry_ci_blocks(body, body + "\n" + MANUAL + "\n")
    assert out == body.rstrip() + "\n\n" + MANUAL + "\n"


def test_reinserts_live_block_missing_from_outgoing():
    live = NEW + "\n\n" + BODY.replace("## Notes", MANUAL + "\n\n## Notes")
    out = carry_ci_blocks(BODY, live)
    assert out.startswith(NEW + "\n\n## Summary")
    assert MANUAL in out
    assert out.index(MANUAL) < out.index("## Notes")


def test_replaces_stale_outgoing_copy_with_live_copy():
    stale = NEW.replace("standings", "old")
    out = carry_ci_blocks(stale + "\n\n" + BODY, NEW + "\n\n" + BODY)
    assert out == NEW + "\n\n" + BODY
    assert "old" not in out


def test_strips_block_live_no_longer_has():
    out = carry_ci_blocks(NEW + "\n\n" + BODY, BODY)
    assert out == BODY
    both = carry_ci_blocks(BODY.replace("## Notes", MANUAL + "\n\n## Notes"), BODY)
    assert both == BODY


def test_no_blocks_anywhere_is_a_noop():
    assert carry_ci_blocks(BODY, BODY) == BODY


def test_human_edits_outside_the_blocks_survive():
    outgoing = "## Summary\n\nRewritten.\n"
    out = carry_ci_blocks(outgoing, NEW + "\n\n" + BODY)
    assert out == NEW + "\n\n" + outgoing


@pytest.mark.parametrize("bad", [
    "<!-- vr-new-screens:begin -->\nno end\n",
    "<!-- vr-manual-shots:end -->\n<!-- vr-manual-shots:begin -->\n",
    NEW + "\n" + NEW,
])
def test_unbalanced_marker_returns_outgoing_unchanged(bad):
    assert carry_ci_blocks(BODY, bad + "\n" + MANUAL) == BODY
    assert carry_ci_blocks(bad + "\n" + BODY, NEW) == bad + "\n" + BODY


def test_pr_edit_body_carries_live_block(shim, tmp_path, monkeypatch):  # noqa: F811
    gh = LiveGh(str(tmp_path / "out"), str(tmp_path), "my-branch")
    live = BODY.replace("## Notes", MANUAL + "\n\n## Notes")
    monkeypatch.setattr(gh, "pr_body_fresh", lambda: live)
    gh.pr_edit_body(123, BODY)
    assert len(_sent(shim, "pr edit", live)) == 1


def test_pr_edit_body_live_read_failure_writes_outgoing(shim, tmp_path, monkeypatch):  # noqa: F811
    gh = LiveGh(str(tmp_path / "out"), str(tmp_path), "my-branch")

    def boom():
        raise RuntimeError("gh down")

    monkeypatch.setattr(gh, "pr_body_fresh", boom)
    gh.pr_edit_body(123, BODY)
    assert len(_sent(shim, "pr edit", BODY)) == 1
