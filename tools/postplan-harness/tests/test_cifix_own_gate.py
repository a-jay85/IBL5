"""ci-fix skips a red that phase 2 pinned on a gate file the PR itself changes
(backlog#2010), and the survivor comment quotes each no-fix attempt's reply."""
from __future__ import annotations

import subprocess
import types
from pathlib import Path

import pytest

import runner
from harness import cifix, cifix_plan, cifix_ship, fidelity
from harness.ciwatch import CiOutcome
from harness.state import HarnessError, RunResult, TerminalState

from test_cifix_ship import (META_CHECKS_ROW, CiFixGit, MetaLogGh, ScriptedLlm, _has,
                             _run, _trail_text)

# The #4202 run: three red names, one phase-2 record, one gate file in the diff.
GATE = "bin/check-replay-spec-registry-additions"
GATE_HARNESS = "bin/test-check-replay-spec-registry-additions"
RECORDED = "test-check-replay-spec-registry-additions"
NAMES_4202 = ["All checks settled", "Meta checks", "Plan checks"]
PLAN_ROW = ("| 5 | gate harness passes | CLI-executable | post-impl | "
            "`bin/test-check-replay-spec-registry-additions` |")


def _matrix(*rows):
    """A plan that bin/lib/plan-checks-block encodes: a five-column matrix holding
    `rows`, then an empty mutations section."""
    return ("## Verification Matrix\n\n"
            "| # | What to verify | Test type | Timing | Test file / location |\n"
            "|---|---------------|-----------|--------|---------------------|\n"
            + "".join(f"{row}\n" for row in rows)
            + "\n## Executable Mutations\n")


PLAN_TEXT = _matrix(PLAN_ROW)
# A row Plan checks always runs. The ignore tests keep it beside the row under test,
# so a False verdict comes from that row being dropped and not from an unread plan.
CONTROL_ROW = "| 1 | control | CLI-executable | post-impl | `bin/test-check-control` |"
# Sent to the CI skip list by row_runs_in_ci: a curl aimed at a remote host.
REMOTE_ROW = ("| 2 | remote page loads | CLI-executable | post-impl | "
              f"`curl -sf https://iblhoops.net/ibl5/ && {GATE_HARNESS}` |")


# ---------------------------------------------------------------------------
# cifix helpers: mapping, plan-row evidence, attribution
# ---------------------------------------------------------------------------

def test_gate_for_recorded_maps_test_check_to_sibling_gate():
    assert cifix.gate_for_recorded(RECORDED, [GATE, GATE_HARNESS]) == GATE
    assert cifix.gate_for_recorded("test-check-X", ["bin/check-X"]) == "bin/check-X"


def test_gate_for_recorded_ignores_gate_runs_over_pr_content():
    gates = ["bin/check-" + s for s in ("prose", "prose-since")]
    for name in ("check-prose", "check-prose-since", "check-prose-since-x"):
        assert cifix.gate_for_recorded(name, gates) is None, name


def test_attribution_fails_open_when_gate_may_have_rejected_pr_content():
    gate = "bin/check-" + "prose"
    for recorded in (["check-prose-since"], [RECORDED, "check-prose-since"]):
        got = cifix.own_gate_attribution(["Meta checks"], recorded, [gate, GATE], PLAN_TEXT)
        assert got == [], recorded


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
    longer = PLAN_ROW.replace(GATE_HARNESS,
                              "bin/check-replay-spec-registry-additions-v2") + "\n"
    assert "bin/check-replay-spec-registry-additions-v2" in longer
    for plan_text in (fenced, phpunit, longer):
        assert cifix.plan_runs_gate(plan_text, [GATE]) is False, plan_text


def test_plan_runs_gate_ignores_description_only_mention():
    row = (f"| 5 | covers `{GATE_HARNESS}` | CLI-executable | post-impl | "
           "`bin/test-other` |\n")
    assert cifix.plan_runs_gate(row, [GATE]) is False


