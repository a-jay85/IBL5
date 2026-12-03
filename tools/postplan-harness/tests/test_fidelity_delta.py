"""Phase 5.5 delta re-review: a moved tree after a prior full review.

Phase 1 pins today's behaviour (a moved diff always runs the full reviewer) before any
production edit. Later sections extend the file with the delta module's unit tests and the
multi-invocation suite.
"""
import hashlib
import os
import pathlib
import shutil
import stat
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import fidelity
from harness.adapters.ghad import RecordingGh
import runner

TREE = "a" * 40
TREE2 = "2" * 40
DIFF_ID = "e" * 40
PLAN_HASH = "b" * 64
VERSION = "v" * 64

DIFF = """\
diff --git a/a.py b/a.py
index aaaaaaa..bbbbbbb 100644
--- a/a.py
+++ b/a.py
@@ -1,3 +1,4 @@
 # module a
+# first change
 import re
 import os
diff --git a/b.py b/b.py
index ccccccc..ddddddd 100644
--- a/b.py
+++ b/b.py
@@ -1,3 +1,4 @@
 # module b
+# second change
 import sys
 import json
"""

DIFF_MOVED = DIFF + """\
diff --git a/a.py b/a.py
index bbbbbbb..eeeeeee 100644
--- a/a.py
+++ b/a.py
@@ -10,3 +10,4 @@
 def helper():
+    return 1
     pass
"""

NOT_READY_TEXT = ("## 6d checks\n\n## FINDINGS\n- [BLOCKING] a.py: phase 2 helper missing\n\n"
                  "NOT READY\n")
READY_TEXT = "6d checks\n\nREADY\n"


def _sticky(verdict="READY", diff_id=DIFF_ID, plan_hash=PLAN_HASH, tree=TREE, **fid_extra):
    """Build a sticky body through the real composer, so the parser and the writer
    can never drift apart in this test file."""
    fid = {"verdict_1": verdict, "reviewed_tree": tree, "error_kind": None, **fid_extra}
    return fidelity.compose_sticky(
        "rebased", "ci", fid, None, ["a", "b", "c", "d", "e"], "findings",
        fidelity.terminal_line(verdict, None, None, None, None, 0),
        diff_id=diff_id, plan_hash=plan_hash)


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


def _git(head_trees=None, diff=DIFF):
    """Minimal ReplayGit-like object for _run_fidelity."""
    trees = (head_trees or [TREE, TREE])[:]

    class _G:
        def is_dirty(self):
            return True

        def head(self):
            return "c" * 40

        def head_tree(self):
            return trees[0] if trees else TREE

        def diff_vs_base(self):
            return diff

        def fetch_base(self):
            return "deadbeef" * 5

        def rebase_onto(self, sha):
            if trees:
                trees.pop(0)
            return "dead" * 10

        def push(self, branch):
            pass

    return _G()


def _drive(tmp_path, prior_sticky, plan_body=b"# plan\n", canned=None, diff=DIFF,
           tree=TREE, verdict_text=READY_TEXT, purposes_out=None,
           state_dir=None, slug="", head_tree=None):
    """Run _run_fidelity in live mode against RecordingGh.

    `state_dir` / `slug` are forwarded only when set, so the same driver runs against the
    unchanged signature (Phase 1) and the state-dir kwargs (Phase 4 on).
    `head_tree` is the tree `git.head_tree()` reports at record time (default `tree`).
    """
    tmp_path = pathlib.Path(tmp_path)
    tmp_path.mkdir(parents=True, exist_ok=True)

    def _tmp_verdict_path(pr_number):
        return str(tmp_path / f"verdict-{pr_number}.md")

    if verdict_text is not None:
        pathlib.Path(_tmp_verdict_path(99)).write_text(verdict_text)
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
    kw = {}
    if state_dir is not None:
        kw["state_dir"] = state_dir
    if slug:
        kw["slug"] = slug
    end_tree = head_tree or tree
    try:
        runner.fidelity.review = counting_review
        runner.fidelity.verdict_path = _tmp_verdict_path
        runner._run_fidelity(
            llm, str(tmp_path), str(tmp_path), _git(head_trees=[end_tree, end_tree], diff=diff),
            gh, plan_obj, diff, "body", 99, "dead" * 10, tree, True, logs.append, res,
            cache_version=VERSION, **kw)
    finally:
        runner.fidelity.review = orig_review
        runner.fidelity.verdict_path = orig_verdict_path
    if purposes_out is not None:
        purposes_out.extend(c.purpose for c in llm.ledger.calls)
    return res, spawn_count[0], logs


# --- Phase 1: characterization pins (pass before and after the change) ----------

@pytest.mark.usefixtures("git_shim")
def test_pin_moved_tree_after_prior_full_runs_full_reviewer(tmp_path):
    p1 = []
    res, _, _ = _drive(tmp_path, prior_sticky=None, diff=DIFF,
                       canned={"plan-fidelity-review": NOT_READY_TEXT}, purposes_out=p1)
    assert p1 == ["plan-fidelity-review"]
    assert res.fidelity["verdict_1"] == "NOT READY"

    plan_hash = hashlib.sha256(b"# plan\n").hexdigest()
    sticky = _sticky(verdict="NOT READY", diff_id=fidelity.diff_patch_id(DIFF),
                     plan_hash=plan_hash)
    p2 = []
    _, spawns, logs = _drive(tmp_path, prior_sticky=sticky, diff=DIFF_MOVED, tree=TREE2,
                             canned={"plan-fidelity-review": READY_TEXT}, purposes_out=p2)
    assert p2 == ["plan-fidelity-review"]
    assert spawns == 1
    assert any(l.startswith("phase5.5 fidelity: review: full (carry-forward declined: ")
               for l in logs)
    assert not any("review: delta" in l for l in logs)


@pytest.mark.usefixtures("git_shim")
def test_pin_no_state_dir_never_writes_a_delta_record(tmp_path):
    _drive(tmp_path, prior_sticky=None, diff=DIFF,
           canned={"plan-fidelity-review": NOT_READY_TEXT})
    plan_hash = hashlib.sha256(b"# plan\n").hexdigest()
    sticky = _sticky(verdict="NOT READY", diff_id=fidelity.diff_patch_id(DIFF),
                     plan_hash=plan_hash)
    _drive(tmp_path, prior_sticky=sticky, diff=DIFF_MOVED, tree=TREE2,
           canned={"plan-fidelity-review": READY_TEXT})
    assert not [n for n in os.listdir(tmp_path) if n.endswith(".fidelity-delta.json")]


# --- Phase 2: record schema, pure helpers, eligibility ---------------------------

import copy  # noqa: E402
import json  # noqa: E402

from harness import fidelity_delta, reviewcache  # noqa: E402
from harness.adapters.llm import FixtureLlm  # noqa: E402
from harness.state import HarnessError, UsageLedger  # noqa: E402

ANCHOR_DIFF_ID = "1" * 40
FINDINGS = "- [BLOCKING] a.py: phase 2 helper missing\n"
PLAN_TEXT = ("---\ntitle: p\n---\nPreamble.\n\n"
             "## Phase 1 — W\nw body\n\n"
             "## Phase 2 — X\nx body touches a.py and b.py\n\n"
             "## Phase 3 — Y\ny body\n\n"
             "## Critical Files\n- a.py\n")
DELTA_READY_TEXT = ("## 6c\nDELTA-ANCHOR: live-prior\nREVIEW-COVERAGE: NONE\n\n## 6d\n"
                    "[B1] RESOLVED by hunk 2 (a.py: phase 2 helper missing)\n\nREADY\n")


def _fid(seed):
    return hashlib.sha1(seed.encode()).hexdigest()


def _file_diff(path, n_added):
    body = "".join(f"+added {i}\n" for i in range(n_added))
    return (f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n"
            f"--- a/{path}\n+++ b/{path}\n@@ -1,1 +1,{n_added + 1} @@\n context\n" + body)


def _world_diff(sizes):
    return "".join(_file_diff(p, n) for p, n in sizes.items())


def _record(anchor_ids, **over):
    kw = dict(slug="s", pr_number=99, run_id="live-prior", version=VERSION,
              plan_hash=PLAN_HASH, verdict="NOT READY", diff_id=ANCHOR_DIFF_ID,
              per_file_ids=anchor_ids, reviewed_tree=TREE, findings=FINDINGS, full_lines=2)
    kw.update(over)
    return fidelity_delta.build_anchor_record(**kw)


def _elig_kwargs(changed=None, unchanged=None, plan_text=None):
    """A valid baseline eligibility call: `changed` paths moved since the anchor."""
    changed = {"a.py": 10} if changed is None else changed
    unchanged = {"b.py": 30} if unchanged is None else unchanged
    anchor_ids = {**{p: _fid("old" + p) for p in changed},
                  **{p: _fid(p) for p in unchanged}}
    current_ids = {**{p: _fid("new" + p) for p in changed},
                   **{p: _fid(p) for p in unchanged}}
    if plan_text is None:
        plan_text = ("## Phase 2 — X\n" + " ".join([*changed, *unchanged])
                     + "\n\n## Phase 3 — Y\nnothing\n")
    return dict(
        live=True, state_dir="/unused", record=_record(anchor_ids), pr_number=99,
        version=VERSION, plan_hash=PLAN_HASH, diff_id=DIFF_ID,
        current_per_file_ids=current_ids,
        sticky_body=_sticky(verdict="NOT READY", diff_id=ANCHOR_DIFF_ID, plan_hash=PLAN_HASH),
        plan_text=plan_text, current_diff=_world_diff({**changed, **unchanged}))


def _kw(**over):
    kw = _elig_kwargs()
    kw.update(over)
    return kw


def _kw_rec(edit):
    kw = _elig_kwargs()
    rec = copy.deepcopy(kw["record"])
    edit(rec)
    kw["record"] = rec
    return kw


