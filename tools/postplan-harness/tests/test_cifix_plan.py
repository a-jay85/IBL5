"""Phase 7 plan guard: snapshot, restore, crash recovery and the row-edit proof."""
from __future__ import annotations

import hashlib
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import cifix_plan, mutation_repair  # noqa: E402
from harness.mutations import MutationReport, MutationResult  # noqa: E402
from harness.state import HarnessError  # noqa: E402

FENCE = "`" * 3
SLUG = "demo"


def _logger():
    lines: list[str] = []
    return lines, lines.append


# ---------------------------------------------------------------------------
# snapshot / restore / recover
# ---------------------------------------------------------------------------

def _plan_file(tmp_path, text="# Plan\n\nbody\n"):
    p = tmp_path / "plan.md"
    p.write_text(text)
    return p


def test_restore_changed_plan_restores_bytes_and_keeps_fixer_copy(tmp_path):
    plan = _plan_file(tmp_path)
    before = plan.read_bytes()
    state, fix_dir = tmp_path / "state", tmp_path / "fix"
    lines, log = _logger()
    guard = cifix_plan.snapshot(str(plan), str(state), SLUG, log)
    assert guard.sha256 == hashlib.sha256(before).hexdigest()
    assert os.path.exists(guard.sidecar) and os.path.exists(guard.orig_path)
    plan.write_text("# Plan\n\nfixer edit\n")
    got = cifix_plan.restore(guard, str(fix_dir), log)
    assert got == str(fix_dir / cifix_plan.FIXER_COPY)
    assert plan.read_bytes() == before
    assert (fix_dir / cifix_plan.FIXER_COPY).read_text() == "# Plan\n\nfixer edit\n"
    assert not os.path.exists(guard.sidecar)
    assert not os.path.exists(guard.orig_path)
    assert any("plan file restored" in ln for ln in lines)


def test_restore_unchanged_plan_returns_none_and_clears_sidecar(tmp_path):
    plan = _plan_file(tmp_path)
    before = plan.read_bytes()
    state, fix_dir = tmp_path / "state", tmp_path / "fix"
    guard = cifix_plan.snapshot(str(plan), str(state), SLUG, None)
    assert cifix_plan.restore(guard, str(fix_dir), None) is None
    assert plan.read_bytes() == before
    assert not os.path.exists(guard.sidecar)
    assert not os.path.exists(guard.orig_path)
    assert not (fix_dir / cifix_plan.FIXER_COPY).exists()
    assert cifix_plan.restore(None, str(fix_dir), None) is None


def test_snapshot_returns_none_without_plan_or_state(tmp_path):
    plan = _plan_file(tmp_path)
    assert cifix_plan.snapshot("", str(tmp_path / "s"), SLUG, None) is None
    assert cifix_plan.snapshot(str(plan), "", SLUG, None) is None
    assert cifix_plan.snapshot(str(tmp_path / "missing.md"), str(tmp_path / "s"), SLUG, None) is None


def test_snapshot_recovers_leftover_sidecar_first(tmp_path):
    plan = _plan_file(tmp_path, "# Plan\n\noriginal\n")
    old = plan.read_bytes()
    state = tmp_path / "state"
    cifix_plan.snapshot(str(plan), str(state), SLUG, None)
    # A crashed run left its sidecar behind and the fixer's edit on disk.
    plan.write_text("# Plan\n\ncrashed fixer edit\n")
    guard = cifix_plan.snapshot(str(plan), str(state), SLUG, None)
    assert guard.sha256 == hashlib.sha256(old).hexdigest()
    assert plan.read_bytes() == old


def test_recover_restores_crashed_edit_and_keeps_discarded_copy(tmp_path):
    plan = _plan_file(tmp_path, "# Plan\n\noriginal\n")
    old = plan.read_bytes()
    state = tmp_path / "state"
    guard = cifix_plan.snapshot(str(plan), str(state), SLUG, None)
    plan.write_text("# Plan\n\ncrashed fixer edit\n")
    lines, log = _logger()
    discarded = cifix_plan.recover(str(state), SLUG, log)
    assert plan.read_bytes() == old
    assert discarded is not None and ".ci-fix-plan.discarded-" in discarded
    assert open(discarded).read() == "# Plan\n\ncrashed fixer edit\n"
    assert not os.path.exists(guard.sidecar)
    assert not os.path.exists(guard.orig_path)
    assert any("reverted unproven ci-fix plan edit" in ln for ln in lines)
    # Idempotent: nothing left to recover.
    assert cifix_plan.recover(str(state), SLUG, log) is None
    assert plan.read_bytes() == old
    assert cifix_plan.recover("", SLUG, log) is None


