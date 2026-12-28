import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import reviewer_eval as re_
from harness.state import Finding


def _f(path, line):
    return Finding(source="code", agent="a", path=path, line=line, body="x", score=90)


R = re_.ExpectedRange


# ---------------------------------------------------------------------------
# Phase 1: match rule, score math, score line
# ---------------------------------------------------------------------------

def test_match_window_inclusive_boundary():
    rng = R("a.php", 10, 20)
    assert re_.finding_matches("a.php", 5, rng)
    assert re_.finding_matches("a.php", 25, rng)
    assert not re_.finding_matches("a.php", 4, rng)
    assert not re_.finding_matches("a.php", 26, rng)


def test_match_wrong_path_rejected():
    assert not re_.finding_matches("b.php", 15, R("a.php", 10, 20))


def test_match_line_zero_never_matches():
    rng = R("a.php", 1, 3)
    assert not re_.finding_matches("a.php", 0, rng)
    assert not re_.case_hit([_f("a.php", 0)], [rng])
    assert re_.file_only_count([_f("a.php", 0)], [rng]) == 1


def test_match_path_normalization():
    rng = R("a.php", 10, 20)
    for p in ("./a.php", "/a.php", ".//a.php", " a.php "):
        assert re_.finding_matches(p, 12, rng), p


def test_case_hit_multi_range():
    expected = [R("a.php", 10, 20), R("b.php", 100, 110)]
    assert re_.case_hit([_f("b.php", 105)], expected)
    assert not re_.case_hit([_f("b.php", 50), _f("a.php", 40)], expected)


def _out(id_, kind, n_findings=0, hit=None, degraded=()):
    return re_.CaseOutcome(id=id_, kind=kind,
                           findings=tuple(_f("a.php", i + 1) for i in range(n_findings)),
                           degraded_agents=tuple(degraded), hit=hit)


def test_compute_score_counts():
    bug = [_out("b1", "bug", 1, True), _out("b2", "bug", 1, True),
           _out("b3", "bug", 0, False, degraded=("A",))]
    clean = [_out("c1", "clean", 3), _out("c2", "clean", 0)]
    s = re_.compute_score(bug, clean, v="0" * 12, c="1" * 12)
    assert (s.hits, s.scored, s.false_alarms, s.clean_flagged, s.clean_total, s.degraded) \
        == (2, 3, 3, 1, 2, 1)


def test_compute_score_zero_bug_cases_is_usage_error():
    with pytest.raises(re_.EvalUsageError):
        re_.compute_score([], [_out("c1", "clean", 0)], v="0" * 12, c="1" * 12)


def test_score_line_round_trip():
    s = re_.Score(v="abcdef012345", c="543210fedcba", hits=3, scored=7, false_alarms=4,
                  clean_flagged=2, clean_total=6, degraded=1)
    assert re_.parse_score_line(re_.format_score_line(s)) == s
    lit = re_.parse_score_line("reviewer-eval v=0123456789ab c=ba9876543210 recall=5/8 "
                               "false_alarms=3 clean_flagged=2/8 degraded=0")
    assert lit == re_.Score(v="0123456789ab", c="ba9876543210", hits=5, scored=8,
                            false_alarms=3, clean_flagged=2, clean_total=8, degraded=0)


@pytest.mark.parametrize("line", [
    "reviewer-eval v=0123456789a c=ba9876543210 recall=5/8 false_alarms=3 clean_flagged=2/8 degraded=0",
    "reviewer-eval v=0123456789AB c=ba9876543210 recall=5/8 false_alarms=3 clean_flagged=2/8 degraded=0",
    "reviewer-eval v=0123456789ab c=ba9876543210 recall=5/8 false_alarms=3 clean_flagged=2/8 degraded=0 extra",
    "reviewer-eval v=0123456789ab c=ba9876543210 recall=9/8 false_alarms=3 clean_flagged=2/8 degraded=0",
    "reviewer-eval v=0123456789ab c=ba9876543210 recall=0/0 false_alarms=3 clean_flagged=2/8 degraded=0",
])
def test_parse_score_line_rejects_malformed(line):
    with pytest.raises(re_.EvalUsageError):
        re_.parse_score_line(line)


def _s(hits, fa, scored=8, clean_total=8):
    return re_.Score(v="0" * 12, c="1" * 12, hits=hits, scored=scored, false_alarms=fa,
                     clean_flagged=0, clean_total=clean_total, degraded=0)


def test_is_worse_rule():
    assert re_.is_worse(_s(5, 3), _s(4, 3))
    assert re_.is_worse(_s(5, 3), _s(5, 4))
    assert not re_.is_worse(_s(5, 3), _s(5, 3))
    assert not re_.is_worse(_s(5, 3), _s(6, 3))
    with pytest.raises(re_.EvalUsageError):
        re_.is_worse(_s(5, 3), _s(5, 3, scored=9))


# ---------------------------------------------------------------------------
# Phase 2: surface hash and corpus digest
# ---------------------------------------------------------------------------

LLM_PY = ('import os\n\nMODEL_MAP = {\n    "haiku": "claude-haiku-5-5",\n'
          '    "sonnet": "claude-sonnet-5-6",\n}\n\nOTHER = 1\n')


def _surface_tree(root):
    for rel in re_.REVIEW_SURFACE_PATHS:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"content of {rel}\n")
    llm = root / re_.MODEL_MAP_SOURCE
    llm.parent.mkdir(parents=True, exist_ok=True)
    llm.write_text(LLM_PY)
    return root


def test_surface_hash_deterministic(tmp_path):
    root = _surface_tree(tmp_path)
    a = re_.surface_hash_worktree(root)
    b = re_.surface_hash_worktree(root)
    assert a == b
    assert len(a) == 12 and all(ch in "0123456789abcdef" for ch in a)


def test_surface_hash_one_byte_change(tmp_path):
    root = _surface_tree(tmp_path)
    before = re_.surface_hash_worktree(root)
    with open(root / ".claude/agents/pr-slim-reviewer.md", "ab") as fh:
        fh.write(b"x")
    assert re_.surface_hash_worktree(root) != before


