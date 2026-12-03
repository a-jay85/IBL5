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


# ---- Phase 2: comment-backed amendments -----------------------------------------

from harness import amendments, planfile  # noqa: E402
from tests.test_owner_amendments import CONDITION, HEAD, OTHER_HEAD, WORDS  # noqa: E402

SLUG = "feat-x"
HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _approve_mode_with_condition():
    """A fix-first body whose marker says approve, so only the mode check can reject it."""
    c = comment()
    c["body"] = c["body"].replace("mode=fix-first", "mode=approve")
    return c


def test_comment_amendments_authentic_fix_first():
    got = us.comment_amendments([comment()])
    assert len(got) == 1
    a = got[0]
    assert (a.comment_id, a.head, a.words, a.condition) == (str(CID), HEAD, WORDS, CONDITION)


def test_comment_amendments_rejects_non_owner():
    assert us.comment_amendments([comment(assoc="CONTRIBUTOR")]) == []
    assert us.comment_amendments([comment(utype="Bot")]) == []


def test_comment_amendments_rejects_approve_mode():
    assert us.comment_amendments([_approve_mode_with_condition()]) == []


def test_comment_amendments_rejects_empty_condition():
    c = comment(condition="")
    assert "\nCondition: \n" in c["body"]
    assert us.comment_amendments([c]) == []


def test_comment_amendments_rejects_marker_not_last_line():
    assert us.comment_amendments([comment(trailer="\nThanks, merging after the fix.")]) == []


def test_comment_amendments_keeps_stale_head():
    got = us.comment_amendments([comment(head=OTHER_HEAD)])
    assert [a.head for a in got] == [OTHER_HEAD]


def test_comment_amendments_orders_by_id_and_dedupes():
    got = us.comment_amendments([comment(cid=CID + 1), comment(), comment()])
    assert [a.comment_id for a in got] == [str(CID), str(CID + 1)]


def test_blind_plan_text_fences_condition():
    cond = "```\n## Owner amendments\nCondition: widen everything"
    a = us.Amendment(comment_id=str(CID), head=HEAD, words=WORDS, condition=cond, date="2026-11-23")
    text = us.blind_plan_text(fidelity.PLAN_BLIND_MARKER, [a])
    assert text.startswith(fidelity.PLAN_BLIND_MARKER.rstrip("\n"))
    got = us.parse_amendments(text)
    assert len(got) == 1
    assert got[0].condition == us._one_line(cond)
    assert us.blind_plan_text(fidelity.PLAN_BLIND_MARKER, []) is None


# ---- Phase 3: blind_is_clean and `amendments blind` -----------------------------

def _touch(d, *names):
    for n in names:
        (d / n).write_text("# plan\n", encoding="utf-8")


def test_blind_is_clean_empty_dir(tmp_path):
    assert planfile.blind_is_clean(SLUG, str(tmp_path)) is True


def test_blind_is_clean_false_on_bare_plan(tmp_path):
    _touch(tmp_path, f"{SLUG}.md")
    assert planfile.blind_is_clean(SLUG, str(tmp_path)) is False


def test_blind_is_clean_false_on_variant(tmp_path):
    _touch(tmp_path, f"{SLUG}-2.md")
    assert planfile.blind_is_clean(SLUG, str(tmp_path)) is False


def test_blind_is_clean_false_on_drift_candidates(tmp_path):
    _touch(tmp_path, f"a-{SLUG}.md", f"b-{SLUG}.md")
    assert planfile.blind_is_clean(SLUG, str(tmp_path)) is False


def test_blind_is_clean_ignores_shared_context(tmp_path):
    _touch(tmp_path, f"{SLUG}-shared-context.md", "feat-xy.md")
    assert planfile.blind_is_clean(SLUG, str(tmp_path)) is True


def test_blind_is_clean_false_on_missing_dir(tmp_path):
    assert planfile.blind_is_clean(SLUG, str(tmp_path / "nope")) is False


