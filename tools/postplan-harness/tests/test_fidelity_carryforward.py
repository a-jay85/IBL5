"""Phase 5.5 carry-forward predicate and supporting helpers.

Tests are ordered by verification-matrix row. The _sticky() helper builds fixtures
through the real compose_sticky + terminal_line so the parser and writer cannot drift
apart — a future edit to either side that breaks the contract fails these tests instead
of silently disabling carry-forward.
"""
import hashlib
import os
import shutil
import stat
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import fidelity, reviewcache
from harness.adapters import ghad
from harness.adapters.ghad import RecordingGh
from harness.armable import evaluate, select_fidelity_verdict
import runner

TREE = "a" * 40
DIFF_ID = "e" * 40
PLAN_HASH = "b" * 64

# A real one-file unified diff — used for patch-id computations
DIFF = """\
diff --git a/tools/postplan-harness/harness/fidelity.py b/tools/postplan-harness/harness/fidelity.py
index aaaaaaa..bbbbbbb 100644
--- a/tools/postplan-harness/harness/fidelity.py
+++ b/tools/postplan-harness/harness/fidelity.py
@@ -1,3 +1,4 @@
 # harness fidelity
+# carry-forward
 import re
 import subprocess
"""

DIFF_EDITED = """\
diff --git a/tools/postplan-harness/harness/fidelity.py b/tools/postplan-harness/harness/fidelity.py
index aaaaaaa..bbbbbbb 100644
--- a/tools/postplan-harness/harness/fidelity.py
+++ b/tools/postplan-harness/harness/fidelity.py
@@ -1,3 +1,4 @@
 # harness fidelity
+# carry-forward edited
 import re
 import subprocess
"""


def _sticky(verdict="READY", diff_id=DIFF_ID, plan_hash=PLAN_HASH, tree=TREE, own_id="",
            **fid_extra):
    """Build a sticky body through the real composer, so the parser and the writer
    can never drift apart in this test file."""
    fid = {"verdict_1": verdict, "reviewed_tree": tree, "error_kind": None, **fid_extra}
    return fidelity.compose_sticky(
        "rebased", "ci", fid, None, ["a", "b", "c", "d", "e"], "findings",
        fidelity.terminal_line(verdict, None, None, None, None, 0),
        diff_id=diff_id, plan_hash=plan_hash, own_id=own_id)


# --- row 1: full match --------------------------------------------------------

def test_full_match_carries_the_prior_ready_verdict():
    assert fidelity.carry_forward_predicate(_sticky(), DIFF_ID, PLAN_HASH) == ("READY", "")


# --- row 2: READY WITH NOTES substring trap -----------------------------------

def test_ready_with_notes_carries_despite_not_ready_substring():
    # terminal_line now emits a bare READY WITH NOTES, so the trap lives only in stickies
    # posted before that change. Rebuild one with the legacy terminal line.
    legacy = ("READY WITH NOTES — notes left for the merging reviewer; "
              "the compiled harness remediates only NOT READY")
    body = _sticky(verdict="READY WITH NOTES").replace(
        "\nREADY WITH NOTES\n" + fidelity.STICKY_MARKER,
        "\n" + legacy + "\n" + fidelity.STICKY_MARKER)
    assert "NOT READY" in body  # proves the substring trap is live
    assert fidelity.carry_forward_predicate(body, DIFF_ID, PLAN_HASH) == ("READY WITH NOTES", "")


# --- row 3: diff mismatch -----------------------------------------------------

def test_diff_mismatch_declines():
    assert fidelity.carry_forward_predicate(_sticky(), "c" * 40, PLAN_HASH) == (None, "diff-changed")


# --- row 4: plan changed ------------------------------------------------------

def test_plan_changed_declines():
    assert fidelity.carry_forward_predicate(_sticky(), DIFF_ID, "d" * 64) == (None, "plan-changed")


# --- row 5: missing plan hash line --------------------------------------------

def test_missing_plan_hash_line_declines():
    body = _sticky(plan_hash="")  # composer emits no **Plan hash:** line
    assert fidelity.carry_forward_predicate(body, DIFF_ID, PLAN_HASH) == (None, "no-prior-plan-hash")


# --- row 6: malformed reviewed diff -------------------------------------------

def test_malformed_reviewed_diff_declines():
    # no **Reviewed diff:** line (only the 40-hex **Reviewed tree:** is present)
    body_no_diff = _sticky(diff_id="")
    assert fidelity.carry_forward_predicate(body_no_diff, DIFF_ID, PLAN_HASH) == (None, "no-prior-diff-id")

    # 39-hex (too short)
    body_short = _sticky().replace(f"**Reviewed diff:** {DIFF_ID}",
                                   f"**Reviewed diff:** {'e' * 39}")
    assert fidelity.carry_forward_predicate(body_short, DIFF_ID, PLAN_HASH) == (None, "no-prior-diff-id")

    # 40-hex with trailing prose
    body_prose = _sticky().replace(f"**Reviewed diff:** {DIFF_ID}",
                                   f"**Reviewed diff:** {DIFF_ID} (rebased)")
    assert fidelity.carry_forward_predicate(body_prose, DIFF_ID, PLAN_HASH) == (None, "no-prior-diff-id")


# --- row 7: NOT READY prior ---------------------------------------------------

def test_not_ready_prior_never_carries():
    body = _sticky(verdict="NOT READY")
    assert fidelity.carry_forward_predicate(body, DIFF_ID, PLAN_HASH) == (None, "prior-verdict-not-terminal")


# --- row 8: remediated verdict ------------------------------------------------

def test_re_review_terminal_line_declines():
    terminal = fidelity.terminal_line("NOT READY", None, "abc123", "READY", "b" * 40, 1)
    fid = {"verdict_1": "NOT READY", "reviewed_tree": TREE, "error_kind": None}
    body = fidelity.compose_sticky(
        "rebased", "ci", fid, None, ["a", "b", "c", "d", "e"], "findings",
        terminal, diff_id=DIFF_ID, plan_hash=PLAN_HASH)
    assert fidelity.carry_forward_predicate(body, DIFF_ID, PLAN_HASH) == (None, "prior-verdict-not-terminal")


# --- row 9: empty / None sticky, plan-blind, blank diff id --------------------

def test_empty_and_none_sticky_decline():
    assert fidelity.carry_forward_predicate(None, DIFF_ID, PLAN_HASH) == (None, "no-prior-sticky")
    assert fidelity.carry_forward_predicate("", DIFF_ID, PLAN_HASH) == (None, "no-prior-sticky")


def test_plan_blind_hash_declines():
    assert fidelity.carry_forward_predicate(_sticky(), DIFF_ID, "") == (None, "no-plan-hash")


def test_blank_diff_id_declines():
    assert fidelity.carry_forward_predicate(_sticky(), "", PLAN_HASH) == (None, "no-diff-id")


