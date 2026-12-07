"""Finished-run CI logs: the ci-fix loop trims them, every other reader gets the full text."""
from __future__ import annotations

import os
import sys
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import cifix


def _row(step, text):
    return f"Meta checks\t{step}\t2026-12-07T00:00:00.0000000Z {text}"


# gh --log-failed shape measured on run 47831373449: every row tabbed, step UNKNOWN STEP.
FINISHED_BODY = "\n".join(
    [_row("UNKNOWN STEP", "##[group]Run actions/checkout@v4")]
    + [_row("UNKNOWN STEP", f"checkout line {i}") for i in range(50)]
    + [_row("UNKNOWN STEP", "##[group]Run bin/check-prose"),
       _row("UNKNOWN STEP", "##[error]prose tell found")]
) + "\n"

# Labeled steps; the second failed step sits past what trim_job_log keeps
# (first error at row 1, 504 rows, so the window ends at row 101).
META_BODY = "\n".join(
    [_row("Run bin/check-prose", "##[group]Run bin/check-prose"),
     _row("Run bin/check-prose", "##[error]prose tell found")]
    + [_row("Run bin/check-prose", f"filler {i}") for i in range(500)]
    + [_row("Run bin/check-docs", "##[group]Run bin/check-docs"),
       _row("Run bin/check-docs", "##[error]dead reference")]
) + "\n"


class _Gh:
    def __init__(self, body, job_body=""):
        self.body, self.job_body = body, job_body

    def run_log_failed(self, run_id, job_id, dest):
        with open(dest, "w") as fh:
            fh.write(self.body)
        return True

    def job_log(self, job_id, dest):
        with open(dest, "w") as fh:
            fh.write(self.job_body)
        return True


class _MetaGh(_Gh):
    def pr_checks_json(self, pr):
        return [{"name": cifix.META_CHECK_NAME,
                 "link": "https://github.com/a/b/actions/runs/900/job/9001"}]


def _fetch(gh, dest, **kw):
    ok, _ = runner._fetch_failed_log(gh, lambda m: None, 1, 2, str(dest),
                                     wait_left=0, run_started=time.time(), **kw)
    return ok


def test_finished_log_untouched_without_full_dest(tmp_path):
    dest = tmp_path / "Meta-checks.log"
    assert _fetch(_Gh(FINISHED_BODY), dest) is True
    assert dest.read_text() == FINISHED_BODY


def test_meta_skip_reads_full_log(tmp_path):
    res = types.SimpleNamespace(meta_check_failures=[{"name": "check-prose"}])
    verdict = runner._meta_check_skip(_MetaGh(META_BODY), 1, res, ["Meta checks"], str(tmp_path),
                                      log=lambda m: None, run_started=time.time())
    trimmed = cifix.trim_job_log(META_BODY)
    full_steps = cifix.meta_log_steps(META_BODY)
    # The fixture discriminates: trimming would lose a failed step and flip the verdict.
    assert "Run bin/check-docs" in full_steps
    assert "Run bin/check-docs" not in cifix.meta_log_steps(trimmed)
    assert cifix.attribute_meta_failure(trimmed, ["check-prose"]) == ["check-prose"]
    saved = (tmp_path / "ci-fix-meta-skip" / "Meta-checks.log").read_text()
    assert saved == META_BODY
    assert cifix.meta_log_steps(saved) == full_steps
    assert verdict == []


_RUN_REFUSAL = "run 1 is still in progress; logs will be available when it is complete\n"
# No `##[group]` here: a second trim would then drop the first header and hide itself.
_JOB_BODY = "setup line\n##[error]boom\n"


def _paths(tmp_path):
    return tmp_path / "Meta-checks.log", tmp_path / "Meta-checks.full.log"


def _fail_replace(monkeypatch):
    def boom(*a, **kw):
        raise OSError("replace failed")

    monkeypatch.setattr(runner.os, "replace", boom)


def test_finished_log_trimmed_and_full_kept(tmp_path):
    dest, full_dest = _paths(tmp_path)
    assert _fetch(_Gh(FINISHED_BODY), dest, full_dest=str(full_dest)) is True
    trimmed = dest.read_text()
    assert trimmed.splitlines()[0].startswith("(" + cifix.FINISHED_LOG_LABEL)
    assert "##[error]prose tell found" in trimmed
    assert "checkout line 0" not in trimmed
    assert full_dest.read_text() == FINISHED_BODY
    assert full_dest.parent == dest.parent


def test_in_progress_run_log_trimmed_once_no_full_copy(tmp_path):
    dest, full_dest = _paths(tmp_path)
    gh = _Gh(_RUN_REFUSAL, job_body=_JOB_BODY)
    assert _fetch(gh, dest, full_dest=str(full_dest)) is True
    text = dest.read_text()
    assert text.count("(raw jobs API log") == 1
    assert cifix.FINISHED_LOG_LABEL not in text
    assert not full_dest.exists()


def test_stale_full_log_removed_before_fetch(tmp_path):
    dest, full_dest = _paths(tmp_path)
    full_dest.write_text("stale\n")
    gh = _Gh(_RUN_REFUSAL, job_body=_JOB_BODY)
    assert _fetch(gh, dest, full_dest=str(full_dest)) is True
    assert not full_dest.exists()


def test_replace_failure_removes_full_copy(monkeypatch, tmp_path):
    dest, full_dest = _paths(tmp_path)
    _fail_replace(monkeypatch)
    assert _fetch(_Gh(FINISHED_BODY), dest, full_dest=str(full_dest)) is True
    assert not full_dest.exists()


def test_replace_failure_keeps_full_body_in_dest(monkeypatch, tmp_path):
    dest, full_dest = _paths(tmp_path)
    _fail_replace(monkeypatch)
    assert _fetch(_Gh(FINISHED_BODY), dest, full_dest=str(full_dest)) is True
    assert dest.read_text() == FINISHED_BODY


def test_empty_finished_log_not_split(tmp_path):
    dest, full_dest = _paths(tmp_path)
    assert _fetch(_Gh(""), dest, full_dest=str(full_dest)) is True
    assert dest.read_text() == ""
    assert not full_dest.exists()
