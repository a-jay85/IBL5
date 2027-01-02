"""The patch-bump exemption on every surface that asks for a review.

Runs the real bin/settle-pr-status, the real runner.py arm and settle code, the real
bin/pr-review-now and the real sweep over the same fake GitHub routes (boring_fake.py), so
the status gate, arming and the review starters give one answer for one PR.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys

from pathlib import Path

import pytest

HARNESS_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = HARNESS_ROOT.parent.parent
sys.path.insert(0, str(HARNESS_ROOT))
sys.path.insert(0, str(HARNESS_ROOT / "tests"))

import boring_fake as bf
import runner
from harness import boring_bump, review_done
from harness.adapters import ghad
from test_review_done import FakeGh

BORING_PY = HARNESS_ROOT / "harness" / "boring_bump.py"
OLD_TREE = "9" * 40


@contextlib.contextmanager
def claimed_pr():
    """A PR number nobody else holds, with its bin/pr-review-now files removed at the end.

    The starter names its /tmp files after the PR number. Two workers on one number delete
    each other's runner, so each claim makes a directory, which only one process can do.
    Real PR numbers are far below this range."""
    for pr in range(9_900_000, 10_000_000):
        claim = Path(f"/tmp/ibl5-test-claimed-pr-{pr}")
        try:
            claim.mkdir()
            break
        except FileExistsError:
            continue
    else:
        pytest.fail("no free test PR number; remove old /tmp/ibl5-test-claimed-pr-* folders")
    try:
        yield pr
    finally:
        for path in Path("/tmp").glob(f"pr-review-now-*{pr}*"):
            path.unlink()
        claim.rmdir()


@pytest.fixture
def start_pr():
    with claimed_pr() as pr:
        yield pr


def marker(tree, imp=0, unanch=0, deg=False) -> dict:
    return {"author_association": "OWNER",
            "body": review_done.marker_body(tree, imp, unanch, deg)}


def sticky(imp=0, deg=0) -> dict:
    return {"author_association": "OWNER", "body": "\n".join([
        "**READY** - plan matches", f"<!-- slim-review: v1 important={imp} degraded={deg} -->",
        "READY", review_done.STICKY_MARKER])}


def boring(**kw) -> dict:
    return bf.routes(*bf.manifests(), **kw)


def minor(**kw) -> dict:
    """PR #5363 with one package moved a minor version instead of a patch."""
    base_pkg, head_pkg, base_lock, head_lock = bf.manifests()
    assert '"ws": "8.23.4"' in head_pkg and "ws@8.23.4" in head_lock
    head_pkg = head_pkg.replace('"ws": "8.23.4"', '"ws": "8.24.0"')
    head_lock = head_lock.replace('"ws": "8.23.4"', '"ws": "8.24.0"').replace(
        "ws@8.23.4", "ws@8.24.0")
    return bf.routes(base_pkg, head_pkg, base_lock, head_lock, **kw)


def third_file(**kw) -> dict:
    def edit(_root, ibl5):
        ibl5["index.php"] = {**ibl5["index.php"], "sha": "d3" * 20}
    return boring(head_tree_edit=edit, **kw)


# -- the status gate (bin/settle-pr-status) ---------------------------------------


def settle_script(tmp_path) -> Path:
    """bin/settle-pr-status in a temp tree whose CI-check reader always says green."""
    bin_dir = tmp_path / "tree" / "bin"
    if not bin_dir.exists():
        bin_dir.mkdir(parents=True)
        shutil.copy2(REPO_ROOT / "bin" / "settle-pr-status", bin_dir / "settle-pr-status")
        (bin_dir / "lib").symlink_to(REPO_ROOT / "bin" / "lib")
        (tmp_path / "tree" / "tools").symlink_to(REPO_ROOT / "tools")
        green = bin_dir / "check-pr-checks-green"
        green.write_text("#!/usr/bin/env bash\necho 'all green'\n", encoding="utf-8")
        green.chmod(0o755)
    return bin_dir / "settle-pr-status"


