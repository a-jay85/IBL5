"""The review-wait status: the CI watch ends on it, and a CI-fix push starts the review."""
import ast
import os
import re
import subprocess
import threading
import time

import runner
from harness import ciwatch, review_done

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
WAIT_DESC = review_done.REVIEW_WAIT_PREFIX + "checks green; /pr-review has not run on this head"


def _row(name, bucket, description=""):
    return {"name": name, "state": "", "bucket": bucket, "description": description}


def _rows(description, *extra):
    return [_row("Tests and Analysis", "pass"), _row("E2E Tests", "skipping"),
            _row("human-signoff", "fail"),
            _row("All checks settled", "pending", description), *extra]


def test_review_wait_only_true_when_only_review_pending():
    assert ciwatch.review_wait_only(_rows(WAIT_DESC)) is True


def test_review_wait_only_true_on_hold_prefix():
    assert ciwatch.review_wait_only(_rows("REVIEW-HOLD: /pr-review degraded")) is True


def test_review_wait_only_false_when_other_check_pending():
    assert ciwatch.review_wait_only(_rows(WAIT_DESC, _row("Meta checks", "pending"))) is False
    assert ciwatch.review_wait_only(_rows(WAIT_DESC, _row("Meta checks", "fail"))) is False
    assert ciwatch.review_wait_only(_rows(WAIT_DESC, _row("Meta checks", "cancel"))) is False
    assert ciwatch.review_wait_only(_rows(WAIT_DESC, _row("Meta checks", "odd"))) is False


def test_review_wait_only_false_on_running_desc():
    assert ciwatch.review_wait_only(_rows("WAIT: checks still running: E2E Tests")) is False


def test_review_wait_only_false_near_miss_prefix():
    for description in ("REVIEW-WAITING x", "review-wait: x", "", "x REVIEW-WAIT: y"):
        assert ciwatch.review_wait_only(_rows(description)) is False, description


def test_review_wait_only_false_on_none_rows():
    assert ciwatch.review_wait_only(None) is False
    assert ciwatch.review_wait_only([]) is False
    assert ciwatch.review_wait_only([_row("Meta checks", "pass")]) is False
    settled = [_row("All checks settled", "pass", WAIT_DESC)]
    assert ciwatch.review_wait_only(settled) is False


class _NeverExits:
    """A `gh pr checks --watch` that runs until something terminates it."""
    returncode = None

    def __init__(self):
        self.gone = threading.Event()

    def communicate(self, timeout=None):
        if not self.gone.wait(min(timeout or 0.2, 0.2)):
            raise subprocess.TimeoutExpired("gh", timeout or 0)
        self.returncode = -15
        return "", ""

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def terminate(self):
        self.gone.set()

    kill = terminate


def test_watch_thread_ends_success_on_review_wait(monkeypatch, tmp_path):
    proc = _NeverExits()
    monkeypatch.setattr(ciwatch, "REVIEW_WAIT_PROBE_SECS", 0)
    monkeypatch.setattr(ciwatch, "snapshot_checks", lambda wt, pr, timeout=60: _rows(WAIT_DESC))
    monkeypatch.setattr(ciwatch.subprocess, "Popen", lambda *a, **k: proc)
    bg = ciwatch.start_background_watch(str(tmp_path), 7, "a" * 40, str(tmp_path), timeout=60)
    assert bg.done.wait(5), "the watch is still running on a review wait"
    assert bg.status == "success"
    assert bg.evidence == f"checks green; All checks settled waits on /pr-review: {WAIT_DESC}"
    assert proc.gone.is_set(), "the watch process was left running"


def test_watch_thread_keeps_waiting_while_a_check_runs(monkeypatch, tmp_path):
    proc = _NeverExits()
    monkeypatch.setattr(ciwatch, "REVIEW_WAIT_PROBE_SECS", 0)
    monkeypatch.setattr(ciwatch, "snapshot_checks", lambda wt, pr, timeout=60: _rows(
        "WAIT: checks still running: Meta checks", _row("Meta checks", "pending")))
    monkeypatch.setattr(ciwatch.subprocess, "Popen", lambda *a, **k: proc)
    bg = ciwatch.start_background_watch(str(tmp_path), 7, "a" * 40, str(tmp_path), timeout=60)
    assert not bg.done.wait(1)
    ciwatch.reap_background_watch(bg, join_timeout=2)


