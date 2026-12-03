"""Tests for the plan-fidelity reviewer eval."""
from __future__ import annotations

from harness import fidelity


def test_characterize_fidelity_verdict_io(tmp_path):
    assert (fidelity.verdict_path("fidelity-eval-x-1")
            == "/tmp/post-plan-fidelity-verdict-fidelity-eval-x-1.md")
    for i, word in enumerate(("READY WITH NOTES", "NOT READY", "READY")):
        p = tmp_path / f"v{i}.md"
        p.write_text(f"## FINDINGS\n\nbody\n\n{word}\n")
        assert fidelity.parse_verdict(str(p)) == word
    cut = tmp_path / "cut.md"
    cut.write_text("NOT READY\n\n## DIGEST\n\nREADY\n")
    assert fidelity.parse_verdict(str(cut)) == "NOT READY"
    empty = tmp_path / "empty.md"
    empty.write_text("")
    assert fidelity.parse_verdict(str(empty)) is None
