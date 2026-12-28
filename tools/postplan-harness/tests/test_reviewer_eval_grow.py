"""grow, compare and weekly: how the reviewer-eval corpus grows and how a drop is judged."""
import dataclasses
import json
import subprocess
import textwrap
from pathlib import Path

import pytest

from harness import reviewer_eval as re_
from harness import reviewer_eval_grow as grow
from tests.test_reviewer_eval import DAY, NOW, _bug, _clean, _commit, _mk_repo, _vcorpus


@pytest.fixture(autouse=True)
def _no_floor(monkeypatch):
    monkeypatch.setattr(re_, "CATEGORY_FLOOR", {})


def _candidate(intro_pr, commit, fix_pr, fix_commit, path, start=1, end=3, **kw):
    c = {"id": f"bug-pr{intro_pr}-x", "kind": "bug", "status": "unconfirmed", "pr": intro_pr,
         "commit": commit, "fix_pr": fix_pr, "fix_commit": fix_commit,
         "expected": [{"path": path, "start": start, "end": end}], "description": "",
         "_gap_days": 1, "_fix_subject": f"fix: repair (#{fix_pr})"}
    c.update(kw)
    return c


def _pair(r, i, **kw):
    """An intro commit that adds a file and a later fix that removes one of its lines."""
    path = f"ibl5/classes/New{i}.php"
    intro = _commit(r["root"], f"feat: add {i} (#{100 + i})", NOW - (30 - i) * DAY,
                    {path: "a\nb\nc\n"})
    fix = _commit(r["root"], f"fix: repair {i} (#{200 + i})", NOW - (20 - i) * DAY,
                  {path: "a\nfixed\nc\n"})
    return _candidate(100 + i, intro, 200 + i, fix, path, **kw)


def _grow(r, corpus, candidates, max_new=5, window_days=30):
    return grow.grow_corpus(corpus, candidates, max_new, window_days, r["root"])


def test_grow_skips_existing_pair(tmp_path):
    r = _mk_repo(tmp_path)
    corpus = _vcorpus([_bug(r)])
    dup = _candidate(10, r["intro"], 11, r["fix"], "ibl5/classes/Foo.php", 10, 14)
    new, report = _grow(r, corpus, [dup])
    assert new["cases"] == corpus["cases"]
    assert report["added"] == []
    assert report["skipped"][0]["reason"] == "duplicate of b1"


def test_grow_rerun_is_noop(tmp_path):
    r = _mk_repo(tmp_path)
    candidates = [_pair(r, 1)]
    once, first = _grow(r, _vcorpus([_bug(r)]), candidates)
    twice, second = _grow(r, once, candidates)
    assert len(first["added"]) == 1
    assert second["added"] == []
    assert twice == once


def test_grow_drops_blame_failure(tmp_path):
    r = _mk_repo(tmp_path)
    bad = _candidate(10, r["intro"], 13, r["fix2"], "ibl5/classes/Foo.php", 15, 19)
    corpus = _vcorpus([_bug(r)])
    new, report = _grow(r, corpus, [bad])
    assert new["cases"] == corpus["cases"]
    assert report["skipped"][0]["reason"].startswith("blame: ")


def test_grow_suffixes_colliding_id(tmp_path):
    r = _mk_repo(tmp_path)
    new, report = _grow(r, _vcorpus([_bug(r)]), [_pair(r, 1, id="b1")])
    assert [a["id"] for a in report["added"]] == ["b1-2"]
    assert [c["id"] for c in new["cases"]] == ["b1", "b1-2"]


def test_grow_caps_new_cases(tmp_path):
    r = _mk_repo(tmp_path)
    candidates = [_pair(r, i) for i in range(7)]
    _, report = _grow(r, _vcorpus([_bug(r)]), list(reversed(candidates)), max_new=5)
    assert [a["pr"] for a in report["added"]] == [100, 101, 102, 103, 104]
    assert [s["reason"] for s in report["skipped"]] == ["weekly cap of 5 reached"] * 2


def test_grow_output_passes_schema(tmp_path):
    r = _mk_repo(tmp_path)
    candidate = _pair(r, 1, _fix_subject="fix: bump @types/node " + "x" * 400)
    new, report = _grow(r, _vcorpus([_bug(r)]), [candidate])
    assert len(report["added"]) == 1
    assert re_.validate_schema(new) == []
    assert re_.validate_git(r["root"], new, now=NOW) == []
    added = new["cases"][-1]
    assert added["status"] == "confirmed"
    assert added["description"].startswith("Fixed by: fix: bump (at)types/node")
    assert not [k for k in added if k.startswith("_")]
    assert json.loads(grow.dump_corpus(new)) == new