# --- rows 31-33: diff_patch_id ------------------------------------------------

_DIFF_TEMPLATE = """\
diff --git a/foo.py b/foo.py
{index_line}
--- a/foo.py
+++ b/foo.py
@@ {hunk} @@
 A
-B
+C
 D
"""


def test_patch_id_ignores_rebase_offsets():
    diff_a = _DIFF_TEMPLATE.format(
        index_line="index aaaaaaa..bbbbbbb 100644",
        hunk="-1,3 +1,3")
    diff_b = _DIFF_TEMPLATE.format(
        index_line="index ccccccc..ddddddd 100644",
        hunk="-40,3 +40,3")
    id_a = fidelity.diff_patch_id(diff_a)
    id_b = fidelity.diff_patch_id(diff_b)
    assert id_a == id_b
    assert len(id_a) == 40
    import re as _re
    assert _re.fullmatch(r"[0-9a-f]{40}", id_a)


def test_patch_id_whitespace_edit_changes_id():
    diff_no_space = _DIFF_TEMPLATE.format(
        index_line="index aaaaaaa..bbbbbbb 100644",
        hunk="-1,3 +1,3").replace("+C", "+C")
    diff_with_space = _DIFF_TEMPLATE.format(
        index_line="index aaaaaaa..bbbbbbb 100644",
        hunk="-1,3 +1,3").replace("+C\n", "+C \n")
    assert fidelity.diff_patch_id(diff_no_space) != fidelity.diff_patch_id(diff_with_space)


def test_patch_id_blank_for_empty_diff():
    assert fidelity.diff_patch_id("") == ""
    assert fidelity.diff_patch_id("\n") == ""
    assert fidelity.diff_patch_id("not a diff\n") == ""


# --- rows 12-15: adapter tests -----------------------------------------------

def test_sticky_marker_constants_agree():
    assert ghad.PR_STICKY_MARKER == fidelity.STICKY_MARKER


def test_recording_gh_sticky_body_none_without_fixture(tmp_path):
    from harness.adapters.ghad import RecordingGh
    gh = RecordingGh(str(tmp_path))
    assert gh.pr_sticky_body(99) is None
    gh2 = RecordingGh(str(tmp_path), {"prior_sticky_body": "x"})
    assert gh2.pr_sticky_body(99) == "x"


def test_live_sticky_body_fail_closed(tmp_path):
    from harness.adapters.ghad import LiveGh, PR_STICKY_MARKER
    MARKED = f"hello {PR_STICKY_MARKER} world"

    class PatchedLiveGh(LiveGh):
        def __init__(self, response):
            super().__init__(str(tmp_path), ".", "HEAD")
            self._response = response

        def _gh(self, *args, **kw):
            from harness.state import HarnessError
            if isinstance(self._response, Exception):
                raise self._response
            return self._response

    from harness.state import HarnessError

    # HarnessError → None
    assert PatchedLiveGh(HarnessError("gh", "fail")).pr_sticky_body(1) is None
    # non-JSON → None
    assert PatchedLiveGh("not json").pr_sticky_body(1) is None
    # empty comments → None
    assert PatchedLiveGh('{"comments": []}').pr_sticky_body(1) is None
    # null comments → None
    assert PatchedLiveGh('{"comments": null}').pr_sticky_body(1) is None
    # unrelated comment → None
    assert PatchedLiveGh('{"comments": [{"body": "unrelated"}]}').pr_sticky_body(1) is None
    # two marked comments → None (ambiguous)
    two = f'{{"comments": [{{"body": "{MARKED}"}}, {{"body": "{MARKED}"}}]}}'
    assert PatchedLiveGh(two).pr_sticky_body(1) is None
    # exactly one marked comment → returns body
    one = f'{{"comments": [{{"body": "{MARKED}"}}]}}'
    assert PatchedLiveGh(one).pr_sticky_body(1) == MARKED


# --- Phase 5: integration tests -----------------------------------------------


@pytest.fixture(autouse=True)
def _cleanup_verdict_99():
    """Real-review tests (pr=99) write the verdict file; remove it afterwards."""
    yield
    try:
        os.unlink(fidelity.verdict_path(99))
    except FileNotFoundError:
        pass


