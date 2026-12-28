"""bin/reviewer-eval run: score the live slim seat offline over the corpus."""
import io
import json
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from harness import reviewer_eval as re_
from harness.state import HarnessError
from tests.test_reviewer_eval import DAY, NOW, _bug, _clean, _commit, _mk_repo, _vcorpus

DEF_TEXT = "---\nname: pr-slim-reviewer\n---\nseat def under test\n"


def _repo(tmp_path):
    r = _mk_repo(tmp_path)
    r["def"] = _commit(r["root"], "chore: seat def (#20)", NOW - 40 * DAY,
                       {re_.SEAT_DEF: DEF_TEXT})
    return r


class _Llm:
    """Answers every call with one canned reply and records each call's cwd."""

    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def call_tooled(self, purpose, model, prompt, *, cwd, **kw):
        def_bytes = (Path(cwd) / re_.SEAT_DEF).read_bytes()
        self.calls.append({"purpose": purpose, "cwd": cwd, "def": def_bytes,
                           "agent": kw.get("agent"),
                           "case_file": (Path(cwd) / "ibl5/classes/Foo.php").is_file()})
        return self.reply(cwd) if callable(self.reply) else self.reply


def _reply(*important, nits="none"):
    if not important:
        return f"VERDICT: READY\nIMPORTANT: none\nNITS: {nits}\n"
    body = "".join(f"- {i}\n" for i in important)
    return f"VERDICT: NOT READY\nIMPORTANT:\n{body}NITS: {nits}\n"


def _run(r, corpus, llm):
    out, err = io.StringIO(), io.StringIO()
    rc = re_.run_eval(r["root"], corpus, llm, out, None, err=err)
    return rc, out.getvalue(), err.getvalue()


def _score(out):
    return re_.parse_score_line(out.splitlines()[0])


def test_run_eval_hit_inside_range(tmp_path):
    r = _repo(tmp_path)
    llm = _Llm(_reply("`ibl5/classes/Foo.php:12` off by one"))
    rc, out, err = _run(r, _vcorpus([_bug(r)]), llm)
    assert rc == 0, err
    s = _score(out)
    assert (s.hits, s.scored) == (1, 1)
    assert "by-category php=1/1 shell=0/0 docs=0/0 clean-false-alarms=0/0" in out
    assert llm.calls[0]["purpose"] == "slim-review"
    assert llm.calls[0]["agent"] == "pr-slim-reviewer"


def test_run_eval_hit_outside_range_misses(tmp_path):
    r = _repo(tmp_path)
    rc, out, _ = _run(r, _vcorpus([_bug(r)]), _Llm(_reply("`ibl5/classes/Foo.php:28` other")))
    assert rc == 0
    assert _score(out).hits == 0


def test_run_eval_clean_case_finding_is_false_alarm(tmp_path):
    r = _repo(tmp_path)
    corpus = _vcorpus([_bug(r)], [_clean("c1", 12, r["shift"])])
    rc, out, _ = _run(r, corpus, _Llm(_reply("`ibl5/classes/Foo.php:3` looks wrong")))
    assert rc == 0
    s = _score(out)
    assert (s.clean_flagged, s.clean_total) == (1, 1)


def test_run_eval_lineless_important_is_not_a_hit(tmp_path):
    r = _repo(tmp_path)
    rc, out, _ = _run(r, _vcorpus([_bug(r)]), _Llm(_reply("`ibl5/classes/Foo.php` vague")))
    assert rc == 0
    assert _score(out).hits == 0
    # A lineless item must carry line 0, which never matches, not a guessed line.
    assert re_.slim_findings(["`ibl5/classes/Foo.php` vague"])[0].line == 0


def test_run_eval_nit_is_ignored(tmp_path):
    r = _repo(tmp_path)
    llm = _Llm(_reply(nits="\n- `ibl5/classes/Foo.php:12` style"))
    rc, out, _ = _run(r, _vcorpus([_bug(r)]), llm)
    assert rc == 0
    assert _score(out).hits == 0


def test_run_eval_absolute_path_finding_is_a_hit(tmp_path):
    r = _repo(tmp_path)
    llm = _Llm(lambda cwd: _reply(f"`{cwd}/ibl5/classes/Foo.php:11` off by one"))
    rc, out, _ = _run(r, _vcorpus([_bug(r)]), llm)
    assert rc == 0
    assert _score(out).hits == 1


def test_run_eval_realpath_finding_is_a_hit(tmp_path):
    r = _repo(tmp_path)
    llm = _Llm(lambda cwd: _reply(
        f"`{os.path.realpath(cwd)}/ibl5/classes/Foo.php:11` off by one"))
    rc, out, _ = _run(r, _vcorpus([_bug(r)]), llm)
    assert rc == 0
    assert _score(out).hits == 1


def test_run_eval_degraded_seat_is_an_errored_miss(tmp_path):
    r = _repo(tmp_path)
    rc, out, err = _run(r, _vcorpus([_bug(r)]), _Llm("not a verdict"))
    assert rc == 1
    assert _score(out).hits == 0
    assert "errored b1:" in err


def test_run_eval_overlays_current_agent_def(tmp_path):
    r = _repo(tmp_path)
    (r["root"] / re_.SEAT_DEF).write_text("live def edit\n")
    llm = _Llm(_reply())
    _run(r, _vcorpus([_bug(r)]), llm)
    # The case commit predates the def, so only the overlay can put it there.
    assert llm.calls[0]["def"] == b"live def edit\n"
    assert llm.calls[0]["case_file"]