def run_settle(tmp_path, routes, *args, **env):
    shim = bf.write_shim(tmp_path, routes)
    return subprocess.run(
        ["bash", str(settle_script(tmp_path)), f"--repo={bf.REPO}", "--dry-run", *args],
        capture_output=True, text=True, timeout=60,
        env={**os.environ, "GH_API_CMD": shim, "IBL5_GH_RETRY_DELAYS": "0",
             "OVERLAP_RETEST": "0", "MASTER_RED_BRAKE": "0", **env})


def payloads(stdout: str) -> list[dict]:
    """Every JSON object in a dry run's stdout."""
    out, at, dec = [], 0, json.JSONDecoder()
    while (at := stdout.find("{", at)) >= 0:
        try:
            value, at = dec.raw_decode(stdout, at)
            out.append(value)
        except ValueError:
            at += 1
    return out


def settle(tmp_path, routes, pr=bf.PR, **env) -> tuple[str, str]:
    """(state, description) of the one status a settle of `pr` would post."""
    p = run_settle(tmp_path, routes, f"--pr={pr}", **env)
    assert p.returncode == 0, p.stdout + p.stderr
    statuses = [x for x in payloads(p.stdout) if "state" in x]
    assert len(statuses) == 1, p.stdout + p.stderr
    return statuses[0]["state"], statuses[0]["description"]


def test_settle_boring_pr_posts_success_without_marker(tmp_path):
    state, desc = settle(tmp_path, boring())
    assert (state, desc[:15]) == ("success", "REVIEW-EXEMPT: ")
    log = tmp_path / "posts.log"
    assert "comments" not in (log.read_text() if log.exists() else "")


def test_settle_slim_hold_stays_pending(tmp_path):
    for held in (sticky(imp=1), sticky(deg=1)):
        state, desc = settle(tmp_path, boring(comments=[held]))
        assert state == "pending"
        assert desc.startswith("REVIEW-"), desc
    assert settle(tmp_path, boring(comments=[sticky()]))[0] == "success"


@pytest.mark.parametrize("comment", [marker(bf.HEAD_ROOT, unanch=1, imp=1),
                                     marker(OLD_TREE, imp=1)],
                         ids=["head-tree-unanchored", "older-tree-important"])
def test_settle_findings_marker_stays_pending(tmp_path, comment):
    state, desc = settle(tmp_path, boring(comments=[comment]))
    assert state == "pending"
    assert desc.startswith("REVIEW-"), desc


def test_settle_red_master_stays_pending(tmp_path):
    routes = boring()
    for name in ("tests.yml", "e2e-tests.yml", "pr-meta-checks.yml"):
        routes[f"repos/{bf.REPO}/actions/workflows/{name}/runs"
               "?branch=master&event=push&per_page=1"] = {"workflow_runs": [
                   {"id": 1, "status": "completed", "conclusion": "failure", "run_attempt": 2,
                    "head_sha": "e" * 40, "name": name, "html_url": "https://example.test/1"}]}
    state, desc = settle(tmp_path, routes, MASTER_RED_BRAKE="1")
    assert state == "pending"
    assert desc.startswith("MASTER-RED: "), desc


def test_settle_classifier_read_failure_waits(tmp_path):
    state, desc = settle(tmp_path, boring(drop=[bf.COMPARE]))
    assert state == "pending"
    assert desc.startswith("REVIEW-WAIT: "), desc


def test_settle_minor_bump_waits(tmp_path):
    state, desc = settle(tmp_path, minor())
    assert state == "pending"
    assert desc.startswith("REVIEW-WAIT: "), desc


def sparse_lists_missing_classifier(text: str) -> bool:
    """True when a workflow names review_done.py in a path list without boring_bump.py."""
    listed = [ln.strip().lstrip("- ") for ln in text.splitlines()]
    return any(ln.endswith("harness/review_done.py") for ln in listed) and \
        not any(ln.endswith("harness/boring_bump.py") for ln in listed)