@pytest.fixture
def git_shim(tmp_path, monkeypatch):
    """Shims git for _run_fidelity tests. Passes `git patch-id` through to the real binary."""
    real_git = shutil.which("git")
    shim_bin = tmp_path / "shimbin"
    shim_bin.mkdir()
    shim = shim_bin / "git"
    shim.write_text(f"""\
#!/usr/bin/env bash
if [ "$1" = "show" ]; then
  echo "PROCEDURE BODY"
  exit 0
fi
if [ "$1" = "patch-id" ]; then
  exec /usr/bin/env -u PATH_SHIM REAL_GIT="$REAL_GIT" "{real_git}" "$@"
fi
exit 0
""")
    shim.chmod(shim.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("PATH", str(shim_bin) + ":" + os.environ.get("PATH", ""))
    monkeypatch.setenv("REAL_GIT", real_git or "git")
    yield str(shim_bin)


def _git(head_trees=None, own_diff=None):
    """Minimal ReplayGit-like object for _run_fidelity.

    `own_diff` (a str, or a callable that may raise) adds `own_change_diff`; without it the
    fake defines only `diff_vs_base`, like the many older fakes.
    """
    trees = (head_trees or [TREE, TREE])[:]

    class _G:
        def head_tree(self):
            return trees[0] if trees else TREE

        def diff_vs_base(self):
            return DIFF

        def fetch_base(self):
            return "deadbeef" * 5

        def rebase_onto(self, sha):
            if trees:
                trees.pop(0)
            return "dead" * 10

        def push(self, branch):
            pass

    if own_diff is not None:
        _G.own_change_diff = lambda self, base="origin/master": (
            own_diff() if callable(own_diff) else own_diff)
    return _G()


def _drive_cf(tmp_path, prior_sticky, plan_body=b"# plan\n", canned=None, diff=DIFF,
              tree=TREE, git_shim_fixture=None, verdict_text="6d checks\n\nREADY\n",
              cache_rec=None, cache_version="", conflict_only=False, purposes_out=None,
              body_hash="", own_diff=None):
    """Run _run_fidelity in live mode against RecordingGh.

    verdict_text=None leaves the verdict file absent.
    """
    tmp_path = tmp_path if hasattr(tmp_path, "mkdir") else tmp_path
    import pathlib
    pathlib.Path(tmp_path).mkdir(parents=True, exist_ok=True)
    tmp_path = pathlib.Path(tmp_path)

    def _tmp_verdict_path(pr_number):
        return str(tmp_path / f"verdict-{pr_number}.md")

    vfile = pathlib.Path(_tmp_verdict_path(99))
    if verdict_text is not None:
        vfile.write_text(verdict_text)
    plan_file = tmp_path / "plan.md"
    plan_file.write_bytes(plan_body)
    plan_obj = types.SimpleNamespace(found=True, path=str(plan_file), auto_merge_false=False)
    gh = RecordingGh(str(tmp_path), {"prior_sticky_body": prior_sticky})
    logs = []

    from harness.state import UsageLedger
    from harness.adapters.llm import FixtureLlm
    llm = FixtureLlm(UsageLedger(), canned or {})

    spawn_count = [0]
    orig_review = runner.fidelity.review
    orig_verdict_path = runner.fidelity.verdict_path

    def counting_review(*a, **kw):
        spawn_count[0] += 1
        return orig_review(*a, **kw)

    from harness.state import TerminalState
    res = runner.RunResult(terminal=TerminalState.FAILED)
    try:
        runner.fidelity.review = counting_review
        runner.fidelity.verdict_path = _tmp_verdict_path
        runner._run_fidelity(
            llm, str(tmp_path), str(tmp_path), _git(head_trees=[tree, tree], own_diff=own_diff),
            gh, plan_obj, diff, "body", 99, "dead" * 10, tree, True, logs.append, res,
            cache_rec=cache_rec, cache_version=cache_version, conflict_only=conflict_only,
            body_hash=body_hash)
    finally:
        runner.fidelity.review = orig_review
        runner.fidelity.verdict_path = orig_verdict_path
    if purposes_out is not None:
        purposes_out.extend(c.purpose for c in llm.ledger.calls)
    return res, spawn_count[0], logs


VERSION = "v" * 64          # the fidelity-arm version a run passes as cache_version
REVIEW_VERSION = "r" * 64   # the review-arm version; the fidelity arm never reads it
PRIOR_RUN = "live-prior"


def _record(diff_id, plan_hash, version=VERSION, verdict="READY", remediated=False,
            key_diff_id=None, run_id=PRIOR_RUN, files=None, body_hash="", own_id=None):
    """A review-cache record carrying a clean fidelity arm, built through the real builder.

    `diff_id` / `plan_hash` go on the fidelity arm; `key_diff_id` (default `diff_id`) is the
    record key's diff id, which differs from the arm only in tests that probe the key.
    """
    key = reviewcache.make_key(diff_id=key_diff_id or diff_id, plan_hash=plan_hash,
                               review_version=REVIEW_VERSION, fidelity_version=version,
                               pr_title="chore: t",
                               file_list=files or ["a.py"])
    arm = {"run_id": run_id, "verdict": verdict, "diff_id": diff_id,
           "plan_hash": plan_hash, "remediated": remediated}
    if body_hash:
        arm["body_hash"] = body_hash
    if own_id is not None:
        arm["own_id"] = own_id
    return reviewcache.build_record(slug="s", pr_number=99, run_id=run_id, key=key,
                                    per_file_ids={"a.py": "1" * 40}, fidelity=arm)


def _cache(plan_body=b"# plan\n", diff=DIFF, version=VERSION, **over):
    """_drive_cf kwargs for a record that matches `diff` and `plan_body`."""
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    rec = _record(fidelity.diff_patch_id(diff), plan_hash, version=version, **over)
    return {"cache_rec": rec, "cache_version": version}


@pytest.mark.usefixtures("git_shim")
def test_matching_sticky_spawns_no_reviewer(tmp_path):
    plan_body = b"# plan\n"
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    assert diff_id, "git shim must pass patch-id through to real git"
    sticky = _sticky(verdict="READY", diff_id=diff_id, plan_hash=plan_hash)
    res, spawns, _ = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body, **_cache(plan_body))
    assert spawns == 0
    assert res.fidelity.get("carried_forward") is True
    assert res.fidelity["verdict_1"] == "READY"
    assert res.fidelity["verdict_2"] is None
    assert res.fidelity["plan_hash"] == plan_hash


@pytest.mark.usefixtures("git_shim")
def test_rebased_tree_same_diff_spawns_no_reviewer(tmp_path):
    """A clean rebase onto a new master changes the tree but not the patch-id."""
    plan_body = b"# plan\n"
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    # Build sticky with pre-rebase tree "c"*40
    sticky = _sticky(verdict="READY", diff_id=diff_id, plan_hash=plan_hash, tree="c" * 40)
    res, spawns, _ = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                                tree=TREE, diff=DIFF, **_cache(plan_body))
    assert spawns == 0
    assert res.fidelity["reviewed_tree"] == TREE


@pytest.mark.usefixtures("git_shim")
def test_diff_change_spawns_the_reviewer(tmp_path):
    plan_body = b"# plan\n"
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    sticky = _sticky(verdict="READY", diff_id=diff_id, plan_hash=plan_hash)
    # Drive with a different diff
    res, spawns, _ = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                                diff=DIFF_EDITED,
                                canned={"plan-fidelity-review": "6d checks\n\nREADY\n"})
    assert spawns == 1
    assert not res.fidelity.get("carried_forward")


@pytest.mark.usefixtures("git_shim")
def test_plan_edit_spawns_the_reviewer(tmp_path):
    plan_body_original = b"# plan\n"
    plan_hash_original = hashlib.sha256(plan_body_original).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    sticky = _sticky(verdict="READY", diff_id=diff_id, plan_hash=plan_hash_original)
    # Same diff but edited plan
    res, spawns, _ = _drive_cf(tmp_path, prior_sticky=sticky,
                                plan_body=b"# plan edited\n",
                                canned={"plan-fidelity-review": "6d checks\n\nREADY\n"})
    assert spawns == 1


@pytest.mark.usefixtures("git_shim")
def test_not_ready_prior_spawns_the_reviewer(tmp_path):
    plan_body = b"# plan\n"
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    sticky = _sticky(verdict="NOT READY", diff_id=diff_id, plan_hash=plan_hash)
    res, spawns, _ = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                                canned={"plan-fidelity-review": "6d checks\n\nREADY\n"})
    assert spawns == 1


@pytest.mark.usefixtures("git_shim")
def test_carried_forward_log_line(tmp_path):
    plan_body = b"# plan\n"
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    sticky = _sticky(verdict="READY", diff_id=diff_id, plan_hash=plan_hash)

    _, _, logs_match = _drive_cf(tmp_path / "m", prior_sticky=sticky, plan_body=plan_body, **_cache(plan_body))
    assert any(f"carried forward (patch-id {diff_id[:12]})" in ln for ln in logs_match)

    _, _, logs_miss = _drive_cf(tmp_path / "n", prior_sticky=sticky, plan_body=plan_body,
                                 diff=DIFF_EDITED,
                                 canned={"plan-fidelity-review": "6d checks\n\nREADY\n"})
    assert any("carry-forward declined: diff-changed" in ln for ln in logs_miss)
    assert not any("carried forward" in ln for ln in logs_miss)
    assert not any("carry-forward declined" in ln for ln in logs_match)