def _kw_two_deltas():
    kw = _elig_kwargs()
    rec = fidelity_delta.append_delta(kw["record"], run_id="r2", verdict="READY",
                                      diff_id="2" * 40, delta_paths=["a.py"], reviewed_tree=TREE)
    rec = fidelity_delta.append_delta(rec, run_id="r3", verdict="READY",
                                      diff_id="3" * 40, delta_paths=["a.py"], reviewed_tree=TREE)
    kw["record"] = rec
    kw["sticky_body"] = _sticky(verdict="READY", diff_id="3" * 40, plan_hash=PLAN_HASH)
    return kw


def _kw_no_delta():
    kw = _elig_kwargs()
    kw["current_per_file_ids"] = dict(kw["record"]["anchor"]["per_file_ids"])
    return kw


def _kw_new_file():
    kw = _elig_kwargs()
    kw["current_per_file_ids"]["c.py"] = _fid("c")
    return kw


def _kw_removed_file():
    kw = _elig_kwargs()
    del kw["current_per_file_ids"]["b.py"]
    return kw


def test_record_round_trip(tmp_path):
    state = str(tmp_path / "state")
    rec = _record({"a.py": _fid("a"), "b.py": _fid("b")})
    assert rec is not None
    assert fidelity_delta.save_record(state, "s", rec) is True
    assert fidelity_delta.load_record(state, "s") == rec
    before = copy.deepcopy(rec)
    rec2 = fidelity_delta.append_delta(rec, run_id="r2", verdict="READY", diff_id="2" * 40,
                                       delta_paths=["a.py"], reviewed_tree=TREE2)
    assert rec == before                      # append_delta never mutates its input
    assert rec2["anchor"] == rec["anchor"]
    assert len(rec2["deltas"]) == 1
    assert fidelity_delta.save_record(state, "s", rec2) is True
    assert fidelity_delta.load_record(state, "s") == rec2
    fidelity_delta.clear_record(state, "s")
    assert fidelity_delta.load_record(state, "s") is None
    fidelity_delta.clear_record(state, "s")   # idempotent


def _doc_edit(edit):
    def build():
        doc = _record({"a.py": _fid("a")})
        edit(doc)
        return json.dumps(doc).encode()
    return build


_GARBLED = {
    "non-json": lambda: b"not json{",
    "empty-list": lambda: b"[]",
    "schema-only": lambda: json.dumps({"schema_version": 3}).encode(),
    "schema-version-3-otherwise-valid": _doc_edit(lambda d: d.update(schema_version=3)),
    "missing-anchor": _doc_edit(lambda d: d.pop("anchor")),
    "empty-per-file-ids": _doc_edit(lambda d: d["anchor"].update(per_file_ids={})),
    "non-hex-diff-id": _doc_edit(lambda d: d["anchor"].update(diff_id="zz" * 20)),
    "findings-too-big": _doc_edit(
        lambda d: d["anchor"].update(findings="x" * (fidelity_delta.MAX_FINDINGS_BYTES + 1))),
    "deltas-string": _doc_edit(lambda d: d.update(deltas="oops")),
    "full-lines-string": _doc_edit(lambda d: d["anchor"].update(full_lines="12")),
}


@pytest.mark.parametrize("name", sorted(_GARBLED))
def test_load_record_rejects_garbled_shapes(tmp_path, name):
    state = str(tmp_path / "state")
    os.makedirs(state)
    with open(fidelity_delta.record_path(state, "s"), "wb") as fh:
        fh.write(_GARBLED[name]())
    assert fidelity_delta.load_record(state, "s") is None


def test_load_record_accepts_a_valid_doc_and_missing_file(tmp_path):
    state = str(tmp_path / "state")
    assert fidelity_delta.load_record(state, "s") is None      # no file
    assert fidelity_delta.save_record(state, "s", _record({"a.py": _fid("a")}))
    assert fidelity_delta.load_record(state, "s") is not None  # control for the garbled set


def test_findings_at_the_byte_cap_load(tmp_path):
    state = str(tmp_path / "state")
    doc = _record({"a.py": _fid("a")}, findings="x" * fidelity_delta.MAX_FINDINGS_BYTES)
    assert doc is not None
    assert _record({"a.py": _fid("a")},
                   findings="x" * (fidelity_delta.MAX_FINDINGS_BYTES + 1)) is None
    assert fidelity_delta.save_record(state, "s", doc)
    assert fidelity_delta.load_record(state, "s") is not None


def test_save_record_atomic_and_fail_soft(tmp_path):
    state = str(tmp_path / "state")
    rec = _record({"a.py": _fid("a")})
    assert fidelity_delta.save_record(state, "s", rec) is True
    assert not [n for n in os.listdir(state) if n.endswith(".tmp")]
    blocker = tmp_path / "plainfile"
    blocker.write_text("x")
    assert fidelity_delta.save_record(str(blocker / "sub"), "s", rec) is False
    assert fidelity_delta.save_record(str(blocker), "s", rec) is False
    assert blocker.read_text() == "x"


@pytest.mark.parametrize("reason,build", [
    ("not-live", lambda: _kw(live=False)),
    ("no-plan-hash", lambda: _kw(plan_hash="")),
    ("no-diff-id", lambda: _kw(diff_id="")),
    ("no-state-dir", lambda: _kw(state_dir="")),
    ("no-record", lambda: _kw(record=None)),
    ("pr-mismatch", lambda: _kw(pr_number=100)),
    ("version-changed", lambda: _kw(version="w" * 64)),
    ("plan-changed", lambda: _kw(plan_hash="c" * 64)),
    ("anchor-verdict-unusable", lambda: _kw_rec(lambda r: r["anchor"].update(verdict="MAYBE"))),
    ("anchor-ids-missing", lambda: _kw_rec(lambda r: r["anchor"].update(per_file_ids={}))),
    ("sticky-missing", lambda: _kw(sticky_body=None)),
    ("sticky-mismatch", lambda: _kw(
        sticky_body=_sticky(verdict="NOT READY", diff_id="3" * 40, plan_hash=PLAN_HASH))),
    ("sticky-plan-mismatch", lambda: _kw(
        sticky_body=_sticky(verdict="NOT READY", diff_id=ANCHOR_DIFF_ID, plan_hash="c" * 64))),
    ("delta-cap", _kw_two_deltas),
    ("current-ids-missing", lambda: _kw(current_per_file_ids={})),
    ("scope-changed", _kw_new_file),
    ("gate-surface", lambda: _elig_kwargs(changed={".github/workflows/x.yml": 5})),
    ("unplanned-path", lambda: _elig_kwargs(
        changed={"a.py": 10, "z.py": 5}, plan_text="## Phase 2 — X\na.py b.py\n")),
    ("too-many-files", lambda: _elig_kwargs(
        changed={f"f{i}.py": 5 for i in range(9)}, unchanged={"b.py": 100})),
    ("too-large", lambda: _elig_kwargs(changed={"a.py": 201}, unchanged={"b.py": 300})),
    ("delta-ratio", lambda: _elig_kwargs(changed={"a.py": 10}, unchanged={"b.py": 5})),
    ("no-plan-sections", lambda: _elig_kwargs(
        plan_text="a.py b.py named only in the preamble\n## Phase 2 — X\nnothing\n")),
], ids=lambda v: v if isinstance(v, str) else "")
def test_eligibility_decline_order(reason, build):
    ctx, got = fidelity_delta.eligibility(**build())
    assert (ctx, got) == (None, reason)


def test_eligibility_baseline_is_eligible():
    ctx, reason = fidelity_delta.eligibility(**_elig_kwargs())
    assert reason is None
    assert ctx["delta_paths"] == ["a.py"]
    assert (ctx["delta_lines"], ctx["full_lines"], ctx["deltas_so_far"]) == (10, 40, 0)
    assert ctx["sections"] == ["Phase 2 — X"]
    assert "b/a.py" in ctx["delta_diff"] and "b/b.py" not in ctx["delta_diff"]
    assert set(fidelity_delta.DECLINE_REASONS[:23]) >= {
        "not-live", "no-plan-sections"}


@pytest.mark.parametrize("changed,unchanged,expect", [
    ({f"f{i}.py": 25 for i in range(8)}, {"b.py": 200}, None),            # 200 lines, 8 files, ratio 0.5
    ({"a.py": 201}, {"b.py": 201}, "too-large"),
    ({f"f{i}.py": 1 for i in range(8)}, {"b.py": 100}, None),             # 8 files ok
    ({f"f{i}.py": 1 for i in range(9)}, {"b.py": 100}, "too-many-files"),
    ({"a.py": 50}, {"b.py": 50}, None),                                   # ratio exactly 0.5
    ({"a.py": 51}, {"b.py": 49}, "delta-ratio"),                          # ratio 0.51
])
def test_eligibility_threshold_boundaries(changed, unchanged, expect):
    ctx, reason = fidelity_delta.eligibility(**_elig_kwargs(changed=changed, unchanged=unchanged))
    assert reason == expect
    assert (ctx is None) == (expect is not None)


def test_eligibility_plan_critical_criteria():
    # New file and removed file both change the review scope.
    assert fidelity_delta.eligibility(**_kw_new_file()) == (None, "scope-changed")
    assert fidelity_delta.eligibility(**_kw_removed_file()) == (None, "scope-changed")
    # A path the plan never names is unplanned.
    kw = _elig_kwargs(changed={"a.py": 10, "z.py": 5},
                      plan_text="## Phase 2 — X\na.py b.py\n")
    assert fidelity_delta.eligibility(**kw) == (None, "unplanned-path")
    # Lockfiles and the phpstan baseline are exempt from the unplanned-path arm.
    kw = _elig_kwargs(
        changed={"a.py": 10, "ibl5/composer.lock": 3, "ibl5/bun.lock": 3,
                 "ibl5/phpstan-baseline.neon": 3},
        plan_text="## Phase 2 — X\na.py b.py\n")
    ctx, reason = fidelity_delta.eligibility(**kw)
    assert reason is None
    assert "ibl5/composer.lock" in ctx["delta_paths"]
    # Gate-surface paths always decline, even when the plan names them.
    assert fidelity.LOCAL_GATE_PATH_PREFIXES
    for path in (".github/workflows/x.yml", ".claude/rules/x.md",
                 "tools/postplan-harness/runner.py", "bin/lib/x.sh"):
        assert fidelity_delta.eligibility(
            **_elig_kwargs(changed={path: 5})) == (None, "gate-surface"), path