def test_watch_live_ends_success_on_review_wait(monkeypatch):
    monkeypatch.setattr(ciwatch, "settled_failures", lambda wt, pr: [])
    monkeypatch.setattr(ciwatch, "snapshot_checks", lambda wt, pr, timeout=60: _rows(WAIT_DESC))
    clock = [1000.0]
    monkeypatch.setattr(ciwatch, "time", type("T", (), {
        "time": staticmethod(lambda: clock[0]), "sleep": staticmethod(lambda s: None)}))
    calls = []

    def run(cmd, **kw):
        calls.append(kw["timeout"])
        clock[0] += kw["timeout"]
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(ciwatch.subprocess, "run", run)
    out = ciwatch.watch_live(".", 7, timeout=5400)
    assert (out.exit_code, out.failed) == (0, [])
    assert "waits on /pr-review" in out.evidence
    assert calls == [ciwatch.REVIEW_WAIT_PROBE_SECS]


def _gate(monkeypatch, state):
    monkeypatch.setattr(review_done, "gate_state",
                        lambda gh, pr, log: {"state": state, "why": "because"})


def test_start_review_after_fix_fires_on_wait(monkeypatch):
    _gate(monkeypatch, "wait")
    fired, lines = [], []
    runner._start_review_after_fix(None, 42, lines.append,
                                   popen=lambda argv, **kw: fired.append((argv, kw)))
    assert [argv for argv, _ in fired] == [[str(runner._MAIN_ROOT / "bin/pr-review-now"), "42"]]
    assert fired[0][1]["start_new_session"] is True
    assert fired[0][1]["cwd"] == runner._MAIN_ROOT
    assert lines == ["phase7 review start: wait (because)"]


def test_start_review_after_fix_skips_on_pass(monkeypatch):
    _gate(monkeypatch, "pass")
    fired = []
    runner._start_review_after_fix(None, 42, lambda m: None, popen=lambda *a, **k: fired.append(a))
    assert fired == []


def test_start_review_after_fix_skips_on_hold(monkeypatch):
    _gate(monkeypatch, "hold")
    fired, lines = [], []
    runner._start_review_after_fix(None, 42, lines.append, popen=lambda *a, **k: fired.append(a))
    assert fired == []
    assert lines == ["phase7 review start: hold (because)"]


def test_start_review_after_fix_never_raises(monkeypatch):
    _gate(monkeypatch, "wait")
    lines = []

    def boom(*a, **k):
        raise OSError("no such file")

    runner._start_review_after_fix(None, 42, lines.append, popen=boom)
    assert lines == ["phase7 review start: failed (OSError: no such file)"]


def test_ci_fix_loop_calls_start_review_after_push():
    with open(runner.__file__) as fh:
        tree = ast.parse(fh.read())
    loop = next(n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == "_ci_fix_loop")
    calls = sorted((n.lineno, n.func.id) for n in ast.walk(loop)
                   if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                   and n.func.id in ("_push_with_gate_fix", "_start_review_after_fix"))
    names = [name for _, name in calls]
    assert names.count("_push_with_gate_fix") >= 2
    for i, name in enumerate(names):
        if name == "_push_with_gate_fix":
            assert names[i + 1:i + 2] == ["_start_review_after_fix"], \
                f"the push at line {calls[i][0]} starts no review"


def test_prefix_literals_match_consumers():
    assert review_done.REVIEW_WAIT_PREFIX == "REVIEW-WAIT: "
    assert review_done.REVIEW_HOLD_PREFIX == "REVIEW-HOLD: "
    with open(os.path.join(REPO, "bin/merge-line-select")) as fh:
        pattern = re.search(r'test\("(\^REVIEW-[^"]*)"\)', fh.read()).group(1)
    for prefix in (review_done.REVIEW_WAIT_PREFIX, review_done.REVIEW_HOLD_PREFIX):
        assert re.match(pattern, prefix + "x")
        assert not re.match(pattern, prefix.rstrip(" "))
    with open(os.path.join(REPO, "bin/review-late-push-starter")) as fh:
        starter = fh.read()
    assert f'"{review_done.REVIEW_WAIT_PREFIX}"*)' in starter