@pytest.mark.usefixtures("git_shim")
def test_rewritten_body_not_graded_declines_fidelity_reuse(tmp_path):
    plan_body = b"# plan\n"
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    sticky = _sticky(verdict="READY", diff_id=diff_id, plan_hash=plan_hash)
    canned = {"plan-fidelity-review": "6d checks\n\nREADY\n"}

    # Phase 2 rewrote the body; the cached arm never graded that prose -> full review.
    _, spawns, logs = _drive_cf(tmp_path / "new", prior_sticky=sticky, plan_body=plan_body,
                                body_hash="b" * 64, canned=canned, **_cache(plan_body))
    assert spawns == 1
    assert any("carry-forward declined: body-changed" in ln for ln in logs)

    # The arm graded this exact prose -> reused.
    _, spawns, _ = _drive_cf(tmp_path / "same", prior_sticky=sticky, plan_body=plan_body,
                             body_hash="b" * 64, **_cache(plan_body, body_hash="b" * 64))
    assert spawns == 0


@pytest.mark.usefixtures("git_shim")
def test_sticky_round_trip_carries_on_the_second_run(tmp_path):
    """Writer and reader must agree: compose_sticky → carry_forward_predicate."""
    plan_body = b"# plan\n"
    canned = {"plan-fidelity-review": "6d checks\n\nREADY\n"}
    res1, spawns1, _ = _drive_cf(tmp_path / "r1", prior_sticky=None, plan_body=plan_body,
                                  canned=canned)
    assert spawns1 == 1

    fid = res1.fidelity
    # Build sticky exactly as runner.py does
    sticky2 = fidelity.compose_sticky(
        "rebased", "ci", fid, None, ["a", "b", "c", "d", "e"], "findings",
        fidelity.terminal_line(fid.get("verdict_1"), fid.get("error_kind"),
                               fid.get("remediation_sha"), fid.get("verdict_2"),
                               fid.get("reviewed_tree_2"), fid.get("rounds_completed", 0)),
        diff_id=fid.get("diff_id", ""), plan_hash=fid.get("plan_hash", ""))

    res2, spawns2, _ = _drive_cf(tmp_path / "r2", prior_sticky=sticky2,
                                  plan_body=plan_body, tree="c" * 40, diff=DIFF, **_cache(plan_body))
    assert spawns2 == 0


def _cond12(res, tree):
    from test_armable import inputs
    d = evaluate(inputs(fidelity_verdict=res.fidelity["verdict_1"],
                        fidelity_verdict_2=res.fidelity["verdict_2"],
                        fidelity_tree_2=res.fidelity["reviewed_tree_2"],
                        current_tree=tree))
    return ([(c.number, c.name, c.reason) for c in d.holds if c.number == 12],
            select_fidelity_verdict(res.fidelity["verdict_1"], res.fidelity["verdict_2"],
                                    res.fidelity["reviewed_tree_2"], tree))


@pytest.mark.usefixtures("git_shim")
def test_condition_12_identical_with_and_without_carry_forward(tmp_path):
    plan_body = b"# plan\n"
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    sticky = _sticky(verdict="READY", diff_id=diff_id, plan_hash=plan_hash)

    res_cf, spawns_cf, _ = _drive_cf(tmp_path / "cf", prior_sticky=sticky,
                                      plan_body=plan_body, **_cache(plan_body))
    assert spawns_cf == 0

    canned = {"plan-fidelity-review": "6d checks\n\nREADY\n"}
    res_full, spawns_full, _ = _drive_cf(tmp_path / "full", prior_sticky=None,
                                          plan_body=plan_body, canned=canned)
    assert spawns_full == 1

    assert _cond12(res_cf, TREE) == _cond12(res_full, TREE)
    assert _cond12(res_cf, TREE) == ([], ("READY", "verdict-1"))


@pytest.mark.usefixtures("git_shim")
def test_condition_12_identical_for_ready_with_notes(tmp_path):
    plan_body = b"# plan\n"
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    sticky = _sticky(verdict="READY WITH NOTES", diff_id=diff_id, plan_hash=plan_hash)

    res_cf, spawns_cf, _ = _drive_cf(tmp_path / "cf", prior_sticky=sticky,
                                      plan_body=plan_body, **_cache(plan_body, verdict="READY WITH NOTES"))
    assert spawns_cf == 0

    canned = {"plan-fidelity-review": "6d checks\n\nREADY WITH NOTES\n"}
    res_full, spawns_full, _ = _drive_cf(tmp_path / "full", prior_sticky=None,
                                          plan_body=plan_body, canned=canned)
    assert spawns_full == 1

    assert _cond12(res_cf, TREE) == _cond12(res_full, TREE)
    assert _cond12(res_cf, TREE)[1][0] == "READY WITH NOTES"


# The verdict-file decline arm never changes the sticky shape: findings_excerpt,
# digest_lines and compose_sticky output stay pinned by test_fidelity_sticky.py.
def _matching_sticky(plan_body):
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    return _sticky(verdict="READY", diff_id=diff_id, plan_hash=plan_hash)


@pytest.mark.usefixtures("git_shim")
def test_missing_verdict_file_declines_carry_forward(tmp_path):
    plan_body = b"# plan\n"
    sticky = _matching_sticky(plan_body)
    canned = {"plan-fidelity-review": "6d checks\n\nREADY\n"}
    res, spawns, logs = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                                   canned=canned, verdict_text=None, **_cache(plan_body))
    assert spawns == 1
    assert res.fidelity.get("carried_forward") is None
    assert any("carry-forward declined: verdict-file-missing" in ln for ln in logs)
    assert res.fidelity["verdict_1"] == "READY"
    assert res.fidelity["verdict_path"] == str(tmp_path / "verdict-99.md")
    excerpt = fidelity.findings_excerpt(res.fidelity["verdict_path"], True)
    assert "6d checks" in excerpt
    digest = fidelity.digest_lines(None, "dead" * 10, res.fidelity["verdict_path"],
                                   str(tmp_path), True)
    assert not any("no Phase 6 verdict file" in ln for ln in digest)


@pytest.mark.usefixtures("git_shim")
def test_whitespace_verdict_file_declines_carry_forward(tmp_path):
    plan_body = b"# plan\n"
    sticky = _matching_sticky(plan_body)
    canned = {"plan-fidelity-review": "6d checks\n\nREADY\n"}
    res, spawns, logs = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                                   canned=canned, verdict_text="   \n\n\t\n", **_cache(plan_body))
    assert spawns == 1
    assert res.fidelity.get("carried_forward") is None
    assert any("carry-forward declined: verdict-file-missing" in ln for ln in logs)


