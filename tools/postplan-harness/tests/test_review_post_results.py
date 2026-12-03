"""Pins the posts ReviewPhase.run() makes, and proves post_results reproduces them.

Post-plan's pre-fire carry posts a carried review through ReviewPhase.post_results,
so that code must post exactly what a fresh run() posts for the same result.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.review import VERIFIER_PURPOSES, ReviewPhase
from harness.state import Classification, HarnessError, LlmCallRecord, PlanInfo, UsageLedger

META = {"number": 42, "headRefOid": "abc123def4567890abc123def4567890abc123de", "title": "feat: x", "body": ""}


class _Llm:
    """Serves canned data by purpose; a purpose mapped to None raises llm-invalid-output."""

    def __init__(self, canned: dict):
        self.canned = canned
        self.ledger = UsageLedger()

    def call(self, purpose, model, prompt, validate, max_retries=1, normalizer=None):
        data = self.canned[purpose]
        if data is None:
            raise HarnessError("llm-invalid-output", purpose)
        if normalizer is not None:
            data = normalizer(data)
        validate(data)
        self.ledger.add(LlmCallRecord(purpose=purpose, model=f"fixture:{model}"))
        return data

    def call_tooled(self, purpose, model, prompt, *, cwd, **kw):
        return self.canned[purpose]


class _CallGh:
    """Records every post call with its arguments, covers_head included."""

    def __init__(self):
        self.calls: list[tuple] = []

    def post_review_findings(self, pr, sha, title, findings, *, covers_head=False):
        self.calls.append(("findings", pr, sha, title,
                           tuple((f.path, f.line, f.label) for f in findings), covers_head))

    def post_review_summary(self, pr, title, body):
        self.calls.append(("summary", pr, title, body))


def _cls(**kw) -> Classification:
    c = Classification()
    c.has_php = False
    c.has_modified = True
    c.lines_php_changed = 0
    c.has_comments_in_diff = False
    c.non_code_only = False
    c.engine_only = False
    c.has_e2e_specs = False
    c.filtered_diff = ("diff --git a/ibl5/x.php b/ibl5/x.php\n--- a/ibl5/x.php\n+++ b/ibl5/x.php\n"
                       "@@ -1,1 +1,3 @@\n <?php\n+echo 1;\n+echo 2;\n")
    c.files = ["ibl5/x.php"]
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def _finding(line, body="real bug here", severity="important"):
    return {"path": "ibl5/x.php", "line": line, "body": body, "severity": severity}


def _verdicts(n):
    return json.dumps([{"n": i, "verdict": "real", "reason": "verified"} for i in range(1, n + 1)])


def _case(name):
    a, d, sec = [], [], []
    cls = _cls()
    if name == "code":
        a = [_finding(2), _finding(3, "second bug")]
    elif name == "degraded":
        a = None
        d = [_finding(2, "e2e bug")]
        cls = _cls(has_e2e_specs=True)
    elif name == "none":
        pass
    elif name == "security":
        cls = _cls(has_php=True)
        sec = [_finding(2, "xss here")]
    total = len(a or []) + len(d) + len(sec)
    canned = {p: _verdicts(total) for p in VERIFIER_PURPOSES}
    canned.update({"review-agent-a": a, "review-agent-d": d, "security-audit": sec})
    return cls, canned


EXPECTED = {
    "code": [
        ("findings", 42, "abc123def4567890abc123def4567890abc123de", "Code review",
         (("ibl5/x.php", 2, "important"), ("ibl5/x.php", 3, "important")), True),
    ],
    "degraded": [
        ("findings", 42, "abc123def4567890abc123def4567890abc123de", "Code review", (("ibl5/x.php", 2, "important"),), False),
    ],
    "none": [
        ("summary", 42, "Code review", "No issues found.\n\n<!-- reviewed-head: abc123def4567890abc123def4567890abc123de -->"),
    ],
    "security": [
        ("summary", 42, "Code review", "No issues found.\n\n<!-- reviewed-head: abc123def4567890abc123def4567890abc123de -->"),
        ("findings", 42, "abc123def4567890abc123def4567890abc123de", "Security audit", (("ibl5/x.php", 2, "important"),), False),
    ],
}

CASES = sorted(EXPECTED)


def _run(name, tmp_path):
    cls, canned = _case(name)
    gh = _CallGh()
    out = ReviewPhase(_Llm(canned), gh, worktree=str(tmp_path)).run(META, cls, PlanInfo())
    return gh, out


@pytest.mark.parametrize("name", CASES)
def test_run_posting_sequence_pinned(name, tmp_path):
    gh, _ = _run(name, tmp_path)
    assert gh.calls == EXPECTED[name]


@pytest.mark.parametrize("name", CASES)
def test_post_results_reproduces_run_calls(name, tmp_path):
    gh, (surviving, gates, _scored, degraded) = _run(name, tmp_path)
    fresh = _CallGh()
    phase = ReviewPhase(_Llm({}), fresh, worktree=str(tmp_path))
    phase.post_results(META, surviving, bool(gates["security"]), degraded)
    assert fresh.calls == gh.calls
    assert fresh.calls == EXPECTED[name]
