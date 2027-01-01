"""Findings post as one comment; unfixed findings upsert one issue; golden-change line."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import followcap, jsb_proof, planfile
from harness.adapters.ghad import LiveGh, RecordingGh
from harness.state import Finding

SHA = "1" * 40
REPO_ROOT = Path(__file__).resolve().parents[3]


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
    return SimpleNamespace(current_tree=None)


def test_unfixed_findings_upsert_one_issue(tmp_path, monkeypatch):
    live = _Recorder(tmp_path)
    store = followcap.MemoryStore()

    class Gh:
        def followup_upsert(self, title, body, label):
            return live._followup_upsert(store, title, body, label)

    inputs = _unfixed_inputs(monkeypatch)
    res = SimpleNamespace(findings=[], pr_number=7,
                          slim_review={"important": ["`a.php:3` first"], "nits": []})
    logs = []
    first = runner._file_unfixed_findings(Gh(), res, inputs, 7, logs.append)
    res.slim_review = {"important": ["`a.php:3` second"], "nits": []}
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
    res = SimpleNamespace(findings=[], pr_number=7,
                          slim_review={"important": ["`a.php:3` first"], "nits": []})
    logs = []
    first = runner._file_unfixed_findings(Gh(), res, inputs, 7, logs.append)
    # An item after ours, and a ticked and closed roll-up, must both be handled.
    followcap.file_followup(store, "maintenance", "later", f"{url}\n\nlater note\n")
    rollup = next(i for i in store.issues if i.number == first)
    rollup.body = rollup.body.replace("- [ ] Unfixed", "- [x] Unfixed")
    rollup.state = "CLOSED"
    before = rollup.body
    res.slim_review = {"important": ["`a.php:3` second"], "nits": []}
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

    res = SimpleNamespace(findings=[], pr_number=7, slim_review={})
    assert runner._file_unfixed_findings(Gh(), res, _unfixed_inputs(monkeypatch), 7,
                                         lambda m: None) is None
    assert calls == []


def test_unfixed_items_keep_only_important_findings(monkeypatch):
    res = SimpleNamespace(findings=[], pr_number=7, slim_review={
        "important": ["`a.php:1` real bug", "`a.php:4` second bug"],
        "nits": ["`a.php:2` style nit"]})
    items = runner._unfixed_finding_items(res, _unfixed_inputs(monkeypatch))
    joined = "\n".join(items)
    assert "real bug" in joined and "second bug" in joined
    assert "style nit" not in joined


def test_no_issue_when_only_nits_left(monkeypatch):
    calls = []

    class Gh:
        def followup_upsert(self, *a):
            calls.append(a)

    res = SimpleNamespace(findings=[Finding("code-review", "A", "a.php", 2, "nit", 80,
                                            label="nit")], pr_number=7,
                          slim_review={"important": [], "nits": ["`a.php:2` nit"]})
    assert runner._file_unfixed_findings(Gh(), res, _unfixed_inputs(monkeypatch), 7,
                                         lambda m: None) is None
    assert calls == []


def _jsb_res(state, *important):
    """A run whose record carries the jsb-native line. `jsb_proof` stays None because the
    second review path adds that line from its own check."""
    result = SimpleNamespace(state=state, patch_key="a" * 40, reason="x")
    rec = {"verdict": "READY", "important": list(important), "nits": [], "degraded": ""}
    return SimpleNamespace(findings=[], pr_number=7, jsb_proof=None,
                           slim_review=jsb_proof.apply_hold(rec, result))


class _UpsertLog:
    def __init__(self):
        self.calls = []

    def followup_upsert(self, title, body, label):
        self.calls.append((title, body, label))
        return 41


@pytest.mark.parametrize("state", ["pending", "could-not-run"])
def test_waiting_jsb_check_still_holds_the_merge(state):
    assert runner._slim_hold(None, 7, _jsb_res(state), lambda m: None) is True


@pytest.mark.parametrize("state", ["pending", "could-not-run"])
def test_waiting_jsb_check_files_no_issue(state):
    gh = _UpsertLog()
    assert runner._file_unfixed_findings(gh, _jsb_res(state), None, 7, lambda m: None) is None
    assert gh.calls == []


@pytest.mark.parametrize("state", ["pending", "could-not-run"])
def test_real_finding_beside_a_waiting_jsb_check_files_alone(state):
    gh = _UpsertLog()
    res = _jsb_res(state, "`a.php:3` real bug")
    assert runner._file_unfixed_findings(gh, res, None, 7, lambda m: None) == 41
    assert len(gh.calls) == 1
    body = gh.calls[0][1]
    assert "- `a.php:3` real bug\n" in body
    assert "jsb-native tests not green" not in body


@pytest.mark.parametrize("state", ["failed", "missing-job", "malformed-marker"])
def test_settled_jsb_answer_still_files(state):
    gh = _UpsertLog()
    assert runner._file_unfixed_findings(gh, _jsb_res(state), None, 7, lambda m: None) == 41
    assert f"- jsb-native tests not green: {state} on aaaaaaaaaaaa (x)." in gh.calls[0][1]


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
    inputs.legacy_golden_token = "trace-pinned"
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is True
    assert gh.edits == [(5, "PR body\n\nGolden-change: plan declares hold_trigger trace-pinned\n")]


def test_golden_line_absent_without_evidence(monkeypatch):
    inputs = _golden_inputs(monkeypatch, golden=True, lift=False)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is False
    assert gh.edits == []


def _plan_inputs(monkeypatch, plan_text, *, golden=True, lift=False, parity=False):
    """Inputs built from plan text the way runner.run builds them, read with getattr so the
    same body works before and after the old `hold_trigger` reader left the harness."""
    monkeypatch.setattr(runner._armable_mod, "_golden_flags", lambda inp: (golden, False))
    monkeypatch.setattr(runner._armable_mod, "trace_pinned_lifts", lambda inp: lift)
    monkeypatch.setattr(runner._armable_mod, "parity_lane_lifts", lambda inp: parity)
    info = planfile.locate_plan("my-branch", content_override=plan_text)
    return SimpleNamespace(
        plan_hold_triggers=getattr(info, "hold_triggers", ()),
        golden_change=getattr(info, "golden_change", ""),
        legacy_golden_token=getattr(info, "legacy_golden_token", ""),
    )


@pytest.mark.parametrize("token", ["golden-snapshot", "golden-new", "trace-pinned"])
def test_golden_line_from_each_legacy_token_in_plan_text(monkeypatch, token):
    plan = f"---\nimpl_model: opus\nhold_trigger: {token}\n---\n# Plan\n"
    inputs = _plan_inputs(monkeypatch, plan)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is True
    assert gh.edits == [(5, f"PR body\n\nGolden-change: plan declares hold_trigger {token}\n")]


def test_golden_line_absent_without_any_declaration(monkeypatch):
    inputs = _plan_inputs(monkeypatch, "---\nimpl_model: opus\n---\n# Plan\n")
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is False
    assert gh.edits == []


GC_REASON = "regenerated the box-score golden after the rounding fix"


def test_golden_line_copies_golden_change_reason(monkeypatch):
    plan = f"---\nimpl_model: opus\ngolden_change: {GC_REASON}\n---\n# Plan\n"
    inputs = _plan_inputs(monkeypatch, plan)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is True
    assert gh.edits == [(5, f"PR body\n\nGolden-change: {GC_REASON}\n")]
    # The plan's reason wins over a parity-lane lift.
    inputs = _plan_inputs(monkeypatch, plan, parity=True)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is True
    assert gh.edits == [(5, f"PR body\n\nGolden-change: {GC_REASON}\n")]


def test_golden_change_key_without_golden_diff_writes_nothing(monkeypatch):
    plan = f"---\ngolden_change: {GC_REASON}\n---\n# Plan\n"
    inputs = _plan_inputs(monkeypatch, plan, golden=False)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is False
    assert gh.edits == []


def test_empty_golden_change_falls_back_then_writes_nothing(monkeypatch):
    plan = "---\ngolden_change:\n---\n# Plan\n"
    inputs = _plan_inputs(monkeypatch, plan, parity=True)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is True
    assert gh.edits == [(5, "PR body\n\nGolden-change: JSB parity lane branch my-branch\n")]
    inputs = _plan_inputs(monkeypatch, plan)
    gh = _BodyGh("PR body\n")
    assert runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None) is False
    assert gh.edits == []


def _shell_guard(body):
    """The Meta checks Golden-change guard's own verdict on a PR body: "" means it passes."""
    files = json.dumps([{"filename": "engine/internal/sim/testdata/golden.json", "status": "modified"}])
    return subprocess.run(
        ["bash", "-c", 'source "$1"; pr_golden_reason_hold "$2" "$3"', "_",
         str(REPO_ROOT / "bin" / "lib" / "pr-armable.sh"), files, body],
        capture_output=True, text=True, check=True).stdout.strip()


