"""The PR body length guard: `harness.body_cap.fit_body` and the small `gh` adapter that calls it."""
from __future__ import annotations

import os
import subprocess

import pytest

from harness import body_cap, manual_testing
from harness.state import HarnessError


def test_below_cap_body_is_byte_identical():
    for body in ("## Summary\nx\n", "## Summary\r\nno block here\r\n", "y" * body_cap.BODY_CAP_BYTES):
        fitted, stage = body_cap.fit_body(body)
        assert stage == "none"
        assert fitted == body


def test_over_cap_raises_named_error():
    for body in ("z" * 70_000, "z" * (body_cap.BODY_CAP_BYTES + 1), "\u00e9" * 40_000):
        assert body_cap.body_size(body) > body_cap.BODY_CAP_BYTES
        with pytest.raises(HarnessError) as exc:
            body_cap.fit_body(body)
        assert exc.value.kind == "pr-body-too-long"


def test_full_body_file_is_gitignored():
    harness_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.normpath(os.path.join(harness_root, "out", "live-test-run", body_cap.FULL_BODY_FILE))
    proc = subprocess.run(["git", "-C", harness_root, "check-ignore", "-q", path], capture_output=True)
    assert proc.returncode == 0, path


def test_manual_testing_edit_refuses_oversize_body(monkeypatch):
    sent = []
    monkeypatch.setattr(manual_testing.subprocess, "run", lambda cmd, **kw: sent.append(cmd))
    with pytest.raises(HarnessError):
        manual_testing._GhShim(1).pr_edit_body(1, "z" * 70_000)
    assert sent == []