def test_every_workflow_that_lists_review_done_lists_boring_bump():
    only = "sparse-checkout: |\n  bin\n  tools/postplan-harness/harness/review_done.py\n"
    both = only + "  tools/postplan-harness/harness/boring_bump.py\n"
    assert sparse_lists_missing_classifier(only)
    assert not sparse_lists_missing_classifier(both)
    files = sorted((REPO_ROOT / ".github" / "workflows").glob("*.yml"))
    assert any("settle-pr-status" in f.read_text(encoding="utf-8") for f in files)
    bad = [f.name for f in files
           if sparse_lists_missing_classifier(f.read_text(encoding="utf-8"))]
    assert bad == []


# -- arming and the /pr-review tail (runner.py) -----------------------------------


class BoringGh(FakeGh):
    """FakeGh whose comments and patch-bump verdict come from one set of routes."""

    def __init__(self, out_dir, routes, *, pr=bf.PR, **kw):
        comments = list(routes[f"repos/{bf.REPO}/issues/{pr}/comments?per_page=100"][0])
        body = next((c["body"] for c in comments
                     if review_done.STICKY_MARKER in c["body"]), sticky()["body"])
        super().__init__(out_dir, comments=comments, current_tree=bf.HEAD_ROOT,
                         sticky=body, **kw)
        self.routes = routes

    def pr_boring_bump(self, pr):
        return boring_bump.classify_pr(self.routes.__getitem__, bf.REPO, pr, delays=())


@pytest.fixture
def held(monkeypatch):
    """Reasons passed to `_mark_sticky_held`."""
    calls: list[str] = []
    monkeypatch.setattr(runner, "_mark_sticky_held",
                        lambda gh, pr, log, reason, body=None: calls.append(reason))
    return calls


def acts(gh) -> list[str]:
    return [a["action"] for a in gh.actions()]


def arm(gh, pr=bf.PR) -> tuple[bool, list[str]]:
    logs: list[str] = []
    return runner._arm_open_pr(gh, pr, logs.append, verdict="READY", source="test"), logs


def test_arming_arms_boring_pr_without_marker(tmp_path, held):
    gh = BoringGh(tmp_path, boring())
    ok, logs = arm(gh)
    assert ok is True, logs
    assert acts(gh).count("pr_merge_auto") == 1
    assert "review_done_marker" not in acts(gh)
    assert held == []


def test_arming_declines_on_slim_hold_for_boring_pr(tmp_path, held):
    gh = BoringGh(tmp_path, boring(comments=[sticky(imp=1)]))
    ok, _ = arm(gh)
    assert ok is False
    assert "pr_merge_auto" not in acts(gh)
    assert len(held) == 1 and "slim hold" in held[0]


def test_arming_holds_when_exemption_unreadable(tmp_path, held):
    gh = BoringGh(tmp_path, boring(drop=[bf.COMPARE]))
    ok, _ = arm(gh)
    assert ok is False
    assert "pr_merge_auto" not in acts(gh)
    assert len(held) == 1 and "bin/post-plan-now --auto" in held[0]


def test_arming_minor_bump_waits(tmp_path, held):
    gh = BoringGh(tmp_path, minor())
    ok, logs = arm(gh)
    assert ok is False
    assert "pr_merge_auto" not in acts(gh)
    assert held == []
    assert any("arm: WAITING" in ln for ln in logs), logs


def settle_tail(gh) -> tuple[str, list[str]]:
    logs: list[str] = []
    return runner._review_done_settle(gh, bf.PR, rc=0, head="e" * 40, prior=False,
                                      log=logs.append), logs


def test_settle_tail_keeps_exempt_pr_armed_after_old_head_review(tmp_path, held):
    gh = BoringGh(tmp_path, boring(comments=[marker(OLD_TREE)]), armed=True,
                  head_tree=OLD_TREE)
    line, logs = settle_tail(gh)
    assert line == "ARMED", logs
    assert "pr_disable_auto_merge" not in acts(gh)
    assert held == []


def test_settle_tail_degraded_old_review_blocks_exemption(tmp_path, held):
    gh = BoringGh(tmp_path, boring(comments=[marker(OLD_TREE, deg=True)]), armed=True,
                  head_tree=OLD_TREE)
    line, _ = settle_tail(gh)
    assert line.startswith("WAIT "), line
    assert "pr_disable_auto_merge" in acts(gh)


