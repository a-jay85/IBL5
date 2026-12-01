"""Real-subprocess gh PATH shim: allowlisted reads retry transient failures, and
pr create / pr comment / reviews POST retry only when their effect did not land."""
from __future__ import annotations

import json
import os
import stat
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import netretry
from harness.adapters.ghad import LiveGh
from harness.state import Finding, HarnessError

EOF_MSG = 'Post "https://api.github.com/graphql": EOF'
TLS_MSG = "net/http: TLS handshake timeout"
# Verbatim from /tmp/post-plan-now-gm-digest-league-rules-20261020-143516-68382.log
RATE_MSG = "GraphQL: API rate limit already exceeded for user ID 10329097."
FAKE_NOW = 1_800_000_000.0

SHIM = f"""#!{sys.executable}
import json, os, sys
args = sys.argv[1:]
key = " ".join(args[:2])
with open(os.environ["GH_SHIM_LOG"], "a") as f:
    f.write(key + "\\n")
sp = os.environ["GH_SHIM_STATE"]
with open(sp) as f:
    state = json.load(f)


def save():
    with open(sp, "w") as f:
        json.dump(state, f)


def fail(msg):
    sys.stderr.write(msg + "\\n")
    sys.exit(1)


def opt(name):
    return args[args.index(name) + 1] if name in args else None


msg = os.environ.get("GH_SHIM_MSG", "")
if key == os.environ.get("GH_SHIM_ALWAYS_FAIL"):
    fail(os.environ.get("GH_SHIM_ALWAYS_MSG", msg))
if key in os.environ.get("GH_SHIM_FAIL_ONCE", "").split(",") and key not in state["failed_once"]:
    state["failed_once"].append(key)
    save()
    fail(msg)
fail_n_key, _, fail_n = os.environ.get("GH_SHIM_FAIL_N", "").partition("=")
if key == fail_n_key and state.get("fail_n_seen", 0) < int(fail_n):
    state["fail_n_seen"] = state.get("fail_n_seen", 0) + 1
    save()
    fail(msg)
land_then_fail = (key == os.environ.get("GH_SHIM_LAND_THEN_FAIL")
                  and key not in state["failed_once"])
out = ""
if key == "repo view":
    out = "o/r"
elif key == "pr list":
    out = json.dumps(state["open_prs"])
elif key == "pr create":
    out = "https://github.com/o/r/pull/4242"
    state["open_prs"].append({{"number": 4242, "url": out}})
elif key == "pr comment":
    state["comments"].append(opt("--body"))
elif args[0] == "api" and args[1].endswith("/reviews"):
    state["reviews"].append(json.loads(sys.stdin.read()).get("body"))
elif key == "pr view" and "--json" in args:
    field = opt("--json")
    out = json.dumps({{field: [{{"body": b}} for b in state.get(field, [])]}})
elif key == "api rate_limit":
    out = os.environ.get("GH_SHIM_RESET", "")
elif key == "api graphql":
    out = json.dumps({{"data": {{"viewer": {{"login": "u"}}}}}})
elif key == "issue create":
    out = "https://github.com/a-jay85/IBL5-backlog/issues/9"
if land_then_fail:
    state["failed_once"].append(key)
    save()
    fail(msg)
save()
print(out)
"""


@pytest.fixture
def sleeps(monkeypatch):
    """Record netretry's sleeps only. Patching the global time.sleep would also
    catch subprocess.run's own wait loop, which sleeps when a shim is slow."""
    recorded = []
    monkeypatch.setattr(netretry, "time", SimpleNamespace(sleep=recorded.append,
                                                          monotonic=time.monotonic))
    return recorded


@pytest.fixture
def rl_sleeps(monkeypatch):
    """Like `sleeps`, plus a frozen wall clock for the rate-limit wait."""
    recorded = []
    monkeypatch.setattr(netretry, "time", SimpleNamespace(
        sleep=recorded.append, monotonic=time.monotonic, time=lambda: FAKE_NOW))
    return recorded


