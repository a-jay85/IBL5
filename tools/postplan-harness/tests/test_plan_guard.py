"""Plan-file guard (backlog#2424): a write-capable seat cannot change the plan file."""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import plan_guard

ORIGINAL = b"# Plan\n\n| 1 | row | CLI-executable | post-impl | `test_old_name` |\n"
WRITE_TOOLS = ("Read", "Edit", "Bash")


class Seat:
    def __init__(self, effect=None):
        self.effect = effect
        self.calls = 0

    def call_tooled(self, purpose, model, prompt, *, allowed_tools=(),
                    denied_tools=("Bash", "Agent"), **kw):
        self.calls += 1
        if self.effect:
            self.effect()
        return "ok"


def _setup(tmp_path, effect_for):
    """(plan, seat, audit_dir, log lines) with the guard installed on the seat.
    `effect_for` builds the seat's side effect from the plan path."""
    plan = tmp_path / "plan.md"
    plan.write_bytes(ORIGINAL)
    seat = Seat(effect_for(plan))
    lines: list[str] = []
    audit = tmp_path / "audit"
    plan_guard.install(seat, str(plan), audit_dir=str(audit), log=lines.append)
    return plan, seat, audit, lines


def _rewrite(plan):
    return lambda: plan.write_bytes(ORIGINAL.replace(b"test_old_name", b"test_new_name"))


def _call(seat, purpose="ci-fix", tools=WRITE_TOOLS):
    return seat.call_tooled(purpose, "opus", "prompt", allowed_tools=tools, denied_tools=())


def test_restores_edited_plan_byte_for_byte(tmp_path):
    plan, seat, audit, lines = _setup(tmp_path, _rewrite)
    assert _call(seat) == "ok"
    assert plan.read_bytes() == ORIGINAL
    assert [e.kind for e in plan_guard._events(seat)] == ["restored"]
    assert "stale plan-checks row" in " ".join(plan_guard.hold_reasons(seat))
    assert b"test_new_name" in (audit / "ci-fix-1.edited.md").read_bytes()
    assert "plan-guard: ci-fix -> restored" in lines


def test_unchanged_plan_passes_through(tmp_path):
    plan, seat, audit, _ = _setup(tmp_path, lambda plan: None)
    assert _call(seat) == "ok"
    assert plan_guard._events(seat) == []
    assert plan_guard.hold_reasons(seat) == ()
    assert not audit.exists()


def test_restore_failure_records_hold(tmp_path):
    def to_directory(plan):
        def effect():
            plan.unlink()
            plan.mkdir()
        return effect

    _, seat, _, _ = _setup(tmp_path, to_directory)
    _call(seat)
    assert [e.kind for e in plan_guard._events(seat)] == ["restore-failed"]
    assert "could not restore it" in plan_guard.hold_reasons(seat)[0]


def test_snapshot_failure_records_hold(tmp_path):
    plan = tmp_path / "plan.md"
    plan.mkdir()
    seat = Seat()
    plan_guard.install(seat, str(plan))
    assert _call(seat) == "ok"
    assert seat.calls == 1
    assert [e.kind for e in plan_guard._events(seat)] == ["snapshot-failed"]


def test_restore_runs_when_call_raises(tmp_path):
    def edit_then_raise(plan):
        def effect():
            _rewrite(plan)()
            raise RuntimeError("seat died")
        return effect

    plan, seat, _, _ = _setup(tmp_path, edit_then_raise)
    with pytest.raises(RuntimeError, match="seat died"):
        _call(seat)
    assert plan.read_bytes() == ORIGINAL
    assert [e.kind for e in plan_guard._events(seat)] == ["restored"]


def test_other_write_seat_gets_generic_reason(tmp_path):
    plan, seat, _, _ = _setup(tmp_path, _rewrite)
    _call(seat, purpose="gatefix", tools=("Read", "Write", "Edit"))
    assert plan.read_bytes() == ORIGINAL
    (reason,) = plan_guard.hold_reasons(seat)
    assert "gatefix edited the plan file; the harness restored it" in reason
    assert "ci-fix" not in reason


def test_read_only_seat_skips_snapshot(tmp_path):
    plan = tmp_path / "plan.md"
    plan.mkdir()
    seat = Seat()
    plan_guard.install(seat, str(plan))
    assert _call(seat, purpose="slim-review", tools=("Read", "Grep")) == "ok"
    assert plan_guard._events(seat) == []


def test_blocker_that_raises_holds():
    gh = SimpleNamespace()

    def blockers():
        raise KeyError("boom")

    plan_guard.guard_arming(gh, blockers)
    (reason,) = plan_guard.arm_blockers(gh)
    assert "the plan-guard check failed (KeyError)" in reason


def test_unreadable_record_holds(tmp_path):
    record = tmp_path / "plan-guard" / "my-slug.json"
    record.parent.mkdir()
    record.write_text("{not json")
    (reason,) = plan_guard.persisted_reasons(str(tmp_path), "my-slug", "k")
    assert "hold record" in reason and "unreadable" in reason


def _reanchor_setup(tmp_path):
    from test_plan_reanchor import make_repo, reanchored_row7
    wt, plan, before = make_repo(tmp_path)
    after = reanchored_row7(before)
    seat = Seat(lambda: plan.write_bytes(after))
    plan_guard.install(seat, str(plan), audit_dir=str(tmp_path / "audit"), worktree=str(wt))
    return plan, seat, before, after


def test_cifix_guard_keeps_accepted_reanchor(tmp_path):
    plan, seat, _before, after = _reanchor_setup(tmp_path)
    assert _call(seat) == "ok"
    assert plan.read_bytes() == after
    assert plan_guard._events(seat) == []
    assert not plan_guard.hold_reasons(seat)
    assert plan_guard.take_reanchored(seat) == ["7"]
    assert plan_guard.take_reanchored(seat) == []


def test_non_cifix_purpose_restores_reanchor_edit(tmp_path):
    plan, seat, before, _after = _reanchor_setup(tmp_path)
    assert _call(seat, purpose="gatefix") == "ok"
    assert plan.read_bytes() == before
    assert [e.kind for e in plan_guard._events(seat)] == ["restored"]
    assert plan_guard.take_reanchored(seat) == []