def test_recover_corrupt_sidecar_raises(tmp_path):
    plan = _plan_file(tmp_path)
    before = plan.read_bytes()
    state = tmp_path / "state"
    state.mkdir()
    sidecar, _ = cifix_plan._paths(str(state), SLUG)
    with open(sidecar, "w") as fh:
        fh.write('{"plan_path":')
    with pytest.raises(HarnessError) as exc:
        cifix_plan.recover(str(state), SLUG, None)
    assert exc.value.kind == cifix_plan.RESTORE_FAILED
    assert plan.read_bytes() == before
    assert os.path.exists(sidecar)


def test_recover_sidecar_with_wrong_sha_raises(tmp_path):
    plan = _plan_file(tmp_path)
    state = tmp_path / "state"
    guard = cifix_plan.snapshot(str(plan), str(state), SLUG, None)
    meta = json.load(open(guard.sidecar))
    meta["sha256"] = "0" * 64
    json.dump(meta, open(guard.sidecar, "w"))
    with pytest.raises(HarnessError) as exc:
        cifix_plan.recover(str(state), SLUG, None)
    assert exc.value.kind == cifix_plan.RESTORE_FAILED


def test_read_row_note(tmp_path):
    assert cifix_plan.read_row_note(str(tmp_path)) == ""
    assert cifix_plan.read_row_note("") == ""
    (tmp_path / cifix_plan.ROW_NOTE).write_text("  row 7 needs match: x  \n")
    assert cifix_plan.read_row_note(str(tmp_path)) == "row 7 needs match: x"


# ---------------------------------------------------------------------------
# judge_edit, over the real grammar owner
# ---------------------------------------------------------------------------

NAMES = ("a", "b", "c", "d")
SOURCE = "".join(f"def f_{n}(total_{n}, used):\n    return total_{n} - used\n\n" for n in NAMES)


def _old(n):
    return f"return {n} - used"


def _new(n):
    return f"return total_{n} - used"


def _block(row, match, replace, file="calc.py"):
    return (f"{FENCE}mutation\nrow: {row}\nfile: {file}\nmatch: {match}\n"
            f"replace: {replace}\ncheck: true\n{FENCE}\n")


def _plan_text(matches: dict, *, replaces: dict | None = None, prose="Prose line here."):
    replaces = replaces or {}
    rows = sorted(matches)
    matrix = "".join(f"| {r} | x | CLI-executable | post-impl | `false` |\n" for r in rows)
    blocks = [_block(r, matches[r], replaces.get(r, f"return total_{NAMES[r - 1]} + used"))
              for r in rows]
    return ("# Fixture plan\n\n" + prose + "\n\n## Verification Matrix\n\n"
            "| # | What to verify | Test type | Timing | Test file / location |\n"
            "|---|---------------|-----------|--------|---------------------|\n"
            f"{matrix}\n## Executable Mutations\n\n" + "\n".join(blocks))


class _Git:
    def __init__(self, root):
        self.root = root

    def diff_vs_base(self, base=None):
        return ""

    def read_worktree_file(self, path):
        try:
            return (self.root / path).read_text()
        except OSError:
            return None


def _stale_line(row):
    return f"row {row} NOT-APPLIED — match occurs 0 times in calc.py (need exactly 1)"


def _report(*, tripped=(), held=(), stale=(), tree_suspect=False):
    results = tuple(MutationResult(r, "TRIPPED", "check failed") for r in tripped)
    results += tuple(MutationResult(r, "HELD", "still passed") for r in held)
    results += tuple(MutationResult(r, "NOT-APPLIED", "match occurs 0 times") for r in stale)
    holding = tuple(f"row {r} HELD — true still exited 0 under mutation" for r in held)
    holding += tuple(_stale_line(r) for r in stale)
    return MutationReport(True, results, holding, tree_suspect)


def _setup(tmp_path, old_matches, fixer_text):
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "calc.py").write_text(SOURCE)
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_text(old_matches))
    fix_dir = tmp_path / "fix"
    fix_dir.mkdir()
    fixer = fix_dir / cifix_plan.FIXER_COPY
    fixer.write_text(fixer_text)
    return wt, plan, fixer, fix_dir


