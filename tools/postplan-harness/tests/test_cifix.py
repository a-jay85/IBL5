import os
import pathlib
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import cifix, cifix_ship, fidelity
from harness.adapters.ghad import RecordingGh
from harness.adapters.gitad import LiveGit
from harness.state import HarnessError


class TestTriage:
    def test_triage_drops_human_signoff(self):
        assert cifix.triage(["human-signoff", "PHPUnit"]) == ("actionable", ["PHPUnit"])

    def test_triage_signoff_only_is_green(self):
        assert cifix.triage(["human-signoff"]) == ("green", [])
        assert cifix.triage([]) == ("green", [])

    def test_triage_drops_rollup_from_actionable(self):
        result = cifix.triage(["Shell harness regression tests", "Tests and Analysis"])
        assert result == ("actionable", ["Shell harness regression tests"])

    def test_triage_rollup_only(self):
        assert cifix.triage(["Tests and Analysis", "human-signoff"]) == (
            "rollup-only", ["Tests and Analysis"]
        )

    def test_triage_treats_all_checks_settled_status_as_rollup(self):
        # A red `All checks settled` is a commit status with no Actions job link.
        assert cifix.triage(["All checks settled", "PHPUnit"]) == ("actionable", ["PHPUnit"])
        assert cifix.triage(["All checks settled"]) == ("rollup-only", ["All checks settled"])

    def test_triage_dedupes_preserving_order(self):
        assert cifix.triage(["B", "A", "B"]) == ("actionable", ["B", "A"])


class TestFailedJobRefs:
    def test_failed_job_refs_extracts_run_and_job(self):
        checks = [
            {
                "name": "MyJob",
                "state": "FAILURE",
                "link": "https://github.com/o/r/actions/runs/111/job/222",
            }
        ]
        result = cifix.failed_job_refs(checks, ["MyJob"])
        assert result == {"MyJob": ("111", "222")}

    def test_failed_job_refs_skips_non_actions_link(self):
        checks = [
            {
                "name": "ThirdParty",
                "state": "FAILURE",
                "link": "https://example.com/status",
            }
        ]
        result = cifix.failed_job_refs(checks, ["ThirdParty"])
        assert "ThirdParty" not in result


class TestConstants:
    def test_ci_fix_model_is_opus_5_5(self):
        assert cifix.CI_FIX_MODEL_ID == "claude-opus-5-5"
        assert cifix.CI_FIX_MODEL != "sonnet"


class TestCiFixPrompt:
    def _make_prompt(self, **kwargs):
        defaults = dict(
            pr_number=42,
            attempt=1,
            names=["X"],
            log_paths={"X": "/tmp/x.log"},
            diff_path="/tmp/diff.patch",
            prior=[],
        )
        defaults.update(kwargs)
        return cifix.ci_fix_prompt(**defaults)

    def test_prompt_forbids_blind_expectation_edits(self):
        prompt = self._make_prompt()
        assert "Do NOT change a test's expected value" in prompt
        assert "name the diff line" in prompt

    def test_prompt_passes_log_paths_not_contents(self):
        prompt = cifix.ci_fix_prompt(
            pr_number=1,
            attempt=1,
            names=["X", "NoLog"],
            log_paths={"X": "/tmp/x.log"},
            diff_path="/tmp/diff.patch",
            prior=[],
        )
        assert "/tmp/x.log" in prompt
        assert "third-party check" in prompt

    def test_prompt_carries_gate_edit_deny_text(self):
        prompt = self._make_prompt()
        assert fidelity.GATE_EDIT_DENY_TEXT in prompt

    def test_prompt_lists_prior_attempts(self):
        prompt_with = self._make_prompt(prior=["attempt 1: still-red"])
        assert "attempt 1: still-red" in prompt_with

        prompt_without = self._make_prompt(prior=[])
        assert "Previous attempts:" not in prompt_without


class TestSurvivorComment:
    def test_survivor_comment_lists_every_survivor(self):
        body = cifix.survivor_comment(["JobA", "JobB"], ["audit-1"], False)
        assert "JobA" in body
        assert "JobB" in body

    def test_survivor_comment_raises_on_empty(self):
        with pytest.raises(ValueError):
            cifix.survivor_comment([], [], False)