def test_settle_tail_waits_when_a_held_marker_cannot_be_matched(tmp_path, held):
    """The diff fingerprint is unreadable and an older held marker carries one, so that
    hold may cover this diff. A newer clean marker does not clear it."""
    held_marker = {"author_association": "OWNER", "body": review_done.marker_body(
        "8" * 40, 0, 0, True, fp="a" * 40)}
    routes = boring(comments=[held_marker, marker(OLD_TREE)])
    unread = BoringGh(tmp_path / "unread", routes, armed=True, head_tree=OLD_TREE)
    line, _ = settle_tail(unread)
    assert line.startswith("WAIT "), line
    assert "pr_disable_auto_merge" in acts(unread)
    read = BoringGh(tmp_path / "read", routes, armed=True, head_tree=OLD_TREE,
                    current_fp="c" * 40)
    assert settle_tail(read)[0] == "ARMED"


def test_review_owed_reports_exempt_and_fires_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.fidelity, "fire_review_owed",
                        lambda *a, **k: pytest.fail("fired a review"))
    got = runner._live_review_owed(BoringGh(tmp_path, boring()), bf.PR, str(tmp_path),
                                   "f" * 40, None, bf.HEAD_ROOT, str(tmp_path),
                                   lambda _ln: None)
    assert got == {"verdict": "REVIEW-CURRENT", "fired": False, "command": "",
                   "reason": "patch-level dependency bump, no /pr-review needed"}


def test_live_adapter_reads_through_gh(monkeypatch):
    routes, calls = boring(), []

    def fake_gh(*args, input_text=None):
        calls.append(args)
        if args[:2] == ("repo", "view"):
            return bf.REPO + "\n"
        assert args[0] == "api" and len(args) == 2, args
        return json.dumps(routes[args[1]])

    gh = ghad.LiveGh.__new__(ghad.LiveGh)
    monkeypatch.setattr(gh, "_gh", fake_gh, raising=False)
    got = gh.pr_boring_bump(bf.PR)
    assert (got["boring"], got["error"], got["tree"]) == (True, False, bf.HEAD_ROOT)
    assert ("api", bf.PULL) in calls
    assert not hasattr(ghad.RecordingGh, "pr_boring_bump")


# -- all surfaces on one PR -------------------------------------------------------


def start_review(tmp_path, routes, pr) -> str:
    """Run the real bin/pr-review-now over `routes` as a launch dry run; return its output.
    A launchctl stub that lists no job keeps the real job table out of it."""
    home = tmp_path / "home"
    stubs = home / ".local" / "bin"
    stubs.mkdir(parents=True, exist_ok=True)
    for name in ("launchctl", "claude-stub"):
        (stubs / name).write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        (stubs / name).chmod(0o755)
    shim = bf.write_shim(tmp_path, routes)
    runner_file = Path(f"/tmp/pr-review-now-runner-{pr}.sh")
    runner_file.unlink(missing_ok=True)
    p = subprocess.run(
        ["bash", str(REPO_ROOT / "bin" / "pr-review-now"), str(pr)],
        capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
        env={**os.environ, "HOME": str(home), "PATH": f"{stubs}:{os.environ['PATH']}",
             "PR_REVIEW_NOW_CLAUDE": str(stubs / "claude-stub"),
             "PR_REVIEW_NOW_DRY_RUN": "1", "PR_REVIEW_NOW_GH": shim,
             "PR_REVIEW_NOW_EXEMPT": str(BORING_PY), "IBL5_GH_RETRY_DELAYS": "0"})
    wrote_runner = runner_file.exists()
    assert p.returncode == 0, p.stdout + p.stderr
    assert wrote_runner is ("DRY(submit)" in p.stdout), p.stdout + p.stderr
    return p.stdout


def test_two_claimed_prs_never_share_starter_files(tmp_path):
    """One test's cleanup must leave a parallel test's runner alone."""
    with claimed_pr() as mine:
        start_review(tmp_path, minor(pr=mine), mine)
        runner_file = Path(f"/tmp/pr-review-now-runner-{mine}.sh")
        with claimed_pr() as other:
            assert other != mine
            start_review(tmp_path, minor(pr=other), other)
        assert runner_file.exists()
    assert not runner_file.exists()


