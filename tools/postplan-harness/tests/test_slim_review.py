"""The slim reviewer seat: parser, prompt, and read-only tool lists."""
from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(HARNESS_ROOT))
sys.path.insert(0, HARNESS_ROOT)

from harness import owner_intent, slim_review

AGENT_DEF = os.path.join(REPO_ROOT, ".claude", "agents", "pr-slim-reviewer.md")


class _RecordingLlm:
    def __init__(self, reply="VERDICT: READY\nIMPORTANT: none\nNITS: none\n"):
        self.reply = reply
        self.calls = []

    def call_tooled(self, purpose, model, prompt, **kw):
        self.calls.append((purpose, model, prompt, kw))
        return self.reply


def test_parse_verdict_important_nits():
    rec = slim_review.parse(
        "Some reasoning first.\n\n"
        "VERDICT: NOT READY\n"
        "IMPORTANT:\n"
        "- `a.php:3` SQL built by\n  string concat\n"
        "NITS:\n"
        "- `b.md:1` typo\n"
        "- `c.md:2` wording\n")
    assert rec["verdict"] == "NOT READY"
    assert rec["important"] == ["`a.php:3` SQL built by string concat"]
    assert rec["nits"] == ["`b.md:1` typo", "`c.md:2` wording"]
    assert rec["degraded"] == ""

    clean = slim_review.parse("VERDICT: READY\nIMPORTANT: none\nNITS: none\n")
    assert clean == {"verdict": "READY", "important": [], "nits": [], "degraded": ""}

    nits_only = slim_review.parse("VERDICT: READY\nIMPORTANT: none\nNITS:\n- `x:1` y\n")
    assert nits_only["important"] == [] and nits_only["nits"] == ["`x:1` y"]
    assert not nits_only["degraded"]


def test_parse_envelope_and_prose_degrade():
    envelope = slim_review.parse('{"verdict": "READY", "important": []}')
    assert envelope["degraded"] and envelope["important"] == [] and envelope["nits"] == []

    prose = slim_review.parse(
        "VERDICT: READY\nIMPORTANT: None of these block merge\nNITS: none\n")
    assert prose["degraded"], "a prose near-miss must never parse as an empty list"
    assert prose["important"] == []
    assert prose["verdict"] == "NOT READY"

    for bad in ("",
                "VERDICT: READY\nNITS: none\n",                         # missing header
                "VERDICT: READY\nIMPORTANT: none\nIMPORTANT: none\nNITS: none\n",
                "IMPORTANT: none\nNITS: none\n",                        # no verdict
                "VERDICT: NOT READY\nIMPORTANT: none\nNITS: none\n",     # verdict mismatch
                "VERDICT: READY\nIMPORTANT:\n- `a:1` b\nNITS: none\n"):  # verdict mismatch
        rec = slim_review.parse(bad)
        assert rec["degraded"], bad
        assert rec["important"] == [] and rec["nits"] == []


def test_seat_tools_read_only(tmp_path):
    llm = _RecordingLlm()
    rec = slim_review.run(llm, str(tmp_path), "diff --git a/x b/x\n", "", 1, "t", "b",
                          "", None)
    assert rec["verdict"] == "READY"
    assert len(llm.calls) == 1
    purpose, model, _prompt, kw = llm.calls[0]
    assert purpose == slim_review.STAGE and model == "opus"
    assert kw["agent"] == "pr-slim-reviewer"
    for tool in ("Bash", "Write", "Edit", "NotebookEdit", "Agent", "Skill"):
        assert tool in kw["denied_tools"], tool
    assert tuple(kw["allowed_tools"]) == ("Read", "Grep", "Glob")

    with open(AGENT_DEF, encoding="utf-8") as fh:
        text = fh.read()
    front = text.split("---")[1]
    line = next(ln for ln in front.splitlines() if ln.startswith("disallowedTools:"))
    names = {n.strip() for n in line.split(":", 1)[1].split(",")}
    for tool in ("Bash", "Write", "Edit", "NotebookEdit"):
        assert tool in names, tool