class TestRollupNamesInWorkflows:
    def test_rollup_names_exist_in_workflows(self):
        # Resolve the .github/workflows directory relative to this test file.
        test_dir = pathlib.Path(__file__).resolve().parent
        # Walk up to repo root (the directory containing .github).
        repo_root = test_dir
        for _ in range(10):
            if (repo_root / ".github" / "workflows").is_dir():
                break
            repo_root = repo_root.parent
        else:
            pytest.fail("Could not locate .github/workflows from test file location")

        workflows_dir = repo_root / ".github" / "workflows"

        for name in cifix.ROLLUP_CHECKS:
            found = False
            for wf_path in workflows_dir.glob("*.yml"):
                try:
                    content = wf_path.read_text(errors="replace")
                except OSError:
                    continue
                if f"name: {name}" in content:
                    found = True
                    break
            assert found, (
                f"ROLLUP_CHECKS name {name!r} not found as 'name: {name}' "
                f"in any file under {workflows_dir}"
            )


# ---- Phase 3a: adapter seam tests ----

class TestPushFf:
    def test_push_ff_never_forces(self, monkeypatch, tmp_path):
        captured_argv = []

        def fake_run_out(self, *args):
            captured_argv.extend(args)
            return (0, "")

        git = LiveGit.__new__(LiveGit)
        git.push_remote = "origin"
        git.worktree = str(tmp_path)
        monkeypatch.setattr(LiveGit, "branch", lambda self: "test-branch")
        monkeypatch.setattr(LiveGit, "head", lambda self: "abc123")
        monkeypatch.setattr(LiveGit, "_run_out", fake_run_out)

        git.push_ff()

        assert not any(arg.startswith("--force") for arg in captured_argv)

    def test_push_ff_maps_hook_denial_to_local_gate(self, monkeypatch, tmp_path):
        from harness.adapters.gitad import _LOCAL_GATE_MARKERS

        marker = next(iter(_LOCAL_GATE_MARKERS))

        def fake_run_out(self, *args):
            return (1, f"pre-push hook denied: {marker}")

        git = LiveGit.__new__(LiveGit)
        git.push_remote = "origin"
        git.worktree = str(tmp_path)
        monkeypatch.setattr(LiveGit, "branch", lambda self: "test-branch")
        monkeypatch.setattr(LiveGit, "head", lambda self: "abc123")
        monkeypatch.setattr(LiveGit, "_run_out", fake_run_out)

        with pytest.raises(HarnessError) as exc_info:
            git.push_ff()
        assert exc_info.value.kind == "local-gate"


class TestRecordingGhRerun:
    def test_recording_gh_rerun_records_action(self, tmp_path):
        gh = RecordingGh(str(tmp_path))
        gh.run_rerun_failed("111")

        actions = gh.actions()
        assert any(
            a.get("action") == "run_rerun_failed" and a.get("run_id") == "111"
            for a in actions
        )


# ---- Phase 7 gate-path deny arm (backlog #890) ----

class TestCiFixGatePathDeny:
    def test_gate_path_edit_in_fix_commit_stops_loop_without_push(self, monkeypatch, tmp_path):
        from test_runner_replay import (_TwoShaLiveGit, _audit, _red_fixture,
                                        _run_live_shaped_with)

        events = []

        class _GateEditFixGit(_TwoShaLiveGit):
            def changed_files(self, base="origin/master"):
                events.append(("changed_files", base))
                if base.endswith("^"):
                    return [".github/workflows/ci.yml", "ibl5/classes/Foo.php"]
                return super().changed_files(base)

            def push_ff(self):
                events.append(("push_ff", None))
                return super().push_ff()

        out = str(tmp_path / "out")
        # A rewatch entry is scripted so a (wrongly) continuing loop would consume it.
        fx = _red_fixture(ci_fix_rewatch=[{"exit": 0, "failed": []}])
        res, _ = _run_live_shaped_with(
            monkeypatch, out,
            git_cls=_GateEditFixGit,
            canned_extra={"ci-fix": ["edits made"]},
            fixture=fx,
        )

        audit = _audit(out)
        assert "phase7 ci-fix: gate-path edit detected in fix commit replay-sha-" in audit
        assert "phase7 ci-fix attempt 1: model=claude-opus-5-5 outcome=error:gate-path-edit" in audit
        # Loop stopped: no second attempt, no rewatch-driven "fixed".
        assert "ci-fix attempt 2:" not in audit
        assert "outcome=fixed" not in audit
        assert res.ci_outcome == "failed"

        git = _GateEditFixGit.instances[-1]
        fix_msgs = [m for m in git.commit_messages
                    if m.startswith("fix: address Phase 7 CI failures")]
        assert len(fix_msgs) == 1

        # changed_files was asked about the fix commit's parent, and nothing pushed after.
        caret_calls = [i for i, e in enumerate(events)
                       if e[0] == "changed_files" and e[1].endswith("^")]
        assert len(caret_calls) == 1
        new_sha = f"replay-sha-{len(git.commit_messages)}"
        assert events[caret_calls[0]] == ("changed_files", f"{new_sha}^")
        assert not any(e[0] == "push_ff" for e in events[caret_calls[0]:])


