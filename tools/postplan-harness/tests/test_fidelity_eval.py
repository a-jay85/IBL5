"""Tests for the plan-fidelity reviewer eval."""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from harness import fidelity
from harness import fidelity_eval as fe
from harness.state import HarnessError

# conftest redirects verdict_path per test; these tests also need the production one.
REAL_VERDICT_PATH = fidelity.verdict_path
ROOT = Path(__file__).resolve().parents[3]


def test_characterize_fidelity_verdict_io(tmp_path):
    assert (REAL_VERDICT_PATH("fidelity-eval-x-1")
            == "/tmp/post-plan-fidelity-verdict-fidelity-eval-x-1.md")
    for i, word in enumerate(("READY WITH NOTES", "NOT READY", "READY")):
        p = tmp_path / f"v{i}.md"
        p.write_text(f"## FINDINGS\n\nbody\n\n{word}\n")
        assert fidelity.parse_verdict(str(p)) == word
    cut = tmp_path / "cut.md"
    cut.write_text("NOT READY\n\n## DIGEST\n\nREADY\n")
    assert fidelity.parse_verdict(str(cut)) == "NOT READY"
    empty = tmp_path / "empty.md"
    empty.write_text("")
    assert fidelity.parse_verdict(str(empty)) is None


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *fe.IDENTITY_ARGS, *args],
                          capture_output=True, text=True, check=True).stdout


def _commit(repo, files, subject):
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", subject)
    return _git(repo, "rev-parse", "HEAD").strip()


def _empty_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _commit(repo, {"README": "x\n"}, "init")
    return repo


def _plan(*paths):
    listed = "".join(f"- `{p}` (new)\n" for p in paths)
    return f"# Plan: x\n\n## Critical Files\n\n{listed}"


def _corpus(tmp_path):
    cases = []
    for pr in (1, 2, 3):
        d = tmp_path / f"pr{pr}"
        d.mkdir()
        (d / "plan.md").write_text(_plan("src/a.py", "src/b.py"))
        (d / "pr-body.md").write_text("body\n")
        common = {"pr": pr, "base": "a" * 40, "head": "b" * 40, "plan": f"pr{pr}/plan.md",
                  "pr_body": f"pr{pr}/pr-body.md", "source": "s"}
        cases.append({"id": f"pr{pr}-clean", "expected": "pass", "omit": None, **common})
        cases.append({"id": f"pr{pr}-omit", "expected": "not-ready", "omit": "src/a.py", **common})
    return {"version": 1, "cases": cases}


def test_schema_rejects_defect_without_omit(tmp_path):
    corpus = _corpus(tmp_path)
    assert fe.validate_schema(corpus, tmp_path) == []
    corpus["cases"][1]["omit"] = None
    assert any("needs an omit path" in e for e in fe.validate_schema(corpus, tmp_path))
    corpus["cases"][1]["omit"] = "src/a.py"
    corpus["cases"][0]["omit"] = "src/a.py"
    assert any("must not name an omit path" in e for e in fe.validate_schema(corpus, tmp_path))


def test_schema_rejects_omit_not_named_in_plan(tmp_path):
    corpus = _corpus(tmp_path)
    corpus["cases"][1]["omit"] = "src/zzz.py"
    assert any("not named in the plan" in e for e in fe.validate_schema(corpus, tmp_path))
    corpus["cases"][1]["omit"] = "src/a.py"
    (tmp_path / "pr1" / "plan.md").write_text(_plan("src/a_sibling.py", "src/b.py"))
    assert any("not named in the plan" in e for e in fe.validate_schema(corpus, tmp_path))


def test_privacy_screen_near_misses():
    token = "ghp_" + "a1" * 18
    assert fe.privacy_hits("mail x@y.io now") == ["x@y.io"]
    assert fe.privacy_hits(f"key {token} end") == [token]
    for clean in ("noreply@anthropic.com", "a@b", "the ghp_ prefix"):
        assert fe.privacy_hits(clean) == []
    # The prose near-miss only guards the length bound if a {0,} bound would flag it.
    loose = re.compile(fe.TOKEN_RE.pattern.replace("{20,}", "{0,}"))
    assert loose.search("the ghp_ prefix")


def _packet(packets, repo, pr, base, head, plan, *, diff=None, verdict="READY"):
    run = packets / f"live-x-20261005-1200{pr:02d}-1"
    packet = run / "fidelity-packet"
    packet.mkdir(parents=True)
    (packet / "context.md").write_text(f"# Context\n\nPR_NUMBER: {pr}\n")
    (packet / "plan.md").write_text(plan)
    (packet / "diff.patch").write_text(diff if diff is not None else _git(repo, "diff", base, head))
    (run / "raw-plan-fidelity-review-attempt0.txt").write_text(f"{verdict}\n")


