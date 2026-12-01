"""Unit tests for harness.netretry: signatures, budget, latch, landed, call_rc."""
from __future__ import annotations

import logging
import time
from types import SimpleNamespace

import pytest

from harness import netretry
from harness.state import HarnessError


class Flaky:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        o = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(o, BaseException):
            raise o
        return o


def err(text, kind="gh"):
    return HarnessError(kind, f"gh pr create: {text}", output=text)


@pytest.fixture
def sleeps(monkeypatch):
    recorded = []
    monkeypatch.setattr(netretry.time, "sleep", recorded.append)
    return recorded


EOF_SAMPLES = [
    'Post "https://api.github.com/graphql": EOF',
    'Get "https://api.github.com/repos/o/r/pulls/1": EOF',
]


@pytest.mark.parametrize("text", list(netretry.TRANSIENT_MARKERS) + EOF_SAMPLES)
def test_each_transient_signature_fails_once_then_succeeds(text, sleeps):
    f = Flaky([err(text), "ok"])
    assert netretry.call(f, label="x") == "ok"
    assert f.calls == 2
    assert sleeps == [5.0]


def test_non_transient_error_raises_after_one_attempt(sleeps):
    first = err("HTTP 422: Unprocessable Entity")
    f = Flaky([first, "ok"])
    with pytest.raises(HarnessError) as ei:
        netretry.call(f, label="x")
    assert ei.value is first
    assert f.calls == 1
    assert sleeps == []


def test_bare_could_not_read_remote_is_not_retried(sleeps):
    f = Flaky([err("fatal: Could not read from remote repository."), "ok"])
    with pytest.raises(HarnessError):
        netretry.call(f, label="x")
    assert f.calls == 1
    assert sleeps == []


def test_could_not_resolve_host_is_not_retried(sleeps):
    f = Flaky([err("ssh: Could not resolve hostname github.com"), "ok"])
    with pytest.raises(HarnessError):
        netretry.call(f, label="x")
    assert f.calls == 1
    assert sleeps == []


@pytest.mark.parametrize("text", [
    "unexpected EOF", "EOF", 'Post "https://api.github.com/graphql": unexpected EOF',
])
def test_bare_eof_is_not_retried(text, sleeps):
    f = Flaky([err(text), "ok"])
    with pytest.raises(HarnessError):
        netretry.call(f, label="x")
    assert f.calls == 1
    assert sleeps == []


def test_persistent_transient_makes_four_attempts_and_reraises_original(sleeps):
    first = err("kex_exchange_identification: read: Connection reset by peer")
    f = Flaky([first])
    with pytest.raises(HarnessError) as ei:
        netretry.call(f, label="x")
    assert ei.value is first
    assert ei.value.kind == "gh"
    assert f.calls == 4
    assert sleeps == [5.0, 20.0, 60.0]


def test_harness_timeout_is_not_retried(sleeps):
    f = Flaky([HarnessError("gh", "gh pr view: exceeded 60s (Operation timed out)"), "ok"])
    with pytest.raises(HarnessError):
        netretry.call(f, label="x")
    assert f.calls == 1


def test_local_gate_kind_is_not_retried(sleeps):
    f = Flaky([HarnessError("local-gate", "hook said Connection reset by peer"), "ok"])
    with pytest.raises(HarnessError):
        netretry.call(f, label="x")
    assert f.calls == 1


def test_outage_latch_makes_next_call_single_attempt(sleeps):
    with pytest.raises(HarnessError):
        netretry.call(Flaky([err("Connection timed out")]), label="x")
    f = Flaky([err("Connection timed out"), "ok"])
    with pytest.raises(HarnessError):
        netretry.call(f, label="x")
    assert f.calls == 1
    assert sleeps == [5.0, 20.0, 60.0]