def _written(monkeypatch, value, **kw):
    """The body written for a plan whose `golden_change:` is `value`, or None when none was."""
    inputs = _plan_inputs(monkeypatch, f"---\ngolden_change: {value}\n---\n# Plan\n", **kw)
    gh = _BodyGh("PR body\n")
    wrote = runner._write_golden_change_line(gh, _Git(), inputs, 5, lambda m: None)
    assert wrote is bool(gh.edits)
    if not wrote:
        assert runner._golden_change_reason(inputs, "my-branch") is None
        return None
    return gh.edits[0][1]


TRACE_LINE = "Golden-change: trace-pinned evidence engine/trace-evidence/my-branch.json"
PARITY_LINE = "Golden-change: JSB parity lane branch my-branch"


def test_short_golden_change_falls_back_to_trace_evidence(monkeypatch):
    body = _written(monkeypatch, "port fix", lift=True, parity=True)
    assert body == f"PR body\n\n{TRACE_LINE}\n"
    assert _shell_guard(body) == ""


@pytest.mark.parametrize("marker", [">", "|", ">-", "|-", ">+", "|+", "|2-", ">  # why it moved"])
def test_block_marker_golden_change_falls_back_to_parity_lane(monkeypatch, marker):
    body = _written(monkeypatch, marker, parity=True)
    assert body == f"PR body\n\n{PARITY_LINE}\n"
    assert _shell_guard(body) == ""


