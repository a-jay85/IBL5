"""bin/capture-intent: copies chosen owner turns from a session transcript into an intent file."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time

import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SCRIPT = os.path.join(REPO, "bin", "capture-intent")
SID = "0123abcd-4567-89ab-cdef-0123456789ab"
BRANCH = "some-branch"


def _user(text, **kw):
    row = {"type": "user", "sessionId": SID, "timestamp": "2026-11-11T10:00:00Z",
           "entrypoint": "cli", "promptSource": "typed", "gitBranch": BRANCH,
           "message": {"role": "user", "content": text}}
    row.update(kw)
    return {k: v for k, v in row.items() if v is not None}


def _t3_db(path, messages, sid=SID, thread="thr-1"):
    """A T3 state DB holding one thread; `messages` are payload dicts, or raw payload strings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE orchestration_v2_projection_provider_threads (payload_json TEXT)")
    con.execute("CREATE TABLE orchestration_v2_projection_messages "
                "(thread_id TEXT, role TEXT, payload_json TEXT)")
    con.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES (?)",
                (json.dumps({"appThreadId": thread, "nativeThreadRef": {"nativeId": sid}}),))
    for m in messages:
        con.execute("INSERT INTO orchestration_v2_projection_messages VALUES (?, 'user', ?)",
                    (thread, m if isinstance(m, str) else json.dumps(m)))
    con.commit()
    con.close()
    return path


def _msg(text, by="user", **kw):
    return {"text": text, "createdBy": by, **kw}


def _t3(text, **kw):
    return _user(text, entrypoint="t3-code", promptSource="sdk", **kw)


def _listed(home, cwd, **env):
    """The preview column of --list, in order."""
    r = _run(home, cwd, "--list", env_extra=env or None)
    assert r.returncode == 0, r.stderr
    return [ln.split("\t", 2)[2] for ln in r.stdout.splitlines()]


def _write_session(home, rows, sid=SID, project="-Users-x-repo"):
    d = home / ".claude" / "projects" / project
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{sid}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def _dirs(tmp_path):
    home = tmp_path / "home"
    cwd = tmp_path / "cwd"
    home.mkdir(exist_ok=True)
    cwd.mkdir(exist_ok=True)
    return home, cwd


def _run(home, cwd, *args, sid=SID, env_extra=None):
    env = {"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    if sid is not None:
        env["CLAUDE_CODE_SESSION_ID"] = sid
    if env_extra:
        env.update(env_extra)
    return subprocess.run([sys.executable, SCRIPT, *args], env=env, cwd=str(cwd),
                          capture_output=True, text=True)


def _out(home, branch=BRANCH):
    return home / "claude-plans" / "_intent" / f"{branch}.md"


def _payload(home, branch=BRANCH):
    header, payload = _out(home, branch).read_text().splitlines()[:2]
    return header, json.loads(payload)


def test_byte_for_byte(tmp_path):
    home, cwd = _dirs(tmp_path)
    text = "  leading spaces kept\n\n\ninner blank lines kept\n  trailing line  "
    _write_session(home, [_user("first"), _user(text)])
    r = _run(home, cwd, "--branch", BRANCH, "2")
    assert r.returncode == 0, r.stderr
    _, data = _payload(home)
    assert data["turns"][0]["text"] == text
    assert data["turns"][0]["index"] == 2
    assert data["turns"][0]["stripped"] == []
    assert data["turns"][0]["redactions"] == 0


def test_skips_non_user(tmp_path):
    home, cwd = _dirs(tmp_path)
    rows = [
        _user("real one"),
        {"type": "user", "sessionId": SID, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t", "content": "tool output"}]}},
        {"type": "user", "sessionId": SID, "message": {"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "data": "AAAA"}},
            {"type": "text", "text": "image paste"}]}},
        {"type": "assistant", "sessionId": SID, "message": {"role": "assistant", "content": "assistant text"}},
        _user("meta row", isMeta=True),
        _user("sidechain row", isSidechain=True),
        _user("real two"),
    ]
    _write_session(home, rows)
    r = _run(home, cwd, "--branch", BRANCH, "--list")
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("1\t") and lines[0].endswith("real one")
    assert lines[1].startswith("2\t") and lines[1].endswith("real two")
    for skipped in ("tool output", "image paste", "assistant text", "meta row", "sidechain row"):
        assert skipped not in r.stdout
    r = _run(home, cwd, "--branch", BRANCH, "2")
    assert r.returncode == 0, r.stderr
    assert _payload(home)[1]["turns"][0]["text"] == "real two"


def test_strips_wrappers(tmp_path):
    home, cwd = _dirs(tmp_path)
    raw = ("please fix the thing\n"
           "<system-reminder>\nnoise\n</system-reminder>\n"
           "<t3_context kind=\"x\">\nmore noise\n</t3_context>\n")
    _write_session(home, [_user(raw)])
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 0, r.stderr
    turn = _payload(home)[1]["turns"][0]
    assert turn["text"] == "please fix the thing"
    assert turn["stripped"] == ["system-reminder", "t3_context"]
    assert "noise" not in turn["text"]


def test_unclosed_wrapper_kept(tmp_path):
    home, cwd = _dirs(tmp_path)
    raw = "the <system-reminder> tag shows up mid-sentence and is never closed\n"
    _write_session(home, [_user(raw)])
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 0, r.stderr
    turn = _payload(home)[1]["turns"][0]
    assert turn["text"] == raw
    assert turn["stripped"] == []


def test_typed_tag_before_real_wrapper_keeps_owner_text(tmp_path):
    home, cwd = _dirs(tmp_path)
    raw = ("use <system-reminder> tags here, then more owner text\n"
           "<system-reminder>\nreal noise\n</system-reminder>\n")
    _write_session(home, [_user(raw)])
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 0, r.stderr
    turn = _payload(home)[1]["turns"][0]
    assert turn["text"] == "use <system-reminder> tags here, then more owner text"
    assert "real noise" not in turn["text"]


def test_session_env_unset(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("hello")])
    r = _run(home, cwd, "--branch", BRANCH, "1", sid=None)
    assert r.returncode == 2
    assert "no session id" in r.stderr
    assert not _out(home).exists()
    r = _run(home, cwd, "--branch", BRANCH, "--session", SID, "1", sid=None)
    assert r.returncode == 0, r.stderr
    assert _out(home).exists()