def test_sticky_compares_to_last_reviewed_diff():
    kw = _elig_kwargs()
    rec = fidelity_delta.append_delta(kw["record"], run_id="r2", verdict="READY",
                                      diff_id="2" * 40, delta_paths=["a.py"], reviewed_tree=TREE)
    kw["record"] = rec
    # Matrix row 8: the sticky is compared to deltas[-1] when a delta exists, else the anchor.
    assert rec["deltas"][-1]["diff_id"] == "2" * 40
    # The sticky still names the anchor's diff, but the last reviewed diff is the delta's.
    kw["sticky_body"] = _sticky(verdict="NOT READY", diff_id=ANCHOR_DIFF_ID,
                                plan_hash=PLAN_HASH)
    assert fidelity_delta.eligibility(**kw) == (None, "sticky-mismatch")
    kw["sticky_body"] = _sticky(verdict="READY", diff_id="2" * 40, plan_hash=PLAN_HASH)
    ctx, reason = fidelity_delta.eligibility(**kw)
    assert reason is None and ctx["deltas_so_far"] == 1


def test_delta_cap_and_sticky_last_diff():
    kw = _kw_two_deltas()
    assert fidelity_delta.eligibility(**kw) == (None, "delta-cap")
    kw["sticky_body"] = _sticky(verdict="READY", diff_id="2" * 40, plan_hash=PLAN_HASH)
    assert fidelity_delta.eligibility(**kw) == (None, "sticky-mismatch")
    kw["sticky_body"] = _sticky(verdict="NOT READY", diff_id=ANCHOR_DIFF_ID,
                                plan_hash=PLAN_HASH)
    assert fidelity_delta.eligibility(**kw) == (None, "sticky-mismatch")


def test_sections_touching_always_includes_critical_files():
    plan = ("preamble\n## Phase 1 — W\nnothing\n## Phase 2 — X\ntouches a.py\n"
            "## Critical Files\n- other.py\n")
    assert fidelity_delta.sections_touching(plan, ["a.py"]) == [
        "Phase 2 — X", "Critical Files"]
    # A Critical Files section that itself names the path is not duplicated.
    plan2 = plan.replace("other.py", "a.py")
    assert fidelity_delta.sections_touching(plan2, ["a.py"]) == [
        "Phase 2 — X", "Critical Files"]
    # Basename match; no Critical Files and no match gives nothing.
    assert fidelity_delta.sections_touching(plan, ["dir/a.py"]) == [
        "Phase 2 — X", "Critical Files"]
    assert fidelity_delta.sections_touching("## P\nnothing here\n", ["a.py"]) == []


def test_unplanned_paths_exempts_generated_files():
    plan = "the plan names a.py and sub/c.py only"
    paths = ["a.py", "ibl5/bun.lock", "ibl5/composer.lock", "ibl5/phpstan-baseline.neon",
             "z.py", "other/a.py", "sub/c.py"]
    assert fidelity_delta.unplanned_paths(plan, paths) == ["z.py"]
    assert fidelity_delta.unplanned_paths("", ["ibl5/bun.lock"]) == []


def test_changed_lines_ignores_headers():
    diff = ("diff --git a/x b/x\nindex 1..2 100644\n--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n"
            " ctx\n+added\n-removed\n+another\n")
    assert fidelity_delta.changed_lines(diff) == 3
    assert fidelity_delta.changed_lines("") == 0
    assert fidelity_delta.changed_lines(None) == 0


def test_changed_lines_counts_dash_content_inside_hunks():
    # A removed SQL comment `-- foo` shows as `--- foo`; a removed markdown rule `---`
    # shows as `----`. Both are content, and the second file's headers are not.
    diff = ("diff --git a/q.sql b/q.sql\nindex 1..2 100644\n--- a/q.sql\n+++ b/q.sql\n"
            "@@ -1,3 +1,1 @@\n--- foo\n----\n ctx\n"
            "diff --git a/n.md b/n.md\nnew file mode 100644\n--- /dev/null\n+++ b/n.md\n"
            "@@ -0,0 +1,1 @@\n+++ added\n")
    assert fidelity_delta.changed_lines(diff) == 3


# --- Phase 3: excerpt, packet, attempt --------------------------------------------

def test_plan_excerpt_sections():
    plan = ("---\ntitle: t\n---\nIntro text.\n\n"
            "## Phase 1 — W\nw body\n\n## Phase 2 — X\nx body\n\n"
            "## Phase 3 — Y\ny body\n\n## Critical Files\n- a.py\n")
    out = fidelity_delta.plan_excerpt(plan, ["Phase 2 — X"])
    assert out.startswith("---\ntitle: t\n---\nIntro text.")
    assert "## Phase 2 — X\nx body" in out
    assert "y body" not in out and "w body" not in out
    head, omitted = out.split("## Omitted sections (delta review)", 1)
    assert "- Phase 3 — Y" in omitted and "- Phase 1 — W" in omitted
    assert "- Critical Files" in omitted
    assert "y body" not in head
    # With the Critical Files section selected (what sections_touching always adds):
    titles = fidelity_delta.sections_touching(plan, ["a.py"])
    assert titles == ["Critical Files"]
    out2 = fidelity_delta.plan_excerpt(plan, titles)
    head2, omitted2 = out2.split("## Omitted sections (delta review)", 1)
    assert "## Critical Files\n- a.py" in head2
    assert "- Critical Files" not in omitted2
    assert fidelity_delta.plan_excerpt(plan, [t for t, _ in fidelity_delta.plan_sections(plan)
                                              if t]).endswith("(none)\n")


@pytest.mark.usefixtures("git_shim")
def test_delta_packet_holds_only_delta_hunks_and_touched_sections(tmp_path):
    anchor = _record({"a.py": _fid("a"), "b.py": _fid("b")},
                     findings="- [BLOCKING] a.py: x\n\nno trailing newline")["anchor"]
    ctx = {"anchor": anchor, "delta_paths": ["a.py"],
           "delta_diff": reviewcache.subset_diff(DIFF, {"a.py"}),
           "delta_lines": 1, "full_lines": 2, "sections": ["Phase 2 — X"],
           "deltas_so_far": 0}
    packet = fidelity_delta.build_delta_packet(
        str(tmp_path / "out"), "dead" * 10, TREE, PLAN_TEXT, ctx, "pr body", 99, False,
        worktree=str(tmp_path), review_findings="")
    assert os.path.basename(packet) == fidelity_delta.PACKET_NAME
    read = lambda n: pathlib.Path(packet, n).read_text()  # noqa: E731
    patch = read("diff.patch")
    assert "b/a.py" in patch and "b/b.py" not in patch
    plan = read("plan.md")
    assert "x body touches" in plan
    assert "y body" not in plan and "w body" not in plan
    assert "## Omitted sections (delta review)" in plan
    assert read("anchor-findings.md") == "[B1] - [BLOCKING] a.py: x\n\nno trailing newline"
    ctx_md = read("context.md")
    assert "REVIEW_KIND: delta" in ctx_md
    assert "DELTA_ANCHOR_RUN: live-prior" in ctx_md
    assert "DELTA_LINES: 1 of 2" in ctx_md
    assert "PLAN_SECTIONS: Phase 2 — X" in ctx_md
    assert "FORCED_TRIM_PATHS: (none)" in ctx_md
    assert read("delta-paths.txt") == "a.py\n"
    assert read("pr-body.md") == "pr body"


def _run_attempt(tmp_path, monkeypatch, *, text=None, llm=None, findings=None):
    """attempt() against a real on-disk anchor record; DIFF is the anchor, DIFF_MOVED moves a.py."""
    tmp_path = pathlib.Path(tmp_path)
    plan_bytes = PLAN_TEXT.encode()
    plan_file = tmp_path / "plan.md"
    plan_file.write_bytes(plan_bytes)
    plan_hash = hashlib.sha256(plan_bytes).hexdigest()
    state = str(tmp_path / "state")
    anchor_diff_id = fidelity.diff_patch_id(DIFF)
    over = {} if findings is None else {"findings": findings}
    rec = _record(reviewcache.per_file_patch_ids(DIFF), plan_hash=plan_hash,
                  diff_id=anchor_diff_id, **over)
    assert rec is not None
    assert fidelity_delta.save_record(state, "s", rec)
    vpath = str(tmp_path / "verdict-99.md")
    monkeypatch.setattr(fidelity, "verdict_path", lambda pr: vpath)
    gh = RecordingGh(str(tmp_path), {"prior_sticky_body": _sticky(
        verdict="NOT READY", diff_id=anchor_diff_id, plan_hash=plan_hash)})
    if llm is None:
        llm = FixtureLlm(UsageLedger(), {fidelity_delta.PURPOSE: text})
    plan_obj = types.SimpleNamespace(found=True, path=str(plan_file), auto_merge_false=False)
    logs = []
    out = fidelity_delta.attempt(
        llm, str(tmp_path / "out"), str(tmp_path), gh, plan_obj, DIFF_MOVED, "body", 99,
        "dead" * 10, TREE2, True, logs.append, state_dir=state, slug="s",
        plan_hash=plan_hash, diff_id=fidelity.diff_patch_id(DIFF_MOVED),
        cache_version=VERSION, phase4b_ran=False, review_findings="")
    return out, logs, llm, vpath


_NO_ECHO = DELTA_READY_TEXT.replace("DELTA-ANCHOR: live-prior\n", "")