@pytest.mark.usefixtures("git_shim")
def test_usable_verdict_file_still_carries_forward(tmp_path):
    plan_body = b"# plan\n"
    sticky = _matching_sticky(plan_body)
    res, spawns, logs = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body, **_cache(plan_body))
    assert spawns == 0
    assert res.fidelity["carried_forward"] is True
    assert res.fidelity["verdict_path"] == str(tmp_path / "verdict-99.md")
    assert any("carried forward (patch-id" in ln for ln in logs)


@pytest.mark.usefixtures("git_shim")
def test_diff_change_with_missing_verdict_file_keeps_original_reason(tmp_path):
    plan_body = b"# plan\n"
    sticky = _matching_sticky(plan_body)
    canned = {"plan-fidelity-review": "6d checks\n\nREADY\n"}
    res, spawns, logs = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                                   diff=DIFF_EDITED, canned=canned, verdict_text=None)
    assert spawns == 1
    assert any("carry-forward declined: diff-changed" in ln for ln in logs)
    assert not any("verdict-file-missing" in ln for ln in logs)


@pytest.mark.parametrize("case", ["missing", "directory", "empty", "whitespace",
                                  "reviewed_tree_only", "digest_first"])
def test_verdict_file_usable_false_for_degraded_files(tmp_path, case):
    p = tmp_path / "verdict.md"
    if case == "directory":
        p.mkdir()
    elif case == "empty":
        p.write_text("")
    elif case == "whitespace":
        p.write_text("  \n\t\n")
    elif case == "reviewed_tree_only":
        p.write_text("REVIEWED_TREE=" + "a" * 40 + "\n")
    elif case == "digest_first":
        p.write_text(fidelity.DIGEST_CUT + "\n**Plan:** x\n")
    assert fidelity.verdict_file_usable(str(p)) is False


def test_verdict_file_usable_true_for_real_findings(tmp_path):
    p = tmp_path / "verdict.md"
    p.write_text("6d checks\n\nREADY\n" + fidelity.DIGEST_CUT + "\n**Plan:** x\n")
    assert fidelity.verdict_file_usable(str(p)) is True


# --- Phase 6a: the cache-record version arm ------------------------------------

CANNED_READY = {"plan-fidelity-review": "6d checks\n\nREADY\n"}


def _cf_setup():
    plan_body = b"# plan\n"
    plan_hash = hashlib.sha256(plan_body).hexdigest()
    diff_id = fidelity.diff_patch_id(DIFF)
    sticky = _sticky(verdict="READY", diff_id=diff_id, plan_hash=plan_hash)
    return plan_body, plan_hash, diff_id, sticky


@pytest.mark.usefixtures("git_shim")
def test_cf_declines_without_record(tmp_path):
    plan_body, _, _, sticky = _cf_setup()
    purposes = []
    res, spawns, logs = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                                  canned=CANNED_READY, cache_rec=None, cache_version=VERSION,
                                  purposes_out=purposes)
    assert spawns == 1
    assert "plan-fidelity-review" in purposes
    assert not res.fidelity.get("carried_forward")
    assert "fidelity" not in res.reused_from
    assert any("carry-forward declined: no-cache-record" in ln for ln in logs)


@pytest.mark.usefixtures("git_shim")
def test_cf_declines_on_version_change(tmp_path):
    plan_body, plan_hash, diff_id, sticky = _cf_setup()
    purposes = []
    res, spawns, logs = _drive_cf(
        tmp_path, prior_sticky=sticky, plan_body=plan_body, canned=CANNED_READY,
        cache_rec=_record(diff_id, plan_hash, version="w" * 64), cache_version=VERSION,
        purposes_out=purposes)
    assert spawns == 1
    assert "plan-fidelity-review" in purposes
    assert "fidelity" not in res.reused_from
    assert any("carry-forward declined: version-changed" in ln for ln in logs)


@pytest.mark.usefixtures("git_shim")
def test_cf_declines_on_empty_version(tmp_path):
    plan_body, plan_hash, diff_id, sticky = _cf_setup()
    purposes = []
    res, spawns, logs = _drive_cf(
        tmp_path, prior_sticky=sticky, plan_body=plan_body, canned=CANNED_READY,
        cache_rec=_record(diff_id, plan_hash, version=""), cache_version="",
        purposes_out=purposes)
    assert spawns == 1
    assert "plan-fidelity-review" in purposes
    assert not res.fidelity.get("carried_forward")
    assert not any("carried forward" in ln for ln in logs)
    assert any("carry-forward declined:" in ln for ln in logs)


@pytest.mark.usefixtures("git_shim")
def test_cf_accepts_with_matching_record_and_sets_reused_from(tmp_path):
    plan_body, plan_hash, diff_id, sticky = _cf_setup()
    purposes = []
    res, spawns, _ = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                               purposes_out=purposes, **_cache(plan_body))
    assert spawns == 0
    assert "plan-fidelity-review" not in purposes
    assert res.fidelity["carried_forward"] is True
    assert res.reused_from["fidelity"] == "live-prior"
    body = fidelity.compose_sticky(
        "rebased", "ci", res.fidelity, None, ["a", "b", "c", "d", "e"], "findings",
        fidelity.terminal_line(res.fidelity["verdict_1"], None, None, None, None, 0),
        diff_id=diff_id, plan_hash=plan_hash, reused_from=res.reused_from)
    m = fidelity.STICKY_REUSED_FROM_RE.search(body)
    assert m is not None
    assert m.group(1) == "live-prior"
    assert "fidelity" in m.group(2).split(", ")


@pytest.mark.usefixtures("git_shim")
@pytest.mark.parametrize("over", [{"verdict": "NOT READY"}, {"remediated": True}],
                         ids=["verdict-not-ready", "remediated"])
def test_cf_declines_when_record_verdict_not_ready_or_remediated(tmp_path, over):
    plan_body, _, _, sticky = _cf_setup()
    purposes = []
    res, spawns, logs = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                                  canned=CANNED_READY, purposes_out=purposes,
                                  **_cache(plan_body, **over))
    assert spawns == 1
    assert "plan-fidelity-review" in purposes
    assert "fidelity" not in res.reused_from
    assert any("carry-forward declined: cache-arm-unusable" in ln for ln in logs)


def test_version_hash_unchanged_when_master_sha_moves(monkeypatch):
    text = ["procedure body\n"]

    def _find(worktree, master_sha, paths, label):
        return text[0] + paths[0]  # same text for any master_sha; differs only by `text`

    monkeypatch.setattr(fidelity, "_find_procedure", _find)
    # Docs read the same text at any master_sha; without this stub both arms return "".
    monkeypatch.setattr(fidelity, "_git_show", lambda wt, ref: "doc " + ref.split(":", 1)[1])
    a = runner._harness_versions("/wt", "a" * 40, runner.HARNESS_ROOT)
    b = runner._harness_versions("/wt", "b" * 40, runner.HARNESS_ROOT)
    assert all(a) and a == b
    text[0] = "procedure bodY\n"
    c = runner._harness_versions("/wt", "a" * 40, runner.HARNESS_ROOT)
    assert all(c)
    assert c[1] != a[1]   # the procedure feeds the fidelity arm
    assert c[0] == a[0]   # and never the review arm