def test_session_env_empty(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("hello")])
    r = _run(home, cwd, "--branch", BRANCH, "1", sid="")
    assert r.returncode == 2
    assert "no session id" in r.stderr
    assert not _out(home).exists()


def test_session_not_uuid(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("hello")])
    r = _run(home, cwd, "--branch", BRANCH, "--session",
             "../00000000-0000-0000-0000-000000000000", "1", sid=None)
    assert r.returncode == 2
    assert r.stderr.startswith("capture-intent: ")
    assert not _out(home).exists()


def test_bad_turn_index(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("one"), _user("two")])
    for bad in ("0", "3", "abc"):
        r = _run(home, cwd, "--branch", BRANCH, bad)
        assert r.returncode == 2, (bad, r.stderr)
        assert r.stderr.startswith("capture-intent: ")
        assert not _out(home).exists()


def test_transcript_ambiguous_or_missing(tmp_path):
    home, cwd = _dirs(tmp_path)
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 3
    assert "missing" in r.stderr
    _write_session(home, [_user("a")], project="-proj-one")
    _write_session(home, [_user("b")], project="-proj-two")
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 3
    assert "ambiguous" in r.stderr
    assert not _out(home).exists()


def test_redacts_email(tmp_path):
    home, cwd = _dirs(tmp_path)
    addr = "someone" + "@" + "example.com"
    raw = f"mail {addr} and also {addr}; ping @a-jay85 and user@localhost"
    _write_session(home, [_user(raw)])
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 0, r.stderr
    turn = _payload(home)[1]["turns"][0]
    assert turn["text"] == "mail [REDACTED] and also [REDACTED]; ping @a-jay85 and user@localhost"
    assert turn["redactions"] == 2


def test_redacts_token(tmp_path):
    home, cwd = _dirs(tmp_path)
    gh = "gh" + "p_" + "A" * 36
    sk = "s" + "k-" + "b" * 24
    raw = f"token {gh} and key {sk} but sk-short stays"
    _write_session(home, [_user(raw)])
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 0, r.stderr
    turn = _payload(home)[1]["turns"][0]
    assert turn["text"] == "token [REDACTED] and key [REDACTED] but sk-short stays"
    assert turn["redactions"] == 2


def test_over_cap_refused(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("x" * 2500), _user("y" * 1501), _user("z" * 1500)])
    r = _run(home, cwd, "--branch", BRANCH, "1", "2")
    assert r.returncode == 4
    assert "cap" in r.stderr
    assert not _out(home).exists()
    r = _run(home, cwd, "--branch", BRANCH, "1", "3")
    assert r.returncode == 0, r.stderr
    assert sum(len(t["text"].encode()) for t in _payload(home)[1]["turns"]) == 4000


def test_writes_outside_repo(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("ship the thing")])
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 0, r.stderr
    out = _out(home)
    assert out.exists()
    assert not (cwd / "claude-plans").exists()
    assert not out.resolve().is_relative_to(REPO)
    lines = out.read_text().split("\n")
    assert lines[2:] == [""]
    header, payload = lines[0], lines[1]
    digest = hashlib.sha256(payload.encode()).hexdigest()
    assert header == f"<!-- capture-intent v2 sha256={digest} -->"
    data = json.loads(payload)
    assert data["version"] == 2 and data["branch"] == BRANCH
    assert data["sessions"] == [{"session": SID, "thread": None, "source": "pick"}]
    assert [t["session"] for t in data["turns"]] == [SID]


def test_slash_branch_writes_nested_file(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("ship it")])
    r = _run(home, cwd, "--branch", "t3/some-branch", "1")
    assert r.returncode == 0, r.stderr
    _, data = _payload(home, "t3/some-branch")
    assert data["branch"] == "t3/some-branch"