@pytest.mark.usefixtures("git_shim")
@pytest.mark.parametrize("text", [
    _NO_ECHO,
    DELTA_READY_TEXT.replace("live-prior", "some-other-run"),
    DELTA_READY_TEXT.replace("\nREADY\n", "\nPROBABLY FINE\n"),
    DELTA_READY_TEXT.replace("[B1] RESOLVED by hunk 2",
                             "a.py: phase 2 helper missing, now RESOLVED by hunk 2"),
    DELTA_READY_TEXT.replace("[B1] RESOLVED by hunk 2 (a.py: phase 2 helper missing)",
                             "- [BLOCKING] a.py: phase 2 helper missing — RESOLVED by hunk 2"),
    DELTA_READY_TEXT.replace("[B1] RESOLVED", "[B1] UNRESOLVED"),
    DELTA_READY_TEXT.replace("[B1] RESOLVED", "[B2] RESOLVED"),
    (DELTA_READY_TEXT.replace("[B1] RESOLVED by hunk 2 (a.py: phase 2 helper missing)\n", "")
     + fidelity.DIGEST_CUT + "\n[B1] RESOLVED by hunk 2\n"),
], ids=["no-echo", "wrong-echo", "unknown-verdict-word", "blocker-not-restated",
        "old-unkeyed-shape", "unresolved-but-ready", "out-of-range-key",
        "key-after-digest-cut"])
def test_attempt_rejects_candidate_without_anchor_echo(tmp_path, monkeypatch, text):
    out, logs, _, vpath = _run_attempt(tmp_path, monkeypatch, text=text)
    assert out is None
    assert "phase5.5 fidelity: delta declined (verdict-unparsed)" in logs
    assert not os.path.exists(vpath)


@pytest.mark.usefixtures("git_shim")
def test_attempt_declines_when_spawn_raises(tmp_path, monkeypatch):
    class _Boom:
        def call_tooled(self, *a, **kw):
            raise HarnessError("llm-cli", "boom")

    out, logs, _, vpath = _run_attempt(tmp_path, monkeypatch, llm=_Boom())
    assert out is None
    assert "phase5.5 fidelity: delta declined (spawn-failed:llm-cli)" in logs
    assert not os.path.exists(vpath)


@pytest.mark.usefixtures("git_shim")
def test_attempt_writes_verdict_file_with_reviewed_tree(tmp_path, monkeypatch):
    out, logs, llm, vpath = _run_attempt(tmp_path, monkeypatch, text=DELTA_READY_TEXT)
    assert out is not None, logs
    verdict, err, info = out
    assert (verdict, err) == ("READY", "")
    assert info["review_kind"] == "delta"
    assert info["delta_anchor"] == "live-prior" and info["delta_paths"] == ["a.py"]
    assert info["delta_index"] == 1
    assert fidelity.read_reviewed_tree(vpath) == TREE2
    assert pathlib.Path(vpath).read_text().startswith(DELTA_READY_TEXT)
    assert {c.purpose for c in llm.ledger.calls} == {fidelity_delta.PURPOSE}
    assert any(l.startswith("phase5.5 fidelity: review: delta (anchor live-prior") for l in logs)


def test_pointer_prompt_states_key_line_shape():
    prompt = fidelity_delta._pointer_prompt("/p", "/f", 7, "run-x")
    assert "[B<n>] RESOLVED by <hunk>" in prompt
    assert "[B<n>] UNRESOLVED" in prompt
    assert "never replace them" in prompt
    assert "write RESOLVED with the hunk" not in prompt


def test_pointer_prompt_example_lines_parse():
    text = "[B1] RESOLVED by hunk 3\n[B2] UNRESOLVED\n"
    assert fidelity_delta.match_restatements(text, 2) == {1: "RESOLVED", 2: "UNRESOLVED"}


_THREE_FINDINGS = ("- [BLOCKING] a.py: one\n- [BLOCKING] b.py: two\n"
                   "- [BLOCKING] c.py: three\n")
_THREE_PREFIX = "## 6c\nDELTA-ANCHOR: live-prior\nREVIEW-COVERAGE: NONE\n\n## 6d\n"


@pytest.mark.usefixtures("git_shim")
def test_attempt_accepts_keyed_restatement_for_each_blocker(tmp_path, monkeypatch):
    text = (_THREE_PREFIX + "[B1] RESOLVED by hunk 1\n[B2] RESOLVED by hunk 2\n"
            "[B3] RESOLVED by hunk 3\n\nREADY\n")
    out, logs, _, vpath = _run_attempt(tmp_path, monkeypatch, text=text,
                                       findings=_THREE_FINDINGS)
    assert out is not None, logs
    assert out[0] == "READY"
    assert os.path.exists(vpath)


@pytest.mark.usefixtures("git_shim")
def test_attempt_declines_one_line_forgery_for_three_blockers(tmp_path, monkeypatch):
    text = _THREE_PREFIX + "- [BLOCKING] a.py — RESOLVED, RESOLVED, RESOLVED\n\nREADY\n"
    out, logs, _, vpath = _run_attempt(tmp_path, monkeypatch, text=text,
                                       findings=_THREE_FINDINGS)
    assert out is None
    assert "phase5.5 fidelity: delta declined (verdict-unparsed)" in logs
    assert not os.path.exists(vpath)


# --- Phase 4: runner wiring and anchor recording ---------------------------------

def _state_of(tmp_path):
    return str(pathlib.Path(tmp_path) / "state")


@pytest.mark.usefixtures("git_shim")
def test_full_run_writes_anchor_record(tmp_path):
    state = _state_of(tmp_path)
    res, _, logs = _drive(tmp_path, prior_sticky=None, diff=DIFF, state_dir=state, slug="s",
                          canned={"plan-fidelity-review": NOT_READY_TEXT})
    assert res.fidelity["rounds_completed"] == 0, logs
    rec = fidelity_delta.load_record(state, "s")
    assert rec is not None, logs
    assert rec["anchor"]["verdict"] == "NOT READY"
    assert set(rec["anchor"]["per_file_ids"]) == {"a.py", "b.py"}
    assert "phase 2 helper missing" in rec["anchor"]["findings"]
    assert rec["deltas"] == []
    assert rec["anchor"]["reviewed_tree"] == TREE
    assert rec["plan_hash"] == hashlib.sha256(b"# plan\n").hexdigest()


@pytest.mark.usefixtures("git_shim")
def test_moved_tree_clears_record(tmp_path):
    state = _state_of(tmp_path)
    res, _, logs = _drive(tmp_path, prior_sticky=None, diff=DIFF, state_dir=state, slug="s",
                          tree=TREE, head_tree=TREE2,
                          canned={"plan-fidelity-review": NOT_READY_TEXT})
    assert res.fidelity["verdict_1"] == "NOT READY"
    assert not os.path.exists(fidelity_delta.record_path(state, "s")), logs
    assert any("delta record: cleared (tree-moved)" in l for l in logs)


@pytest.mark.usefixtures("git_shim")
def test_indeterminate_review_clears_record(tmp_path):
    state = _state_of(tmp_path)
    seeded = _record({"a.py": _fid("a")})
    assert fidelity_delta.save_record(state, "s", seeded)
    assert os.path.exists(fidelity_delta.record_path(state, "s"))
    res, _, logs = _drive(tmp_path, prior_sticky=None, diff=DIFF, state_dir=state, slug="s",
                          canned={"plan-fidelity-review": {"raise": {"kind": "llm-cli"}}})
    assert res.fidelity["verdict_1"] is None and res.fidelity["error_kind"]
    assert not os.path.exists(fidelity_delta.record_path(state, "s")), logs


@pytest.mark.usefixtures("git_shim")
def test_no_state_dir_skips_record(tmp_path):
    _, _, logs = _drive(tmp_path, prior_sticky=None, diff=DIFF,
                        canned={"plan-fidelity-review": NOT_READY_TEXT})
    assert any("delta record: skipped (no state dir)" in l for l in logs)
    found = [n for _, _, names in os.walk(tmp_path) for n in names
             if n.endswith(fidelity_delta.RECORD_SUFFIX)]
    assert found == []


# --- Phase 5: a delta verdict is never cached --------------------------------------

def _delta_fid(**over):
    fid = {"verdict_1": "READY", "error_kind": None, "verdict_2": None,
           "diff_id": "a" * 40, "plan_hash": "b" * 64, "review_kind": "delta"}
    fid.update(over)
    return fid


def test_vet_fidelity_never_caches_a_delta():
    assert reviewcache.vet_fidelity(_delta_fid(), "run") is None
    full = {k: v for k, v in _delta_fid().items() if k != "review_kind"}
    assert isinstance(reviewcache.vet_fidelity(full, "run"), dict)


def test_fidelity_reusable_sees_no_delta_arm():
    key = {"fidelity_version": VERSION, "diff_id": "a" * 40, "plan_hash": "b" * 64}
    arm = reviewcache.vet_fidelity(_delta_fid(), "run")
    record = reviewcache.build_record(slug="s", pr_number=99, run_id="run", key=key,
                                      per_file_ids={}, fidelity=arm)
    assert reviewcache.fidelity_reusable(record, VERSION, "a" * 40, "b" * 64) is None
    # Control: the same verdict from a full review is reusable.
    full = {k: v for k, v in _delta_fid().items() if k != "review_kind"}
    record_full = reviewcache.build_record(
        slug="s", pr_number=99, run_id="run", key=key, per_file_ids={},
        fidelity=reviewcache.vet_fidelity(full, "run"))
    assert reviewcache.fidelity_reusable(
        record_full, VERSION, "a" * 40, "b" * 64) is not None