def test_surface_hash_model_map_edit_changes(tmp_path):
    root = _surface_tree(tmp_path)
    before = re_.surface_hash_worktree(root)
    llm = root / re_.MODEL_MAP_SOURCE
    llm.write_text(LLM_PY.replace('"claude-sonnet-5-6"', '"claude-opus-5-6"'))
    assert re_.surface_hash_worktree(root) != before


def test_surface_hash_unrelated_llm_edit_no_change(tmp_path):
    root = _surface_tree(tmp_path)
    before = re_.surface_hash_worktree(root)
    llm = root / re_.MODEL_MAP_SOURCE
    llm.write_text(LLM_PY + "# an unrelated comment\n")
    assert re_.surface_hash_worktree(root) == before


def test_surface_hash_missing_model_map_is_error(tmp_path):
    root = _surface_tree(tmp_path)
    (root / re_.MODEL_MAP_SOURCE).write_text("import os\nOTHER = 1\n")
    with pytest.raises(re_.SurfaceError):
        re_.surface_hash_worktree(root)


def test_surface_hash_absent_file_marker(tmp_path):
    root = _surface_tree(tmp_path)
    sec = root / "tools/postplan-harness/harness/slim_review.py"
    present = re_.surface_hash_worktree(root)
    sec.unlink()
    absent = re_.surface_hash_worktree(root)
    assert absent == re_.surface_hash_worktree(root)
    sec.write_bytes(b"")
    empty = re_.surface_hash_worktree(root)
    assert len({present, absent, empty}) == 3


def test_surface_hash_unreadable_file_is_error(tmp_path):
    root = _surface_tree(tmp_path)
    agents = root / ".claude/agents/pr-slim-reviewer.md"
    agents.unlink()
    agents.mkdir()
    with pytest.raises(re_.SurfaceError):
        re_.surface_hash_worktree(root)


def _git(root, *argv, env=None):
    return subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t",
                           *argv], capture_output=True, text=True, check=True, env=env).stdout


def test_surface_hash_ref_matches_worktree(tmp_path):
    root = _surface_tree(tmp_path)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    assert re_.surface_hash_ref(root, "HEAD") == re_.surface_hash_worktree(root)
    with pytest.raises(re_.SurfaceError):
        re_.surface_hash_ref(root, "no-such-ref")


def _corpus():
    return {
        "schema_version": 1, "window_days": 60,
        "cases": [{"id": "b1", "kind": "bug", "status": "confirmed", "pr": 10,
                   "commit": "a" * 40, "fix_pr": 11, "fix_commit": "b" * 40,
                   "expected": [{"path": "a.php", "start": 10, "end": 14}],
                   "description": "off by one"}],
        "clean": [{"id": "c1", "pr": 12, "commit": "c" * 40, "checked_through": "2026-10-01"}],
    }


def test_corpus_digest_scope():
    base = re_.corpus_digest(_corpus())
    c = _corpus()
    c["cases"][0]["description"] = "a different description"
    assert re_.corpus_digest(c) == base
    c = _corpus()
    c["cases"].append({**c["cases"][0], "id": "b2", "status": "unconfirmed"})
    assert re_.corpus_digest(c) == base
    c = _corpus()
    c["cases"][0]["expected"][0]["end"] = 15
    assert re_.corpus_digest(c) != base
    c = _corpus()
    c["clean"][0]["commit"] = "d" * 40
    assert re_.corpus_digest(c) != base


def test_corpus_digest_pinned_without_also_accept():
    assert re_.corpus_digest(_corpus()) == "9e2372cc67c5"


def test_corpus_digest_also_accept():
    base = re_.corpus_digest(_corpus())
    c = _corpus()
    c["cases"][0]["also_accept"] = [{"path": "a.php", "start": 30, "end": 30}]
    first = re_.corpus_digest(c)
    assert first != base
    c["cases"][0]["also_accept"][0]["end"] = 31
    assert re_.corpus_digest(c) != first
    c = _corpus()
    c["cases"].append({**c["cases"][0], "id": "b2", "status": "unconfirmed",
                       "also_accept": [{"path": "a.php", "start": 30, "end": 30}]})
    assert re_.corpus_digest(c) == base


def test_accepted_ranges_and_file_only():
    case = {"expected": [{"path": "a.php", "start": 10, "end": 14}],
            "also_accept": [{"path": "b.php", "start": 40, "end": 40}]}
    assert re_.accepted_ranges(case) == [R("a.php", 10, 14), R("b.php", 40, 40)]
    assert re_.file_only_count([_f("b.php", 0)], re_.accepted_ranges(case)) == 1
    assert not re_.case_hit([_f("b.php", 0)], re_.accepted_ranges(case))
    assert re_.accepted_ranges({"expected": case["expected"]}) == [R("a.php", 10, 14)]


REPO_ROOT =Path(__file__).resolve().parents[3]
TRADE_CASE = "trade-preview-unbounded-cash-years"
TRADE_PATH = "ibl5/classes/Trading/TradeRosterPreviewCashRowBuilder.php"


def _real_corpus():
    return re_.load_corpus(REPO_ROOT / re_.DEFAULT_CORPUS)


def _real_case(cid):
    return next(c for c in _real_corpus()["cases"] if c["id"] == cid)


PINNED_EXPECTED = {
    "depth-chart-log-after-commit": [
        ("ibl5/classes/DepthChartSnapshot/DepthChartSnapshotService.php", 148, 154)],
    "ibl-hist-conf-finals-ranked-below-early-rounds": [
        ("ibl5/classes/Updater/Steps/RefreshIblHistStep.php", 132, 137)],
    "player-articles-like-double-escaped": [
        ("ibl5/modules/Player/articles.php", 11, 12)],
    "ratings-diff-label-ignores-baseline-fallback": [
        ("ibl5/classes/TrainingCampRatingsDiff/TrainingCampRatingsDiffView.php", 90, 90)],
    "saved-dc-sum-is-int": [
        ("ibl5/classes/SavedDepthChart/SavedDepthChartRepository.php", 312, 313)],
    "table-dropdown-unencoded-param": [
        ("ibl5/classes/UI/Components/TableViewDropdown.php", 68, 68)],
    "team-page-missing-pick-team": [
        ("ibl5/classes/Team/TeamPageDataPreparer.php", 370, 371)],
    TRADE_CASE: [(TRADE_PATH, 39, 40)],
    "backlog-file-line-matches-hosts-and-times": [
        ("bin/backlog", 72, 73), ("bin/backlog", 75, 75)],
    "check-plan-read-only-marker-position": [
        ("bin/check-plan", 1535, 1536), ("bin/check-plan", 1548, 1548)],
    "migrations-readme-timestamp-names": [
        ("ibl5/migrations/README.md", 89, 89)],
}