def test_plan_runs_gate_keeps_escaped_pipe_inside_command_cell():
    row = (f"| 5 | piped | CLI-executable | post-impl | "
           f"`printf x \\| {GATE_HARNESS}` |")
    assert cifix.plan_runs_gate(_matrix(row), [GATE]) is True


_SKIPPED_ROW_PLANS = {
    "pre-impl": _matrix(CONTROL_ROW, PLAN_ROW.replace("post-impl", "pre-impl")),
    "outside-section": (_matrix(PLAN_ROW).replace("## Verification Matrix", "## Phase 1")
                        .replace("## Executable Mutations\n", "")
                        + _matrix(CONTROL_ROW)),
    "tagged-one-time": _matrix(CONTROL_ROW, PLAN_ROW.replace(
        "gate harness passes", "gate harness passes (one-time-check: corpus diff)")),
    "post-merge": _matrix(CONTROL_ROW, PLAN_ROW.replace(
        f"`{GATE_HARNESS}`", f"post-merge: `{GATE_HARNESS}`")),
    "type-in-description": _matrix(CONTROL_ROW, PLAN_ROW.replace(
        "CLI-executable", "PHPUnit").replace("gate harness passes",
                                             "CLI-executable gate harness passes")),
}


@pytest.mark.parametrize("case", list(_SKIPPED_ROW_PLANS))
def test_plan_runs_gate_ignores_rows_plan_checks_skips(case):
    plan_text = _SKIPPED_ROW_PLANS[case]
    assert GATE_HARNESS in plan_text and plan_text != _matrix(CONTROL_ROW, PLAN_ROW)
    assert cifix.plan_ci_rows(plan_text) == ["bin/test-check-control"]
    assert cifix.plan_runs_gate(plan_text, [GATE]) is False


def test_plan_runs_gate_ignores_row_plan_checks_routes_local():
    plan_text = _matrix(CONTROL_ROW, REMOTE_ROW)
    assert cifix.plan_ci_rows(plan_text) == ["bin/test-check-control"]
    assert cifix.plan_runs_gate(plan_text, [GATE]) is False


@pytest.mark.parametrize("failure", ["missing-tool", "nonzero-exit", "timeout"])
def test_plan_runs_gate_fails_open_when_block_tool_fails(monkeypatch, tmp_path, failure):
    tool = None
    if failure == "missing-tool":
        tool = tmp_path / "missing"
    elif failure == "nonzero-exit":
        tool = tmp_path / "exit3"
        tool.write_text("#!/bin/sh\nexit 3\n")
        tool.chmod(0o755)
    else:
        def hang(argv, **kw):
            raise subprocess.TimeoutExpired(argv, kw.get("timeout"))

        monkeypatch.setattr(cifix.subprocess, "run", hang)
    lines: list[str] = []
    assert cifix.plan_ci_rows(PLAN_TEXT, tool=tool, log=lines.append) is None
    assert len(lines) == 1
    assert "could not read the plan rows" in lines[0]
    if failure == "timeout":
        assert cifix.plan_runs_gate(PLAN_TEXT, [GATE]) is False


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


def test_skip_note_makes_no_spend_claim():
    # The skip can fire on a later pass, after attempts or a rerun probe already ran.
    note = cifix.own_gate_skip_note([GATE], [RECORDED])
    assert GATE in note and RECORDED in note
    assert "LLM attempt" not in note and "rerun probe" not in note


def test_own_gate_skip_note_names_gate_and_its_test_harness():
    note = cifix.own_gate_skip_note(["bin/check-foo"], ["test-check-foo"])
    assert "bin/check-foo" in note
    assert "bin/test-check-foo" in note
    assert "a human must patch" in note


# ---------------------------------------------------------------------------
# ci-fix-only deny: bin/test-check-* self-tests (backlog#2079)
# ---------------------------------------------------------------------------

