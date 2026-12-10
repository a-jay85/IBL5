"""The outcome run sits in the runner's re-callable Phase 6.7..6.5 unit (ADR-0336)."""
import ast
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import manual_testing, outcome_run

RUNNER = Path(__file__).resolve().parents[1] / "runner.py"
BEHAVIOR = ["ibl5/classes/Trade/TradeService.php"]


def _unit_source():
    src = RUNNER.read_text()
    start = src.index("        def _evaluate_arm(")
    end = src.index("\n        def ", start + 10)
    return src[start:end], src


def _patch(monkeypatch, calls, bring="UP"):
    monkeypatch.setattr(manual_testing, "resolve_slug", lambda wt: ("wt", ""))
    monkeypatch.setattr(manual_testing, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(manual_testing, "_load_script",
                        lambda *a, **k: Path("/tmp/fake-bringup.sh"))
    monkeypatch.setattr(manual_testing, "bring_up",
                        lambda *a: calls.append(("bring_up",)) or bring)
    monkeypatch.setattr(manual_testing, "stop_stack",
                        lambda slug, wt: calls.append(("stop",)) or "stopped")

    def fake_run(**kw):
        calls.append(("run", kw["head"], kw["stack_up"]))
        return outcome_run.OutcomeResult("Works", "", "saw it")
    monkeypatch.setattr(outcome_run, "run", fake_run)


def _step(tmp_path, head, files=BEHAVIOR):
    logs = []
    res = outcome_run.runner_step(llm=None, gh=None, pr=7, head=head, body="b", files=files,
                                  worktree=str(tmp_path), show_blob=lambda r: "",
                                  master_sha="m", state_dir=str(tmp_path / "state"),
                                  log=logs.append)
    return res, logs


def test_outcome_run_follows_manual_testing(tmp_path, monkeypatch):
    unit, _ = _unit_source()
    mt_at = unit.index("manual_testing.run(")
    oc_at = unit.index("_run_outcome()")
    arm_at = unit.index("ArmInputs(")
    assert mt_at < oc_at < arm_at
    assert "outcome_state=" in unit[arm_at:]
    calls = []
    _patch(monkeypatch, calls)
    res, logs = _step(tmp_path, "a" * 40)
    assert res.verdict == "Works"
    assert calls == [("bring_up",), ("run", "a" * 40, True), ("stop",)]
    state = json.loads((tmp_path / "state" / "wt.outcome.json").read_text())
    assert state == {"head": "a" * 40, "verdict": "Works", "reason": ""}


def test_stack_down_passes_stack_up_false(tmp_path, monkeypatch):
    calls = []
    _patch(monkeypatch, calls, bring="FAILED")
    _step(tmp_path, "a" * 40)
    assert ("run", "a" * 40, False) in calls and ("stop",) in calls


def test_docs_only_skips_the_run(tmp_path, monkeypatch):
    calls = []
    _patch(monkeypatch, calls)
    res, _ = _step(tmp_path, "a" * 40, files=["ibl5/docs/a.md"])
    assert res is None and calls == []


def test_every_push_reruns_outcome_before_the_next_arm():
    _, src = _unit_source()
    assert src.count("outcome_run.runner_step(") == 1
    fix_at = src.index("sha, outcome = _ci_fix_loop(git, gh, llm, log, res, worktree=worktree")
    rearm_at = src.index("decision = _rearm_after_ci_fix(")
    behind_at = src.index("sha, outcome = _resolve_behind(")
    final_at = src.index("slim_final = _slim_state(")
    assert "_run_outcome()" in src[fix_at:rearm_at]
    assert "_run_outcome()" in src[behind_at:final_at]


def test_second_head_overwrites_the_outcome_state(tmp_path, monkeypatch):
    calls = []
    _patch(monkeypatch, calls)
    _step(tmp_path, "a" * 40)
    _step(tmp_path, "b" * 40)
    heads = [c[1] for c in calls if c[0] == "run"]
    assert heads == ["a" * 40, "b" * 40]
    state = json.loads((tmp_path / "state" / "wt.outcome.json").read_text())
    assert state["head"] == "b" * 40


def test_runner_passes_plan_blind_to_outcome(tmp_path, monkeypatch):
    _, src = _unit_source()
    (call,) = [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call)
               and ast.unparse(n.func) == "outcome_run.runner_step"]
    passed = {k.arg: ast.unparse(k.value) for k in call.keywords}
    assert passed["plan_found"] == "plan.found"
    assert passed["branch"] == "res.slug"

    _patch(monkeypatch, [])
    seen = []

    def fake_run(**kw):
        seen.append((kw["plan_found"], kw["branch"]))
        return outcome_run.OutcomeResult("Could not check", "r")
    monkeypatch.setattr(outcome_run, "run", fake_run)
    for kw in ({"plan_found": False, "branch": "t3/some-branch"}, {}):
        outcome_run.runner_step(llm=None, gh=None, pr=7, head="a" * 40, body="b", files=BEHAVIOR,
                                worktree=str(tmp_path), show_blob=lambda r: "", master_sha="m",
                                state_dir=None, log=lambda m: None, **kw)
    assert seen == [(False, "t3/some-branch"), (True, None)]