def _mine(tmp_path, repo, packets, merges, merged_at):
    def gh_json(argv):
        pr = int(argv[2])
        return {"state": "MERGED", "mergeCommit": {"oid": merges[pr]},
                "mergedAt": merged_at.get(pr, "2026-10-05T00:00:00Z"), "labels": [], "body": "b"}

    return fe.mine(repo, packets_root=packets, gh_json=gh_json, since="2026-10-01",
                   out_path=tmp_path / "candidates.jsonl",
                   check_plan_bin=ROOT / "bin/check-plan")


def test_mine_skips_packet_with_stale_diff(tmp_path):
    repo, packets = _empty_repo(tmp_path), tmp_path / "packets"
    merges = {}
    for pr in (11, 12, 13, 14):
        base = _git(repo, "rev-parse", "HEAD").strip()
        files = [f"src{pr}/a.py", f"src{pr}/b.py"]
        merges[pr] = _commit(repo, {f: f"v = {pr}\n" for f in files}, f"feat: {pr}")
        diff = None
        if pr == 11:
            diff = _git(repo, "diff", base, merges[pr]).replace("+v = 11", "+v = 99")
        _packet(packets, repo, pr, base, merges[pr], _plan(*files), diff=diff,
                verdict="NOT READY" if pr == 13 else "READY")
    today = datetime.datetime.now(datetime.timezone.utc).isoformat()
    rows = _mine(tmp_path, repo, packets, merges, {14: today})
    assert [r["pr"] for r in rows] == [12]


def test_mine_omit_skips_test_paths(tmp_path):
    repo, packets = _empty_repo(tmp_path), tmp_path / "packets"
    merges = {}
    wanted = {21: ["tests/test_a.py", "bin/test-a", "src/a.py"],
              22: ["tests/test_b.py", "bin/test-b"]}
    for pr, files in wanted.items():
        base = _git(repo, "rev-parse", "HEAD").strip()
        merges[pr] = _commit(repo, {f: f"v = {pr}\n" for f in files}, f"feat: {pr}")
        _packet(packets, repo, pr, base, merges[pr], _plan(*files))
    rows = _mine(tmp_path, repo, packets, merges, {})
    assert [(r["pr"], r["omit"]) for r in rows] == [(21, "src/a.py")]
    fe.write_fixture(rows, tmp_path / "corpus" / "corpus.json")
    written = json.loads((tmp_path / "corpus" / "corpus.json").read_text())
    assert [c["id"] for c in written["cases"]] == ["pr21-clean", "pr21-omit"]
    for case in written["cases"]:
        for key in ("plan", "pr_body"):
            assert (tmp_path / "corpus" / case[key]).suffix == ".txt"
            assert (tmp_path / "corpus" / case[key]).is_file()


def test_mine_skips_decompiler_tokens_and_keeps_snapshots_verbatim(tmp_path):
    repo, packets = _empty_repo(tmp_path), tmp_path / "packets"
    name = "FUN" + "_00401a2b"
    notes = {41: f"port {name}", 42: "grep -e 'FUN" + "_'", 43: "plain", 44: "plain"}
    merges, plans = {}, {}
    for pr, note in notes.items():
        base = _git(repo, "rev-parse", "HEAD").strip()
        files = [f"src{pr}/a.py", f"src{pr}/b.py"]
        merges[pr] = _commit(repo, {f: f"v = {pr}\n" for f in files}, f"feat: {pr}")
        plans[pr] = f"{_plan(*files)}\n{note}\n"
        _packet(packets, repo, pr, base, merges[pr], plans[pr])

    def gh_json(argv):
        pr = int(argv[2])
        return {"state": "MERGED", "mergeCommit": {"oid": merges[pr]},
                "mergedAt": "2026-10-05T00:00:00Z", "labels": [],
                "body": f"ports {name}\n" if pr == 44 else "b"}

    rows = fe.mine(repo, packets_root=packets, gh_json=gh_json, since="2026-10-01",
                   out_path=tmp_path / "candidates.jsonl", check_plan_bin=ROOT / "bin/check-plan")
    assert sorted(r["pr"] for r in rows) == [42, 43]
    fe.write_fixture(rows, tmp_path / "corpus" / "corpus.json")
    assert (tmp_path / "corpus" / "pr42" / "plan.txt").read_text() == plans[42]


def test_mine_gh_is_read_only():
    with pytest.raises(fe.EvalUsageError):
        fe.default_gh_json(["api", "-X", "POST", "repos/x"])