def test_ci_fix_denied_edits_adds_gate_test_harness():
    got = cifix.ci_fix_denied_edits(["bin/test-check-foo", "ibl5/x.php"])
    assert got == ["bin/test-check-foo"]
    # Every other fixer keeps its deny list.
    assert fidelity.denied_gate_edits(["bin/test-check-foo"]) == []
    assert cifix.ci_fix_denied_edits(["bin/check-foo"]) == ["bin/check-foo"]


def test_ci_fix_denied_edits_ignores_near_miss_paths():
    for path in ("tests/bin/test-check-foo", "bin/test-plan-checks-block", "bin/test-checker"):
        assert cifix.ci_fix_denied_edits([path]) == [], path


def test_ci_fix_prompt_forbids_gate_test_edits():
    prompt = cifix.ci_fix_prompt(1, 1, ["Meta checks"], {}, "/tmp/d.patch", [])
    assert cifix.CIFIX_GATE_TEST_DENY_TEXT in prompt
    assert fidelity.GATE_EDIT_DENY_TEXT in prompt


# ---------------------------------------------------------------------------
# runner helpers: _own_gate_skip and _ci_fix_plan_text
# ---------------------------------------------------------------------------

class _DiffGit:
    """changed_files() records each base and answers from `by_base`."""

    def __init__(self, by_base=None, error=None):
        self.by_base = dict(by_base or {})
        self.error = error
        self.bases: list[str] = []

    def changed_files(self, base="origin/master"):
        self.bases.append(base)
        if self.error is not None:
            raise self.error
        return list(self.by_base.get(base, []))


def _make_gate(root, rel):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")


def _res(*recorded):
    res = RunResult(terminal=TerminalState.FAILED)
    res.meta_check_failures = [{"name": n, "output": "x"} for n in recorded]
    return res


def _skip(git, res, names, tmp_path, *, diff_base=None):
    return runner._own_gate_skip(git, res, names, str(tmp_path / "out"),
                                 worktree=str(tmp_path), plan_text="", diff_base=diff_base)


def test_own_gate_skip_uses_declared_base_for_stacked_pr(tmp_path):
    _make_gate(tmp_path, "bin/check-a")
    git = _DiffGit({"origin/master": ["bin/check-a"], "parent-branch": []})
    res = _res("test-check-a")
    assert _skip(git, res, ["Meta checks"], tmp_path, diff_base="parent-branch") == []
    assert _skip(git, res, ["Meta checks"], tmp_path, diff_base=None) == ["bin/check-a"]
    assert git.bases == ["parent-branch", "origin/master"]


def test_own_gate_skip_fails_open_on_read_error_or_deleted_gate(tmp_path):
    broken = _DiffGit(error=OSError("git is gone"))
    assert _skip(broken, _res("test-check-a"), ["Meta checks"], tmp_path) == []
    # In the diff, with no file under the worktree: the PR deleted the gate.
    deleted = _DiffGit({"origin/master": ["bin/check-a"]})
    assert _skip(deleted, _res("test-check-a"), ["Meta checks"], tmp_path) == []
    # No phase-2 record, or Meta checks green: the helper reads no git state.
    forbidden = _DiffGit(error=AssertionError("git state was read"))
    assert _skip(forbidden, _res(), ["Meta checks"], tmp_path) == []
    assert _skip(forbidden, _res("test-check-a"), ["PHPUnit"], tmp_path) == []
    assert forbidden.bases == []


def test_own_gate_skip_defers_to_parseable_meta_log(tmp_path):
    _make_gate(tmp_path, "bin/check-a")
    git = _DiffGit({"origin/master": ["bin/check-a"]})
    log_path = tmp_path / "out" / "ci-fix-meta-skip" / "Meta-checks.log"
    log_path.parent.mkdir(parents=True)
    log_path.write_text("Meta checks\tRun bin/check-other\t2026-10-11T09:30:00Z failed\n")
    assert _skip(git, _res("test-check-a"), ["Meta checks"], tmp_path) == []
    log_path.write_text("job 123 is still in progress\n")
    assert _skip(git, _res("test-check-a"), ["Meta checks"], tmp_path) == ["bin/check-a"]