def test_bad_branch_names_refused(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("ship it")])
    for bad in ("/abs", "t3/", "a//b", "a/../b", "a/.hidden", "..", "HEAD", "master"):
        r = _run(home, cwd, "--branch", bad, "1")
        assert r.returncode == 2, bad
        assert "bad branch name" in r.stderr, bad
    assert not (home / "claude-plans" / "_intent").exists() or \
        not any((home / "claude-plans" / "_intent").rglob("*.md"))


def test_list_drops_machine_rows(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [
        _user("owner one"),
        _user("This session is being continued from a previous conversation", isCompactSummary=True),
        _user("a task ended", origin={"kind": "task-notification"}),
        _user("system text", promptSource="system"),
        _user("owner two"),
    ])
    assert _listed(home, cwd) == ["owner one", "owner two"]
    r = _run(home, cwd, "--branch", BRANCH, "2")
    assert r.returncode == 0, r.stderr
    assert _payload(home)[1]["turns"][0]["text"] == "owner two"


def test_machine_prefix_near_miss_kept(tmp_path):
    home, cwd = _dirs(tmp_path)
    near = ["[T3 Code: the agent is slow]", "see <task-notification> above"]
    _write_session(home, [
        _user(near[0]),
        _user('[T3 Code: scheduled task "x:1" sent this message automatically] do it'),
        _user('[T3 Code: the agent in T3 thread "thread:1" sent this message] hello'),
        _user("<command-name>/clear</command-name>"),
        _user("<local-command-stdout>ok</local-command-stdout>"),
        _user("<task-notification>\n<task-id>1</task-id>"),
        _user("<system-reminder>\nx\n</system-reminder>\n<task-notification>late</task-notification>"),
        _user(near[1]),
    ])
    assert _listed(home, cwd) == near


def test_image_turn_kept_tool_result_dropped(tmp_path):
    home, cwd = _dirs(tmp_path)
    image = {"type": "image", "source": {"type": "base64", "data": "AAAA"}}
    _write_session(home, [
        _user([{"type": "tool_result", "tool_use_id": "t", "content": "tool output"}]),
        _user([image, {"type": "text", "text": "look at this"}]),
        _user([image]),
        _user([{"type": "text", "text": "words"},
               {"type": "tool_result", "tool_use_id": "t", "content": "mixed"}]),
    ])
    assert _listed(home, cwd) == ["look at this", "(image only)"]
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 0, r.stderr
    turn = _payload(home)[1]["turns"][0]
    assert turn["text"] == "look at this"
    assert turn["stripped"] == ["image"]
    r = _run(home, cwd, "--branch", BRANCH, "2")
    assert r.returncode == 4
    assert "empty after stripping" in r.stderr


def test_origin_entrypoint(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [
        _user("typed by the owner"),
        _user("cli but not typed", promptSource="sdk"),
        _user("headless prompt", entrypoint="sdk-cli", promptSource="sdk"),
        _user("typed-looking headless prompt", entrypoint="sdk-cli"),
        _user("no entrypoint", entrypoint=None),
        _user("unknown entrypoint", entrypoint="sdk-py"),
    ])
    assert _listed(home, cwd) == ["typed by the owner"]
    _write_session(home, [_user("headless prompt", entrypoint="sdk-cli")])
    assert _listed(home, cwd) == []
    r = _run(home, cwd, "--branch", BRANCH, "1")
    assert r.returncode == 2
    assert not _out(home).exists()


def test_t3_origin_from_db(tmp_path):
    """Labels name createdBy/creationSource: user/web and user/server count as the owner;
    agent/server, agent/mcp and user/web rows with a machine key do not."""
    home, cwd = _dirs(tmp_path)
    long_owner = "please make the outcome bot judge plan-blind work too"
    db = _t3_db(tmp_path / "t3.sqlite", [
        _msg("from the web client", creationSource="web"),
        _msg("from the server client", creationSource="server"),
        _msg("agent on the server", by="agent", creationSource="server"),
        _msg("agent over mcp", by="agent", creationSource="mcp"),
        _msg("scheduled prompt", scheduledTaskId="scheduled-task:1"),
        _msg("pushed notice", notification={"kind": "pr"}),
        _msg("said by both"),
        _msg("said by both", by="agent"),
        _msg(long_owner),
    ])
    _write_session(home, [
        _t3("from the web client"),
        _t3("<system-reminder>\nnoise\n</system-reminder>\nfrom the server client"),
        _t3("agent on the server"),
        _t3("agent over mcp"),
        _t3("scheduled prompt"),
        _t3("pushed notice"),
        _t3("said by both"),
        _t3("never sent through T3 Code at all"),
        _t3(long_owner + " ok"),
    ])
    listed = _listed(home, cwd, IBL5_T3_STATE_DB=str(db))
    assert [ln.split("noise")[-1].replace(" </system-reminder> ", "") for ln in listed] == [
        "from the web client", "from the server client", long_owner + " ok"]


