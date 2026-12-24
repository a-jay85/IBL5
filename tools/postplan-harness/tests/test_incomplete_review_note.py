"""The PR comment bin/pr-next-step counts when a slim review does not complete."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import runner
from harness.adapters.ghad import LiveGh, RecordingGh
from harness.state import RunResult, TerminalState

HEAD = "a" * 40
CI_HEAD = "b" * 40


class _Gh:
    def __init__(self, error=None):
        self.error, self.posts = error, []

    def post_incomplete_review(self, pr, body):
        if self.error:
            raise self.error
        self.posts.append((pr, body))


def _res(degraded="diff over 250000 bytes", pr=101, ci_head=None, head=HEAD):
    res = RunResult(terminal=TerminalState.FAILED)
    res.pr_number, res.ci_head = pr, ci_head
    res.slim_review = {"degraded": degraded, "head": head}
    return res


def test_incomplete_review_on_a_clean_exit_posts_one_keyed_comment():
    gh = _Gh()
    assert runner._note_incomplete_review(_res(), 0, gh)
    assert gh.posts == [(101, f"<!-- slim-review-incomplete: v1 head={HEAD} -->\n"
                              "The slim review did not complete on this run: diff over 250000 bytes")]


def test_the_ci_head_wins_over_the_reviewed_head():
    gh = _Gh()
    runner._note_incomplete_review(_res(ci_head=CI_HEAD), 0, gh)
    assert f"head={CI_HEAD} -->" in gh.posts[0][1]


def test_an_unreadable_head_still_leaves_a_countable_comment():
    gh = _Gh()
    runner._note_incomplete_review(_res(head=None), 0, gh)
    assert "head=unknown -->" in gh.posts[0][1]


@pytest.mark.parametrize("res,rc", [(_res(degraded=""), 0), (_res(), 1), (_res(), 75), (_res(pr=None), 0)])
def test_no_comment_when_complete_failed_paused_or_without_a_pr(res, rc):
    gh = _Gh()
    assert not runner._note_incomplete_review(res, rc, gh)
    assert gh.posts == []


def test_a_failed_post_never_raises():
    assert not runner._note_incomplete_review(_res(), 0, _Gh(error=RuntimeError("boom")))


def test_a_reason_cannot_break_the_marker():
    gh = _Gh()
    runner._note_incomplete_review(_res(degraded="x -->\n<!-- postplan-failure -->"), 0, gh)
    assert gh.posts[0][1].count("<!--") == 1


@pytest.mark.parametrize("live", [True, False])
def test_main_posts_only_on_a_live_run(monkeypatch, tmp_path, live):
    out, canned, gh = tmp_path / "out", tmp_path / "canned.json", _Gh()
    out.mkdir()
    canned.write_text("{}")
    argv = ["runner.py", "--mode", "isolated", "--worktree", str(tmp_path / "wt"), "--out", str(out)]
    monkeypatch.setattr(sys, "argv", argv + (["--live"] if live else ["--canned", str(canned)]))
    monkeypatch.setattr(runner, "_install_sigterm_handler", lambda: None)
    res = _res()
    res.terminal = TerminalState.SHIPPED_HELD
    monkeypatch.setattr(runner, "run", lambda *a, **k: res)
    monkeypatch.setattr(runner, "LiveGh", lambda *a, **k: gh)
    assert runner.main() == 0
    assert len(gh.posts) == (1 if live else 0)


def test_both_clients_have_the_method(tmp_path):
    rec = RecordingGh(str(tmp_path))
    rec.post_incomplete_review(5, "body")
    live = LiveGh(str(tmp_path), str(tmp_path), "")
    calls = []
    live._gh = lambda *a, **k: calls.append(a) or ""
    live.post_incomplete_review(5, "body")
    assert calls == [("pr", "comment", "5", "--body", "body")]


def test_next_step_script_reads_the_marker_this_run_writes():
    script = Path(__file__).resolve().parents[3] / "bin" / "pr-next-step"
    assert "slim-review-incomplete: v1 head=" in script.read_text()