@pytest.fixture
def shim(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text(SHIM)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "gh-calls.log"
    log.write_text("")
    state = tmp_path / "gh-state.json"
    state.write_text(json.dumps({"open_prs": [], "comments": [], "reviews": [],
                                 "failed_once": []}))
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_SHIM_LOG", str(log))
    monkeypatch.setenv("GH_SHIM_STATE", str(state))
    for var in ("GH_SHIM_FAIL_ONCE", "GH_SHIM_LAND_THEN_FAIL", "GH_SHIM_ALWAYS_FAIL",
                "GH_SHIM_ALWAYS_MSG", "GH_SHIM_MSG", "GH_SHIM_RESET", "GH_SHIM_FAIL_N"):
        monkeypatch.delenv(var, raising=False)
    g = LiveGh(str(tmp_path / "out"), str(tmp_path), "my-branch")
    return g, log, state


def _lines(log, key):
    return sum(1 for line in log.read_text().splitlines() if line == key)


def _seed(state, **kw):
    data = json.loads(state.read_text())
    data.update(kw)
    state.write_text(json.dumps(data))


@pytest.mark.parametrize("msg", [EOF_MSG, TLS_MSG])
def test_gh_read_retries_each_signature_once(shim, monkeypatch, sleeps, msg):
    g, log, _ = shim
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "repo view")
    monkeypatch.setenv("GH_SHIM_MSG", msg)
    assert g._repo() == "o/r"
    assert _lines(log, "repo view") == 2
    assert sleeps == [5.0]


def test_pr_create_eof_with_existing_open_pr_does_not_duplicate(shim, monkeypatch, sleeps):
    g, log, state = shim
    monkeypatch.setenv("GH_SHIM_LAND_THEN_FAIL", "pr create")
    monkeypatch.setenv("GH_SHIM_MSG", EOF_MSG)
    assert g.pr_create("chore: t", "body", "master") == 4242
    assert _lines(log, "pr create") == 1
    assert len(json.loads(state.read_text())["open_prs"]) == 1
    assert sleeps == []


def test_pr_create_eof_not_landed_retries_once(shim, monkeypatch, sleeps):
    g, log, _ = shim
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "pr create")
    monkeypatch.setenv("GH_SHIM_MSG", EOF_MSG)
    assert g.pr_create("chore: t", "body", "master") == 4242
    assert _lines(log, "pr create") == 2
    assert sleeps == [5.0]


def test_pr_create_snapshot_failure_is_single_attempt(shim, monkeypatch, sleeps):
    g, log, _ = shim
    monkeypatch.setenv("GH_SHIM_ALWAYS_FAIL", "pr list")
    monkeypatch.setenv("GH_SHIM_ALWAYS_MSG", "HTTP 401: Bad credentials")
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "pr create")
    monkeypatch.setenv("GH_SHIM_MSG", EOF_MSG)
    with pytest.raises(HarnessError) as ei:
        g.pr_create("chore: t", "body", "master")
    assert ei.value.kind == "gh"
    assert _lines(log, "pr create") == 1
    assert sleeps == []


def test_pr_create_non_rate_limit_error_is_single_attempt(shim, monkeypatch, sleeps):
    g, log, _ = shim
    monkeypatch.setenv("GH_SHIM_ALWAYS_FAIL", "pr create")
    monkeypatch.setenv("GH_SHIM_ALWAYS_MSG", "HTTP 422: Unprocessable Entity")
    monkeypatch.setenv("GH_SHIM_RESET", str(int(FAKE_NOW) + 60))
    with pytest.raises(HarnessError) as ei:
        g.pr_create("chore: t", "body", "master")
    assert ei.value.kind == "gh"
    assert _lines(log, "pr create") == 1
    assert _lines(log, "api rate_limit") == 0
    assert sleeps == []


