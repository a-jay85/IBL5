"""PR body snapshot, restore and warning helpers in fix_round (backlog#2092)."""
from __future__ import annotations

from harness import fix_round
from harness.state import HarnessError


class _BodyGh:
    def __init__(self, body="orig", raise_on_read=None, raise_on_edit=None):
        self.body, self.edits = body, []
        self.raise_on_read, self.raise_on_edit = raise_on_read, raise_on_edit

    def pr_body_fresh(self):
        if self.raise_on_read is not None:
            raise self.raise_on_read
        return self.body

    def pr_edit_body(self, pr, body):
        if self.raise_on_edit is not None:
            raise self.raise_on_edit
        self.edits.append((pr, body))
        self.body = body


def _restore(gh, snap, tmp_path, logs=None):
    log = [] if logs is None else logs
    return fix_round.restore_pr_body(gh, 7, snap, out_dir=str(tmp_path), log=log.append)


def _record(reason="write-failed", restored=False):
    return {"status": "rejected", "reason": "new-finding", "items": [],
            "pr_body": {"restored": restored, "reason": reason}}


def test_snapshot_pr_body_empty_returns_blank():
    assert fix_round.snapshot_pr_body(_BodyGh(body="   "), 7, lambda _m: None) == ""


def test_snapshot_pr_body_read_error_returns_blank():
    gh = _BodyGh(raise_on_read=OSError("boom"))
    assert fix_round.snapshot_pr_body(gh, 7, lambda _m: None) == ""


def test_restore_pr_body_without_snapshot_writes_nothing(tmp_path):
    gh = _BodyGh(body="orig")
    assert _restore(gh, "", tmp_path)["reason"] == "no-snapshot"
    assert gh.edits == []


def test_restore_pr_body_unreadable_current_writes_nothing(tmp_path):
    gh = _BodyGh(body="")
    assert _restore(gh, "orig", tmp_path)["reason"] == "read-failed"
    assert gh.edits == []


def test_restore_pr_body_unchanged_writes_nothing(tmp_path):
    gh = _BodyGh(body="orig")
    assert _restore(gh, "orig", tmp_path)["reason"] == "unchanged"
    assert gh.edits == []
    assert not (tmp_path / "fix-round-discarded-body.md").exists()


def test_restore_pr_body_writes_snapshot(tmp_path):
    gh = _BodyGh(body="stale claim")
    assert _restore(gh, "orig", tmp_path) == {"restored": True, "reason": "restored"}
    assert gh.edits == [(7, "orig")]


def test_restore_pr_body_saves_discarded_text(tmp_path):
    _restore(_BodyGh(body="stale claim"), "orig", tmp_path)
    assert (tmp_path / "fix-round-discarded-body.md").read_text() == "stale claim"


def test_restore_pr_body_save_failure_writes_nothing(tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    gh = _BodyGh(body="owner edit")
    result = _restore(gh, "orig", blocker / "run")
    assert result == {"restored": False, "reason": "save-failed"}
    assert gh.edits == []
    rows = fix_round.digest_rows(_record(reason=result["reason"]))
    assert any("PR body not restored (save-failed)" in row for row in rows)


def test_restore_pr_body_write_failure_reports(tmp_path):
    gh = _BodyGh(body="stale claim", raise_on_edit=HarnessError("gh", "edit failed"))
    logs: list = []
    assert _restore(gh, "orig", tmp_path, logs) == {"restored": False, "reason": "write-failed"}
    assert any("restore FAILED" in line for line in logs)


def test_digest_rows_flags_unrestored_pr_body():
    rows = fix_round.digest_rows(_record())
    assert any("PR body not restored (write-failed)" in row for row in rows)


def test_digest_rows_silent_when_pr_body_restored():
    rows = fix_round.digest_rows(_record(reason="restored", restored=True))
    assert not any("PR body not restored" in row for row in rows)


def test_digest_rows_flags_round_two_unrestored_pr_body():
    rec2 = fix_round.with_rounds({"status": "accepted", "sha": "abc", "items": []}, _record())
    rows = fix_round.digest_rows(rec2)
    assert any("PR body not restored (write-failed)" in row for row in rows)


def test_summary_line_flags_unrestored_pr_body():
    assert "PR body not restored (write-failed)" in fix_round.summary_line(_record())
