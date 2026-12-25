"""Plan-guard hold gaps (backlog#2426): sibling plan files and killed runs."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import runner
from harness import plan_guard
from harness.planfile import blind_is_clean, locate_plan, plan_candidates
from test_plan_guard import ORIGINAL, Seat, _call

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLUG = "my-slug"
EDITED = ORIGINAL.replace(b"test_old_name", b"test_new_name")


@pytest.fixture
def box(tmp_path):
    plans, state = tmp_path / "plans", tmp_path / "state"
    plans.mkdir()
    lines: list[str] = []

    def seat(effect=None, *, blind=False, **kw):
        s = Seat(effect)
        path = None if blind else locate_plan(SLUG, plans_dir=str(plans)).path
        plan_guard.install(s, path, slug=SLUG, state_dir=str(state), log=lines.append,
                           candidates=lambda: plan_candidates(SLUG, str(plans)), **kw)
        return s

    def recover(llm=None):
        return plan_guard.recover(llm or SimpleNamespace(), str(state), SLUG,
                                  lambda: plan_candidates(SLUG, str(plans)))

    return SimpleNamespace(
        plans=plans, state=state, lines=lines, seat=seat, recover=recover,
        plan=plans / f"{SLUG}.md", marker=state / "plan-guard" / f"{SLUG}.inflight.json",
        record=lambda key="": plan_guard.persisted_reasons(str(state), SLUG, key),
        copies=lambda: sorted(p.read_bytes() for p in plans.glob("*.agent-edit-*")))


class Killed(BaseException):
    """Stands in for the SIGTERM handler's os._exit."""


def _kinds(seat):
    return [e.kind for e in plan_guard._events(seat)]


# ---- gap 1: every file the next run could pick

def test_new_variant_is_set_aside_and_held(box):
    box.plan.write_bytes(ORIGINAL)
    seat = box.seat(lambda: (box.plans / f"{SLUG}-1.md").write_bytes(EDITED))
    _call(seat, purpose="gatefix")
    assert _kinds(seat) == ["set-aside"]
    assert locate_plan(SLUG, plans_dir=str(box.plans)).path == str(box.plan)
    assert box.copies() == [EDITED]


def test_unselected_variant_edit_is_restored(box):
    box.plan.write_bytes(ORIGINAL)
    (box.plans / f"{SLUG}-2.md").write_bytes(b"two\n")
    seat = box.seat(lambda: box.plan.write_bytes(EDITED))
    _call(seat, purpose="gatefix")
    assert _kinds(seat) == ["restored"]
    assert box.plan.read_bytes() == ORIGINAL and box.copies() == [EDITED]


def test_deleted_plan_is_written_back(box):
    box.plan.write_bytes(ORIGINAL)
    seat = box.seat(box.plan.unlink)
    _call(seat)
    assert box.plan.read_bytes() == ORIGINAL
    assert _kinds(seat) == ["restored"] and box.copies() == []


@pytest.mark.parametrize("name", [f"{SLUG}.md", f"{SLUG}-3.md", f"plan-{SLUG}.md"])
def test_plan_blind_run_holds_a_created_plan(box, name):
    seat = box.seat(lambda: (box.plans / name).write_bytes(EDITED), blind=True)
    _call(seat)
    assert _kinds(seat) == ["set-aside"]
    assert blind_is_clean(SLUG, str(box.plans))


@pytest.mark.parametrize("name", [f"{SLUG}-shared-context.md", f"{SLUG}-1b.md",
                                  f"{SLUG}1.md", f"plan-{SLUG}.md"])
def test_other_names_are_left_alone(box, name):
    """A drift name belongs to another branch while this branch has its own plan."""
    box.plan.write_bytes(ORIGINAL)
    seat = box.seat(lambda: (box.plans / name).write_bytes(EDITED))
    _call(seat)
    assert _kinds(seat) == []
    assert (box.plans / name).read_bytes() == EDITED


