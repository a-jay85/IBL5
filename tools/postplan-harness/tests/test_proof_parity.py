"""Condition (22) tested-proof: the Python verdict and the shell predicate must agree.

Fixtures live in tests/fixtures/proof/states/*.json: comments, diff, and the expected
state. They are made by a generator, since each patch key must be the real one.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import proof_receipt
from harness.armable import ArmInputs, evaluate
from harness.outcome_verdict import classify_diff
from harness.state import Classification

HARNESS = Path(__file__).resolve().parents[1]
REPO = HARNESS.parents[1]
FIXTURES = sorted((HARNESS / "tests/fixtures/proof/states").glob("*.json"))
HEAD = "a" * 40
BODY_CLEARED = "## Summary\nx\n\n## Manual Testing\n\nNo manual testing needed — covered.\n"


def _inputs(**kw):
    base = dict(pr_body=BODY_CLEARED, pr_title="chore: x", pr_labels=[],
                classification=Classification(files=["ibl5/classes/Trade/TradeService.php"]),
                unresolved_conformance=[], exec_mutations_holding=(),
                exec_mutations_tree_suspect=False, plan_checks_holding=(),
                phase5_status="pass", plan_auto_merge_false=False, headless=True,
                dep_state_lookup=lambda n: "MERGED", review_terminal="READY",
                unresolved_findings=[], conflict_resolved=False, merge_danger_state="TWO-WAY")
    base.update(kw)
    return ArmInputs(**base)


def _cond22(**kw):
    return next(c for c in evaluate(_inputs(**kw)).conditions if c.number == 22)


def _py_state(fx):
    diff = fx["diff"]
    report = classify_diff(diff)
    key = proof_receipt.patch_key(diff, report)
    state, reason, _ = proof_receipt.read_state(fx["comments"], key, report, {})
    return state, reason


def test_fixture_set_is_complete():
    names = {p.stem for p in FIXTURES}
    assert names == {"pass", "stale", "missing", "garbled", "untrusted", "failed",
                     "could-not-run", "exempt", "wording"}


def test_condition_22_enforce_blocks(monkeypatch):
    monkeypatch.setattr(proof_receipt, "ENFORCE", True)
    c = _cond22(proof_state="missing", proof_reason="no proof comment")
    assert c.blocked is True
    assert c.reason == "not tested yet: no proof comment"
    assert _cond22(proof_state="").reason == "not tested yet: missing"
    ok = _cond22(proof_state="pass")
    assert ok.blocked is False and ok.reason == ""


def test_condition_22_report_only_logs():
    assert proof_receipt.ENFORCE is False
    c = _cond22(proof_state="stale", proof_reason="the code changed after the proof")
    assert c.blocked is False
    assert c.reason.endswith("(report-only)")
    assert _cond22(proof_state="pass").reason == ""


def _stub_root(tmp_path, comments, diff, fail=False):
    root = tmp_path / "root"
    (root / "bin").mkdir(parents=True)
    cf, df = tmp_path / "comments.json", tmp_path / "diff.patch"
    cf.write_text(json.dumps(comments))
    df.write_text(diff)
    real = REPO / "bin/outcome-verdict"
    body = ("#!/usr/bin/env bash\nexit 2\n" if fail else
            f'#!/usr/bin/env bash\nexec "{real}" "$@" --comments-file "{cf}" --diff-file "{df}"\n')
    stub = root / "bin/outcome-verdict"
    stub.write_text(body)
    stub.chmod(0o755)
    return root


def _shell_hold(root):
    """(held, stdout) from pr_proof_hold with enforce forced on."""
    env = {**os.environ, "IBL5_PROOF_ENFORCE": "1", "REPO_ROOT": str(root)}
    p = subprocess.run(
        ["bash", "-c", f'source "{REPO}/bin/lib/pr-armable.sh"; pr_proof_hold 1 {HEAD}'],
        capture_output=True, text=True, env=env, cwd=str(REPO), timeout=120)
    return p.returncode == 0, p.stdout.strip()


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_python_shell_verdicts_agree(path, tmp_path, monkeypatch):
    fx = json.loads(path.read_text())
    state, reason = _py_state(fx)
    assert state == fx["expected"]["state"]
    monkeypatch.setattr(proof_receipt, "ENFORCE", True)
    py_blocked = _cond22(proof_state=state, proof_reason=reason).blocked
    held, out = _shell_hold(_stub_root(tmp_path, fx["comments"], fx["diff"]))
    assert py_blocked == fx["expected"]["blocked_when_enforced"]
    assert held == py_blocked
    if held:
        assert out == f"Not tested yet: {reason or state}"


def test_shell_holds_when_the_verdict_cannot_run(tmp_path):
    held, out = _shell_hold(_stub_root(tmp_path, [], "", fail=True))
    assert held is True
    assert out == "not tested yet: proof unreadable"


def test_shell_is_silent_while_report_only(tmp_path):
    fx = json.loads((HARNESS / "tests/fixtures/proof/states/missing.json").read_text())
    root = _stub_root(tmp_path, fx["comments"], fx["diff"])
    env = {k: v for k, v in os.environ.items() if k != "IBL5_PROOF_ENFORCE"}
    env["REPO_ROOT"] = str(root)
    p = subprocess.run(
        ["bash", "-c", f'source "{REPO}/bin/lib/pr-armable.sh"; pr_proof_hold 1 {HEAD}'],
        capture_output=True, text=True, env=env, cwd=str(REPO), timeout=120)
    assert p.returncode == 1 and p.stdout == ""