COMPARE_ROUTE = bf.COMPARE
CASES = {
    "pr5363": (boring, {}, "success", "REVIEW-EXEMPT: ", "arms", "exempt"),
    "minor": (minor, {}, "pending", "REVIEW-WAIT: ", "waits", "starts"),
    "third-file": (third_file, {}, "pending", "REVIEW-WAIT: ", "waits", "starts"),
    "older-tree-finding": (boring, {"comments": [marker(OLD_TREE, imp=1)]},
                           "pending", "REVIEW-WAIT: ", "waits", "starts"),
    "slim-hold": (boring, {"comments": [sticky(imp=1)]},
                  "pending", "REVIEW-WAIT: ", "holds", "starts"),
    "compare-read-fails": (boring, {"drop": [COMPARE_ROUTE]},
                           "pending", "REVIEW-WAIT: ", "holds", "starts"),
}


@pytest.mark.parametrize("case", CASES)
def test_surfaces_agree(tmp_path, held, start_pr, case):
    build, kw, state, prefix, arming, starter = CASES[case]
    routes = build(pr=start_pr, **kw)
    got_state, desc = settle(tmp_path, routes, pr=start_pr)
    assert (got_state, desc[:len(prefix)]) == (state, prefix)

    gh = BoringGh(tmp_path / "gh", routes, pr=start_pr)
    ok, logs = arm(gh, start_pr)
    assert ok is (arming == "arms"), logs
    assert ("pr_merge_auto" in acts(gh)) is (arming == "arms")
    assert bool(held) is (arming == "holds"), held

    out = start_review(tmp_path, routes, start_pr)
    assert ("is review-exempt" in out) is (starter == "exempt"), out
    assert ("DRY(submit)" in out) is (starter == "starts"), out


def test_held_head_marker_is_not_exempt_under_a_newer_clean_marker(tmp_path, start_pr):
    """The gate holds this tree on its degraded marker, so the starter must not call the
    PR exempt just because a later review of another tree came back clean."""
    routes = boring(pr=start_pr, comments=[marker(bf.HEAD_ROOT, deg=True), marker(OLD_TREE)])
    state, desc = settle(tmp_path, routes, pr=start_pr)
    assert state == "pending" and desc.startswith("REVIEW-HOLD: "), desc
    out = start_review(tmp_path, routes, start_pr)
    assert "is review-exempt" not in out and "DRY(submit)" in out, out


def test_resettle_after_read_error_posts_success(tmp_path, start_pr):
    broken = boring(pr=start_pr, drop=[COMPARE_ROUTE])
    state, desc = settle(tmp_path, broken, pr=start_pr)
    assert state == "pending" and desc.startswith("REVIEW-WAIT: "), desc
    whole = boring(pr=start_pr)
    assert "is review-exempt" in start_review(tmp_path, whole, start_pr)
    state, desc = settle(tmp_path, whole, pr=start_pr)
    assert state == "success" and desc.startswith("REVIEW-EXEMPT: "), desc


def test_sweep_redispatches_review_wait_on_boring_pr(tmp_path):
    routes = boring()
    pull = {**routes[bf.PULL], "body": "", "title": "bump"}
    routes[f"repos/{bf.REPO}/pulls?state=open&per_page=100"] = [[pull]]
    routes[f"repos/{bf.REPO}/commits/{bf.HEAD_SHA}/status"] = {"statuses": [
        {"context": "All checks settled", "state": "pending",
         "description": "REVIEW-WAIT: no /pr-review marker for this tree",
         "updated_at": "2027-01-01T00:00:00Z"},
        {"context": "human-signoff", "state": "success", "description": "ok",
         "updated_at": "2027-01-01T00:00:00Z"}]}
    p = run_settle(tmp_path, routes, "--sweep-stale-minutes=15",
                   CCG_NOW_EPOCH="1798765200")  # 2027-01-01T01:00:00Z
    assert p.returncode == 0, p.stdout + p.stderr
    sent = [x["inputs"] for x in payloads(p.stdout) if "inputs" in x]
    assert {"pr_number": str(bf.PR)} in sent, p.stdout + p.stderr