def test_grow_skips_intro_outside_window(tmp_path):
    r = _mk_repo(tmp_path)
    late = _pair(r, 1, _gap_days=61)
    edge = _pair(r, 2, _gap_days=60)
    _, report = _grow(r, _vcorpus([_bug(r)]), [late, edge], window_days=60)
    assert [a["pr"] for a in report["added"]] == [102]
    assert report["skipped"][0]["reason"] == "introducing PR older than window (61 days)"


def test_grow_refuses_corpus_that_fails_validate(tmp_path):
    r = _mk_repo(tmp_path)
    broken = _bug(r, id="b2", expected=[{"path": "ibl5/classes/Foo.php", "start": 20, "end": 21}])
    with pytest.raises(grow.GrowError):
        _grow(r, _vcorpus([_bug(r), broken]), [_pair(r, 1)])


def test_grow_skips_doc_only_case(tmp_path):
    r = _mk_repo(tmp_path)
    path = "ibl5/docs/N.md"
    intro = _commit(r["root"], "docs: add note (#101)", NOW - 20 * DAY,
                    {path: "intro\n26 controllers\nbody\n"})
    fix = _commit(r["root"], "fix: add a controller (#201)", NOW - 10 * DAY,
                  {path: "intro\n27 controllers\nbody\n"})
    corpus = _vcorpus([_bug(r)])
    new, report = _grow(r, corpus, [_candidate(101, intro, 201, fix, path, 2, 2)])
    assert new["cases"] == corpus["cases"]
    assert report["skipped"][0]["reason"] == "only doc lines (docs cases are hand-curated)"


def test_grow_keeps_code_ranges_of_a_mixed_case(tmp_path):
    r = _mk_repo(tmp_path)
    code, doc = "ibl5/classes/Mix.php", "ibl5/docs/Mix.md"
    intro = _commit(r["root"], "feat: add mix (#101)", NOW - 20 * DAY,
                    {code: "a\nwrong\nc\n", doc: "x\nold\n"})
    fix = _commit(r["root"], "fix: repair mix (#201)", NOW - 10 * DAY,
                  {code: "a\nright\nc\n", doc: "x\nnew\n"})
    candidate = _candidate(101, intro, 201, fix, code, 2, 2)
    candidate["expected"].append({"path": doc, "start": 2, "end": 2})
    _, report = _grow(r, _vcorpus([_bug(r)]), [candidate])
    assert report["added"][0]["expected"] == [{"path": code, "start": 2, "end": 2}]


def test_grow_skips_clean_case_commit(tmp_path):
    r = _mk_repo(tmp_path)
    candidate = _pair(r, 1)
    corpus = _vcorpus([_bug(r)], [_clean("c1", 101, candidate["commit"])])
    _, report = _grow(r, corpus, [candidate])
    assert report["added"] == []
    assert report["skipped"][0]["reason"] == "commit is a clean case"


def test_mined_candidates_parses_lines(tmp_path, monkeypatch):
    seen = {}

    def fake(root, *, ref, since, limit, out):
        seen["limit"] = limit
        out.write('{"id": "a"}\n{"id": "b"}\n')
        return 0

    monkeypatch.setattr(grow, "mine_bugs", fake)
    assert grow.mined_candidates(tmp_path, "HEAD", "2026-01-01") == [{"id": "a"}, {"id": "b"}]
    assert seen["limit"] == 500


# --- compare ----------------------------------------------------------------

def _doc(hits):
    return re_.baseline_doc("line", hits)


def _compare(tmp_path, baseline_text, current_hits, *extra):
    base = tmp_path / "baseline.json"
    cur = tmp_path / "current.json"
    base.write_text(baseline_text)
    cur.write_text(re_.dump_baseline(_doc(current_hits)))
    rc = re_.main(["compare", "--baseline", str(base), "--current", str(cur), *extra])
    return rc, base.read_text(), cur.read_text()


def test_compare_flags_drop_on_shared_ids(tmp_path, capsys):
    baseline = re_.dump_baseline(_doc({"a": True, "b": True}))
    rc, _, _ = _compare(tmp_path, baseline, {"a": True, "b": False})
    assert rc == 1
    assert "shared=2 hits 2->1 lost=1 new=0" in capsys.readouterr().out


