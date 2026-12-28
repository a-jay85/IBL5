"""bin/reviewer-eval run: score the live slim seat offline over the corpus."""
import argparse
import io
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import pytest

from harness import reviewer_eval as re_
from harness import secret_scan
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


def test_run_eval_without_cache_reviews_every_case_each_run(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    reviewed = []

    def fake_case(root, case, llm, log, *, err=None):
        reviewed.append(case["id"])
        return [], ""

    monkeypatch.setattr(re_, "run_case", fake_case)
    for _ in range(2):
        re_.run_eval(r["root"], _three(r), None, io.StringIO(), None, err=io.StringIO())
    assert reviewed == ["b1", "b2", "b3"] * 2


def test_run_json_doc_keys_without_cache(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps(_vcorpus([_bug(r)])))
    llm = _Llm(_reply("`ibl5/classes/Foo.php:12` off by one"))
    monkeypatch.setattr(re_, "ClaudeCli", lambda ledger: llm)
    out = tmp_path / "run.json"
    assert re_.run_corpus(corpus, json_out=out, repo=str(r["root"]), partial=True) == 0
    assert sorted(json.loads(out.read_text())) == [
        "cases", "errored", "schema_version", "score_line", "unscored"]


def _stored(entry):
    """What a file would hold."""
    return json.loads(json.dumps(entry))


_CASE = {"id": "b1", "commit": "c" * 40}


def _saved(key="k1", commit=_CASE["commit"], reviewed_at=NOW,
           items=("`ibl5/classes/Foo.php:12` off by one",)):
    entry = re_.cache_entry(key, commit, re_.slim_findings(list(items)), reviewed_at)
    return {"cases": {"b1": _stored(entry)}, "clean": {}}


def _lookup(cache, key="k1", case=_CASE, now=NOW):
    return re_.cached_findings(cache, "cases", case, key, now)


def test_cache_entry_keeps_path_and_line():
    got = _lookup(_saved())
    assert [(f.path, f.line) for f in got] == [("ibl5/classes/Foo.php", 12)]


def test_cache_entry_drops_finding_text():
    entry = _saved()["cases"]["b1"]
    assert "off by one" not in json.dumps(entry)


def test_cached_findings_stale_key_is_a_miss():
    cache = _saved()
    assert _lookup(cache, key="k2") is None
    assert isinstance(_lookup(cache, key="k1"), list)


def test_cached_findings_changed_commit_is_a_miss():
    cache = _saved()
    assert _lookup(cache, case={"id": "b1", "commit": "d" * 40}) is None


@pytest.mark.parametrize("findings", [
    {}, "", None,
    [{"source": "s", "agent": "a", "path": 7, "line": 1, "score": None}],
    [{"source": "s", "agent": "a", "path": None, "line": 1, "score": None}],
])
def test_cached_findings_malformed_findings_is_a_miss(findings):
    cache = _saved()
    cache["cases"]["b1"]["findings"] = findings
    assert _lookup(cache) is None


def test_case_cache_file_passes_secret_scan(tmp_path):
    """The weekly bot commits this file, so no value may read as a secret to gitleaks."""
    root = Path(__file__).resolve().parents[3]
    corpus = re_.load_corpus(root / re_.DEFAULT_CORPUS)
    surface = re_.review_key(root)
    cases = {}
    for c in corpus["cases"]:
        if c["status"] == "confirmed":
            found = re_.slim_findings([f"`{c['expected'][0]['path']}:1` stub"])
            cases[c["id"]] = re_.cache_entry(surface, c["commit"], found, int(NOW))
    path = tmp_path / "case-results.json"
    re_.write_case_cache(path, {"cases": cases, "clean": {}})

    saved = json.loads(path.read_text())["cases"].values()
    # gitleaks' generic rule wants ten or more of these characters right after the field name.
    assert saved and not [e["key"] for e in saved if re.match(r"[\w.=-]{10}", e["key"])]

    gitleaks = secret_scan.resolve_gitleaks()
    if gitleaks:
        run = subprocess.run([gitleaks, "dir", str(path), "-c", str(root / ".gitleaks.toml"),
                              "--no-banner", "--redact"], capture_output=True, text=True)
        assert run.returncode == 0, run.stderr


def test_cached_findings_age_limit():
    cache = _saved()
    for now in (NOW, NOW + 21 * DAY, NOW + 27 * DAY):
        assert _lookup(cache, now=now) is not None, now - NOW
    for now in (NOW + 27 * DAY + 1, NOW + 28 * DAY, NOW - 1):
        assert _lookup(cache, now=now) is None, now - NOW


def test_malformed_case_cache_reviews_everything(tmp_path):
    empty = {"cases": {}, "clean": {}}
    assert re_.load_case_cache(tmp_path / "missing.json") == empty
    bad = tmp_path / "bad.json"
    for text in ("not json", "[]", "{}", '{"schema_version": 2, "cases": {}, "clean": {}}',
                 '{"schema_version": 1, "cases": null, "clean": {}}'):
        bad.write_text(text)
        assert re_.load_case_cache(bad) == empty, text
    assert _lookup({"cases": {"b1": "x"}, "clean": {}}) is None
    broken_line = _saved()
    broken_line["cases"]["b1"]["findings"][0]["line"] = "x"
    assert _lookup(broken_line) is None
    degraded = _saved()
    degraded["cases"]["b1"]["degraded"] = ["boom"]
    assert _lookup(degraded) is None


def test_review_key_tracks_input_builders(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    before = re_.review_key(r["root"])

    def other_case_input(root, commit):
        return {}, "different"

    monkeypatch.setattr(re_, "case_input", other_case_input)
    after = re_.review_key(r["root"])
    assert after != before
    surface = re_.surface_hash_worktree(r["root"])
    assert before.split("-")[0] == after.split("-")[0] == f"surface:{surface}"


def test_review_key_tracks_git_reader(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    before = re_.review_key(r["root"])
    old = re_._gitt

    def other_gitt(root, *argv):
        return old(root, *argv)

    monkeypatch.setattr(re_, "_gitt", other_gitt)
    assert re_.review_key(r["root"]) != before


@pytest.mark.parametrize("name", ["_tooled_argv", "_tooled_env", "_apply_extra_env",
                                  "_inherited_env", "_run_reaped"])
def test_review_key_tracks_adapter_functions(tmp_path, monkeypatch, name):
    r = _repo(tmp_path)
    before = re_.review_key(r["root"])

    def other(*args, **kwargs):
        return []

    monkeypatch.setattr(re_.llm_adapter, name, other)
    assert re_.review_key(r["root"]) != before


def test_review_key_tracks_dropped_env_names(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    before = re_.review_key(r["root"])
    monkeypatch.setattr(re_.llm_adapter, "GIT_LOCATION_ENV", ("GIT_DIR",))
    assert re_.review_key(r["root"]) != before


@pytest.mark.parametrize("name", ["call_tooled", "_child_env"])
def test_review_key_tracks_adapter_methods(tmp_path, monkeypatch, name):
    r = _repo(tmp_path)
    before = re_.review_key(r["root"])

    def other(self, *args, **kwargs):
        return ""

    monkeypatch.setattr(re_.llm_adapter.ClaudeCli, name, other)
    assert re_.review_key(r["root"]) != before


@pytest.mark.parametrize("name", ["TOOLED_MAX_TURNS", "TOOLED_TIMEOUT", "MAX_PROMPT_BYTES"])
def test_review_key_tracks_adapter_limits(tmp_path, monkeypatch, name):
    r = _repo(tmp_path)
    before = re_.review_key(r["root"])
    monkeypatch.setattr(re_.llm_adapter, name, getattr(re_.llm_adapter, name) + 1)
    assert re_.review_key(r["root"]) != before


def test_review_key_tracks_persist_tools(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    before = re_.review_key(r["root"])
    monkeypatch.setattr(re_.llm_adapter, "PERSIST_TOOLS", ("Write",))
    assert re_.review_key(r["root"]) != before


def _fake_cases(monkeypatch, degraded=None):
    """Stand in for `run_case` and record which ids were reviewed."""
    reviewed = []
    degraded = degraded or {}

    def fake_case(root, case, llm, log, *, err=None):
        reviewed.append(case["id"])
        return [], degraded.get(case["id"], "")

    monkeypatch.setattr(re_, "run_case", fake_case)
    return reviewed


def _pass(r, corpus, cache, **kw):
    out, result = io.StringIO(), {}
    rc = re_.run_eval(r["root"], corpus, None, out, None, err=io.StringIO(),
                      result=result, cache=cache, **kw)
    return rc, out.getvalue(), result


def _cold():
    return {"cases": {}, "clean": {}}


def test_run_eval_warm_pass_makes_no_reviews(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    reviewed = _fake_cases(monkeypatch)
    corpus = _vcorpus([_bug(r, id="b1"), _bug(r, id="b2"), _bug(r, id="b3")],
                      [_clean("c1", 12, r["shift"])])
    rc, cold_out, result = _pass(r, corpus, _cold())
    assert rc == 0 and len(reviewed) == 4
    reviewed.clear()
    rc, warm_out, result = _pass(r, corpus, _stored(result["case_results"]))
    assert rc == 0
    assert reviewed == []
    assert warm_out == cold_out
    assert sorted(result["reused"]) == ["b1", "b2", "b3", "c1"]


def test_run_eval_saved_cases_ignore_deadline(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    reviewed = _fake_cases(monkeypatch)
    _, _, result = _pass(r, _three(r), _cold())
    reviewed.clear()
    monkeypatch.setattr(re_.time, "monotonic", lambda: 10.0)
    rc, _, result = _pass(r, _three(r), _stored(result["case_results"]), deadline=0.0)
    assert rc == 0
    assert result["unscored"] == []
    assert reviewed == []


def test_run_eval_errored_case_is_not_saved(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    reviewed = _fake_cases(monkeypatch, {"b2": "error: boom"})
    rc, _, result = _pass(r, _three(r), _cold())
    assert rc == 1
    assert sorted(result["case_results"]["cases"]) == ["b1", "b3"]
    reviewed.clear()
    _pass(r, _three(r), _stored(result["case_results"]))
    assert reviewed == ["b2"]


def test_run_eval_expected_edit_rescored_without_review(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    reviewed = []

    def fake_case(root, case, llm, log, *, err=None):
        reviewed.append(case["id"])
        return re_.slim_findings(["`ibl5/classes/Foo.php:12` off by one"]), ""

    monkeypatch.setattr(re_, "run_case", fake_case)
    corpus = _vcorpus([_bug(r)])
    _, out, result = _pass(r, corpus, _cold())
    assert _score(out).hits == 1
    moved = json.loads(json.dumps(corpus))
    (rng,) = moved["cases"][0]["expected"]
    rng["start"], rng["end"] = 900, 901
    reviewed.clear()
    _, out, _ = _pass(r, moved, _stored(result["case_results"]))
    assert _score(out).hits == 0
    assert reviewed == []


def test_run_corpus_reuses_saved_results(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps(_vcorpus([_bug(r)])))
    llm = _Llm(_reply("`ibl5/classes/Foo.php:12` off by one"))
    monkeypatch.setattr(re_, "ClaudeCli", lambda ledger: llm)
    cache, out = tmp_path / "case-results.json", tmp_path / "run.json"

    def run():
        assert re_.run_corpus(corpus, json_out=out, repo=str(r["root"]), partial=True,
                              cache_path=cache) == 0
        return json.loads(out.read_text())

    doc = run()
    assert not cache.exists()
    assert len(llm.calls) == 1
    re_.write_case_cache(cache, doc["case_results"])
    doc = run()
    assert len(llm.calls) == 1
    assert doc["reused"] == ["b1"]


def test_manual_run_ignores_saved_results(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    doc = _vcorpus([_bug(r)])
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps(doc))
    llm = _Llm(_reply("`ibl5/classes/Foo.php:12` off by one"))
    monkeypatch.setattr(re_, "ClaudeCli", lambda ledger: llm)
    case = doc["cases"][0]
    entry = re_.cache_entry(re_.review_key(r["root"]), case["commit"], [],
                            int(re_.time.time()))
    re_.write_case_cache(r["root"] / re_.CASE_CACHE_PATH,
                         {"cases": {case["id"]: entry}, "clean": {}})
    assert re_._cmd_run(argparse.Namespace(corpus=corpus, json_out=None,
                                           repo=str(r["root"]))) == 0
    assert len(llm.calls) == 1


def test_weekly_command_passes_case_cache_path(tmp_path, monkeypatch):
    from harness import reviewer_eval_grow as grow
    r = _repo(tmp_path)
    seen = []
    monkeypatch.setattr(re_, "run_corpus", lambda *a, **kw: seen.append(kw) or 0)
    monkeypatch.setattr(grow, "run_weekly",
                        lambda out_dir, dry_run, max_new, run_fn, bot_pr_open, repo=None:
                        run_fn(Path("c"), json_out=Path("j")))
    args = argparse.Namespace(out_dir=str(tmp_path / "out"), dry_run=False, max_new=5,
                              bot_pr_open=False, repo=str(r["root"]))
    assert re_._cmd_weekly(args) == 0
    assert seen[0]["cache_path"] == re_._repo_root(str(r["root"])) / re_.CASE_CACHE_PATH


def test_real_corpus_saved_pass_matches_uncached(monkeypatch):
    root = Path(__file__).resolve().parents[3]
    corpus = re_.load_corpus(root / re_.DEFAULT_CORPUS)
    confirmed = [c for c in corpus["cases"] if c["status"] == "confirmed"]
    replies = {}
    for n, c in enumerate(confirmed):
        e = c["expected"][0]
        replies["bug", c["commit"]] = [
            f"`{e['path']}:{e['start']}` stub" if n % 2 == 0 else "`no/such/file.php:1` stub"]
    for n, c in enumerate(corpus["clean"]):
        replies["clean", c["commit"]] = ["`no/such/file.php:1` stub"] if n % 3 == 0 else []
    calls = []

    def fake_case(root_, case, llm, log, *, err=None):
        calls.append(case["id"])
        kind = "bug" if "expected" in case else "clean"
        return re_.slim_findings(replies[kind, case["commit"]]), ""

    monkeypatch.setattr(re_, "run_case", fake_case)

    def score(cache):
        calls.clear()
        out, result = io.StringIO(), {}
        assert re_.run_eval(root, corpus, None, out, None, err=io.StringIO(),
                            result=result, cache=cache) == 0
        return out.getvalue(), len(calls), result

    total = len(confirmed) + len(corpus["clean"])
    plain, plain_calls, _ = score(None)
    cold, cold_calls, saved = score({"cases": {}, "clean": {}})
    warm, warm_calls, _ = score(json.loads(json.dumps(saved["case_results"])))
    print(plain, cold, warm, plain_calls, cold_calls, warm_calls)
    s = _score(plain)
    assert 0 < s.hits < s.scored and s.clean_flagged > 0
    assert plain == cold == warm
    assert (plain_calls, cold_calls, warm_calls) == (total, total, 0)