# --- Phase 6: multi-invocation suite ------------------------------------------------
#
# Every test drives the real `_run_fidelity` once (run 1, a full NOT READY review that writes
# the anchor record) and feeds that run's REAL outputs forward: the sticky is composed from
# run 1's `res.fidelity`, and the record is whatever run 1 wrote. Hand-built state appears
# only in the garbled-record cases, where the seed IS the input under test (invocation-2-only).
# A run's id is the basename of its out_dir, which `_drive` sets to tmp_path, so the anchor
# run id the delta reviewer must echo is `tmp_path.name`.

from harness.armable import evaluate, select_fidelity_verdict  # noqa: E402


def _diff_section(path, *hunks):
    """One `diff --git` section. Each hunk is (start, removed_lines, added_lines)."""
    out = (f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n"
           f"--- a/{path}\n+++ b/{path}\n")
    for start, removed, added in hunks:
        out += (f"@@ -{start},{1 + len(removed)} +{start},{1 + len(added)} @@\n context\n"
                + "".join(f"-{r}\n" for r in removed) + "".join(f"+{a}\n" for a in added))
    return out


# DIFF_MOVED (module level, Phase 1) moves a.py by one added line. The a.py section below
# carries both hunks in ONE section: the per-file splitter keys on path, so a second section
# for the same path would shadow the first.
DIFF_MOVED_2 = DIFF + _diff_section("a.py", (10, [], ["    return 1"]), (30, [], ["    return 2"]))
# Run 4 moves a.py again but stays inside the size and ratio bounds (2 of 4 changed lines),
# so only the chaining cap stands between it and a third delta review.
DIFF_MOVED_3 = DIFF + _diff_section("a.py", (10, [], ["    return 1"]), (30, [], ["    return 3"]))
DIFF_REGRESS = DIFF + _diff_section("a.py", (10, ["def planned_helper():"], []))
DIFF_BIG = DIFF + _diff_section("a.py", (1, [], [f"big {i}" for i in range(201)]))
DIFF_RATIO = DIFF + _diff_section("a.py", (1, [], [f"ratio {i}" for i in range(30)]))
DIFF_NEWFILE = DIFF + _diff_section("c.py", (1, [], ["new file line"]))
DIFF_GATE_1 = DIFF + _diff_section(".github/workflows/x.yml", (1, [], ["name: one"]))
DIFF_GATE = DIFF + _diff_section(".github/workflows/x.yml", (1, [], ["name: two"]))

PLAN = ("# plan\n\n## Phase 2 — helper\nAdd the helper in a.py.\n\n"
        "## Phase 3 — other\nAdjust b.py.\n\n"
        "## Critical Files\n- a.py\n- b.py\n\n"
        "## Verification Matrix\n| row | check |\n").encode("utf-8")
PLAN_NO_A = ("# plan\n\n## Phase 2 — helper\nAdd the helper.\n\n"
             "## Phase 3 — other\nAdjust b.py.\n\n"
             "## Critical Files\n- b.py\n\n"
             "## Verification Matrix\n| row | check |\n").encode("utf-8")

READY_FULL = "6d\n\nREADY\n"
DECLINED = "phase5.5 fidelity: delta declined ({})".format


def _delta_text(tmp_path, *, ready=True):
    """DELTA_READY_TEXT echoing the anchor run id of this test (run 1's out_dir name)."""
    text = DELTA_READY_TEXT.replace("live-prior", pathlib.Path(tmp_path).name)
    if not ready:
        text = text.replace("RESOLVED by", "UNRESOLVED by").replace("\nREADY\n", "\nNOT READY\n")
    return text


def test_delta_text_not_ready_variant_yields_unresolved_key(tmp_path):
    """`_delta_text(ready=False)` still gives an UNRESOLVED key line plus a NOT READY verdict."""
    text = _delta_text(tmp_path, ready=False)
    reviewed = text.split(fidelity.DIGEST_CUT, 1)[0]
    assert fidelity_delta.match_restatements(reviewed, 1) == {1: "UNRESOLVED"}
    assert text.endswith("\nNOT READY\n")


def _run1(tmp_path, *, diff=DIFF, plan_body=PLAN):
    """Run 1: a full NOT READY review. Asserts it spawned only the full reviewer and wrote the anchor."""
    purposes = []
    res, _, logs = _drive(tmp_path, prior_sticky=None, plan_body=plan_body, diff=diff,
                          canned={"plan-fidelity-review": NOT_READY_TEXT},
                          purposes_out=purposes, state_dir=_state_of(tmp_path), slug="s")
    assert purposes == ["plan-fidelity-review"], logs
    assert os.path.exists(fidelity_delta.record_path(_state_of(tmp_path), "s")), logs
    return res


def _sticky_from(res):
    f = res.fidelity
    return _sticky(verdict=f["verdict_1"], diff_id=f["diff_id"], plan_hash=f["plan_hash"],
                   tree=f["reviewed_tree"])


def _next_run(tmp_path, prev, *, diff, tree, canned, plan_body=PLAN, sticky=None):
    """Run N+1: the sticky is built from run N's real result unless a case overrides it."""
    purposes = []
    res, _, logs = _drive(tmp_path, sticky if sticky is not None else _sticky_from(prev),
                          plan_body=plan_body, diff=diff, tree=tree, canned=canned,
                          purposes_out=purposes, state_dir=_state_of(tmp_path), slug="s")
    return res, purposes, logs


def _delta_file(tmp_path, name):
    return pathlib.Path(tmp_path, fidelity_delta.PACKET_NAME, name).read_text()


def _full_canned():
    return {"plan-fidelity-review": READY_FULL}


def _assert_full_fallback(purposes, logs, reason):
    assert DECLINED(reason) in logs, logs
    assert purposes == ["plan-fidelity-review"], purposes
    assert not any("review: delta" in l for l in logs)


@pytest.mark.usefixtures("git_shim")
def test_small_delta_takes_delta_path(tmp_path):
    res1 = _run1(tmp_path)
    res2, purposes2, logs2 = _next_run(
        tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
        canned={"plan-fidelity-review": READY_FULL, fidelity_delta.PURPOSE: _delta_text(tmp_path)})
    assert purposes2 == [fidelity_delta.PURPOSE], logs2
    # Matrix row 15: purposes == [plan-fidelity-delta-review]
    assert purposes2 == ["plan-fidelity-delta-review"]
    assert res2.fidelity["review_kind"] == "delta"
    assert res2.fidelity["verdict_1"] == "READY"
    assert any(l.startswith("phase5.5 fidelity: review: delta (anchor ") for l in logs2), logs2
    patch = _delta_file(tmp_path, "diff.patch")
    assert "b/a.py" in patch and "b/b.py" not in patch
    assert "phase 2 helper missing" in _delta_file(tmp_path, "anchor-findings.md")
    plan_md = _delta_file(tmp_path, "plan.md")
    assert "\n## Phase 3 — other" not in plan_md
    assert "- Phase 3 — other" in plan_md.split("## Omitted sections", 1)[1]
    rec = fidelity_delta.load_record(_state_of(tmp_path), "s")
    assert rec is not None and len(rec["deltas"]) == 1
    assert rec["anchor"]["verdict"] == "NOT READY"


@pytest.mark.usefixtures("git_shim")
def test_regression_in_delta_is_in_packet_and_blocks(tmp_path):
    res1 = _run1(tmp_path)
    res2, purposes2, logs2 = _next_run(
        tmp_path, res1, diff=DIFF_REGRESS, tree=TREE2,
        canned={"plan-fidelity-review": READY_FULL,
                fidelity_delta.PURPOSE: _delta_text(tmp_path, ready=False)})
    assert purposes2 == [fidelity_delta.PURPOSE], logs2
    assert "-def planned_helper():" in _delta_file(tmp_path, "diff.patch")
    f = res2.fidelity
    assert f["verdict_1"] == "NOT READY"
    assert select_fidelity_verdict(f["verdict_1"], f["verdict_2"], f["reviewed_tree_2"],
                                   TREE2) == ("NOT READY", "verdict-1")
    from test_armable import inputs
    d = evaluate(inputs(fidelity_verdict=f["verdict_1"], fidelity_verdict_2=f["verdict_2"],
                        fidelity_tree_2=f["reviewed_tree_2"], current_tree=TREE2))
    assert [(c.number, c.name) for c in d.holds if c.number == 12], d.holds
    rec = fidelity_delta.load_record(_state_of(tmp_path), "s")
    assert rec is not None
    assert not [e for e in rec["deltas"] if e["verdict"] == "READY"]


@pytest.mark.usefixtures("git_shim")
def test_large_delta_falls_back_to_full(tmp_path):
    res1 = _run1(tmp_path)
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_BIG, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "too-large")


@pytest.mark.usefixtures("git_shim")
def test_ratio_delta_falls_back_to_full(tmp_path):
    res1 = _run1(tmp_path)
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_RATIO, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "delta-ratio")


@pytest.mark.usefixtures("git_shim")
def test_new_file_in_delta_is_scope_change(tmp_path):
    res1 = _run1(tmp_path)
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_NEWFILE, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "scope-changed")


@pytest.mark.usefixtures("git_shim")
def test_gate_surface_delta_falls_back_to_full(tmp_path):
    res1 = _run1(tmp_path, diff=DIFF_GATE_1)
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_GATE, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "gate-surface")


@pytest.mark.usefixtures("git_shim")
def test_unplanned_path_falls_back_to_full(tmp_path):
    res1 = _run1(tmp_path, plan_body=PLAN_NO_A)
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                    canned=_full_canned(), plan_body=PLAN_NO_A)
    _assert_full_fallback(purposes2, logs2, "unplanned-path")


@pytest.mark.usefixtures("git_shim")
def test_missing_record_falls_back_to_full(tmp_path):
    res1 = _run1(tmp_path)
    os.remove(fidelity_delta.record_path(_state_of(tmp_path), "s"))
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "no-record")


@pytest.mark.usefixtures("git_shim")
def test_stale_sticky_falls_back_to_full(tmp_path):
    res1 = _run1(tmp_path)
    stale = _sticky(verdict="NOT READY", diff_id="9" * 40, plan_hash=res1.fidelity["plan_hash"],
                    tree=TREE)
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                    canned=_full_canned(), sticky=stale)
    _assert_full_fallback(purposes2, logs2, "sticky-mismatch")


