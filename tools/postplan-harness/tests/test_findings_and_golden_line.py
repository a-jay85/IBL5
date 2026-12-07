"""Findings post as one comment; unfixed findings upsert one issue; golden-change line."""
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import followcap
from harness.adapters.ghad import LiveGh, RecordingGh
from harness.state import Finding

SHA = "1" * 40


class _Recorder(LiveGh):
    """LiveGh whose gh calls are recorded instead of run."""

    def __init__(self, tmp_path):
        super().__init__(str(tmp_path / "out"), str(tmp_path), "my-branch")
        self.argvs = []

    def _gh(self, *args, input_text=None):
        self.argvs.append(args)
        if args[:2] == ("pr", "view"):
            return json.dumps({"comments": [], "reviews": []})
        return ""


def test_findings_post_as_one_comment_with_marker(tmp_path):
    gh = _Recorder(tmp_path)
    findings = [Finding("code-review", "A", "a.php", 3, "important body", 90, label="important"),
                Finding("code-review", "A", "a.php", 9, "other body", 85, label="pre-existing")]
    gh.post_review_findings(123, SHA, "Code review", findings, covers_head=True)
    review_posts = [a for a in gh.argvs if a[0] == "api" and any("reviews" in x for x in a)]
    comments = [a for a in gh.argvs if a[:3] == ("pr", "comment", "123")]
    assert review_posts == []
    assert len(comments) == 1
    body = comments[0][comments[0].index("--body") + 1]
    assert body.startswith("## Code review")
    assert body.endswith(f"<!-- reviewed-head: {SHA} -->")


def _unfixed_inputs(monkeypatch):
    monkeypatch.setattr(runner, "select_fidelity_verdict", lambda *a: ("READY", ""))
    return SimpleNamespace(fidelity_verdict=None, fidelity_verdict_2=None,
                           fidelity_tree_2=None, current_tree=None)


def test_unfixed_findings_upsert_one_issue(tmp_path, monkeypatch):
    live = _Recorder(tmp_path)
    store = followcap.MemoryStore()

    class Gh:
        def followup_upsert(self, title, body, label):
            return live._followup_upsert(store, title, body, label)

    inputs = _unfixed_inputs(monkeypatch)
    res = SimpleNamespace(findings=[Finding("code-review", "A", "a.php", 3, "first", 90)],
                          fidelity={}, pr_number=7)
    logs = []
    first = runner._file_unfixed_findings(Gh(), res, inputs, 7, logs.append)
    res.findings = [Finding("code-review", "A", "a.php", 3, "second", 90)]
    second = runner._file_unfixed_findings(Gh(), res, inputs, 7, logs.append)
    assert first is not None and second == first, logs
    issues = store.list_all()
    assert len(issues) == 1
    assert issues[0].title == "Unfixed review findings from PR #7"
    assert issues[0].body.startswith("https://github.com/a-jay85/IBL5/pull/7\n")
    assert "second" in issues[0].body and "first" not in issues[0].body
    assert "maintenance" in issues[0].labels


@pytest.mark.parametrize("prior", [3, 4])
def test_unfixed_findings_refresh_rollup_item(tmp_path, monkeypatch, prior):
    """3 prior issues: the upsert converts slot 3. 4: it appends to an existing roll-up."""
    url = "https://github.com/a-jay85/IBL5/pull/7"
    store = followcap.MemoryStore()
    for k in range(1, prior + 1):
        followcap.file_followup(store, "maintenance", f"prior {k}", f"{url}\n\nnote {k}\n")
    live = _Recorder(tmp_path)

    class Gh:
        def followup_upsert(self, title, body, label):
            return live._followup_upsert(store, title, body, label)

    inputs = _unfixed_inputs(monkeypatch)
    res = SimpleNamespace(findings=[Finding("code-review", "A", "a.php", 3, "first", 90)],
                          fidelity={}, pr_number=7)
    logs = []
    first = runner._file_unfixed_findings(Gh(), res, inputs, 7, logs.append)
    # An item after ours, and a ticked and closed roll-up, must both be handled.
    followcap.file_followup(store, "maintenance", "later", f"{url}\n\nlater note\n")
    rollup = next(i for i in store.issues if i.number == first)
    rollup.body = rollup.body.replace("- [ ] Unfixed", "- [x] Unfixed")
    rollup.state = "CLOSED"
    before = rollup.body
    res.findings = [Finding("code-review", "A", "a.php", 3, "second", 90)]
    second = runner._file_unfixed_findings(Gh(), res, inputs, 7, logs.append)

    assert first is not None and second == first, logs
    assert len(store.issues) == 3
    assert rollup.state == "OPEN"
    assert "- [ ] Unfixed review findings from PR #7\n" in rollup.body
    assert "second" in rollup.body and "first" not in rollup.body
    assert rollup.body == before.replace("- [x] Unfixed", "- [ ] Unfixed").replace(
        "first", "second")


