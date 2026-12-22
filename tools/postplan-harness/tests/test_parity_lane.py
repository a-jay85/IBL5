"""The JSB parity lane (ADR-0292): the path fence in harness/parity_lane.py and the lift
rule in harness/armable.py."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness import armable, gate_backtest
from harness import parity_lane as pl
from harness.trace_pinned import CAPTURE_DIR, GOLDEN_FILES, INERT_DOC_SECTIONS, MAX_CAPTURE_BYTES
from tests.test_parity_lane_replay import PR_4229_FILES

PORT = "jsb-port-pl-0028"
CAPTURE = "jsb-capture-pl-0009-sites"
CAPTURE_FILE = f"{CAPTURE_DIR}/pl-0009.jsonl"


def _write(root, rel, size=10):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return rel


# ---- row 3 ----

def test_port_and_capture_paths_in_lane(tmp_path):
    assert pl.verdict(tmp_path, PORT, PR_4229_FILES) == "ok"
    _write(tmp_path, CAPTURE_FILE)
    assert pl.verdict(tmp_path, CAPTURE, [CAPTURE_FILE]) == "ok"
    assert armable.parity_lane_lifts(SimpleNamespace(branch=PORT, parity_lane="ok")) is True


# ---- row 8 ----

def test_empty_or_error_diff_gets_no_lane(tmp_path):
    assert pl.arm_input_value(tmp_path, PORT, lambda: []) == "empty-range"

    def boom():
        raise subprocess.CalledProcessError(128, ["git", "diff"])

    assert pl.arm_input_value(tmp_path, PORT, boom) == "error: CalledProcessError"
    assert pl.arm_input_value(tmp_path, PORT, lambda: None) == "empty-range"


# ---- row 9 ----

@pytest.mark.parametrize("path", [
    "engine/internal/sim/../../bin/x.go",
    "/engine/internal/sim/a.go",
    "engine/internal/sim//a.go",
    "engine\\internal\\sim\\a.go",
])
def test_bad_path_shape_gets_no_lane(tmp_path, path):
    assert pl.verdict(tmp_path, PORT, [path]).startswith("bad-path:")


# ---- row 10 ----

@pytest.mark.parametrize("path", [
    f"{CAPTURE_DIR}/sub/pl-0001.jsonl",
    f"{CAPTURE_DIR}/README.md",
    f"{CAPTURE_DIR}/.jsonl",
    "engine/testdata/jsb-captures-old/pl-0001.jsonl",
])
def test_nested_capture_near_miss_gets_no_lane(tmp_path, path):
    _write(tmp_path, path)
    assert pl.verdict(tmp_path, CAPTURE, [path]) == f"outside-lane: {path}"


@pytest.mark.parametrize("path", [
    "engine/internal/simx/a.go",
    "engine/internal/jsbtrace/load.go",
    "engine/trace-evidence/jsb-port-other.json",
    "engine/internal/sim/testdata/other.json",
    "engine/internal/sim/golden_test.go",
    "engine/internal/sim/testdata/helper.go",
    "engine/internal/sim/sub/x.go",
    CAPTURE_FILE,
])
def test_port_near_miss_gets_no_lane(tmp_path, path):
    _write(tmp_path, path)
    assert pl.verdict(tmp_path, PORT, [path]) == f"outside-lane: {path}"


# ---- row 11 ----

def test_capture_size_cap_and_missing_file(tmp_path):
    big = _write(tmp_path, f"{CAPTURE_DIR}/big.jsonl", MAX_CAPTURE_BYTES + 1)
    assert pl.verdict(tmp_path, CAPTURE, [big]) == f"outside-lane: {big}"
    empty = _write(tmp_path, f"{CAPTURE_DIR}/empty.jsonl", 0)
    assert pl.verdict(tmp_path, CAPTURE, [empty]) == f"outside-lane: {empty}"
    gone = f"{CAPTURE_DIR}/gone.jsonl"
    assert pl.arm_input_value(tmp_path, CAPTURE, lambda: [gone]) == "error: FileNotFoundError"


# ---- row 12 ----

LANE_CODE = (
    "tools/postplan-harness/harness/parity_lane.py",
    "tools/postplan-harness/harness/trace_pinned.py",
    "tools/postplan-harness/harness/armable.py",
    "tools/postplan-harness/runner.py",
    "tools/postplan-harness/tests/test_parity_lane.py",
    "bin/post-plan-now",
    ".github/workflows/human-signoff.yml",
)


@pytest.mark.parametrize("branch", ["jsb-port-pl-0001", "jsb-capture-pl-0001"])
@pytest.mark.parametrize("path", LANE_CODE)
def test_lane_code_outside_allowlist(tmp_path, branch, path):
    _write(tmp_path, path)
    assert pl.arm_input_value(tmp_path, branch, lambda: [path]) != "ok"


def test_lane_code_outside_allowlist_constants():
    for entry in (*GOLDEN_FILES, CAPTURE_DIR, pl.SIM_GO_DIR, *INERT_DOC_SECTIONS):
        assert entry.startswith("engine/")
    assert "tools/postplan-harness/harness/parity_lane.py" in gate_backtest._ARMING_PATHS


# ---- Phase 3: the lane inside arming ----

import ast  # noqa: E402
import dataclasses  # noqa: E402

from harness import hold_text  # noqa: E402
from harness.armable import ConditionResult, evaluate  # noqa: E402
from tests.test_parity_lane_replay import PR_4252_FILES, _blocked, inputs_4229, inputs_4252  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
PORT_4229 = "jsb-port-pl-0028"
CAPTURE_4252 = "jsb-capture-pl-0009-sites"

OUT_OF_FENCE = (
    "bin/jsb-parity-watch",
    ".github/workflows/human-signoff.yml",
    ".claude/rules/agent-tiering.md",
    "tools/postplan-harness/harness/armable.py",
    "ibl5/docs/decisions/0266-trace-pinned-golden-clearance.md",
)


def _by_number(decision):
    return {c.number: c for c in decision.conditions}


@pytest.mark.parametrize("extra", OUT_OF_FENCE)
def test_out_of_fence_path_keeps_todays_holds(extra):
    files = PR_4229_FILES + [extra]
    v = pl.verdict(REPO_ROOT, PORT_4229, files)
    assert v != "ok"
    lane = _blocked(evaluate(inputs_4229(files=files, parity_lane=v)))
    today = _blocked(evaluate(inputs_4229(files=files, parity_lane="unchecked")))
    assert lane == today
    assert 5 in lane
    files = PR_4252_FILES + [extra]
    v = pl.verdict(REPO_ROOT, CAPTURE_4252, files)
    assert v != "ok"
    assert 5 in _blocked(evaluate(inputs_4252(files=files, parity_lane=v)))


def test_non_parity_branch_gets_no_lane():
    branch = "engine-foul-rates"
    v = pl.verdict(REPO_ROOT, branch, PR_4229_FILES)
    assert v == "not-parity-branch"
    assert 5 in _blocked(evaluate(inputs_4229(branch=branch, parity_lane=v)))


def test_lane_keeps_red_ci_hold():
    blocked = _blocked(evaluate(inputs_4229(parity_lane="ok", failed_checks=["Engine"])))
    assert 15 in blocked


def _call_name(node):
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        base = f.value.id if isinstance(f.value, ast.Name) else ""
        return f"{base}.{f.attr}"
    return ""


def test_runner_builds_parity_lane_on_both_paths():
    tree = ast.parse((REPO_ROOT / "tools/postplan-harness/runner.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    arm = [c for c in calls if _call_name(c) == "ArmInputs"]
    rearm = [c for c in calls if _call_name(c) == "dataclasses.replace"
             and c.args and isinstance(c.args[0], ast.Name) and c.args[0].id == "inputs"]
    assert arm and rearm
    for group in (arm, rearm):
        assert any("parity_lane" in {k.arg for k in c.keywords} for c in group)


def test_capture_hold_text_names_lane():
    cond = ConditionResult(5, "golden-snapshot-headless", True, "JSB capture changed in headless mode")
    assert "outside the JSB parity lane" in hold_text.plain_hold(cond)
    both = ConditionResult(5, "golden-snapshot-headless", True,
                           "golden snapshot and JSB capture changed in headless mode")
    assert "outside the JSB parity lane" in hold_text.plain_hold(both)


def test_dataclass_default_fails_closed():
    field = {f.name: f for f in dataclasses.fields(armable.ArmInputs)}["parity_lane"]
    assert field.default == "unchecked"


def test_plan_blind_lane_capture_lifts_condition_5():
    assert _blocked(evaluate(inputs_4252(parity_lane="ok"))) == set()
