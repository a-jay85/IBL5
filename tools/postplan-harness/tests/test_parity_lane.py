"""The JSB parity lane (ADR-0292): the path fence in harness/parity_lane.py and the lift
rule in harness/armable.py."""
import os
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


def _commit_all(root):
    _sh(root, "init", "-q")
    _sh(root, "add", "-A")
    _sh(root, "commit", "-q", "--allow-empty", "-m", "c")


NON_REGULAR_SHAPES = ("symlink", "folder", "gitlink", "gitlink-no-dir")


def _commit_non_regular(root, rel, shape):
    """Commit `rel` as a non-regular HEAD entry of the given shape."""
    _write(root, "keep.txt")
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if shape == "symlink":
        os.symlink("keep.txt", path)
    elif shape == "folder":
        path.mkdir()
        (path / "inner.txt").write_text("x\n")
    _sh(root, "init", "-q")
    _sh(root, "add", "-A")
    if shape.startswith("gitlink"):
        _sh(root, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},{rel}")
    _sh(root, "commit", "-q", "-m", "c")
    if shape == "gitlink":
        path.mkdir()


# ---- row 3 ----

def test_port_and_capture_paths_in_lane(tmp_path):
    _write(tmp_path, CAPTURE_FILE)
    _commit_all(tmp_path)
    assert pl.verdict(tmp_path, PORT, PR_4229_FILES) == "ok"
    assert pl.verdict(tmp_path, CAPTURE, [CAPTURE_FILE]) == "ok"
    for t in ((), ("trace-pinned",), ("golden-snapshot",), ("golden-new",)):
        assert armable.parity_lane_lifts(
            SimpleNamespace(branch=PORT, parity_lane="ok", plan_hold_triggers=t)) is True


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
    empty = _write(tmp_path, f"{CAPTURE_DIR}/empty.jsonl", 0)
    _commit_all(tmp_path)
    assert pl.verdict(tmp_path, CAPTURE, [big]) == f"outside-lane: {big}"
    assert pl.verdict(tmp_path, CAPTURE, [empty]) == f"outside-lane: {empty}"
    gone = f"{CAPTURE_DIR}/gone.jsonl"
    assert pl.arm_input_value(tmp_path, CAPTURE, lambda: [gone]) == f"outside-lane: {gone}"


@pytest.mark.parametrize("shape", NON_REGULAR_SHAPES)
def test_non_regular_capture_gets_no_lane(tmp_path, shape):
    rel = f"{CAPTURE_DIR}/odd.jsonl"
    _commit_non_regular(tmp_path, rel, shape)
    assert pl.verdict(tmp_path, CAPTURE, [rel]) == f"outside-lane: {rel}"


@pytest.mark.parametrize("shape", NON_REGULAR_SHAPES)
def test_non_regular_port_go_gets_no_lane(tmp_path, shape):
    rel = "engine/internal/sim/odd.go"
    _commit_non_regular(tmp_path, rel, shape)
    assert pl.verdict(tmp_path, PORT, [rel]) == f"outside-lane: {rel}"


def test_port_deletion_stays_in_lane(tmp_path):
    _write(tmp_path, "keep.txt")
    _commit_all(tmp_path)
    assert pl.verdict(tmp_path, PORT, ["engine/internal/sim/gone.go"]) == "ok"


def test_executable_port_file_stays_in_lane(tmp_path):
    rel = _write(tmp_path, "engine/internal/sim/run.go")
    _commit_all(tmp_path)
    _sh(tmp_path, "update-index", "--chmod=+x", rel)
    _sh(tmp_path, "commit", "-q", "-m", "x")
    assert pl.head_entries(tmp_path, [rel])[rel][0] == "100755"
    assert pl.verdict(tmp_path, PORT, [rel]) == "ok"


def test_capture_name_with_space_parses_from_tree(tmp_path):
    rel = _write(tmp_path, f"{CAPTURE_DIR}/a b.jsonl")
    _commit_all(tmp_path)
    assert pl.verdict(tmp_path, CAPTURE, [rel]) == "ok"