def _checker(before, after):
    calls = []

    def check(path, remaining):
        calls.append((path, remaining))
        return before if len(calls) == 1 else after
    return check, calls


def _judge(wt, plan, fixer, fix_dir, check):
    return cifix_plan.judge_edit(str(plan), str(fixer), worktree=str(wt), git=_Git(wt),
                                 mutation_check=check, deadline=10_000.0,
                                 out_dir=str(fix_dir), now=lambda: 1_000.0)


OLD_ONE = {1: _old("a")}
NEW_ONE = {1: _new("a")}


def test_judge_match_only_repair_publishes_with_record(tmp_path):
    wt, plan, fixer, fix_dir = _setup(tmp_path, OLD_ONE, _plan_text(NEW_ONE))
    orig = plan.read_bytes()
    check, calls = _checker(_report(stale=(1,)), _report(tripped=(1,)))
    got = _judge(wt, plan, fixer, fix_dir, check)
    assert (got.action, got.reason) == ("publish", "proven")
    assert got.record["row_repairs"] == [{"row": "1", "file": "calc.py",
                                          "old_match": _old("a"), "new_match": _new("a")}]
    assert got.record["plan_sha256"] == hashlib.sha256(orig).hexdigest()
    assert got.record["plan_sha256"] != hashlib.sha256(fixer.read_bytes()).hexdigest()
    copy = str(fix_dir / cifix_plan.REPAIRED_COPY)
    assert got.record["repaired_plan"] == copy
    assert open(copy, "rb").read() == fixer.read_bytes()
    assert [c[0] for c in calls] == [str(plan), copy]
    assert "--- plan.md" in got.diff and "+++ plan-fixer.md" in got.diff
    assert str(tmp_path) not in got.diff
    assert (fix_dir / cifix_plan.EDIT_DIFF).read_text() == got.diff
    assert plan.read_bytes() == orig


def test_judge_refuses_without_mutation_check(tmp_path):
    wt, plan, fixer, fix_dir = _setup(tmp_path, OLD_ONE, _plan_text(NEW_ONE))
    got = _judge(wt, plan, fixer, fix_dir, None)
    assert (got.action, got.reason, got.record) == ("hold", "mutation-unproven", {})
    assert got.diff


def test_judge_refuses_replace_change(tmp_path):
    # PR 4477 row-20 shape: the fixer rewrote `replace: return 0` to `replace: exit 0`.
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "gate.sh").write_text("#!/bin/bash\nif true; then\n  return 0\nfi\n")
    plan = tmp_path / "plan.md"
    old_block = _block(20, "  return 0", "return 0", file="gate.sh")
    new_block = _block(20, "  return 0", "exit 0", file="gate.sh")
    head = ("# Fixture plan\n\n## Verification Matrix\n\n"
            "| # | What to verify | Test type | Timing | Test file / location |\n"
            "|---|---------------|-----------|--------|---------------------|\n"
            "| 20 | x | CLI-executable | post-impl | `false` |\n\n## Executable Mutations\n\n")
    plan.write_text(head + old_block)
    fix_dir = tmp_path / "fix"
    fix_dir.mkdir()
    fixer = fix_dir / cifix_plan.FIXER_COPY
    fixer.write_text(head + new_block)
    check, calls = _checker(_report(stale=(20,)), _report(tripped=(20,)))
    got = _judge(wt, plan, fixer, fix_dir, check)
    assert got.action == "hold"
    assert got.reason.startswith("validate:"), got.reason
    assert "replace-changed row 20" in got.reason
    assert calls == []


def test_judge_refuses_match_plus_prose_edit(tmp_path):
    fixer_text = _plan_text(NEW_ONE, prose="Prose line hare.")
    wt, plan, fixer, fix_dir = _setup(tmp_path, OLD_ONE, fixer_text)
    check, calls = _checker(_report(stale=(1,)), _report(tripped=(1,)))
    got = _judge(wt, plan, fixer, fix_dir, check)
    assert (got.action, got.reason) == ("hold", "non-match-edit")
    assert calls == []


def test_judge_refuses_prose_only_edit(tmp_path):
    wt, plan, fixer, fix_dir = _setup(tmp_path, OLD_ONE, _plan_text(OLD_ONE, prose="Other."))
    check, calls = _checker(_report(stale=(1,)), _report(tripped=(1,)))
    got = _judge(wt, plan, fixer, fix_dir, check)
    assert (got.action, got.reason) == ("hold", "non-match-edit")