def _git_out(root, *argv):
    return subprocess.run(["git", "-C", str(root), *argv], check=True,
                          capture_output=True, text=True).stdout


def _eval_dirs():
    return {p for p in os.listdir(tempfile.gettempdir()) if p.startswith(re_.TMP_PREFIX)}


def test_run_eval_leaves_git_state_untouched(tmp_path, monkeypatch):
    # A private temp dir: other xdist workers make eval dirs in the shared one.
    private_tmp = tmp_path / "private-tmp"
    private_tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(private_tmp))
    r = _repo(tmp_path)
    before = (_git_out(r["root"], "status", "--porcelain"),
              _git_out(r["root"], "worktree", "list"),
              _git_out(r["root"], "rev-parse", "HEAD"))
    dirs_before = _eval_dirs()
    corpus = _vcorpus([_bug(r)], [_clean("c1", 12, r["shift"])])
    _run(r, corpus, _Llm(_reply("`ibl5/classes/Foo.php:12` x")))
    after = (_git_out(r["root"], "status", "--porcelain"),
             _git_out(r["root"], "worktree", "list"),
             _git_out(r["root"], "rev-parse", "HEAD"))
    assert after == before
    assert _eval_dirs() <= dirs_before


@pytest.mark.parametrize("bad", [None, "text", {"verdict": "READY"}, {"important": "x"},
                                 {"important": [1]}, [None]])
def test_slim_findings_rejects_unknown_envelope(bad):
    with pytest.raises(re_.EvalUsageError, match="unparseable seat output"):
        re_.slim_findings(bad)


def test_slim_findings_reads_items():
    got = re_.slim_findings({"important": ["`a.php:12` x", "`b.sh` y", "c.md:3-5 z"]})
    assert [(f.path, f.line) for f in got] == [("a.php", 12), ("b.sh", 0), ("c.md", 3)]


def test_run_never_wired_into_ci():
    wf = Path(__file__).resolve().parents[3] / ".github" / "workflows"
    hits = [p.name for p in sorted(wf.glob("*.yml")) if "reviewer-eval run" in p.read_text()]
    assert hits == []


def test_run_json_out_shape(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps(_vcorpus([_bug(r)])))
    llm = _Llm(_reply("`ibl5/classes/Foo.php:12` off by one"))
    monkeypatch.setattr(re_, "ClaudeCli", lambda ledger: llm)
    out = tmp_path / "run.json"
    assert re_.run_corpus(corpus, json_out=out, repo=str(r["root"])) == 0
    doc = json.loads(out.read_text())
    assert doc["schema_version"] == 1
    assert doc["cases"] == {"b1": {"hit": True}}
    assert re_.parse_score_line(doc["score_line"]).hits == 1


def _three(r):
    return _vcorpus([_bug(r, id="b1"), _bug(r, id="b2"), _bug(r, id="b3")])


def test_run_eval_deadline_leaves_later_cases_unscored(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    clock = [0.0]
    reviewed = []

    def fake_case(root, case, llm, log, *, err=None):
        reviewed.append(case["id"])
        clock[0] = 10.0
        return [], ""

    monkeypatch.setattr(re_, "run_case", fake_case)
    monkeypatch.setattr(re_.time, "monotonic", lambda: clock[0])
    result = {}
    rc = re_.run_eval(r["root"], _three(r), None, io.StringIO(), None, err=io.StringIO(),
                      result=result, deadline=5.0, first=["b3"])
    assert rc == 1
    assert reviewed == ["b3"]
    assert result["unscored"] == ["b1", "b2"]
    assert result["errored"] == []
    assert list(result["case_hits"]) == ["b3"]


def test_run_eval_errored_case_leaves_case_hits(tmp_path, monkeypatch):
    r = _repo(tmp_path)

    def fake_case(root, case, llm, log, *, err=None):
        return [], ("error: boom" if case["id"] == "b2" else "")

    monkeypatch.setattr(re_, "run_case", fake_case)
    result, err = {}, io.StringIO()
    rc = re_.run_eval(r["root"], _three(r), None, io.StringIO(), None, err=err, result=result)
    assert rc == 1
    assert result["errored"] == ["b2"]
    assert result["unscored"] == []
    assert sorted(result["case_hits"]) == ["b1", "b3"]
    assert "errored b2: error: boom" in err.getvalue()


def _raising_reply(kind):
    """The second case raises; the others get a clean verdict."""
    calls = []

    def reply(cwd):
        calls.append(cwd)
        if len(calls) == 2:
            raise HarnessError(kind, "stopped")
        return _reply()
    return reply


def test_run_eval_refused_case_is_errored_and_the_rest_are_scored(tmp_path):
    r = _repo(tmp_path)
    result, err = {}, io.StringIO()
    llm = _Llm(_raising_reply("llm-refusal"))
    rc = re_.run_eval(r["root"], _three(r), llm, io.StringIO(), None, err=err, result=result)
    assert rc == 1
    assert len(llm.calls) == 3
    assert result["errored"] == ["b2"]
    assert sorted(result["case_hits"]) == ["b1", "b3"]
    assert "errored b2: llm-refusal" in err.getvalue()


@pytest.mark.parametrize("kind", ["llm-usage-limit", "llm-auth-expired"])
def test_run_eval_limit_or_expired_login_stops_the_run(tmp_path, kind):
    r = _repo(tmp_path)
    llm = _Llm(_raising_reply(kind))
    with pytest.raises(HarnessError) as exc:
        re_.run_eval(r["root"], _three(r), llm, io.StringIO(), None, err=io.StringIO())
    assert exc.value.kind == kind
    assert len(llm.calls) == 2