def test_t3_quoted_owner_text_does_not_claim_machine_turn(tmp_path):
    home, cwd = _dirs(tmp_path)
    owner = "ship the outcome bot fix today"
    assert len(owner) == 30
    machine = f"Update on your run. The owner said: {owner}. " + "z" * 220
    db = _t3_db(tmp_path / "t3.sqlite", [_msg(owner)])
    _write_session(home, [_t3(owner), _t3(machine)])
    assert _listed(home, cwd, IBL5_T3_STATE_DB=str(db)) == [owner]


def test_t3_short_reply_does_not_claim_machine_turn(tmp_path):
    home, cwd = _dirs(tmp_path)
    db = _t3_db(tmp_path / "t3.sqlite", [_msg("continue now")])
    _write_session(home, [_t3("continue now"), _t3("continue now!")])
    assert _listed(home, cwd, IBL5_T3_STATE_DB=str(db)) == ["continue now"]


THREAD_LINK = "[Old thread](t3-context://v1/thread/thread_ab-1)"
ATTACHED = '\n\n[Attached image "a.png" is saved at: /Users/x/.t3/userdata/attachments/a.png]'


@pytest.mark.parametrize("sent, seen", [
    (f"as in {THREAD_LINK} do it", "as in [Thread: Old thread; ref=thread_ab-1] do it"),
    ("is [#12](t3-context://v1/review-comment/review-comment_pr-1) ok?",
     "is [Review comment: #12; ref=review-comment_pr-1] ok?"),
    ("see ![a [1].png](t3-context://v1/image/image_9)",
     "see [Image: a [1].png; ref=image_9]\n" + ATTACHED),
    ("why [Note: this] is [Old](t3-context://v1/thread/t-1)",
     "why [Note: this] is [Thread: Old; ref=t-1]"),
    ("see [Parity: loop](t3-context://v1/thread/t-1) now",
     "see [Thread: Parity: loop; ref=t-1] now"),
    ("that's red", "that's red" + ATTACHED + ATTACHED),
], ids=["thread", "pr", "image", "owner-bracket", "colon-title", "attachments"])
def test_t3_references_and_attachments_stay_owner_turns(tmp_path, sent, seen):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_t3(seen)])
    db = _t3_db(tmp_path / "t3.sqlite", [_msg(sent)])
    assert len(_listed(home, cwd, IBL5_T3_STATE_DB=str(db))) == 1
    r = _run(home, cwd, "--branch", BRANCH, "1", env_extra={"IBL5_T3_STATE_DB": str(db)})
    assert r.returncode == 0, r.stderr
    assert "saved at" not in _payload(home)[1]["turns"][0]["text"]
    db = _t3_db(tmp_path / "agent.sqlite", [_msg(sent, by="agent")])
    assert _listed(home, cwd, IBL5_T3_STATE_DB=str(db)) == []


def test_t3_reference_near_misses_stay_out(tmp_path):
    home, cwd = _dirs(tmp_path)
    db = _t3_db(tmp_path / "t3.sqlite", [_msg(f"do {THREAD_LINK}"), _msg("that's red")])
    _write_session(home, [
        _t3("do [Thread: Old thread; ref=thread_other]"),
        _t3("report on [Thread: Old thread; ref=thread_ab-1]"),
        _t3("that's red" + ATTACHED + "\nand more machine text"),
    ])
    assert _listed(home, cwd, IBL5_T3_STATE_DB=str(db)) == []


def test_t3_db_failures_fail_closed(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_t3("owner text")])
    no_tables = tmp_path / "empty.sqlite"
    sqlite3.connect(no_tables).close()
    not_json = _t3_db(tmp_path / "bad.sqlite", [_msg("owner text"), "{not json"])
    for db in (tmp_path / "missing.sqlite", no_tables, not_json):
        assert _listed(home, cwd, IBL5_T3_STATE_DB=str(db)) == [], db
        assert not (tmp_path / "missing.sqlite").exists()


def test_t3_db_env_unset_and_empty(tmp_path):
    """Unset and empty both read $HOME/.t3/userdata/statev2.sqlite."""
    home, cwd = _dirs(tmp_path)
    _t3_db(home / ".t3" / "userdata" / "statev2.sqlite", [_msg("owner text")])
    _write_session(home, [_t3("owner text")])
    assert _listed(home, cwd) == ["owner text"]
    assert _listed(home, cwd, IBL5_T3_STATE_DB="") == ["owner text"]
    assert _listed(home, cwd, IBL5_T3_STATE_DB=str(tmp_path / "other.sqlite")) == []


@pytest.mark.parametrize("env, thread", [
    ({}, None),
    ({"T3CODE_THREAD_ID": ""}, None),
    ({"T3CODE_THREAD_ID": "a b"}, None),
    ({"T3CODE_THREAD_ID": "x" * 129}, None),
    ({"T3CODE_THREAD_ID": "thr-1"}, "thr-1"),
])
def test_thread_id_env(tmp_path, env, thread):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("ship it")])
    r = _run(home, cwd, "--branch", BRANCH, "1", env_extra=env)
    assert r.returncode == 0, r.stderr
    assert _payload(home)[1]["sessions"][0]["thread"] == thread


