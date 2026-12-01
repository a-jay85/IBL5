"""Replay JSB parity PRs 4229 and 4252 against arming, before and after the parity lane.

PR #4229 (jsb-port-pl-0028) held on (5), (7) and (12) NOT READY. PR #4252
(jsb-capture-pl-0009-sites) held on (5) alone. Each file list is pasted from
`gh pr view N --json files` on 2026-11-29. The input template is the engine-golden-3908
corpus record, with its file list and branch replaced."""
import copy
import json

from harness import arming_replay
from harness import trace_pinned as tp
from harness.arming_replay_driver import decode
from harness.armable import ArmInputs, evaluate
from harness.state import Classification, Finding

SIM = "engine/internal/sim/"

PR_4229_FILES = [
    "engine/internal/sim/drawsites.go",
    "engine/internal/sim/gameloop.go",
    "engine/internal/sim/sim_test.go",
    "engine/internal/sim/testdata/golden.json",
    "engine/internal/sim/testdata/golden_seeds.sha256",
    "engine/internal/sim/tracepinned_pl0028_test.go",
    "engine/trace-evidence/jsb-port-pl-0028.json",
]

PR_4252_FILES = [
    "engine/testdata/jsb-captures/pl-0009.jsonl",
]

PR_4227_FILES = [
    "engine/internal/sim/drawsites.go",
    "engine/internal/sim/possession.go",
    "engine/internal/sim/possession_lategame_test.go",
    "engine/internal/sim/tracepinned_pl0005_test.go",
    "engine/trace-evidence/jsb-port-pl-0005.json",
]

PR_4240_FILES = [
    "engine/internal/sim/ballhandler.go",
    "engine/internal/sim/ballhandler_jsb_test.go",
    "engine/internal/sim/drawsites.go",
    "engine/internal/sim/tracepinned_pl0010_test.go",
    "engine/trace-evidence/jsb-port-pl-0010.json",
]

PR_4285_FILES = [
    "bin/test-fleet-status",
    "engine/docs/jsb-trace-capture.md",
]

PR_4300_FILES = [
    "engine/docs/jsb-trace-capture.md",
    "engine/internal/sim/testdata/golden.json",
    "engine/internal/sim/testdata/golden_seeds.sha256",
    "engine/trace-evidence/jsb-port-pl-0009-opening-draws.json",
    "engine/internal/sim/drawsites.go",
    "engine/internal/sim/foulrate_test.go",
    "engine/internal/sim/foulsite_test.go",
    "engine/internal/sim/freeze_test.go",
    "engine/internal/sim/gameloop.go",
    "engine/internal/sim/possession.go",
    "engine/internal/sim/possession_pace_pin_test.go",
    "engine/internal/sim/state.go",
    "engine/internal/sim/steal_transition_test.go",
    "engine/internal/sim/tempo_coupling_test.go",
    "engine/internal/sim/tracepinned_pl0009_opening_test.go",
    "engine/internal/sim/transition.go",
    "engine/internal/sim/transition_opening_test.go",
    "engine/internal/sim/transition_test.go",
]

TEMPLATE_ID = "engine-golden-3908"


def _corpus():
    return json.loads(arming_replay.CORPUS_PATH.read_text(encoding="utf-8"))


def _template():
    return next(r for r in _corpus() if r["id"] == TEMPLATE_ID)


def _decode(record) -> ArmInputs:
    return decode(record, ArmInputs, Classification, Finding)


def _blocked(decision):
    return {c.number for c in decision.conditions if c.blocked}


def build_inputs(files, branch, **over) -> ArmInputs:
    record = copy.deepcopy(_template())
    raw = record["inputs"]
    raw["classification"]["files"] = list(files)
    raw["classification"]["golden_changed"] = any(f in tp.GOLDEN_FILES for f in files)
    raw["classification"]["jsb_capture_changed"] = any(f.startswith(tp.CAPTURE_DIR + "/") for f in files)
    raw["branch"] = branch
    raw["headless"] = True
    raw["failed_checks"] = []
    for key, value in over.items():
        if key in ("plan_hold_triggers",) and value is not None:
            value = list(value)
        raw[key] = value
    return _decode(record)


def inputs_4229(files=PR_4229_FILES, branch="jsb-port-pl-0028", **over) -> ArmInputs:
    kw = dict(plan_auto_merge_false=True, plan_auto_merge_value="false",
              plan_hold_triggers=("trace-pinned",),
              trace_pinned_evidence="replay-unavailable:row-unparsed",
              fidelity_verdict="NOT READY", fidelity_gate_edit_only=False)
    kw.update(over)
    return build_inputs(files, branch, **kw)


def inputs_4252(files=PR_4252_FILES, branch="jsb-capture-pl-0009-sites", **over) -> ArmInputs:
    kw = dict(plan_auto_merge_false=False, plan_auto_merge_value=None,
              plan_hold_triggers=(), trace_pinned_evidence="not-applicable",
              fidelity_verdict="READY WITH NOTES")
    kw.update(over)
    return build_inputs(files, branch, **kw)


def test_recorded_inputs_reproduce_recorded_holds():
    assert _blocked(evaluate(inputs_4229())) == {5, 7, 12}
    # parity_lane unset: plan-blind parity branch takes the (7) fallback hold (ADR-0292)
    assert _blocked(evaluate(inputs_4252())) == {5, 7}


# ---- Phase 4: replay on the lane (rows 17 and 18) ----

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

from harness import parity_lane  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_lane_replay_4229_lifts_5_and_7_keeps_12():
    v = parity_lane.verdict(REPO_ROOT, "jsb-port-pl-0028", PR_4229_FILES)
    assert v == "ok"
    assert _blocked(evaluate(inputs_4229(parity_lane=v))) == {12}


def test_lane_replay_4252_arms():
    v = parity_lane.verdict(REPO_ROOT, "jsb-capture-pl-0009-sites", PR_4252_FILES)
    assert v == "ok"
    decision = evaluate(inputs_4252(parity_lane=v))
    assert _blocked(decision) == set()
    c5 = next(c for c in decision.conditions if c.number == 5)
    assert "parity lane" in (c5.warning or "")


@pytest.mark.parametrize("branch,files", [
    ("jsb-port-pl-0005", PR_4227_FILES),
    ("jsb-port-pl-0028", PR_4229_FILES),
    ("jsb-port-pl-0010", PR_4240_FILES),
    ("jsb-port-pl-0009-opening-draws", PR_4300_FILES),
])
def test_merged_port_prs_pin_allowlist(branch, files):
    assert parity_lane.verdict(REPO_ROOT, branch, files) == "ok"


def test_merged_port_prs_pin_allowlist_4285_out():
    assert (parity_lane.verdict(REPO_ROOT, "jsb-port-pl-0009-r4", PR_4285_FILES)
            == "outside-lane: bin/test-fleet-status")