def test_fence_fails_closed_outside_a_git_repo(tmp_path, monkeypatch):
    monkeypatch.delenv("GIT_DIR", raising=False)
    assert pl.arm_input_value(tmp_path, PORT, lambda: ["engine/internal/sim/a.go"]) \
        == "error: CalledProcessError"


def test_fence_git_call_is_bounded(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw)
        raise subprocess.TimeoutExpired(argv, kw.get("timeout"))

    monkeypatch.setattr(pl.subprocess, "run", fake_run)
    assert pl.arm_input_value("/nowhere", PORT, lambda: ["engine/internal/sim/a.go"]) \
        == "error: TimeoutExpired"
    assert seen["timeout"] == pl.GIT_TIMEOUT_S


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
    _commit_all(tmp_path)
    assert pl.arm_input_value(tmp_path, branch, lambda: [path]) != "ok"


def test_lane_code_outside_allowlist_constants():
    for entry in (*GOLDEN_FILES, CAPTURE_DIR, pl.SIM_GO_DIR, *INERT_DOC_SECTIONS):
        assert entry.startswith("engine/")
    assert "tools/postplan-harness/harness/parity_lane.py" in gate_backtest._ARMING_PATHS


# ---- Phase 3: the lane inside arming ----

import ast  # noqa: E402
import dataclasses  # noqa: E402

from harness import hold_text  # noqa: E402
from harness.armable import (PARITY_FALLBACK_REASON, ConditionResult, evaluate,  # noqa: E402
                             second_review_candidates)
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
    assert {5, 7} <= lane
    files = PR_4252_FILES + [extra]
    v = pl.verdict(REPO_ROOT, CAPTURE_4252, files)
    assert v != "ok"
    assert {5, 7} <= _blocked(evaluate(inputs_4252(files=files, parity_lane=v)))


def test_non_parity_branch_gets_no_lane():
    branch = "engine-foul-rates"
    v = pl.verdict(REPO_ROOT, branch, PR_4229_FILES)
    assert v == "not-parity-branch"
    assert {5, 7} <= _blocked(evaluate(inputs_4229(branch=branch, parity_lane=v)))


def test_lane_keeps_red_ci_hold():
    blocked = _blocked(evaluate(inputs_4229(parity_lane="ok", failed_checks=["Engine"])))
    assert 15 in blocked


def test_lane_keeps_fidelity_hold():
    assert 12 in _blocked(evaluate(inputs_4229(parity_lane="ok")))


def test_parity_branch_off_lane_held_by_condition_7():
    files = [f for f in PR_4229_FILES if f not in GOLDEN_FILES] + ["engine/cmd/sim/main.go"]
    v = pl.verdict(REPO_ROOT, PORT_4229, files)
    assert v == "outside-lane: engine/cmd/sim/main.go"
    port = inputs_4229(files=files, plan_auto_merge_false=False,
                       plan_auto_merge_value="true", plan_hold_triggers=(), parity_lane=v)
    files = PR_4252_FILES + ["bin/jsb-parity-watch"]
    v = pl.verdict(REPO_ROOT, CAPTURE_4252, files)
    capture = inputs_4252(files=files, parity_lane=v)
    for inp in (port, capture):
        decision = evaluate(inp)
        c7 = _by_number(decision)[7]
        assert c7.blocked
        assert c7.reason.startswith(PARITY_FALLBACK_REASON)
        assert 7 not in second_review_candidates(inp, decision.conditions)


def test_owner_held_token_keeps_condition_7():
    inp = inputs_4229(parity_lane="ok", plan_hold_triggers=("trace-pinned", "unresolved-fork"))
    assert 7 in _blocked(evaluate(inp))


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


# ---- empty hold_trigger set under auto_merge: false keeps condition (7) ----

from harness.planfile import frontmatter_hold_triggers  # noqa: E402

_EMPTY_TOKEN_PLANS = {
    "no-hold-trigger-key": "---\nauto_merge: false\n---\n# plan\n",
    "unparseable-line": "---\nauto_merge: false\nhold_triggers: one-way\nhold_trigger:\n---\n",
    "yaml-block-list": "---\nauto_merge: false\nhold_trigger:\n  - unresolved-fork\n---\n",
}