@pytest.mark.usefixtures("git_shim")
def test_plan_changed_falls_back_to_full(tmp_path):
    res1 = _run1(tmp_path)
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                    canned=_full_canned(), plan_body=PLAN + b"\nx\n")
    _assert_full_fallback(purposes2, logs2, "plan-changed")


@pytest.mark.usefixtures("git_shim")
def test_version_changed_falls_back_to_full(tmp_path, monkeypatch):
    res1 = _run1(tmp_path)
    # `_drive` passes the module-level VERSION as cache_version on every run.
    monkeypatch.setattr(sys.modules[__name__], "VERSION", "w" * 64)
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "version-changed")


@pytest.mark.usefixtures("git_shim")
def test_remediated_prior_run_leaves_no_anchor(tmp_path, monkeypatch):
    state = _state_of(tmp_path)
    # Run 1's NOT READY round commits a remediation: the reviewed tree is no longer the one
    # that ships, so no anchor may be recorded.
    monkeypatch.setattr(runner.fidelity, "remediate", lambda *a, **kw: "r" * 40)
    monkeypatch.setattr(runner.fidelity, "re_review",
                        lambda *a, **kw: ("READY", TREE2, fidelity.verdict_path(99)))
    # `_drive`'s plan stub has no PR-body plan fields; the body rewrites after a committed
    # round are not under test here.
    monkeypatch.setattr(runner, "_apply_backlog_closes", lambda body, plan, log: body)
    monkeypatch.setattr(runner, "_upsert_no_adr_markers", lambda body, plan: body)
    monkeypatch.setattr(runner, "_merge_danger_body", lambda body, *a, **kw: body)
    purposes1 = []
    res1, _, logs1 = _drive(tmp_path, prior_sticky=None, plan_body=PLAN, diff=DIFF,
                            head_tree=TREE2, purposes_out=purposes1, state_dir=state, slug="s",
                            canned={"plan-fidelity-review": NOT_READY_TEXT})
    assert purposes1 == ["plan-fidelity-review"], logs1
    assert res1.fidelity["remediation_sha"] == "r" * 40, logs1
    assert not os.path.exists(fidelity_delta.record_path(state, "s")), logs1
    assert any("delta record: cleared (remediated)" in l for l in logs1), logs1
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "no-record")


@pytest.mark.usefixtures("git_shim")
def test_chaining_cap_forces_full(tmp_path):
    state = _state_of(tmp_path)
    res1 = _run1(tmp_path)
    delta_canned = {"plan-fidelity-review": READY_FULL,
                    fidelity_delta.PURPOSE: _delta_text(tmp_path)}
    res2, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                       canned=delta_canned)
    assert purposes2 == [fidelity_delta.PURPOSE], logs2
    res3, purposes3, logs3 = _next_run(tmp_path, res2, diff=DIFF_MOVED_2, tree="3" * 40,
                                       canned=delta_canned)
    assert purposes3 == [fidelity_delta.PURPOSE], logs3
    patch3 = _delta_file(tmp_path, "diff.patch")
    assert "+    return 1" in patch3 and "+    return 2" in patch3   # cumulative since the anchor
    rec = fidelity_delta.load_record(state, "s")
    assert rec is not None and len(rec["deltas"]) == 2
    anchor_id = rec["anchor"]["diff_id"]
    _, purposes4, logs4 = _next_run(tmp_path, res3, diff=DIFF_MOVED_3, tree="4" * 40,
                                    canned=_full_canned())
    _assert_full_fallback(purposes4, logs4, "delta-cap")
    rec4 = fidelity_delta.load_record(state, "s")
    assert rec4 is not None and rec4["deltas"] == []
    assert rec4["anchor"]["diff_id"] != anchor_id
    assert rec4["anchor"]["verdict"] == "READY"


@pytest.mark.usefixtures("git_shim")
@pytest.mark.parametrize("name", sorted(_GARBLED))
def test_garbled_record_shapes_fall_back_to_full(tmp_path, name):
    # Invocation-2-only: the garbled bytes ARE the input under test.
    res1 = _run1(tmp_path)
    with open(fidelity_delta.record_path(_state_of(tmp_path), "s"), "wb") as fh:
        fh.write(_GARBLED[name]())
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "no-record")


@pytest.mark.usefixtures("git_shim")
def test_packet_failure_falls_back_to_full(tmp_path, monkeypatch):
    res1 = _run1(tmp_path)

    def _boom(*a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr(fidelity_delta, "build_delta_packet", _boom)
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "packet-failed")


@pytest.mark.usefixtures("git_shim")
def test_ids_failure_falls_back_to_full(tmp_path, monkeypatch):
    res1 = _run1(tmp_path)
    monkeypatch.setattr(reviewcache, "per_file_patch_ids", lambda diff: {})
    _, purposes2, logs2 = _next_run(tmp_path, res1, diff=DIFF_MOVED, tree=TREE2,
                                    canned=_full_canned())
    _assert_full_fallback(purposes2, logs2, "current-ids-missing")


@pytest.mark.parametrize("line", [
    "- [BLOCKING] a.py: x", "* [BLOCKING] a.py: x", "1. [BLOCKING] a.py: x",
    "- **[BLOCKING]** a.py: x", "  - [BLOCKING] nested",
])
def test_anchor_blocking_regex_counts_every_bullet_shape(line):
    """Catches a narrow marker regex that counts 0 and lets a delta skip the restatement check."""
    assert len(fidelity_delta.ANCHOR_BLOCKING_RE.findall(line + "\n")) == 1


_KEYED_INPUT = (
    "## 6d\n"
    "- [BLOCKING] a.py: phase 2 helper missing\n"
    "  - [BLOCKING] nested continuation\n"
    "1. [BLOCKING] b.py: row 3 unrealised\n"
    "- [NOTE] c.py: style\n"
    "prose that mentions [BLOCKING] once\n"
)
_KEYED_EXPECTED = (
    "## 6d\n"
    "[B1] - [BLOCKING] a.py: phase 2 helper missing\n"
    "[B2]   - [BLOCKING] nested continuation\n"
    "[B3] 1. [BLOCKING] b.py: row 3 unrealised\n"
    "- [NOTE] c.py: style\n"
    "[B4] prose that mentions [BLOCKING] once\n"
)


def test_keyed_anchor_findings_keys_every_blocking_line_in_order():
    text, n = fidelity_delta.keyed_anchor_findings(_KEYED_INPUT)
    assert text == _KEYED_EXPECTED
    assert n == 4


@pytest.mark.parametrize("text", [
    "- [BLOCKING] a.py: x\n", "* [BLOCKING] a.py: x\n", "1. [BLOCKING] a.py: x\n",
    "- **[BLOCKING]** a.py: x\n", "  - [BLOCKING] nested\n",
    "x [BLOCKING] a\ry [BLOCKING] b\n",
    "- [BLOCKING] a\n- [BLOCKING] b\n",
    "", None,
])
def test_keyed_anchor_findings_count_matches_anchor_blocking_regex(text):
    ANCHOR_BLOCKING_RE = fidelity_delta.ANCHOR_BLOCKING_RE
    keyed, n = fidelity_delta.keyed_anchor_findings(text)
    text = text or ""
    assert n == len(ANCHOR_BLOCKING_RE.findall(text))
    assert len(ANCHOR_BLOCKING_RE.findall(keyed)) == n
    if text == "x [BLOCKING] a\ry [BLOCKING] b\n":
        assert n == 1


def test_keyed_anchor_findings_preserves_non_blocker_bytes():
    text, _ = fidelity_delta.keyed_anchor_findings("a\n- [BLOCKING] x\nb\n")
    assert text == "a\n[B1] - [BLOCKING] x\nb\n"


@pytest.mark.parametrize("reply,expected", [
    ("[B1] RESOLVED by hunk 2", {1: "RESOLVED"}),
    ("- [B1] RESOLVED", {1: "RESOLVED"}),
    ("1. [B1]: RESOLVED", {1: "RESOLVED"}),
    ("**[B1]** RESOLVED", {1: "RESOLVED"}),
    ("  * [B1] - RESOLVED", {1: "RESOLVED"}),
    ("[B1] — RESOLVED by hunk 2", {1: "RESOLVED"}),
    ("[B1] – UNRESOLVED", {1: "UNRESOLVED"}),
])
def test_match_restatements_accepts_envelope_variants(reply, expected):
    assert fidelity_delta.match_restatements(reply, 1) == expected


@pytest.mark.parametrize("reply,blockers", [
    ("- [BLOCKING] a.py — RESOLVED, RESOLVED, RESOLVED", 3),
    ("All three blockers are RESOLVED.", 3),
    ("[B1] RESOLVED\n[B2] RESOLVED", 3),
    ("[B0] RESOLVED\n[B1] RESOLVED", 1),
    ("[B1] RESOLVED\n[B2] RESOLVED", 1),
    ("[B1] RESOLVED\n[B1] UNRESOLVED", 1),
    ("B1: RESOLVED", 1),
    ("[B1] **RESOLVED**", 1),
    ("[B1]\nRESOLVED", 1),
    ("All of [B1] RESOLVED", 1),
    ("**[B1]:** RESOLVED", 1),
    ("None of [B1]-[B2] are RESOLVED", 2),
    ("[B10] RESOLVED\n[B11] RESOLVED\n[B12] RESOLVED", 12),
])
def test_match_restatements_declines_malformed_replies(reply, blockers):
    assert fidelity_delta.match_restatements(reply, blockers) is None


def test_match_restatements_same_status_repeat_accepted():
    reply = "[B1] RESOLVED\n- [B1] RESOLVED by hunk 2"
    assert fidelity_delta.match_restatements(reply, 1) == {1: "RESOLVED"}