# The seed cases that are still confirmed. The weekly growth job adds cases beside them.
SEED_CONFIRMED_IDS = frozenset({
    'backlog-file-line-matches-hosts-and-times', 'check-plan-read-only-marker-position',
    'depth-chart-log-after-commit', 'ibl-hist-conf-finals-ranked-below-early-rounds',
    'migrations-readme-timestamp-names',
    'player-articles-like-double-escaped',
    'ratings-diff-label-ignores-baseline-fallback', 'saved-dc-sum-is-int',
    'table-dropdown-unencoded-param', 'team-page-missing-pick-team',
    'trade-preview-unbounded-cash-years'})


def test_seed_cases_stay_confirmed():
    confirmed = [c for c in _real_corpus()["cases"] if c["status"] == "confirmed"]
    confirmed_ids = {c["id"] for c in confirmed}
    assert SEED_CONFIRMED_IDS <= confirmed_ids, sorted(SEED_CONFIRMED_IDS - confirmed_ids)
    assert len(confirmed) >= len(SEED_CONFIRMED_IDS)


# Rows a hand check found are not bugs of their PR. They stay in the file as unconfirmed,
# because the growth job skips a pair it already holds and would add a deleted row again.
NOT_BUGS = frozenset({
    'bug-pr3727-simrecapcontextrepository', 'plan-prompt-prints-block',
    'playoff-series-invalid-group-by'})


def test_rows_that_are_not_bugs_stay_unconfirmed():
    assert {cid: _real_case(cid)["status"] for cid in NOT_BUGS} == dict.fromkeys(NOT_BUGS, "unconfirmed")


def test_real_corpus_expected_ranges_pinned():
    assert set(PINNED_EXPECTED) == SEED_CONFIRMED_IDS
    got = {c["id"]: [(e["path"], e["start"], e["end"]) for e in c["expected"]]
           for c in _real_corpus()["cases"]
           if c["status"] == "confirmed" and c["id"] in SEED_CONFIRMED_IDS}
    assert got == PINNED_EXPECTED


def test_real_corpus_trade_line_63_misses_expected_only():
    expected = [R(e["path"], e["start"], e["end"]) for e in _real_case(TRADE_CASE)["expected"]]
    assert not re_.case_hit([_f(TRADE_PATH, 63)], expected)
    assert re_.case_hit([_f(TRADE_PATH, 45)], expected)
    assert not re_.case_hit([_f(TRADE_PATH, 46)], expected)


def test_real_corpus_trade_line_63_hits_via_also_accept():
    ranges = re_.accepted_ranges(_real_case(TRADE_CASE))
    assert re_.case_hit([_f(TRADE_PATH, 63)], ranges)
    for line in (58, 68):
        assert re_.case_hit([_f(TRADE_PATH, line)], ranges), line
    for line in (57, 69):
        assert not re_.case_hit([_f(TRADE_PATH, line)], ranges), line
    other = "ibl5/classes/Trading/TradeRosterPreviewView.php"
    assert not re_.case_hit([_f(other, 63)], ranges)


def test_real_corpus_only_trade_case_has_also_accept():
    cases = _real_corpus()["cases"]
    assert [c["id"] for c in cases if "also_accept" in c] == [TRADE_CASE]
    trade = _real_case(TRADE_CASE)
    assert [(e["path"], e["start"], e["end"]) for e in trade["also_accept"]] == [(TRADE_PATH, 63, 63)]


def test_real_corpus_schema_valid():
    assert re_.validate_schema(_real_corpus()) == []


# ---------------------------------------------------------------------------
# Phase 3: corpus validate
# ---------------------------------------------------------------------------

import json  # noqa: E402

NOW = 1_790_000_000
DAY = 86400


def _commit(repo, msg, ts, files):
    for name, text in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    env = {**os.environ, "GIT_COMMITTER_DATE": f"{ts} +0000", "GIT_AUTHOR_DATE": f"{ts} +0000"}
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t",
                    "-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", msg],
                   check=True, env=env)
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


def _mk_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    path = "ibl5/classes/Foo.php"
    lines = [f"line{n:02d}" for n in range(1, 31)]
    text = lambda ls: "\n".join(ls) + "\n"  # noqa: E731
    base = _commit(repo, "chore: base (#1)", NOW - 100 * DAY, {path: text(lines)})
    for n in range(10, 15):
        lines[n - 1] = f"intro{n}"
    intro = _commit(repo, "feat: add rule (#10)", NOW - 60 * DAY, {path: text(lines)})
    lines = [f"pad{n}" for n in range(1, 6)] + lines   # shifts I's lines down by 5
    shift = _commit(repo, "chore: shift (#12)", NOW - 55 * DAY, {path: text(lines)})
    lines[lines.index("intro12")] = "fixed12"
    fix = _commit(repo, "fix: off by one (#11)", NOW - 50 * DAY, {path: text(lines)})
    lines[lines.index("line25")] = "tweak25"
    fix2 = _commit(repo, "fix: unrelated tweak (#13)", NOW - 45 * DAY, {path: text(lines)})
    return {"root": repo, "base": base, "intro": intro, "shift": shift, "fix": fix, "fix2": fix2}


def _bug(r, **kw):
    c = {"id": "b1", "kind": "bug", "status": "confirmed", "pr": 10, "commit": r["intro"],
         "fix_pr": 11, "fix_commit": r["fix"],
         "expected": [{"path": "ibl5/classes/Foo.php", "start": 10, "end": 14}],
         "description": "off by one"}
    c.update(kw)
    return c


def _vcorpus(cases, clean=()):
    return {"schema_version": 1, "window_days": 30, "cases": list(cases), "clean": list(clean)}


def _clean(cid, pr, commit):
    return {"id": cid, "pr": pr, "commit": commit, "checked_through": "2026-09-01"}


def _vg(r, corpus):
    return re_.validate_git(r["root"], corpus, now=NOW)


