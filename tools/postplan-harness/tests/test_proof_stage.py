"""Phase 5.1: when the proof runs, how often it tries a fix, and what the sticky says."""
import json
from types import SimpleNamespace

import pytest

import runner
from harness import outcome_verdict, proof_receipt, proof_stage
from harness.proof_runner import ProofResult
from harness.proof_stage import StageResult
from harness.state import HarnessError
from test_rearm_after_ci_fix import _armable_fixture
from test_runner_replay import _actions, _audit, _LiveShapedGit, _run_live_shaped_with

TEST_DIFF = """diff --git a/ibl5/classes/Standings/StandingsRepository.php b/ibl5/classes/Standings/StandingsRepository.php
--- a/ibl5/classes/Standings/StandingsRepository.php
+++ b/ibl5/classes/Standings/StandingsRepository.php
@@ -1,3 +1,3 @@
 <?php
-$a = 1;
+$a = 2;
 $b = 1;
"""


class FakeGit:
    def __init__(self):
        self.n, self.dirty, self.restored = 0, [], []

    def review_base(self):
        return SimpleNamespace(ref="origin/master")

    def diff_vs_base(self, base=None):
        return TEST_DIFF

    def head(self):
        return f"{self.n:040x}"

    def is_dirty(self):
        return bool(self.dirty)

    def dirty_paths(self):
        return list(self.dirty)

    def restore_paths(self, paths):
        self.restored += paths
        self.dirty = []


class FakeGh:
    def _gh_login(self):
        return "a-jay85"

    def pr_body(self):
        return ""


class FakeLlm:
    def __init__(self, git, edits=("ibl5/classes/Standings/StandingsRepository.php",)):
        self.git, self.edits, self.prompts = git, edits, []

    def call_tooled(self, purpose, model, prompt, **kw):
        self.prompts.append((purpose, prompt, kw))
        self.git.dirty = list(self.edits)
        return "done"


@pytest.fixture
def stage(monkeypatch, tmp_path):
    """Run the real stage with a scripted proof runner."""
    git = FakeGit()
    box = SimpleNamespace(git=git, llm=FakeLlm(git), proofs=[], commits=[], pushes=0, logs=[],
                          results=[ProofResult("failed", "tests-fail-with-change", ())])
    monkeypatch.setattr(proof_stage, "pr_diff", lambda pr: TEST_DIFF)
    monkeypatch.setattr(proof_stage, "_git", lambda *a: "c" * 40)

    def fake_proof(*a, **k):
        box.proofs.append(a)
        got = box.results[min(len(box.proofs) - 1, len(box.results) - 1)]
        if isinstance(got, Exception):
            raise got
        return got

    monkeypatch.setattr(proof_stage.proof_runner, "run_test_proof", fake_proof)

    def commit(msg):
        box.commits.append(msg)
        git.dirty, git.n = [], git.n + 1

    def push():
        box.pushes += 1

    box.run = lambda: proof_stage.run_stage(
        git, FakeGh(), box.llm, box.logs.append, SimpleNamespace(), worktree=str(tmp_path),
        pr=7, plan=None, out_dir=str(tmp_path / "out"), commit=commit, push=push)
    return box


def test_diff_fixture_is_test_level():
    assert outcome_verdict.classify_diff(TEST_DIFF).levels == ("test",)


def test_fix_rounds_capped(stage):
    got = stage.run()
    assert (got.state, got.reason) == ("failed", "tests-fail-with-change")
    assert len(stage.llm.prompts) == 2 and len(stage.commits) == 2 and stage.pushes == 2
    assert len(stage.proofs) == 3
    assert got.rounds == 2
    purpose, prompt, _ = stage.llm.prompts[0]
    assert purpose == "proof-fix"
    assert prompt.index("<data>\n") < prompt.index("tests-fail-with-change") < prompt.index("\n</data>")


def test_fix_that_works_stops_the_loop(stage):
    stage.results.append(ProofResult("pass", "", ()))
    got = stage.run()
    assert (got.state, got.rounds, len(stage.llm.prompts)) == ("pass", 1, 1)
    assert got.body.startswith(proof_receipt.MARKER_PREFIX)
    assert got.patch_key and got.levels == ("test",)


def test_could_not_run_gets_no_fix_round(stage):
    stage.results[:] = [ProofResult("could-not-run", "bootstrap: no vendor", ())]
    got = stage.run()
    assert (got.state, got.reason) == ("could-not-run", "bootstrap")
    assert stage.llm.prompts == []