def test_thread_id_comes_from_the_db_or_the_firing_shell_only(tmp_path):
    home, cwd = _dirs(tmp_path)
    db = _t3_db(tmp_path / "t3.sqlite", [_msg("owner text")], thread="thread:project:a:b")
    _write_session(home, [_t3("owner text")])
    r = _run(home, cwd, "--branch", BRANCH, "1",
             env_extra={"IBL5_T3_STATE_DB": str(db), "T3CODE_THREAD_ID": "thr-1"})
    assert r.returncode == 0, r.stderr
    assert _payload(home)[1]["sessions"][0]["thread"] == "thread:project:a:b"
    _write_session(home, [_user("typed", sessionId=SID2)], sid=SID2)
    r = _run(home, cwd, "--branch", BRANCH, "--session", SID2, "1",
             env_extra={"T3CODE_THREAD_ID": "thr-1"})
    assert r.returncode == 0, r.stderr
    assert [x["thread"] for x in _payload(home)[1]["sessions"]] == ["thread:project:a:b", None]


SID2 = "89abcdef-4567-89ab-cdef-0123456789ab"


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@localhost",
                    *args], check=True, capture_output=True, text=True)


def _repo(tmp_path):
    """A main checkout on master plus a worktree on BRANCH."""
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q", "-b", "master")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    return main, _worktree(main, BRANCH)


def _worktree(main, branch):
    """A worktree on `branch`, or a detached one when `branch` is None."""
    wt = main.parent / f"wt-{branch or 'detached'}"
    _git(main, "worktree", "add", "-q", *(["-b", branch] if branch else ["--detach"]), str(wt))
    return wt


def _mark(wt, sid):
    """Save `sid` as the session that made `wt`, where bin/wt-new saves it."""
    git_dir = subprocess.run(["git", "-C", str(wt), "rev-parse", "--absolute-git-dir"],
                             check=True, capture_output=True, text=True).stdout.strip()
    with open(os.path.join(git_dir, "wt-new-session"), "w") as fh:
        fh.write(sid + "\n")


def _auto(home, wt, sid=SID, **kw):
    return _run(home, wt, "--auto", "--worktree", str(wt), "--branch", BRANCH, sid=sid, **kw)


def _texts(home):
    return [(t["text"], t["session"]) for t in _payload(home)[1]["turns"]]


def test_auto_saved_session(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _mark(wt, SID)
    _write_session(home, [_user("please fix it"), _user("headless", entrypoint="sdk-cli"),
                          _user("and ship it")])
    for firing in (None, SID):
        r = _auto(home, wt, sid=firing)
        assert r.returncode == 0, r.stderr
        assert _payload(home)[1]["sessions"] == [
            {"session": SID, "thread": None, "source": "worktree"}]
        assert _texts(home) == [("please fix it", SID), ("and ship it", SID)]
        _out(home).unlink()


def test_auto_two_sessions_owner_only(tmp_path):
    """Both sessions are read: `(firing,)` alone would lose the saved session's turns."""
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _mark(wt, SID2)
    _write_session(home, [_user("run the plan", entrypoint="sdk-cli", sessionId=SID2)], sid=SID2)
    _write_session(home, [_user("ship that branch", timestamp="2026-11-11T11:00:00Z")])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert _texts(home) == [("ship that branch", SID)]
    assert [x["source"] for x in _payload(home)[1]["sessions"]] == ["firing"]
    _out(home).unlink()
    _write_session(home, [
        _user("build it", sessionId=SID2, timestamp="2026-11-11T10:00:00Z"),
        _user("one more thing", sessionId=SID2, timestamp="2026-11-11T12:00:00Z")], sid=SID2)
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert _texts(home) == [("build it", SID2), ("ship that branch", SID), ("one more thing", SID2)]
    assert _payload(home)[1]["sessions"] == [
        {"session": SID2, "thread": None, "source": "worktree"},
        {"session": SID, "thread": None, "source": "firing"}]


def test_auto_no_saved_session_uses_firing(tmp_path):
    """The firing session is read too: `(saved,)` alone would find no session here."""
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [_user("please fix it")])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert _texts(home) == [("please fix it", SID)]
    assert _payload(home)[1]["sessions"][0]["source"] == "firing"
    _out(home).unlink()
    _mark(wt, "not-a-session-id")
    for sid, want in ((SID, True), (None, False), ("", False)):
        r = _auto(home, wt, sid=sid)
        assert r.returncode == 0, r.stderr
        assert _out(home).exists() is want
        assert want or "wrote nothing" in r.stderr
        _out(home).unlink(missing_ok=True)


def test_auto_existing_file_wins(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [_user("the owner's pick"), _user("a later turn")])
    r = _run(home, wt, "--branch", BRANCH, "1")
    assert r.returncode == 0, r.stderr
    before = hashlib.sha256(_out(home).read_bytes()).hexdigest()
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert "kept the existing intent file" in r.stderr
    assert hashlib.sha256(_out(home).read_bytes()).hexdigest() == before
    _out(home).write_text(_out(home).read_text().replace("owner's pick", "forged pick"))
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert _texts(home) == [("the owner's pick", SID), ("a later turn", SID)]


