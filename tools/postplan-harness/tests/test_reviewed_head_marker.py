"""Tests for the reviewed-head marker on clean Code review summaries (review.py)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import fix_round
from harness.adapters import ghad
from harness.review import ReviewPhase, _reviewed_head_marker
from harness.state import Classification, Finding, HarnessError, PlanInfo


class _EmptyLlm:
    """LLM stub: the code review agent finds nothing."""

    def call(self, purpose, model, prompt, validate, max_retries=1, normalizer=None):
        resp = []
        if normalizer is not None:
            resp = normalizer(resp)
        validate(resp)
        return resp

    def call_tooled(self, purpose, model, prompt, *, cwd, allowed_tools=(), **kw):
        return []


class _NullGh:
    def __init__(self):
        self.summary_calls = []

    def post_review_findings(self, pr, sha, title, findings, covers_head=False):
        self.__dict__.setdefault("findings_calls", []).append((title, covers_head))

    def post_review_summary(self, pr, title, body):
        self.summary_calls.append((title, body))


def test_marker_exact_for_full_sha():
    sha = "1" * 40
    assert _reviewed_head_marker(sha) == f"\n\n<!-- reviewed-head: {sha} -->"


@pytest.mark.parametrize("bad", ["", "abc1234", "1" * 41, "A" * 40])
def test_marker_empty_for_malformed_sha(bad):
    assert _reviewed_head_marker(bad) == ""


def test_clean_code_review_summary_carries_marker(tmp_path):
    sha = "1" * 40
    gh = _NullGh()
    ReviewPhase(_EmptyLlm(), gh, worktree=str(tmp_path)).run(
        {"number": 7, "headRefOid": sha}, Classification(), PlanInfo()
    )
    code_posts = [body for title, body in gh.summary_calls if title == "Code review"]
    assert len(code_posts) == 1
    assert code_posts[0].startswith("No issues found.")
    assert code_posts[0].endswith(f"<!-- reviewed-head: {sha} -->")


class _ScriptedLlm:
    """LLM stub: replies per purpose in order; both verifier seats vote every finding real."""

    def __init__(self, replies):
        self._replies = {purpose: list(items) for purpose, items in replies.items()}

    def call(self, purpose, model, prompt, validate, max_retries=1, normalizer=None):
        resp = self._replies[purpose].pop(0)
        if isinstance(resp, Exception):
            raise resp
        if normalizer is not None:
            resp = normalizer(resp)
        validate(resp)
        return resp

    def call_tooled(self, purpose, model, prompt, *, cwd, allowed_tools=(), **kw):
        return json.dumps([{"n": 1, "verdict": "real", "reason": "verified"}])


class ReviewCoverageClaimTest(unittest.TestCase):
    FINDING = [{"path": "f.py", "line": 1, "body": "x"}]

    def _run(self, replies, cls):
        gh = _NullGh()
        with tempfile.TemporaryDirectory() as worktree:
            _, _, _, degraded = ReviewPhase(_ScriptedLlm(replies), gh, worktree=worktree).run(
                {"number": 7, "headRefOid": "1" * 40}, cls, PlanInfo()
            )
        return getattr(gh, "findings_calls", []), degraded

    def test_code_findings_claim_head_coverage(self):
        calls, degraded = self._run({"review-agent-a": [self.FINDING]}, Classification())
        self.assertEqual(degraded, [])
        self.assertIn(("Code review", True), calls)

    def test_degraded_code_findings_claim_no_coverage(self):
        bad = HarnessError("llm-invalid-output", "bad parse")
        calls, degraded = self._run(
            {"review-agent-a": [self.FINDING], "review-agent-d": [bad, bad]},
            Classification(has_e2e_specs=True))
        self.assertEqual(degraded, ["review-agent-d"])
        self.assertIn(("Code review", False), calls)
        self.assertNotIn(("Code review", True), calls)

    def test_security_findings_never_claim_coverage(self):
        calls, degraded = self._run(
            {"review-agent-a": [[]], "security-audit": [self.FINDING]},
            Classification(has_php=True))
        self.assertEqual(degraded, [])
        self.assertIn(("Security audit", False), calls)


class PriorGapCoverageTest(unittest.TestCase):
    """Earlier review gaps in the same run stop a delta review claiming the head (backlog#2101)."""

    HEAD = "a" * 40
    FINDING = [{"path": "f.py", "line": 1, "body": "x"}]

    def _run(self, agent_a, **run_kwargs):
        gh = _NullGh()
        with tempfile.TemporaryDirectory() as worktree:
            ReviewPhase(_ScriptedLlm({"review-agent-a": [agent_a]}), gh, worktree=worktree).run(
                {"number": 7, "headRefOid": self.HEAD}, Classification(), PlanInfo(), **run_kwargs
            )
        return gh

    def _code_body(self, gh):
        bodies = [body for title, body in gh.summary_calls if title == "Code review"]
        self.assertEqual(len(bodies), 1, gh.summary_calls)
        return bodies[0]

    def test_clean_review_with_prior_gap_withholds_marker(self):
        body = self._code_body(self._run([], prior_gaps=["review-agent-a"]))
        self.assertNotIn("<!-- reviewed-head:", body)
        self.assertIn("review-agent-a", body)
        self.assertNotIn("No issues found", body)

    def test_clean_review_without_prior_gap_keeps_marker(self):
        body = self._code_body(self._run([]))
        self.assertEqual(body, "No issues found." + _reviewed_head_marker(self.HEAD))

    def test_findings_with_prior_gap_claim_no_coverage(self):
        gh = self._run(self.FINDING, prior_gaps=["same-run-delta-review"])
        calls = getattr(gh, "findings_calls", [])
        self.assertIn(("Code review", False), calls)
        self.assertNotIn(("Code review", True), calls)

    def test_reused_code_with_prior_gap_withholds_marker(self):
        gh = self._run([], reused=[_cover_finding("g.py", 2)], prior_gaps=["review-agent-d"])
        body = self._code_body(gh)
        self.assertIn("reused from a prior run", body)
        self.assertIn("review-agent-d", body)
        self.assertNotIn("<!-- reviewed-head:", body)


COVER_HEAD = "a" * 40
MARK = f"\n\n<!-- reviewed-head: {COVER_HEAD} -->"


def _cover_finding(path, line):
    return Finding(source="code-review", agent="A", path=path, line=line, body="x")


def _cover_live(visible, *, fail_review=False, fail_comment_at=None):
    """A LiveGh with stubbed transport. Returns (adapter, calls)."""
    live = ghad.LiveGh.__new__(ghad.LiveGh)
    calls = {"reviews": [], "comments": []}

    def gh_landed(args, **kw):
        if kw.get("input_text") is not None:
            if fail_review:
                raise HarnessError("gh", "422")
            calls["reviews"].append((json.loads(kw["input_text"]), kw["landed"]))
            return
        if len(calls["comments"]) == fail_comment_at:
            raise HarnessError("gh", "comment failed")
        calls["comments"].append(args[args.index("--body") + 1])

    live._gh_landed = gh_landed
    live._count_increase_landed = lambda count: count
    live._visible_right_lines = lambda pr: visible
    live._repo = lambda: "o/r"
    live.record = lambda action, **payload: None
    return live, calls


class DefaultReviewPostTest(unittest.TestCase):
    def test_default_review_body_stays_bare_title(self):
        live, calls = _cover_live(None)
        live.post_review_findings(7, COVER_HEAD, "Code review", [_cover_finding("a.py", 3)])
        payload = calls["reviews"][0][0]
        self.assertEqual(payload["body"], "Code review")
        self.assertEqual(payload["commit_id"], COVER_HEAD)

    def test_default_summary_comments_carry_no_marker(self):
        live, calls = _cover_live({"a.py": {3}}, fail_review=True)
        live.post_review_findings(7, COVER_HEAD, "Code review",
                                  [_cover_finding("a.py", 3), _cover_finding("b.py", 9)])
        self.assertEqual(len(calls["comments"]), 2)
        for comment in calls["comments"]:
            self.assertTrue(comment.startswith("## Code review\n\n"))
            self.assertNotIn("reviewed-head", comment)


class CoveringReviewPostTest(unittest.TestCase):
    def _post(self, visible, findings, covers=True, head=COVER_HEAD, **stub):
        live, calls = _cover_live(visible, **stub)
        live.post_review_findings(7, head, "Code review", findings, covers_head=covers)
        return live, calls

    def _mixed(self):
        return [_cover_finding("a.py", 3), _cover_finding("b.py", 9)]

    def test_covering_review_body_has_heading(self):
        _, calls = self._post(None, [_cover_finding("a.py", 3)])
        self.assertEqual(calls["reviews"][0][0]["body"], "### Code review")
        self.assertEqual(calls["comments"], [])

    def test_covering_landed_probe_counts_the_posted_body(self):
        live, calls = self._post(None, [_cover_finding("a.py", 3)])
        payload, landed = calls["reviews"][0]
        live._gh = lambda *a, **k: json.dumps({"reviews": [{"body": payload["body"]}]})
        self.assertEqual(landed(), 1)
        live._gh = lambda *a, **k: json.dumps({"reviews": [{"body": "Code review"}]})
        self.assertEqual(landed(), 0)

    def test_covering_fallback_comment_carries_head_marker(self):
        _, calls = self._post(None, [_cover_finding("a.py", 3)], fail_review=True)
        self.assertEqual(len(calls["comments"]), 1)
        self.assertTrue(calls["comments"][0].endswith(MARK))

    def test_off_diff_only_comment_carries_marker(self):
        _, calls = self._post({}, [_cover_finding("b.py", 9)])
        self.assertEqual(calls["reviews"], [])
        self.assertTrue(calls["comments"][0].endswith(MARK))

    def test_marker_goes_on_last_comment_only(self):
        _, calls = self._post({"a.py": {3}}, self._mixed(), fail_review=True)
        self.assertEqual(len(calls["comments"]), 2)
        self.assertNotIn("reviewed-head", calls["comments"][0])
        self.assertTrue(calls["comments"][1].endswith(MARK))

    def test_partial_comment_post_stays_uncovered(self):
        live, calls = _cover_live({"a.py": {3}}, fail_review=True, fail_comment_at=1)
        with self.assertRaises(HarnessError):
            live.post_review_findings(7, COVER_HEAD, "Code review", self._mixed(),
                                      covers_head=True)
        self.assertEqual(len(calls["comments"]), 1)
        self.assertNotIn("reviewed-head", calls["comments"][0])

    def test_failed_off_diff_comment_posts_no_covering_review(self):
        live, calls = _cover_live({"a.py": {3}}, fail_comment_at=0)
        with self.assertRaises(HarnessError):
            live.post_review_findings(7, COVER_HEAD, "Code review", self._mixed(),
                                      covers_head=True)
        self.assertEqual(calls["reviews"], [])
        self.assertEqual(calls["comments"], [])

    def test_landed_inline_review_leaves_comment_unmarked(self):
        _, calls = self._post({"a.py": {3}}, self._mixed())
        self.assertEqual(calls["reviews"][0][0]["body"], "### Code review")
        self.assertEqual(len(calls["comments"]), 1)
        self.assertNotIn("reviewed-head", calls["comments"][0])

    def test_non_sha_head_adds_no_marker(self):
        for bad in ("A" * 40, "a" * 39, "a" * 41, "g" * 40, "", "HEAD"):
            _, calls = self._post({}, [_cover_finding("b.py", 9)], head=bad)
            self.assertNotIn("reviewed-head", calls["comments"][0], bad)


class DeferredCoverageTest(unittest.TestCase):
    def test_deferred_replay_claims_no_head_coverage(self):
        seen, logs = [], []

        class Gh:
            def post_review_findings(self, pr, sha, title, findings, covers_head=False):
                seen.append((sha, covers_head))

        posts = fix_round.DeferredPosts(Gh())
        posts.post_review_findings(7, "a" * 40, "Code review", ["f"], covers_head=True)
        self.assertEqual(seen, [])
        self.assertEqual(posts.replay("b" * 40, logs.append), 1)
        self.assertEqual(seen, [("b" * 40, False)])
        self.assertIn("without a head claim", logs[0])

    def test_deferred_summary_replay_posts_body_unchanged(self):
        seen = []

        class Gh:
            def post_review_summary(self, pr, title, body):
                seen.append((pr, title, body))

        posts = fix_round.DeferredPosts(Gh())
        posts.post_review_summary(7, "Code review", "No issues found.")
        self.assertEqual(posts.replay("b" * 40, lambda _: None), 1)
        self.assertEqual(seen, [(7, "Code review", "No issues found.")])


REPO_ROOT = Path(__file__).resolve().parents[3]

PRIOR_REVIEW_ARGS = ["1"]

# prior-review.sh discards gh stderr, so an unknown call is recorded in a file.
STUB_GH = r"""#!/usr/bin/env bash
case "$1 $2" in
    "api user") printf '%s\n' "$STUB_LOGIN" ;;
    "pr view")  jq -r "${@: -1}" "$STUB_DIR/view.json" ;;
    *) echo "$*" >> "$STUB_DIR/unhandled"; exit 64 ;;
esac
"""


def prior_review_exit(head, login, comments=(), reviews=()):
    """Exit status of the real prior_review_covers_head, fed by a stub gh on PATH."""
    view = {"headRefOid": head, "comments": list(comments), "reviews": list(reviews)}
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "view.json").write_text(json.dumps(view))
        stub = Path(tmp, "gh")
        stub.write_text(STUB_GH)
        stub.chmod(0o755)
        env = dict(os.environ, PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}",
                   STUB_DIR=tmp, STUB_LOGIN=login)
        proc = subprocess.run(
            ["bash", "-c", 'source "$1"; shift; prior_review_covers_head "$@"', "_",
             str(REPO_ROOT / "bin/lib/prior-review.sh"), *PRIOR_REVIEW_ARGS],
            cwd=tmp, env=env, capture_output=True, text=True, timeout=30)
        unhandled = Path(tmp, "unhandled")
        if unhandled.exists():
            raise AssertionError("stub gh got an unknown call: " + unhandled.read_text())
    return proc.returncode


class PriorReviewSeamTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(shutil.which("jq"), "the seam test needs jq and never skips")

    def _posted(self, visible, covers, **stub):
        live, calls = _cover_live(visible, **stub)
        live.post_review_findings(7, COVER_HEAD, "Code review", [_cover_finding("a.py", 3)],
                                  covers_head=covers)
        return calls

    def _exit(self, head, *, comment=None, payload=None):
        comments = [{"author": {"login": "me"}, "body": comment}] if comment else []
        reviews = [{"author": {"login": "me"}, "body": payload["body"],
                    "commit": {"oid": payload["commit_id"]}}] if payload else []
        return prior_review_exit(head, "me", comments=comments, reviews=reviews)

    def test_seam_predicate_covers_adapter_review_body(self):
        payload = self._posted(None, True)["reviews"][0][0]
        self.assertEqual(self._exit(COVER_HEAD, payload=payload), 0)
        self.assertEqual(self._exit("b" * 40, payload=payload), 1)

    def test_seam_predicate_rejects_bare_review_body(self):
        payload = self._posted(None, False)["reviews"][0][0]
        self.assertEqual(self._exit(COVER_HEAD, payload=payload), 1)

    def test_seam_predicate_reads_comment_marker(self):
        for visible, stub in ((None, {"fail_review": True}), ({}, {})):
            marked = self._posted(visible, True, **stub)["comments"][-1]
            bare = self._posted(visible, False, **stub)["comments"][-1]
            self.assertEqual(self._exit(COVER_HEAD, comment=marked), 0)
            self.assertEqual(self._exit("b" * 40, comment=marked), 1)
            self.assertEqual(self._exit(COVER_HEAD, comment=bare), 1)