def test_no_issue_when_all_fixed(monkeypatch):
    calls = []

    class Gh:
        def followup_upsert(self, *a):
            calls.append(a)

    res = SimpleNamespace(findings=[], fidelity={}, pr_number=7)
    assert runner._file_unfixed_findings(Gh(), res, _unfixed_inputs(monkeypatch), 7,
                                         lambda m: None) is None
    assert calls == []


def test_unfixed_items_keep_only_important_findings(monkeypatch):
    res = SimpleNamespace(findings=[
        Finding("code-review", "A", "a.php", 1, "real bug", 90, label="important"),
        Finding("code-review", "A", "a.php", 2, "style nit", 80, label="nit"),
        Finding("code-review", "A", "a.php", 3, "old bug", 85, label="pre-existing"),
        Finding("code-review", "A", "a.php", 4, "unlabeled bug", 85)],
        fidelity={}, pr_number=7)
    items = runner._unfixed_finding_items(res, _unfixed_inputs(monkeypatch))
    joined = "\n".join(items)
    assert "real bug" in joined and "unlabeled bug" in joined
    assert "style nit" not in joined and "old bug" not in joined


def test_no_issue_when_only_nits_left(monkeypatch):
    calls = []

    class Gh:
        def followup_upsert(self, *a):
            calls.append(a)

    res = SimpleNamespace(findings=[Finding("code-review", "A", "a.php", 2, "nit", 80,
                                            label="nit")], fidelity={}, pr_number=7)
    assert runner._file_unfixed_findings(Gh(), res, _unfixed_inputs(monkeypatch), 7,
                                         lambda m: None) is None
    assert calls == []


def test_unfixed_items_skip_unplanned_scope_fidelity(tmp_path, monkeypatch):
    verdict = tmp_path / "fidelity.md"
    verdict.write_text("VERDICT: NOT READY\n\n## FINDINGS\n\n"
                       "- [BLOCKING] [unplanned-scope] The PR edits `x.md`, which no phase lists.\n"
                       "- [BLOCKING] The PR drops the null check the plan asked for.\n"
                       "- [BLOCKING] Mentions [unplanned-scope] only in prose.\n")
    monkeypatch.setattr(runner, "select_fidelity_verdict", lambda *a: ("NOT READY", "first"))
    monkeypatch.setattr(runner.second_review, "selected_fidelity_path",
                        lambda *a: str(verdict))
    inputs = SimpleNamespace(fidelity_verdict=None, fidelity_verdict_2=None,
                             fidelity_tree_2=None, current_tree=None)
    res = SimpleNamespace(findings=[], fidelity={}, pr_number=7)
    items = runner._unfixed_finding_items(res, inputs)
    joined = "\n".join(items)
    assert "null check" in joined
    assert "only in prose" in joined
    assert "no phase lists" not in joined


class _BodyGh:
    def __init__(self, body=""):
        self.body = body
        self.edits = []

    def pr_body(self):
        return self.body

    def pr_edit_body(self, pr, body):
        self.edits.append((pr, body))


class _Git:
    def branch(self):
        return "my-branch"


def _golden_inputs(monkeypatch, *, golden, lift):
    monkeypatch.setattr(runner._armable_mod, "_golden_flags", lambda inp: (golden, False))
    monkeypatch.setattr(runner._armable_mod, "trace_pinned_lifts", lambda inp: lift)
    monkeypatch.setattr(runner._armable_mod, "parity_lane_lifts", lambda inp: False)
    return SimpleNamespace(plan_hold_triggers=())


def test_golden_line_written_on_lift(monkeypatch):
    inputs = _golden_inputs(monkeypatch, golden=True, lift=True)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is True
    assert len(gh.edits) == 1
    pr, body = gh.edits[0]
    assert pr == 5
    assert body.count("Golden-change:") == 1
    assert body == ("PR body\n\nGolden-change: trace-pinned evidence "
                    "engine/trace-evidence/my-branch.json\n")


def test_golden_line_from_trace_pinned_token_without_lift(monkeypatch):
    inputs = _golden_inputs(monkeypatch, golden=True, lift=False)
    inputs.plan_hold_triggers = ("trace-pinned",)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is True
    assert gh.edits == [(5, "PR body\n\nGolden-change: plan declares hold_trigger trace-pinned\n")]


def test_golden_line_absent_without_evidence(monkeypatch):
    inputs = _golden_inputs(monkeypatch, golden=True, lift=False)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is False
    assert gh.edits == []
