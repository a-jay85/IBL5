"""ci-fix skips a red that phase 2 pinned on a gate file the PR itself changes
(backlog#2010), and the survivor comment quotes each no-fix attempt's reply."""
from __future__ import annotations

import types

import runner
from harness import cifix
from harness.ciwatch import CiOutcome
from harness.state import RunResult, TerminalState

from test_cifix_ship import (META_CHECKS_ROW, CiFixGit, MetaLogGh, ScriptedLlm, _has,
                             _run, _trail_text)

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
    assert cifix.gate_for_recorded("test-check-X", ["bin/check-X"]) == "bin/check-X"
    assert cifix.gate_for_recorded("check-X", ["bin/check-X"]) == "bin/check-X"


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
    longer = PLAN_ROW.replace(GATE_HARNESS,
                              "bin/check-replay-spec-registry-additions-v2") + "\n"
    assert "bin/check-replay-spec-registry-additions-v2" in longer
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
    res = _res("check-a")
    assert _skip(git, res, ["Meta checks"], tmp_path, diff_base="parent-branch") == []
    assert _skip(git, res, ["Meta checks"], tmp_path, diff_base=None) == ["bin/check-a"]
    assert git.bases == ["parent-branch", "origin/master"]


def test_own_gate_skip_fails_open_on_read_error_or_deleted_gate(tmp_path):
    broken = _DiffGit(error=OSError("git is gone"))
    assert _skip(broken, _res("check-a"), ["Meta checks"], tmp_path) == []
    # In the diff, with no file under the worktree: the PR deleted the gate.
    deleted = _DiffGit({"origin/master": ["bin/check-a"]})
    assert _skip(deleted, _res("check-a"), ["Meta checks"], tmp_path) == []
    # No phase-2 record, or Meta checks green: the helper reads no git state.
    forbidden = _DiffGit(error=AssertionError("git state was read"))
    assert _skip(forbidden, _res(), ["Meta checks"], tmp_path) == []
    assert _skip(forbidden, _res("check-a"), ["PHPUnit"], tmp_path) == []
    assert forbidden.bases == []


def test_own_gate_skip_defers_to_parseable_meta_log(tmp_path):
    _make_gate(tmp_path, "bin/check-a")
    git = _DiffGit({"origin/master": ["bin/check-a"]})
    log_path = tmp_path / "out" / "ci-fix-meta-skip" / "Meta-checks.log"
    log_path.parent.mkdir(parents=True)
    log_path.write_text("Meta checks\tRun bin/check-other\t2026-10-11T09:30:00Z failed\n")
    assert _skip(git, _res("check-a"), ["Meta checks"], tmp_path) == []
    log_path.write_text("job 123 is still in progress\n")
    assert _skip(git, _res("check-a"), ["Meta checks"], tmp_path) == ["bin/check-a"]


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


def test_ci_fix_loop_runs_when_gate_not_in_diff(monkeypatch, tmp_path):
    res, gh = _loop_setup(monkeypatch, tmp_path)
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, _OwnDiffGit([]), gh, llm, failed=NAMES_4202,
             res=res, commit=("",))
    assert len(llm.calls) == 1
    assert "a human must patch" not in _trail_text(gh)
    assert r.out[1].exit_code != 0