def test_missing_dry_run_row_gets_no_fix_round(stage):
    stage.results[:] = [ProofResult("failed", "needs-dry-run-row", ())]
    got = stage.run()
    assert (got.state, got.reason) == ("failed", "needs-dry-run-row")
    assert stage.llm.prompts == [] and stage.commits == []


def test_crash_is_could_not_run(stage):
    stage.results[:] = [RuntimeError("boom")]
    assert stage.run().state == "could-not-run"


def test_login_expiry_stops_the_run(stage):
    stage.results[:] = [HarnessError("llm-auth-expired", "login")]
    with pytest.raises(HarnessError):
        stage.run()


def test_fix_that_edits_gate_code_is_put_back(stage):
    stage.llm.edits = ("tools/postplan-harness/harness/proof_stage.py",)
    got = stage.run()
    assert got.state == "failed" and stage.commits == [] and stage.pushes == 0
    assert stage.git.restored == list(stage.llm.edits)


def test_fix_session_cut_off_is_put_back(stage):
    def cut_off(*a, **k):
        stage.git.dirty = ["ibl5/classes/Standings/StandingsRepository.php"]
        raise HarnessError("llm-timeout", "slow")

    stage.llm.call_tooled = cut_off
    got = stage.run()
    assert got.state == "failed" and stage.commits == [] and stage.pushes == 0
    assert stage.git.restored == ["ibl5/classes/Standings/StandingsRepository.php"]


def test_fix_that_edits_proof_run_is_put_back(stage):
    stage.llm.edits = ("bin/proof-run",)
    stage.run()
    assert stage.commits == [] and stage.git.restored == ["bin/proof-run"]


def test_exempt_diff_posts_nothing(stage, monkeypatch):
    diff = ("diff --git a/ibl5/docs/LESSONS.md b/ibl5/docs/LESSONS.md\n"
            "--- a/ibl5/docs/LESSONS.md\n+++ b/ibl5/docs/LESSONS.md\n@@ -1 +1 @@\n-a\n+b\n")
    monkeypatch.setattr(proof_stage, "pr_diff", lambda pr: diff)
    got = stage.run()
    assert got.state in proof_receipt.OK_STATES and got.body == "" and stage.proofs == []


# ---------------------------------------------------------------- runner wiring

def _drive(monkeypatch, tmp_path, result, **extra):
    fx = _armable_fixture(monkeypatch, tmp_path, proof_stage=True, **extra)
    order = []

    def fake_stage(*a, **k):
        order.append("proof")
        return result

    real_slim = runner.slim_review.run

    def slim(*a, **k):
        order.append("slim")
        return real_slim(*a, **k)

    monkeypatch.setattr(runner.proof_stage, "run_stage", fake_stage)
    monkeypatch.setattr(runner.slim_review, "run", slim)
    out = str(tmp_path / "out")
    res, _ = _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit, fixture=fx,
                                   canned_extra={"ci-fix": ["edits made"]})
    return res, out, order


def _stickies(out):
    return [a["body"] for a in _actions(out) if a["action"] == "pr_sticky_verdict"]


PASS = StageResult("pass", "", ("live",), "b" * 40, proof_receipt.MARKER_PREFIX + " -->\nbody", 0, 12.0)
BAD = StageResult("could-not-run", "no-snapshot", ("live",), "b" * 40, "", 0, 12.0)


def test_stage_runs_before_slim_review(monkeypatch, tmp_path):
    res, out, order = _drive(monkeypatch, tmp_path, PASS)
    assert order[:2] == ["proof", "slim"]
    assert res.proof.state == "pass" and res.proof_secs == 12.0
    assert [a["body"] for a in _actions(out) if a["action"] == "pr_proof_comment"] == [PASS.body]


def test_sticky_not_tested_wording(monkeypatch, tmp_path):
    res = SimpleNamespace(proof=BAD, slim_review=None)
    monkeypatch.setenv("IBL5_PROOF_ENFORCE", "1")
    word = runner._proof_terminal(res)
    assert word == "NOT READY — not tested yet: no-snapshot"
    for ask in ("tick", "label", "test it"):
        assert ask not in word.lower()
    assert runner._proof_terminal(SimpleNamespace(proof=PASS)) is None
    assert runner._proof_terminal(SimpleNamespace(proof=None)) is None


def test_report_only_never_turns_a_slim_hold_ready(monkeypatch):
    monkeypatch.delenv("IBL5_PROOF_ENFORCE", raising=False)
    monkeypatch.setattr(runner, "_slim_terminal", lambda res: "READY")
    assert runner._proof_terminal(SimpleNamespace(proof=BAD)) == \
        "READY (proof report-only: could-not-run)"
    monkeypatch.setattr(runner, "_slim_terminal", lambda res: "NOT READY — x")
    assert runner._proof_terminal(SimpleNamespace(proof=BAD)) is None