# ---------------------------------------------------------------------------
# Phase 7 Meta-checks skip predicate
# ---------------------------------------------------------------------------

PROSE_LINE = ("Meta checks\tRun bin/check-prose (self-test + added lines)\t﻿"
              "2026-10-10T18:44:15.7974442Z ##[group]Run bin/check-prose --self-test\n")
BODY_LINE = ("Meta checks\tRun bin/check-pr-manual-testing\t﻿"
             "2026-10-10T18:44:16.0000000Z missing Manual Testing section\n")


def test_meta_only_true_with_all_checks_green_aggregate():
    assert cifix.meta_only(["All checks settled", "Meta checks"])
    assert cifix.meta_only(["Meta checks"])


def test_meta_only_false_with_other_actionable_or_aggregate_alone():
    assert not cifix.meta_only(["Meta checks", "PHPUnit"])
    assert not cifix.meta_only(["All checks settled"])
    assert not cifix.meta_only([])


def test_attribute_meta_failure_matches_prose_step():
    assert cifix.attribute_meta_failure(PROSE_LINE, ["check-prose-since"]) == [
        "check-prose-since"]


def test_attribute_meta_failure_unrecorded_step_fails_open():
    assert cifix.attribute_meta_failure(BODY_LINE, ["check-prose-since"]) == []


def test_attribute_meta_failure_partial_attribution_fails_open():
    assert cifix.attribute_meta_failure(PROSE_LINE + BODY_LINE,
                                        ["check-prose-since"]) == []


def test_attribute_meta_failure_in_progress_log_fails_open():
    log = "job 114519598200 is still in progress; logs will be available when it is complete\n"
    assert cifix.attribute_meta_failure(log, ["check-prose-since"]) == []


def test_attribute_meta_failure_unknown_name_fails_open():
    assert cifix.attribute_meta_failure(PROSE_LINE, ["unknown"]) == []


def test_attribute_meta_failure_prefix_boundary():
    line = "Meta checks\tRun bin/check-pr\t2026-10-10T18:44:16.0000000Z x\n"
    assert cifix.attribute_meta_failure(line, ["check-prose-since"]) == []


def test_meta_skip_note_names_every_check():
    note = cifix.meta_skip_note(["check-prose-since", "check-docs-since"])
    assert "check-prose-since" in note
    assert "check-docs-since" in note
    assert "Meta checks" in note
    assert "—" not in note


def test_meta_check_name_single_source():
    assert cifix_ship.META_CHECK_NAME == cifix.META_CHECK_NAME == "Meta checks"


# --- in-progress logs and settled reds (backlog#2068) ---

def test_log_in_progress_reads_run_and_job_refusals():
    run = "run 46303080147 is still in progress; logs will be available when it is complete\n"
    job = "job 114519598200 is still in progress; logs will be available when it is complete\n"
    assert cifix.log_in_progress(run) == "run"
    assert cifix.log_in_progress(job) == "job"


def test_log_in_progress_near_misses_are_none():
    assert cifix.log_in_progress("None of these runs is still in progress\n") is None
    row = "Meta checks\tRun bin/check-pr\t2026-10-10T18:44:16.0000000Z job 5 is still in progress\n"
    assert cifix.log_in_progress(row) is None
    assert cifix.log_in_progress("") is None