def test_validate_schema_rejects_bad_fields(tmp_path):
    r = {"intro": "a" * 40, "fix": "b" * 40}
    assert re_.validate_schema(_vcorpus([_bug(r)])) == []
    variants = [
        _bug(r, commit="a" * 39),
        _bug(r, expected=[{"path": "x.php", "start": 5, "end": 4}]),
        _bug(r, extra="x"),
        _bug(r, description="mail me@example.com"),
        _bug(r, pr=True),
    ]
    for v in variants:
        errs = re_.validate_schema(_vcorpus([v]))
        assert len(errs) == 1, (v, errs)
    errs = re_.validate_schema(_vcorpus([_bug(r), _bug(r)]))
    assert len(errs) == 1 and "duplicate" in errs[0]


FOO_PATH = "ibl5/classes/Foo.php"


def test_validate_schema_also_accept(tmp_path):
    r = {"intro": "a" * 40, "fix": "b" * 40}
    good = [{"path": "x.php", "start": 3, "end": 4}]
    assert re_.validate_schema(_vcorpus([_bug(r, also_accept=good)])) == []
    cases = [
        (_bug(r, also_accept=[]), "also_accept must be a non-empty list"),
        (_bug(r, also_accept=[{"path": "x.php", "start": 5, "end": 4}]), "also_accept[0]"),
        (_bug(r, also_accept=[{"path": "x.php", "start": 5}]), "missing=['end']"),
        (_bug(r, also_accept=good, extra="x"), "unknown=['extra']"),
    ]
    for case, needle in cases:
        errs = re_.validate_schema(_vcorpus([case]))
        assert len(errs) == 1 and needle in errs[0], (needle, errs)


def test_validate_git_confirmed_case_passes(tmp_path):
    r = _mk_repo(tmp_path)
    assert _vg(r, _vcorpus([_bug(r)])) == []


def test_validate_range_outside_added_lines(tmp_path):
    r = _mk_repo(tmp_path)
    c = _bug(r, expected=[{"path": "ibl5/classes/Foo.php", "start": 20, "end": 22}])
    errs = _vg(r, _vcorpus([c]))
    assert any("b1" in e and "outside the lines added" in e for e in errs), errs


def test_validate_also_accept_outside_added_lines(tmp_path):
    r = _mk_repo(tmp_path)
    c = _bug(r, also_accept=[{"path": FOO_PATH, "start": 20, "end": 22}])
    errs = _vg(r, _vcorpus([c]))
    assert len(errs) == 1, errs
    assert "also_accept range" in errs[0] and "outside the lines added" in errs[0]


def test_validate_also_accept_needs_no_blame(tmp_path):
    r = _mk_repo(tmp_path)
    c = _bug(r, expected=[{"path": FOO_PATH, "start": 12, "end": 12}],
             also_accept=[{"path": FOO_PATH, "start": 14, "end": 14}])
    assert _vg(r, _vcorpus([c])) == []


def test_validate_blame_ignores_also_accept(tmp_path):
    r = _mk_repo(tmp_path)
    c = _bug(r, expected=[{"path": FOO_PATH, "start": 14, "end": 14}],
             also_accept=[{"path": FOO_PATH, "start": 12, "end": 12}])
    errs = _vg(r, _vcorpus([c]))
    assert len(errs) == 1 and "does not corroborate" in errs[0], errs