def _merges(out):
    return [a["action"] for a in _actions(out)].count("pr_merge_auto")


def test_untested_pr_does_not_arm_once_enforced(monkeypatch, tmp_path):
    monkeypatch.setenv("IBL5_PROOF_ENFORCE", "1")
    _, out, _ = _drive(monkeypatch, tmp_path, BAD, proof_state=["could-not-run", "no-snapshot"])
    assert _merges(out) == 0
    assert "not tested yet: no-snapshot" in _audit(out)


def test_report_only_arms_as_before(monkeypatch, tmp_path):
    monkeypatch.delenv("IBL5_PROOF_ENFORCE", raising=False)
    _, out, _ = _drive(monkeypatch, tmp_path, BAD, proof_state=["could-not-run", "no-snapshot"])
    assert _merges(out) >= 1


def test_ci_fix_push_stale_proof_skips_arm(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner, "_arm_open_pr", lambda *a, **k: calls.append(k) or True)
    monkeypatch.setattr(runner, "_disarm_quietly", lambda *a: calls.append("disarm"))
    monkeypatch.setattr(runner, "_mark_sticky_unarmed", lambda *a: None)
    monkeypatch.setattr(proof_stage, "current_key", lambda pr: "d" * 40)
    logs, res = [], SimpleNamespace(proof=PASS)
    monkeypatch.setenv("IBL5_PROOF_ENFORCE", "1")
    assert runner._proof_current(None, 7, res, logs.append) is False
    assert calls == ["disarm"]
    assert logs == ["phase7: proof stale after CI fix; pr-cycle-tick proof rescue re-runs it"]
    monkeypatch.setattr(proof_stage, "current_key", lambda pr: "b" * 40)
    assert runner._proof_current(None, 7, res, logs.append) is True
    monkeypatch.delenv("IBL5_PROOF_ENFORCE")
    monkeypatch.setattr(proof_stage, "current_key", lambda pr: "d" * 40)
    assert runner._proof_current(None, 7, res, logs.append) is True


def test_ci_fix_push_stale_proof_skips_arm_in_a_run(monkeypatch, tmp_path):
    monkeypatch.setenv("IBL5_PROOF_ENFORCE", "1")
    monkeypatch.setattr(proof_stage, "current_key", lambda pr: "d" * 40)
    _, out, _ = _drive(monkeypatch, tmp_path, PASS, ci_fix_rewatch=[{"exit": 0, "failed": []}])
    audit = _audit(out)
    assert "phase7: proof stale after CI fix; pr-cycle-tick proof rescue re-runs it" in audit
    acts = [a["action"] for a in _actions(out)]
    assert acts[-1] != "pr_merge_auto" and "pr_disable_auto_merge" in acts


def test_slim_prompt_carries_proof_level(tmp_path):
    plan = tmp_path / "p.md"
    plan.write_text("# Plan\n")
    fake = SimpleNamespace(path=str(plan), found=True)
    text = runner._slim_plan_text(fake, SimpleNamespace(proof=PASS))
    assert text == "# Plan\n\nProof level: live\n"
    assert runner._slim_plan_text(fake) == "# Plan\n"
    assert runner._slim_plan_text(None, SimpleNamespace(proof=PASS)) == "Proof level: live\n"


def test_proof_result_round_trips_to_result_json():
    from harness.state import RunResult
    import inspect
    assert "proof" in inspect.signature(RunResult).parameters
    assert json.dumps(PASS.__dict__)


def test_live_proof_comment_edits_its_own_or_creates_one(tmp_path):
    from harness.adapters import ghad
    gh, calls = ghad.LiveGh.__new__(ghad.LiveGh), []
    comments = [{"id": 1, "user": {"login": "stranger"}, "body": PASS.body},
                {"id": 2, "user": {"login": "a-jay85"}, "body": "hello"}]
    gh._gh_login = lambda: "a-jay85"
    gh.pr_comments_json = lambda pr: comments
    gh._patch_comment = lambda cid, body: calls.append(("patch", cid))
    gh._gh = lambda *a, **k: calls.append(a[:2])
    gh.record = lambda *a, **k: None
    gh.pr_proof_comment(7, PASS.body)
    comments.append({"id": 3, "user": {"login": "a-jay85"}, "body": PASS.body})
    gh.pr_proof_comment(7, PASS.body)
    assert calls == [("pr", "comment"), ("patch", "3")]