def test_trim_job_log_keeps_failed_step():
    raw = "\n".join([
        "2026-10-10T18:44:00Z ##[group]Run bin/check-docs",
        "2026-10-10T18:44:01Z step-one-output",
        "2026-10-10T18:44:02Z ##[endgroup]",
        "2026-10-10T18:44:03Z ##[group]Run bin/check-prose",
        "2026-10-10T18:44:04Z step-two-output",
        "2026-10-10T18:44:05Z ##[error]Process completed with exit code 1.",
    ]) + "\n"
    out = cifix.trim_job_log(raw)
    assert out.splitlines()[0] == "(raw jobs API log: lines 4-6 of 6)"
    assert "##[group]Run bin/check-prose" in out
    assert "step-two-output" in out
    assert "##[error]Process completed with exit code 1." in out
    assert "step-one-output" not in out

    plain = "".join(f"line-{i}\n" for i in range(1000))
    capped = cifix.trim_job_log(plain).splitlines()
    assert len(capped) == 1 + 400
    assert capped[-1] == "line-999"


def test_trim_job_log_long_log_keeps_first_error():
    """Later steps made the log longer than the cap: the first error stays in view."""
    lines = [f"noise-{i}" for i in range(1000)]
    lines[300] = "2026-10-10T18:44:05Z ##[error]Process completed with exit code 1."
    out = cifix.trim_job_log("\n".join(lines) + "\n")
    kept = out.splitlines()
    assert kept[0] == "(raw jobs API log: lines 2-401 of 1000)"
    assert len(kept) == 1 + 400
    assert "##[error]Process completed with exit code 1." in out
    assert "noise-999" not in out


def test_trim_job_log_strips_ansi():
    raw = "\x1b[36;1m##[group]Run bin/check-prose\x1b[0m\n\x1b[36;1mboom\x1b[0m\n"
    out = cifix.trim_job_log(raw)
    assert "\x1b[" not in out
    assert "boom" in out


def test_unsettled_refs_flags_restarted_rows_only():
    def row(name, state, job):
        entry = {"name": name,
                 "link": f"https://github.com/o/r/actions/runs/1/job/{job}"}
        if state is not None:
            entry["state"] = state
        return entry

    checks = [row("PHPUnit", "IN_PROGRESS", 1), row("Static guards", "FAILURE", 2),
              row("Meta checks", "SUCCESS", 3), row("Docs", None, 4),
              row("Lint", "CANCELLED", 5)]
    names = ["PHPUnit", "Static guards", "Meta checks", "Docs", "Lint"]
    assert cifix.unsettled_refs(checks, names) == ["PHPUnit", "Meta checks"]


def test_trim_job_log_default_header_unchanged():
    out = cifix.trim_job_log("##[group]Run x\n##[error]boom\n")
    assert out.splitlines()[0].startswith("(raw jobs API log: lines ")


def test_ci_fix_prompt_without_full_log_unchanged():
    p = cifix.ci_fix_prompt(1, 1, ["Meta checks"], {"Meta checks": "/x/Meta-checks.log"},
                            "/x/diff.patch", [])
    assert "  - Meta checks: /x/Meta-checks.log" in p.splitlines()
    assert "full log:" not in p


def test_trim_job_log_label_names_finished_log():
    def row(text):
        return f"Meta checks\tUNKNOWN STEP\t2026-12-07T00:00:00.0000000Z {text}"

    body = "\n".join(
        [row("##[group]Run actions/checkout@v4")]
        + [row(f"checkout line {i}") for i in range(50)]
        + [row("##[group]Run bin/check-prose"), row("##[error]prose tell found")]
    ) + "\n"
    out = cifix.trim_job_log(body, label=cifix.FINISHED_LOG_LABEL)
    assert out.splitlines()[0].startswith("(" + cifix.FINISHED_LOG_LABEL + ": lines ")
    assert "##[error]prose tell found" in out
    assert "checkout line 0" not in out


def test_ci_fix_prompt_names_full_log():
    p = cifix.ci_fix_prompt(1, 1, ["Meta checks"], {"Meta checks": "/x/Meta-checks.log"},
                            "/x/diff.patch", [],
                            full_log_paths={"Meta checks": "/x/Meta-checks.full.log"})
    assert any("/x/Meta-checks.log" in ln and "full log: /x/Meta-checks.full.log" in ln
               for ln in p.splitlines())


def test_ci_fix_prompt_full_log_ignores_third_party():
    p = cifix.ci_fix_prompt(1, 1, ["Meta checks", "codecov"],
                            {"Meta checks": "/x/Meta-checks.log"}, "/x/diff.patch", [],
                            full_log_paths={"Meta checks": "/x/Meta-checks.full.log",
                                            "codecov": "/x/codecov.full.log"})
    assert "  - codecov: (no Actions log: third-party check)" in p.splitlines()