@pytest.mark.parametrize("shape", sorted(_EMPTY_TOKEN_PLANS))
def test_lane_empty_token_set_keeps_condition_7(shape):
    tokens = frontmatter_hold_triggers(_EMPTY_TOKEN_PLANS[shape])
    assert tokens == ()
    inp = inputs_4229(parity_lane="ok", plan_hold_triggers=tokens, fidelity_verdict="READY")
    decision = evaluate(inp)
    c7 = _by_number(decision)[7]
    assert c7.blocked
    assert c7.reason.startswith("plan declares auto_merge: false")
    assert 7 not in second_review_candidates(inp, decision.conditions)


@pytest.mark.parametrize("tokens", [("trace-pinned",), ("golden-snapshot", "golden-new"),
                                    ("golden-new",)])
def test_lane_non_empty_subset_lifts_condition_7(tokens):
    inp = inputs_4229(parity_lane="ok", plan_hold_triggers=tokens, fidelity_verdict="READY")
    assert not _by_number(evaluate(inp))[7].blocked


def test_plan_blind_lane_capture_still_lifts_condition_7():
    assert 7 not in _blocked(evaluate(inputs_4252(parity_lane="ok")))


def test_fallback_hold_text_plain_bullet():
    assert hold_text.PARITY_FALLBACK_PREFIX == PARITY_FALLBACK_REASON
    off = ConditionResult(7, "plan-auto-merge-hold", True,
                          f"{PARITY_FALLBACK_REASON}: outside-lane: bin/jsb-parity-watch")
    text = hold_text.plain_hold(off)
    assert "bin/jsb-parity-watch" in text and "outside the JSB parity lane" in text
    assert "not one the harness knows" not in text
    err = ConditionResult(7, "plan-auto-merge-hold", True, f"{PARITY_FALLBACK_REASON}: unchecked")
    text = hold_text.plain_hold(err)
    assert "could not be checked against the JSB parity lane (unchecked)" in text
    assert "not one the harness knows" not in text


# ---- owner OK clears the off-lane fallback hold, through the real resolver ----