def test_surface_hash_tracks_procedure_docs(tmp_path):
    def put(rel, text):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    watched = (fe.AGENT_PATH,) + tuple(fidelity.PROCEDURE_PATHS)
    for rel in watched + ("unrelated.md",):
        put(rel, "one\n")
    for rel in watched:
        before = fe.surface_hash_worktree(tmp_path)
        put(rel, f"two {rel}\n")
        assert fe.surface_hash_worktree(tmp_path) != before, rel
    before = fe.surface_hash_worktree(tmp_path)
    put("unrelated.md", "two\n")
    assert fe.surface_hash_worktree(tmp_path) == before


def test_degraded_excluded_from_denominators():
    omit, clean = {"expected": "not-ready"}, {"expected": "pass"}
    score = fe.compute_score(
        [fe.Outcome(omit, "NOT READY"), fe.Outcome(omit, None), fe.Outcome(clean, "READY WITH NOTES")],
        v="a" * 12, c="b" * 12)
    assert fe.format_score_line(score).endswith("caught=1/1 passed=1/1 degraded=1")


def _score(caught, passed):
    return fe.FidelityScore("a" * 12, "b" * 12, caught, 2, passed, 2, 0)


def test_is_worse_either_rate():
    assert fe.is_worse(_score(2, 2), _score(1, 2))
    assert fe.is_worse(_score(2, 2), _score(2, 1))
    assert not fe.is_worse(_score(1, 1), _score(1, 1))
    assert not fe.is_worse(_score(1, 1), _score(2, 2))


def test_score_line_round_trip_and_near_miss():
    score = _score(1, 2)
    line = fe.format_score_line(score)
    assert fe.parse_score_line(f"noise\n{line}\n") == score
    for near in (line.replace("v=" + "a" * 12, "v=" + "a" * 11), line + " extra",
                 line.replace("fidelity-eval", "fidelity-evals")):
        with pytest.raises(fe.EvalUsageError):
            fe.parse_score_line(near)


def test_compare_exit_codes(tmp_path):
    def put(name, text):
        (tmp_path / name).write_text(text + "\n")
        return str(tmp_path / name)

    good = put("good", fe.format_score_line(_score(2, 2)))
    worse = put("worse", fe.format_score_line(_score(1, 2)))
    other = put("other", fe.format_score_line(_score(2, 2)).replace("b" * 12, "c" * 12))
    empty = put("empty", "nothing")
    assert fe.main(["compare", good, good]) == 0
    assert fe.main(["compare", good, worse]) == 1
    assert fe.main(["compare", good, other]) == 2
    assert fe.main(["compare", good, empty]) == 2

    def scored(name, caught, defects, passed, cleans, degraded):
        score = fe.FidelityScore("a" * 12, "b" * 12, caught, defects, passed, cleans, degraded)
        return put(name, fe.format_score_line(score))

    full = scored("full", 6, 6, 6, 6, 0)
    lost = scored("lost", 5, 5, 6, 6, 1)
    assert fe.main(["compare", full, lost]) == 2
    assert fe.main(["compare", scored("miss", 5, 6, 6, 6, 0), scored("timeout", 4, 5, 6, 6, 1)]) == 2
    assert fe.main(["compare", lost, lost]) == 2  # equal counts can hide different lost cases
    assert fe.main(["compare", full, scored("short", 5, 5, 6, 6, 0)]) == 2


class _Llm:
    """Replies with a fixed word and records what the reviewer could see."""

    def __init__(self, omit=None, reply="READY", error=False):
        self.omit, self.reply, self.error = omit, reply, error
        self.calls = 0
        self.seen: dict = {}

    def call_tooled(self, label, model, prompt, **kw):
        self.calls += 1
        if self.error:
            raise HarnessError("llm-boom", "boom")
        cwd = Path(kw["cwd"])
        target = cwd / self.omit if self.omit else None
        self.seen = {
            "cwd": str(cwd),
            "diff": (Path(kw["add_dirs"][0]) / "diff.patch").read_text(),
            "prompt": prompt,
            "context": (Path(kw["add_dirs"][0]) / "context.md").read_text(),
            "file": target.read_text() if target and target.exists() else None,
            "revs": _git(cwd, "rev-list", "--all").split(),
            "remotes": _git(cwd, "remote").strip(),
            "subject": _git(cwd, "log", "-1", "--format=%s").strip(),
        }
        return self.reply


