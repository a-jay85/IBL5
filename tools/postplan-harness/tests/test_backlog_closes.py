import copy
import json
import os
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.classify import BACKLOG_CLOSES_START, backlog_closes_mismatch, normalize_backlog_closes, _closing_ref_re
from harness.planfile import locate_plan, parse_backlog_issues
from harness.state import PlanInfo

# Repo root: tests/ -> harness/ parent -> tools/postplan-harness/ -> repo root
_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_TESTS_DIR)))
_CLAIMS_DOC = os.path.join(_REPO_ROOT, ".claude", "skills", "post-plan", "_pr-body-claims.md")


def _snippet() -> str:
    """Extract the bash snippet from _pr-body-claims.md between the marker comments."""
    with open(_CLAIMS_DOC) as fh:
        content = fh.read()
    start = content.find("<!-- backlog-closes-snippet:start -->")
    end = content.find("<!-- backlog-closes-snippet:end -->")
    if start == -1 or end == -1:
        return ""
    block = content[start + len("<!-- backlog-closes-snippet:start -->"):end].strip()
    lines = block.splitlines()
    # strip the opening ```bash and closing ``` fence lines
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines)


def _throwaway_repo(tmp_path):
    """A repo on feat-x for the snippet, so it never reads the real checkout's branch config."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "feat-x"], check=True)
    os.symlink(os.path.join(_REPO_ROOT, "tools"), repo / "tools")
    return repo


REPO = "a-jay85/IBL5-backlog"

PLAN_WITH_CLOSES_AND_REFS = f"""# Test Plan

## Backlog issues

- closes {REPO}#11 — fully resolves this
- refs {REPO}#12 — partially addresses this

## Out of Scope

- nothing
"""

PLAN_NO_SECTION = """# Test Plan

## Approach

Just some text.
"""

PLAN_MALFORMED = f"""# Test Plan

## Backlog issues

- closes #13 — bare hash
- closes other/repo#14 — wrong repo
- fixes {REPO}#15 — wrong keyword
- this mentions {REPO}#16 in prose

## Notes
"""

PLAN_FENCED = f"""# Test Plan

## Backlog issues

```
- closes {REPO}#17 — in a fence
```

## Notes
"""

PLAN_BULLET_UNDER_OTHER_HEADING = f"""# Test Plan

## Backlog issues

## Out of Scope

- closes {REPO}#18 — under another heading
"""

PLAN_DEDUPE = f"""# Test Plan

## Backlog issues

- refs {REPO}#20 — first
- closes {REPO}#20 — wins
- closes {REPO}#20 — duplicate

## Notes
"""

PLAN_SINGLE_CLOSES = f"""# Test Plan

## Backlog issues

- closes {REPO}#11 — only one
"""

PLAN_PHASE_BODY_ONLY = f"""# Test Plan

## Phase A: Code change

Edit a file.

## Phase B: Bookkeeping [phases: S]

- closes {REPO}#1011 — bookkeeping-only phase

## Verification Matrix

| # | What | Type |
"""

PLAN_CROSS_SECTION_DEDUPE = f"""# Test Plan

## Phase A: Work

- closes {REPO}#30 — named in a phase body

## Backlog issues

- refs {REPO}#30 — also named as refs
- refs {REPO}#31 — partial
"""

PLAN_PHASE_BODY_NON_BULLETS = f"""# Test Plan

## Phase A: Work

This phase closes {REPO}#40 in prose, which is not a bullet.

`- closes {REPO}#41 — inline code span`

> - closes {REPO}#42 — blockquoted example

- closes #43 — bare hash
- fixes {REPO}#44 — wrong keyword