@pytest.mark.parametrize("source", ["worktree-marker", "intent-payload"])
def test_auto_refuses_session_with_other_prs(tmp_path, source):
    home, cwd = _dirs(tmp_path)
    main, wt = _repo(tmp_path)
    _mark(wt, SID)
    _write_session(home, [_user("please fix it")])
    if source == "worktree-marker":
        other = _worktree(main, "t3-other")
        _mark(other, SID)
    else:
        r = _run(home, cwd, "--branch", "t3/other", "1")
        assert r.returncode == 0, r.stderr
    r = _auto(home, wt)
    assert r.returncode == 5, r.stderr
    assert not _out(home).exists()
    assert r.stderr.startswith("capture-intent: ")
    lines = r.stderr.splitlines()
    base = f"bin/capture-intent --session {SID} --branch {BRANCH}"
    assert f"{base} --list" in lines
    assert f"{base} <index> [<index> ...]" in lines
    assert ("t3-other" if source == "worktree-marker" else "t3/other") in lines[0]


def test_auto_stale_pool_marker_ignored(tmp_path):
    home, _ = _dirs(tmp_path)
    main, wt = _repo(tmp_path)
    _mark(wt, SID)
    _mark(main, SID)
    _mark(_worktree(main, None), SID)
    _write_session(home, [_user("please fix it")])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert _texts(home) == [("please fix it", SID)]
    # This branch's own file never counts as another PR, even when a tampered copy is replaced.
    _out(home).write_text(_out(home).read_text().replace("please", "kindly"))
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert _texts(home) == [("please fix it", SID)]


def test_auto_over_cap_refuses(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [_user("x" * 2000), _user("y" * 2001)])
    r = _auto(home, wt)
    assert r.returncode == 5, r.stderr
    assert "4001 bytes" in r.stderr
    assert f"bin/capture-intent --session {SID} --branch {BRANCH} --list" in r.stderr.splitlines()
    assert not _out(home).exists()
    _write_session(home, [_user("x" * 2000), _user("y" * 2000)])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert _out(home).exists()


def test_auto_rejected_forms(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [_user("one"), _user("two")])
    for form in (["--auto", "--worktree", str(wt), "--list"],
                 ["--auto", "--worktree", str(wt), "2"],
                 ["--auto"],
                 ["--auto", "--worktree", ""]):
        r = _run(home, wt, "--branch", BRANCH, *form)
        assert r.returncode == 2, (form, r.stderr)
        assert [ln.startswith("capture-intent: ") for ln in r.stderr.splitlines()] == [True], form
        assert not _out(home).exists()


def test_auto_missing_transcript_skips_that_session(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _mark(wt, SID2)
    _write_session(home, [_user("please fix it")])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert f"skipped session {SID2}" in r.stderr
    assert _texts(home) == [("please fix it", SID)]


def _queued(text, entrypoint="cli", row=None, **kw):
    """A message typed while the agent was working, stored only as an attachment row."""
    att = {"type": "queued_command", "commandMode": "prompt", "prompt": text, **kw}
    return {"type": "attachment", "sessionId": SID, "timestamp": "2026-11-11T10:30:00Z",
            "entrypoint": entrypoint, "gitBranch": BRANCH, "attachment": att, **(row or {})}


def test_queued_owner_messages_are_turns(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [
        _user("please fix it"),
        _queued("also make it blue"),
        _queued([{"type": "text", "text": "like this"}, {"type": "image", "source": {}}]),
        _queued("a peer wrote this", origin={"kind": "peer"}),
        _queued("a job wrote this", commandMode="task-notification"),
        _queued("a timer wrote this", isMeta=True),
        _queued("a side agent got this", row={"isSidechain": True}),
        _queued("headless", entrypoint="sdk-cli"),
        _queued("<task-notification>x</task-notification>"),
        {"type": "attachment", "sessionId": SID, "entrypoint": "cli", "attachment": "odd"},
    ])
    want = ["please fix it", "also make it blue", "like this"]
    assert _listed(home, wt) == want
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert [t for t, _ in _texts(home)] == want


def test_queued_t3_message_needs_the_db(tmp_path):
    home, cwd = _dirs(tmp_path)
    db = _t3_db(tmp_path / "t3.sqlite", [_msg("the owner's extra ask"), _msg("a robot ask", by="agent")])
    _write_session(home, [_queued(t, entrypoint="t3-code")
                          for t in ("the owner's extra ask", "a robot ask", "nobody vouches")])
    assert _listed(home, cwd, IBL5_T3_STATE_DB=str(db)) == ["the owner's extra ask"]


@pytest.mark.parametrize("row", [
    {"gitBranch": "master"}, {"gitBranch": None}, {"gitBranch": ""},
    {"gitBranch": "some-branch-2"}], ids=["master", "unset", "empty", "near-miss"])
def test_auto_refuses_firing_session_with_no_tie_to_the_branch(tmp_path, row):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [_user("do some other thing", **row)])
    r = _auto(home, wt)
    assert r.returncode == 5, r.stderr
    assert not _out(home).exists()
    # The session that made the worktree needs no other proof.
    if row["gitBranch"] != "some-branch-2":
        _mark(wt, SID)
        r = _auto(home, wt)
        assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("creator", ["headless", "lost"])
