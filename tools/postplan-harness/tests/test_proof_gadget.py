"""bin/pr-burndown-gadget refuses a merging option on a PR whose card `tested:` state is not pass, exempt or wording."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
GADGET = ROOT / "bin" / "pr-burndown-gadget"
SKILL = ROOT / ".claude" / "skills" / "pr-burndown" / "SKILL.md"
GATE_LINE = "bin/outcome-verdict state --pr <N> --head <head sha> --gate || exit 0"

SHA = "a9c6f71"
CI_GREEN = "pass=40 fail=0 pending=0 real-failures: none | owner-gates: none"
CI_SIGNOFF = "pass=33 fail=1 pending=0 real-failures: none | owner-gates: human-signoff (fail)"
TESTED_PASS = "pass | level: live | by: x | data: none | pressed: 0 | changed: none | limits: none"


@pytest.fixture(scope="module")
def gadget():
    loader = importlib.machinery.SourceFileLoader("pr_burndown_gadget", str(GADGET))
    spec = importlib.util.spec_from_loader("pr_burndown_gadget", loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    loader.exec_module(module)
    yield module
    sys.modules.pop(spec.name, None)


def card(ci: str = CI_GREEN, tested: str | None = None) -> dict:
    out = {"head": f"{SHA} mss=CLEAN", "ci": ci, "visual": "none"}
    if tested is not None:
        out["tested"] = tested
    return out


def entry(*merges: bool, recommend: int = 1) -> dict:
    return {"options": [{"merges": m} for m in merges], "recommend": {"option": recommend}}


def refuses(gadget, e: dict, c: dict, capsys) -> str | None:
    try:
        gadget.check_entry_against_card(e, c, "prs[number=1]")
    except SystemExit as exc:
        assert exc.code == 2
        return capsys.readouterr().err
    return None


def test_gadget_refuses_merge_pick_without_proof(gadget, capsys):
    err = refuses(gadget, entry(True), card(), capsys)
    assert err is not None and "not tested yet (missing)" in err


def test_gadget_refuses_ui_signoff_only_without_proof(gadget, capsys):
    err = refuses(gadget, entry(True), card(ci=CI_SIGNOFF, tested="stale | level: live"), capsys)
    assert err is not None and "not tested yet (stale)" in err


def test_gadget_refuses_any_merging_option_without_proof(gadget, capsys):
    # The merging option is not the recommended one; it still shows on the card.
    err = refuses(gadget, entry(False, True, recommend=1), card(tested="broken | level: live"), capsys)
    assert err is not None and "not tested yet (broken)" in err


def test_gadget_allows_merge_with_current_pass(gadget, capsys):
    for state in ("pass", "exempt", "wording"):
        assert refuses(gadget, entry(True), card(tested=f"{state} | level: live"), capsys) is None
    assert refuses(gadget, entry(True), card(tested=TESTED_PASS), capsys) is None
    # A card with no merging option never needs proof.
    assert refuses(gadget, entry(False), card(), capsys) is None


def test_skill_merge_line_runs_proof_gate():
    lines = SKILL.read_text().split("\n")
    merges = [i for i, line in enumerate(lines) if line.startswith("gh pr merge")]
    assert merges, "SKILL.md has no gh pr merge command line"
    for i in merges:
        assert lines[i - 1] == GATE_LINE
