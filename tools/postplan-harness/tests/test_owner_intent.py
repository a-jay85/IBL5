"""harness/owner_intent.py: the verified reader of the bin/capture-intent intent file."""
import hashlib
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

import runner
from harness import classify, owner_intent

from tests.test_capture_intent import SCRIPT, SID, _user, _write_session

BRANCH = "some-branch"
BODY = ("## Summary\n\nDoes the thing.\n\n"
        "## Declared scope\n\n- `bin/foo`\n- `bin/bar`\n\n"
        "## Test plan\n\n- [x] ran it\n")


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    return h


def _capture(home, texts, *picks, branch=BRANCH):
    """Write a valid intent file through the real writer."""
    _write_session(home, [_user(t) for t in texts])
    env = {"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
           "CLAUDE_CODE_SESSION_ID": SID}
    r = subprocess.run([sys.executable, SCRIPT, "--branch", branch,
                        *[str(p) for p in (picks or range(1, len(texts) + 1))]],
                       env=env, cwd=str(home), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return owner_intent.intent_path(branch)


def _forge(home, data, branch=BRANCH, header=1):
    """Write an intent file with a valid hash over an arbitrary payload."""
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    path = owner_intent.intent_path(branch)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    with open(path, "w") as fh:
        fh.write(f"<!-- capture-intent v{header} sha256={digest} -->\n{payload}\n")
    return path


def _turn(text, **kw):
    t = {"index": 1, "timestamp": "2026-11-11T10:00:00Z", "text": text,
         "redactions": 0, "stripped": []}
    t.update(kw)
    return t


def test_writer_reader_agree(home):
    _capture(home, ["please ship the seat fix"])
    data = owner_intent.load(BRANCH)
    assert data is not None
    assert data["turns"][0]["text"] == "please ship the seat fix"
    assert "please ship the seat fix" in owner_intent.seat_section(BRANCH)


def test_tampered_hash(home):
    path = _capture(home, ["please ship the seat fix"])
    assert owner_intent.load(BRANCH) is not None
    original = open(path).read()
    with open(path, "w") as fh:
        fh.write(original.replace("ship the", "ship  the", 1))
    assert owner_intent.load(BRANCH) is None
    assert owner_intent.seat_section(BRANCH) == ""
    with open(path, "w") as fh:
        fh.write(original.replace("capture-intent v2", "capture-intent v1", 1))
    assert owner_intent.load(BRANCH) is None


def _v2(**kw):
    data = {"version": 2, "branch": BRANCH,
            "sessions": [{"session": SID, "thread": None, "source": "worktree"}],
            "turns": [_turn("do it", session=SID)]}
    data.update(kw)
    return data


def test_load_v1_and_v2(home):
    v1 = {"version": 1, "session": SID, "branch": BRANCH, "turns": [_turn("do it")]}
    _forge(home, v1)
    data = owner_intent.load(BRANCH)
    assert data["sessions"] == [{"session": SID, "thread": None, "source": "pick"}]
    assert [t["session"] for t in data["turns"]] == [SID]
    _forge(home, _v2(), header=2)
    assert owner_intent.load(BRANCH) == _v2()
    v3 = _v2(version=3)
    good = {"session": SID, "thread": "thr-1", "source": "pick"}
    for header, bad in [
            (3, v3), (2, v3), (3, _v2()), (1, _v2()), (2, v1),
            (2, _v2(sessions=[])), (2, _v2(sessions=None)), (2, _v2(sessions=[SID])),
            (2, _v2(sessions=[dict(good, source="guess")])),
            (2, _v2(sessions=[dict(good, thread=7)])),
            (2, _v2(sessions=[dict(good, session=None)])),
            (1, {"version": 1, "branch": BRANCH, "turns": [_turn("do it")]})]:
        _forge(home, bad, header=header)
        assert owner_intent.load(BRANCH) is None, (header, bad)
    _forge(home, _v2(sessions=[good]), header=2)
    assert owner_intent.load(BRANCH) is not None


def test_v2_turn_session_must_be_listed(home):
    other = "89abcdef-4567-89ab-cdef-0123456789ab"
    for turn in (_turn("do it", session=other), _turn("do it")):
        _forge(home, _v2(turns=[_turn("first", session=SID), turn]), header=2)
        assert owner_intent.load(BRANCH) is None


def test_branch_mismatch(home):
    path = _capture(home, ["please ship the seat fix"], branch="other-branch")
    assert owner_intent.load("other-branch") is not None
    os.replace(path, owner_intent.intent_path(BRANCH))
    assert owner_intent.load(BRANCH) is None
    assert owner_intent.load("other-branch") is None
    _forge(home, {"version": 1, "session": SID, "branch": "a/../b", "turns": [_turn("x")]},
           branch="a-b")
    assert owner_intent.load("a/../b") is None


def test_slash_branch_round_trip(home):
    _capture(home, ["please ship the seat fix"], branch="t3/some-branch")
    data = owner_intent.load("t3/some-branch")
    assert data is not None
    assert data["branch"] == "t3/some-branch"
    assert owner_intent.load("t3//some-branch") is None
    assert owner_intent.load("/t3/some-branch") is None


def test_load_rejects_over_cap(home):
    _forge(home, {"version": 1, "session": SID, "branch": BRANCH,
                  "turns": [_turn("x" * 2000), _turn("y" * 2001, index=2)]})
    assert owner_intent.load(BRANCH) is None
    assert owner_intent.seat_section(BRANCH) == ""
    _forge(home, {"version": 1, "session": SID, "branch": BRANCH,
                  "turns": [_turn("x" * 2000), _turn("y" * 2000, index=2)]})
    assert owner_intent.load(BRANCH) is not None


def test_missing_file_is_none(home):
    assert owner_intent.load(BRANCH) is None
    assert owner_intent.seat_section(BRANCH) == ""
    assert owner_intent.pr_section(BRANCH) == ""
    path = _capture(home, ["please ship the seat fix"])
    os.chmod(path, 0)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("running as a user who can read a chmod 000 file")
        assert owner_intent.load(BRANCH) is None
        assert owner_intent.seat_section(BRANCH) == ""
        assert owner_intent.pr_section(BRANCH) == ""
    finally:
        os.chmod(path, 0o600)


def test_pr_section_provenance(home):
    _capture(home, ["line one\n\nline three"])
    section = owner_intent.pr_section(BRANCH)
    assert section.startswith("## Owner request\n\n" + owner_intent.PR_MARKER)
    assert f"session `{SID}`" in section
    assert "The text below is the owner's typed text, byte for byte." in section
    assert "> line one\n>\n> line three" in section
    _forge(home, {"version": 1, "session": SID, "branch": BRANCH,
                  "turns": [_turn("a [REDACTED] b", redactions=1, stripped=["system-reminder"])]})
    section = owner_intent.pr_section(BRANCH)
    assert "byte for byte, except for these changes." in section
    assert "It removed `system-reminder` blocks." in section
    assert "It replaced 1 spans with [REDACTED]" in section


def test_pr_section_v1_unchanged(home):
    """The v1 section, pinned from the code before payload v2 existed."""
    _forge(home, {"version": 1, "session": SID, "branch": BRANCH,
                  "turns": [_turn("line one\n\nline three", redactions=1,
                                  stripped=["system-reminder"])]})
    assert owner_intent.pr_section(BRANCH) == (
        "## Owner request\n\n<!-- owner-request: harness-written -->\n\n"
        "The harness copied these messages from session `0123abcd-4567-89ab-cdef-0123456789ab` "
        "with `bin/capture-intent`. The text below is the owner's typed text, byte for byte, "
        "except for these changes. It removed `system-reminder` blocks. It replaced 1 spans with "
        "[REDACTED] (an email address or a token).\n\n"
        "> **Message at 2026-11-11T10:00:00Z**\n>\n> line one\n>\n> line three\n")


def test_pr_section_trace_back(home):
    other = "89abcdef-4567-89ab-cdef-0123456789ab"
    _forge(home, _v2(
        sessions=[{"session": SID, "thread": "thread:project:a:b", "source": "worktree"},
                  {"session": other, "thread": None, "source": "firing"}],
        turns=[_turn("build it", session=SID), _turn("ship it", session=other)]), header=2)
    section = owner_intent.pr_section(BRANCH)
    assert ("The harness copied these messages with `bin/capture-intent` from "
            f"session `{SID}` (made the worktree) in T3 thread `thread:project:a:b` and "
            f"session `{other}` (fired post-plan). The text below is the owner's typed text, "
            "byte for byte.") in section
    assert "> **Message at 2026-11-11T10:00:00Z** (session `0123abcd`)\n>\n> build it" in section
    assert "> **Message at 2026-11-11T10:00:00Z** (session `89abcdef`)\n>\n> ship it" in section
    _forge(home, _v2(sessions=[{"session": SID, "thread": None, "source": "pick"}]), header=2)
    section = owner_intent.pr_section(BRANCH)
    assert f"session `{SID}` (picked by hand)." in section
    assert "T3 thread" not in section
    assert "session `" not in owner_intent.seat_section(BRANCH)


def test_upsert_after_summary(home):
    _capture(home, ["please ship the seat fix"])
    section = owner_intent.pr_section(BRANCH)
    out = owner_intent.upsert_owner_request(BODY, section)
    summary = out.index("## Summary")
    owner = out.index("## Owner request")
    scope = out.index("## Declared scope")
    assert summary < owner < scope
    assert out[scope:] == BODY[BODY.index("## Declared scope"):]
    assert out.endswith("## Test plan\n\n- [x] ran it\n")
    assert owner_intent.upsert_owner_request(out, section) == out
    appended = owner_intent.upsert_owner_request("no summary here\n", section)
    assert appended.startswith("no summary here\n\n## Owner request")
    assert owner_intent.upsert_owner_request(appended, section) == appended


@pytest.mark.parametrize("fence", ["```", "~~~"])
def test_upsert_ignores_fenced_heading(home, fence):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    summary = f"## Summary\n\ntext\n\n{fence}markdown\n## Notes\nexample\n{fence}\n\n"
    base = summary + "## Testing\n\nx\n"
    out = owner_intent.upsert_owner_request(base, section)
    assert out == summary + section + "\n## Testing\n\nx\n"
    assert owner_intent.upsert_owner_request(out, section) == out
    assert owner_intent.upsert_owner_request(out, "") == base


def test_removal_takes_whole_section_with_fenced_heading():
    old = (f"## Owner request\n\n{owner_intent.PR_MARKER}\n\nold shape\n\n"
           "```markdown\n## Notes\n```\n\nmore\n\n")
    body = "## Summary\n\nx\n\n" + old + "## Testing\n\ny\n"
    assert owner_intent.upsert_owner_request(body, "") == "## Summary\n\nx\n\n## Testing\n\ny\n"


def test_unclosed_fence_hides_no_heading(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\n```markdown\ntext\n\n"
    tail = "## Testing\n\ny\n"
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail
    old = f"## Owner request\n\n{owner_intent.PR_MARKER}\n\n```\nold shape\n\n"
    assert owner_intent.upsert_owner_request("## Summary\n\nx\n\n" + old + tail, "") == (
        "## Summary\n\nx\n\n" + tail)


@pytest.mark.parametrize("block", [
    "```\nrun it\n```\n",
    "```bash\nrun it\n```\n",
    "```\n## Notes\n```\n\n```\nagain\n```\n",
])
def test_stray_fence_closed_later_keeps_one_section(home, block):
    """A code block added later closes the stray fence over the section."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    base = "## Summary\n\nx\n\n```\n\n## Testing\n\ny\n"
    once = owner_intent.upsert_owner_request(base, section)
    edited = once + "\n" + block
    assert owner_intent.upsert_owner_request(edited, section) == edited
    _capture(home, ["the ask", "one more"])
    newer = owner_intent.pr_section(BRANCH)
    out = owner_intent.upsert_owner_request(edited, newer)
    assert out == edited.replace(section, newer)
    assert out.count(owner_intent.PR_MARKER) == 1
    assert owner_intent.upsert_owner_request(out, "") == base + "\n" + block


@pytest.mark.parametrize("later", ["~~~\n", "```\nopen\n", "```bash\nopen\n"])
@pytest.mark.parametrize("block", ["```\nrun it\n```\n", "```bash\nrun it\n```\n"])
@pytest.mark.parametrize("base", [
    "## Summary\n\nx\n\n```\n\n## Testing\n\ny\n",
    "```\n\n## Summary\n\nx\n\n## Testing\n\ny\n",
    "## Summary\n\nx\n\n```\nlog line\n",
    "no summary\n\n```\n",
])
def test_stray_fence_is_found_above_a_later_unclosed_fence(home, base, block, later):
    """A closed block hides the section, and a second fence below it never closes."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    tail = "\n" + block + "\n" + later
    edited = owner_intent.upsert_owner_request(base, section).rstrip("\n") + "\n" + tail
    assert owner_intent.upsert_owner_request(edited, section) == edited
    _capture(home, ["the ask", "one more"])
    newer = owner_intent.pr_section(BRANCH)
    assert owner_intent.upsert_owner_request(edited, newer) == edited.replace(section, newer)
    assert owner_intent.upsert_owner_request(edited, "") == base + tail


@pytest.mark.parametrize("tail", [
    "```\nopen\n",
    "```\nopen\n\n## More\n\nz\n",
    "```\n## Notes\n```\n\n```\nopen\n",
    "more\n\n```\nopen\n",
    "Closes #5\n\n```\nopen\n\n## More\n\nz\n",
])
def test_section_that_ended_the_body_is_found_below_a_stray_fence(home, tail):
    """The fences were added after it, and none of them pair up from there."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    base = "## Summary\n\nx\n\n```\n"
    edited = owner_intent.upsert_owner_request(base, section).rstrip("\n") + "\n\n" + tail
    assert owner_intent.upsert_owner_request(edited, section) == edited
    assert owner_intent.upsert_owner_request(edited, "") == base + "\n" + tail


def test_removal_takes_every_copy(home):
    """A body that already holds the hidden old request and a second copy."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    base = "## Summary\n\nx\n\n```\n\n## Testing\n\ny\n"
    tail = "\n```bash\nrun it\n```\n\n```bash\nopen\n"
    doubled = owner_intent.upsert_owner_request(base, section) + tail + "\n" + section
    assert doubled.count(owner_intent.PR_MARKER) == 2
    out = owner_intent.upsert_owner_request(doubled, "")
    assert out.rstrip("\n") == (base + tail).rstrip("\n")


def test_quote_with_a_stray_fence_below_is_the_text_of_a_hidden_section(home):
    """No rule can part the two, so the copy counts as live and stays a single copy."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    after = "\nmore\n```\n\n## Testing\n\ny\n\n```\nstray\n"
    quoted = "## Summary\n\n```\nintro\n\n" + section + after
    placed = owner_intent.upsert_owner_request("## Summary\n\n```\nintro\n", section)
    assert placed.rstrip("\n") + "\n" + after == quoted
    _capture(home, ["the ask", "one more"])
    newer = owner_intent.pr_section(BRANCH)
    assert owner_intent.upsert_owner_request(quoted, newer) == quoted.replace(section, newer)


@pytest.mark.parametrize("quote", [
    "## Summary\n\nx\n\n## Testing\n\n```\nintro\n\n{}\nmore\n```\n",
    "## Summary\n\nx\n\n```\n{}\nmore\n```\n",
    "## Summary\n\nx\n\n```\nintro\n{}\nmore\n```\n",
])
def test_quote_the_harness_did_not_place_survives_a_stray_fence(home, quote):
    """It stands outside the summary, or has no blank line above it."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    body = quote.format(section) + "\n## Notes\n\ny\n\n```\nstray\n"
    assert owner_intent.upsert_owner_request(body, "") == body
    out = owner_intent.upsert_owner_request(body, section)
    assert out.count(owner_intent.PR_MARKER) == 2
    assert quote[quote.index("```"):].format(section) in out
    assert owner_intent.upsert_owner_request(out, section) == out


@pytest.mark.parametrize("after", ["", "\n```\nstray\n"])
@pytest.mark.parametrize("below", ["\nmore\n", "\n## Quoted\n", ""])
def test_live_section_wins_over_a_quote(home, below, after):
    """The copy in plain sight is updated, and the quote above it stays."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    _capture(home, ["the ask", "one more"])
    newer = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\n```\nintro\n\n" + section + below + "```\n\n"
    tail = "\n## Testing\n\ny\n" + after
    assert owner_intent.upsert_owner_request(head + section + tail, newer) == head + newer + tail


def test_hidden_live_section_wins_over_a_later_quote(home):
    """The stray fence flips the pairs below it, so the quote is the copy in plain sight."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    _capture(home, ["the ask", "one more"])
    newer = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\nx\n\n```\n\n"
    tail = "\n## Testing\n\n```\nintro\n\n" + section + "\nmore\n```\n"
    assert owner_intent.upsert_owner_request(head + section + tail, newer) == head + newer + tail


def test_removal_keeps_a_quote_below_a_hidden_live_section(home):
    """Removing the live copy brings the quote into plain sight, and it stays."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\nx\n\n```\n\n"
    tail = "## Testing\n\n```\nintro\n\n" + section + "\nmore\n```\n"
    out = owner_intent.upsert_owner_request(head + section + "\n" + tail, "")
    assert out == head + tail
    assert owner_intent.upsert_owner_request(out, "") == out


@pytest.mark.parametrize("above", ["", "prose\n\n"])
@pytest.mark.parametrize("below", ["", "\n", "\n## Testing\n\nt\n"])
def test_removal_takes_a_live_section_between_a_closed_and_a_lone_fence(home, above, below):
    """A blank line below the closed fence shows that it is finished and opens no quote."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\nx\n\n```\n## Notes\n```\n\n" + above
    tail = "```\n" + below
    assert owner_intent.upsert_owner_request(head + section + "\n" + tail, "") == head + tail


@pytest.mark.parametrize("below", ["\nmore\n", "\n## Quoted\n", ""])
def test_removal_keeps_a_quote_above_a_live_section(home, below):
    """The call that takes the live copy keeps the quote, which is hidden once it is gone."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\n```\nintro\n\n" + section + below + "```\n\n"
    tail = "## Testing\n\ny\n"
    assert owner_intent.upsert_owner_request(head + section + "\n" + tail, "") == head + tail


def test_lone_fence_below_a_hidden_section_keeps_one_copy(home):
    """A stray fence closed below the section still leaves it the one to replace or remove."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head, tail = "## Summary\n\n```\nstray\n\n", "\n## Testing\n\n```\n"
    body = head + section + tail
    new = section.replace("the ask", "the new ask")
    assert owner_intent.upsert_owner_request(body, section) == body
    assert owner_intent.upsert_owner_request(body, new) == head + new + tail
    assert owner_intent.PR_MARKER not in owner_intent.upsert_owner_request(body, "")


@pytest.mark.parametrize("rule", ["- - -", "* * *", " -  -  - ", "- - - -", "- x\n* * *"])
def test_thematic_break_is_no_list_item(home, rule):
    """An indented fence below it hides a `## ` line to its own closing line."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\n" + rule + "\n\n  ```\n## Notes\n  ```\n\n"
    tail = "## Testing\n\nx\n"
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail


def test_quoted_pr_body_is_left_alone(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = ("## Summary\n\nx\n\n```markdown\n## Summary\n\nq\n\n" + section
            + "\n## Testing\n\nq\n```\n\n")
    tail = "## Testing\n\ny\n"
    assert owner_intent.upsert_owner_request(head + tail, "") == head + tail
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail


@pytest.mark.parametrize("head", ["## Summary\n\nx\n\n```\n", "## Summary\n\nx\n\n```\nlog line\n"])
def test_stray_fence_closed_right_after_section(home, head):
    """The section is last in the body, so only blank lines part it from the closing line."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    edited = owner_intent.upsert_owner_request(head, section) + "```\nrun it\n```\n"
    out = owner_intent.upsert_owner_request(edited, section)
    assert out == edited
    assert out.count(owner_intent.PR_MARKER) == 1
    assert owner_intent.upsert_owner_request(out, "") == head + "\n```\nrun it\n```\n"


@pytest.mark.parametrize("pre", ["", "~~~\n```\n~~~\n\n", "````\n```\n````\n\n"])
@pytest.mark.parametrize("block", [
    "```\nrun\n```\n",
    "```bash\nrun\n```\n",
    "~~~\n```\n~~~\n\n```\nrun\n```\n",
    "```\nrun\n```\n\n```bash\nagain\n```\n",
])
def test_stray_fence_is_found_beside_nested_fences(home, pre, block):
    """A fence line shown inside another block changes the count but not the stray fence."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    base = "## Summary\n\n" + pre + "```\n\n## Testing\n\ny\n"
    edited = owner_intent.upsert_owner_request(base, section) + "\n" + block
    assert owner_intent.upsert_owner_request(edited, section) == edited
    assert edited.count(owner_intent.PR_MARKER) == 1
    assert owner_intent.upsert_owner_request(edited, "") == base + "\n" + block


@pytest.mark.parametrize("after", [
    "", "\n```\nrun\n```\n", "\n```bash\nrun\n```\n", "\n````\n```\n````\n", "\n~~~\n```\n~~~\n",
])
def test_section_quoted_with_text_around_it_is_left_alone(home, after):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\n```\nintro\n\n" + section + "\nmore\n```\n\n"
    tail = "## Testing\n\ny\n" + after
    assert owner_intent.upsert_owner_request(head + tail, "") == head + tail
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail


@pytest.mark.parametrize("after", ["", "\n```\nstray\n"])
def test_section_quoted_in_a_fence_is_left_alone(home, after):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\n```markdown\n" + section + "```\n\n"
    tail = "## Testing\n\ny\n" + after
    assert owner_intent.upsert_owner_request(head + tail, "") == head + tail
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail


def test_upsert_ignores_fenced_owner_request_heading(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\ntext\n\n```markdown\n## Owner request\nexample\n## Testing\n```\n\n"
    base = head + "## Testing\n\nx\n"
    out = owner_intent.upsert_owner_request(base, section)
    assert out == head + section + "\n## Testing\n\nx\n"
    assert owner_intent.upsert_owner_request(out, section) == out
    assert owner_intent.upsert_owner_request(out, "") == base


def test_upsert_ignores_fenced_summary_heading(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "```markdown\n## Summary\nexample\n```\n\n## Summary\n\ntext\n\n"
    out = owner_intent.upsert_owner_request(head + "## Testing\n\nx\n", section)
    assert out == head + section + "\n## Testing\n\nx\n"


@pytest.mark.parametrize("line", [
    "```owner_intent``` now skips fences.",
    "<!--\n```\n-->",
    "<!-- note\n~~~ -->",
])
def test_upsert_no_fence_from_code_span_or_comment(home, line):
    """Inline code and commented-out markers open no fence, so a later block hides nothing."""
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = f"## Summary\n\n{line}\n\n"
    fence = "~~~" if "~~~" in line else "```"
    tail = f"## Testing\n\n{fence}\nrun it\n{fence}\n\n## Notes\n\ny\n"
    out = owner_intent.upsert_owner_request(head + tail, section)
    assert out == head + section + "\n" + tail
    assert owner_intent.upsert_owner_request(out, "") == head + tail


def test_upsert_ignores_commented_heading(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\ntext\n\n<!-- template\n## Owner request\n## Notes -->\n\n"
    out = owner_intent.upsert_owner_request(head + "## Testing\n\nx\n", section)
    assert out == head + section + "\n## Testing\n\nx\n"


def test_comment_opener_inside_fence_hides_nothing(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\n```html\n<!-- open\n```\n\n"
    tail = "## Testing\n\nx\n\n<!-- done -->\n"
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail


def test_strips_stale_harness_section(home):
    stale = ("## Owner request\n\n" + owner_intent.PR_MARKER + "\n\nold quoted text\n")
    body = owner_intent.upsert_owner_request(BODY, stale)
    assert "old quoted text" in body
    out = owner_intent.upsert_owner_request(body, owner_intent.pr_section(BRANCH))
    assert "## Owner request" not in out
    assert "old quoted text" not in out
    assert out == BODY


def test_keeps_model_section_without_file(home):
    body = BODY.replace("## Declared scope", "## Owner request\n\nThe owner asked for X.\n\n"
                        "## Declared scope", 1)
    assert owner_intent.upsert_owner_request(body, owner_intent.pr_section(BRANCH)) == body


def _closing_plan(tmp_path, kind):
    """A plan whose closing line is the backlog block, or a plain `Closes`/`Refs` line."""
    if kind == "block":
        return SimpleNamespace(found=True, backlog_issues=[("closes", 5)], path=None)
    path = tmp_path / "plan.md"
    path.write_text(f"<!-- tracking-issue: {kind} #5 -->\n")
    return SimpleNamespace(found=True, backlog_issues=[], path=str(path))


_CLOSING_LINE = {"block": "Closes a-jay85/IBL5-backlog#5", "closes": "Closes #5",
                 "refs": "Refs #5"}
# Two turns, so the quote has a blank line inside it, and a `## ` line that is not a heading.
_TURNS = ["ship it\n\n## Declared scope\nand the rest", "then merge"]


@pytest.mark.parametrize("base", ["Intro text\n", "## Summary\n\nx\n"])
@pytest.mark.parametrize("kind", ["block", "closes", "refs"])
def test_upsert_keeps_closing_line_after_section(home, tmp_path, kind, base):
    _capture(home, _TURNS)
    section = owner_intent.pr_section(BRANCH)
    plan = _closing_plan(tmp_path, kind)
    body = owner_intent.upsert_owner_request(base, section)
    passes = []
    for _ in range(3):
        closed = runner._apply_backlog_closes(body, plan, lambda *_: None)
        body = owner_intent.upsert_owner_request(closed, section)
        assert body.count(_CLOSING_LINE[kind]) == 1
        assert body.count(owner_intent.PR_MARKER) == 1
        assert body.count(section.rstrip("\n")) == 1
        assert owner_intent.upsert_owner_request(body, section) == body
        passes.append(body)
    assert passes[2] == passes[1]


@pytest.mark.parametrize("base", ["Intro text\n", "## Summary\n\nx\n"])
@pytest.mark.parametrize("kind", ["block", "closes", "refs"])
def test_empty_section_removal_keeps_closing_line(home, tmp_path, kind, base):
    _capture(home, _TURNS)
    plan = _closing_plan(tmp_path, kind)
    published = owner_intent.upsert_owner_request(base, owner_intent.pr_section(BRANCH))
    closed = runner._apply_backlog_closes(published, plan, lambda *_: None)
    out = owner_intent.upsert_owner_request(closed, "")
    assert out == runner._apply_backlog_closes(base, plan, lambda *_: None)


@pytest.mark.parametrize("tail", [
    "<!-- backlog-closes:start -->\nCloses a-jay85/IBL5-backlog#5\n<!-- backlog-closes:end -->\n",
    "Closes #5\n", "Refs #5\n"])
@pytest.mark.parametrize("old", [
    owner_intent.PR_MARKER + "\n\nold quoted text\n",
    "The owner asked for X.\n"])
def test_section_without_quote_keeps_closing_line(home, old, tail):
    _capture(home, _TURNS)
    section = owner_intent.pr_section(BRANCH)
    body = "## Summary\n\nx\n\n## Owner request\n\n" + old + "\n" + tail
    out = owner_intent.upsert_owner_request(body, section)
    assert out == "## Summary\n\nx\n\n" + tail.rstrip("\n") + "\n\n" + section + "\n"
    assert owner_intent.upsert_owner_request(out, section) == out


_FIX_REC = {"status": "fixed", "retry": "passed", "failed_cmd": "git push", "gate_excerpt": "x"}


@pytest.mark.parametrize("old", ["", "## Owner request\n\n" + owner_intent.PR_MARKER + "\n\nold text\n\n"])
def test_section_stays_outside_gate_fix_block(home, old):
    _capture(home, _TURNS)
    section = owner_intent.pr_section(BRANCH)
    block = classify.render_gate_fix(_FIX_REC)
    body = classify.upsert_gate_fix("## Summary\n\nx\n\n" + old, block)
    out = owner_intent.upsert_owner_request(body, section)
    assert out == "## Summary\n\nx\n\n" + section + "\n" + block + "\n"
    assert owner_intent.upsert_owner_request(out, section) == out
    assert section in classify.upsert_gate_fix(out, block)
    assert section in classify.upsert_gate_fix(out, "")
    assert owner_intent.upsert_owner_request(out, "") == "## Summary\n\nx\n\n" + block + "\n"


def test_later_blockquote_is_kept(home):
    _capture(home, _TURNS)
    section = owner_intent.pr_section(BRANCH)
    tail = "> [!WARNING]\n> Read this first.\n"
    body = "## Summary\n\nx\n\n" + section + "\n" + tail
    assert owner_intent.upsert_owner_request(body, "") == "## Summary\n\nx\n\n" + tail
    out = owner_intent.upsert_owner_request(body, section)
    assert out.count(tail.rstrip("\n")) == 1 and out.count(owner_intent.PR_MARKER) == 1


LIST_FENCES = {
    "four_columns": "    ```\n",
    "tab": "\t```\n",
    "bullet_item": "- step\n\n  ```\n  code\n",
    "numbered_item": "1. step\n   ```\n   code\n",
    "nested_item": "- a\n  - b\n\n  ```\n  code\n",
    "item_comment": "- step\n\n  <!-- open\n",
}
CODE = "```\n--> x\n```\n"


@pytest.mark.parametrize("marker", LIST_FENCES.values(), ids=LIST_FENCES)
def test_indented_marker_hides_no_later_heading(home, marker):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head, tail = "## Summary\n\n" + marker + "\n", "## Testing\n\n" + CODE
    out = owner_intent.upsert_owner_request(head + tail, section)
    assert out == head + section + "\n" + tail
    assert owner_intent.upsert_owner_request(out, section) == out


@pytest.mark.parametrize("marker", LIST_FENCES.values(), ids=LIST_FENCES)
def test_replacing_section_with_indented_marker_keeps_next_section(home, marker):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    tail = "## Testing\n\n" + CODE
    body = "## Summary\n\nx\n\n## Owner request\n\n" + marker + "\n" + tail
    assert owner_intent.upsert_owner_request(body, section) == (
        "## Summary\n\nx\n\n" + section + "\n" + tail)


@pytest.mark.parametrize("fence", [
    "  ```\n## Notes\n  ```\n",
    "- step\n\ntext\n\n  ```\n## Notes\n  ```\n",
    "- step\n ```\n## Notes\n ```\n",
    "```\n    ```\n## Notes\n```\n",
    "- step\n\n  ```\n  c\n  ```\ntext\n  ```\n## Notes\n  ```\n",
    "* step\n> quote\n  ```\n## Notes\n  ```\n",
    "- # title\ntext\n  ```\n## Notes\n  ```\n",
    "- step\n\n      code\ntext\n  ```\n## Notes\n  ```\n",
])
def test_fence_outside_a_list_item_still_hides(home, fence):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head, tail = "## Summary\n\n" + fence + "\n", "## Testing\n\nx\n"
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail


@pytest.mark.parametrize("item", ["- step\n#tag\n", "- > quote\ntext\n"])
def test_line_that_continues_a_paragraph_keeps_the_list_item_open(home, item):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head, tail = "## Summary\n\n" + item + "  ```\n  code\n", "## Notes\n\n" + CODE
    assert owner_intent.upsert_owner_request(head + tail, section) == head + "\n" + section + "\n" + tail


def test_closed_fence_in_list_item_leaves_later_fence_alone(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\n- step\n\n  ```\n  code\n  ```\n\n```\n## Notes\n```\n\n"
    tail = "## Testing\n\nx\n"
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail


LIST_FENCES = ["- ```\n  code\n  ```\n", "1. ~~~sh\n   code\n   ~~~\n",
               "- step\n  - ```\n    code\n    ```\n", "- 1. ```\n     code\n     ```\n"]


@pytest.mark.parametrize("fence", LIST_FENCES)
def test_fence_on_a_list_marker_line_pairs_with_its_closing_line(home, fence):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head = "## Summary\n\n```\n## Notes\n```\ntext\n\n"
    assert owner_intent.upsert_owner_request(head + section + "\n" + fence, "").count(
        owner_intent.PR_MARKER) == 0
    tail = "## Testing\n\n" + CODE
    assert owner_intent.upsert_owner_request(head + fence + "\n" + tail, section) == (
        head + fence + "\n" + section + "\n" + tail)


@pytest.mark.parametrize("fence", LIST_FENCES)
def test_replace_below_a_stray_fence_with_a_later_list_fence(home, fence):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    once = owner_intent.upsert_owner_request("## Summary\n\n```\nx\n", section)
    again = owner_intent.upsert_owner_request(once + "\n" + fence, section)
    assert again.count(owner_intent.PR_MARKER) == 1


def test_fence_after_an_indented_marker_is_code(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head, tail = "## Summary\n\nx\n\n    - ```\n\n", "## Testing\n\n" + CODE
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail


def test_empty_comment_is_closed(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    head, tail = "## Summary\n\n<!-->\n\n", "## Testing\n\n<!-- x -->\n"
    assert owner_intent.upsert_owner_request(head + tail, section) == head + section + "\n" + tail


def test_unclosed_comment_gives_one_section(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    once = owner_intent.upsert_owner_request("## Summary\n\n<!-- open\n\n## Testing\n\nx\n", section)
    assert owner_intent.upsert_owner_request(once, section) == once
    assert once.count(owner_intent.PR_MARKER) == 1


def test_fenced_closing_line_does_not_end_section(home):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    body = "## Summary\n\nx\n\n## Owner request\n\n```\nCloses #5\n```\n\nCloses #6\n"
    assert owner_intent.upsert_owner_request(body, section) == (
        "## Summary\n\nx\n\nCloses #6\n\n" + section + "\n")


@pytest.mark.parametrize("above", ["", "```\n## Notes\n```\n\n"])
@pytest.mark.parametrize("below", ["```\n## x\n```\n\n", "```\n\n## x\n\n```\n\n"])
def test_heading_in_a_closed_fence_below_does_not_hide_the_live_section(home, above, below):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    body = f"## Summary\n\n{above}{section}\n{below}## Testing\n\nt\n"
    assert owner_intent.PR_MARKER not in owner_intent.upsert_owner_request(body, "")
    once = owner_intent.upsert_owner_request(body, section)
    assert once.count(owner_intent.PR_MARKER) == 1


@pytest.mark.parametrize("quote", ["```\nintro\n\n{}more\n```\n", "```\nintro\n\n{}\n```\n"])
@pytest.mark.parametrize("below", ["", "\n## Testing\n\nt\n", "\nCloses #5\n"])
def test_quote_in_a_closed_fence_is_kept_beside_a_visible_section(home, quote, below):
    _capture(home, ["the ask"])
    section = owner_intent.pr_section(BRANCH)
    quoted = quote.format(section.replace("the ask", "a quoted ask"))
    body = f"## Summary\n\nx\n\n{quoted}{below}"
    assert owner_intent.upsert_owner_request(body, "") == body
    once = owner_intent.upsert_owner_request(body, section)
    assert quoted in once and section in once.replace(quoted, "")
    assert owner_intent.upsert_owner_request(once, section) == once


RUNNER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runner.py")


def _line_index(lines, needle):
    hits = [i for i, ln in enumerate(lines) if needle in ln]
    assert len(hits) == 1, (needle, hits)
    return hits[0]


def test_runner_wires_owner_section():
    lines = open(RUNNER).read().splitlines()
    create = _line_index(lines, 'pr = gh.pr_create(copy["title"], create_body, pr_base)')
    phase6 = _line_index(lines, 'body = _merge_danger_body(body, worktree, diff, log, "phase6", state_dir=_md_sd, slug=slug)')
    upsert_create = _line_index(
        lines, "create_body = owner_intent.upsert_owner_request(create_body, _owner)")
    upsert_phase6 = _line_index(lines, "body = owner_intent.upsert_owner_request(body, _owner)")
    assert upsert_create < create and create - upsert_create < 10
    assert upsert_phase6 < phase6 and phase6 - upsert_phase6 < 5
    gates = [i for i, ln in enumerate(lines)
             if '_owner = "" if plan.found else owner_intent.pr_section(res.slug)' in ln]
    assert len(gates) == 2
    assert gates[0] == upsert_create - 1 and gates[1] == upsert_phase6 - 1


def test_owner_intent_is_arming_path():
    from harness.gate_backtest import detect_gate_changes
    owner = "tools/postplan-harness/harness/owner_intent.py"
    seat = "tools/postplan-harness/harness/slim_review.py"
    changes = detect_gate_changes([("A", owner), ("M", seat)], lambda p: None, {})
    got = {c.path: (c.kind, c.state) for c in changes}
    assert got == {owner: ("arming-harness", "not-replayable"),
                   seat: ("arming-harness", "not-replayable")}


@pytest.mark.parametrize("quote", [
    f"```\n## Owner request\n\n{owner_intent.PR_MARKER}\n```",
    f"The marker is `{owner_intent.PR_MARKER}`.",
])
def test_removal_keeps_a_hand_written_section_that_quotes_the_marker(quote):
    body = f"## Summary\n\nx\n\n## Owner request\n\nHand written words.\n\n{quote}\n\n## Testing\n\ny\n"
    assert owner_intent.upsert_owner_request(body, "") == body
