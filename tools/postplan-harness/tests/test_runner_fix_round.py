"""Fidelity re-review and re-pin helpers the runner keeps after the fix round was removed."""
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner

pytestmark = pytest.mark.usefixtures("stub_ambient_git_show")


FID_DIGEST = "\n## DIGEST\n\n**What changed:** a synthetic replay change\n"


def _fid_doc(word, findings=""):
    return f"## 6d checks\n\nCheck 3: fine.\n\n{word}\n{findings}{FID_DIGEST}"


def test_named_paths_line_suffix_matches_pr_file():
    from harness import fidelity_filefix as ff
    full = "tools/postplan-harness/harness/sql_readonly_scan.py"
    got = ff.named_paths(f"- [BLOCKING] `{full}:1587` drops the row.", [full], line_suffix=True)
    assert got == {full}
    got = ff.named_paths("`sql_readonly_scan.py:12-40` drops it.", [full], line_suffix=True)
    assert got == {full}


def test_named_paths_line_suffix_off_by_default():
    from harness import fidelity_filefix as ff
    full = "tools/postplan-harness/harness/sql_readonly_scan.py"
    assert ff.named_paths(f"`{full}:1587` drops the row.", [full]) == set()


def test_eligible_paths_ignores_line_suffix():
    from harness import fidelity_filefix as ff
    rules = ".claude/rules/ci-gotchas.md"
    assert ff.eligible_paths([f"- [BLOCKING] `{rules}:26` is wrong."], [rules]) == frozenset()


def test_named_paths_line_suffix_near_miss():
    from harness import fidelity_filefix as ff
    files = ["harness/foo.py"]
    for span in ("foo.py:abc", "foo.py:", "12:30"):
        assert ff.named_paths(f"`{span}` is wrong.", files, line_suffix=True) == set(), span


# ---- Condition (16): the pre-push flag after a meta-check fix ----


# ---- The second round's gate, through the real runner loop ----


# ---- fix-round fidelity re-judge (verdict 2 on the post-fix tree) ----

TREE_A = "a" * 40
TREE_B = "b" * 40
FIX_SHA = "c" * 40


class _TreeGit:
    """A git whose head tree is fixed (or scripted) for the re-judge unit tests."""

    def __init__(self, *trees):
        self.trees = list(trees)
        self.calls = 0

    def head_tree(self):
        tree = self.trees[min(self.calls, len(self.trees) - 1)]
        self.calls += 1
        return tree


class _PrGh:
    def pr_body_fresh(self):
        return "body"


def test_repin_without_verdict_2_still_skips_for_stale_base_caller(monkeypatch):
    seen = []
    monkeypatch.setattr(runner.fidelity, "re_review", lambda *a, **k: seen.append(a) or ("READY", TREE_B, "p"))
    res = SimpleNamespace(fidelity={"verdict_1": "READY WITH NOTES", "reviewed_tree": TREE_A}, slug="")
    runner._repin_fidelity_after_same_run(None, _TreeGit(TREE_B), _PrGh(), "out", "wt", None,
                                          "m", "body", 7, FIX_SHA, res, lambda *_: None)
    assert seen == []
    assert "verdict_2" not in res.fidelity


def _rejudge(monkeypatch, fid, *, head=TREE_B, fix_sha=FIX_SHA, returns=("READY", TREE_B, "/tmp/p")):
    seen = []

    def rec(*a, **k):
        seen.append((a, k))
        return returns

    monkeypatch.setattr(runner.fidelity, "re_review", rec)
    res = SimpleNamespace(fidelity=fid, slug="")
    runner._rejudge_fidelity_after_fix_round(None, _TreeGit(head), _PrGh(), "out", "wt", None,
                                             "m", "body", 7, fix_sha, res, lambda *_: None)
    return res, seen


def _fid(verdict="READY WITH NOTES"):
    return {"verdict_1": verdict, "reviewed_tree": TREE_A, "verdict_path": "/tmp/v1"}


def test_re_review_records_packet_tree_when_head_moves(tmp_path, monkeypatch):
    class MovingGit:
        def __init__(self):
            self.calls = 0

        def head_tree(self):
            self.calls += 1
            return TREE_A if self.calls == 1 else TREE_B

        def diff_vs_base(self, base="origin/master"):
            return ""

    class Llm:
        def call_tooled(self, *a, **k):
            return _fid_doc("READY")

    packet_trees = []

    def build_packet(out_dir, master_sha, tree, *a, **k):
        packet_trees.append(tree)
        return str(tmp_path)

    monkeypatch.setattr(runner.fidelity, "build_packet", build_packet)
    monkeypatch.setattr(runner.fidelity, "verdict_path", lambda pr: str(tmp_path / f"v-{pr}.md"))
    verdict, tree, _ = runner.fidelity.re_review(Llm(), MovingGit(), str(tmp_path), str(tmp_path), None,
                                                 "m", "body", 7, FIX_SHA, "/tmp/v1", round_num=1)
    assert verdict == "READY"
    assert packet_trees == [TREE_A]
    assert tree == TREE_A


def test_fix_round_rejudge_sets_verdict_2_on_post_fix_tree(monkeypatch):
    res, seen = _rejudge(monkeypatch, _fid())
    fid = res.fidelity
    assert len(seen) == 1
    assert seen[0][0][8] == FIX_SHA   # remediation_sha positional
    assert fid["verdict_2"] == "READY"
    assert fid["reviewed_tree_2"] == TREE_B
    assert fid["same_run_repin"]["kind"] == "fix-round"
    assert fid["same_run_repin"]["sha"] == FIX_SHA


def test_fix_round_rejudge_never_sets_remediation_sha(monkeypatch):
    res, _ = _rejudge(monkeypatch, _fid())
    assert "remediation_sha" not in res.fidelity


def test_fix_round_rejudge_none_verdict_leaves_verdict_2_unset(monkeypatch):
    res, seen = _rejudge(monkeypatch, _fid(), returns=(None, TREE_B, "/tmp/p"))
    assert len(seen) == 1
    for key in ("verdict_2", "reviewed_tree_2", "same_run_repin"):
        assert key not in res.fidelity


def test_fix_round_rejudge_none_tree_leaves_verdict_2_unset(monkeypatch):
    res, seen = _rejudge(monkeypatch, _fid(), returns=("READY", None, "/tmp/p"))
    assert len(seen) == 1
    for key in ("verdict_2", "reviewed_tree_2", "same_run_repin"):
        assert key not in res.fidelity


def test_fix_round_rejudge_skips_when_head_tree_unchanged(monkeypatch):
    res, seen = _rejudge(monkeypatch, _fid(), head=TREE_A)
    assert seen == []
    assert "verdict_2" not in res.fidelity


def test_fix_round_rejudge_skips_without_fix_sha(monkeypatch):
    res, seen = _rejudge(monkeypatch, _fid(), fix_sha=None)
    assert seen == []
    assert "verdict_2" not in res.fidelity


def test_fix_round_rejudge_skips_not_ready_verdict_1(monkeypatch):
    res, seen = _rejudge(monkeypatch, _fid("NOT READY"))
    assert seen == []
    assert "verdict_2" not in res.fidelity
