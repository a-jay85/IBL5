"""Tests for harness.adapters.llm.run_bounded — the typed-timeout wrapper over _run_reaped.

Run: python -m pytest tools/postplan-harness/tests/test_run_bounded.py -q
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import threading

from harness.adapters.llm import _LIVE_PGIDS, _group_gone, reap_live_groups, run_bounded
from harness.state import HarnessError


def _script(tmp_path, body):
    path = tmp_path / "child.sh"
    path.write_text(body)
    return str(path)


def test_run_bounded_timeout_raises_typed_error_and_reaps_group(tmp_path):
    script = _script(tmp_path, f"sleep 300 &\necho $! > {tmp_path}/grandchild.pid\nsleep 300\n")
    start = time.monotonic()
    with pytest.raises(HarnessError) as ei:
        run_bounded(["bash", script], step="probe", timeout=1, cwd=str(tmp_path))
    assert time.monotonic() - start < 15
    assert ei.value.kind == "subprocess-timeout"
    assert "probe" in ei.value.detail
    assert "1s" in ei.value.detail
    assert "child.sh" in ei.value.cmd
    grandchild = int((tmp_path / "grandchild.pid").read_text().strip())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(grandchild, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail("grandchild survived the process-group reap")


def test_run_bounded_success_returns_completed_process(tmp_path):
    cp = run_bounded(["printf", "ok"], step="probe", timeout=10, cwd=str(tmp_path))
    assert cp.returncode == 0
    assert cp.stdout == "ok"


def test_run_bounded_nonzero_rc_is_not_an_error(tmp_path):
    cp = run_bounded(["bash", "-c", "exit 2"], step="probe", timeout=10, cwd=str(tmp_path))
    assert cp.returncode == 2


def test_run_bounded_bytes_mode_preserves_crlf_and_invalid_utf8(tmp_path):
    script = _script(tmp_path, "printf 'a\\r\\nb\\xff\\n'\n")
    # run_bounded(text=False) returns the exact bytes, so CRLF and invalid UTF-8 survive.
    proc = run_bounded(["bash", script], step="probe", timeout=10, text=False)
    assert proc.stdout == b"a\r\nb\xff\n"


def _wait_for(path, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip():
            return int(path.read_text().strip())
        time.sleep(0.05)
    raise AssertionError(f"{path} never appeared")


def test_reap_live_groups_kills_inflight_child(tmp_path):
    pidfile = tmp_path / "child.pid"
    script = _script(tmp_path, f"echo $$ > {pidfile}\nsleep 300\n")
    t = threading.Thread(
        target=lambda: run_bounded(["bash", script], step="probe", timeout=60), daemon=True)
    t.start()
    pid = _wait_for(pidfile, 5)
    # The child can write its pidfile before the worker thread registers its pgid,
    # so wait for the registration before reaping.
    deadline = time.monotonic() + 5
    while pid not in _LIVE_PGIDS and time.monotonic() < deadline:
        time.sleep(0.01)
    reap_live_groups()
    t.join(10)
    assert not t.is_alive()
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def _probe_raising(monkeypatch, *errors):
    """Make each group probe raise the next error, the last one for ever."""
    left = list(errors)

    def killpg(pgid, sig):
        raise left.pop(0) if len(left) > 1 else left[0]
    monkeypatch.setattr(os, "killpg", killpg)


def test_group_gone_keeps_polling_past_a_permission_error(monkeypatch):
    # macOS raises EPERM for a moment after SIGKILL, until the dead members are reaped
    _probe_raising(monkeypatch, PermissionError(), PermissionError(), ProcessLookupError())
    assert _group_gone(12345, time.monotonic() + 5) is True


def test_group_gone_gives_up_at_the_deadline_on_a_lasting_permission_error(monkeypatch):
    _probe_raising(monkeypatch, PermissionError())
    assert _group_gone(12345, time.monotonic() + 0.05) is False


def test_live_pgid_discarded_after_return(tmp_path):
    run_bounded(["true"], step="probe", timeout=10)
    with pytest.raises(HarnessError):
        run_bounded(["sleep", "30"], step="probe", timeout=1)
    assert _LIVE_PGIDS == set()