def test_short_golden_change_falls_back_to_legacy_token(monkeypatch):
    body = _written(monkeypatch, "port fix\nhold_trigger: golden-new")
    assert body == "PR body\n\nGolden-change: plan declares hold_trigger golden-new\n"
    assert _shell_guard(body) == ""


@pytest.mark.parametrize("value", ["port fix", ">", "|-"])
def test_unusable_golden_change_with_no_fallback_writes_nothing(monkeypatch, value):
    assert _written(monkeypatch, value) is None


def test_golden_change_comment_never_reaches_the_pr_body(monkeypatch):
    assert _written(monkeypatch, "short # this comment pads it out") is None
    assert _written(monkeypatch, "# explain the move here") is None
    body = _written(monkeypatch, f"{GC_REASON} # note")
    assert body == f"PR body\n\nGolden-change: {GC_REASON}\n"


def test_good_golden_change_beats_every_fallback(monkeypatch):
    body = _written(monkeypatch, GC_REASON, lift=True, parity=True)
    assert body == f"PR body\n\nGolden-change: {GC_REASON}\n"
    assert _shell_guard(body) == ""


def test_golden_reason_minimum_equals_the_shell_guard(monkeypatch):
    """The Python minimum and the bash guard flip at the same length."""
    at_min = "x" * planfile.GOLDEN_REASON_MIN_CHARS
    assert _shell_guard(f"Golden-change: {at_min}") == ""
    assert _shell_guard(f"Golden-change: {at_min[1:]}") == "golden-change-reason-missing"
    assert _written(monkeypatch, at_min) == f"PR body\n\nGolden-change: {at_min}\n"
    assert _written(monkeypatch, at_min[1:]) is None