# --- old and new remediated footers carry forward identically -----------------

V1_FIXTURE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, os.pardir,
    "bin", "fixtures", "review-shared", "post-plan-sticky-pr3267-v1.json")


def test_carry_forward_equivalent_for_old_and_new_re_review_footer():
    import json
    import re
    with open(V1_FIXTURE) as fh:
        old = json.load(fh)["comments"][-1]["body"]
    old_footer = [ln for ln in old.splitlines() if ln.startswith("READY (re-review)")][0]
    new_footer = ("READY WITH NOTES (re-review) \u2014 findings remediated in 009d537a1b2c; "
                  "the re-review on tree t left non-blocking notes open")
    new = old.replace(old_footer, new_footer)
    assert new != old
    diff_id = re.search(r"^\*\*Reviewed diff:\*\* (\S+)$", old, re.M).group(1)
    plan_hash = re.search(r"^\*\*Plan hash:\*\* (\S+)$", old, re.M).group(1)
    got_old = fidelity.carry_forward_predicate(old, diff_id, plan_hash)
    got_new = fidelity.carry_forward_predicate(new, diff_id, plan_hash)
    assert got_old[0] is None
    assert got_old == got_new


# --- a delta review never carries forward -------------------------------------

_DELTA_FID = {"review_kind": "delta", "delta_anchor": "live-prior", "delta_paths": ["a.py"],
              "delta_lines": 3, "delta_full_lines": 40}


def test_delta_sticky_declines_carry_forward():
    delta = _sticky(**_DELTA_FID)
    assert fidelity.carry_forward_predicate(delta, DIFF_ID, PLAN_HASH) == (None, "prior-review-delta")
    assert fidelity.carry_forward_predicate(_sticky(), DIFF_ID, PLAN_HASH) == ("READY", "")


def test_compose_sticky_emits_review_kind_line():
    body = _sticky(**_DELTA_FID)
    assert "**Review kind:** delta (anchor live-prior; 1 file(s), 3/40 changed lines" in body
    assert fidelity.STICKY_REVIEW_KIND_DELTA_RE.search(body)
    assert "**Review kind:**" not in _sticky()


# --- characterization: every decline arm keeps its reason token ----------------

def _drop_line(body, prefix):
    lines = body.split("\n")
    kept = [ln for ln in lines if not ln.startswith(prefix)]
    assert len(kept) == len(lines) - 1, f"expected exactly one {prefix!r} line"
    return "\n".join(kept)


_PREDICATE_DECLINE_CASES = [
    ("none-sticky", None, DIFF_ID, PLAN_HASH, "no-prior-sticky"),
    ("blank-diff-id", _sticky(), "", PLAN_HASH, "no-diff-id"),
    ("short-diff-id", _sticky(), "abc123", PLAN_HASH, "no-diff-id"),
    ("plan-blind", _sticky(), DIFF_ID, "", "no-plan-hash"),
    ("no-reviewed-diff-line", _drop_line(_sticky(), "**Reviewed diff:**"), DIFF_ID, PLAN_HASH,
     "no-prior-diff-id"),
    ("other-diff", _sticky(), "f" * 40, PLAN_HASH, "diff-changed"),
    ("no-plan-hash-line", _drop_line(_sticky(), "**Plan hash:**"), DIFF_ID, PLAN_HASH,
     "no-prior-plan-hash"),
    ("other-plan", _sticky(), DIFF_ID, "e" * 64, "plan-changed"),
    ("prior-delta", _sticky(**_DELTA_FID), DIFF_ID, PLAN_HASH, "prior-review-delta"),
    ("not-ready-prior", _sticky(verdict="NOT READY"), DIFF_ID, PLAN_HASH,
     "prior-verdict-not-terminal"),
]


@pytest.mark.parametrize(
    "sticky,diff_id,plan_hash,reason",
    [c[1:] for c in _PREDICATE_DECLINE_CASES],
    ids=[c[0] for c in _PREDICATE_DECLINE_CASES])
def test_every_predicate_decline_arm_keeps_its_reason(sticky, diff_id, plan_hash, reason):
    assert fidelity.carry_forward_predicate(sticky, diff_id, plan_hash) == (None, reason)


@pytest.mark.usefixtures("git_shim")
@pytest.mark.parametrize("case,reason", [
    ("no-cache-record", "no-cache-record"),
    ("version-changed", "version-changed"),
    ("body-changed", "body-changed"),
    ("verdict-file-missing", "verdict-file-missing"),
])
def test_runner_decline_arms_log_their_reason(tmp_path, case, reason):
    plan_body, _, _, sticky = _cf_setup()
    kw = dict(_cache(plan_body))
    if case == "no-cache-record":
        kw = {"cache_rec": None, "cache_version": VERSION}
    elif case == "version-changed":
        kw = _cache(plan_body, version="w" * 64)
        kw["cache_version"] = VERSION
    elif case == "body-changed":
        kw["body_hash"] = "b" * 64
    elif case == "verdict-file-missing":
        kw["verdict_text"] = None
    res, spawns, logs = _drive_cf(tmp_path, prior_sticky=sticky, plan_body=plan_body,
                                  canned=CANNED_READY, **kw)
    assert spawns == 1
    assert not res.fidelity.get("carried_forward")
    assert any(f"carry-forward declined: {reason})" in ln for ln in logs), logs


# --- own-change identity -------------------------------------------------------

import subprocess  # noqa: E402

from harness.adapters.gitad import LiveGit  # noqa: E402