def test_symlinked_plan_keeps_its_link(box):
    real = box.plans / "real.txt"
    real.write_bytes(ORIGINAL)
    box.plan.symlink_to(real)
    seat = box.seat(lambda: box.plan.write_bytes(EDITED))
    _call(seat)
    assert _kinds(seat) == ["restored"]
    assert box.plan.is_symlink() and real.read_bytes() == ORIGINAL
    assert box.copies() == [EDITED]


def test_failed_move_keeps_the_edit(box, monkeypatch):
    box.plan.write_bytes(ORIGINAL)
    seat = box.seat(lambda: box.plan.write_bytes(EDITED))

    def no_rename(*_a):
        raise PermissionError("no")

    monkeypatch.setattr(plan_guard.os, "rename", no_rename)
    _call(seat)
    assert _kinds(seat) == ["restore-failed"]
    assert box.plan.read_bytes() == EDITED


# ---- gap 2: a killed run

CHILD_WAIT = 120  # seconds; a loaded machine can take over 20 just to start Python

DRIVER = """
import os, sys, time
sys.path.insert(0, {harness!r})
import runner
from harness import plan_guard
from harness.planfile import plan_candidates

class Seat:
    def call_tooled(self, purpose, model, prompt, **kw):
        if {edit!r}:
            open({plan!r}, "wb").write({edited!r})
        open({ready!r}, "w").close()
        time.sleep(600)

seat = Seat()
plan_guard.install(seat, {plan!r}, slug={slug!r}, state_dir={state!r},
                   candidates=lambda: plan_candidates({slug!r}, {plans!r}))
runner._active_llm = seat
runner._install_sigterm_handler()
seat.call_tooled("gatefix", "opus", "p", allowed_tools=("Edit",), denied_tools=())
"""


def _kill_mid_call(box, tmp_path, sig, edit=True):
    box.plan.write_bytes(ORIGINAL)
    ready, driver = tmp_path / "ready", tmp_path / "driver.py"
    driver.write_text(DRIVER.format(harness=HARNESS, edit=edit, plan=str(box.plan), slug=SLUG,
                                    edited=EDITED, ready=str(ready), state=str(box.state),
                                    plans=str(box.plans)))
    env = {k: v for k, v in os.environ.items() if k != "POST_PLAN_RUN_LOG"}
    proc = subprocess.Popen([sys.executable, str(driver)], cwd=str(tmp_path), env=env)
    try:
        deadline = time.monotonic() + CHILD_WAIT
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists()
        proc.send_signal(sig)
        proc.wait(timeout=CHILD_WAIT)
    finally:
        proc.kill()
        proc.wait()


def test_sigterm_restores_and_records(box, tmp_path):
    _kill_mid_call(box, tmp_path, signal.SIGTERM)
    assert box.plan.read_bytes() == ORIGINAL and box.copies() == [EDITED]
    assert box.record() == (plan_guard.hold_reason("gatefix", "restored"),)
    assert not box.marker.exists()


def test_sigterm_without_an_edit_leaves_no_hold(box, tmp_path):
    _kill_mid_call(box, tmp_path, signal.SIGTERM, edit=False)
    assert box.record() == () and not box.marker.exists()


def test_sigkill_is_recovered_by_the_next_run(box, tmp_path):
    _kill_mid_call(box, tmp_path, signal.SIGKILL)
    assert box.plan.read_bytes() == EDITED and box.record() == ()
    (event,) = box.recover()
    assert event.reason == plan_guard.hold_reason("gatefix", "restored")
    assert box.plan.read_bytes() == ORIGINAL and box.copies() == [EDITED]
    assert box.record() == (event.reason,) and not box.marker.exists()
    assert box.recover() == ()


def test_sigkill_without_an_edit_recovers_clean(box, tmp_path):
    _kill_mid_call(box, tmp_path, signal.SIGKILL, edit=False)
    assert box.recover() == () and box.record() == () and not box.marker.exists()


