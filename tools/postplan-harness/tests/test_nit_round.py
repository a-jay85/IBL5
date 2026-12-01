"""Nit round: comment-only nit fixes in the same run, every other nit deferred to the backlog."""
import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import fix_round, followcap, nit_round, thread_ingestion
from harness.labels import render_body
from harness.state import Finding, HarnessError

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "nit_thread_pr4298.json")
DEFERRED_77 = "Deferred to https://github.com/a-jay85/IBL5-backlog/issues/77"


def _nit_body(agent=None, text="the comment above is stale"):
    marker = f"<!-- agent: {agent} -->\n" if agent else ""
    return f"<!-- label: nit -->\n<!-- score: 72 -->\n{marker}**Nit** · bug class: `stale-comment`\n\n{text}"


def _thread(cid=101, path="a.py", line=1, agent="A", body=None, **over):
    body = body if body is not None else _nit_body(agent)
    t = {"commentId": cid, "path": path, "line": line, "body": body, "score": 72,
         "authorLogin": "a-jay85", "agent": agent, "lastBody": body,
         "lastAuthorLogin": "a-jay85", "lastAuthorType": "User", "outdated": False, "label": "nit"}
    t.update(over)
    return t


class _FakeGh:
    def __init__(self, *, issue=77, file_error=None, resolve_error=None, rows=None):
        self.calls = []
        self._issue = issue
        self._file_error = file_error
        self._resolve_error = resolve_error
        self._rows = rows or []

    def pr_thread_ids(self, pr):
        return {int(r["commentId"]) for r in self._rows}

    def trusted_open_threads(self, pr, include_outdated=False):
        return [dict(r) for r in self._rows]

    def followup_create(self, title, body, label):
        self.calls.append(("followup_create", title, body, label))
        if self._file_error is not None:
            raise self._file_error
        if self._issue is None:
            return None
        n = self._issue
        self._issue += 1
        return n

    def resolve_review_thread(self, pr, cid, body):
        self.calls.append(("resolve_review_thread", cid, body))
        if self._resolve_error is not None:
            raise self._resolve_error

    def names(self):
        return [c[0] for c in self.calls]


class _StubGit:
    def __init__(self):
        self.drops = []

    def head(self):
        return "h" * 40

    def is_dirty(self):
        return False

    def changed_files(self, base=None):
        return ["a.py"]

    def drop_commit(self, sha):
        self.drops.append(sha)
        return ""