````markdown
```
- closes {REPO}#45 — inside a nested fence
```
- closes {REPO}#46 — still inside the outer 4-backtick fence
````
"""


def test_parse_backlog_issues_closes_and_refs():
    result = parse_backlog_issues(PLAN_WITH_CLOSES_AND_REFS)
    assert result == [("closes", 11), ("refs", 12)]


def test_parse_backlog_issues_absent_section_returns_empty():
    result = parse_backlog_issues(PLAN_NO_SECTION)
    assert result == []


def test_parse_backlog_issues_ignores_malformed_lines():
    result = parse_backlog_issues(PLAN_MALFORMED)
    assert result == []


def test_parse_backlog_issues_skips_fenced_examples():
    result = parse_backlog_issues(PLAN_FENCED)
    assert result == []


def test_parse_backlog_issues_collects_bullet_under_any_heading():
    result = parse_backlog_issues(PLAN_BULLET_UNDER_OTHER_HEADING)
    assert result == [("closes", 18)]


def test_parse_backlog_issues_closes_wins_and_dedupes():
    result = parse_backlog_issues(PLAN_DEDUPE)
    assert result == [("closes", 20)]


def test_parse_backlog_issues_collects_phase_body_closes():
    result = parse_backlog_issues(PLAN_PHASE_BODY_ONLY)
    assert result == [("closes", 1011)]


def test_parse_backlog_issues_cross_section_closes_wins():
    result = parse_backlog_issues(PLAN_CROSS_SECTION_DEDUPE)
    assert result == [("closes", 30), ("refs", 31)]


def test_parse_backlog_issues_phase_body_ignores_non_bullets_and_fences():
    result = parse_backlog_issues(PLAN_PHASE_BODY_NON_BULLETS)
    assert result == []


def test_locate_plan_populates_backlog_issues():
    with tempfile.TemporaryDirectory() as tmpdir:
        plan_path = os.path.join(tmpdir, "my-branch.md")
        with open(plan_path, "w") as f:
            f.write(PLAN_SINGLE_CLOSES)
        info = locate_plan("my-branch", plans_dir=tmpdir)
    assert info.backlog_issues == [("closes", 11)]


# ---------------------------------------------------------------------------
# Phase 2: normalize_backlog_closes
# ---------------------------------------------------------------------------

def test_normalize_appends_closes_line():
    out = normalize_backlog_closes("Summary", [11], [])
    assert out.count(f"Closes {REPO}#11") == 1
    assert BACKLOG_CLOSES_START in out


def test_normalize_skips_issue_already_closed_in_body():
    body = f"Fixes: {REPO}#11"
    out = normalize_backlog_closes(body, [11], [])
    assert BACKLOG_CLOSES_START not in out
    assert out.count(f"Closes {REPO}#11") == 0


def test_normalize_is_idempotent():
    body = "Summary"
    first = normalize_backlog_closes(body, [11], [12])
    second = normalize_backlog_closes(first, [11], [12])
    assert first == second


def test_normalize_replaces_stale_block():
    stale = f"Summary\n\n{BACKLOG_CLOSES_START}\nCloses {REPO}#7\n<!-- backlog-closes:end -->\n"
    out = normalize_backlog_closes(stale, [8], [])
    assert f"Closes {REPO}#7" not in out
    assert f"Closes {REPO}#8" in out
    assert out.count(BACKLOG_CLOSES_START) == 1


def test_normalize_strips_closing_keyword_for_refs():
    body = (
        f"Closes {REPO}#12\n"
        f"fixes: {REPO}#12\n"
        f"Resolved {REPO}#12\n"
    )
    out = normalize_backlog_closes(body, [], [12])
    assert _closing_ref_re(12).search(out) is None
    assert out.count(f"{REPO}#12") == 3


def test_normalize_refs_leaves_plain_mentions():
    body = f"Refs {REPO}#12"
    out = normalize_backlog_closes(body, [], [12])
    assert f"Refs {REPO}#12" in out


def test_normalize_refs_number_boundary():
    body = f"Closes {REPO}#12"
    out = normalize_backlog_closes(body, [], [1])
    assert f"Closes {REPO}#12" in out


def test_normalize_closes_wins_over_refs():
    out = normalize_backlog_closes("Summary", [5], [5])
    assert f"Closes {REPO}#5" in out


def test_normalize_never_emits_bare_hash():
    bare_kw_re = re.compile(
        r"(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\s*:?\s+#\d")
    for body, closes, refs in [
        ("Summary", [11], []),
        (f"Fixes: {REPO}#11", [11], []),
        ("Summary", [], [12]),
        ("Summary", [5], [5]),
    ]:
        out = normalize_backlog_closes(body, closes, refs)
        assert bare_kw_re.search(out) is None, f"bare hash in output: {out!r}"


def test_normalize_empty_lists_passthrough():
    body = f"x\nCloses {REPO}#9"
    out = normalize_backlog_closes(body, [], [])
    assert out == body


# ---------------------------------------------------------------------------
# backlog_closes_mismatch
# ---------------------------------------------------------------------------

def test_mismatch_ok_when_github_links_all():
    msg = backlog_closes_mismatch([11], "master", [("a-jay85/IBL5-backlog", 11)])
    assert "self-check OK" in msg


def test_mismatch_warns_on_missing_issue():
    msg = backlog_closes_mismatch([11, 12], "master", [("a-jay85/IBL5-backlog", 11)])
    assert "WARN" in msg
    assert "a-jay85/IBL5-backlog#12" in msg
    assert "#11," not in msg


def test_mismatch_ignores_same_number_other_repo():
    msg = backlog_closes_mismatch([11], "master", [("a-jay85/IBL5", 11)])
    assert "WARN" in msg


def test_mismatch_skips_stacked_base():
    msg = backlog_closes_mismatch([11], "some-parent-branch", [])
    assert "SKIP" in msg
    assert "WARN" not in msg


# ---------------------------------------------------------------------------
# _check_backlog_closes helper
# ---------------------------------------------------------------------------

def test_check_backlog_closes_swallows_gh_error():
    import runner

    class _BrokenGh:
        def pr_closing_refs(self, pr):
            raise RuntimeError("network error")

    plan = PlanInfo(found=True, backlog_issues=[("closes", 11)])
    logged = []
    runner._check_backlog_closes(_BrokenGh(), 1, plan, logged.append)
    assert any("self-check skipped" in l for l in logged)


class _RefsGh:
    def pr_closing_refs(self, pr):
        return ("master", [])


def test_check_backlog_closes_logs_verdict_inside_guard():
    import runner

    plan = PlanInfo(found=True, backlog_issues=[("closes", 11)])
    logged = []
    runner._check_backlog_closes(_RefsGh(), 1, plan, logged.append)
    assert logged == [backlog_closes_mismatch([11], "master", [])]


def test_check_backlog_closes_swallows_mismatch_error(monkeypatch):
    import runner

    def boom(closes, base, refs):
        raise RuntimeError("bad refs")

    monkeypatch.setattr(runner, "backlog_closes_mismatch", boom)
    plan = PlanInfo(found=True, backlog_issues=[("closes", 11)])
    logged = []
    assert runner._check_backlog_closes(_RefsGh(), 1, plan, logged.append) is None
    assert len(logged) == 1
    assert "backlog-closes self-check skipped (bad refs)" in logged[0]


def test_check_backlog_closes_no_mismatch_log_without_closes():
    import runner

    class _CountingGh:
        def __init__(self):
            self.calls = 0
        def pr_closing_refs(self, pr):
            self.calls += 1
            return ("master", [])

    plan = PlanInfo(found=True, backlog_issues=[("refs", 11)])
    gh = _CountingGh()
    logged = []
    runner._check_backlog_closes(gh, 1, plan, logged.append)
    assert gh.calls == 1          # asks GitHub even with no closes (plan-blind recording)
    assert logged == []           # but no mismatch verdict and no res -> silent


class _FixedGh:
    def __init__(self, base, refs):
        self.base, self.refs = base, refs

    def pr_closing_refs(self, pr):
        return (self.base, self.refs)


def _closes_for(gh, plan):
    import types
    import runner
    res = types.SimpleNamespace(backlog_closes=None)
    logged = []
    runner._check_backlog_closes(gh, 1, plan, logged.append, res=res)
    return res, logged


def test_check_backlog_closes_plan_blind_records_closes():
    res, logged = _closes_for(_FixedGh("master", [("a-jay85/IBL5-backlog", 2036)]),
                              PlanInfo(found=False))
    assert res.backlog_closes == "backlog#2036"
    assert any("backlog closes on merge: backlog#2036" in l for l in logged)


def test_check_backlog_closes_plan_none_records_closes():
    res, _ = _closes_for(_FixedGh("master", [("a-jay85/IBL5-backlog", 7), ("a-jay85/IBL5-backlog", 3)]), None)
    assert res.backlog_closes == "backlog#3, backlog#7"


def test_check_backlog_closes_plan_blind_none():
    res, _ = _closes_for(_FixedGh("master", []), PlanInfo(found=False))
    assert res.backlog_closes == "none"


def test_check_backlog_closes_non_master_base_stays_unset():
    res, _ = _closes_for(_FixedGh("feature-x", [("a-jay85/IBL5-backlog", 2036)]), PlanInfo(found=False))
    assert res.backlog_closes is None


def test_check_backlog_closes_other_repo_ignored():
    res, _ = _closes_for(_FixedGh("master", [("a-jay85/IBL5", 5)]), PlanInfo(found=False))
    assert res.backlog_closes == "none"


def test_check_backlog_closes_gh_error_leaves_unset():
    class _Broken:
        def pr_closing_refs(self, pr):
            raise RuntimeError("boom")

    res, logged = _closes_for(_Broken(), PlanInfo(found=False))
    assert res.backlog_closes is None
    assert any("self-check skipped" in l for l in logged)


def test_verdict_line_backlog_closes():
    import runner
    from harness.state import RunResult, TerminalState
    r = RunResult(terminal=TerminalState.SHIPPED_ARMED, pr_number=42)
    base = "https://github.com/o/r/pull"
    r.backlog_closes = "backlog#2036"
    line = runner.verdict_line(r, 0, base)
    assert "Closes on merge: backlog#2036." in line and "\n" not in line
    r.backlog_closes = "none"
    assert "Closes no backlog item." in runner.verdict_line(r, 0, base)
    r.backlog_closes = None
    line = runner.verdict_line(r, 0, base)
    assert "Closes on merge" not in line and "Closes no backlog" not in line


# ---------------------------------------------------------------------------
# _apply_backlog_closes: plan-blind passthrough
# ---------------------------------------------------------------------------

def test_apply_backlog_closes_plan_blind_passthrough():
    import runner
    body = f"x\nCloses a-jay85/IBL5-backlog#9"
    plan = PlanInfo(found=False)
    result = runner._apply_backlog_closes(body, plan, lambda m: None)
    assert result == body


# ---------------------------------------------------------------------------
# _apply_tracking_issue: the plan's `<!-- tracking-issue: ... -->` marker
# ---------------------------------------------------------------------------

def _tracking_plan(tmp_path, *markers):
    p = tmp_path / "plan.md"
    p.write_text("---\nauto_merge: docs-only-ready\n---\n" + "".join(m + "\n" for m in markers)
                 + "\n# Plan\n")
    return PlanInfo(found=True, path=str(p))


def test_tracking_issue_closes_appended(tmp_path):
    import runner
    plan = _tracking_plan(tmp_path, "<!-- tracking-issue: closes #7 -->")
    out = runner._apply_backlog_closes("## Summary\n- docs\n", plan, lambda m: None)
    assert out.rstrip().endswith("Closes #7")
    assert out.count("Closes #7") == 1


def test_tracking_issue_closes_kept_when_body_already_closes(tmp_path):
    import runner
    plan = _tracking_plan(tmp_path, "<!-- tracking-issue: closes #7 -->")
    body = "## Summary\nFixes: #7\n"
    assert runner._apply_backlog_closes(body, plan, lambda m: None) == body


def test_tracking_issue_refs_rewrites_closing_phrase(tmp_path):
    import runner
    plan = _tracking_plan(tmp_path, "<!-- tracking-issue: refs #7 -->")
    out = runner._apply_backlog_closes("## Summary\nCloses #7\nresolves #7 too\n", plan,
                                       lambda m: None)
    assert not re.search(r"(?i)\b(close|fix|resolve)\w*:?\s+#7\b", out)
    assert out.count("Refs #7") == 2


def test_tracking_issue_refs_appended_when_absent(tmp_path):
    import runner
    plan = _tracking_plan(tmp_path, "<!-- tracking-issue: refs #7 -->")
    out = runner._apply_backlog_closes("## Summary\n", plan, lambda m: None)
    assert out.rstrip().endswith("Refs #7")


def test_tracking_issue_number_boundary(tmp_path):
    import runner
    plan = _tracking_plan(tmp_path, "<!-- tracking-issue: refs #7 -->")
    body = "## Summary\nCloses #70\n"
    out = runner._apply_backlog_closes(body, plan, lambda m: None)
    assert "Closes #70" in out
    assert out.rstrip().endswith("Refs #7")
    plan_c = _tracking_plan(tmp_path, "<!-- tracking-issue: closes #7 -->")
    out_c = runner._apply_backlog_closes(body, plan_c, lambda m: None)
    assert out_c.rstrip().endswith("Closes #7")


def test_tracking_issue_cross_repo_reference_untouched(tmp_path):
    import runner
    plan = _tracking_plan(tmp_path, "<!-- tracking-issue: refs #7 -->")
    body = "## Summary\nCloses a-jay85/IBL5-backlog#7\n"
    out = runner._apply_backlog_closes(body, plan, lambda m: None)
    assert "Closes a-jay85/IBL5-backlog#7" in out


def test_tracking_issue_no_marker_passthrough(tmp_path):
    import runner
    plan = _tracking_plan(tmp_path)
    body = "## Summary\n"
    assert runner._apply_backlog_closes(body, plan, lambda m: None) == body


def test_tracking_issue_two_markers_passthrough(tmp_path):
    import runner
    plan = _tracking_plan(tmp_path, "<!-- tracking-issue: closes #7 -->",
                          "<!-- tracking-issue: refs #8 -->")
    body = "## Summary\n"
    assert runner._apply_backlog_closes(body, plan, lambda m: None) == body


def test_tracking_issue_unreadable_plan_passthrough(tmp_path):
    import runner
    plan = PlanInfo(found=True, path=str(tmp_path / "missing.md"))
    body = "## Summary\n"
    assert runner._apply_backlog_closes(body, plan, lambda m: None) == body


def test_tracking_issue_none_plan_passthrough():
    import runner
    assert runner._apply_tracking_issue("x\n", None, lambda m: None) == "x\n"


@pytest.mark.parametrize("kind", ["closes", "refs"])
def test_tracking_issue_idempotent(tmp_path, kind):
    import runner
    plan = _tracking_plan(tmp_path, f"<!-- tracking-issue: {kind} #7 -->")
    once = runner._apply_backlog_closes("## Summary\nCloses #7\n", plan, lambda m: None)
    twice = runner._apply_backlog_closes(once, plan, lambda m: None)
    assert once == twice


# ---------------------------------------------------------------------------
# Replay integration tests
# ---------------------------------------------------------------------------

pytestmark = pytest.mark.usefixtures("stub_ambient_git_show")

_BACKLOG_PLAN = """\
# Backlog closes plan

