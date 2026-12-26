"""Tests for editing the harness's repeat summary comments in place (adapters/ghad.py)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import cifix
from harness.adapters.ghad import (CI_SURVIVOR_MARKER, LiveGh, _sticky_tail,
                                   _sticky_target_id)
from harness.state import HarnessError

A = "a" * 40
B = "b" * 40
LOGIN = "bot"


def _c(cid, body, login=LOGIN):
    return {"id": cid, "user": {"login": login}, "body": body}


def _clean(sha, heading="## Code review"):
    return f"{heading}\n\nNo issues found.\n\n<!-- reviewed-head: {sha} -->"


# --- matcher ---------------------------------------------------------------

def test_target_matches_same_head_same_login():
    assert _sticky_tail(_clean(A)) == f"<!-- reviewed-head: {A} -->"
    assert _sticky_target_id([_c(7, _clean(A))], LOGIN, "Code review", _clean(A)) == "7"


def test_target_ignores_other_author():
    earlier = [_c(7, _clean(A), login="someone-else")]
    assert _sticky_target_id(earlier, LOGIN, "Code review", _clean(A)) == ""


def test_target_ignores_code_reviewer_notes_heading():
    earlier = [_c(7, _clean(A, heading="## Code reviewer notes"))]
    assert _sticky_target_id(earlier, LOGIN, "Code review", _clean(A)) == ""


def test_target_ignores_details_comment():
    shell = f"<details><summary>x</summary>\n\nbody\n</details>\n\n<!-- reviewed-head: {A} -->"
    assert _sticky_target_id([_c(7, shell)], LOGIN, "Code review", _clean(A)) == ""


def test_target_ignores_mid_body_marker():
    quoted = f"## Code review\n\nOld.\n\n<!-- reviewed-head: {A} -->\n\ntrailer text"
    assert _sticky_target_id([_c(7, quoted)], LOGIN, "Code review", _clean(A)) == ""


def test_target_matches_a_comment_stamped_with_the_attribution_footer():
    foot = "\n\n<!-- claude-attribution --><sub>Written by Claude Code</sub>"
    assert _sticky_target_id([_c(7, _clean(A) + foot)], LOGIN, "Code review", _clean(A)) == "7"
    assert _sticky_target_id([_c(7, _clean(A) + foot + "\n\nmore")], LOGIN, "Code review", _clean(A)) == ""
    assert _sticky_target_id([_c(7, _clean(A) + foot, login="x")], LOGIN, "Code review", _clean(A)) == ""


def test_target_ignores_unmarked_summary():
    degraded = "## Code review\n\nReview unavailable - unparseable output from: review-agent-a"
    assert _sticky_target_id([_c(7, degraded)], LOGIN, "Code review", degraded) == ""


# --- survivor marker -------------------------------------------------------

def test_survivor_comment_ends_with_marker():
    body = cifix.survivor_comment(["PHPUnit"], [], False)
    assert body.endswith("\n\n<!-- ci-fix-survivor -->")


def test_survivor_marker_copies_equal():
    assert CI_SURVIVOR_MARKER == cifix.SURVIVOR_MARKER


# --- live adapter ----------------------------------------------------------

class _Store:
    def __init__(self):
        self.comments, self.patches, self.creates, self.next_id = [], [], [], 100
        self.login_error = self.lookup_error = self.patch_error = False


def _live(store, login="bot"):
    gh = LiveGh.__new__(LiveGh)
    gh._login, gh._code_review_seen = None, {}
    gh.record = lambda action, **kw: None

    def fake_gh(*args, input_text=None):
        if args[:2] == ("api", "user"):
            if store.login_error:
                raise HarnessError("gh", "boom")
            return login + "\n"
        cid = args[1].rsplit("/", 1)[-1]
        return next(c["body"] for c in store.comments if str(c["id"]) == cid)

    def fake_landed(argv, *, label, landed, input_text=None):
        gh.last_landed = landed
        if argv[:2] == ("pr", "comment"):
            store.next_id += 1
            store.creates.append(argv[4])
            store.comments.append({"id": store.next_id, "user": {"login": login}, "body": argv[4]})
        elif "PATCH" in argv:
            if store.patch_error:
                raise HarnessError("gh", "patch refused")
            cid = argv[3].rsplit("/", 1)[-1]
            store.patches.append(cid)
            next(c for c in store.comments if str(c["id"]) == cid)["body"] = json.loads(input_text)["body"]
        return ""

    def fake_comments(pr):
        if store.lookup_error:
            raise HarnessError("gh", "comments read failed")
        return [dict(c) for c in store.comments]

    gh._gh, gh._gh_landed, gh.pr_comments_json = fake_gh, fake_landed, fake_comments
    gh._count_increase_landed = lambda count_fn: None
    return gh


def _marked(sha):
    return f"No issues found.\n\n<!-- reviewed-head: {sha} -->"


def test_second_same_head_clean_review_patches():
    store = _Store()
    gh = _live(store)
    gh.post_review_summary(1, "Code review", _marked(A))
    gh.post_review_summary(1, "Code review", _marked(A))
    assert len(store.comments) == 1
    assert store.patches == ["101"]
    assert store.comments[0]["body"].endswith(f"<!-- reviewed-head: {A} -->")


def test_new_head_creates_new_comment():
    store = _Store()
    gh = _live(store)
    gh.post_review_summary(1, "Code review", _marked(A))
    gh.post_review_summary(1, "Code review", _marked(B))
    assert len(store.comments) == 2
    assert store.patches == []


def test_lookup_failure_creates():
    store = _Store()
    gh = _live(store)
    gh.post_review_summary(1, "Code review", _marked(A))
    store.lookup_error = True
    gh.post_review_summary(1, "Code review", _marked(A))
    assert len(store.comments) == 2
    assert store.patches == []


def test_login_failure_creates_and_retries_lookup():
    store = _Store()
    gh = _live(store)
    store.login_error = True
    gh.post_review_summary(1, "Code review", _marked(A))
    assert len(store.comments) == 1
    assert gh._login is None
    store.login_error = False
    gh.post_review_summary(1, "Code review", _marked(A))
    assert len(store.comments) == 1
    assert len(store.patches) == 1


def test_patch_failure_falls_back_to_create():
    store = _Store()
    gh = _live(store)
    gh.post_review_summary(1, "Code review", _marked(A))
    store.patch_error = True
    gh.post_review_summary(1, "Code review", _marked(A))
    assert len(store.comments) == 2


def test_patch_landed_check_reads_back_by_id():
    store = _Store()
    gh = _live(store)
    gh.post_review_summary(1, "Code review", _marked(A))
    gh.post_review_summary(1, "Code review", _marked(A))
    assert store.patches == ["101"]
    assert gh.last_landed() == (True, "")
    store.comments[0]["body"] = "other text"
    assert gh.last_landed() == (False, None)

    def failing_read(*args, input_text=None):
        raise HarnessError("gh", "read failed")

    gh._gh = failing_read
    assert gh.last_landed() == (False, None)


def test_survivor_repeat_patches_one_comment():
    store = _Store()
    gh = _live(store)
    gh.post_review_summary(1, cifix.SURVIVOR_TITLE, cifix.survivor_comment(["PHPUnit"], [], False))
    gh.post_review_summary(1, cifix.SURVIVOR_TITLE, cifix.survivor_comment(["PHPStan"], [], False))
    assert len(store.comments) == 1
    assert len(store.patches) == 1
    assert "PHPStan" in store.comments[0]["body"]