def test_ci_fix_plan_text_prefers_fixture_and_fails_open(tmp_path):
    plan_file = tmp_path / "plan.md"
    plan_file.write_text("from disk\n")
    res = RunResult(terminal=TerminalState.FAILED)
    res.plan = types.SimpleNamespace(found=True, path=str(plan_file))
    assert runner._ci_fix_plan_text(res, {"plan_content": "from fixture"}) == "from fixture"
    assert runner._ci_fix_plan_text(res, {}) == "from disk\n"
    assert runner._ci_fix_plan_text(res, None) == "from disk\n"
    res.plan = types.SimpleNamespace(found=True, path=str(tmp_path / "missing.md"))
    assert runner._ci_fix_plan_text(res, {}) == ""


# ---------------------------------------------------------------------------
# _ci_fix_loop: the #4202 shape
# ---------------------------------------------------------------------------

class _OwnDiffGit(CiFixGit):
    def __init__(self, diff):
        super().__init__()
        self.diff = list(diff)

    def changed_files(self, ref):
        return list(self.diff)


def _loop_setup(monkeypatch, tmp_path):
    """The #4202 record and plan row, with the gate on disk under the cwd. _run passes
    worktree=None, so the on-disk check reads the cwd; CI runs pytest from the repo root,
    where the real gate file would otherwise satisfy it."""
    monkeypatch.chdir(tmp_path)
    _make_gate(tmp_path, GATE)
    plan_file = tmp_path / "plan.md"
    plan_file.write_text(PLAN_TEXT)
    res = _res(RECORDED)
    res.plan = types.SimpleNamespace(found=True, path=str(plan_file))
    gh = MetaLogGh(logs={"9001": "job 9001 is still in progress"})
    gh.checks = [META_CHECKS_ROW]
    return res, gh


def _assert_one_skip_comment(gh):
    assert [title for _pr, title, _body in gh.comments] == [cifix.SURVIVOR_TITLE]
    body = gh.comments[0][2]
    assert GATE in body
    assert "a human must patch" in body


def test_ci_fix_loop_skips_on_4202_replay_without_llm_or_log_fetch(monkeypatch, tmp_path):
    res, gh = _loop_setup(monkeypatch, tmp_path)
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, _OwnDiffGit([GATE]), gh, llm, failed=NAMES_4202,
             res=res)
    assert llm.calls == []
    assert gh.log_calls == []
    assert gh.reruns == []
    assert r.watched == []
    assert r.out[1].exit_code == 8
    assert r.out[1].failed == NAMES_4202
    assert _has(r.lines, "0 LLM attempt(s) spent")
    _assert_one_skip_comment(gh)


def test_ci_fix_loop_skips_meta_only_when_log_still_in_progress(monkeypatch, tmp_path):
    res, gh = _loop_setup(monkeypatch, tmp_path)
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, _OwnDiffGit([GATE]), gh, llm, failed=["Meta checks"],
             res=res)
    assert llm.calls == []
    assert gh.reruns == []
    assert r.out[1].exit_code == 8
    _assert_one_skip_comment(gh)


@pytest.mark.parametrize("state", ["IN_PROGRESS", "SUCCESS"])
def test_ci_fix_loop_rereads_ci_instead_of_skipping_restarted_check(monkeypatch, tmp_path,
                                                                    state):
    res, gh = _loop_setup(monkeypatch, tmp_path)
    gh.checks = [{**META_CHECKS_ROW, "state": state}]
    reread: list = []

    def fake_rederive(log, worktree, pr, sha, outcome, names, run_started):
        reread.append(list(names))
        return CiOutcome(0, [], "green on re-read")

    monkeypatch.setattr(runner, "_rederive_unsettled", fake_rederive)
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, _OwnDiffGit([GATE]), gh, llm, failed=NAMES_4202,
             res=res)
    assert reread == [["Meta checks"]]
    assert r.out[1].exit_code == 0
    assert llm.calls == []
    assert gh.comments == []