## Backlog issues

- closes a-jay85/IBL5-backlog#11 — x
- refs a-jay85/IBL5-backlog#12 — y

## Verification Matrix

| # | Test | Test type | Timing | Planned tests |
|---|------|-----------|--------|---------------|
"""

_REPLAY_CANNED = {
    "pr-copy": {"type": "chore", "title": "chore: backlog-closes-test",
                "commit_subject": "chore: backlog closes test",
                "summary_md": "## Summary\n- backlog closes test\n"},
    "review-agent-a": [], "review-agent-b": [], "review-agent-d": [],
    "security-audit": [],
    "manual-classify": [],
}

_BACKLOG_FIXTURE = {
    "slug": "backlog-closes-replay",
    "diff": "diff --git a/ibl5/x.md b/ibl5/x.md\nnew file mode 100644\n--- /dev/null\n+++ b/ibl5/x.md\n@@ -0,0 +1 @@\n+# doc\n",
    "plan_content": _BACKLOG_PLAN,
    "pr_number": None,
    "pr_meta": None,
    "verify": {"phpunit": None, "phpstan": None, "go": None},
    "checks_outcome": {"exit": 0, "failed": []},
    "closing_refs": {"base": "master", "refs": [{"repo": "a-jay85/IBL5-backlog", "number": 11},
                                                 {"repo": "a-jay85/IBL5-backlog", "number": 12}]},
}


def _run_backlog_replay(fixture=None, canned=None):
    import runner
    from harness.adapters.llm import FixtureLlm
    from harness.state import UsageLedger
    fx = dict(_BACKLOG_FIXTURE if fixture is None else fixture)
    out = tempfile.mkdtemp(prefix="postplan-test-backlog-closes-")
    llm = FixtureLlm(UsageLedger(), copy.deepcopy(canned or _REPLAY_CANNED))
    res = runner.run(fx, out, llm, mode="replay", headless=True)
    from harness.adapters.ghad import RecordingGh
    gh = RecordingGh(out, fx)
    # Apply body_override from actions
    actions_path = os.path.join(out, "actions.jsonl")
    last_body = None
    if os.path.exists(actions_path):
        with open(actions_path) as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                a = json.loads(line)
                if a.get("action") in ("pr_create", "pr_edit_body"):
                    last_body = a.get("body", "")
    return res, out, last_body


def test_replay_body_carries_closes_line():
    res, out, body = _run_backlog_replay()
    assert res.terminal is not None
    assert body is not None
    # Exactly one Closes line for #11
    assert body.count("Closes a-jay85/IBL5-backlog#11") == 1
    # No closing keyword before #12 (it's refs-kind)
    import re
    closing_re = re.compile(r"(?i)\b(close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+a-jay85/IBL5-backlog#12")
    assert not closing_re.search(body), f"Found closing keyword before #12 in body: {body!r}"


def test_replay_plan_blind_adds_no_closes():
    import runner
    from harness.adapters.llm import FixtureLlm
    from harness.state import UsageLedger
    fx = dict(_BACKLOG_FIXTURE)
    fx = {k: v for k, v in fx.items() if k != "plan_content"}
    out = tempfile.mkdtemp(prefix="postplan-test-backlog-blind-")
    llm = FixtureLlm(UsageLedger(), copy.deepcopy(_REPLAY_CANNED))
    res = runner.run(fx, out, llm, mode="replay", headless=True)
    # Read last body from actions
    actions_path = os.path.join(out, "actions.jsonl")
    last_body = None
    if os.path.exists(actions_path):
        with open(actions_path) as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                a = json.loads(line)
                if a.get("action") in ("pr_create", "pr_edit_body"):
                    last_body = a.get("body", "")
    assert last_body is not None
    assert "backlog-closes:start" not in last_body


# ---------------------------------------------------------------------------
# Phase 5: skill snippet tests
# ---------------------------------------------------------------------------

def test_skill_snippet_markers_present():
    snippet = _snippet()
    assert snippet, "snippet between markers is empty — markers may be missing or deleted"
    assert "normalize_backlog_closes" in snippet


def test_skill_snippet_matches_harness(tmp_path):
    snippet = _snippet()
    assert snippet
    with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False) as pf:
        pf.write(
            "# Test\n\n## Backlog issues\n\n"
            "- closes a-jay85/IBL5-backlog#11 — x\n"
            "- refs a-jay85/IBL5-backlog#12 — y\n"
        )
        plan_path = pf.name
    original = "Summary\nFixes a-jay85/IBL5-backlog#12\n"
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as bf:
        bf.write(original)
        body_path = bf.name
    try:
        env = {**os.environ, "PLAN": plan_path, "BODY_FILE": body_path}
        subprocess.run(["bash", "-c", snippet], cwd=_throwaway_repo(tmp_path), env=env, check=True)
        with open(body_path) as fh:
            got = fh.read()
        expected = normalize_backlog_closes(original, [11], [12])
        assert got == expected
    finally:
        os.unlink(plan_path)
        os.unlink(body_path)


def test_skill_snippet_plan_blind_passthrough(tmp_path):
    snippet = _snippet()
    assert snippet
    original = "x\nCloses a-jay85/IBL5-backlog#9"
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as bf:
        bf.write(original)
        body_path = bf.name
    try:
        env = {**os.environ, "PLAN": "/tmp/does-not-exist-plan.md", "BODY_FILE": body_path}
        subprocess.run(["bash", "-c", snippet], cwd=_throwaway_repo(tmp_path), env=env, check=True)
        with open(body_path) as fh:
            got = fh.read()
        assert got == original
    finally:
        os.unlink(body_path)


def test_skill_snippet_collects_phase_body_closes(tmp_path):
    snippet = _snippet()
    assert snippet
    with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False) as pf:
        pf.write(PLAN_PHASE_BODY_ONLY)
        plan_path = pf.name
    original = "Summary\n"
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as bf:
        bf.write(original)
        body_path = bf.name
    try:
        env = {**os.environ, "PLAN": plan_path, "BODY_FILE": body_path}
        subprocess.run(["bash", "-c", snippet], cwd=_throwaway_repo(tmp_path), env=env, check=True)
        with open(body_path) as fh:
            got = fh.read()
        assert got == normalize_backlog_closes(original, [1011], [])
        assert "Closes a-jay85/IBL5-backlog#1011" in got
    finally:
        os.unlink(plan_path)
        os.unlink(body_path)


@pytest.mark.parametrize("source", ["env", "branch-config"])
def test_skill_snippet_keeps_fire_closes(tmp_path, source):
    """The hand-run snippet must not drop the Closes line a --closes fire added."""
    repo = _throwaway_repo(tmp_path)
    subprocess.run(["git", "-C", str(repo), "config", "branch.feat-x.postplan-closes",
                    "2576" if source == "branch-config" else "1"], check=True)
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(PLAN_WITH_CLOSES_AND_REFS)
    body_path = tmp_path / "body.txt"
    body_path.write_text(FIRE_BLOCK_BODY)
    env = {**os.environ, "PLAN": str(plan_path), "BODY_FILE": str(body_path)}
    if source == "env":
        env["POSTPLAN_CLOSES"] = "2576"
    subprocess.run(["bash", "-c", _snippet()], cwd=repo, env=env, check=True)
    got = body_path.read_text()
    assert got.count(f"Closes {REPO}#2576\n") == 1
    assert got.count(f"Closes {REPO}#11\n") == 1
    assert f"Closes {REPO}#1\n" not in got


@pytest.mark.parametrize("stored", ["12 abc", "12  13", " 12", "012"])
def test_skill_snippet_drops_malformed_stored_list(tmp_path, stored):
    """The launcher drops a malformed stored list whole, so the snippet does too."""
    repo = _throwaway_repo(tmp_path)
    subprocess.run(["git", "-C", str(repo), "config", "branch.feat-x.postplan-closes", stored],
                   check=True)
    body_path = tmp_path / "body.txt"
    body_path.write_text("Summary\n")
    env = {**os.environ, "PLAN": str(tmp_path / "no-plan.md"), "BODY_FILE": str(body_path)}
    run = subprocess.run(["bash", "-c", _snippet()], cwd=repo, env=env, check=True,
                         capture_output=True, text=True)
    assert body_path.read_text() == "Summary\n"
    assert "ignoring malformed" in run.stderr


FIRE_BLOCK_BODY = (f"## Summary\n\nx\n\n{BACKLOG_CLOSES_START}\n"
                   f"Closes {REPO}#2576\n<!-- backlog-closes:end -->\n")


def _plan(*issues):
    from types import SimpleNamespace
    return SimpleNamespace(found=True, path="", backlog_issues=list(issues))


@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_plan_blind_passthrough_without_fire_value(monkeypatch, value):
    import runner
    if value is not None:
        monkeypatch.setenv("POSTPLAN_CLOSES", value)
    for body in ("## Summary\n\nFixes the thing.", FIRE_BLOCK_BODY):
        assert runner._apply_backlog_closes(body, None, lambda _m: None) == body


def test_fire_closes_written_without_plan(monkeypatch):
    import runner
    monkeypatch.setenv("POSTPLAN_CLOSES", "2576 2577")
    out = runner._apply_backlog_closes("## Summary\n\nx", None, lambda _m: None)
    assert out.count(f"Closes {REPO}#2576\n") == 1
    assert out.count(f"Closes {REPO}#2577\n") == 1
    assert runner._apply_backlog_closes(out, None, lambda _m: None) == out


def test_fire_closes_replaces_an_earlier_block(monkeypatch):
    import runner
    monkeypatch.setenv("POSTPLAN_CLOSES", "2577")
    out = runner._apply_backlog_closes(FIRE_BLOCK_BODY, None, lambda _m: None)
    assert f"{REPO}#2577" in out and f"{REPO}#2576" not in out


def test_fire_closes_joins_plan_closes(monkeypatch):
    import runner
    monkeypatch.setenv("POSTPLAN_CLOSES", "11 21")
    assert runner._backlog_issue_lists(_plan(("closes", 11), ("refs", 12)),
                                       lambda _m: None) == ([11, 21], [12])


def test_fire_value_never_closes_a_plan_ref(monkeypatch):
    import runner
    logs = []
    monkeypatch.setenv("POSTPLAN_CLOSES", "12")
    out = runner._apply_backlog_closes(f"Fixes {REPO}#12", _plan(("refs", 12)), logs.append)
    assert not _closing_ref_re(12).search(out)
    assert any("--closes 12 ignored" in m for m in logs)


def test_fire_value_skips_malformed_tokens(monkeypatch):
    import runner
    logs = []
    monkeypatch.setenv("POSTPLAN_CLOSES", "0 #12 12x abc 2629")
    assert runner._backlog_issue_lists(None, logs.append) == ([2629], [])
    assert sum("ignoring bad" in m for m in logs) == 4


def test_fire_value_reaches_github_self_check(monkeypatch):
    import runner
    from types import SimpleNamespace
    logs = []
    monkeypatch.setenv("POSTPLAN_CLOSES", "2576")
    gh = SimpleNamespace(pr_closing_refs=lambda _pr: ("master", []))
    runner._check_backlog_closes(gh, 1, None, logs.append)
    assert any("MISMATCH" in m and f"{REPO}#2576" in m for m in logs)