class _TmpGit:
    """Real git in a tmp repo. changed_files() diffs against the first commit."""

    def __init__(self, repo):
        self.repo = repo

    def _run(self, *args, check=True):
        return subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", *args],
                              capture_output=True, text=True, check=check).stdout

    def base(self):
        return self._run("rev-list", "--max-parents=0", "HEAD").strip()

    def head(self):
        return self._run("rev-parse", "HEAD").strip()

    def changed_files(self, base=None):
        out = []
        for chunk in (self._run("diff", "--name-only", base or self.base()),
                      self._run("ls-files", "--others", "--exclude-standard")):
            for f in chunk.splitlines():
                if f and f not in out:
                    out.append(f)
        return out

    def drop_commit(self, sha):
        proc = subprocess.run(["git", "-C", self.repo, "reset", "--hard", sha], capture_output=True, text=True)
        return "" if proc.returncode == 0 else proc.stderr

    def is_dirty(self):
        return bool(self._run("status", "--porcelain").strip())

    def dirty_paths(self):
        out = self._run("status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
        return [ent[3:] for ent in out.split("\0") if len(ent) > 3]

    def restore_paths(self, paths):
        paths = [p for p in (paths or []) if p]
        if not paths:
            return
        tracked = set(self._run("ls-files", "-z", "--", *paths).split("\0")) - {""}
        if tracked:
            self._run("checkout", "HEAD", "--", *sorted(tracked))
        for p in paths:
            if p not in tracked:
                try:
                    os.remove(os.path.join(self.repo, p))
                except OSError:
                    pass

    def unstage_paths(self, paths):
        paths = [p for p in (paths or []) if p]
        if paths:
            self._run("reset", "-q", "--", *paths, check=False)

    def commit(self, msg):
        self._run("add", "-A")
        if not self._run("diff", "--cached", "--name-only").strip():
            return ""
        self._run("commit", "-q", "-m", msg)
        return self.head()

    def committed_files(self, rev="HEAD"):
        return self._run("show", "--name-only", "--format=", rev).split()


def _repo(tmp_path, base_files, branch_files):
    """A repo whose first commit is the base and whose second commit is the branch work."""
    repo = tmp_path / "wt"
    repo.mkdir()
    git = _TmpGit(str(repo))
    git._run("init", "-q")
    for path, text in base_files.items():
        p = repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git.commit("base")
    for path, text in branch_files.items():
        p = repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git.commit("branch work")
    return git


class _EditLlm:
    """Each call applies the next (path, old, new) edit in cwd and returns the next verdict."""

    def __init__(self, steps, clock=None, step_s=0.0):
        self.steps = list(steps)
        self.calls = []
        self.clock = clock
        self.step_s = step_s

    def call_tooled(self, purpose, model, prompt, *, cwd, allowed_tools=None, denied_tools=None, timeout=None):
        self.calls.append(purpose)
        if self.clock is not None:
            self.clock.t += self.step_s
        edit, verdict = self.steps.pop(0)
        if edit:
            path, old, new = edit
            full = os.path.join(cwd, path)
            with open(full) as fh:
                text = fh.read()
            with open(full, "w") as fh:
                fh.write(text.replace(old, new, 1))
        return json.dumps(verdict)


FIX = {"verdict": "FIX", "reason": "fix stale comment"}
DECLINE = {"verdict": "DECLINE", "reason": "bigger than a nit", "category": "out-of-scope"}


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _inputs(**over):
    base = dict(fidelity_verdict="READY", fidelity_verdict_2=None, fidelity_tree_2=None,
                current_tree="t", owner_approval="unchecked", pr_labels=[])
    base.update(over)
    return SimpleNamespace(**base)


def _run(monkeypatch, threads, *, gh=None, git=None, llm=None, inputs=None, armed=True, res=None,
         push=None, env=None, clock=None, worktree=None, out_dir=None):
    monkeypatch.setattr(nit_round.thread_ingestion, "fetch_trusted_threads",
                        threads if callable(threads) else (lambda *a, **k: [dict(t) for t in threads]))
    gh = gh or _FakeGh()
    git = git or _StubGit()
    llm = llm or _EditLlm([])
    res = res if res is not None else SimpleNamespace(fix_round=None)
    pushes = []

    def _push():
        pushes.append(git.head())
        return push() if push else ""

    kw = {"clock": clock} if clock is not None else {}
    kw.update({"out_dir": out_dir} if out_dir is not None else {})
    rec = nit_round.maybe_run(
        res=res, inputs=inputs or _inputs(), decision=SimpleNamespace(armed=armed), gh=gh, llm=llm,
        git=git, worktree=worktree or getattr(git, "repo", "."), pr=42, log=lambda m: None,
        commit=getattr(git, "commit", lambda m: ""), push=_push, env=env or {}, **kw)
    return rec, res, gh, llm, pushes


# --- eligibility (rows 10 to 14, 35, 44) ---------------------------------------------------

def test_eligible_rejects_hand_written_owner_thread():
    assert nit_round.eligible(_thread(agent=None)) is True
    marker_only = "<!-- label: nit -->\nplease rename this"
    assert nit_round.eligible(_thread(agent=None, body=marker_only)) is False
    assert nit_round.eligible(_thread(agent=None, body="please rename this variable")) is False


def test_eligible_rejects_important_label():
    body = _nit_body("D").replace("<!-- label: nit -->", "<!-- label: important -->").replace("**Nit**", "**Important**")
    assert nit_round.eligible(_thread(agent="D", body=body, label="important")) is False
    assert nit_round.eligible(_thread(agent="D")) is True


def test_eligible_rejects_security_agent():
    assert nit_round.eligible(_thread(agent="security")) is False
    assert nit_round.eligible(_thread(agent="unknown-reviewer")) is False


def test_eligible_rejects_gate_held():
    body = _nit_body("A") + "\n" + thread_ingestion.GATE_HOLD_MARKER
    t = _thread(agent="A", body=body, lastAuthorLogin="a-jay85", lastAuthorType="User")
    assert t["lastBody"] == t["body"]
    assert nit_round.eligible(t) is False


def test_eligible_rejects_later_reply():
    assert nit_round.eligible(_thread(lastBody="I disagree, keep it")) is False
    assert nit_round.eligible(_thread(outdated=True)) is False


def test_captured_pr4298_nit_is_eligible():
    with open(FIXTURE) as fh:
        row = json.load(fh)
    assert row["path"] == "bin/pr-cycle-tick" and row["agent"] is None
    row["isResolved"] = False
    row["lastBody"] = row["body"]
    gh = _FakeGh(rows=[row])
    fetched = thread_ingestion.fetch_trusted_threads(gh, 4298, gh.pr_thread_ids(4298), include_outdated=True)
    assert fetched and len(fetched) == 1
    assert nit_round.eligible(fetched[0]) is True


def test_harness_shaped_agent_threads_are_eligible():
    rows = []
    for i, agent in enumerate(("A", "D")):
        f = Finding(source="code-review", agent=agent, path="a.py", line=3, body="comment is stale",
                    score=80, label="nit")
        body = render_body(f)
        assert f"<!-- agent: {agent} -->" in body
        rows.append({"commentId": 500 + i, "path": "a.py", "line": 3, "body": body, "score": 80,
                     "authorLogin": "a-jay85", "authorType": "User", "agent": agent, "lastBody": body,
                     "lastAuthorLogin": "a-jay85", "lastAuthorType": "User", "isResolved": False,
                     "isOutdated": False})
    gh = _FakeGh(rows=rows)
    fetched = thread_ingestion.fetch_trusted_threads(gh, 42, gh.pr_thread_ids(42), include_outdated=True)
    assert [nit_round.eligible(t) for t in fetched] == [True, True]


# --- backlog fallback (rows 15 to 17) -------------------------------------------------------

def test_defer_files_then_replies_deferred_link():
    gh = _FakeGh(issue=77)
    n = nit_round._defer_one(gh, 42, _thread(), "not fixed: declined", lambda m: None)
    assert n == 77
    assert gh.names() == ["followup_create", "resolve_review_thread"]
    assert gh.calls[1] == ("resolve_review_thread", 101, DEFERRED_77)
    assert gh.calls[0][3] == thread_ingestion.FOLLOWUP_LABEL


def test_defer_filing_failure_leaves_thread_open():
    gh = _FakeGh(file_error=HarnessError("gh", "boom"))
    assert nit_round._defer_one(gh, 42, _thread(), "n", lambda m: None) is None
    assert gh.names() == ["followup_create"]
    gh = _FakeGh(issue=None)
    assert nit_round._defer_one(gh, 42, _thread(), "n", lambda m: None) is None
    assert gh.names() == ["followup_create"]


def test_defer_title_unique_and_body_starts_with_pr_url():
    gh = _FakeGh()
    nit_round._defer_one(gh, 42, _thread(cid=1, path="a.py", line=9), "n", lambda m: None)
    nit_round._defer_one(gh, 42, _thread(cid=2, path="a.py", line=9), "n", lambda m: None)
    titles = [c[1] for c in gh.calls if c[0] == "followup_create"]
    assert len(set(titles)) == 2
    body = gh.calls[0][2]
    assert followcap.pr_url_of(body) == ("https://github.com/a-jay85/IBL5/pull/42", 42)
    assert "<!-- label" not in body and "> **Nit**" in body


# --- maybe_run (rows 18 to 28, 32, 33, 37 to 39, 41) ----------------------------------------

def _comment_repo(tmp_path):
    return _repo(tmp_path, {"a.py": "x = 1\n", "b.py": "y = 1\n"},
                 {"a.py": "# old comment\nx = 1\n", "b.py": "# old note\ny = 1\n"})


def test_ready_comment_only_nit_commits_replies_resolves(tmp_path, monkeypatch):
    git = _comment_repo(tmp_path)
    pre = git.head()
    llm = _EditLlm([(("a.py", "# old comment", "# new comment"), FIX)])
    rec, res, gh, llm, pushes = _run(monkeypatch, [_thread()], git=git, llm=llm)
    assert rec["status"] == "done" and rec["mode"] == "commit"
    assert git.head() != pre and rec["sha"] == git.head()
    assert len(pushes) == 1
    assert gh.calls == [("resolve_review_thread", 101, thread_ingestion.fixed_body(git.head(), "fix stale comment"))]
    assert rec["items"][0]["outcome"] == "fixed" and rec["items"][0]["posted"] is True
    assert res.fix_round == {"nit": rec}


def test_code_touching_fix_discarded_filed_deferred(tmp_path, monkeypatch):
    git = _comment_repo(tmp_path)
    pre = git.head()
    llm = _EditLlm([(("a.py", "x = 1", "x = 2"), FIX)])
    rec, _res, gh, _llm, pushes = _run(monkeypatch, [_thread()], git=git, llm=llm)
    assert git.head() == pre
    assert pushes == []
    assert gh.names() == ["followup_create", "resolve_review_thread"]
    assert gh.calls[1] == ("resolve_review_thread", 101, DEFERRED_77)
    assert rec["items"][0]["outcome"] == "deferred" and rec["items"][0]["issue"] == 77
    assert "fix discarded" in rec["items"][0]["note"]


def test_gate_path_fix_discarded_and_deferred(tmp_path, monkeypatch):
    script_pre = "#!/bin/bash\necho a\n"
    script_post = "#!/bin/bash\n# old comment\necho a\n"
    git = _repo(tmp_path, {"bin/lib/t.sh": script_pre}, {"bin/lib/t.sh": script_post})
    pre = git.head()
    llm = _EditLlm([(("bin/lib/t.sh", "# old comment", "# new comment"), FIX)])
    rec, _res, gh, _llm, pushes = _run(monkeypatch, [_thread(path="bin/lib/t.sh", line=2)], git=git, llm=llm)
    assert git.head() == pre and pushes == []
    assert rec["items"][0]["note"] == "fix discarded: gate-or-new-path"
    assert gh.calls[1] == ("resolve_review_thread", 101, DEFERRED_77)


def test_ineligible_threads_never_touched(monkeypatch):
    gate_body = _nit_body("A") + "\n" + thread_ingestion.GATE_HOLD_MARKER
    threads = [
        _thread(cid=1, agent=None, body="please rename this"),
        _thread(cid=2, lastBody="human reply"),
        _thread(cid=3, agent="D", body=_nit_body("D").replace("label: nit", "label: important"), label="important"),
        _thread(cid=4, agent="security"),
        _thread(cid=5, body=gate_body),
        _thread(cid=6, outdated=True),
    ]
    llm = _EditLlm([(None, DECLINE)] * 6)
    rec, res, gh, llm, pushes = _run(monkeypatch, threads, llm=llm)
    assert rec is None and res.fix_round is None
    assert llm.calls == [] and gh.calls == [] and pushes == []


def test_fix_round_env_zero_skips_nit_round(monkeypatch):
    rec, res, gh, llm, pushes = _run(monkeypatch, [_thread()], env={"POSTPLAN_FIX_ROUND": "0"},
                                     llm=_EditLlm([(None, DECLINE)]))
    assert rec is None and gh.calls == [] and llm.calls == []
    assert "nit" not in (res.fix_round or {})


def test_not_ready_verdict_skips_nit_round(monkeypatch):
    rec, res, gh, llm, pushes = _run(monkeypatch, [_thread()], inputs=_inputs(fidelity_verdict="NOT READY"),
                                     llm=_EditLlm([(None, DECLINE)]))
    assert rec is None and gh.calls == [] and llm.calls == [] and res.fix_round is None


def test_push_failure_resets_and_posts_nothing(tmp_path, monkeypatch):
    git = _comment_repo(tmp_path)
    pre = git.head()

    def _boom():
        raise HarnessError("push", "rejected")

    llm = _EditLlm([(("a.py", "# old comment", "# new comment"), FIX)])
    rec, _res, gh, _llm, pushes = _run(monkeypatch, [_thread()], git=git, llm=llm, push=_boom)
    assert len(pushes) == 1
    assert git.head() == pre
    assert gh.calls == []
    assert (rec["status"], rec["reason"]) == ("rejected", "push-failed")
    assert rec["items"][0]["outcome"] == "open"


def test_deadline_overrun_resets_and_posts_nothing(tmp_path, monkeypatch):
    git = _comment_repo(tmp_path)
    pre = git.head()
    clock = _Clock()
    llm = _EditLlm([(("a.py", "# old comment", "# new comment"), FIX),
                    (("b.py", "# old note", "# new note"), FIX)],
                   clock=clock, step_s=fix_round.DEADLINE_S + 1)
    threads = [_thread(cid=1), _thread(cid=2, path="b.py")]
    rec, _res, gh, llm, pushes = _run(monkeypatch, threads, git=git, llm=llm, clock=clock)
    assert len(llm.calls) == 1
    assert git.head() == pre
    assert gh.calls == [] and pushes == []
    assert (rec["status"], rec["reason"]) == ("aborted", "deadline")
    assert [i["outcome"] for i in rec["items"]] == ["open", "open"]


def test_unexpected_error_resets_and_keeps_record(monkeypatch):
    def _raise(*a, **k):
        raise RuntimeError("api exploded")

    rec, res, gh, llm, pushes = _run(monkeypatch, _raise)
    assert rec["status"] == "error" and rec["reason"] == "RuntimeError"
    assert gh.calls == [] and pushes == []
    assert res.fix_round == {"nit": rec}


def test_hold_record_keys_survive_nit_store(monkeypatch):
    res = SimpleNamespace(fix_round={"status": "accepted", "targets": [3], "sha": "s"})
    rec, res, gh, _llm, _p = _run(monkeypatch, [_thread()], res=res, armed=False)
    assert res.fix_round["status"] == "accepted"
    assert res.fix_round["targets"] == [3]
    assert res.fix_round["sha"] == "s"
    assert res.fix_round["nit"] is rec


def test_maybe_run_filing_failure_leaves_thread_open(monkeypatch):
    for gh in (_FakeGh(issue=None), _FakeGh(file_error=HarnessError("gh", "down"))):
        rec, _res, gh, _llm, _p = _run(monkeypatch, [_thread()], gh=gh, armed=False)
        assert "resolve_review_thread" not in gh.names()
        assert rec["items"][0]["outcome"] == "open"
        assert rec["status"] == "done"


def test_verdict2_source_forces_defer_only(monkeypatch):
    llm = _EditLlm([(None, FIX)])
    inputs = _inputs(fidelity_verdict="NOT READY", fidelity_verdict_2="READY", fidelity_tree_2="t", current_tree="t")
    rec, _res, gh, llm, pushes = _run(monkeypatch, [_thread()], llm=llm, inputs=inputs)
    assert rec["mode"] == "defer-only"
    assert llm.calls == [] and pushes == []
    assert gh.names().count("followup_create") == 1


def test_owner_approval_or_human_label_forces_defer_only(monkeypatch):
    for inputs in (_inputs(owner_approval="approved"), _inputs(pr_labels=["human-approved"])):
        llm = _EditLlm([(None, FIX)])
        rec, _res, gh, llm, pushes = _run(monkeypatch, [_thread()], llm=llm, inputs=inputs)
        assert rec["mode"] == "defer-only"
        assert llm.calls == [] and pushes == []
        assert gh.names() == ["followup_create", "resolve_review_thread"]


def test_held_decision_forces_defer_only(monkeypatch):
    llm = _EditLlm([(None, FIX)])
    rec, _res, gh, llm, pushes = _run(monkeypatch, [_thread()], llm=llm, armed=False)
    assert rec["mode"] == "defer-only"
    assert llm.calls == [] and pushes == []
    assert gh.calls[0][0] == "followup_create"
    assert gh.calls[1] == ("resolve_review_thread", 101, DEFERRED_77)
    assert len(gh.calls) == 2


def test_fixer_leftovers_never_reach_next_commit(tmp_path, monkeypatch):
    git = _comment_repo(tmp_path)
    a_committed = (tmp_path / "wt" / "a.py").read_text()
    llm = _EditLlm([(("a.py", "# old comment", "# leftover"), DECLINE),
                    (("b.py", "# old note", "# new note"), FIX)])
    threads = [_thread(cid=1, path="a.py"), _thread(cid=2, path="b.py")]
    rec, _res, gh, llm, pushes = _run(monkeypatch, threads, git=git, llm=llm)
    assert len(llm.calls) == 2
    assert len(pushes) == 1
    assert git.committed_files("HEAD") == ["b.py"]
    assert (tmp_path / "wt" / "a.py").read_text() == a_committed
    assert [i["outcome"] for i in rec["items"]] == ["deferred", "fixed"]


def test_fetch_failure_skips_nit_round(monkeypatch):
    res = SimpleNamespace(fix_round={"status": "accepted"})
    rec, res, gh, llm, pushes = _run(monkeypatch, lambda *a, **k: None, res=res)
    assert rec is None
    assert res.fix_round == {"status": "accepted"}
    assert gh.calls == []


def test_post_error_keeps_pushed_commit(tmp_path, monkeypatch):
    git = _comment_repo(tmp_path)
    pre = git.head()
    llm = _EditLlm([(("a.py", "# old comment", "# new comment"), FIX)])
    gh = _FakeGh(resolve_error=RuntimeError("socket closed"))
    rec, _res, gh, _llm, pushes = _run(monkeypatch, [_thread()], git=git, llm=llm, gh=gh)
    assert len(pushes) == 1
    assert git.head() != pre and git.head() == rec["sha"]
    assert rec["status"] == "error" and rec["reason"] == "RuntimeError"
    assert nit_round.digest_rows(rec) == [
        f"**Nit round (a.py:1):** nit fixed in {rec['sha'][:7]}, thread left open"]


def test_failed_fixed_reply_still_reports_pushed_sha(tmp_path, monkeypatch):
    git = _comment_repo(tmp_path)
    llm = _EditLlm([(("a.py", "# old comment", "# new comment"), FIX)])
    gh = _FakeGh(resolve_error=HarnessError("gh", "down"))
    rec, _res, _gh, _llm, pushes = _run(monkeypatch, [_thread()], git=git, llm=llm, gh=gh)
    assert len(pushes) == 1 and rec["status"] == "done"
    assert rec["items"][0]["outcome"] == "open"
    sha = rec["sha"][:7]
    assert nit_round.summary_line(rec) == (
        f"Nit round: 0 fixed, 0 deferred, 1 left open (fix pushed in {sha}, reply failed).")
    assert nit_round.digest_rows(rec) == [f"**Nit round (a.py:1):** nit fixed in {sha}, thread left open"]


# --- sticky line (row 34) -------------------------------------------------------------------

def test_summary_line_carries_nit_line():
    rec = {"status": "done", "reason": "", "mode": "commit", "sha": "abc1234def", "head_before": "h",
           "items": [{"outcome": "fixed", "path": "a.py", "line": 1},
                     {"outcome": "deferred", "issue": 9, "path": "b.py", "line": 2}]}
    assert fix_round.summary_line({"nit": rec}) == "Nit round: 1 fixed (abc1234), 1 deferred, 0 left open."
    both = fix_round.summary_line({"status": "rejected", "reason": "push-failed", "nit": rec})
    assert both.startswith("Fix round: discarded (push-failed)")
    assert both.endswith("Nit round: 1 fixed (abc1234), 1 deferred, 0 left open.")
    assert fix_round.prune_keys({"nit": rec}) == set()
    rows = fix_round.digest_rows({"nit": rec})
    assert rows == ["**Nit round (a.py:1):** nit fixed in abc1234",
                    "**Nit round (b.py:2):** nit deferred to a-jay85/IBL5-backlog#9"]
    assert fix_round.summary_line({}) == ""


def test_summary_line_reports_posted_items_after_error():
    posted = {"outcome": "deferred", "posted": True, "issue": 9}
    left = {"outcome": "open", "posted": False}
    rec = {"status": "error", "reason": "RuntimeError", "sha": "", "items": [posted, left]}
    assert nit_round.summary_line(rec) == "Nit round: stopped (RuntimeError); 1 deferred, 1 left open."
    pushed = {**rec, "sha": "abc1234def"}
    assert nit_round.summary_line(pushed) == (
        "Nit round: stopped after pushing abc1234 (RuntimeError); 1 deferred, 1 left open.")
    nothing = {**rec, "items": [left, left]}
    assert nit_round.summary_line(nothing) == "Nit round: discarded (RuntimeError); 2 left open."


# --- PR body restore on nit round drops ------------------------------------------------------

class _BodyGh(_FakeGh):
    """_FakeGh holding a live PR body; counts fresh reads and records every write."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.body = "ORIGINAL"
        self.body_reads = 0
        self.body_writes = []

    def pr_body_fresh(self):
        self.body_reads += 1
        return self.body

    def pr_edit_body(self, pr, body):
        self.body_writes.append(body)
        self.body = body


class _BodyEditLlm(_EditLlm):
    """Each fixer call also rewrites the PR body with the next entry of ``bodies``."""

    def __init__(self, gh, steps, bodies, **kw):
        super().__init__(steps, **kw)
        self.gh = gh
        self.bodies = list(bodies)

    def call_tooled(self, *args, **kwargs):
        out = super().call_tooled(*args, **kwargs)
        self.gh.body = self.bodies.pop(0)
        return out


class _UndoFailsTmpGit(_TmpGit):
    def drop_commit(self, sha):
        return "error: cannot undo"


_KEPT_A = (("a.py", "# old comment", "# new comment"), FIX)
_KEPT_B = (("b.py", "# old note", "# new note"), FIX)
_DISCARDED_A = (("a.py", "x = 1", "x = 2"), FIX)
_DISCARDED_B = (("b.py", "y = 1", "y = 2"), FIX)


def _body_round(tmp_path, monkeypatch, steps, bodies, *, threads=None, git=None, **kw):
    git = git or _comment_repo(tmp_path)
    gh = _BodyGh()
    llm = _BodyEditLlm(gh, steps, bodies)
    rec, *_ = _run(monkeypatch, threads or [_thread()], gh=gh, git=git, llm=llm,
                   out_dir=str(tmp_path / "run"), **kw)
    return rec, gh


def _assert_round_body_restored(rec, gh):
    assert gh.body_writes[-1] == "ORIGINAL"
    assert gh.body == "ORIGINAL"
    assert rec["pr_body"]["restored"] is True


def test_nit_discarded_fix_restores_pr_body(tmp_path, monkeypatch):
    rec, gh = _body_round(tmp_path, monkeypatch, [_DISCARDED_A], ["EDITED"])
    item = rec["items"][0]
    assert gh.body_writes == ["ORIGINAL"]
    assert item["pr_body"]["restored"] is True
    saved = tmp_path / "run" / "nit-round-bodies" / "thread-101" / "fix-round-discarded-body.md"
    assert saved.read_text() == "EDITED"


def test_nit_thread_drop_restores_to_its_own_snapshot(tmp_path, monkeypatch):
    threads = [_thread(cid=1), _thread(cid=2, path="b.py")]
    rec, gh = _body_round(tmp_path, monkeypatch, [_KEPT_A, _DISCARDED_B], ["A", "B"], threads=threads)
    assert rec["status"] == "done"
    assert [i["outcome"] for i in rec["items"]] == ["fixed", "deferred"]
    assert gh.body_writes == ["A"]
    assert gh.body == "A"
    assert "pr_body" not in rec


def test_nit_deadline_discard_restores_pr_body(tmp_path, monkeypatch):
    git = _comment_repo(tmp_path)
    gh = _BodyGh()
    clock = _Clock()
    llm = _BodyEditLlm(gh, [_KEPT_A, _KEPT_B], ["EDITED", "unused"], clock=clock,
                       step_s=fix_round.DEADLINE_S + 1)
    threads = [_thread(cid=1), _thread(cid=2, path="b.py")]
    rec, *_ = _run(monkeypatch, threads, gh=gh, git=git, llm=llm, clock=clock,
                   out_dir=str(tmp_path / "run"))
    assert (rec["status"], rec["reason"]) == ("aborted", "deadline")
    _assert_round_body_restored(rec, gh)
    saved = tmp_path / "run" / "nit-round-bodies" / "round" / "fix-round-discarded-body.md"
    assert saved.read_text() == "EDITED"


def test_nit_dirty_tree_discard_restores_pr_body(tmp_path, monkeypatch):
    monkeypatch.setattr(nit_round.comment_diff, "worktree_dirty", lambda worktree: True)
    rec, gh = _body_round(tmp_path, monkeypatch, [_KEPT_A], ["EDITED"])
    assert (rec["status"], rec["reason"]) == ("aborted", "dirty-tree")
    _assert_round_body_restored(rec, gh)


def test_nit_push_failed_discard_restores_pr_body(tmp_path, monkeypatch):
    def _boom():
        raise HarnessError("push", "rejected")

    rec, gh = _body_round(tmp_path, monkeypatch, [_KEPT_A], ["EDITED"], push=_boom)
    assert (rec["status"], rec["reason"]) == ("rejected", "push-failed")
    _assert_round_body_restored(rec, gh)


def test_nit_error_discard_restores_pr_body(tmp_path, monkeypatch):
    def _boom():
        raise RuntimeError("push exploded")

    rec, gh = _body_round(tmp_path, monkeypatch, [_KEPT_A], ["EDITED"], push=_boom)
    assert (rec["status"], rec["reason"]) == ("error", "RuntimeError")
    _assert_round_body_restored(rec, gh)


def test_nit_defer_only_reads_no_pr_body(tmp_path, monkeypatch):
    gh = _BodyGh()
    rec, *_ = _run(monkeypatch, [_thread()], gh=gh, armed=False, out_dir=str(tmp_path / "run"))
    assert rec["mode"] == "defer-only" and rec["status"] == "done"
    assert gh.body_reads == 0
    assert gh.body_writes == []


def test_nit_without_out_dir_reads_no_pr_body(tmp_path, monkeypatch):
    git = _comment_repo(tmp_path)
    gh = _BodyGh()
    llm = _BodyEditLlm(gh, [_DISCARDED_A], ["EDITED"])
    rec, *_ = _run(monkeypatch, [_thread()], gh=gh, git=git, llm=llm)
    assert rec["mode"] == "commit" and rec["status"] == "done"
    assert gh.body_reads == 0
    assert gh.body_writes == []
    assert "pr_body" not in rec
    assert "pr_body" not in rec["items"][0]


def test_nit_kept_fix_keeps_pr_body_edit(tmp_path, monkeypatch):
    rec, gh = _body_round(tmp_path, monkeypatch, [_KEPT_A], ["EDITED"])
    assert rec["status"] == "done" and rec["items"][0]["outcome"] == "fixed"
    assert gh.body_writes == []
    assert gh.body == "EDITED"


def test_nit_restore_runs_before_failed_undo(tmp_path, monkeypatch):
    git = _UndoFailsTmpGit(_comment_repo(tmp_path).repo)
    gh = _BodyGh()
    llm = _BodyEditLlm(gh, [_DISCARDED_A], ["EDITED"])
    with pytest.raises(HarnessError) as err:
        _run(monkeypatch, [_thread()], gh=gh, git=git, llm=llm, out_dir=str(tmp_path / "run"))
    assert err.value.kind == "nit-round-undo-failed"
    assert gh.body_writes == ["ORIGINAL"]


def test_nit_failed_undo_restores_round_start_body(tmp_path, monkeypatch):
    git = _UndoFailsTmpGit(_comment_repo(tmp_path).repo)
    gh = _BodyGh()
    llm = _BodyEditLlm(gh, [_KEPT_A, _DISCARDED_B], ["A", "B"])
    threads = [_thread(cid=1), _thread(cid=2, path="b.py")]
    with pytest.raises(HarnessError) as err:
        _run(monkeypatch, threads, gh=gh, git=git, llm=llm, out_dir=str(tmp_path / "run"))
    assert err.value.kind == "nit-round-undo-failed"
    assert gh.body_writes == ["A", "ORIGINAL"]
    assert gh.body == "ORIGINAL"


def test_runner_passes_out_dir_to_nit_round():
    source = (Path(__file__).resolve().parents[1] / "runner.py").read_text()
    calls = [n for n in ast.walk(ast.parse(source))
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "maybe_run" and isinstance(n.func.value, ast.Name)
             and n.func.value.id == "nit_round"]
    assert len(calls) == 1
    assert "out_dir" in [k.arg for k in calls[0].keywords]