def _gitc(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def _commit_file(repo, name, lines, msg):
    (repo / name).write_text("".join(f"{ln}\n" for ln in lines))
    _gitc(repo, "add", name)
    _gitc(repo, "commit", "-q", "-m", msg)


def _own_repo(tmp_path):
    """A repo with a 10-line file on master and a `feature` branch that changes line 5."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _gitc(repo, "init", "-q", "-b", "master")
    _gitc(repo, "config", "user.email", "t@example.com")
    _gitc(repo, "config", "user.name", "t")
    _gitc(repo, "config", "commit.gpgsign", "false")
    base = [f"line{i}" for i in range(1, 11)]
    _commit_file(repo, "f.txt", base, "base")
    _gitc(repo, "checkout", "-q", "-b", "feature")
    branch = list(base)
    branch[4] = "line5-branch"
    _commit_file(repo, "f.txt", branch, "branch change")
    return repo, base, branch


def _ids(repo):
    git = LiveGit(str(repo))
    return (fidelity.diff_patch_id(git.diff_vs_base("master")),
            fidelity.own_change_id(git.own_change_diff("master")))


def test_own_change_id_survives_adjacent_master_edit(tmp_path):
    repo, base, branch = _own_repo(tmp_path)
    full_before, own_before = _ids(repo)
    _gitc(repo, "checkout", "-q", "master")
    master = list(base)
    master[2] = "line3-master"   # inside the 3-line context of the line-5 hunk, no conflict
    _commit_file(repo, "f.txt", master, "master change")
    _gitc(repo, "checkout", "-q", "feature")
    _gitc(repo, "merge", "-q", "--no-edit", "master")
    full_after, own_after = _ids(repo)
    assert own_before and own_before == own_after
    assert full_before and full_after and full_before != full_after   # the F2 premise


def test_own_change_id_moves_on_a_new_code_line(tmp_path):
    repo, _, branch = _own_repo(tmp_path)
    _, own_before = _ids(repo)
    more = list(branch)
    more[8] = "line9-branch"
    _commit_file(repo, "f.txt", more, "another branch line")
    _, own_after = _ids(repo)
    assert own_before and own_after and own_before != own_after


def test_own_change_id_moves_on_whitespace_edit(tmp_path):
    repo, base, branch = _own_repo(tmp_path)
    _, own_before = _ids(repo)
    spaced = list(base)
    spaced[4] = "  line5-branch"
    (repo / "f.txt").write_text("".join(f"{ln}\n" for ln in spaced))   # working tree only
    _, own_after = _ids(repo)
    assert own_before and own_after and own_before != own_after


def test_own_change_id_blank_for_empty_diff():
    assert fidelity.own_change_id("") == ""
    assert fidelity.own_change_id("   \n") == ""


def test_own_change_diff_uses_one_context_line(tmp_path):
    repo, _, _ = _own_repo(tmp_path)
    git = LiveGit(str(repo))
    own = git.own_change_diff("master")
    assert "+line5-branch" in own
    assert "\n line4\n" in own and "\n line6\n" in own
    assert "\n line3\n" not in own and "\n line7\n" not in own
    assert "\n line3\n" in git.diff_vs_base("master")


def test_own_change_id_moves_on_hunk_relocation(tmp_path):
    repo, base, _ = _own_repo(tmp_path)
    _gitc(repo, "checkout", "-q", "master")
    _gitc(repo, "checkout", "-q", "-B", "feature2")
    ins_a = base[:4] + ["guard"] + base[4:]
    _commit_file(repo, "f.txt", ins_a, "guard early")
    _, own_before = _ids(repo)
    ins_b = base[:8] + ["guard"] + base[8:]
    _commit_file(repo, "f.txt", ins_b, "guard moved below")
    _, own_after = _ids(repo)
    assert own_before and own_after and own_before != own_after


def test_sticky_records_own_change_line():
    m = fidelity.STICKY_OWN_CHANGE_RE.search(_sticky(own_id="a" * 40))
    assert m and m.group(1) == "a" * 40
    assert not fidelity.STICKY_OWN_CHANGE_RE.search(_sticky())
    assert "**Own change:**" not in _sticky(own_id="a" * 39)
    assert "**Own change:**" not in _sticky(own_id="A" * 40)


@pytest.mark.usefixtures("git_shim")
def test_review_cache_arm_stores_own_id(tmp_path):
    diff_u0 = DIFF.replace("@@ -1,3 +1,4 @@", "@@ -1,0 +2 @@")
    expected = fidelity.own_change_id(diff_u0)
    assert expected
    res, spawns, _ = _drive_cf(tmp_path / "run", prior_sticky=None, canned=CANNED_READY,
                               own_diff=diff_u0)
    assert spawns == 1
    assert res.fidelity["own_id"] == expected
    res.pr_number = 99
    key = reviewcache.make_key(diff_id=res.fidelity["diff_id"], plan_hash=res.fidelity["plan_hash"],
                               review_version=REVIEW_VERSION, fidelity_version=VERSION,
                               pr_title="chore: t", file_list=["a.py"])
    cache_dir = str(tmp_path / "state")
    runner._write_review_cache(res, key, {"a.py": "1" * 40}, None, cache_dir, "s",
                               str(tmp_path / "out" / "live-new"), {}, lambda _m: None)
    rec = reviewcache.load_record(cache_dir, "s")
    assert rec["fidelity"]["own_id"] == expected


# --- own-change carry arm -------------------------------------------------------

_CTX_TEMPLATE = """\
diff --git a/foo.py b/foo.py
index aaaaaaa..bbbbbbb 100644
--- a/foo.py
+++ b/foo.py
@@ -1,5 +1,5 @@
 one
 {ctx}
-old
+new
 three
 four
"""

# Same +/- lines, one differing context line: master edited next to the hunk.
CTX_DIFF_A = _CTX_TEMPLATE.format(ctx="ctx-a")
CTX_DIFF_B = _CTX_TEMPLATE.format(ctx="ctx-b")
CTX_DIFF_C = _CTX_TEMPLATE.format(ctx="ctx-c")
U0_DIFF = """\
diff --git a/foo.py b/foo.py
index aaaaaaa..bbbbbbb 100644
--- a/foo.py
+++ b/foo.py
@@ -3 +3 @@
-old
+new
"""
U0_DIFF_NEW = (U0_DIFF.replace("@@ -3 +3 @@", "@@ -3 +3,2 @@")
               + "+brand new code line\n")
assert U0_DIFF_NEW != U0_DIFF

OWN_PLAN_BODY = b"# plan\n"
OWN_PLAN_HASH = hashlib.sha256(OWN_PLAN_BODY).hexdigest()


def _own_ids():
    old_id, new_id = fidelity.diff_patch_id(CTX_DIFF_A), fidelity.diff_patch_id(CTX_DIFF_B)
    own_id = fidelity.own_change_id(U0_DIFF)
    assert old_id and new_id and old_id != new_id
    assert fidelity.diff_patch_id(CTX_DIFF_C) not in (old_id, new_id)
    assert own_id
    return old_id, new_id, own_id


def _own_drive(tmp_path, sticky, cache_rec, own_diff=U0_DIFF, diff=CTX_DIFF_B, **kw):
    purposes = []
    res, spawns, logs = _drive_cf(
        tmp_path, prior_sticky=sticky, plan_body=OWN_PLAN_BODY, diff=diff, canned=CANNED_READY,
        cache_rec=cache_rec, cache_version=VERSION, own_diff=own_diff, purposes_out=purposes, **kw)
    return res, spawns, logs


def _own_fixture(**sticky_over):
    old_id, _, own_id = _own_ids()
    sticky_kw = dict(diff_id=old_id, plan_hash=OWN_PLAN_HASH, own_id=own_id)
    sticky_kw.update(sticky_over)
    return _sticky(**sticky_kw), _record(old_id, OWN_PLAN_HASH, own_id=own_id)


@pytest.mark.usefixtures("git_shim")
def test_adjacent_master_merge_reuses_verdict_without_reviewer(tmp_path):
    old_id, _, _ = _own_ids()
    sticky, rec = _own_fixture()
    res, spawns, logs = _own_drive(tmp_path, sticky, rec)
    assert spawns == 0
    assert res.fidelity["carried_forward"] is True
    assert res.fidelity["carry_reason"] == "own-change"
    assert res.fidelity["diff_id"] == old_id
    assert any("(own-change match, reviewed " in ln for ln in logs)


@pytest.mark.usefixtures("git_shim")
def test_new_code_commit_never_carries(tmp_path):
    sticky, rec = _own_fixture()
    res, spawns, logs = _own_drive(tmp_path, sticky, rec, own_diff=U0_DIFF_NEW)
    assert spawns == 1
    assert "carried_forward" not in res.fidelity
    assert any("carry-forward declined: diff-changed) diff-id=" in ln
               and "own-arm=own-change-changed" in ln for ln in logs), logs


def test_own_change_carry_diff_rejects_a_different_own_id():
    old_id, _, own_id = _own_ids()
    sticky = _sticky(diff_id=old_id, own_id=own_id)
    assert fidelity.own_change_carry_diff(
        sticky, fidelity.own_change_id(U0_DIFF_NEW)) == ("", "own-change-changed")


def test_own_change_carry_diff_arms():
    old_id, _, own_id = _own_ids()
    sticky = _sticky(diff_id=old_id, own_id=own_id)
    no_diff_line = _drop_line(sticky, "**Reviewed diff:**")
    # a sticky can't carry an own line without a reviewed line, so splice one in by hand
    no_diff_line += f"\n**Own change:** {own_id}"
    cases = [
        (None, own_id, ("", "no-prior-sticky")),
        (sticky, "", ("", "no-own-id")),
        (sticky, "A" * 40, ("", "no-own-id")),
        (_sticky(diff_id=old_id), own_id, ("", "no-prior-own-id")),
        (no_diff_line, own_id, ("", "no-prior-diff-id")),
        (sticky, own_id, (old_id, "")),
    ]
    for body, oid, expected in cases:
        assert fidelity.own_change_carry_diff(body, oid) == expected, (oid, expected)


@pytest.mark.usefixtures("git_shim")
def test_old_sticky_without_own_line_declines_diff_changed(tmp_path):
    old_id, _, own_id = _own_ids()
    sticky = _sticky(diff_id=old_id, plan_hash=OWN_PLAN_HASH)
    res, spawns, logs = _own_drive(tmp_path, sticky, _record(old_id, OWN_PLAN_HASH, own_id=own_id))
    assert spawns == 1
    assert any("carry-forward declined: diff-changed)" in ln
               and ln.endswith(" own-arm=no-prior-own-id") for ln in logs), logs


@pytest.mark.usefixtures("git_shim")
def test_pre_pr_cache_record_declines_own_change(tmp_path):
    old_id, _, _ = _own_ids()
    sticky, _ = _own_fixture()
    res, spawns, logs = _own_drive(tmp_path, sticky, _record(old_id, OWN_PLAN_HASH))
    assert spawns == 1
    assert not res.fidelity.get("carried_forward")
    assert any("carry-forward declined: diff-changed)" in ln
               and "own-arm=cache-own-id-mismatch" in ln for ln in logs), logs


@pytest.mark.usefixtures("git_shim")
def test_own_match_with_plan_change_declines(tmp_path):
    sticky, rec = _own_fixture(plan_hash="d" * 64)
    res, spawns, logs = _own_drive(tmp_path, sticky, rec)
    assert spawns == 1
    assert any("carry-forward declined: diff-changed)" in ln and "own-arm=plan-changed" in ln
               for ln in logs), logs


@pytest.mark.usefixtures("git_shim")
def test_own_match_never_carries_not_ready(tmp_path):
    sticky, rec = _own_fixture(verdict="NOT READY")
    res, spawns, logs = _own_drive(tmp_path, sticky, rec)
    assert spawns == 1
    assert any("own-arm=prior-verdict-not-terminal" in ln for ln in logs), logs


@pytest.mark.usefixtures("git_shim")
def test_unreadable_own_change_diff_declines(tmp_path):
    def _boom():
        raise RuntimeError("git exploded")

    sticky, rec = _own_fixture()
    res, spawns, logs = _own_drive(tmp_path, sticky, rec, own_diff=_boom)
    assert spawns == 1
    assert any("own-id=- own-arm=no-own-id" in ln for ln in logs), logs


@pytest.mark.usefixtures("git_shim")
def test_own_change_carry_keeps_reviewed_diff_in_cache_and_sticky(tmp_path):
    old_id, new_id, own_id = _own_ids()
    sticky, rec = _own_fixture()
    res, spawns, _ = _own_drive(tmp_path / "hop1", sticky, rec)
    assert spawns == 0
    res.pr_number = 99
    key = reviewcache.make_key(diff_id=new_id, plan_hash=OWN_PLAN_HASH,
                               review_version=REVIEW_VERSION, fidelity_version=VERSION,
                               pr_title="chore: t", file_list=["a.py"])
    cache_dir = str(tmp_path / "state")
    runner._write_review_cache(res, key, {"a.py": "1" * 40}, rec, cache_dir, "s",
                               str(tmp_path / "out" / "live-hop1"), {}, lambda _m: None)
    written = reviewcache.load_record(cache_dir, "s")
    assert written["fidelity"]["diff_id"] == old_id
    assert written["fidelity"]["own_id"] == own_id

    fid = res.fidelity
    sticky2 = fidelity.compose_sticky(
        "rebased", "ci", fid, None, ["a", "b", "c", "d", "e"], "findings",
        fidelity.terminal_line(fid.get("verdict_1"), None, None, None, None, 0),
        diff_id=fid.get("diff_id", ""), plan_hash=fid.get("plan_hash", ""),
        own_id=fid.get("own_id", ""), reused_from=res.reused_from)
    assert fidelity.STICKY_REVIEWED_DIFF_RE.search(sticky2).group(1) == old_id

    res2, spawns2, _ = _own_drive(tmp_path / "hop2", sticky2, written, diff=CTX_DIFF_C)
    assert spawns2 == 0
    assert res2.fidelity["carry_reason"] == "own-change"


@pytest.mark.usefixtures("git_shim")
def test_condition_12_identical_for_own_change_carry(tmp_path):
    sticky, rec = _own_fixture()
    res_own, spawns_own, _ = _own_drive(tmp_path / "own", sticky, rec)
    assert spawns_own == 0
    res_full, spawns_full, _ = _drive_cf(tmp_path / "full", prior_sticky=None,
                                         plan_body=OWN_PLAN_BODY, canned=CANNED_READY)
    assert spawns_full == 1
    assert _cond12(res_own, TREE) == _cond12(res_full, TREE)
    assert _cond12(res_own, TREE) == ([], ("READY", "verdict-1"))
