"""ci-fix skips a red that phase 2 pinned on a gate file the PR itself changes
(backlog#2010), and the survivor comment quotes each no-fix attempt's reply."""
from __future__ import annotations

from harness import cifix

# The #4202 run: three red names, one phase-2 record, one gate file in the diff.
GATE = "bin/check-replay-spec-registry-additions"
GATE_HARNESS = "bin/test-check-replay-spec-registry-additions"
RECORDED = "test-check-replay-spec-registry-additions"
NAMES_4202 = ["All checks settled", "Meta checks", "Plan checks"]
PLAN_ROW = ("| 5 | gate harness passes | CLI-executable | post-impl | "
            "`bin/test-check-replay-spec-registry-additions` |")
PLAN_TEXT = f"## Verification Matrix\n\n{PLAN_ROW}\n"


# ---------------------------------------------------------------------------
# cifix helpers: mapping, plan-row evidence, attribution
# ---------------------------------------------------------------------------

def test_gate_for_recorded_maps_test_check_to_sibling_gate():
    assert cifix.gate_for_recorded(RECORDED, [GATE, GATE_HARNESS]) == GATE


def test_gate_for_recorded_picks_exact_then_longest_gate():
    gates = ["bin/check-" + s for s in ("prose", "prose-since")]
    assert cifix.gate_for_recorded("check-prose-since", gates) == gates[1]
    assert cifix.gate_for_recorded("check-prose-since-x", gates) == gates[1]
    assert cifix.gate_for_recorded("check-prose", gates) == gates[0]


def test_gate_for_recorded_rejects_near_miss_names():
    gates = ["bin/check-" + "prose"]
    for name in ("check-prosey", "test-check-prose-since", "unknown", ""):
        assert cifix.gate_for_recorded(name, gates) is None, name
    assert cifix.gate_for_recorded("check-prose", ["ibl5/classes/X.php"]) is None


def test_plan_runs_gate_matches_cli_row():
    assert cifix.plan_runs_gate(PLAN_TEXT, [GATE]) is True


def test_plan_runs_gate_ignores_near_miss_rows():
    fenced = f"```\n{PLAN_ROW}\n```\n"
    phpunit = PLAN_ROW.replace("CLI-executable", "PHPUnit") + "\n"
    longer = PLAN_ROW.replace(RECORDED, "check-replay-spec-registry-additions-v2") + "\n"
    for plan_text in (fenced, phpunit, longer):
        assert cifix.plan_runs_gate(plan_text, [GATE]) is False, plan_text


def test_attribution_fires_on_4202_names():
    for names in (NAMES_4202, ["Meta checks"]):
        assert cifix.own_gate_attribution(names, [RECORDED], [GATE], PLAN_TEXT) == [GATE]


def test_attribution_fails_open_on_other_red_or_no_meta():
    assert cifix.own_gate_attribution(NAMES_4202 + ["PHPUnit"], [RECORDED], [GATE],
                                      PLAN_TEXT) == []
    assert cifix.own_gate_attribution(["Plan checks"], [RECORDED], [GATE], PLAN_TEXT) == []


def test_attribution_fails_open_on_empty_unknown_or_unmapped_record():
    records = ([], [None], ["unknown"], [RECORDED, "check-other"])
    for recorded in records:
        for names in (NAMES_4202, ["Meta checks"]):
            got = cifix.own_gate_attribution(names, recorded, [GATE], PLAN_TEXT)
            assert got == [], (recorded, names)


def test_attribution_plan_checks_needs_matrix_row():
    assert cifix.own_gate_attribution(NAMES_4202, [RECORDED], [GATE],
                                      "## Verification Matrix\n\nno rows\n") == []
