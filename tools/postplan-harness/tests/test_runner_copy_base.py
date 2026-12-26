"""Phase 2 PR-writer inputs: a stacked branch's commit message, title and summary come from
the diff against its declared parent (backlog#2386); everything arming reads stays on master."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import armable, conformance, llm_calls, merge_danger
from harness.adapters.gitad import MASTER_REVIEW_BASE, ReviewBase
from harness.adapters.llm import FixtureLlm
from harness.classify import classify
from harness.state import HarnessError, TerminalState, UsageLedger

# Replay runs reach fidelity's procedure lookup; see tests/conftest.py.
pytestmark = pytest.mark.usefixtures("stub_ambient_git_show")

PARENT_PATH = "ibl5/classes/Foo.php"
CHILD_PATH = "bin/child-tool"


def _new_file(path, line):
    return (f"diff --git a/{path} b/{path}\n"
            "new file mode 100644\n"
            "--- /dev/null\n"
            f"+++ b/{path}\n"
            "@@ -0,0 +1 @@\n"
            f"+{line}\n")


MASTER_DIFF = _new_file(PARENT_PATH, "<?php echo 1;") + _new_file(CHILD_PATH, "#!/bin/sh")
WRITER_DIFF = _new_file(CHILD_PATH, "#!/bin/sh")

SUMMARY = "## Summary\n- Adds a child tool. It prints one line.\n"


def _copy(summary=SUMMARY):
    return {"type": "feat", "title": "feat: add child tool",
            "commit_subject": "feat: add child tool", "summary_md": summary}


def _canned(summary=SUMMARY):
    return {"pr-copy": _copy(summary), "review-agent-a": [], "review-agent-b": [],
            "review-agent-d": [], "security-audit": [], "manual-classify": []}


def _fixture(**over):
    fx = {
        "slug": "copy-base-test",
        "diff": MASTER_DIFF,
        "pr_meta": None,
        "labels": [],
        "final_state": "OPEN",
        "checks_outcome": {"exit": 0, "failed": []},
        "verify": {"phpunit": "OK (1 test)", "phpstan": "[OK] No errors"},
        "plan_content": "# Synthetic plan\n\nBody.\n",
    }
    fx.update(over)
    return fx


def _stacked_fixture(**over):
    """The master diff holds parent and child; the writer diff holds only the child."""
    keys = {"copy_base_parent": "parent", "writer_diff": WRITER_DIFF,
            "writer_files": [CHILD_PATH], "writer_modified": [CHILD_PATH]}
    keys.update(over)
    return _fixture(**keys)


def _run(fx, monkeypatch, summary=SUMMARY):
    """One replay run. Returns (result, recorded pr-copy prompts, commit messages, actions)."""
    prompts: list[str] = []
    commits: list[str] = []
    real_prompt = llm_calls.pr_copy_prompt

    def wrapper(*a, **k):
        out = real_prompt(*a, **k)
        prompts.append(out)
        return out

    class _Git(runner.ReplayGit):
        def commit_all(self, message: str) -> str:
            commits.append(message)
            return super().commit_all(message)

    monkeypatch.setattr(llm_calls, "pr_copy_prompt", wrapper)
    monkeypatch.setattr(runner, "ReplayGit", _Git)
    out = tempfile.mkdtemp()
    res = runner.run(fx, out, FixtureLlm(UsageLedger(), _canned(summary)), mode="replay")
    monkeypatch.undo()
    assert res.terminal != TerminalState.FAILED, res.error
    with open(os.path.join(out, "actions.jsonl")) as fh:
        actions = [json.loads(line) for line in fh if line.strip()]
    return res, prompts, commits, actions


def test_unstacked_writer_inputs_pinned(monkeypatch):
    """Unstacked: the pr-copy prompt and the commit message match the pre-change code."""
    _res, prompts, commits, _actions = _run(_fixture(), monkeypatch)
    assert len(prompts) == 1
    digest = hashlib.sha256((prompts[0] + "\x00" + commits[0]).encode()).hexdigest()
    assert digest == "7c770514a1a5c9fb9671ebd9941ec909bff7cbeb8ff47c36fecebb8c40ab674b"


def test_replay_copy_base_keys():
    plain = runner.ReplayGit({"diff": MASTER_DIFF})
    assert plain.copy_base() == MASTER_REVIEW_BASE
    assert plain.diff_vs_base("replay-copy-base") == MASTER_DIFF
    keyed = runner.ReplayGit(_stacked_fixture())
    ref = keyed.copy_base().ref
    assert keyed.diff_vs_base(ref) == WRITER_DIFF
    assert keyed.changed_files(ref) == [CHILD_PATH]
    assert keyed.modified_files(ref) == [CHILD_PATH]
    assert keyed.diff_vs_base() == MASTER_DIFF


class _FakeGit:
    def __init__(self, diff="", error=None):
        self._diff, self._error = diff, error

    def copy_base(self):
        return ReviewBase("abc", "parent")

    def diff_vs_base(self, base="origin/master"):
        assert base == "abc"
        if self._error:
            raise self._error
        return self._diff


def _inputs():
    files = [PARENT_PATH, CHILD_PATH]
    return classify(files, MASTER_DIFF, []), files, MASTER_DIFF


def _assert_master(out, cls, files, diff):
    assert out[0] == MASTER_REVIEW_BASE
    assert out[1] is cls
    assert out[2] is files
    assert out[3] is diff


def test_copy_inputs_unstacked_returns_same_objects():
    cls, files, diff = _inputs()
    git = types.SimpleNamespace(copy_base=lambda: MASTER_REVIEW_BASE)
    _assert_master(runner._copy_inputs(git, cls, files, diff, [].append), cls, files, diff)


def test_copy_inputs_double_without_copy_base_is_master():
    cls, files, diff = _inputs()
    out = runner._copy_inputs(types.SimpleNamespace(), cls, files, diff, [].append)
    _assert_master(out, cls, files, diff)


def test_copy_inputs_empty_child_diff_falls_back():
    cls, files, diff = _inputs()
    logs = []
    _assert_master(runner._copy_inputs(_FakeGit(diff=""), cls, files, diff, logs.append),
                   cls, files, diff)
    assert any("empty diff" in line for line in logs)


def test_copy_inputs_git_error_falls_back():
    cls, files, diff = _inputs()
    git = _FakeGit(error=HarnessError("git", "boom"))
    _assert_master(runner._copy_inputs(git, cls, files, diff, [].append), cls, files, diff)


def test_stacked_run_writer_sees_child_diff_only(monkeypatch):
    _res, prompts, _commits, _actions = _run(_stacked_fixture(), monkeypatch)
    assert len(prompts) == 1
    assert CHILD_PATH in prompts[0]
    assert PARENT_PATH not in prompts[0]


def test_stacked_run_truncation_check_uses_writer_diff(monkeypatch):
    """A master diff over the prompt cap must not strip a writer that saw its whole diff."""
    hedge = "The diff was truncated, so this covers only the files shown."
    summary = f"## Summary\n- Adds a child tool. {hedge}\n"
    writer_len = len(classify([CHILD_PATH], WRITER_DIFF, []).filtered_diff)
    master_len = len(classify([PARENT_PATH, CHILD_PATH], MASTER_DIFF, []).filtered_diff)
    assert writer_len < master_len
    monkeypatch.setattr(llm_calls, "PR_COPY_DIFF_CAP", writer_len)
    _res, _prompts, commits, _actions = _run(_stacked_fixture(), monkeypatch, summary=summary)
    assert hedge in commits[0]


def _created(actions):
    [create] = [a for a in actions if a.get("action") == "pr_create"]
    return create


def test_stacked_run_title_not_feat_for_tooling_child(monkeypatch):
    _res, _prompts, commits, actions = _run(_stacked_fixture(), monkeypatch)
    assert not _created(actions)["title"].startswith("feat")
    assert not commits[0].startswith("feat")


def test_stacked_run_body_counts_from_writer_diff(monkeypatch):
    summary = "## Summary\n- 2 files changed\n"
    _res, _prompts, commits, _actions = _run(_stacked_fixture(), monkeypatch, summary=summary)
    assert "- 1 files changed" in commits[0]
    assert "2 files changed" not in commits[0]


def test_stacked_run_classification_stays_master(monkeypatch):
    res, _prompts, _commits, _actions = _run(_stacked_fixture(), monkeypatch)
    assert res.classification.has_gm_visible is True
    assert PARENT_PATH in res.classification.files


def _migration_runs(monkeypatch):
    """(stacked body, unstacked body) over one master diff that adds a schema-dropping
    migration the writer diff lacks."""
    diff = MASTER_DIFF + _new_file("ibl5/migrations/999_drop.sql", "DROP TABLE ibl_x;")
    bodies = []
    for fx in (_stacked_fixture(diff=diff), _fixture(diff=diff)):
        _res, _prompts, _commits, actions = _run(fx, monkeypatch)
        bodies.append(_created(actions)["body"])
    return bodies


def _danger_lines(body):
    return [ln for ln in body.splitlines() if ln.startswith("**Merge danger:**")]


def test_stacked_run_merge_danger_stays_master(monkeypatch):
    stacked, unstacked = _migration_runs(monkeypatch)
    verdict = merge_danger.classify_body(stacked)
    assert verdict != "TWO-WAY"
    assert merge_danger.classify_body(unstacked) == verdict
    assert len(_danger_lines(stacked)) == 1
    assert _danger_lines(stacked) == _danger_lines(unstacked)


def test_stacked_run_pr_body_arming_readers_unchanged(monkeypatch):
    """armable.py turns pr_body into a verdict in three places: manual_testing_verdict,
    dep_numbers and merge_danger.classify_body (condition 18). Each must give the stacked
    body the verdict it gives the unstacked one."""
    stacked, unstacked = _migration_runs(monkeypatch)
    for reader in (armable.manual_testing_verdict, armable.dep_numbers,
                   merge_danger.classify_body):
        assert reader(stacked) == reader(unstacked), reader.__name__


def _section(body, heading):
    """The lines under one `## ` heading, or None when the body has no such heading."""
    out, on, seen = [], False, False
    for ln in body.splitlines():
        if ln.startswith("## "):
            on = ln.strip() == heading
            seen = seen or on
        elif on:
            out.append(ln)
    return "\n".join(out) if seen else None


CHILD_PLAN = f"# Synthetic plan\n\n## Critical Files\n\n- `{CHILD_PATH}` (modified)\n"
EXTRA_PATH = "bin/child-extra"


def _body(fx, monkeypatch, tmp_path):
    """One replay run with CHILD_PLAN on disk. Scope notes skip a plan that has no path,
    and a replay plan built from fixture text has none."""
    plan_file = tmp_path / "plan.md"
    plan_file.write_text(CHILD_PLAN)
    real_locate = runner.locate_plan

    def located(*a, **k):
        info = real_locate(*a, **k)
        info.path = str(plan_file)
        return info

    monkeypatch.setattr(runner, "locate_plan", located)
    _res, _prompts, _commits, actions = _run(fx, monkeypatch)  # _run undoes the patch
    return _created(actions)["body"]


def test_stacked_run_scope_notes_omit_parent_files(monkeypatch, tmp_path):
    """The plan names the only child file, so a parent file is the only possible note."""
    unstacked = _section(_body(_fixture(plan_content=CHILD_PLAN), monkeypatch, tmp_path),
                         "## Unplanned changes")
    assert unstacked is not None and PARENT_PATH in unstacked, "control: master diff has the note"
    stacked = _body(_stacked_fixture(plan_content=CHILD_PLAN), monkeypatch, tmp_path)
    assert PARENT_PATH not in (_section(stacked, "## Unplanned changes") or "")


def test_stacked_run_scope_notes_keep_unplanned_child_file(monkeypatch, tmp_path):
    extra = _new_file(EXTRA_PATH, "#!/bin/sh")
    body = _body(_stacked_fixture(
        plan_content=CHILD_PLAN, diff=MASTER_DIFF + extra, writer_diff=WRITER_DIFF + extra,
        writer_files=[CHILD_PATH, EXTRA_PATH], writer_modified=[]), monkeypatch, tmp_path)
    notes = _section(body, "## Unplanned changes")
    assert notes is not None and EXTRA_PATH in notes
    assert PARENT_PATH not in notes


def _revert_line(body):
    [line] = [ln for ln in body.splitlines() if ln.startswith("**How to revert:**")]
    return line


def test_stacked_run_how_to_revert_ignores_parent_migration(monkeypatch):
    stacked, unstacked = _migration_runs(monkeypatch)
    assert "add a new migration" in _revert_line(unstacked), "control: master diff has it"
    assert "add a new migration" not in _revert_line(stacked)


PHASED_PLAN = ("# Synthetic plan\n\n"
               f"## Phase 1: Edit the class\n\nChange `{PARENT_PATH}`.\n\n"
               f"## Phase 2: Add the tool\n\nAdd `{CHILD_PATH}`.\n")


def test_stacked_run_residual_phases_ignore_parent_files(monkeypatch):
    """A phase whose only cited file the parent changed is residual on the child PR
    (backlog#2748); the phase the child delivered is not."""
    bodies = []
    for fx in (_fixture(plan_content=PHASED_PLAN), _stacked_fixture(plan_content=PHASED_PLAN)):
        # _run ends with monkeypatch.undo(), so pin git ls-files again for each run.
        monkeypatch.setattr(conformance, "_tracked_files",
                            lambda *a, **k: (PARENT_PATH, CHILD_PATH))
        _res, _prompts, _commits, actions = _run(fx, monkeypatch)
        bodies.append(_section(_created(actions)["body"], "## Residual Phases"))
    unstacked, stacked = bodies
    assert unstacked is None, "control: the master diff touches both cited files"
    assert stacked is not None and PARENT_PATH in stacked
    assert CHILD_PATH not in stacked