def test_match_restatements_zero_blockers():
    result = fidelity_delta.match_restatements("READY\n", 0)
    assert result == {}
    assert result is not None
    assert fidelity_delta.match_restatements("[B1] RESOLVED\nREADY\n", 0) is None


# --- Phase 3: the anchor schema bumped with the per-arm version split ----------------

def test_old_schema_anchor_record_misses(tmp_path):
    state = str(tmp_path / "state")
    os.makedirs(state)
    doc = _record({"a.py": _fid("a")})
    assert fidelity_delta.SCHEMA_VERSION == 2
    doc["schema_version"] = 1
    with open(fidelity_delta.record_path(state, "s"), "w") as fh:
        json.dump(doc, fh)
    assert fidelity_delta.load_record(state, "s") is None
    doc["schema_version"] = fidelity_delta.SCHEMA_VERSION
    with open(fidelity_delta.record_path(state, "s"), "w") as fh:
        json.dump(doc, fh)
    assert fidelity_delta.load_record(state, "s") is not None


# --- Phase 4: a body-only remediation keeps the delta anchor -------------------------

COMMIT_SHA = "c" * 40
BODY_ONLY = "body-only"


def _outcome_fid(**over):
    """A fid dict in the shape the runner writes (runner.py top-level labels + rounds)."""
    fid = {"verdict_1": "NOT READY", "error_kind": None, "remediation_sha": None,
           "rounds_completed": 0, "rounds": [], "reviewed_tree": TREE,
           "plan_hash": PLAN_HASH, "diff_id": DIFF_ID}
    fid.update(over)
    return fid


def _run_outcome(tmp_path, fid, final_tree=TREE):
    """Write verdict 1 to the verdict file, then run _record_outcome. Returns (state, logs)."""
    with open(fidelity.verdict_path(99), "w") as fh:
        fh.write(NOT_READY_TEXT)
    state = _state_of(tmp_path)
    logs = []
    fidelity_delta._record_outcome(state, "s", fid, pr_number=99, run_id="run1",
                                   version=VERSION, diff=DIFF, final_tree=final_tree,
                                   log=logs.append)
    return state, logs


def _assert_cleared(state, logs, reason):
    assert not os.path.exists(fidelity_delta.record_path(state, "s")), logs
    assert any(f"delta record: cleared ({reason})" in ln for ln in logs), logs


def _assert_anchor_saved(state, logs):
    rec = fidelity_delta.load_record(state, "s")
    assert rec is not None, logs
    assert rec["anchor"]["verdict"] == "NOT READY"
    assert rec["anchor"]["findings"]
    return rec


def test_commit_remediation_same_tree_clears_anchor(tmp_path):
    fid = _outcome_fid(remediation_sha=COMMIT_SHA, rounds_completed=1,
                       rounds=[{"remediation_sha": COMMIT_SHA}])
    state, logs = _run_outcome(tmp_path, fid)
    _assert_cleared(state, logs, "remediated")


def test_tree_moved_clears_anchor(tmp_path):
    state, logs = _run_outcome(tmp_path, _outcome_fid(), final_tree=TREE2)
    _assert_cleared(state, logs, "tree-moved")


def test_body_only_remediation_keeps_anchor(tmp_path):
    fid = _outcome_fid(remediation_sha=BODY_ONLY, rounds_completed=1, verdict_2="READY",
                       rounds=[{"remediation_sha": BODY_ONLY}])
    state, logs = _run_outcome(tmp_path, fid)
    rec = _assert_anchor_saved(state, logs)
    assert "phase 2 helper missing" in rec["anchor"]["findings"]
    assert any("delta record: wrote anchor run1 (NOT READY)" in ln for ln in logs), logs


def test_body_only_then_tree_moved_clears_anchor(tmp_path):
    fid = _outcome_fid(remediation_sha=BODY_ONLY, rounds_completed=1, verdict_2="READY",
                       rounds=[{"remediation_sha": BODY_ONLY}])
    state, logs = _run_outcome(tmp_path, fid, final_tree=TREE2)
    _assert_cleared(state, logs, "tree-moved")


def test_mixed_rounds_clear_anchor(tmp_path):
    fid = _outcome_fid(remediation_sha=BODY_ONLY, rounds_completed=2,
                       rounds=[{"remediation_sha": COMMIT_SHA}, {"remediation_sha": BODY_ONLY}])
    state, logs = _run_outcome(tmp_path, fid)
    _assert_cleared(state, logs, "remediated")


def test_body_only_without_rounds_clears_anchor(tmp_path):
    fid = _outcome_fid(remediation_sha=BODY_ONLY, rounds_completed=1, rounds=[])
    state, logs = _run_outcome(tmp_path, fid)
    _assert_cleared(state, logs, "remediated")


def test_body_only_then_unlabelled_round_keeps_anchor(tmp_path):
    fid = _outcome_fid(remediation_sha=BODY_ONLY, rounds_completed=1,
                       rounds=[{"remediation_sha": BODY_ONLY}, {"remediation_sha": None}])
    state, logs = _run_outcome(tmp_path, fid)
    _assert_anchor_saved(state, logs)


def test_kept_scope_only_first_round_keeps_anchor(tmp_path):
    fid = _outcome_fid(remediation_sha=None, rounds_completed=1,
                       rounds=[{"remediation_sha": BODY_ONLY}])
    state, logs = _run_outcome(tmp_path, fid)
    _assert_anchor_saved(state, logs)


def test_commit_top_label_clears_body_only_rounds(tmp_path):
    fid = _outcome_fid(remediation_sha=COMMIT_SHA, rounds_completed=1,
                       rounds=[{"remediation_sha": BODY_ONLY}])
    state, logs = _run_outcome(tmp_path, fid)
    _assert_cleared(state, logs, "remediated")


def test_body_only_anchor_passes_eligibility(tmp_path):
    fid = _outcome_fid(remediation_sha=BODY_ONLY, rounds_completed=1, verdict_2="READY",
                       rounds=[{"remediation_sha": BODY_ONLY}])
    state, logs = _run_outcome(tmp_path, fid)
    rec = _assert_anchor_saved(state, logs)
    assert rec["anchor"]["diff_id"] == DIFF_ID
    terminal = fidelity.terminal_line("NOT READY", None, BODY_ONLY, "READY", TREE, 1)
    assert "(re-review)" in terminal
    sticky_fid = {"verdict_1": "NOT READY", "reviewed_tree": TREE, "error_kind": None}
    sticky = fidelity.compose_sticky(
        "rebased", "ci", sticky_fid, None, ["a", "b", "c", "d", "e"], "findings", terminal,
        diff_id=DIFF_ID, plan_hash=PLAN_HASH)
    anchor_ids = rec["anchor"]["per_file_ids"]
    current_ids = {**anchor_ids, "a.py": _fid("new a.py")}
    ctx, reason = fidelity_delta.eligibility(
        live=True, state_dir=state, record=rec, pr_number=99, version=VERSION,
        plan_hash=PLAN_HASH, diff_id="9" * 40, current_per_file_ids=current_ids,
        sticky_body=sticky, plan_text="## Phase 2 — X\na.py b.py\n\n## Phase 3 — Y\nnothing\n",
        current_diff=_world_diff({"a.py": 10, "b.py": 30}))
    assert reason is None
    assert ctx is not None
    assert ctx["delta_paths"] == ["a.py"]


# --- anchor reuse on a no-delta match --------------------------------------------------

@pytest.mark.parametrize("verdict", ["READY", "NOT READY"])
def test_eligibility_no_delta_returns_reuse_context(verdict):
    kw = _kw_no_delta()
    rec = copy.deepcopy(kw["record"])
    rec["anchor"]["verdict"] = verdict
    kw["record"] = rec
    kw["sticky_body"] = _sticky(verdict=verdict, diff_id=ANCHOR_DIFF_ID, plan_hash=PLAN_HASH)
    ctx, reason = fidelity_delta.eligibility(**kw)
    assert reason is None
    assert ctx["reuse"] is True
    assert ctx["anchor"]["verdict"] == verdict


class _NoLlm:
    """An LLM stub whose call raises, so a test proves the reuse path spends nothing."""

    def __init__(self):
        self.calls = 0

    def call_tooled(self, *a, **kw):
        self.calls += 1
        raise AssertionError("the anchor reuse must not call the reviewer")


def _run_reuse(tmp_path, monkeypatch, *, verdict="READY", file_text=READY_TEXT,
               stamp=TREE, findings=FINDINGS, record=None):
    """attempt() where the current diff equals the anchor diff (every per-file id matches)."""
    tmp_path = pathlib.Path(tmp_path)
    plan_bytes = PLAN_TEXT.encode()
    plan_file = tmp_path / "plan.md"
    plan_file.write_bytes(plan_bytes)
    plan_hash = hashlib.sha256(plan_bytes).hexdigest()
    state = str(tmp_path / "state")
    anchor_diff_id = fidelity.diff_patch_id(DIFF)
    if record is None:
        rec = _record(reviewcache.per_file_patch_ids(DIFF), plan_hash=plan_hash,
                      diff_id=anchor_diff_id, verdict=verdict, findings=findings)
        assert rec is not None
        assert fidelity_delta.save_record(state, "s", rec)
    else:
        os.makedirs(state, exist_ok=True)
        with open(fidelity_delta.record_path(state, "s"), "w") as fh:
            json.dump(record(plan_hash, anchor_diff_id), fh)
    vpath = str(tmp_path / "verdict-99.md")
    if file_text is not None:
        with open(vpath, "w") as fh:
            fh.write(file_text)
        if stamp:
            fidelity.record_reviewed_tree(vpath, stamp)
    monkeypatch.setattr(fidelity, "verdict_path", lambda pr: vpath)
    gh = RecordingGh(str(tmp_path), {"prior_sticky_body": _sticky(
        verdict=verdict, diff_id=anchor_diff_id, plan_hash=plan_hash)})
    plan_obj = types.SimpleNamespace(found=True, path=str(plan_file), auto_merge_false=False)
    llm = _NoLlm()
    logs = []
    out = fidelity_delta.attempt(
        llm, str(tmp_path / "out"), str(tmp_path), gh, plan_obj, DIFF, "body", 99,
        "dead" * 10, TREE, True, logs.append, state_dir=state, slug="s",
        plan_hash=plan_hash, diff_id=anchor_diff_id,
        cache_version=VERSION, phase4b_ran=False, review_findings="")
    return out, logs, llm, vpath, anchor_diff_id