def test_compare_ignores_new_case_misses(tmp_path, capsys):
    baseline = re_.dump_baseline(_doc({"a": True}))
    rc, _, _ = _compare(tmp_path, baseline, {"a": True, "z": False})
    assert rc == 0
    assert "shared=1 hits 1->1 lost=0 new=1" in capsys.readouterr().out


def test_compare_empty_baseline_seeds(tmp_path):
    baseline = re_.dump_baseline(re_.baseline_doc(None, {}))
    rc, written, current = _compare(tmp_path, baseline, {"a": False}, "--write")
    assert rc == 0
    assert written == current


def test_compare_rejects_malformed_baseline(tmp_path, capsys):
    rc, written, _ = _compare(tmp_path, '{"cases": []}', {"a": True}, "--write")
    assert rc == 2
    assert written == '{"cases": []}'
    assert "baseline.json" in capsys.readouterr().err


# --- weekly -----------------------------------------------------------------

SCORE = re_.Score(v="0" * 12, c="1" * 12, hits=1, scored=2, false_alarms=0,
                  clean_flagged=0, clean_total=0, degraded=0)


class _Run:
    def __init__(self, rc=0, errored=(), unscored=(), misses=(), case_results=None,
                 reused=()):
        self.rc = rc
        self.misses = set(misses)
        self.errored = list(errored)
        self.unscored = list(unscored)
        self.case_results = case_results
        self.reused = list(reused)
        self.calls = []
        self.firsts = []

    def __call__(self, corpus_path, json_out, first=()):
        self.calls.append(json.loads(corpus_path.read_text()))
        self.firsts.append(list(first))
        if self.rc in (0, 1):
            skipped = set(self.errored) | set(self.unscored)
            ids = [c["id"] for c in self.calls[-1]["cases"] if c["id"] not in skipped]
            score = dataclasses.replace(SCORE, scored=len(ids) + len(self.errored),
                                        degraded=len(self.errored))
            doc = re_.baseline_doc(re_.format_score_line(score),
                                   {i: i not in self.misses for i in ids})
            doc["errored"] = self.errored
            doc["unscored"] = self.unscored
            if self.case_results is not None:
                doc["case_results"] = self.case_results
                doc["reused"] = self.reused
            json_out.write_text(re_.dump_baseline(doc))
        return self.rc


def _weekly_repo(tmp_path, monkeypatch, candidates):
    r = _mk_repo(tmp_path)
    found = [candidate(r) for candidate in candidates]
    r["mined"] = []

    def mined(root, ref, since, limit=500):
        r["mined"].append(since)
        return found

    monkeypatch.setattr(grow, "mined_candidates", mined)
    r["corpus"] = r["root"] / re_.DEFAULT_CORPUS
    r["baseline"] = r["root"] / re_.BASELINE_PATH
    r["corpus"].parent.mkdir(parents=True)
    r["corpus"].write_text(grow.dump_corpus(_vcorpus([_bug(r)])))
    r["baseline"].write_text(re_.dump_baseline(re_.baseline_doc(None, {})))
    r["found"] = found
    return r


def _week(r, tmp_path, run_fn, **kw):
    out = tmp_path / "out"
    rc = grow.run_weekly(out, False, 5, run_fn, repo=str(r["root"]), **kw)
    return rc, out, json.loads((out / "outcome.json").read_text())


def _valid(r):
    return _pair(r, 1)


def _duplicate(r):
    return _candidate(10, r["intro"], 11, r["fix"], "ibl5/classes/Foo.php", 10, 14)


def _blame_fail(r):
    return _candidate(10, r["intro"], 13, r["fix2"], "ibl5/classes/Foo.php", 15, 19)


def test_weekly_skips_when_bot_pr_open(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    before = r["corpus"].read_bytes()
    run_fn = _Run()
    rc, _, outcome = _week(r, tmp_path, run_fn, bot_pr_open=True)
    assert rc == 0
    assert (len(run_fn.calls), len(r["mined"])) == (0, 0)
    assert outcome["skipped_week"] == "bot-pr-open"
    assert r["corpus"].read_bytes() == before


def test_weekly_skips_paid_run_when_none_added(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_duplicate])
    run_fn = _Run()
    rc, _, outcome = _week(r, tmp_path, run_fn)
    assert rc == 0
    assert run_fn.calls == []
    assert outcome["ran"] is False