def test_ci_fix_loop_runs_when_gate_not_in_diff(monkeypatch, tmp_path):
    res, gh = _loop_setup(monkeypatch, tmp_path)
    # A finished log: a log still in progress ends the loop before any LLM call (#4339).
    gh.logs["9001"] = "Meta checks\tRun bin/check-other\t2026-10-11T09:30:00Z failed\n"
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, _OwnDiffGit([]), gh, llm, failed=NAMES_4202,
             res=res, commit=("",))
    assert len(llm.calls) == 1
    assert "a human must patch" not in _trail_text(gh)
    assert r.out[1].exit_code != 0


def test_ci_fix_loop_runs_and_logs_when_plan_rows_unreadable(monkeypatch, tmp_path):
    res, gh = _loop_setup(monkeypatch, tmp_path)
    monkeypatch.setattr(cifix, "PLAN_CHECKS_BLOCK", tmp_path / "missing")
    # A finished log: a log still in progress ends the loop before any LLM call (#4339).
    gh.logs["9001"] = "Meta checks\tRun bin/check-other\t2026-10-11T09:30:00Z failed\n"
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, _OwnDiffGit([GATE]), gh, llm, failed=NAMES_4202,
             res=res, commit=("",))
    assert len(llm.calls) == 1
    assert "a human must patch" not in _trail_text(gh)
    assert r.out[1].exit_code != 0
    assert _has(r.lines, "could not read the plan rows")


# ---------------------------------------------------------------------------
# Fixer reply in the survivor comment
# ---------------------------------------------------------------------------

def test_keep_reply_keeps_4202_reply_whole_and_caps_long_reply():
    reply = "d" * (1_804 - len("+exit 0")) + "+exit 0"
    assert len(reply) == 1_804
    replies: list = []
    runner._keep_reply(replies, 1, "no-change", reply)
    attempt, result, block = replies[0]
    assert (attempt, result) == (1, "no-change")
    assert reply in block
    assert "truncated" not in block

    replies = []
    runner._keep_reply(replies, 2, "no-change", "a" * 6_500 + "z" * 500)
    block = replies[0][2]
    assert len(block) < 6_200
    assert "z" not in block
    assert "(truncated)" in block

    replies = []
    for empty in (None, "   "):
        runner._keep_reply(replies, 3, "no-change", empty)
    assert replies == []


def test_keep_reply_redacts_before_quoting(monkeypatch):
    monkeypatch.setattr(runner, "_redact", lambda s: s.replace("SECRET", "[R]"))
    replies: list = []
    runner._keep_reply(replies, 1, "no-change", "token SECRET here")
    block = replies[0][2]
    assert "[R]" in block
    assert "SECRET" not in block


def test_quote_proposal_fence_outgrows_tildes_in_reply():
    quoted = cifix_ship.quote_proposal("before\n~~~\nafter", lambda s: s)
    assert quoted.splitlines()[0] == "~~~~"
    assert quoted.splitlines()[-1] == "~~~~"
    plain = cifix_ship.quote_proposal("no tildes here", lambda s: s)
    assert plain == "~~~\nno tildes here\n~~~"


def test_survivor_comment_default_output_unchanged():
    expected = ('- Meta checks\n- attempt 1: no-change\n'
                'A human needs to look at these before merging.\n\n<!-- ci-fix-survivor -->')
    args = (["Meta checks"], ["attempt 1: no-change"], False)
    assert cifix.survivor_comment(*args) == expected
    assert cifix.survivor_comment(*args, replies=()) == expected