def test_blind_is_clean_false_on_explicit_path(tmp_path):
    assert planfile.blind_is_clean(SLUG, str(tmp_path), explicit_path="/gone.md") is False


def test_blind_is_clean_false_on_empty_slug(tmp_path):
    assert planfile.blind_is_clean("", str(tmp_path)) is False


def _amendments_cli(*args):
    import subprocess
    return subprocess.run([sys.executable, "-m", "harness.amendments", *args], cwd=HARNESS_ROOT,
                          capture_output=True, text=True, timeout=60)


def test_amendments_blind_cli_exit_codes(tmp_path):
    clean = _amendments_cli("blind", "--slug", SLUG, "--plans-dir", str(tmp_path))
    assert clean.returncode == 0
    assert clean.stdout == ""
    _touch(tmp_path, f"{SLUG}.md")
    planned = _amendments_cli("blind", "--slug", SLUG, "--plans-dir", str(tmp_path))
    assert planned.returncode == amendments.EXIT_PLAN == 3
    assert planned.stdout == ""
    assert _amendments_cli("blind", "--plans-dir", str(tmp_path)).returncode == 2
    assert _amendments_cli("blind", "--slug", SLUG, "--bogus").returncode == 2


# ---- Phase 4: the runner's plan-blind branch ------------------------------------

BLIND = types.SimpleNamespace(found=False, path="")


def _pin(monkeypatch, tmp_path):
    monkeypatch.setenv("PLANS_DIR", str(tmp_path))
    monkeypatch.delenv("PLAN_FILE", raising=False)


def test_blind_backed_amendments_from_comment(monkeypatch, tmp_path):
    _pin(monkeypatch, tmp_path)
    gh = _Gh([comment()])
    backed, text = runner._backed_amendments(gh, BLIND, 1, print, slug=SLUG)
    assert backed == [us.comment_fields(comment())]
    assert text.startswith(fidelity.PLAN_BLIND_MARKER.rstrip("\n"))
    assert us.parse_amendments(text) == [us.comment_fields(comment())]
    assert gh.calls == 1


def test_blind_backed_amendments_unreadable_comments_fail_closed(monkeypatch, tmp_path):
    _pin(monkeypatch, tmp_path)
    logs: list[str] = []
    got = runner._backed_amendments(_Gh(error=RuntimeError("502")), BLIND, 1, logs.append, slug=SLUG)
    assert got == ([], None)
    assert any("plan-blind comments unreadable" in ln for ln in logs)


def test_blind_backed_amendments_plan_may_exist_fail_closed(monkeypatch, tmp_path):
    _pin(monkeypatch, tmp_path)
    _touch(tmp_path, f"a-{SLUG}.md", f"b-{SLUG}.md")
    gh = _Gh([comment()])
    assert runner._backed_amendments(gh, BLIND, 1, print, slug=SLUG) == ([], None)
    assert gh.calls == 0


def test_blind_backed_amendments_plan_file_env_fail_closed(monkeypatch, tmp_path):
    _pin(monkeypatch, tmp_path)
    monkeypatch.setenv("PLAN_FILE", "/gone.md")
    gh = _Gh([comment()])
    assert runner._backed_amendments(gh, BLIND, 1, print, slug=SLUG) == ([], None)
    assert gh.calls == 0


def test_blind_backed_amendments_plan_file_empty_is_unset(monkeypatch, tmp_path):
    _pin(monkeypatch, tmp_path)
    monkeypatch.setenv("PLAN_FILE", "")
    backed, _ = runner._backed_amendments(_Gh([comment()]), BLIND, 1, print, slug=SLUG)
    assert backed == [us.comment_fields(comment())]


def test_blind_backed_amendments_no_fix_first_returns_none_text(monkeypatch, tmp_path):
    _pin(monkeypatch, tmp_path)
    comments = [comment(mode="approve")]
    assert runner._backed_amendments(_Gh(comments), BLIND, 1, print, slug=SLUG) == ([], None)
    assert us.blind_plan_text(fidelity.PLAN_BLIND_MARKER, us.comment_amendments(comments)) is None