def test_weekly_runs_and_renders_body(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid, _blame_fail])
    run_fn = _Run()
    rc, out, outcome = _week(r, tmp_path, run_fn)
    assert rc == 0
    assert len(run_fn.calls) == 1
    assert (outcome["added"], outcome["ran"], outcome["drop"]) == (1, True, False)
    body = (out / "pr-body.md").read_text()
    valid, bad = r["found"]
    assert f"| bug-pr101-x | #101 | {valid['fix_commit'][:12]} | ibl5/classes/New1.php:1-3 |" \
        in body
    assert f"- #10 fixed by {bad['fix_commit'][:12]}: blame: " in body
    assert [c["id"] for c in json.loads(r["corpus"].read_text())["cases"]] == ["b1", "bug-pr101-x"]
    assert sorted(json.loads(r["baseline"].read_text())["cases"]) == ["b1", "bug-pr101-x"]


def test_weekly_body_score_lines_parse(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    _, out, _ = _week(r, tmp_path, _Run())
    body = (out / "pr-body.md").read_text()
    befores, afters = re_._BEFORE_RE.findall(body), re_._AFTER_RE.findall(body)
    assert (len(befores), len(afters)) == (1, 1)
    assert re_.parse_score_line(befores[0]) == SCORE
    assert re_.parse_score_line(afters[0]) == SCORE


def test_weekly_run_failure_restores_corpus(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    corpus, baseline = r["corpus"].read_bytes(), r["baseline"].read_bytes()
    run_fn = _Run(rc=3)
    rc, _, outcome = _week(r, tmp_path, run_fn)
    assert rc == 3
    assert len(run_fn.calls[0]["cases"]) == 2
    assert r["corpus"].read_bytes() == corpus
    assert r["baseline"].read_bytes() == baseline
    assert outcome["run_exit"] == 3


def _two_new(r):
    return _pair(r, 1)


def _two_new_b(r):
    return _pair(r, 2)


def test_weekly_keeps_scores_when_a_new_case_errors(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_two_new, _two_new_b])
    run_fn = _Run(rc=1, errored=["bug-pr102-x"])
    rc, out, outcome = _week(r, tmp_path, run_fn)
    assert rc == 0
    assert [c["id"] for c in json.loads(r["corpus"].read_text())["cases"]] == ["b1", "bug-pr101-x"]
    committed = json.loads(r["baseline"].read_text())
    assert "errored" not in committed and "unscored" not in committed
    assert sorted(committed["cases"]) == ["b1", "bug-pr101-x"]
    # The score line names the committed corpus and leaves out the dropped degraded miss.
    line = re_.parse_score_line(committed["score_line"])
    assert line.c == re_.corpus_digest(json.loads(r["corpus"].read_text()))
    assert (line.scored, line.degraded) == (2, 0)
    body = (out / "pr-body.md").read_text()
    assert "## Not scored this week\n\n- bug-pr102-x: errored" in body
    assert "bug-pr102-x |" not in body
    assert (outcome["ran"], outcome["added"]) == (True, 1)


def test_weekly_all_new_cases_errored_restores_corpus(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    corpus, baseline = r["corpus"].read_bytes(), r["baseline"].read_bytes()
    run_fn = _Run(rc=1, errored=["bug-pr101-x"])
    rc, _, outcome = _week(r, tmp_path, run_fn)
    assert rc == 0
    assert r["corpus"].read_bytes() == corpus
    assert r["baseline"].read_bytes() == baseline
    assert outcome["ran"] is False
    assert outcome["added"] == 0


def test_weekly_all_new_errored_still_flags_a_drop(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    r["baseline"].write_text(re_.dump_baseline(re_.baseline_doc(None, {"b1": True})))
    corpus, baseline = r["corpus"].read_bytes(), r["baseline"].read_bytes()
    run_fn = _Run(rc=1, errored=["bug-pr101-x"], misses=["b1"])
    rc, _, outcome = _week(r, tmp_path, run_fn)
    assert rc == 1
    assert (outcome["drop"], outcome["lost"], outcome["ran"]) == (True, ["b1"], False)
    assert outcome["not_scored"] == [{"id": "bug-pr101-x", "why": "errored"}]
    assert r["corpus"].read_bytes() == corpus
    assert r["baseline"].read_bytes() == baseline


def test_weekly_lists_a_lost_case_when_a_gained_case_offsets_it(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    # The mined case is already in the baseline as a miss, so its hit offsets b1's loss.
    r["baseline"].write_text(re_.dump_baseline(
        re_.baseline_doc(None, {"b1": True, "bug-pr101-x": False})))
    rc, _, outcome = _week(r, tmp_path, _Run(misses=["b1"]))
    assert rc == 0
    assert (outcome["drop"], outcome["lost"], outcome["ran"]) == (False, ["b1"], True)
    # The commit path records the loss as a miss, so next week cannot list it again.
    assert json.loads(r["baseline"].read_text())["cases"]["b1"] == {"hit": False}


def test_weekly_unscored_shared_case_not_lost(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    r["baseline"].write_text(re_.dump_baseline(re_.baseline_doc(None, {"b1": True})))
    run_fn = _Run(rc=1, unscored=["b1"])
    rc, _, outcome = _week(r, tmp_path, run_fn)
    assert rc == 0
    assert outcome["lost"] == []
    assert outcome["drop"] is False
    committed = json.loads(r["baseline"].read_text())
    assert committed["cases"]["b1"] == {"hit": True}
    assert committed["cases"]["bug-pr101-x"] == {"hit": True}
    assert "unscored" not in committed


def test_weekly_passes_new_ids_first(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_two_new, _two_new_b])
    run_fn = _Run()
    _week(r, tmp_path, run_fn)
    assert run_fn.firsts == [["bug-pr101-x", "bug-pr102-x"]]


_RESULTS = {"cases": {"b1": re_.cache_entry("k1", "c" * 40, [], int(NOW))}, "clean": {}}
_SEEDED = b"known bytes\n"


def _seed_results(r):
    path = r["root"] / re_.CASE_CACHE_PATH
    path.write_bytes(_SEEDED)
    return path


def test_weekly_writes_case_results(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    rc, _, _ = _week(r, tmp_path, _Run(case_results=_RESULTS))
    assert rc == 0
    assert re_.load_case_cache(r["root"] / re_.CASE_CACHE_PATH) == _RESULTS


def test_weekly_baseline_excludes_case_results(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    _week(r, tmp_path, _Run(case_results=_RESULTS, reused=("b1",)))
    assert sorted(json.loads(r["baseline"].read_text())) == [
        "cases", "schema_version", "score_line"]


@pytest.mark.parametrize("reused", [("b1",), ()])
def test_weekly_body_names_reused_count(tmp_path, monkeypatch, reused):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    _, out, _ = _week(r, tmp_path, _Run(case_results=_RESULTS, reused=reused))
    body = (out / "pr-body.md").read_text()
    if reused:
        assert "Case results reused from earlier runs: 1" in body
    else:
        assert "reused from earlier runs" not in body
    (after,) = [ln for ln in body.splitlines() if ln.startswith(re_.AFTER_LABEL)]
    assert re_.parse_score_line(after[len(re_.AFTER_LABEL):].strip()) == SCORE


def test_weekly_no_new_case_left_keeps_case_results(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    path = _seed_results(r)
    run_fn = _Run(rc=1, errored=["bug-pr101-x"], case_results=_RESULTS)
    rc, _, outcome = _week(r, tmp_path, run_fn)
    assert rc == 0
    assert outcome["ran"] is False
    assert path.read_bytes() == _SEEDED


def test_weekly_stopped_run_keeps_case_results(tmp_path, monkeypatch):
    r = _weekly_repo(tmp_path, monkeypatch, [_valid])
    path = _seed_results(r)
    rc, _, outcome = _week(r, tmp_path, _Run(rc=3, case_results=_RESULTS))
    assert rc == 3
    assert outcome["ran"] is False
    assert path.read_bytes() == _SEEDED


@pytest.mark.parametrize("present", [True, False])
def test_workflow_stages_case_results(tmp_path, present):
    checkout = Path(__file__).resolve().parents[3]
    workflow = (checkout / ".github" / "workflows" / "reviewer-eval-grow.yml").read_text()
    lines = workflow.splitlines()
    fixtures = "tools/postplan-harness/fixtures/reviewer-eval"
    start = next(i for i, ln in enumerate(lines)
                 if ln.strip().startswith(f"git add {fixtures}/corpus.json"))
    end = next(i for i in range(start, len(lines))
               if lines[i].strip() == 'git commit -m "$title"')
    snippet = textwrap.dedent("\n".join(lines[start:end]))

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    wanted = [f"{fixtures}/corpus.json", f"{fixtures}/baseline.json"]
    if present:
        wanted.append(re_.CASE_CACHE_PATH)
    for rel in wanted:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("{}\n")
    ran = subprocess.run(["bash", "-e", "-c", snippet], cwd=repo, capture_output=True,
                         text=True)
    assert ran.returncode == 0, ran.stderr
    staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=repo, check=True,
                            capture_output=True, text=True).stdout.split()
    assert sorted(staged) == sorted(wanted)
    ignored = subprocess.run(["git", "check-ignore", "-q", re_.CASE_CACHE_PATH], cwd=checkout)
    assert ignored.returncode == 1
