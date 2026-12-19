"""Phase 2 PR-writer inputs: a stacked branch's commit message, title and summary come from
the diff against its declared parent (backlog#2386); everything arming reads stays on master."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import llm_calls
from harness.adapters.gitad import MASTER_REVIEW_BASE, ReviewBase
from harness.adapters.llm import FixtureLlm
from harness.state import TerminalState, UsageLedger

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