def _replay_setup(tmp_path):
    repo = _empty_repo(tmp_path)
    base = _commit(repo, {"src/a.py": "old\n", "src/keep.py": "old\n"}, "base")
    head = _commit(repo, {"src/a.py": "new\n", "src/added.py": "new\n", "src/keep.py": "new\n"},
                   "head")
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    (corpus_dir / "plan.md").write_text(_plan("src/a.py", "src/added.py"))
    (corpus_dir / "pr-body.md").write_text("body\n")

    def case(cid, omit):
        return {"id": cid, "pr": 1, "base": base, "head": head, "omit": omit,
                "expected": "not-ready" if omit else "pass", "plan": "plan.md",
                "pr_body": "pr-body.md", "source": "s"}

    return repo, corpus_dir, case


def _run(tmp_path, repo, corpus_dir, case, llm):
    return fe.run_case(case, repo=repo, surface_root=ROOT, base_ref=None, corpus_dir=corpus_dir,
                       llm=llm, cache_dir=tmp_path / "cache", token="tok", c="c" * 12)


def test_eval_key_isolated_from_real_verdict_paths(tmp_path):
    repo, corpus_dir, case = _replay_setup(tmp_path)
    clean = case("pr1-clean", None)
    key = fe.eval_key(clean, "abcd1234")
    assert not re.search(r"-[0-9]+\.md$", REAL_VERDICT_PATH(key))
    outcome = _run(tmp_path, repo, corpus_dir, clean, _Llm())
    assert outcome.word == "READY"
    assert not os.path.exists(fidelity.verdict_path(outcome.key))


def test_defect_case_omits_path(tmp_path):
    repo, corpus_dir, case = _replay_setup(tmp_path)
    header = "diff --git a/src/a.py b/src/a.py"
    llm = _Llm("src/a.py", "## FINDINGS\n\n- [BLOCKING] src/a.py is missing\n\nNOT READY")
    outcome = _run(tmp_path, repo, corpus_dir, case("pr1-omit", "src/a.py"), llm)
    assert header not in llm.seen["diff"]
    assert llm.seen["file"] == "old\n"
    assert outcome.word == "NOT READY" and outcome.names_omit
    assert "pr1-omit" not in llm.seen["prompt"] + llm.seen["context"]
    assert outcome.key.startswith("fidelity-eval-") and outcome.key in llm.seen["context"]
    added = _Llm("src/added.py")
    _run(tmp_path, repo, corpus_dir, case("pr1-added", "src/added.py"), added)
    assert "b/src/added.py" not in added.seen["diff"] and added.seen["file"] is None
    clean = _Llm("src/a.py")
    _run(tmp_path, repo, corpus_dir, case("pr1-clean", None), clean)
    assert header in clean.seen["diff"] and clean.seen["file"] == "new\n"


def test_run_case_reviews_in_truncated_clone(tmp_path):
    repo, corpus_dir, case = _replay_setup(tmp_path)
    clean = case("pr1-clean", None)
    later = _commit(repo, {"src/later.py": "later\n"}, "later")
    llm = _Llm()
    _run(tmp_path, repo, corpus_dir, clean, llm)
    assert Path(llm.seen["cwd"]).resolve() != repo.resolve()
    assert later not in llm.seen["revs"]
    assert llm.seen["remotes"] == ""
    assert llm.seen["subject"] == "eval-surface"
    assert not Path(llm.seen["cwd"]).exists()


def test_degraded_run_not_cached(tmp_path):
    repo, corpus_dir, case = _replay_setup(tmp_path)
    one, two = case("pr1-clean", None), case("pr1-omit", "src/a.py")
    corpus = {"version": 1, "cases": [one, two]}
    cache = tmp_path / "cache"

    def run(llm, ids, cached_only=False):
        return fe.run_eval(corpus, repo=repo, surface_root=ROOT, base_ref=None,
                           corpus_dir=corpus_dir, llm_factory=lambda: llm, cache_dir=cache,
                           case_ids=ids, cached_only=cached_only)

    broken = _Llm(error=True)
    assert run(broken, ["pr1-clean"])[0].word is None
    assert [p.name for p in cache.rglob("*.json")] == ["pr1-clean.degraded.json"]
    first = broken.calls
    run(broken, ["pr1-clean"])
    assert broken.calls == 2 * first > 0
    run(_Llm(), ["pr1-clean"])
    never = _Llm(error=True)
    outcomes = run(never, ["pr1-clean", "pr1-omit"], cached_only=True)
    assert [o.word for o in outcomes] == ["READY", None]
    assert never.calls == 0
    assert fe.score_outcomes(outcomes, corpus_dir).degraded == 1


def test_cli_rejects_unknown_flag(monkeypatch):
    # Stubbed so that accepting a bad flag could never start a live run.
    monkeypatch.setattr(fe, "_cmd_run", lambda args: 0)
    for argv in (["run", "--bogus"], ["compare", "one"]):
        with pytest.raises(SystemExit) as exc:
            fe.main(argv)
        assert exc.value.code == 2