def test_outage_latch_expires_after_window(sleeps, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(netretry.time, "monotonic", lambda: clock[0])
    with pytest.raises(HarnessError):
        netretry.call(Flaky([err("Connection timed out")]), label="x")
    clock[0] = 301.0
    f = Flaky([err("Connection timed out"), "ok"])
    assert netretry.call(f, label="x") == "ok"
    assert sleeps == [5.0, 20.0, 60.0, 5.0]


def test_landed_true_returns_value_without_reattempt(sleeps):
    f = Flaky([err("Connection timed out"), "ok"])
    assert netretry.call(f, label="x", landed=lambda: (True, 77)) == 77
    assert f.calls == 1
    assert sleeps == []


def test_landed_false_then_retry_succeeds(sleeps):
    seen = []

    def landed():
        seen.append(1)
        return False, None

    f = Flaky([err("Connection timed out"), "ok"])
    assert netretry.call(f, label="x", landed=landed) == "ok"
    assert len(seen) == 1
    assert f.calls == 2


def test_landed_raising_reraises_original_error(sleeps):
    first = err("Connection timed out")

    def landed():
        raise RuntimeError("boom")

    f = Flaky([first, "ok"])
    with pytest.raises(HarnessError) as ei:
        netretry.call(f, label="x", landed=landed)
    assert ei.value is first
    assert f.calls == 1
    assert sleeps == []


def test_landed_checked_after_final_attempt(sleeps):
    answers = iter([(False, None)] * 3 + [(True, "ok")])
    f = Flaky([err("Connection timed out")])
    assert netretry.call(f, label="x", landed=lambda: next(answers)) == "ok"
    assert f.calls == 4
    assert not netretry.outage_latched()


def test_retry_log_names_label_marker_attempt_delay(sleeps, caplog):
    caplog.set_level(logging.WARNING, logger="harness.netretry")
    body = "SECRET-REQUEST-BODY"
    f = Flaky([err("TLS handshake timeout"), "ok"])
    netretry.call(lambda: (body, f())[1], label="gh pr comment")
    msgs = [r.getMessage() for r in caplog.records if r.name == "harness.netretry"]
    assert len(msgs) == 1
    for needle in ("gh pr comment", "TLS handshake timeout", "retry 1/3", "5s"):
        assert needle in msgs[0]
    assert body not in msgs[0]


def test_sleep_resolved_at_call_time(monkeypatch):
    got = []
    monkeypatch.setattr(time, "sleep", got.append)
    netretry.call(Flaky([err("Connection timed out"), "ok"]), label="x")
    assert got == [5.0]


def _rc(code, stderr=""):
    return SimpleNamespace(returncode=code, stdout="", stderr=stderr)


def test_call_rc_retries_transient_returncode_then_returns_success(sleeps):
    ok = _rc(0)
    f = Flaky([_rc(128, "kex_exchange_identification: read: Connection reset by peer"), ok])
    assert netretry.call_rc(f, label="x") is ok
    assert sleeps == [5.0]


def test_call_rc_non_transient_returns_first_result(sleeps):
    bad = _rc(128, "fatal: repository not found")
    f = Flaky([bad, _rc(0)])
    assert netretry.call_rc(f, label="x") is bad
    assert f.calls == 1
    assert sleeps == []


def test_call_rc_exhaustion_returns_last_failure_and_latches(sleeps):
    f = Flaky([_rc(128, "Connection timed out")])
    r = netretry.call_rc(f, label="x")
    assert r.returncode == 128
    assert f.calls == 4
    assert sleeps == [5.0, 20.0, 60.0]
    assert netretry.outage_latched()


@pytest.mark.parametrize("args", [
    ["repo", "view"], ["pr", "view", "1", "--json", "x"], ["pr", "list", "--head", "b"],
    ["pr", "checks", "1"], ["issue", "list"], ["run", "view", "9"], ["run", "list"],
    ["pr", "edit", "1", "--add-label", "x"], ["pr", "merge", "1", "--auto", "--squash"],
    ["api", "repos/o/r/pulls/1/comments"], ["api", "repos/o/r", "--paginate"],
])
def test_gh_retry_safe_allows(args):
    assert netretry.gh_retry_safe(args)


@pytest.mark.parametrize("args", [
    ["pr", "create"], ["pr", "comment", "1", "--body", "x"], ["issue", "create"],
    ["label", "create", "x"],
    ["api", "repos/o/r/pulls/1/reviews", "--method", "POST", "--input", "-"],
    ["api", "-XPOST", "repos/o/r"], ["api", "graphql", "-f", "query=..."],
    ["api", "repos/o/r", "-F", "a=1"], ["api", "repos/o/r", "--method=PATCH"],
])
def test_gh_retry_safe_rejects(args):
    assert not netretry.gh_retry_safe(args)


RATE = "GraphQL: API rate limit already exceeded for user ID 10329097."


def rl_err():
    return HarnessError("gh", "gh pr create --title: " + RATE)


def test_match_rate_limit_matches_graphql_and_rest_shapes():
    assert netretry.match_rate_limit(RATE)
    assert netretry.match_rate_limit("API rate limit exceeded for installation ID 7.")
    assert netretry.match_rate_limit("You have exceeded a secondary rate limit.") is None
    assert netretry.match_rate_limit("HTTP 422: Unprocessable Entity") is None
    assert netretry.match_rate_limit('Post "https://api.github.com/graphql": EOF') is None


def test_call_rate_limited_probe_fails_twice_then_retries_once():
    fn = Flaky([rl_err(), "ok"])
    probe = Flaky([rl_err(), rl_err(), "ok"])
    recorded = []
    out = netretry.call_rate_limited(fn, label="t", landed=lambda: (False, None),
                                     probe=probe, sleep=recorded.append)
    assert out == "ok"
    assert fn.calls == 2
    assert probe.calls == 3
    assert recorded == [60.0, 60.0, 60.0]


@pytest.mark.parametrize("max_wait,expected", [
    (180.0, [60.0, 60.0, 60.0]),
    (150.0, [60.0, 60.0, 30.0]),
    (0.0, []),
])
def test_call_rate_limited_probe_never_clears_raises_at_budget(max_wait, expected):
    fn = Flaky([rl_err(), "ok"])
    probe = Flaky([rl_err()])
    recorded = []
    with pytest.raises(HarnessError) as ei:
        netretry.call_rate_limited(fn, label="t", landed=lambda: (False, None),
                                   probe=probe, sleep=recorded.append, max_wait=max_wait)
    assert recorded == expected
    assert probe.calls == len(expected)
    assert fn.calls == 1
    for needle in ("API rate limit already exceeded", "GitHub API rate limit",
                   f"{max_wait:.0f}s bound", "probe still rate limited",
                   "so it was not retried"):
        assert needle in ei.value.detail


def test_call_rate_limited_default_budget_is_one_hour_of_60s_steps():
    probe = Flaky([rl_err()])
    recorded = []
    with pytest.raises(HarnessError) as ei:
        netretry.call_rate_limited(Flaky([rl_err()]), label="t",
                                   landed=lambda: (False, None),
                                   probe=probe, sleep=recorded.append)
    assert len(recorded) == 60
    assert set(recorded) == {60.0}
    assert sum(recorded) == 3600.0
    assert "3600s bound" in ei.value.detail


def test_call_rate_limited_probe_other_error_keeps_waiting():
    bad_gateway = HarnessError("gh", "HTTP 502: Bad Gateway")
    fn = Flaky([rl_err(), "ok"])
    recorded = []
    out = netretry.call_rate_limited(fn, label="t", landed=lambda: (False, None),
                                     probe=Flaky([bad_gateway, "ok"]),
                                     sleep=recorded.append)
    assert out == "ok"
    assert recorded == [60.0, 60.0]
    assert fn.calls == 2

    with pytest.raises(HarnessError) as ei:
        netretry.call_rate_limited(Flaky([rl_err()]), label="t",
                                   landed=lambda: (False, None),
                                   probe=Flaky([bad_gateway]),
                                   sleep=recorded.append, max_wait=120.0)
    assert "last probe error: HTTP 502: Bad Gateway" in ei.value.detail


def test_call_rate_limited_ignores_and_never_trips_outage_latch():
    """A tripped latch does not block the wait. A `_trip_latch();` call added
    before the "probe cleared" log line turns the last assertion red."""
    netretry._trip_latch()
    fn = Flaky([rl_err()])
    recorded = []
    kw = dict(label="t", landed=lambda: (False, None), probe=Flaky(["ok"]),
              sleep=recorded.append)
    with pytest.raises(HarnessError) as ei:
        netretry.call_rate_limited(fn, **kw)
    assert fn.calls == 2
    assert recorded == [60.0]
    assert "gave up after one retry" in ei.value.detail
    netretry.reset_outage_latch()
    with pytest.raises(HarnessError):
        netretry.call_rate_limited(Flaky([rl_err()]), **kw)
    assert netretry.outage_latched() is False


def test_call_rate_limited_non_rate_limit_error_is_untouched():
    boom = HarnessError("gh", "HTTP 422: Unprocessable Entity")
    fn = Flaky([boom])
    probes = []
    recorded = []

    def probe():
        probes.append(1)

    with pytest.raises(HarnessError) as ei:
        netretry.call_rate_limited(fn, label="t", landed=lambda: (False, None),
                                   probe=probe, sleep=recorded.append)
    assert ei.value is boom
    assert probes == []
    assert recorded == []
    assert fn.calls == 1


@pytest.mark.parametrize("kind", ["subprocess-timeout", "precommit-hang"])
def test_subprocess_timeout_is_never_retried(kind, sleeps):
    calls = []

    def fn():
        calls.append(1)
        raise HarnessError(kind, "step 'git fetch' timed out after 600s",
                           output="ssh: connect to host github.com port 22: Operation timed out")

    with pytest.raises(HarnessError):
        netretry.call(fn, label="git fetch")
    assert len(calls) == 1
    assert sleeps == []