def test_prompt_carries_security_checklist():
    prompt = slim_review.build_prompt("diff", "", "", "t", "b", "/wt")
    assert len(slim_review.SECURITY_CHECKLIST) == 4
    for item in slim_review.SECURITY_CHECKLIST:
        assert item in prompt
    for word in ("SQL binding", "CSRF", "authz", "escaped output"):
        assert word in prompt, word


def test_prompt_includes_intent_plan_diff(tmp_path, monkeypatch):
    monkeypatch.setattr(owner_intent, "seat_section",
                        lambda branch: "## Owner request\n\nOWNER-ASKED-FOR-THIS")
    llm = _RecordingLlm()
    slim_review.run(llm, str(tmp_path), "DIFF-BODY-LINE", "PLAN-BODY-LINE", 7, "Title",
                    "Body", "some-branch", None)
    prompt = llm.calls[0][2]
    assert "OWNER-ASKED-FOR-THIS" in prompt
    assert "PLAN-BODY-LINE" in prompt
    assert "DIFF-BODY-LINE" in prompt



_BIG_DIFF = (
    "diff --git a/ibl5/a.php b/ibl5/a.php\n--- a/ibl5/a.php\n+++ b/ibl5/a.php\n@@ -1 +1 @@\n"
    + "+x\n" * 30_000
    + "diff --git a/ibl5/gone.php b/ibl5/gone.php\ndeleted file mode 100644\n"
    "--- a/ibl5/gone.php\n+++ /dev/null\n@@ -1 +0,0 @@\n-y\n"
    "diff --git a/ibl5/old.php b/ibl5/new.php\nsimilarity index 90%\n"
    "rename from ibl5/old.php\nrename to ibl5/new.php\n"
    "diff --git a/ibl5/add.php b/ibl5/add.php\nnew file mode 100644\n"
)


def test_changed_files_lists_every_file_with_its_status():
    assert slim_review.changed_files(_BIG_DIFF) == [
        "M ibl5/a.php", "D ibl5/gone.php", "R ibl5/old.php -> ibl5/new.php", "A ibl5/add.php"]


def test_cut_diff_still_names_files_past_the_cut():
    prompt = slim_review.build_prompt(_BIG_DIFF, "", "", "t", "b", "/wt")
    assert "was cut at" in prompt
    assert "D ibl5/gone.php" in prompt and "A ibl5/add.php" in prompt


def test_long_plan_never_pushes_out_the_checklist_or_diff():
    plan = "PLAN-LINE\n" * 50_000
    prompt = slim_review.build_prompt("diff --git a/x b/x\nDIFF-BODY-LINE\n", plan, "", "t",
                                      "b", "/wt")
    assert prompt.index("Security checklist") < prompt.index("DIFF-BODY-LINE") < prompt.index("PLAN-LINE")
    assert "The plan above was cut at" in prompt
    assert len(prompt.encode()) < slim_review.MAX_PROMPT_BYTES


def test_prompt_over_the_adapter_cap_is_degraded(tmp_path, monkeypatch):
    monkeypatch.setattr(owner_intent, "seat_section", lambda branch: "x" * 200_000)
    llm = _RecordingLlm()
    rec = slim_review.run(llm, str(tmp_path), "d", "", 1, "t", "b", "br", None)
    assert rec["degraded"].startswith("prompt over") and llm.calls == []


REMOVED_MODULES = ["nit_round", "fix_round", "unplanned_scope", "removed_guards", "removed_guard_fix", "review", "tier_measure", "verifier_replay", "second_review", "second_review_eval",
                   "fidelity_delta", "fidelity_filefix", "fidelity_evidence", "astclosure", "verdictcache"]


