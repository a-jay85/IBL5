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