@pytest.mark.parametrize("text", ["", "{not json", "[]", '{"purpose": "x", "files": {"a": 1}}'])
def test_corrupt_marker_holds(box, text):
    box.marker.parent.mkdir(parents=True)
    box.marker.write_text(text)
    (event,) = box.recover()
    assert event.kind == "marker-unreadable" and box.record() == (event.reason,)
    assert box.recover() == ()


def test_kill_between_the_record_and_the_restore_still_holds(box, monkeypatch):
    box.plan.write_bytes(ORIGINAL)
    seat = box.seat(lambda: box.plan.write_bytes(EDITED))

    def die(*_a):
        raise Killed

    monkeypatch.setattr(plan_guard, "_put_back", die)
    with pytest.raises(Killed):
        _call(seat)
    assert box.record() == (plan_guard.hold_reason("ci-fix", "restored"),)
    assert box.marker.exists()


@pytest.mark.parametrize("moved", [False, True])
def test_signal_during_the_restore_finishes_it(box, monkeypatch, moved):
    """The handler never returns, so the interrupted restore stops where it was."""
    box.plan.write_bytes(ORIGINAL)
    seat = box.seat(lambda: box.plan.write_bytes(EDITED))
    real, fired = os.rename, []

    def rename(src, dst):
        if fired:
            return real(src, dst)
        fired.append(1)
        if moved:
            real(src, dst)
        plan_guard.settle(seat)
        raise Killed

    monkeypatch.setattr(plan_guard.os, "rename", rename)
    with pytest.raises(Killed):
        _call(seat)
    assert box.plan.read_bytes() == ORIGINAL and box.copies() == [EDITED]
    assert plan_guard.hold_reason("ci-fix", "restored") in box.record()


def test_unwritable_marker_holds_and_still_calls(box):
    box.plan.write_bytes(ORIGINAL)
    box.state.write_text("a file where the state folder goes")
    seat = box.seat()
    assert _call(seat) == "ok" and seat.calls == 1
    assert _kinds(seat) == ["marker-failed"]


def test_recovered_event_holds_the_next_run(box):
    event = plan_guard.GuardEvent("ci-fix", "restored", "r")
    seat = box.seat(blind=True, recovered=(event,))
    assert plan_guard.hold_reasons(seat) == ("r",) and plan_guard.cifix_stop(seat) == "r"


def test_run_recovers_before_it_picks_the_plan(box, tmp_path, monkeypatch):
    """The killed run's variant must be gone when run() chooses its plan."""
    box.plan.write_bytes(ORIGINAL)
    before = plan_guard.take_snapshot(str(box.plan), lambda: plan_candidates(SLUG, str(box.plans)))
    assert plan_guard._write_marker(str(box.state), SLUG, "gatefix", before)
    (box.plans / f"{SLUG}-1.md").write_bytes(EDITED)
    fake = lambda *a, **k: SimpleNamespace(branch=lambda: SLUG)
    for name in ("LiveGit", "RecordingGh", "LiveVerify", "LiveProbe"):
        monkeypatch.setattr(runner, name, fake)
    monkeypatch.setattr(runner.usage_pause, "dedupe_on_resume", lambda gh, *a: gh)
    monkeypatch.setattr(runner, "_active_git", None)
    picked = []

    def pick(slug, **kw):
        picked.append(locate_plan(slug, **kw).path)
        raise Killed

    monkeypatch.setattr(runner, "locate_plan", pick)
    with pytest.raises(Killed):
        runner.run(None, str(tmp_path / "out"), SimpleNamespace(ledger=None), mode="isolated",
                   worktree=str(tmp_path), plans_dir=str(box.plans), state_dir=str(box.state))
    assert picked == [str(box.plan)]
    assert box.record() == (plan_guard.hold_reason("gatefix", "set-aside"),)