@pytest.mark.parametrize("m", REMOVED_MODULES)
def test_removed_modules_absent(m):
    assert importlib.util.find_spec(f"harness.{m}") is None, m
    with open(os.path.join(HARNESS_ROOT, "runner.py"), encoding="utf-8") as fh:
        src = fh.read()
    for needle in (rf"(?<!\w){m}\.[A-Za-z_]", rf"^\s*(from harness )?import .*\b{m}\b"):
        assert not re.search(needle, src, re.M), needle
    seat = os.path.join(HARNESS_ROOT, "..", "..", ".claude", "agents", "pr-second-reviewer.md")
    assert not os.path.exists(seat)
    phase6 = os.path.join(HARNESS_ROOT, "..", "..", ".claude", "agents", "pr-ready-phase6.md")
    assert not os.path.exists(phase6)


def test_run_degrades_on_seat_error(tmp_path):
    class _Boom:
        def call_tooled(self, *a, **kw):
            raise RuntimeError("down")
    rec = slim_review.run(_Boom(), str(tmp_path), "d", "", 1, "t", "b", "", None)
    assert rec["degraded"] and rec["verdict"] == "NOT READY" and rec["important"] == []


@pytest.mark.parametrize("kind", ["llm-usage-limit", "llm-auth-expired"])
def test_run_reraises_terminal_harness_errors(tmp_path, kind):
    from harness.state import HarnessError

    class _Limit:
        def call_tooled(self, *a, **kw):
            raise HarnessError(kind, "x")
    with pytest.raises(HarnessError) as ei:
        slim_review.run(_Limit(), str(tmp_path), "d", "", 1, "t", "b", "", None)
    assert ei.value.kind == kind


def test_run_degrades_on_non_terminal_harness_error(tmp_path):
    from harness.state import HarnessError

    class _Slow:
        def call_tooled(self, *a, **kw):
            raise HarnessError("llm-timeout", "x")
    rec = slim_review.run(_Slow(), str(tmp_path), "d", "", 1, "t", "b", "", None)
    assert rec["degraded"]
    assert "llm-timeout" in rec["degraded"]


def test_build_prompt_caps_body_and_master_context():
    prompt = slim_review.build_prompt("diff", "", "", "t", "B" * 50_000, "/wt",
                                      master_context="M" * 50_000)
    assert "[PR body cut at 10000 bytes]" in prompt
    assert "[master diff cut at 15000 bytes]" in prompt
    assert len(prompt.encode()) < slim_review.MAX_PROMPT_BYTES


def test_build_prompt_short_body_unchanged_without_cut_note():
    prompt = slim_review.build_prompt("diff", "", "", "t", "short body here", "/wt")
    assert "short body here" in prompt
    assert "PR body cut at" not in prompt


_FIXED = dict(plan_text="# Plan\n\nDo X.\n", intent_section="", pr_title="T",
              pr_body="B", worktree="/wt")


def _small_diff():
    return "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y\n"


def _big_diff(line_bytes=100, lines=600, tail="+tail\n", hunk="@@ -0,0 +1 @@"):
    # line_bytes counts the trailing newline.
    body = ("+" + "z" * (line_bytes - 2) + "\n") * lines
    return ("diff --git a/a.py b/a.py\nnew file mode 100644\n--- /dev/null\n+++ b/a.py\n"
            + hunk + "\n" + body
            + "diff --git a/b.py b/b.py\n--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n" + tail)


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def test_under_cap_prompt_is_pinned():
    got = _sha(slim_review.build_prompt(_small_diff(), **_FIXED))
    assert got == "46d30c971aa46c6214804427457a7d9710278ab3a676db9d0f7ee87c395b41ab", got


def test_over_cap_prompt_without_diff_file_is_pinned():
    big = _big_diff()
    assert len(big.encode()) > slim_review.DIFF_INLINE_CAP
    got = _sha(slim_review.build_prompt(big, **_FIXED))
    assert got == "bb321a142a5f19ba068ea8450be233970a7cfb1c0dfbd2e54e90532869038aa3", got


def test_under_cap_run_passes_no_add_dirs(tmp_path):
    llm = _RecordingLlm()
    slim_review.run(llm, str(tmp_path), _small_diff(), "", 1, "T", "B", "", None)
    kw = llm.calls[0][3]
    assert "add_dirs" not in kw
    assert sorted(kw) == ['advisor', 'agent', 'allowed_tools', 'cwd', 'denied_tools'], sorted(kw)