def test_auto_refuses_untied_firing_session_when_the_creator_has_no_turns(tmp_path, creator):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _mark(wt, SID2)
    if creator == "headless":
        _write_session(home, [_user("run the plan", entrypoint="sdk-cli", sessionId=SID2)], sid=SID2)
    _write_session(home, [_user("some unrelated question", gitBranch="master")])
    r = _auto(home, wt)
    assert r.returncode == 5, r.stderr
    assert "shows no work on" in r.stderr
    assert not _out(home).exists()


def test_auto_editing_the_worktree_ties_the_firing_session(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    def edit(path):
        return {"type": "assistant", "sessionId": SID, "gitBranch": "master", "message": {"content": [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": str(path)}}]}}
    ask = _user("please fix it", gitBranch="master")
    _write_session(home, [ask, edit(f"{wt}-2/a.php")])
    assert _auto(home, wt).returncode == 5
    _write_session(home, [ask, edit(wt / "a.php")])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("made_it", [True, False])
def test_auto_refuses_session_whose_other_worktree_is_gone(tmp_path, made_it):
    """The other branch has no live worktree and no intent file, only transcript rows."""
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    if made_it:
        _mark(wt, SID)
    _write_session(home, [_user("an old ask", gitBranch="gone-branch"), _user("please fix it")])
    r = _auto(home, wt)
    assert r.returncode == 5, r.stderr
    assert "gone-branch" in r.stderr.splitlines()[0]
    assert not _out(home).exists()
    # A side agent's own branch and a warm pool slot are not the owner's other work.
    _write_session(home, [_user("please fix it"),
                          _user("x", gitBranch="agent-1", isSidechain=True),
                          _user("and ship", gitBranch="wt-pool/3")])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr


def test_picks_from_two_sessions_add_up(tmp_path):
    home, cwd = _dirs(tmp_path)
    _write_session(home, [_user("build it", sessionId=SID2, timestamp="2026-11-11T09:00:00Z")], sid=SID2)
    _write_session(home, [_user("x" * 3000), _user("then ship it"), _user("y" * 3995)])
    def pick(sid, *idx):
        return _run(home, cwd, "--session", sid, "--branch", BRANCH, *idx)
    assert pick(SID, "2").returncode == 0
    assert pick(SID2, "1").returncode == 0
    assert _texts(home) == [("build it", SID2), ("then ship it", SID)]
    assert sorted(x["session"] for x in _payload(home)[1]["sessions"]) == [SID, SID2]
    # A second pick from one session replaces that session's turns and no others.
    assert pick(SID, "1").returncode == 0
    assert _texts(home) == [("build it", SID2), ("x" * 3000, SID)]
    # The cap covers the merged file, and a refused pick leaves it alone.
    before = _out(home).read_bytes()
    r = pick(SID, "3")
    assert r.returncode == 4, r.stderr
    assert "4003 bytes" in r.stderr
    assert _out(home).read_bytes() == before


def test_pick_replaces_an_auto_written_file(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _mark(wt, SID2)
    _write_session(home, [_user("build it", sessionId=SID2)], sid=SID2)
    _write_session(home, [_user("ship it")])
    assert _auto(home, wt).returncode == 0
    assert len(_texts(home)) == 2
    assert _run(home, wt, "--branch", BRANCH, "1").returncode == 0
    assert _texts(home) == [("ship it", SID)]


def test_refusal_prints_commands_for_every_source(tmp_path):
    """Only one session has other work, but a pick needs the other one's turns too."""
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _mark(wt, SID2)
    _write_session(home, [_user("build it", sessionId=SID2)], sid=SID2)
    _write_session(home, [_user("ship it"), _user("else", gitBranch="other-branch")])
    r = _auto(home, wt)
    assert r.returncode == 5, r.stderr
    for sid in (SID, SID2):
        assert f"bin/capture-intent --session {sid} --branch {BRANCH} --list" in r.stderr.splitlines()


@pytest.mark.parametrize("other", [None, "other-branch"], ids=["cap", "other-pr"])
def test_auto_never_refuses_when_no_pick_could_fit(tmp_path, other):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    rows = [_user("x" * 5000)]
    if other:
        rows.append(_user("y" * 4001, gitBranch=other))
    _write_session(home, rows)
    r = _auto(home, wt)
    assert r.returncode == 4, r.stderr
    assert not _out(home).exists()
    # One turn at the cap can be picked, so the refusal comes back, and the pick clears it.
    _write_session(home, rows + [_user("z" * 4000)])
    assert _auto(home, wt).returncode == 5
    assert _run(home, wt, "--branch", BRANCH, str(len(rows) + 1)).returncode == 0
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr


def _later(seconds=3600):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + seconds))


def test_auto_recaptures_after_a_later_ask(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _mark(wt, SID)
    _write_session(home, [_user("please fix it")])
    assert _auto(home, wt).returncode == 0
    _write_session(home, [_user("please fix it"), _user("make it red", timestamp=_later())])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert [t for t, _ in _texts(home)] == ["please fix it", "make it red"]


def test_auto_later_ask_from_a_new_session(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [_user("please fix it")])
    assert _auto(home, wt).returncode == 0
    # A session with no tie to the branch only re-fires it, so its chat changes nothing.
    chat = dict(sessionId=SID2, timestamp=_later())
    _write_session(home, [_user("ship all the things", gitBranch="master", **chat)], sid=SID2)
    r = _auto(home, wt, sid=SID2)
    assert r.returncode == 0, r.stderr
    assert "kept the existing intent file" in r.stderr
    _write_session(home, [_user("make it red", **chat)], sid=SID2)
    r = _auto(home, wt, sid=SID2)
    assert r.returncode == 0, r.stderr
    assert _texts(home) == [("please fix it", SID), ("make it red", SID2)]


@pytest.mark.parametrize("firing", [SID, None], ids=["session", "unattended"])
def test_auto_later_ask_retires_a_hand_pick(tmp_path, firing):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [_user("please fix it"), _user("chatter")])
    assert _run(home, wt, "--branch", BRANCH, "1").returncode == 0
    _write_session(home, [_user("please fix it"), _user("chatter"),
                          _user("make it red", timestamp=_later(60))])
    r = _auto(home, wt, sid=firing)
    assert r.returncode == 5, r.stderr
    assert f"bin/capture-intent --session {SID} --branch {BRANCH} --list" in r.stderr.splitlines()
    assert not _out(home).exists()  # an unattended fire goes on, so the gate must find no file
    for again in (SID, None):  # the refusal holds until a person picks
        r = _auto(home, wt, sid=again)
        assert r.returncode == 5, r.stderr
        assert "were picked" in r.stderr
        assert not _out(home).exists()
    # A pick made after that ask has seen it.
    assert _run(home, wt, "--branch", BRANCH, "1").returncode == 0
    os.utime(_out(home), (time.time() + 120, time.time() + 120))
    r = _auto(home, wt, sid=firing)
    assert r.returncode == 0, r.stderr
    assert "kept the existing intent file" in r.stderr
    _out(home).unlink()  # a landed pick ends the hold, even after its file goes
    assert _auto(home, wt).returncode == 0


def test_reused_branch_name_drops_a_retired_pick(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [_user("the old ask", sessionId=SID2)], sid=SID2)
    assert _run(home, wt, "--session", SID2, "--branch", BRANCH, "1").returncode == 0
    retired = _out(home).with_name(_out(home).name + ".repick")
    _out(home).rename(retired)
    os.utime(retired, (time.time() - 9000, time.time() - 9000))
    _write_session(home, [_user("the new ask")])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert _texts(home) == [("the new ask", SID)]


def test_reused_branch_name_drops_the_old_request(tmp_path):
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _write_session(home, [_user("the old PR's ask", sessionId=SID2)], sid=SID2)
    def old_file():
        assert _run(home, wt, "--session", SID2, "--branch", BRANCH, "1").returncode == 0
        os.utime(_out(home), (time.time() - 9000, time.time() - 9000))
    old_file()
    _write_session(home, [_user("the new ask")])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert _texts(home) == [("the new ask", SID)]
    # A hand pick does not merge with the old PR's turns either.
    _out(home).unlink()
    old_file()
    assert _run(home, wt, "--branch", BRANCH, "1").returncode == 0
    assert _texts(home) == [("the new ask", SID)]


def test_worktree_remade_from_the_remote_branch_keeps_the_file(tmp_path):
    home, _ = _dirs(tmp_path)
    main, wt = _repo(tmp_path)
    _git(main, "update-ref", f"refs/remotes/origin/{BRANCH}", BRANCH)
    _git(main, "worktree", "remove", "--force", str(wt))
    _git(main, "branch", "-D", BRANCH)
    _git(main, "worktree", "add", "-q", "-b", BRANCH, str(wt), f"origin/{BRANCH}")
    _write_session(home, [_user("the ask")])
    assert _run(home, wt, "--branch", BRANCH, "1").returncode == 0
    os.utime(_out(home), (time.time() - 9000, time.time() - 9000))
    r = _auto(home, wt, sid=None)
    assert r.returncode == 0, r.stderr
    assert "kept the existing intent file" in r.stderr


def test_auto_shipping_session_outside_the_worktree_counts_beside_the_creator(tmp_path):
    """Owner rule: when another session ships, both count, even one that sits on master."""
    home, _ = _dirs(tmp_path)
    _, wt = _repo(tmp_path)
    _mark(wt, SID2)
    _write_session(home, [_user("build it", sessionId=SID2)], sid=SID2)
    _write_session(home, [_user("ship it", gitBranch="master")])
    r = _auto(home, wt)
    assert r.returncode == 0, r.stderr
    assert sorted(t for t, _ in _texts(home)) == ["build it", "ship it"]