@pytest.mark.usefixtures("git_shim")
def test_attempt_reuses_ready_anchor_without_llm(tmp_path, monkeypatch):
    out, logs, llm, _, diff_id = _run_reuse(tmp_path, monkeypatch)
    assert out == ("READY", "", {"carried_forward": True,
                                 "carry_reason": "anchor-per-file-match",
                                 "carried_from": "live-prior"}), logs
    assert llm.calls == 0
    assert (f"phase5.5 fidelity: review: carried forward (patch-id {diff_id[:12]}) "
            "(anchor-per-file-match: anchor live-prior; "
            "every per-file patch-id matches the anchor)") in logs


@pytest.mark.usefixtures("git_shim")
def test_attempt_reuses_not_ready_anchor_keeps_verdict_file(tmp_path, monkeypatch):
    two = "- [BLOCKING] a.py: one\n- [BLOCKING] b.py: two\n"
    text = "## 6d checks\n\n## FINDINGS\n" + two + "\nNOT READY\n"
    out, logs, llm, vpath, _ = _run_reuse(tmp_path, monkeypatch, verdict="NOT READY",
                                         file_text=text, findings=two)
    assert out is not None, logs
    assert out[0] == "NOT READY" and out[2]["carried_forward"] is True
    assert llm.calls == 0
    assert pathlib.Path(vpath).read_bytes() == (text + f"REVIEWED_TREE={TREE}\n").encode()


def _assert_reuse_declined(out, logs, llm, reason):
    assert out is None
    assert llm.calls == 0
    assert f"phase5.5 fidelity: delta declined ({reason})" in logs


@pytest.mark.usefixtures("git_shim")
def test_attempt_reuse_declines_stale_stamp(tmp_path, monkeypatch):
    out, logs, llm, _, _ = _run_reuse(tmp_path, monkeypatch, stamp=TREE2)
    _assert_reuse_declined(out, logs, llm, "reuse-verdict-stale")


@pytest.mark.usefixtures("git_shim")
def test_attempt_reuse_declines_missing_verdict_file(tmp_path, monkeypatch):
    out, logs, llm, _, _ = _run_reuse(tmp_path, monkeypatch, file_text=None)
    _assert_reuse_declined(out, logs, llm, "reuse-verdict-missing")


@pytest.mark.usefixtures("git_shim")
def test_attempt_reuse_declines_verdict_mismatch(tmp_path, monkeypatch):
    out, logs, llm, _, _ = _run_reuse(tmp_path, monkeypatch, verdict="NOT READY",
                                      file_text=READY_TEXT)
    _assert_reuse_declined(out, logs, llm, "reuse-verdict-mismatch")


@pytest.mark.usefixtures("git_shim")
def test_attempt_reuse_declines_not_ready_without_blockers(tmp_path, monkeypatch):
    text = "## 6d checks\n\n## FINDINGS\n- a.py: a note\n\nNOT READY\n"
    out, logs, llm, _, _ = _run_reuse(tmp_path, monkeypatch, verdict="NOT READY",
                                      file_text=text, findings="- a.py: a note\n")
    _assert_reuse_declined(out, logs, llm, "reuse-no-blockers")


@pytest.mark.parametrize("field,value,reason", [
    ("version", "w" * 64, "version-changed"),
    ("plan_hash", "c" * 64, "plan-changed"),
])
def test_identical_ids_still_decline_on_version_or_plan_change(field, value, reason):
    kw = _kw_no_delta()
    kw[field] = value
    assert fidelity_delta.eligibility(**kw) == (None, reason)


@pytest.mark.usefixtures("git_shim")
def test_identical_ids_missing_anchor_field_declines(tmp_path, monkeypatch):
    def _doc(plan_hash, anchor_diff_id):
        rec = _record(reviewcache.per_file_patch_ids(DIFF), plan_hash=plan_hash,
                      diff_id=anchor_diff_id, verdict="READY")
        del rec["anchor"]["reviewed_tree"]
        return rec

    out, logs, llm, _, _ = _run_reuse(tmp_path, monkeypatch, record=_doc)
    _assert_reuse_declined(out, logs, llm, "no-record")


# --- anchor reuse: record outcome, runner, sticky and review cache ---------------------

def _reuse_fid(**over):
    fid = {"verdict_1": "READY", "error_kind": None, "remediation_sha": None,
           "rounds_completed": 0, "rounds": [], "reviewed_tree": TREE,
           "plan_hash": PLAN_HASH, "diff_id": DIFF_ID, "carried_forward": True,
           "carry_reason": "anchor-per-file-match", "carried_from": "live-prior"}
    fid.update(over)
    return fid


def _seed_and_outcome(tmp_path, fid):
    state = _state_of(tmp_path)
    rec = _record({"a.py": _fid("a")})
    assert fidelity_delta.save_record(state, "s", rec)
    logs = []
    fidelity_delta.record_outcome(state, "s", fid, pr_number=99, run_id="run2",
                                  version=VERSION, diff=DIFF, final_tree=TREE,
                                  log=logs.append)
    return state, rec, logs


def test_record_outcome_after_reuse_clears_when_remediated(tmp_path):
    fid = _reuse_fid(remediation_sha="f" * 40, rounds_completed=1)
    state, _, logs = _seed_and_outcome(tmp_path, fid)
    assert not os.path.exists(fidelity_delta.record_path(state, "s"))
    assert any("delta record: cleared (remediated after anchor reuse)" in ln
               for ln in logs), logs


def test_record_outcome_after_reuse_keeps_record(tmp_path):
    state, rec, logs = _seed_and_outcome(tmp_path, _reuse_fid())
    assert fidelity_delta.load_record(state, "s") == rec
    assert any("delta record: kept (carried forward)" in ln for ln in logs), logs


_REUSE_INFO = {"carried_forward": True, "carry_reason": "anchor-per-file-match",
               "carried_from": "live-prior"}


@pytest.mark.usefixtures("git_shim")
def test_runner_reuse_sets_reused_from_and_sticky_line(tmp_path, monkeypatch):
    plan_hash = hashlib.sha256(b"# plan\n").hexdigest()
    sticky = _sticky(verdict="READY", diff_id=fidelity.diff_patch_id(DIFF),
                     plan_hash=plan_hash)
    monkeypatch.setattr(fidelity_delta, "attempt",
                        lambda *a, **kw: ("READY", "", dict(_REUSE_INFO)))
    p2 = []
    res, spawns, logs = _drive(tmp_path, prior_sticky=sticky, diff=DIFF_MOVED, tree=TREE2,
                               canned={"plan-fidelity-review": READY_TEXT}, purposes_out=p2)
    assert spawns == 0 and p2 == []
    assert res.reused_from["fidelity"] == "live-prior"
    assert res.fidelity["carry_reason"] == "anchor-per-file-match"
    assert res.fidelity["carried_from"] == "live-prior"
    verdict_lines = [ln for ln in logs if ln.startswith("phase5.5 fidelity: verdict=")]
    assert verdict_lines, logs
    assert not any("review_kind=delta" in ln for ln in verdict_lines)
    fid = res.fidelity
    body = fidelity.compose_sticky(
        "rebased", "ci", fid, None, ["a", "b", "c", "d", "e"], "findings",
        fidelity.terminal_line(fid.get("verdict_1"), None, None, None, None, 0),
        diff_id=fid.get("diff_id", ""), plan_hash=fid.get("plan_hash", ""),
        reused_from=res.reused_from)
    assert ("**Carried forward:** last full review reused; every changed file's "
            "patch-id matches the diff it judged") in body
    assert "**Reused from:** live-prior (fidelity)" in body


@pytest.mark.parametrize("reused", [True, False], ids=["reused-from-set", "reused-from-unset"])
def test_anchor_reuse_writes_no_review_cache_fidelity_arm(tmp_path, reused):
    from harness.state import TerminalState
    res = runner.RunResult(terminal=TerminalState.FAILED)
    res.pr_number = 99
    res.fidelity = {"verdict_1": "READY", "error_kind": None, "remediation_sha": None,
                    "rounds": [], "rounds_completed": 0, "reviewed_tree": TREE,
                    "diff_id": DIFF_ID, "plan_hash": PLAN_HASH, **_REUSE_INFO}
    prior = None
    if reused:
        res.reused_from["fidelity"] = "live-prior"
        prior_arm = reviewcache.vet_fidelity(
            {"verdict_1": "READY", "error_kind": None, "remediation_sha": None,
             "rounds": [], "rounds_completed": 0, "reviewed_tree": TREE,
             "diff_id": "3" * 40, "plan_hash": PLAN_HASH}, "live-prior")
        assert prior_arm
        prior = {"fidelity": prior_arm}
    key = reviewcache.make_key(diff_id=DIFF_ID, plan_hash=PLAN_HASH,
                               review_version="r" * 64, fidelity_version=VERSION,
                               pr_title="chore: t", file_list=["a.py"])
    cache_dir = str(tmp_path / "state")
    logs = []
    runner._write_review_cache(res, key, {"a.py": "1" * 40}, prior, cache_dir, "s",
                               str(tmp_path / "out" / "live-now"), {}, logs.append)
    written = reviewcache.load_record(cache_dir, "s")
    assert written is not None, logs
    assert not written.get("fidelity")
    assert any("fidelity=skipped" in ln for ln in logs), logs
