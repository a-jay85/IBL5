"""The PR body length guard: `harness.body_cap.fit_body` and the small `gh` adapter that calls it.

The 416-key, 31-file fixture mirrors the run whose body GitHub rejected. Each test that needs an
oversize body asserts the size first, so a shrunken fixture fails loudly instead of passing empty.
"""
from __future__ import annotations

import os
import subprocess

import pytest

from harness import body_cap, manual_testing
from harness import removed_guards as rg
from harness.state import HarnessError

REASON_60 = "r" * 60


def _rows(n_keys: int = 416, n_files: int = 31, snippet_len: int = 90) -> list[tuple]:
    rows = []
    for i in range(n_keys):
        f = i * n_files // n_keys  # consecutive keys share a file, exactly n_files files
        path = f"ibl5/classes/Module{f:02d}/SomeFile{f:02d}.php"
        rows.append((f"guard-call@{path}#{i:08x}", path, "guard-call", "s" * snippet_len))
    return rows


def _keys(rows) -> list[str]:
    return [r[0] for r in rows]


def _body(rows, reasons: dict, head: str = "## Summary\nx\n") -> str:
    return rg.upsert_block(head, rg.render_block(rows, reasons))


def test_416_row_fixture_fits_compact_with_identical_verdicts():
    rows = _rows()
    body = _body(rows, {})
    assert body_cap.body_size(body) > body_cap.GITHUB_BODY_LIMIT
    assert len({r[1] for r in rows}) == 31
    fitted, stage = body_cap.fit_body(body)
    assert stage == "compact"
    assert body_cap.body_size(fitted) <= body_cap.BODY_CAP_BYTES
    assert rg.classify_body(fitted, _keys(rows)) == rg.classify_body(body, _keys(rows))
    assert rg.classify_body(fitted, []) == rg.classify_body(body, [])


def test_compact_one_missing_reason_holds():
    rows = _rows()
    keys = _keys(rows)
    missing = keys[200]
    body = _body(rows, {k: REASON_60 for k in keys if k != missing})
    assert body_cap.body_size(body) > body_cap.GITHUB_BODY_LIMIT
    fitted, stage = body_cap.fit_body(body)
    assert stage == "compact"
    assert rg.classify_body(fitted, keys) == [f"removed-guards:UNFILLED:{missing}"]
    assert rg.classify_body(fitted, []) == [f"removed-guards:UNFILLED:{missing}"]


def test_compact_all_reasons_clears_like_full():
    rows = _rows()
    keys = _keys(rows)
    body = _body(rows, {k: REASON_60 for k in keys})
    assert body_cap.body_size(body) > body_cap.GITHUB_BODY_LIMIT
    fitted, stage = body_cap.fit_body(body)
    assert stage == "compact"
    for flagged in (keys, []):
        assert rg.classify_body(body, flagged) == []
        assert rg.classify_body(fitted, flagged) == []


def test_below_cap_body_is_byte_identical():
    small = _body(_rows(n_keys=2, n_files=1), {})
    assert rg.BEGIN in small
    for body in (small, "## Summary\r\nno block here\r\n"):
        fitted, stage = body_cap.fit_body(body)
        assert stage == "none"
        assert fitted == body


def test_overflow_holds_with_and_without_keys():
    rows = _rows()
    keys = _keys(rows)
    padding = "p" * 32_000
    head = f"## Summary\nx\n\n<!-- plan-checks:begin -->\n{padding}\n<!-- plan-checks:end -->\n"
    body = _body(rows, {k: REASON_60 for k in keys}, head)
    assert body_cap.body_size(body) > body_cap.GITHUB_BODY_LIMIT
    assert body_cap.body_size(rg.compact_body(body)) > body_cap.BODY_CAP_BYTES
    fitted, stage = body_cap.fit_body(body)
    assert stage == "overflow"
    assert body_cap.body_size(fitted) <= body_cap.BODY_CAP_BYTES
    assert rg.classify_body(fitted, keys) == ["removed-guards:MALFORMED"]
    assert rg.classify_body(fitted, []) == ["removed-guards:MALFORMED"]


@pytest.mark.parametrize("stage_wanted,reason,padding", [("compact", "", 0), ("overflow", REASON_60, 32_000)])
def test_fit_leaves_bytes_outside_block_identical(stage_wanted, reason, padding):
    rows = _rows()
    head = ("## Summary\r\nfirst line\r\n\r\n## Manual Testing\r\n- [ ] click the thing\r\n\r\n"
            "Depends-on: #1\r\n<!-- gate-backtest:begin -->\r\nbacktest\r\n<!-- gate-backtest:end -->\r\n"
            + "p" * padding + "\n")
    tail = "\n\nMerge danger: TWO-WAY\r\n"
    body = head + rg.render_block(rows, {k: reason for k in _keys(rows)}) + tail
    assert body_cap.body_size(body) > body_cap.GITHUB_BODY_LIMIT
    fitted, stage = body_cap.fit_body(body)
    assert stage == stage_wanted
    assert fitted.split(rg.BEGIN)[0] == body.split(rg.BEGIN)[0]
    assert fitted.split(rg.END)[1] == body.split(rg.END)[1]


def test_over_cap_without_block_raises_named_error():
    no_markers = "z" * 70_000
    two_begins = f"{rg.BEGIN}\n" + _body(_rows(), {})
    assert body_cap.body_size(two_begins) > body_cap.BODY_CAP_BYTES
    for body in (no_markers, two_begins):
        with pytest.raises(HarnessError) as exc:
            body_cap.fit_body(body)
        assert exc.value.kind == "pr-body-too-long"


def test_full_body_file_is_gitignored():
    harness_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.normpath(os.path.join(harness_root, "out", "live-test-run", rg.FULL_BODY_FILE))
    proc = subprocess.run(["git", "-C", harness_root, "check-ignore", "-q", path], capture_output=True)
    assert proc.returncode == 0, path


def test_manual_testing_edit_fits_body(monkeypatch):
    sent = {}

    def fake_run(cmd, **kwargs):
        sent["cmd"], sent["input"] = cmd, kwargs.get("input")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(manual_testing.subprocess, "run", fake_run)
    body = _body(_rows(), {})
    assert body_cap.body_size(body) > body_cap.GITHUB_BODY_LIMIT
    manual_testing._GhShim(1).pr_edit_body(1, body)
    assert sent["cmd"][:3] == ["gh", "pr", "edit"]
    assert body_cap.body_size(sent["input"]) <= body_cap.BODY_CAP_BYTES
    assert sent["input"] == body_cap.fit_body(body)[0]