def test_pr_comment_landed_then_eof_is_not_reposted(shim, monkeypatch, sleeps):
    g, log, state = shim
    _seed(state, comments=["## T\n\nB"])
    monkeypatch.setenv("GH_SHIM_LAND_THEN_FAIL", "pr comment")
    monkeypatch.setenv("GH_SHIM_MSG", EOF_MSG)
    g.post_review_summary(7, "T", "B")
    assert _lines(log, "pr comment") == 1
    assert json.loads(state.read_text())["comments"] == ["## T\n\nB", "## T\n\nB"]
    assert sleeps == []


def test_identical_earlier_comment_does_not_count_as_landed(shim, monkeypatch, sleeps):
    g, log, state = shim
    _seed(state, comments=["## T\n\nB"])
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "pr comment")
    monkeypatch.setenv("GH_SHIM_MSG", TLS_MSG)
    g.post_review_summary(7, "T", "B")
    assert _lines(log, "pr comment") == 2
    assert len(json.loads(state.read_text())["comments"]) == 2
    assert sleeps == [5.0]


def test_review_post_landed_then_tls_timeout_is_not_reposted(shim, monkeypatch, sleeps):
    g, log, state = shim
    monkeypatch.setenv("GH_SHIM_LAND_THEN_FAIL", "api repos/o/r/pulls/7/reviews")
    monkeypatch.setenv("GH_SHIM_MSG", TLS_MSG)
    finding = Finding("security-audit", "security", "a.php", 3, "x", 90)
    g.post_review_findings(7, "sha", "T", [finding])
    assert _lines(log, "api repos/o/r/pulls/7/reviews") == 1
    assert _lines(log, "pr comment") == 0
    assert json.loads(state.read_text())["reviews"] == ["T"]
    assert sleeps == []


@pytest.mark.parametrize("key,call", [
    ("pr comment", lambda g: g.post_review_summary(7, "T", "B")),
    ("repo view", lambda g: g._repo()),
])
def test_non_transient_gh_error_is_single_attempt(shim, monkeypatch, sleeps, key, call):
    g, log, _ = shim
    monkeypatch.setenv("GH_SHIM_ALWAYS_FAIL", key)
    monkeypatch.setenv("GH_SHIM_ALWAYS_MSG", "HTTP 422: Unprocessable Entity")
    with pytest.raises(HarnessError) as ei:
        call(g)
    assert ei.value.kind == "gh"
    assert _lines(log, key) == 1
    assert sleeps == []


def test_non_allowlisted_mutation_without_landed_is_single_attempt(shim, monkeypatch, sleeps):
    g, log, _ = shim
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "issue create")
    monkeypatch.setenv("GH_SHIM_MSG", EOF_MSG)
    with pytest.raises(HarnessError) as ei:
        g.issue_create("t", "b", "followup")
    assert ei.value.kind == "gh"
    assert _lines(log, "issue create") == 1
    assert sleeps == []


def _open_prs(state):
    return json.loads(state.read_text())["open_prs"]


def _rl_env(monkeypatch, reset_in=60):
    monkeypatch.setenv("GH_SHIM_MSG", RATE_MSG)
    monkeypatch.setenv("GH_SHIM_RESET", str(int(FAKE_NOW) + reset_in))


def test_pr_create_rate_limit_then_success_creates_one_pr(shim, monkeypatch, rl_sleeps):
    g, log, state = shim
    _rl_env(monkeypatch)
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "pr create")
    assert g.pr_create("chore: t", "body", "master") == 4242
    assert _lines(log, "pr create") == 2
    assert len(_open_prs(state)) == 1
    assert rl_sleeps == [60.0]
    assert _lines(log, "api graphql") == 1
    assert _lines(log, "api rate_limit") == 0
    assert _lines(log, "pr list") == 2


def test_pr_create_rate_limit_then_pr_found_does_not_recreate(shim, monkeypatch, rl_sleeps):
    g, log, state = shim
    _rl_env(monkeypatch)
    monkeypatch.setenv("GH_SHIM_LAND_THEN_FAIL", "pr create")
    assert g.pr_create("chore: t", "body", "master") == 4242
    assert _lines(log, "pr create") == 1
    assert len(_open_prs(state)) == 1
    assert rl_sleeps == [60.0]