def _sh(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def _approved_repo(tmp_path):
    """A worktree on a parity branch; returns it and the fingerprint of HEAD vs origin/master."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    repo = tmp_path / "w"
    repo.mkdir()
    _sh(repo, "init", "-q")
    _sh(repo, "checkout", "-q", "-b", "master")
    (repo / "f.txt").write_text("base\n")
    _sh(repo, "add", "-A")
    _sh(repo, "commit", "-q", "-m", "base")
    _sh(repo, "remote", "add", "origin", str(origin))
    _sh(repo, "push", "-q", "origin", "master")
    _sh(repo, "fetch", "-q", "origin")
    _sh(repo, "checkout", "-q", "-b", "jsb-port-pl-0001")
    (repo / "f.txt").write_text("port\n")
    _sh(repo, "commit", "-q", "-am", "port")
    fp = subprocess.run(
        ["bash", "-c", 'source "$1" && hs_diff_fingerprint "$2" "$3"', "_",
         str(armable.HS_CLASSIFIER), "origin/master", "HEAD"],
        cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    return repo, fp


class _ApprovedGh:
    def __init__(self, fp):
        self.fp = fp

    def pr_base_ref(self):
        return "master"

    def pr_comments_json(self, pr):
        return [{"created_at": "2026-11-01T00:00:00Z",
                 "user": {"login": "github-actions[bot]", "type": "Bot"},
                 "body": f"<!-- hs-approved-diff: {self.fp} -->\nRecorded."}]


class _NoFetchGit:
    def fetch_base(self, base):
        pass


@pytest.mark.parametrize("auto_merge", [None, "true"])
def test_owner_ok_clears_off_lane_fallback_via_resolver(tmp_path, auto_merge):
    repo, fp = _approved_repo(tmp_path)
    labels = ["human-approved"]
    # runner.py passes plan_false=False whenever auto_merge is absent or "true".
    state = armable.resolve_owner_approval(_ApprovedGh(fp), _NoFetchGit(), 1, labels, repo,
                                           plan_false=False, branch="jsb-port-pl-0001")
    assert state == "match"
    files = [f for f in PR_4229_FILES if f not in GOLDEN_FILES] + ["engine/cmd/sim/main.go"]
    inp = inputs_4229(files=files, branch="jsb-port-pl-0001", plan_auto_merge_false=False,
                      plan_auto_merge_value=auto_merge, plan_hold_triggers=(),
                      parity_lane="outside-lane: engine/cmd/sim/main.go",
                      pr_labels=labels, owner_approval=state)
    assert not _by_number(evaluate(inp))[7].blocked
    # The same PR whose record does not match the diff keeps the hold.
    held = armable.resolve_owner_approval(_ApprovedGh("0" * len(fp)), _NoFetchGit(), 1, labels,
                                          repo, plan_false=False, branch="jsb-port-pl-0001")
    assert held != "match"
    assert _by_number(evaluate(dataclasses.replace(inp, owner_approval=held)))[7].blocked


import types  # noqa: E402

import runner  # noqa: E402


def test_parity_fallback_carry_clears_condition_7(tmp_path, monkeypatch):
    files = [f for f in PR_4229_FILES if f not in GOLDEN_FILES] + ["engine/cmd/sim/main.go"]
    v = pl.verdict(REPO_ROOT, PORT_4229, files)
    assert v.startswith("outside-lane:")
    inp = inputs_4229(files=files, plan_auto_merge_false=False, plan_auto_merge_value="true",
                      plan_hold_triggers=(), parity_lane=v, owner_approval="unchecked")
    decision = evaluate(inp)
    c7 = _by_number(decision)[7]
    assert c7.blocked and c7.reason.startswith(PARITY_FALLBACK_REASON)
    monkeypatch.setattr(runner, "_try_owner_approval_carry", lambda pr, wt, log: "carried")
    monkeypatch.setattr(
        runner, "resolve_owner_approval",
        lambda gh, git, pr, labels, cwd, plan_false, branch=None:
            "match" if "human-approved" in labels else "unchecked")
    monkeypatch.setattr(runner, "_record_hold_repeat", lambda *a: None)
    monkeypatch.setattr(runner.second_review, "review_pass", lambda new, *a, **k: new)
    gh = types.SimpleNamespace(pr_labels=lambda: ["human-approved"])
    git = types.SimpleNamespace(branch=lambda: PORT_4229, head_tree=None, diff_vs_base=None)
    llm = types.SimpleNamespace(call=lambda *a, **k: {"holds": []})
    res = types.SimpleNamespace(arm=None, hold_repeat=None)
    plan = types.SimpleNamespace(auto_merge_false=False, auto_merge_value=None)
    posts = []
    new_inputs, new_decision = runner._rearm_after_carry(
        gh, git, llm, lambda m: None, res, inp, decision, worktree=str(tmp_path), pr=7,
        plan=plan, slug="demo", state_dir=tmp_path, post_sticky=lambda *a: posts.append(a),
        ci_line="ci")
    assert new_inputs.owner_approval == "match"
    assert not any(c.number == 7 for c in new_decision.holds)
    assert len(posts) == 1


def test_resolver_leaves_unapproved_parity_branch_unchecked():
    """No label on a parity branch keeps 'unchecked', so the nit round and the carry
    path see the same value they saw before the lane."""
    class Raising:
        def __getattr__(self, name):
            raise AssertionError(f"{name} must not be called")
    assert armable.resolve_owner_approval(Raising(), Raising(), 1, [], ".",
                                          plan_false=False, branch="jsb-port-pl-0001") == "unchecked"
    assert armable.resolve_owner_approval(Raising(), Raising(), 1, ["human-approved"], ".",
                                          plan_false=False, branch="engine-foul") == "unchecked"


def test_fallback_token_detail_names_token():
    assert hold_text.PARITY_TOKEN_PREFIX == armable.PARITY_TOKEN_DETAIL
    inp = inputs_4229(branch="jsb-port-x", parity_lane="ok", plan_auto_merge_false=False,
                      plan_auto_merge_value=None, plan_hold_triggers=("gate-weakening",))
    c7 = _by_number(evaluate(inp))[7]
    assert c7.blocked
    assert not c7.reason.endswith(": ok")
    assert "gate-weakening" in c7.reason
    text = hold_text.plain_hold(c7)
    assert "(ok)" not in text and "gate-weakening" in text
    assert "not one the harness knows" not in text