def test_validate_add_only_source_fix_fails_blame(tmp_path):
    """A guard inserted above the defect removes none of it, even if the fix edits a test line."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    test_path = "ibl5/tests/FooTest.php"
    _commit(repo, "chore: base (#1)", NOW - 100 * DAY, {FOO_PATH: "a\nb\n"})
    intro = _commit(repo, "feat: add call (#10)", NOW - 60 * DAY,
                    {FOO_PATH: "a\nuse($x);\nb\n", test_path: "old assert\n"})
    fix = _commit(repo, "fix: guard (#11)", NOW - 50 * DAY,
                  {FOO_PATH: "a\nif (!$x) return;\nuse($x);\nb\n", test_path: "new assert\n"})
    r = {"root": repo, "intro": intro, "fix": fix}
    c = _bug(r, expected=[{"path": FOO_PATH, "start": 2, "end": 2}])
    errs = _vg(r, _vcorpus([c]))
    assert len(errs) == 1 and "does not corroborate" in errs[0], errs


def test_validate_fix_not_touching_range(tmp_path):
    r = _mk_repo(tmp_path)
    c = _bug(r, fix_commit=r["fix2"], fix_pr=13)
    errs = _vg(r, _vcorpus([c]))
    assert any("b1" in e and "does not corroborate" in e for e in errs), errs
    assert len(errs) == 1


def test_validate_fix_must_be_later(tmp_path):
    r = _mk_repo(tmp_path)
    c = _bug(r, commit=r["fix"], pr=11, fix_commit=r["intro"], fix_pr=10)
    errs = _vg(r, _vcorpus([c]))
    assert any("b1" in e and "must be later" in e for e in errs), errs


def test_validate_subject_pr_mismatch(tmp_path):
    # The introducing commit's subject must end (#pr) for the case's own pr number.
    r = _mk_repo(tmp_path)
    errs = _vg(r, _vcorpus([_bug(r, pr=99)]))
    assert any("b1" in e and "subject" in e and "(#99)" in e for e in errs), errs


def test_validate_unconfirmed_skips_git(tmp_path):
    r = _mk_repo(tmp_path)
    u = _bug(r, id="u1", status="unconfirmed", commit="f" * 40, fix_commit="e" * 40)
    assert _vg(r, _vcorpus([_bug(r), u])) == []


def test_validate_zero_confirmed_is_error(tmp_path):
    r = _mk_repo(tmp_path)
    u = _bug(r, id="u1", status="unconfirmed")
    assert "no confirmed bug cases" in _vg(r, _vcorpus([u]))


def test_validate_clean_blamed_by_fix_rejected(tmp_path):
    r = _mk_repo(tmp_path)
    errs = _vg(r, _vcorpus([_bug(r)], [_clean("c1", 10, r["intro"])]))
    assert any("c1" in e and f"blamed by fix {r['fix'][:12]}" in e for e in errs), errs
    assert _vg(r, _vcorpus([_bug(r)], [_clean("c2", 1, r["base"])])) == []


def test_validate_clean_too_young(tmp_path):
    r = _mk_repo(tmp_path)
    young = _commit(r["root"], "chore: late (#14)", NOW - 5 * DAY, {"ibl5/classes/Bar.php": "x\n"})
    errs = _vg(r, _vcorpus([_bug(r)], [_clean("c1", 14, young)]))
    assert any("c1" in e and "too young" in e for e in errs), errs


def test_validate_cli_exit_codes(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(re_, "CATEGORY_FLOOR", {})   # this corpus is PHP-only
    r = _mk_repo(tmp_path)

    def write(name, corpus):
        p = tmp_path / name
        p.write_text(json.dumps(corpus))
        return str(p)

    good = write("good.json", _vcorpus([_bug(r)], [_clean("c1", 1, r["base"])]))
    bad = write("bad.json", _vcorpus([_bug(r, pr=99)]))
    repo = str(r["root"])
    assert re_.main(["validate", "--corpus", good, "--repo", repo]) == 0
    assert "validate ok: 1 confirmed, 0 unconfirmed, 1 clean" in capsys.readouterr().out
    assert re_.main(["validate", "--corpus", bad, "--repo", repo]) == 1
    assert "FAIL b1:" in capsys.readouterr().out
    assert re_.main(["validate", "--corpus", str(tmp_path / "nope.json"), "--repo", repo]) == 2
    assert "error:" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exc:
        re_.main(["validate", "--bogus"])
    assert exc.value.code == 2


def _docs_repo(tmp_path):
    repo = tmp_path / "docs-repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    path = "ibl5/docs/guide.md"
    lines = [f"para {n}" for n in range(1, 21)]
    text = lambda ls: "\n".join(ls) + "\n"  # noqa: E731
    base = _commit(repo, "chore: base (#1)", NOW - 100 * DAY, {path: text(lines)})
    lines[7] = "The tool retries three times."           # line 8: a false claim
    intro = _commit(repo, "docs: describe retries (#30)", NOW - 60 * DAY, {path: text(lines)})
    other = _commit(repo, "chore: unrelated (#32)", NOW - 58 * DAY, {"notes.txt": "x\n"})
    lines[7] = "The tool never retries."
    fix = _commit(repo, "fix: correct the retry claim (#31)", NOW - 50 * DAY,
                  {path: text(lines)})
    return {"root": repo, "base": base, "intro": intro, "other": other, "fix": fix}


def _docs_case(r, **kw):
    c = {"id": "d1", "kind": "bug", "status": "confirmed", "pr": 30, "commit": r["intro"],
         "fix_pr": 31, "fix_commit": r["fix"],
         "expected": [{"path": "ibl5/docs/guide.md", "start": 8, "end": 8}],
         "description": "doc claims retries the code never does"}
    c.update(kw)
    return c


def test_validate_confirms_docs_case(tmp_path):
    r = _docs_repo(tmp_path)
    corpus = _vcorpus([_docs_case(r)])
    assert re_.validate_schema(corpus) == []
    assert _vg(r, corpus) == []
    assert re_.case_category(_docs_case(r)) == "docs"


def test_validate_rejects_doctored_docs_blame(tmp_path):
    r = _docs_repo(tmp_path)
    errs = _vg(r, _vcorpus([_docs_case(r, commit=r["other"], pr=32)]))
    assert errs
    assert any("d1" in e for e in errs)


def test_validate_floor_rejects_short_shell_count(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(re_, "validate_git", lambda *a, **kw: [])
    shell = {"id": "s1", "kind": "bug", "status": "confirmed", "pr": 40, "commit": "a" * 40,
             "fix_pr": 41, "fix_commit": "b" * 40,
             "expected": [{"path": "bin/pr-triage", "start": 3, "end": 4}],
             "description": "skips a guard"}
    p = tmp_path / "corpus.json"
    p.write_text(json.dumps(_vcorpus([shell])))
    repo = str(_mk_repo(tmp_path)["root"])
    assert re_.main(["validate", "--corpus", str(p), "--repo", repo]) == 1
    assert "corpus floor: shell has 1 bug case(s), needs 2" in capsys.readouterr().err


@pytest.mark.parametrize("path,cat", [
    ("docs/x.mdx", "other"), ("binary/x", "other"), ("bin/lib/x.php", "php"),
    (".github/workflows/pr-meta-checks.yml", "shell"), ("README.md", "docs"),
    ("bin/pr-triage", "shell"), ("tools/x/y.sh", "shell"), ("ibl5/classes/Foo.php", "php"),
])
def test_case_category_near_miss_paths(path, cat):
    assert re_.path_category(path) == cat
    assert re_.case_category({"expected": [{"path": path, "start": 1, "end": 1}]}) == cat


# ---------------------------------------------------------------------------
# Phase 4: run helpers (the run tests live in test_reviewer_eval_run.py)
# ---------------------------------------------------------------------------

import io  # noqa: E402

from pathlib import Path  # noqa: E402

from harness.state import HarnessError  # noqa: E402

FOO = "ibl5/classes/Foo.php"


def test_surface_paths_cover_slim_seat(tmp_path):
    assert re_.REVIEW_SURFACE_PATHS == (".claude/agents/pr-slim-reviewer.md",
                                        "tools/postplan-harness/harness/slim_review.py")
    root = _surface_tree(tmp_path)
    before = re_.surface_hash_worktree(root)
    (root / ".claude/agents/pr-slim-reviewer.md").write_text("edited def\n")
    assert re_.surface_hash_worktree(root) != before


# ---------------------------------------------------------------------------
# Phase 5: miner
# ---------------------------------------------------------------------------

from harness import reviewer_eval_mine as mine_  # noqa: E402


def _status(root):
    return subprocess.run(["git", "-C", str(root), "status", "--porcelain"], check=True,
                          capture_output=True, text=True).stdout


def _mine_bugs_out(root, capsys, *extra):
    rc = re_.main(["mine", "bugs", "--repo", str(root), "--since", "2000-01-01", *extra])
    assert rc == 0
    return [json.loads(ln) for ln in capsys.readouterr().out.splitlines() if ln.strip()]


def _simple_repo(tmp_path, *, path=FOO, intro_subject="feat: add rule (#10)", fixed=1, total=100):
    """base -> introducer rewrites every line -> fix rewrites the first `fixed` lines."""
    repo = tmp_path / "simple"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    text = lambda ls: "\n".join(ls) + "\n"  # noqa: E731
    lines = [f"line{n:03d}" for n in range(1, total + 1)]
    _commit(repo, "chore: base (#1)", NOW - 100 * DAY, {path: text(lines)})
    lines = [f"intro{n:03d}" for n in range(1, total + 1)]
    intro = _commit(repo, intro_subject, NOW - 60 * DAY, {path: text(lines)})
    lines = [f"fixed{n:03d}" if n <= fixed else ln for n, ln in enumerate(lines, 1)]
    fix = _commit(repo, "fix: patch (#11)", NOW - 50 * DAY, {path: text(lines)})
    return {"root": repo, "intro": intro, "fix": fix}


def test_mine_bugs_blame_mapping(tmp_path, capsys):
    r = _mk_repo(tmp_path)
    cands = _mine_bugs_out(r["root"], capsys)
    assert len(cands) == 1
    c = cands[0]
    assert c["commit"] == r["intro"] and c["fix_commit"] == r["fix"]
    assert c["expected"] == [{"path": "ibl5/classes/Foo.php", "start": 12, "end": 12}]
    assert c["status"] == "unconfirmed" and c["pr"] == 10 and c["fix_pr"] == 11
    assert c["id"] == "bug-pr10-foo"
    curated = {k: v for k, v in c.items() if not k.startswith("_")}
    curated.update(status="confirmed", description="off by one")
    assert re_.validate_schema(_vcorpus([curated])) == []
    assert re_.validate_git(r["root"], _vcorpus([curated]), now=NOW) == []
    # the underscore hints fail the schema on purpose until a curator strips them
    assert re_.validate_schema(_vcorpus([c])) != []


def test_mine_bugs_keeps_every_file_of_a_multi_file_bug(tmp_path, capsys):
    repo = tmp_path / "multi"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    a, b = "ibl5/classes/Alpha.php", "ibl5/classes/Beta.php"
    text = lambda tag: "\n".join(f"{tag}{n:03d}" for n in range(1, 21)) + "\n"  # noqa: E731
    _commit(repo, "chore: base (#1)", NOW - 100 * DAY, {a: text("a"), b: text("b")})
    intro = _commit(repo, "feat: add rule (#10)", NOW - 60 * DAY,
                    {a: text("ia"), b: text("ib")})
    fixed = lambda tag: text("i" + tag).replace(f"i{tag}003", f"fx{tag}003")  # noqa: E731
    fix = _commit(repo, "fix: patch (#11)", NOW - 50 * DAY, {a: fixed("a"), b: fixed("b")})
    cands = _mine_bugs_out(repo, capsys)
    assert len(cands) == 1
    c = cands[0]
    assert (c["commit"], c["fix_commit"]) == (intro, fix)
    assert c["expected"] == [{"path": a, "start": 3, "end": 3}, {"path": b, "start": 3, "end": 3}]
    assert c["id"] == "bug-pr10-alpha"


def test_mine_bugs_ignores_reindented_lines(tmp_path, capsys):
    repo = tmp_path / "ws"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    path = "ibl5/classes/Calc.php"
    _commit(repo, "chore: base (#1)", NOW - 100 * DAY, {path: "a\n"})
    intro = _commit(repo, "feat: add calc (#10)", NOW - 60 * DAY,
                    {path: "a\nif (x) {\n    sel1\n    sel2\n}\nwrong\n"})
    _commit(repo, "fix: drop wrapper and repair (#11)", NOW - 50 * DAY,
            {path: "a\nsel1\nsel2\nright\n"})
    cands = _mine_bugs_out(repo, capsys)
    assert len(cands) == 1
    assert cands[0]["commit"] == intro
    # Lines 3-4 were only dedented; 2, 5 and 6 really changed.
    assert cands[0]["expected"] == [{"path": path, "start": 2, "end": 2},
                                    {"path": path, "start": 5, "end": 6}]


def test_mine_bugs_skips_chore_introducer(tmp_path, capsys):
    ok = _simple_repo(tmp_path, intro_subject="feat: add rule (#10)")
    assert len(_mine_bugs_out(ok["root"], capsys)) == 1
    assert "chore" in mine_.SKIP_TYPES
    sub = tmp_path / "chore"
    sub.mkdir()
    r = _simple_repo(sub, intro_subject="chore: move (#12)")
    assert _mine_bugs_out(r["root"], capsys) == []


def test_mine_bugs_skips_large_fix(tmp_path, capsys):
    small = _simple_repo(tmp_path, fixed=5)
    assert len(_mine_bugs_out(small["root"], capsys)) == 1
    sub = tmp_path / "big"
    sub.mkdir()
    big = _simple_repo(sub, fixed=81)
    assert mine_.MAX_FIX_LINES == 80
    assert _mine_bugs_out(big["root"], capsys) == []


@pytest.mark.parametrize("path", ["ibl5/classes/FooTest.php", "ibl5/modules/Bar/tests/Helper.php"])
def test_mine_bugs_skips_test_paths(tmp_path, capsys, path):
    ok = _simple_repo(tmp_path)
    assert len(_mine_bugs_out(ok["root"], capsys)) == 1
    sub = tmp_path / "t"
    sub.mkdir()
    r = _simple_repo(sub, path=path)
    assert _mine_bugs_out(r["root"], capsys) == []


def test_mine_clean_excludes_blamed_and_young(tmp_path):
    r = _mk_repo(tmp_path)
    bar = _commit(r["root"], "feat: add bar (#20)", NOW - 40 * DAY, {"ibl5/classes/Bar.php": "x\n"})
    young = _commit(r["root"], "feat: young (#21)", NOW - 5 * DAY, {"ibl5/classes/Baz.php": "x\n"})
    buf = io.StringIO()
    assert mine_.mine_clean(r["root"], ref="HEAD", window_days=30, limit=20, now=NOW, out=buf) == 0
    rows = [json.loads(ln) for ln in buf.getvalue().splitlines()]
    commits = {row["commit"] for row in rows}
    assert bar in commits
    assert r["intro"] not in commits      # blamed by the fix
    assert young not in commits           # inside the window
    assert r["shift"] not in commits      # chore
    row = next(x for x in rows if x["commit"] == bar)
    assert row["id"] == "clean-pr20" and row["pr"] == 20
    assert re_.validate_schema(_vcorpus([_bug(r)], [row])) == []


def test_mine_never_writes_files(tmp_path, capsys):
    r = _mk_repo(tmp_path)
    before = _status(r["root"])
    assert re_.main(["mine", "bugs", "--repo", str(r["root"]), "--since", "2000-01-01"]) == 0
    assert capsys.readouterr().out.strip()
    assert re_.main(["mine", "clean", "--repo", str(r["root"]), "--window-days", "1"]) == 0
    assert capsys.readouterr().out.strip()
    assert _status(r["root"]) == before


# ---------------------------------------------------------------------------
# Phase 6: check_claim
# ---------------------------------------------------------------------------

def _git_run(root, *argv):
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *argv],
                   check=True, capture_output=True)


def _write_baseline(root, hits):
    """A scored baseline with `hits` hits. A zero-hit one still holds one missed case, so it
    reads as recall 0 and not as absent."""
    case_hits = {f"c{n}": True for n in range(hits)} or {"c0": False}
    path = root / re_.BASELINE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(re_.dump_baseline(re_.baseline_doc(None, case_hits)))


def test_check_claim_blocks_or_warns_by_base_baseline(tmp_path):
    root, base = _claim_repo(tmp_path)
    (root / re_.REVIEW_SURFACE_PATHS[0]).write_text("two\n")
    _commit_all(root, "change rubric")
    err = io.StringIO()
    assert re_.check_claim(root, base, "HEAD", lambda: "no lines\n", out=io.StringIO(), err=err) == 1
    assert "WARNING" not in err.getvalue()

    def rev(ref):
        return subprocess.run(["git", "-C", str(root), "rev-parse", ref], capture_output=True,
                              text=True, check=True).stdout.strip()

    head = rev("HEAD")
    # A zero baseline on base's surface: the baseline file sits outside the surface hash.
    _git_run(root, "checkout", "-q", "-b", "zero", base)
    _write_baseline(root, 0)
    _commit_all(root, "zero baseline")
    zero = rev("HEAD")
    err = io.StringIO()
    assert re_.check_claim(root, zero, head, lambda: "no lines\n", out=io.StringIO(), err=err) == 0
    assert "exactly one" in err.getvalue() and "WARNING: not blocking" in err.getvalue()
    # Only the base ref's baseline counts. A head that raises it still warns from a zero base,
    # and a head that lowers it to zero still blocks from a positive base.
    _write_baseline(root, 1)
    (root / re_.REVIEW_SURFACE_PATHS[0]).write_text("three\n")
    _commit_all(root, "positive baseline, rubric edit")
    err = io.StringIO()
    assert re_.check_claim(root, zero, "HEAD", lambda: "no lines\n", out=io.StringIO(), err=err) == 0
    _write_baseline(root, 0)
    _commit_all(root, "zero baseline again")
    assert re_.check_claim(root, base, "HEAD", lambda: "no lines\n", out=io.StringIO(), err=err) == 1


def _claim_repo(tmp_path):
    root = tmp_path / "claim"
    root.mkdir()
    _git_run(root, "init", "-q")
    for rel in re_.REVIEW_SURFACE_PATHS:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("one\n")
    llm = root / re_.MODEL_MAP_SOURCE
    llm.parent.mkdir(parents=True, exist_ok=True)
    llm.write_text("MODEL_MAP = {\n    'a': 'b',\n}\n")
    corpus = root / re_.DEFAULT_CORPUS
    corpus.parent.mkdir(parents=True, exist_ok=True)
    corpus.write_text(json.dumps({
        "schema_version": 1, "window_days": 30,
        "cases": [{"id": "bug-one", "commit": "a" * 40, "status": "confirmed",
                   "expected": [{"path": "a.php", "start": 1, "end": 2}]}],
        "clean": [{"id": "clean-one", "commit": "b" * 40}],
    }))
    _write_baseline(root, 1)
    _git_run(root, "add", "-A")
    _git_run(root, "commit", "-q", "-m", "base")
    base = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    return root, base


def _commit_all(root, msg):
    _git_run(root, "add", "-A")
    _git_run(root, "commit", "-q", "-m", msg)


def test_baseline_hits_reads_committed_json(tmp_path):
    root, _ = _claim_repo(tmp_path)
    doc = re_.baseline_doc(None, {"a": True, "b": True, "c": True, "d": False})
    (root / re_.BASELINE_PATH).write_text(re_.dump_baseline(doc))
    _commit_all(root, "scored baseline")
    assert re_.baseline_hits(root, "HEAD") == 3


def test_check_claim_soft_when_baseline_empty(tmp_path):
    root, _ = _claim_repo(tmp_path)
    (root / re_.BASELINE_PATH).write_text(re_.dump_baseline(re_.baseline_doc(None, {})))
    _commit_all(root, "seed baseline")
    base = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    (root / re_.REVIEW_SURFACE_PATHS[0]).write_text("two\n")
    _commit_all(root, "change rubric")
    err = io.StringIO()
    assert re_.check_claim(root, base, "HEAD", lambda: "no lines\n",
                           out=io.StringIO(), err=err) == 0
    assert "WARNING: not blocking" in err.getvalue()
    assert "baseline recall at " + base + " is absent" in err.getvalue()


def test_no_deleted_baseline_doc_reference():
    text = (REPO_ROOT / "tools/postplan-harness/harness/reviewer_eval.py").read_text()
    assert "ibl5/docs/reviewer-eval.md" not in text


def test_check_claim_unchanged_skips_body_loader(tmp_path):
    root, base = _claim_repo(tmp_path)
    (root / "unrelated.txt").write_text("x\n")
    _commit_all(root, "unrelated")

    def boom():
        raise AssertionError("body_loader must not run when the surface is unchanged")

    out = io.StringIO()
    rc = re_.check_claim(root, base, "HEAD", boom, out=out, err=io.StringIO())
    assert rc == 0
    assert "review surface unchanged" in out.getvalue()


def test_check_claim_regex_never_evals_body(tmp_path, monkeypatch):
    # The body is matched by regex only; passing it through str.format would expand {0}.
    root, base = _claim_repo(tmp_path)
    (root / re_.REVIEW_SURFACE_PATHS[0]).write_text("two\n")
    _commit_all(root, "change rubric")
    monkeypatch.chdir(tmp_path)
    body = "$(touch PWNED) `touch PWNED` {0} {} %s {body.__class__}\n"
    rc = re_.check_claim(root, base, "HEAD", lambda: body, out=io.StringIO(), err=io.StringIO())
    assert rc == 1
    assert not (tmp_path / "PWNED").exists()


def test_check_claim_owed_on_corpus_only_change(tmp_path):
    root, base = _claim_repo(tmp_path)
    corpus = root / re_.DEFAULT_CORPUS
    data = json.loads(corpus.read_text())
    data["clean"].append({"id": "clean-two", "commit": "c" * 40})
    corpus.write_text(json.dumps(data))
    _commit_all(root, "corpus only")
    assert re_.surface_hash_ref(root, base) == re_.surface_hash_ref(root, "HEAD")
    err = io.StringIO()
    rc = re_._check_claim_strict(root, base, "HEAD", lambda: "no claim\n",
                                 out=io.StringIO(), err=err)
    assert rc == 1
    assert "corpus changed" in err.getvalue()


def _owed_repo(tmp_path):
    root, base = _claim_repo(tmp_path)
    corpus = root / re_.DEFAULT_CORPUS
    data = json.loads(corpus.read_text())
    data["clean"].append({"id": "clean-two", "commit": "c" * 40})
    corpus.write_text(json.dumps(data))
    _commit_all(root, "corpus only")
    body = tmp_path / "body.md"
    body.write_text("no claim\n")
    return root, base, body


def test_check_claim_advisory_warns_and_exits_zero(tmp_path, capsys, monkeypatch):
    root, base, body = _owed_repo(tmp_path)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    argv = ["check-claim", "--repo", str(root), "--base", base, "--head", "HEAD",
            "--body-file", str(body)]
    assert re_.main(argv + ["--advisory"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("::warning title=Reviewer eval score owed::")
    assert "corpus changed" in out
    assert "on a checkout of the base" in out
    assert "--corpus" in out
    assert "'Reviewer eval before: <base line>'" in out
    assert "reviewer-eval-skip waiver" in out
    assert "Reviewer eval score owed:" in summary.read_text()


@pytest.mark.parametrize("value", [None, ""])
def test_check_claim_advisory_summary_env_unset_and_empty(tmp_path, capsys, monkeypatch, value):
    root, base, body = _owed_repo(tmp_path)
    if value is None:
        monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    else:
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", value)
    monkeypatch.chdir(tmp_path)
    before = sorted(os.listdir(tmp_path))
    rc = re_.main(["check-claim", "--advisory", "--repo", str(root), "--base", base,
                   "--head", "HEAD", "--body-file", str(body)])
    assert rc == 0
    assert "::warning title=Reviewer eval score owed::" in capsys.readouterr().out
    assert sorted(os.listdir(tmp_path)) == before


def test_check_claim_advisory_internal_error_is_not_score_owed(tmp_path, capsys, monkeypatch):
    # rc 2 (here an unreadable body file) means the check broke; it must not read as a score owed.
    root, base, _body = _owed_repo(tmp_path)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    missing = tmp_path / "no-such-body.md"
    assert re_._check_claim_strict(root, base, "HEAD", re_._file_body_loader(str(missing)),
                                   out=io.StringIO(), err=io.StringIO()) == 2
    rc = re_.main(["check-claim", "--advisory", "--repo", str(root), "--base", base,
                   "--head", "HEAD", "--body-file", str(missing)])
    assert rc == 0
    out = capsys.readouterr().out
    assert out.startswith("::warning title=Reviewer eval check broke::")
    assert "cannot read body file" in out
    assert "exit 2" in out
    assert "score owed" not in out
    assert "Reviewer eval check broke:" in summary.read_text()


def test_check_claim_advisory_quiet_when_nothing_owed(tmp_path, capsys):
    root, base = _claim_repo(tmp_path)
    body = tmp_path / "body.md"
    body.write_text("no claim\n")
    rc = re_.main(["check-claim", "--advisory", "--repo", str(root), "--base", base,
                   "--head", "HEAD", "--body-file", str(body)])
    assert rc == 0
    assert "::warning" not in capsys.readouterr().out


# ---------------------------------------------------------------------------
# An inherited GIT_DIR must not redirect the eval to another repo
# ---------------------------------------------------------------------------

def _one_file_repo(path, content):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return _commit(path, f"chore: {content}", NOW - DAY, {"f.txt": content})


def test_git_calls_ignore_inherited_git_dir(tmp_path, monkeypatch):
    repo, other, dest = tmp_path / "a", tmp_path / "b", tmp_path / "tree"
    sha = _one_file_repo(repo, "mine")
    _one_file_repo(other, "theirs")
    dest.mkdir()
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))

    assert re_._git(repo, "log", "-1", "--format=%H").stdout.decode().strip() == sha
    assert re_._gitt(repo, "log", "-1", "--format=%H").stdout.strip() == sha
    re_.extract_tree(repo, sha, dest)
    assert (dest / "f.txt").read_text() == "mine"


def test_gh_body_loader_drops_inherited_git_dir(tmp_path, monkeypatch):
    # gh runs git to pick the repo, so it must not see the caller's GIT_DIR either.
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s" "${GIT_DIR-unset}"\n')
    gh.chmod(0o755)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    assert re_._gh_body_loader(str(gh), "1", tmp_path)() == "unset"


def test_gh_body_loader_runs_in_the_target_repo(tmp_path, monkeypatch):
    # gh picks the repo from its working directory, so --repo must decide it, not the caller's.
    gh, repo, caller = tmp_path / "gh", tmp_path / "repo", tmp_path / "caller"
    gh.write_text('#!/bin/sh\npwd -P\n')
    gh.chmod(0o755)
    repo.mkdir()
    caller.mkdir()
    monkeypatch.chdir(caller)
    assert re_._gh_body_loader(str(gh), "1", repo)().strip() == str(repo.resolve())