def test_pr_create_rate_limit_far_future_reset_is_ignored(shim, monkeypatch, rl_sleeps):
    """2026-11-29 regression: `LiveGh.pr_create` waits on the GraphQL probe and
    never reads the far-future reset that `gh api rate_limit` serves."""
    g, log, state = shim
    _rl_env(monkeypatch, reset_in=9000)
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "pr create")
    monkeypatch.setenv("GH_SHIM_FAIL_N", "api graphql=2")
    assert g.pr_create("chore: t", "body", "master") == 4242
    assert rl_sleeps == [60.0, 60.0, 60.0]
    assert _lines(log, "api graphql") == 3
    assert _lines(log, "api rate_limit") == 0
    assert _lines(log, "pr create") == 2
    assert len(_open_prs(state)) == 1


def test_pr_create_rate_limit_on_retry_gives_up(shim, monkeypatch, rl_sleeps):
    g, log, _ = shim
    _rl_env(monkeypatch)
    monkeypatch.setenv("GH_SHIM_ALWAYS_FAIL", "pr create")
    monkeypatch.setenv("GH_SHIM_ALWAYS_MSG", RATE_MSG)
    with pytest.raises(HarnessError) as ei:
        g.pr_create("chore: t", "body", "master")
    assert "gave up after one retry" in ei.value.detail
    assert _lines(log, "pr create") == 2
    assert rl_sleeps == [60.0]
    assert netretry.outage_latched() is False


def test_pr_create_snapshot_rate_limited_then_empty_listing_retries_once(
        shim, monkeypatch, rl_sleeps):
    g, log, state = shim
    _rl_env(monkeypatch)
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "pr list,pr create")
    assert g.pr_create("chore: t", "body", "master") == 4242
    assert _lines(log, "pr create") == 2
    assert len(_open_prs(state)) == 1
    assert rl_sleeps == [60.0]


def test_pr_create_snapshot_and_listing_fail_is_single_create(shim, monkeypatch, rl_sleeps):
    g, log, _ = shim
    _rl_env(monkeypatch)
    monkeypatch.setenv("GH_SHIM_ALWAYS_FAIL", "pr list")
    monkeypatch.setenv("GH_SHIM_ALWAYS_MSG", RATE_MSG)
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "pr create")
    with pytest.raises(HarnessError) as ei:
        g.pr_create("chore: t", "body", "master")
    assert "landed check failed" in ei.value.detail
    assert _lines(log, "pr create") == 1
    assert rl_sleeps == [60.0]


def test_pr_create_rate_limit_probe_never_clears_fails(shim, monkeypatch, rl_sleeps):
    g, log, _ = shim
    _rl_env(monkeypatch)
    monkeypatch.setenv("GH_SHIM_FAIL_ONCE", "pr create")
    monkeypatch.setenv("GH_SHIM_ALWAYS_FAIL", "api graphql")
    monkeypatch.setenv("GH_SHIM_ALWAYS_MSG", RATE_MSG)
    with pytest.raises(HarnessError) as ei:
        g.pr_create("chore: t", "body", "master")
    assert ei.value.kind == "gh"
    for part in ("API rate limit already exceeded", "GitHub API rate limit",
                 "3600s bound"):
        assert part in ei.value.detail
    assert len(rl_sleeps) == 60
    assert sum(rl_sleeps) == 3600.0
    assert _lines(log, "api graphql") == 60
    assert _lines(log, "pr create") == 1
    assert _lines(log, "api rate_limit") == 0


def test_graphql_probe_uses_viewer_query_and_short_timeout(shim):
    """Pins the argv of `LiveGh._graphql_probe()`. This test records the call and
    never reaches GitHub."""
    g, _, _ = shim
    calls = []
    g._gh_once = lambda *a, **kw: calls.append((a, kw)) or ""
    g._graphql_probe()
    assert calls == [(("api", "graphql", "-f", "query={viewer{login}}"), {"timeout": 30})]