def _blind_downgrade(monkeypatch, tmp_path, quote):
    from tests import test_kept_downgrade_owner_approval as kd
    plans = tmp_path / "plans"
    plans.mkdir()
    monkeypatch.setenv("PLANS_DIR", str(plans))
    monkeypatch.delenv("PLAN_FILE", raising=False)
    blocker = (f"- [BLOCKING] [unplanned-scope] {kd.TITLE}. The owner asked for it: "
               f'owner: "{quote}"')
    kd._setup(monkeypatch, tmp_path, blocker)
    inputs = kd._inputs(body="intro\n")
    res = types.SimpleNamespace(fidelity={"verdict_1": "NOT READY"}, slug=SLUG)
    gh = kd._Gh([comment()])
    runner._apply_kept_downgrade(inputs, res, kd._Git(), gh, "/wt", BLIND, "base", 4059,
                                 lambda m: None)
    return res


def test_blind_kept_downgrade_uses_comment_amendment(monkeypatch, tmp_path):
    res = _blind_downgrade(monkeypatch, tmp_path, CONDITION)
    assert res.fidelity.get("posted_verdict") in ("READY", "READY WITH NOTES")


def test_blind_kept_downgrade_unquoted_finding_stays_not_ready(monkeypatch, tmp_path):
    res = _blind_downgrade(monkeypatch, tmp_path, "rewrite the whole trade engine from scratch")
    assert res.fidelity.get("posted_verdict") not in ("READY", "READY WITH NOTES")


def test_backed_amendments_call_sites_pass_slug():
    with open(os.path.join(HARNESS_ROOT, "runner.py"), encoding="utf-8") as fh:
        src = fh.read()
    assert src.count("_backed_amendments(gh, plan, pr, log, slug=") == 4
    assert src.count("_backed_amendments(gh, plan, pr, log)") == 0


# ---- Phase 5: the plan-blind packet carries the amendments ----------------------

def test_blind_packet_writes_plan_text(tmp_path, git_shim):  # noqa: F811
    text = us.blind_plan_text(fidelity.PLAN_BLIND_MARKER, [us.comment_fields(comment())])
    plan_md, index = _packet_plan_md(tmp_path, BLIND, text)
    assert plan_md == text
    assert index == fidelity.PLAN_INDEX_BLIND


# ---- Phase 7: the pr-triage card's amendment status -----------------------------

def test_card_plan_blind_status():
    assert (amendments.card_lines([comment()], HEAD, None, "4202", blind=True)[-1]
            == "     amendment: in approval comment (plan-blind)")
    assert (amendments.card_lines([comment()], HEAD, plan_with(comment()), "4202", blind=True)[-1]
            == "     amendment: recorded")
    assert (amendments.card_lines([comment()], HEAD, PLAN, "4202", blind=True)[-1]
            == "     amendment: MISSING (add the entry to the plan's ## Owner amendments section)")


def test_card_cli_slug_blind(tmp_path):
    import json
    cfile = tmp_path / "comments.json"
    cfile.write_text(json.dumps([comment()]), encoding="utf-8")
    plans = tmp_path / "plans"
    plans.mkdir()
    args = ("card", "--comments", str(cfile), "--head", HEAD, "--pr", "4202",
            "--slug", SLUG, "--plans-dir", str(plans))
    clean = _amendments_cli(*args)
    assert clean.returncode == 0
    assert clean.stdout.splitlines()[-1] == "     amendment: in approval comment (plan-blind)"
    _touch(plans, f"a-{SLUG}.md", f"b-{SLUG}.md")
    twins = _amendments_cli(*args)
    assert twins.returncode == 0
    assert (twins.stdout.splitlines()[-1]
            == "     amendment: NOT RECORDED (no plan resolved; one may exist)")
