"""Outcome bot run: every failure is Could not check, and only a clean Works reply posts Works."""
import hashlib
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import classify, outcome_run, outcome_verdict, owner_intent
from harness.adapters.llm import FixtureLlm
from harness.state import UsageLedger

HEAD = "0123456789abcdef0123456789abcdef01234567"
BEHAVIOR = ["ibl5/classes/Trade/TradeService.php"]
LINE = "A GM opens the trade page and sees the cap figure for their team."


class FakeGh:
    def __init__(self):
        self.posts = []

    def pr_outcome_verdict(self, pr, body):
        self.posts.append((pr, body))
        return "1"


def _body(line=LINE):
    return classify.upsert_outcome_line("## Summary\n\nDoes a thing.\n", line)


def _git_wt(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    return str(wt)


def _run(tmp_path, canned=None, *, files=BEHAVIOR, body=None, stack_up=True, llm=None, **kw):
    gh = FakeGh()
    llm = llm or FixtureLlm(UsageLedger(), canned or {})
    res = outcome_run.run(llm=llm, gh=gh, pr=7, head=HEAD, slug="wt", body=_body() if body is None else body,
                          changed_files=files, stack_up=stack_up,
                          out_path=str(tmp_path / "out" / "verdict.md"), worktree=_git_wt(tmp_path), **kw)
    return res, gh, llm


def _reply(**kw):
    base = {"verdict": "works", "reason": "", "saw": "cap figure 12.3M", "partial": False}
    base.update(kw)
    return json.dumps(base)


def _state(gh):
    (pr, body), = gh.posts
    return outcome_verdict.state_from_comments(
        [{"body": body, "author_association": "OWNER"}], HEAD)


def test_docs_only_diff_posts_nothing(tmp_path):
    res, gh, llm = _run(tmp_path, {}, files=["ibl5/docs/a.md"])
    assert res.verdict == "skipped"
    assert gh.posts == [] and llm.tooled_argvs == []


def test_missing_line_could_not_check(tmp_path):
    res, gh, _ = _run(tmp_path, {}, body="## Summary\n\nno line\n")
    assert res.verdict == "Could not check" and "no outcome line" in res.reason
    assert _state(gh) == "could-not-check"


def test_jsb_outcome_could_not_check(tmp_path):
    res, gh, llm = _run(tmp_path, {}, body=_body("Sim a day in JSB and the box score shows X."))
    assert res.verdict == "Could not check" and "no JSB runner yet" in res.reason
    assert llm.tooled_argvs == []


@pytest.mark.parametrize("line", [
    "the commissioner runs two sims and the player returns",
    "the league simulates a day and the injury clears",
    "after the day is simulated the box score lists him",
    "once the day is simmed the standings move",
    "simulate a day and the box score shows X",
])
def test_jsb_regex_catches_sim_inflections(line):
    assert outcome_run.JSB_RE.search(line)


@pytest.mark.parametrize("line", ["a GM opens the similar-players page", "the simple view loads"])
def test_jsb_regex_ignores_sim_prefix_words(line):
    assert not outcome_run.JSB_RE.search(line)


def test_stack_down_could_not_check(tmp_path):
    res, gh, llm = _run(tmp_path, {}, stack_up=False)
    assert res.verdict == "Could not check" and "stack not running" in res.reason
    assert llm.tooled_argvs == []


def test_works_reply_posts_works(tmp_path):
    res, gh, _ = _run(tmp_path, {"outcome-run": _reply()})
    assert res.verdict == "Works"
    assert _state(gh) == "works"


def test_envelope_reply_unwrapped(tmp_path):
    raw = json.dumps({"result": json.loads(_reply(verdict="broken", reason="cap shows 0"))})
    res, gh, _ = _run(tmp_path, {"outcome-run": raw})
    assert res.verdict == "Broken" and res.reason == "cap shows 0"
    assert _state(gh) == "broken"


@pytest.mark.parametrize("raw", ["not json at all", json.dumps(["works"]),
                                 json.dumps({"verdict": "works"}),
                                 _reply(verdict="maybe")])
def test_garbage_reply_could_not_check(tmp_path, raw):
    res, gh, _ = _run(tmp_path, {"outcome-run": raw})
    assert res.verdict == "Could not check"
    assert _state(gh) == "could-not-check"


def test_partial_reply_never_works(tmp_path):
    res, gh, _ = _run(tmp_path, {"outcome-run": _reply(partial=True, reason="page 1 only")})
    assert res.verdict == "Could not check"
    assert _state(gh) != "works"


def test_timeout_could_not_check(tmp_path):
    canned = {"outcome-run": {"raise": {"kind": "llm-tooled",
                                        "detail": "tooled call exceeded 900s wall clock"}}}
    res, gh, _ = _run(tmp_path, canned)
    assert res.verdict == "Could not check" and "timed out after 15 min" in res.reason


def test_bot_tools_allow_only_read_and_curl(tmp_path):
    _, _, llm = _run(tmp_path, {"outcome-run": _reply()})
    (purpose, argv), = llm.tooled_argvs
    assert purpose == "outcome-run"
    assert argv[argv.index("--tools") + 1] == "Read,Bash"
    assert argv[argv.index("--allowedTools") + 1] == "Read,Bash(curl:*)"
    denied = argv[argv.index("--disallowedTools") + 1].split(",")
    assert "Bash(gh:*)" in denied and "Bash(git:*)" in denied
    assert argv[argv.index("--model") + 1] == "claude-opus-5-5"


def test_comment_carries_run_head(tmp_path):
    res, gh, _ = _run(tmp_path, {"outcome-run": _reply()})
    parsed = outcome_verdict.parse_comment(gh.posts[0][1])
    assert parsed is not None and parsed.head == HEAD
    other = "f" * 40
    assert outcome_verdict.state_from_comments(
        [{"body": gh.posts[0][1], "author_association": "OWNER"}], other) == "stale"
    assert (tmp_path / "out" / "verdict.md").read_text() == gh.posts[0][1]


def test_worktree_change_could_not_check(tmp_path):
    class DirtyLlm(FixtureLlm):
        def call_tooled(self, purpose, model, prompt, *, cwd, **kw):
            open(os.path.join(cwd, "new.txt"), "w").write("x")
            return _reply()
    res, gh, _ = _run(tmp_path, llm=DirtyLlm(UsageLedger(), {}))
    assert res.verdict == "Could not check" and "changed the worktree" in res.reason


def test_plan_driven_prompt_unchanged():
    """Pinned from the code before plan-blind runs had their own prompt."""
    prompt = outcome_run.build_prompt("The GM opens X and sees Y", "s")
    assert hashlib.sha256(prompt.encode()).hexdigest() == (
        "76b0a109aa42972a8f12afe9f647825644586b9f84f72a3d8526a1dec6567823")


BRANCH = "some-branch"
SID = "0123abcd-4567-89ab-cdef-0123456789ab"
OWNER_TEXT = "Show a red dot beside every injured player on the team page."
DERIVED = "A GM opens the team page and sees a red dot beside each injured player."


@pytest.fixture
def intent(tmp_path, monkeypatch):
    """Write a valid v2 intent file for a branch; returns its path."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    def write(branch=BRANCH):
        payload = json.dumps({
            "version": 2, "branch": branch,
            "sessions": [{"session": SID, "thread": None, "source": "firing"}],
            "turns": [{"index": 1, "timestamp": "2026-11-11T10:00:00Z", "text": OWNER_TEXT,
                       "redactions": 0, "stripped": [], "session": SID}]})
        path = owner_intent.intent_path(branch)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with open(path, "w") as fh:
            fh.write(f"<!-- capture-intent v2 sha256={digest} -->\n{payload}\n")
        return path
    return write


class SpyLlm:
    """Records each prompt and answers with one canned reply."""

    def __init__(self, reply=""):
        self.reply = reply
        self.prompts = []

    def call_tooled(self, purpose, model, prompt, **kw):
        self.prompts.append(prompt)
        return self.reply


def _blind(tmp_path, llm, **kw):
    kw.setdefault("branch", BRANCH)
    res, gh, _ = _run(tmp_path, llm=llm, plan_found=False, **kw)
    return res, gh


def test_plan_blind_prompt_uses_owner_request(tmp_path, intent):
    intent()
    llm = SpyLlm(_reply(outcome=DERIVED))
    res, gh = _blind(tmp_path, llm)
    (prompt,) = llm.prompts
    assert OWNER_TEXT in prompt
    assert LINE not in prompt
    assert "Does a thing." not in prompt
    assert '"outcome" key' in prompt
    assert res.verdict == "Works" and _state(gh) == "works"
    (_, comment), = gh.posts
    assert f"{DERIVED} (taken from the owner's request)" in comment
    assert LINE not in comment


def test_plan_blind_derived_jsb_outcome_could_not_check(tmp_path, intent):
    intent()
    llm = SpyLlm(_reply(outcome="The commissioner sims a day in JSB and the injury clears."))
    res, gh = _blind(tmp_path, llm)
    assert res.verdict == "Could not check" and "no JSB runner yet" in res.reason
    assert _state(gh) == "could-not-check"


@pytest.mark.parametrize("case", ["no-file", "tampered", "other-branch", "no-branch"])
def test_plan_blind_without_request_could_not_check(tmp_path, intent, case):
    kw = {}
    if case == "tampered":
        path = intent()
        with open(path) as fh:
            text = fh.read()
        with open(path, "w") as fh:
            fh.write(text.replace("red dot", "blue dot"))
    elif case == "other-branch":
        intent("other-branch")
    elif case == "no-branch":
        intent()
        kw["branch"] = None
    llm = SpyLlm(_reply(outcome=DERIVED))
    res, gh = _blind(tmp_path, llm, **kw)
    assert llm.prompts == []
    assert res.verdict == "Could not check"
    assert res.reason == "no valid owner request for this branch"
    assert _state(gh) == "could-not-check"


@pytest.mark.parametrize("reply", [
    _reply(),
    _reply(outcome=""),
    _reply(outcome="   "),
    _reply(outcome=7),
    json.dumps({"result": json.loads(_reply(outcome=DERIVED))}),
    "no JSON here",
], ids=["no-key", "empty", "blank", "not-a-string", "enveloped", "not-json"])
def test_plan_blind_reply_without_outcome_could_not_check(tmp_path, intent, reply):
    intent()
    res, gh = _blind(tmp_path, SpyLlm(reply))
    assert res.verdict == "Could not check"
    assert res.reason == "the bot wrote no checkable outcome"
    assert _state(gh) == "could-not-check"


def test_plan_blind_llm_failure_keeps_its_own_reason(tmp_path, intent):
    intent()
    res, gh = _blind(tmp_path, FixtureLlm(UsageLedger(), {"outcome-run": {"raise": {
        "kind": "llm-tooled", "detail": "tooled call exceeded 900s wall clock"}}}))
    assert res.verdict == "Could not check" and "timed out after 15 min" in res.reason


def test_main_rejects_both_and_neither(tmp_path, monkeypatch, capsys):
    from harness.adapters import ghad
    from harness.adapters import llm as llm_mod
    monkeypatch.setattr(ghad, "LiveGh", lambda *a, **k: None)
    monkeypatch.setattr(llm_mod, "ClaudeCli", lambda *a, **k: None)
    seen = []

    def fake_run(**kw):
        seen.append(kw)
        return outcome_run.OutcomeResult("Works")
    monkeypatch.setattr(outcome_run, "run", fake_run)
    base = ["--slug", "s", "--pr", "7", "--head", HEAD, "--out", str(tmp_path / "v.md"),
            "--no-post", "--changed-files", *BEHAVIOR]
    for extra in (["--outcome-line", LINE, "--owner-request-branch", BRANCH], []):
        with pytest.raises(SystemExit) as ei:
            outcome_run.main([*extra, *base])
        assert ei.value.code == 2
    assert seen == []
    outcome_run.main(["--owner-request-branch", BRANCH, *base])
    assert (seen[-1]["plan_found"], seen[-1]["branch"], seen[-1]["body"]) == (False, BRANCH, "")
    outcome_run.main(["--outcome-line", LINE, *base])
    assert (seen[-1]["plan_found"], seen[-1]["branch"]) == (True, None)
    assert LINE in seen[-1]["body"]
