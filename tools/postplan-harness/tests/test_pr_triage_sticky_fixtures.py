"""bin/fixtures/pr-triage stickies must equal what compose_sticky writes today.

bin/test-pr-triage reads these files to test how bin/lib/held-prs.sh names a slim
review hold. A layout change in compose_sticky fails this test, so the shell tests
never pass on a sticky shape post-plan no longer writes. To regenerate after an
intended layout change, run this file with PR_TRIAGE_FIXTURE_WRITE=1.
"""
import os
from pathlib import Path

import pytest

from harness import fidelity

FIXTURES = Path(__file__).resolve().parents[3] / "bin" / "fixtures" / "pr-triage"
TREE = "4ca6ce6aad337ea6a5597d5d40fbbe965b916753"

CASES = {
    "sticky-slim-important.txt": {
        "verdict": "NOT READY",
        "important": [
            "`bin/lib/held-prs.sh:114` hp_sticky_held_reasons reads only the Auto-merge "
            "held block; a slim hold prints no reason.",
            "`bin/pr-triage:929` a failed comments read prints nothing in --held.",
        ],
        "nits": ["`bin/pr-triage:12` header comment is stale."],
        "degraded": "",
    },
    "sticky-slim-degraded.txt": {
        "verdict": "NOT READY", "important": [], "nits": [],
        "degraded": "missing or duplicated VERDICT line",
    },
}


def _render(slim: dict) -> str:
    return fidelity.compose_sticky(
        "", "", {"verdict_1": "READY", "reviewed_tree": TREE}, None, [], "", "NOT READY",
        diff_id="f35b1850d15c21a7fc98e92d338d824a1a9554bf",
        posted_at="2026-12-07 16:57:39 PST", slim=slim)


@pytest.mark.parametrize("name", sorted(CASES))
def test_pr_triage_fixture_matches_compose_sticky(name):
    body = _render(CASES[name])
    path = FIXTURES / name
    if os.environ.get("PR_TRIAGE_FIXTURE_WRITE") == "1":
        path.write_text(body)
    assert path.read_text() == body
