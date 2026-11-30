"""Owner amendments on a plan-blind branch: the fix-first approval comment is the record.

A branch with no plan file has nowhere to record an `## Owner amendments` entry, so the
harness reads the owner's authentic fix-first approval comments directly. Every doubt
about whether the branch is really plan-blind returns the old empty result.
"""
from __future__ import annotations

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import fidelity, unplanned_scope as us

import runner
from tests.test_fidelity import TREE, git_shim  # noqa: F401
from tests.test_owner_amendments import CID, PLAN, comment, plan_with


class _Gh:
    def __init__(self, comments=(), error=None):
        self.comments, self.error, self.calls = list(comments), error, 0

    def pr_comments_json(self, pr):
        self.calls += 1
        if self.error:
            raise self.error
        return self.comments


def _packet_plan_md(tmp_path, plan, plan_text):
    out = tmp_path / "out"
    out.mkdir()
    packet = fidelity.build_packet(str(out), "deadbeef", TREE, plan, "diff", "body", 42, False,
                                   worktree=str(tmp_path), plan_text=plan_text)
    with open(os.path.join(packet, "plan.md"), encoding="utf-8") as fh:
        plan_md = fh.read()
    with open(os.path.join(packet, "plan-index.txt"), encoding="utf-8") as fh:
        index = fh.read()
    return plan_md, index


# ---- Phase 1: characterization of today's behavior ------------------------------

def test_planned_backed_amendments_unchanged(tmp_path):
    good = comment()
    text = plan_with(good)
    plan_file = tmp_path / "plan.md"
    plan_file.write_text(text, encoding="utf-8")
    entry = us.comment_fields(good)
    gh = _Gh([good])
    got = runner._backed_amendments(gh, types.SimpleNamespace(found=True, path=str(plan_file)), 1, print)
    assert got[0] == [entry]
    assert got[1] == us.strip_unbacked(text, [entry])
    assert gh.calls == 1


def test_blind_no_slug_makes_no_comment_call():
    gh = _Gh([comment()])
    got = runner._backed_amendments(gh, types.SimpleNamespace(found=False, path=""), 1, print)
    assert got == ([], None)
    assert gh.calls == 0


def test_blind_packet_writes_marker_when_no_plan_text(tmp_path, git_shim):  # noqa: F811
    plan_md, index = _packet_plan_md(tmp_path, types.SimpleNamespace(found=False, path=""), None)
    assert plan_md == fidelity.PLAN_BLIND_MARKER
    assert index == fidelity.PLAN_INDEX_BLIND