def test_survivor_comment_quotes_last_three_replies():
    replies = [(n, "no-change", f"block-{n}") for n in range(1, 5)]
    body = cifix.survivor_comment(["PHPUnit"], [], False, replies=replies)
    heading = "### Fixer reply (no fix shipped)"
    assert body.count(heading) == 1
    assert body.index("A human needs to look at these before merging.") < body.index(heading)
    assert "block-1" not in body
    assert "Attempt 1 ended" not in body
    for n in (2, 3, 4):
        assert f"Attempt {n} ended no-change." in body
        assert f"block-{n}" in body


FIXER_REPLY = "Diagnosis: the gate rejects the new spec.\n+exit 0"


class _ReplyLlm(ScriptedLlm):
    def call_tooled(self, purpose, model, prompt, **kw):
        super().call_tooled(purpose, model, prompt, **kw)
        return FIXER_REPLY


class _GateEditGit(CiFixGit):
    """The fix commit touches a gate-owned file; the PR diff itself touches none."""

    def changed_files(self, ref):
        return ["bin/check-x"] if ref.endswith("^") else []


def test_ci_fix_loop_carries_no_change_reply(monkeypatch, tmp_path):
    gh, llm = MetaLogGh(), _ReplyLlm()
    _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, failed=["PHPUnit"], commit=("", ""),
         live_watch=CiOutcome(8, ["PHPUnit"], "still red"))
    body = _trail_text(gh)
    assert FIXER_REPLY in body
    assert "ended no-change" in body


class _GateTestEditGit(CiFixGit):
    """The fix commit edits a gate self-test; the PR diff itself touches none."""

    def changed_files(self, ref):
        return ["bin/test-check-foo"] if ref.endswith("^") else []


def test_ci_fix_loop_refuses_fix_commit_editing_gate_test_harness(monkeypatch, tmp_path):
    git, gh, llm = _GateTestEditGit(), MetaLogGh(), _ReplyLlm()
    _run(monkeypatch, tmp_path, git, gh, llm, failed=["PHPUnit"], commit=("b" * 40,))
    assert "error:gate-path-edit" in _trail_text(gh)
    assert git.pushes == 0


def test_ci_fix_loop_carries_gate_path_edit_reply(monkeypatch, tmp_path):
    git, gh, llm = _GateEditGit(), MetaLogGh(), _ReplyLlm()
    _run(monkeypatch, tmp_path, git, gh, llm, failed=["PHPUnit"], commit=("b" * 40,))
    body = _trail_text(gh)
    assert FIXER_REPLY in body
    assert "ended error:gate-path-edit" in body
    assert git.pushes == 0


class _PlanEditThenFailLlm(ScriptedLlm):
    """Writes a row note and edits the plan, then the same attempt dies."""

    def __init__(self, plan_file):
        super().__init__()
        self.plan_file = plan_file

    def call_tooled(self, purpose, model, prompt, **kw):
        super().call_tooled(purpose, model, prompt, **kw)
        (Path(kw["add_dirs"][0]) / cifix_plan.ROW_NOTE).write_text("row 7 needs a new match\n")
        self.plan_file.write_text(self.plan_file.read_text() + "fixer plan line\n")
        raise HarnessError("llm-timeout", "timed out")


def test_ci_fix_loop_keeps_plan_row_change_when_attempt_fails(monkeypatch, tmp_path):
    res, gh = _loop_setup(monkeypatch, tmp_path)
    gh.logs["9001"] = "Meta checks\tRun bin/check-other\t2026-10-11T09:30:00Z failed\n"
    plan_file = Path(res.plan.path)
    original = plan_file.read_bytes()
    llm = _PlanEditThenFailLlm(plan_file)
    _run(monkeypatch, tmp_path, _OwnDiffGit([]), gh, llm, failed=["Meta checks"], res=res)
    assert len(llm.calls) == 1
    body = _trail_text(gh)
    assert "### Plan row change needed" in body
    assert "row 7 needs a new match" in body
    assert "plan row edit reverted: attempt stopped at llm" in body
    assert "+fixer plan line" in body
    assert plan_file.read_bytes() == original

