"""The review-wait status: the CI watch ends on it, and only a degraded retry starts a review."""
import ast
import os
import re
import subprocess
import threading
import time

import pytest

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


DEGRADED = {"state": "hold", "why": f"1 unanchored; {review_done.DEGRADED_REASON}"}


def _owed(monkeypatch, rd):
    """_live_review_owed with the gate state faked. Returns its record and the real fires."""
    fired = []
    monkeypatch.setattr(review_done, "gate_state", lambda gh, pr, log: rd)
    monkeypatch.setattr(runner.fidelity, "fire_review_owed",
                        lambda *a, **kw: fired.append(kw["live"]) or {"fired": True})
    ro = runner._live_review_owed(None, 42, ".", "m", "body", "a" * 40, ".", lambda m: None)
    return ro, fired


@pytest.mark.parametrize("state,verdict", [
    ("wait", "REVIEW-OWED"), ("pass", "REVIEW-CURRENT"), ("hold", "REVIEW-HELD")])
def test_live_run_leaves_the_review_to_the_starter(monkeypatch, state, verdict):
    ro, fired = _owed(monkeypatch, {"state": state, "why": "because"})
    assert fired == []
    assert (ro["verdict"], ro["fired"]) == (verdict, False)
    assert ("once CI is green" in ro["reason"]) is (state == "wait")


def test_live_run_retries_a_degraded_review(monkeypatch):
    ro, fired = _owed(monkeypatch, DEGRADED)
    assert fired == [True] and ro == {"fired": True}


def test_degraded_reason_comes_from_the_marker():
    tree = "a" * 40
    rd = review_done.marker_verdict(
        tree, [{"tree": tree, "important": 0, "unanchored": 0, "degraded": 1, "fp": None}])
    assert rd["state"] == "hold" and review_done.DEGRADED_REASON in rd["why"]


def test_runner_has_one_live_review_start():
    """Only a degraded retry may start /pr-review from post-plan. A second start would
    review a head before its CI is green."""
    with open(runner.__file__) as fh:
        src = fh.read()
    live = [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute) and n.func.attr == "fire_review_owed"
            and not any(k.arg == "live" and getattr(k.value, "value", None) is False
                        for k in n.keywords)]
    assert len(live) == 1
    assert "bin/pr-review-now\"" not in src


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
    with open(os.path.join(REPO, "bin/post-plan-fleet")) as fh:
        fleet = fh.read()
    assert f'"pending:{review_done.REVIEW_WAIT_PREFIX}"*)' in fleet
    assert review_done.REVIEW_HOLD_PREFIX not in fleet