def test_judge_refuses_row_not_stale(tmp_path):
    wt, plan, fixer, fix_dir = _setup(tmp_path, OLD_ONE, _plan_text(NEW_ONE))
    check, calls = _checker(_report(tripped=(1,)), _report(tripped=(1,)))
    got = _judge(wt, plan, fixer, fix_dir, check)
    assert (got.action, got.reason) == ("hold", "row-not-stale")
    assert len(calls) == 1


def test_judge_refuses_when_repaired_row_still_held(tmp_path):
    wt, plan, fixer, fix_dir = _setup(tmp_path, OLD_ONE, _plan_text(NEW_ONE))
    check, calls = _checker(_report(stale=(1,)), _report(held=(1,)))
    got = _judge(wt, plan, fixer, fix_dir, check)
    assert (got.action, got.reason) == ("hold", "mutation-unproven")
    assert len(calls) == 2


def test_judge_refuses_tree_suspect_before_run(tmp_path):
    wt, plan, fixer, fix_dir = _setup(tmp_path, OLD_ONE, _plan_text(NEW_ONE))
    check, _ = _checker(_report(stale=(1,), tree_suspect=True), _report(tripped=(1,)))
    got = _judge(wt, plan, fixer, fix_dir, check)
    assert (got.action, got.reason) == ("hold", "tree-suspect")


def test_judge_refuses_more_than_max_rows(tmp_path):
    cap = mutation_repair.MAX_ROWS
    assert cap + 1 <= len(NAMES)
    all_rows = range(1, cap + 2)
    old = {r: _old(NAMES[r - 1]) for r in all_rows}
    over = {r: _new(NAMES[r - 1]) for r in all_rows}
    wt, plan, fixer, fix_dir = _setup(tmp_path, old, _plan_text(over))
    check, calls = _checker(_report(stale=tuple(all_rows)), _report(tripped=tuple(all_rows)))
    got = _judge(wt, plan, fixer, fix_dir, check)
    assert (got.action, got.reason) == ("hold", "too-many-rows")
    assert calls == []

    # Exactly MAX_ROWS stale rows that all trip publish.
    at_cap = dict(old)
    at_cap.update({r: _new(NAMES[r - 1]) for r in range(1, cap + 1)})
    fixer.write_text(_plan_text(at_cap))
    stale = tuple(range(1, cap + 1))
    check, calls = _checker(_report(stale=stale), _report(tripped=stale))
    got = _judge(wt, plan, fixer, fix_dir, check)
    assert (got.action, got.reason) == ("publish", "proven")
    assert [r["row"] for r in got.record["row_repairs"]] == [str(r) for r in stale]


class _LocateSentinel(Exception):
    pass


def test_live_run_recovers_plan_before_locate_plan(tmp_path, monkeypatch):
    import runner
    import harness.conflict as conflict_mod
    from types import SimpleNamespace

    plan = tmp_path / "plans" / "demo.md"
    plan.parent.mkdir()
    plan.write_text("# plan\noriginal\n")
    orig = plan.read_bytes()
    state = tmp_path / "state"
    cifix_plan.snapshot(str(plan), str(state), "demo", None)
    plan.write_text("# plan\ncrashed ci-fix edit\n")   # a crashed attempt left this

    seen: list[bytes] = []

    def fake_locate(slug, **kw):
        seen.append(plan.read_bytes())
        raise _LocateSentinel()

    saved_git = runner._active_git
    monkeypatch.setattr(runner, "LiveGit", lambda *a, **kw: SimpleNamespace(branch=lambda: "demo"))
    monkeypatch.setattr(conflict_mod, "purge_autoresolved_list", lambda slug: None)
    monkeypatch.setattr(runner.usage_pause, "dedupe_on_resume", lambda gh, wt, out: gh)
    monkeypatch.setattr(runner, "LiveVerify", lambda wt: None)
    monkeypatch.setattr(runner, "locate_plan", fake_locate)
    try:
        with pytest.raises(_LocateSentinel):
            runner._run_pass(None, str(tmp_path / "out"), SimpleNamespace(ledger=None),
                             mode="dry", worktree=str(tmp_path), live=False,
                             state_dir=str(state), probe=object())
    finally:
        runner._active_git = saved_git
    assert seen == [orig]
    assert plan.read_bytes() == orig
    assert not os.path.exists(state / "demo.ci-fix-plan.json")
