"""Pre-fire review record: synthetic commit, carry predicate, record IO, dispositions,
first-run retention, and the runner's --mode prefire-review writer."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import fidelity, prefire_review as pr, review_depth
from harness.adapters.gitad import LiveGit
from harness.state import Finding


# --- temp repo helpers -------------------------------------------------------

def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "master")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "a.txt").write_text("one\ntwo\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "update-ref", "refs/remotes/origin/master", "HEAD")
    _git(repo, "checkout", "-qb", "feat-x")
    (repo / "a.txt").write_text("one\ntwo\nthree\n")
    _git(repo, "commit", "-qam", "branch work")
    return repo


def _dirty(repo):
    (repo / "a.txt").write_text("one\ntwo\nthree\nfour\n")
    (repo / "new.txt").write_text("untracked\n")


def _snapshot(repo):
    index = _git(repo, "rev-parse", "--git-path", "index").strip()
    if not os.path.isabs(index):
        index = os.path.join(str(repo), index)
    with open(index, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    return (_git(repo, "rev-parse", "HEAD"), _git(repo, "status", "--porcelain"), digest,
            _git(repo, "for-each-ref"))


def test_synth_diff_id_matches_committed_tree(tmp_path):
    repo = _repo(tmp_path)
    _dirty(repo)
    git = LiveGit(str(repo))
    synth = pr.synth_commit(str(repo))
    synth_id = fidelity.diff_patch_id(git.diff_vs_base(target=synth))
    assert "new.txt" in git.diff_vs_base(target=synth)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "phase 2")
    assert synth_id and synth_id == fidelity.diff_patch_id(git.diff_vs_base())


def test_synth_commit_leaves_worktree_untouched(tmp_path):
    repo = _repo(tmp_path)
    _dirty(repo)
    before = _snapshot(repo)
    pr.synth_commit(str(repo))
    assert _snapshot(repo) == before


def test_diff_vs_base_default_unchanged(tmp_path):
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("one\ntwo\nthree\ndirty\n")
    git = LiveGit(str(repo))
    diff = git.diff_vs_base()
    assert "+dirty" in diff and "+three" in diff
    assert diff == _git(repo, "diff", _git(repo, "merge-base", "origin/master", "HEAD").strip())


# --- carry predicate ---------------------------------------------------------

def _key(**kw):
    base = dict(slug="feat-x", diff_id="pid1", plan_hash="ph1", review_version="rv1",
                depth=review_depth.STANDARD, stacked=False, fix_title=False)
    base.update(kw)
    return pr.CarryKey(**base)


ARM = {"run_id": "prefire-1", "gates": {"A": True}, "findings": [], "scored_findings": [],
       "degraded_agents": []}


def _record(**kw):
    doc = {"schema": pr.SCHEMA_VERSION, "slug": "feat-x", "branch": "feat-x", "diff_id": "pid1",
           "plan_hash": "ph1", "review_version": "rv1", "depth": review_depth.STANDARD,
           "root_cause_checked": False, "review": ARM}
    doc.update(kw)
    return doc


def test_predicate_accepts_exact_match():
    assert pr.carry_predicate(_record(), _key()) == (ARM, "")


def test_predicate_accepts_deep_record_on_standard_run():
    assert pr.carry_predicate(_record(depth=review_depth.DEEP), _key()) == (ARM, "")


def test_predicate_declines_missing_record():
    assert pr.carry_predicate(None, _key()) == (None, "no pre-fire record")


def test_predicate_declines_plan_blind():
    assert pr.carry_predicate(_record(), _key(plan_hash="")) == (None, "plan-blind run")


def test_predicate_declines_other_branch():
    arm, reason = pr.carry_predicate(_record(branch="other", slug="other"), _key())
    assert arm is None and reason.startswith("record for branch")


def test_predicate_declines_stacked():
    assert pr.carry_predicate(_record(), _key(stacked=True)) == (None, "stacked branch")


def test_predicate_declines_diff_mismatch():
    assert pr.carry_predicate(_record(), _key(diff_id="pid2")) == \
        (None, "diff changed since pre-fire review")
    assert pr.carry_predicate(_record(), _key(diff_id="")) == \
        (None, "diff changed since pre-fire review")


def test_predicate_declines_plan_changed():
    assert pr.carry_predicate(_record(), _key(plan_hash="ph2")) == (None, "plan changed")


def test_predicate_declines_review_version():
    assert pr.carry_predicate(_record(), _key(review_version="rv2")) == (None, "review code changed")


def test_predicate_declines_depth_mismatch():
    arm, reason = pr.carry_predicate(_record(), _key(depth=review_depth.DEEP))
    assert arm is None and reason.startswith("review depth")


def test_predicate_declines_no_root_cause():
    arm, reason = pr.carry_predicate(_record(), _key(fix_title=True))
    assert arm is None and "root-cause" in reason
    assert pr.carry_predicate(_record(root_cause_checked=True), _key(fix_title=True)) == (ARM, "")


def test_predicate_declines_no_arm():
    assert pr.carry_predicate(_record(review=None), _key()) == (None, "no review arm")


# --- record IO ---------------------------------------------------------------

def test_load_rejects_malformed(tmp_path):
    state = str(tmp_path)
    path = pr.record_path(state, "feat-x")
    with open(path, "w") as fh:
        fh.write("{not json")
    doc, reason = pr.load(state, "feat-x")
    assert doc is None and reason.startswith("unreadable record")
    with open(path, "w") as fh:
        json.dump([1, 2], fh)
    assert pr.load(state, "feat-x") == (None, "record schema mismatch")
    with open(path, "w") as fh:
        json.dump({"schema": 0}, fh)
    assert pr.load(state, "feat-x") == (None, "record schema mismatch")
    pr.save(state, "feat-x", _record())
    assert pr.load(state, "feat-x") == (_record(), "")
    pr.consume(state, "feat-x")
    assert pr.load(state, "feat-x") == (None, "no pre-fire record")


def _disp_file(tmp_path, data):
    p = tmp_path / "disp.json"
    p.write_text(json.dumps(data))
    return str(p)


def test_dispositions_rejects_near_miss(tmp_path):
    good = {"path": "a.php", "line": 3, "action": "declined", "reason": "out of scope"}
    assert pr.parse_dispositions(_disp_file(tmp_path, [good])) == [good]
    for bad in ({"dispositions": [good]}, [dict(good, line="12")], [dict(good, action="skip")],
                [dict(good, action="Declined")], ["a.php:3 declined"]):
        with pytest.raises(ValueError):
            pr.parse_dispositions(_disp_file(tmp_path, bad))


# --- retain_prior ------------------------------------------------------------

def _f(path, line, score=90):
    return Finding(source="code-review", agent="A", path=path, line=line, body=f"bug {path}:{line}",
                   score=score, label="important")


def _scored(f):
    return {"source": f.source, "agent": f.agent, "path": f.path, "line": f.line,
            "score": f.score, "label": f.label, "body_head": f.body[:160]}


def _prior(findings, per_file):
    return {"per_file": per_file,
            "review": {"run_id": "prefire-1", "gates": {"A": True},
                       "findings": [dataclasses.asdict(f) for f in findings],
                       "scored_findings": [_scored(f) for f in findings], "degraded_agents": []}}


def test_retain_prior_keeps_declined_and_unmarked():
    declined, unmarked, refound = _f("a.php", 1), _f("b.php", 2), _f("c.php", 3)
    prior = _prior([declined, unmarked, refound], {"a.php": "1", "b.php": "2", "c.php": "3"})
    disp = [{"path": "a.php", "line": 1, "action": "declined", "reason": "not a bug"}]
    out_f, out_s = pr.retain_prior(prior, {"a.php": "1x", "b.php": "2x", "c.php": "3"},
                                   [_f("c.php", 3)], [_scored(refound)], disp)
    keys = [(f.path, f.line) for f in out_f]
    assert sorted(keys) == [("a.php", 1), ("b.php", 2), ("c.php", 3)]
    assert len(keys) == len(set(keys))
    assert {s["path"] for s in out_s} == {"a.php", "b.php", "c.php"}


def test_retain_prior_keeps_fixed_when_file_unchanged():
    fixed = _f("a.php", 1)
    prior = _prior([fixed], {"a.php": "1"})
    disp = [{"path": "a.php", "line": 1, "action": "fixed", "reason": "guarded"}]
    out_f, _ = pr.retain_prior(prior, {"a.php": "1"}, [], [], disp)
    assert [(f.path, f.line) for f in out_f] == [("a.php", 1)]
    out_f, out_s = pr.retain_prior(prior, {"a.php": "changed"}, [], [], disp)
    assert out_f == [] and out_s == []
    # an unmarked finding on a changed file still survives
    out_f, _ = pr.retain_prior(prior, {"a.php": "changed"}, [], [], [])
    assert [(f.path, f.line) for f in out_f] == [("a.php", 1)]


def test_retain_prior_drops_refound_finding_on_shifted_line():
    def at(line, body="unchecked index"):
        return dataclasses.replace(_f("a.php", line), body=body)

    # the second prior keeps a.php in the carried set, so the dropped row could leak back
    old, other, new = at(10), at(30, "other bug"), at(14)
    prior = _prior([old, other], {"a.php": "1"})
    out_f, out_s = pr.retain_prior(prior, {"a.php": "changed"}, [new], [_scored(new)], [])
    assert [f.line for f in out_f] == [14, 30]
    assert [s["line"] for s in out_s] == [14, 30]
    # a different body is a different finding
    out_f, _ = pr.retain_prior(prior, {"a.php": "changed"}, [at(14, "new bug")], [], [])
    assert [f.line for f in out_f] == [14, 10, 30]
    # one re-find absorbs only one of two identical-body instances
    twins = _prior([at(10), at(20)], {"a.php": "1"})
    out_f, _ = pr.retain_prior(twins, {"a.php": "changed"}, [new], [], [])
    assert [f.line for f in out_f] == [14, 20]
    # an unchanged file cannot shift lines, so the same body elsewhere is a second instance
    out_f, _ = pr.retain_prior(prior, {"a.php": "1"}, [new], [], [])
    assert [f.line for f in out_f] == [14, 10, 30]


def test_retain_prior_keeps_distinct_findings_sharing_a_line():
    review = _f("x.php", 10)
    security = dataclasses.replace(review, source="security-audit", body="sql injection")
    prior = _prior([review, security], {"x.php": "1"})
    out_f, out_s = pr.retain_prior(prior, {"x.php": "1"}, [], [], [])
    assert out_f == [review, security] and len(out_s) == 2
    # a current finding from the other source does not hide the prior one
    out_f, _ = pr.retain_prior(_prior([review], {"x.php": "1"}), {"x.php": "1"}, [security], [], [])
    assert out_f == [security, review]
    # mixed dispositions on one line keep it, in either order
    disp = [{"path": "x.php", "line": 10, "action": a} for a in ("declined", "fixed")]
    for ordered in (disp, disp[::-1]):
        out_f, _ = pr.retain_prior(prior, {"x.php": "changed"}, [], [], ordered)
        assert out_f == [review, security]
    # one re-find absorbs only one of two same-source priors, preferring the exact body
    second = dataclasses.replace(review, body="second bug")
    out_f, _ = pr.retain_prior(_prior([review, second], {"x.php": "1"}), {"x.php": "1"},
                               [second], [], [])
    assert out_f == [second, review]


def test_retain_prior_keeps_declined_beside_different_same_line_finding():
    old = _f("x.php", 10)
    new = dataclasses.replace(old, body="different bug")
    prior = _prior([old], {"x.php": "1"})
    disp = [{"path": "x.php", "line": 10, "action": "declined", "reason": "not a bug"}]
    out_f, out_s = pr.retain_prior(prior, {"x.php": "1"}, [new], [_scored(new)], disp)
    assert out_f == [new, old]
    assert out_s == [_scored(new), _scored(old)]
    # an unmarked prior is still replaced by a reworded re-find on its line
    out_f, out_s = pr.retain_prior(prior, {"x.php": "1"}, [new], [_scored(new)], [])
    assert out_f == [new] and out_s == [_scored(new)]


def test_retain_prior_scored_rows_follow_kept_findings_only():
    # a dropped `fixed` prior's row stays gone while another prior on its file is kept
    fixed, open_ = _f("a.php", 1), _f("a.php", 5)
    disp = [{"path": "a.php", "line": 1, "action": "fixed", "reason": "guarded"}]
    out_f, out_s = pr.retain_prior(_prior([fixed, open_], {"a.php": "1"}), {"a.php": "changed"},
                                   [], [], disp)
    assert out_f == [open_] and out_s == [_scored(open_)]
    # a same-line re-find with a new score leaves one row for that line, the current one
    refound = _f("a.php", 1, score=95)
    out_f, out_s = pr.retain_prior(_prior([fixed, open_], {"a.php": "1"}), {"a.php": "1"},
                                   [refound], [_scored(refound)], [])
    assert out_f == [refound, open_]
    assert out_s == [_scored(refound), _scored(open_)]


# --- runner --mode prefire-review ----------------------------------------------

import argparse  # noqa: E402

import runner  # noqa: E402
from harness.adapters.gitad import ReviewBase  # noqa: E402
from harness.review import VERIFIER_PURPOSES  # noqa: E402
from harness.state import HarnessError, UsageLedger  # noqa: E402


class _PrefireLlm:
    """Canned review output by purpose; None raises llm-invalid-output. Counts every call."""

    def __init__(self, canned):
        self.canned = canned
        self.calls: list[str] = []
        self.ledger = UsageLedger()

    def call(self, purpose, model, prompt, validate, max_retries=1, normalizer=None):
        self.calls.append(purpose)
        data = self.canned.get(purpose, [])
        if data is None:
            raise HarnessError("llm-invalid-output", purpose)
        if normalizer is not None:
            data = normalizer(data)
        validate(data)
        return data

    def call_tooled(self, purpose, model, prompt, *, cwd, **kw):
        self.calls.append(purpose)
        return self.canned[purpose]


def _wt(tmp_path, branch="feat-x"):
    """A linked worktree (never the main checkout) with a dirty PHP edit vs origin/master."""
    repo = tmp_path / "main"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "master")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "x.php").write_text("<?php\necho 1;\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "update-ref", "refs/remotes/origin/master", "HEAD")
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", branch, str(wt))
    (wt / "x.php").write_text("<?php\necho 1;\necho $_GET['a'];\n")
    return repo, wt


def _canned(n_findings):
    found = [{"path": "x.php", "line": 3, "body": "unescaped output", "severity": "important"}]
    found = found[:n_findings]
    verdicts = json.dumps([{"n": i, "verdict": "real", "reason": "ok"}
                           for i in range(1, len(found) + 1)])
    return {"review-agent-a": found, "security-audit": [],
            **{p: verdicts for p in VERIFIER_PURPOSES}}


def _args(wt, **kw):
    base = dict(worktree=str(wt), plan=None, dispositions=None)
    base.update(kw)
    return argparse.Namespace(**base)


def _prefire(tmp_path, wt, llm, **kw):
    return runner._run_prefire_review(_args(wt, **kw), llm=llm, state_dir=str(tmp_path / "state"),
                                      out_dir=str(tmp_path / "out"))


def test_prefire_mode_exit_codes(tmp_path):
    _main, wt = _wt(tmp_path)
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(1))) == 1
    doc, _ = pr.load(str(tmp_path / "state"), "feat-x")
    assert doc["depth"] == review_depth.DEEP
    assert [(f["path"], f["line"]) for f in doc["review"]["findings"]] == [("x.php", 3)]
    assert doc["run_count"] == 1 and doc["branch"] == doc["slug"] == "feat-x"
    pr.consume(str(tmp_path / "state"), "feat-x")
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(0))) == 0
    doc, _ = pr.load(str(tmp_path / "state"), "feat-x")
    assert doc["review"]["findings"] == []


@pytest.mark.parametrize("branch,expected", [("x-fix-y", True), ("feature-x", False),
                                             ("prefix-table", False)])
def test_prefire_mode_root_cause_flag(tmp_path, branch, expected):
    _main, wt = _wt(tmp_path, branch)
    _prefire(tmp_path, wt, _PrefireLlm(_canned(0)))
    doc, _ = pr.load(str(tmp_path / "state"), branch)
    assert doc["root_cause_checked"] is expected


def test_prefire_mode_degraded_writes_no_record(tmp_path, capsys):
    _main, wt = _wt(tmp_path)
    canned = _canned(0)
    canned["review-agent-a"] = None
    assert _prefire(tmp_path, wt, _PrefireLlm(canned)) == 3
    assert "review-agent-a" in capsys.readouterr().err
    assert pr.load(str(tmp_path / "state"), "feat-x") == (None, "no pre-fire record")


@pytest.mark.parametrize("target", ["_harness_versions", "_review_phase_for"])
def test_prefire_mode_crash_exits_3_not_findings(tmp_path, monkeypatch, capsys, target):
    _main, wt = _wt(tmp_path)

    def _crash(*a, **k):
        raise KeyError("kaboom")

    monkeypatch.setattr(runner, target, _crash)
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(0))) == 3
    assert "prefire-review: crashed (KeyError" in capsys.readouterr().err
    assert pr.load(str(tmp_path / "state"), "feat-x") == (None, "no pre-fire record")


def test_prefire_mode_skips_stacked(tmp_path, monkeypatch, capsys):
    _main, wt = _wt(tmp_path)
    monkeypatch.setattr(runner.LiveGit, "review_base",
                        lambda self: ReviewBase("deadbeef", "parent-branch"))
    llm = _PrefireLlm(_canned(1))
    assert _prefire(tmp_path, wt, llm) == 0
    assert "stacked branch: pre-fire review skipped" in capsys.readouterr().out
    assert llm.calls == []
    assert pr.load(str(tmp_path / "state"), "feat-x") == (None, "no pre-fire record")


def test_prefire_run_cap_refuses_third_run(tmp_path, capsys):
    _main, wt = _wt(tmp_path)
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(0))) == 0
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(0))) == 0
    doc, _ = pr.load(str(tmp_path / "state"), "feat-x")
    assert doc["run_count"] == 2
    llm = _PrefireLlm(_canned(1))
    assert _prefire(tmp_path, wt, llm) == 0
    assert "cap reached" in capsys.readouterr().out
    assert llm.calls == []


def test_prefire_changed_diff_without_dispositions_keeps_findings_and_cap(tmp_path, capsys):
    _main, wt = _wt(tmp_path)
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(1))) == 1
    (wt / "x.php").write_text("<?php\necho 1;\necho 2;\n")
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(0))) == 1
    doc, _ = pr.load(str(tmp_path / "state"), "feat-x")
    assert doc["run_count"] == 2
    assert [(f["path"], f["line"]) for f in doc["review"]["findings"]] == [("x.php", 3)]
    capsys.readouterr()
    llm = _PrefireLlm(_canned(0))
    assert _prefire(tmp_path, wt, llm) == 1  # capped, same diff: the open findings reprint
    out = capsys.readouterr().out
    assert "cap reached" in out and "x.php:3 " in out
    assert llm.calls == []
    (wt / "x.php").write_text("<?php\necho 1;\necho 3;\n")
    llm = _PrefireLlm(_canned(0))
    assert _prefire(tmp_path, wt, llm) == 3  # capped, unreviewed diff: never reads as clean
    assert "cap reached" in capsys.readouterr().out
    assert llm.calls == []
    assert pr.load(str(tmp_path / "state"), "feat-x")[0] == doc


def test_prefire_changed_plan_starts_new_cycle(tmp_path):
    _main, wt = _wt(tmp_path)
    plan = tmp_path / "plan.md"
    plan.write_text("# plan one\n")
    for _ in range(2):
        assert _prefire(tmp_path, wt, _PrefireLlm(_canned(1)), plan=str(plan)) == 1
    plan.write_text("# plan two\n")
    llm = _PrefireLlm(_canned(0))
    assert _prefire(tmp_path, wt, llm, plan=str(plan)) == 1
    assert llm.calls
    doc, _ = pr.load(str(tmp_path / "state"), "feat-x")
    assert doc["run_count"] == 1
    assert [(f["path"], f["line"]) for f in doc["review"]["findings"]] == [("x.php", 3)]


def test_prefire_dispositions_rerun_keeps_cycle_on_changed_diff(tmp_path, capsys):
    _main, wt = _wt(tmp_path)
    disp = tmp_path / "disp.json"
    disp.write_text("[]")
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(1))) == 1
    (wt / "x.php").write_text("<?php\necho 1;\necho 2;\n")
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(0)), dispositions=str(disp)) == 1
    doc, _ = pr.load(str(tmp_path / "state"), "feat-x")
    assert doc["run_count"] == 2 and len(doc["review"]["findings"]) == 1
    (wt / "x.php").write_text("<?php\necho 1;\necho 3;\n")
    llm = _PrefireLlm(_canned(1))
    assert _prefire(tmp_path, wt, llm, dispositions=str(disp)) == 3
    assert "cap reached" in capsys.readouterr().out
    assert llm.calls == []


def test_same_cycle_requires_same_plan():
    record = {"plan_hash": "p1", "diff_id": "d1"}
    assert pr.same_cycle(record, "p1")
    assert not pr.same_cycle(record, "p2")


def test_prefire_mode_rejects_bad_args(tmp_path):
    main, wt = _wt(tmp_path)
    llm = _PrefireLlm(_canned(1))
    assert _prefire(tmp_path, wt, llm, worktree=None) == 2
    assert _prefire(tmp_path, main, llm) == 2
    bad = tmp_path / "disp.json"
    bad.write_text(json.dumps({"dispositions": []}))
    assert _prefire(tmp_path, wt, llm, dispositions=str(bad)) == 2
    assert llm.calls == []


def test_prefire_mode_posts_nothing(tmp_path, monkeypatch):
    _main, wt = _wt(tmp_path)

    def _boom(*a, **k):
        raise AssertionError("prefire-review built a live gh adapter")

    monkeypatch.setattr(runner, "LiveGh", _boom)
    assert _prefire(tmp_path, wt, _PrefireLlm(_canned(1))) == 1
    actions = (tmp_path / "out" / "actions.jsonl").read_text().splitlines()
    assert any(json.loads(a)["action"] == "pr_review_findings" for a in actions)
