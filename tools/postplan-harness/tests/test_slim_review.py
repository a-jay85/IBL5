"""The slim reviewer seat: parser, prompt, and read-only tool lists."""
from __future__ import annotations

import hashlib
import importlib.util
import itertools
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
from harness.adapters import llm as llm_adapter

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


@pytest.mark.parametrize("diff_bytes", [200, slim_review.DIFF_INLINE_CAP + 1],
                         ids=["inline", "spilled"])
def test_seat_loads_no_connectors(tmp_path, diff_bytes):
    header = "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n+"
    diff = header + "y" * diff_bytes + "\n"
    llm = _RecordingLlm()
    slim_review.run(llm, str(tmp_path), diff, "", 1, "t", "b", "", None)
    kw = llm.calls[0][3]
    assert ("add_dirs" in kw) == (diff_bytes > slim_review.DIFF_INLINE_CAP)
    assert kw["minimal_context"] is True
    argv = llm_adapter._tooled_argv(
        "opus", agent=kw["agent"], allowed_tools=kw["allowed_tools"],
        denied_tools=kw["denied_tools"], add_dirs=kw.get("add_dirs", ()),
        append_system_prompt=None, setting_sources="user,project", max_turns=1,
        minimal_context=kw["minimal_context"])
    assert "--strict-mcp-config" in argv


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


@pytest.mark.parametrize("kind", ["llm-usage-limit", "llm-auth-expired", "llm-refusal"])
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
    assert sorted(kw) == ['agent', 'allowed_tools', 'cwd', 'denied_tools',
                          'minimal_context'], sorted(kw)


def test_over_cap_prompt_names_diff_file_and_ranges():
    prompt = slim_review.build_prompt(_big_diff(), **_FIXED, diff_file="/d/pr.diff")
    assert "`/d/pr.diff`" in prompt
    assert "from line 405 to line " in prompt
    assert "offset and limit" in prompt
    assert "800 lines at a time" in prompt
    assert "Read each file the diff does not reach" not in prompt


def _expected_start(diff):
    return diff.encode()[:slim_review.DIFF_INLINE_CAP].decode(errors="ignore").count("\n") + 1


def test_diff_file_start_line_is_the_cut_line():
    mid = _big_diff(line_bytes=99)
    mid_prompt = slim_review.build_prompt(mid, **_FIXED, diff_file="/d/pr.diff")
    assert f"from line {_expected_start(mid)} " in mid_prompt

    skew = _big_diff(line_bytes=100)
    assert _expected_start(skew) != _expected_start(mid)
    assert f"from line {_expected_start(skew)} " in slim_review.build_prompt(
        skew, **_FIXED, diff_file="/d/pr.diff")

    # Pad the `@@` line so the header is 100 bytes: the cut falls right after a newline.
    # The 5 header lines take 100 bytes, so 399 body lines follow and start is line 405.
    flush = _big_diff(line_bytes=100, hunk="@@ -0,0 +1 @@" + " " * 15)
    assert flush.encode()[:slim_review.DIFF_INLINE_CAP].endswith(b"\n")
    assert _expected_start(flush) == 405
    assert "from line 405 " in slim_review.build_prompt(flush, **_FIXED, diff_file="/d/pr.diff")


def test_diff_file_ignored_at_inline_cap():
    base = _small_diff()
    pad = slim_review.DIFF_INLINE_CAP - len(base.encode())
    d = base + "+" + "a" * (pad - 1)
    assert len(d.encode()) == slim_review.DIFF_INLINE_CAP
    assert (slim_review.build_prompt(d, **_FIXED, diff_file="/d/pr.diff")
            == slim_review.build_prompt(d, **_FIXED))


def test_over_cap_prompt_with_every_part_full_stays_under_adapter_cap():
    files = "".join(
        f"diff --git a/f{i}.py b/f{i}.py\n--- a/f{i}.py\n+++ b/f{i}.py\n@@ -1 +1 @@\n"
        + ("+" + "q" * 98 + "\n") * 40
        for i in range(50))
    assert len(files.encode()) > 150_000
    files += "+" + "q" * (200_000 - len(files.encode()) - 2) + "\n"
    prompt = slim_review.build_prompt(
        files, plan_text="P" * 60_000, intent_section="", pr_title="T",
        pr_body="B" * 20_000, worktree="/wt", master_context="M" * 30_000,
        diff_file="/d/pr.diff")
    assert len(prompt.encode()) < slim_review.MAX_PROMPT_BYTES


class _SpyLlm:
    """Reads the diff dir during the call, the way the seat would."""

    def __init__(self, exc=None):
        self.exc = exc
        self.kw = None
        self.prompt = ""
        self.content = None
        self.dir_mode = self.file_mode = None
        self.calls = 0

    def call_tooled(self, purpose, model, prompt, **kw):
        self.calls += 1
        self.kw, self.prompt = kw, prompt
        if "add_dirs" in kw:
            d = Path(kw["add_dirs"][0])
            self.content = (d / "pr.diff").read_text(encoding="utf-8")
            self.dir_mode = stat.S_IMODE(d.stat().st_mode)
            self.file_mode = stat.S_IMODE((d / "pr.diff").stat().st_mode)
        if self.exc:
            raise self.exc
        return "VERDICT: READY\nIMPORTANT: none\nNITS: none\n"


@pytest.fixture
def made(monkeypatch):
    dirs = []
    real = tempfile.mkdtemp

    def spy(**kw):
        d = real(**kw)
        dirs.append(d)
        return d
    monkeypatch.setattr(slim_review.tempfile, "mkdtemp", spy)
    return dirs


def test_over_cap_run_hands_seat_the_full_diff_file(tmp_path, made):
    llm, diff = _SpyLlm(), _big_diff()
    rec = slim_review.run(llm, str(tmp_path), diff, "", 1, "T", "B", "", None)
    assert rec["verdict"] == "READY"
    assert llm.content == diff
    assert llm.kw["add_dirs"] == (os.path.realpath(made[0]),)
    assert os.path.join(os.path.realpath(made[0]), "pr.diff") in llm.prompt


def test_over_cap_run_writes_private_diff_file_outside_worktree(tmp_path, made):
    llm = _SpyLlm()
    slim_review.run(llm, str(tmp_path), _big_diff(), "", 1, "T", "B", "", None)
    assert llm.dir_mode == 0o700 and llm.file_mode == 0o600
    d = Path(llm.kw["add_dirs"][0])
    assert d.name.startswith("slim-review-diff-")
    assert not str(d / "pr.diff").startswith(str(tmp_path))


def test_over_cap_run_removes_diff_dir_and_leaves_worktree_clean(tmp_path, made):
    wt = tmp_path / "wt"
    wt.mkdir()
    git = lambda *a: subprocess.run(["git", *a], cwd=wt, check=True, capture_output=True)  # noqa: E731
    git("init", "-q")
    (wt / "f.txt").write_text("x\n")
    git("add", "f.txt")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    slim_review.run(_SpyLlm(), str(wt), _big_diff(), "", 1, "T", "B", "", None)
    assert not os.path.exists(made[0])
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=normal"],
                         cwd=wt, capture_output=True, text=True).stdout
    assert out == ""


def test_over_cap_run_removes_diff_dir_on_seat_error(tmp_path, made):
    rec = slim_review.run(_SpyLlm(exc=RuntimeError("boom")), str(tmp_path), _big_diff(),
                          "", 1, "T", "B", "", None)
    assert rec["degraded"] == "seat error: RuntimeError"
    assert not os.path.exists(made[0])


def test_over_cap_run_removes_diff_dir_on_terminal_reraise(tmp_path, made):
    from harness.state import HarnessError
    with pytest.raises(HarnessError):
        slim_review.run(_SpyLlm(exc=HarnessError("llm-usage-limit", "x")), str(tmp_path),
                        _big_diff(), "", 1, "T", "B", "", None)
    assert not os.path.exists(made[0])


def _diff_of_size(n):
    base = _small_diff()
    d = base + "+" + "a" * (n - len(base.encode()) - 1)
    assert len(d.encode()) == n
    return d


def test_diff_over_file_cap_is_degraded_before_any_write(tmp_path, made):
    llm = _SpyLlm()
    rec = slim_review.run(llm, str(tmp_path), _diff_of_size(slim_review.DIFF_FILE_CAP + 1),
                          "", 1, "T", "B", "", None)
    assert rec["degraded"] == "diff over 250000 bytes"
    assert llm.calls == 0 and made == []


def test_diff_at_file_cap_is_attempted(tmp_path, made):
    llm = _SpyLlm()
    slim_review.run(llm, str(tmp_path), _diff_of_size(slim_review.DIFF_FILE_CAP),
                    "", 1, "T", "B", "", None)
    assert llm.calls == 1 and "add_dirs" in llm.kw


def test_diff_file_write_failure_is_degraded(tmp_path, monkeypatch):
    def boom(**kw):
        raise OSError("disk full")
    monkeypatch.setattr(slim_review.tempfile, "mkdtemp", boom)
    llm = _SpyLlm()
    rec = slim_review.run(llm, str(tmp_path), _big_diff(), "", 1, "T", "B", "", None)
    assert rec["degraded"] == "diff file write failed: OSError"
    assert llm.calls == 0


@pytest.mark.skipif(os.environ.get("SLIM_REVIEW_LIVE") != "1",
                    reason="live Opus seat run; set SLIM_REVIEW_LIVE=1")
def test_live_seat_finds_bug_past_the_inline_cut(tmp_path):
    from harness.adapters.llm import ClaudeCli
    from harness.state import UsageLedger

    wt = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=Path(__file__).parent,
                        capture_output=True, text=True, check=True).stdout.strip()
    probe = "ibl5/classes/LiveProbeSlimReview.php"
    assert not (Path(wt) / probe).exists()
    filler = "".join(f"+Filler line {i} of a long changelog entry for the probe.\n"
                     for i in range(900))
    diff = ("diff --git a/docs/probe-filler.md b/docs/probe-filler.md\nnew file mode 100644\n"
            "--- /dev/null\n+++ b/docs/probe-filler.md\n@@ -0,0 +1,900 @@\n" + filler
            + f"diff --git a/{probe} b/{probe}\nnew file mode 100644\n--- /dev/null\n"
            f"+++ b/{probe}\n@@ -0,0 +1,5 @@\n+<?php\n+function probeLookup($db)\n+{{\n"
            "+    return $db->query(\"SELECT * FROM ibl_plr WHERE pid = \" . $_GET['pid']);\n+}\n")
    assert 40_000 < len(diff.encode()) < slim_review.DIFF_FILE_CAP

    def status():
        return subprocess.run(["git", "status", "--porcelain", "--untracked-files=normal"],
                              cwd=wt, capture_output=True, text=True, check=True).stdout

    def spill_dirs():
        return {p.name for p in Path(tempfile.gettempdir()).glob("slim-review-diff-*")}

    status_before, dirs_before = status(), spill_dirs()
    llm = ClaudeCli(UsageLedger(), out_dir=str(tmp_path))
    try:
        rec = slim_review.run(llm, wt, diff, "", 0, "Add a player lookup probe", "", "", None)
    finally:
        llm.close()
    assert rec["degraded"] == "", rec
    assert rec["verdict"] == "NOT READY", rec
    assert any(k in item for item in rec["important"]
               for k in ("probeLookup", "LiveProbeSlimReview", "pid")), rec
    assert status() == status_before
    assert spill_dirs() == dirs_before


# --- MERGE DIGEST block (split_digest) ---

_BLOCK = (
    "MERGE DIGEST:\n"
    "**What changed:** The slim seat now writes\n"
    "a merge digest.\n"
    "```\n"
    "**Why:** The owner wants one merge message.\n"
    "```\n"
    "**Watch:** Nothing beyond the required checks.\n"
    "END MERGE DIGEST\n"
)
_ROWS = [
    "**What changed:** The slim seat now writes a merge digest.",
    "**Why:** The owner wants one merge message.",
    "**Watch:** Nothing beyond the required checks.",
]
_VERDICT_BLOCK = "VERDICT: READY\nIMPORTANT: none\nNITS:\n- `a.py:1` tidy this\n"


def _digest(what="did x", why="owner asked", watch="nothing"):
    return ("MERGE DIGEST:\n"
            f"**What changed:** {what}\n**Why:** {why}\n**Watch:** {watch}\n"
            "END MERGE DIGEST\n")


def test_agent_def_digest_contract():
    with open(AGENT_DEF, encoding="utf-8") as fh:
        lines = [ln.strip() for ln in fh.read().splitlines()]
    assert lines.count("MERGE DIGEST:") == 1
    assert lines.count("END MERGE DIGEST") == 1
    start, end = lines.index("MERGE DIGEST:"), lines.index("END MERGE DIGEST")
    verdict = next(i for i, ln in enumerate(lines) if ln.startswith("VERDICT:"))
    assert start < end < verdict
    pos = [next(i for i in range(start + 1, end) if lines[i].startswith(lbl))
           for lbl in slim_review.SEAT_LABELS]
    assert pos == sorted(pos)


def test_split_digest_full():
    reply = "Looks fine.\n\n" + _BLOCK + "\n" + _VERDICT_BLOCK
    rest, digest = slim_review.split_digest(reply)
    assert digest == {"rows": _ROWS, "degraded": ""}
    assert [row[:len(lbl)] for row, lbl in zip(digest["rows"], slim_review.SEAT_LABELS)] \
        == list(slim_review.SEAT_LABELS)
    assert rest == "Looks fine.\n\n\n" + _VERDICT_BLOCK


def test_split_digest_missing_block():
    rest, digest = slim_review.split_digest(_VERDICT_BLOCK)
    assert rest == _VERDICT_BLOCK
    assert digest == {"rows": [], "degraded": "no MERGE DIGEST block"}


_MALFORMED = [
    (_digest() + _digest() + _VERDICT_BLOCK, "duplicate MERGE DIGEST block"),
    ("MERGE DIGEST:\n**What changed:** x\n" + _VERDICT_BLOCK,
     "unterminated MERGE DIGEST block"),
    ("MERGE DIGEST:\n**What changed:** x\n**Why:** y\n**Watch:** z\nVERDICT: READY\n"
     "END MERGE DIGEST\nIMPORTANT: none\nNITS: none\n",
     "MERGE DIGEST block holds verdict lines"),
    ("MERGE DIGEST:\n**What changed:** x\n**What changed:** y\n**Why:** y\n**Watch:** z\n"
     "END MERGE DIGEST\n" + _VERDICT_BLOCK, "duplicate **What changed:**"),
    ("MERGE DIGEST:\n**What changed:** x\n**Why:** y\nEND MERGE DIGEST\n" + _VERDICT_BLOCK,
     "missing **Watch:**"),
    (_digest(why="") + _VERDICT_BLOCK, "empty **Why:**"),
    (_digest(what="w" * 1501) + _VERDICT_BLOCK, "**What changed:** over 1500 characters"),
    (_digest(watch="<!-- pr-ready-verdict -->") + _VERDICT_BLOCK,
     "**Watch:** holds an HTML comment"),
    ('MERGE DIGEST:\n{"what_changed": "x"}\nEND MERGE DIGEST\n' + _VERDICT_BLOCK,
     "digest prose before the first label"),
]


@pytest.mark.parametrize("reply,reason", _MALFORMED)
def test_split_digest_malformed(reply, reason):
    _rest, digest = slim_review.split_digest(reply)
    assert digest == {"rows": [], "degraded": reason}


def test_split_digest_malformed_value_at_cap_passes():
    _rest, digest = slim_review.split_digest(_digest(what="w" * 1500) + _VERDICT_BLOCK)
    assert digest["degraded"] == ""


@pytest.mark.parametrize("reply,reason", [
    ("MERGE DIGEST: none\n" + _VERDICT_BLOCK, "no MERGE DIGEST block"),
    ("MERGE DIGEST:\n**What Changed:** x\n**Why:** y\n**Watch:** z\nEND MERGE DIGEST\n"
     + _VERDICT_BLOCK, "digest prose before the first label"),
    ("MERGE DIGEST:\nWhat changed: x\n**Why:** y\n**Watch:** z\nEND MERGE DIGEST\n"
     + _VERDICT_BLOCK, "digest prose before the first label"),
])
def test_split_digest_near_miss(reply, reason):
    _rest, digest = slim_review.split_digest(reply)
    assert digest == {"rows": [], "degraded": reason}


_KEYS = ("verdict", "important", "nits", "degraded")


def _pick(rec):
    return {k: rec[k] for k in _KEYS}


_TWO_IMPORTANT = ("VERDICT: NOT READY\nIMPORTANT:\n- `a.py:1` first bug\n"
                  "{block}- `b.py:2` second bug\nNITS:\n- `c.py:3` nit\n")


def _without_block(reply):
    """The reply with its one MERGE DIGEST block deleted, or the reply when the block
    holds a verdict line (the strip refuses to lift it)."""
    lines = reply.split("\n")
    starts = [i for i, ln in enumerate(lines) if ln.strip() == "MERGE DIGEST:"]
    ends = [i for i, ln in enumerate(lines) if ln.strip() == "END MERGE DIGEST"]
    if len(starts) != 1 or not ends:
        return reply
    region = [ln.strip() for ln in lines[starts[0] + 1:ends[0]]]
    if any(ln.startswith(("VERDICT:", "IMPORTANT:", "NITS:")) for ln in region):
        return reply
    return "\n".join(lines[:starts[0]] + lines[ends[0] + 1:])


@pytest.mark.parametrize("reply", [
    _BLOCK + _VERDICT_BLOCK,
    _TWO_IMPORTANT.format(block=_BLOCK),
    _VERDICT_BLOCK + _BLOCK,
] + [r for r, _ in _MALFORMED])
def test_digest_never_changes_verdict_fields(reply, tmp_path):
    expected = _pick(slim_review.parse(_without_block(reply)))
    assert _pick(slim_review.parse(slim_review.split_digest(reply)[0])) == expected
    # The seat itself parses what split_digest leaves, never the raw reply.
    rec = slim_review.run(_RecordingLlm(reply=reply), str(tmp_path), "d", "", 1, "T", "B",
                          "", None)
    assert _pick(rec) == expected


def test_digest_after_last_nit_never_folds_into_it(tmp_path):
    rec = slim_review.run(_RecordingLlm(reply=_VERDICT_BLOCK + _BLOCK), str(tmp_path), "d",
                          "", 1, "T", "B", "", None)
    assert rec["nits"] == ["`a.py:1` tidy this"]


_MALFORMED_REASONS = ("duplicate MERGE DIGEST block", "unterminated MERGE DIGEST block",
                      "MERGE DIGEST block holds verdict lines")


@pytest.mark.parametrize("tail, reason", [
    ("MERGE DIGEST:\n**What changed:** x\n**Why:** y\nmore why\n**Watch:** z\n",
     "unterminated MERGE DIGEST block"),
    ("MERGE DIGEST:\n**What changed:** x\n**Why:** y\n**Watch:** z\nEND MERGE DIGEST\n"
     "MERGE DIGEST:\n**What changed:** x\n**Why:** y\n**Watch:** z\nEND MERGE DIGEST\n",
     "duplicate MERGE DIGEST block"),
], ids=["unterminated", "duplicate"])
def test_malformed_digest_after_verdict_never_folds_into_nit(tail, reason):
    rest, digest = slim_review.split_digest(
        "VERDICT: READY\nIMPORTANT: none\nNITS:\n- `a:1` nit\n" + tail)
    rec = slim_review.parse(rest)
    assert rec["nits"] == ["`a:1` nit"]
    assert rec["degraded"] == ""
    assert digest == {"rows": [], "degraded": reason}


def test_malformed_digest_after_empty_nits_header_reads_ready():
    rest, digest = slim_review.split_digest(
        "VERDICT: READY\nIMPORTANT: none\nNITS:\n"
        "MERGE DIGEST:\n**What changed:** x\n**Why:** y\n**Watch:** z\n")
    rec = slim_review.parse(rest)
    assert digest["degraded"] == "unterminated MERGE DIGEST block"
    assert rec == {"verdict": "READY", "important": [], "nits": [], "degraded": ""}


@pytest.mark.parametrize("second, reason", [
    # The headers repeat too, and parse() stops at a repeated header before it counts verdicts.
    ("VERDICT: READY\nIMPORTANT: none\nNITS: none\n", "duplicate IMPORTANT header"),
    ("VERDICT: READY\n", "missing or duplicated VERDICT line"),
], ids=["whole-verdict-block", "verdict-line-only"])
def test_verdict_lines_inside_digest_still_hold(second, reason):
    rest, digest = slim_review.split_digest(
        "VERDICT: READY\nIMPORTANT: none\nNITS: none\n"
        "MERGE DIGEST:\n**What changed:** x\n" + second + "END MERGE DIGEST\n")
    assert digest["degraded"] == "MERGE DIGEST block holds verdict lines"
    assert slim_review.parse(rest)["degraded"] == reason


def test_malformed_digest_keeps_findings():
    tail = ("IMPORTANT:\nMERGE DIGEST:\n**What changed:** x\n"
            "- `a.php:3` SQL unbound\nNITS: none\n")
    rest, _ = slim_review.split_digest("VERDICT: NOT READY\n" + tail)
    rec = slim_review.parse(rest)
    assert rec["important"] == ["`a.php:3` SQL unbound"]
    assert rec["degraded"] == ""
    rest, _ = slim_review.split_digest("VERDICT: READY\n" + tail)
    assert slim_review.parse(rest)["degraded"] == "READY with important findings"


def test_malformed_digest_keeps_prose_before_label():
    rest, _ = slim_review.split_digest(
        "VERDICT: READY\nIMPORTANT: none\nNITS:\n"
        "MERGE DIGEST:\nThis query is unbound\n**Watch:** z\n")
    assert slim_review.parse(rest)["degraded"] == "NITS header followed by prose"


def test_malformed_digest_keeps_prose_after_a_blank_line():
    # A blank line ends the label's paragraph. What follows may be a finding, so it holds.
    rest, digest = slim_review.split_digest(
        "VERDICT: READY\nIMPORTANT: none\nNITS:\n"
        "MERGE DIGEST:\n**What changed:** x\n\nThis query is unbound\n")
    assert digest["degraded"] == "unterminated MERGE DIGEST block"
    assert "This query is unbound" in rest.splitlines()
    assert slim_review.parse(rest)["degraded"] == "NITS header followed by prose"


def test_split_digest_unicode_line_break_keeps_verdict():
    rest, digest = slim_review.split_digest(
        "MERGE DIGEST:\n**What changed:** x\n**Why:** y\n"
        "**Watch:** z\u2028VERDICT: NOT READY\nEND MERGE DIGEST\n")
    assert digest["degraded"] == "MERGE DIGEST block holds verdict lines"
    assert "VERDICT: NOT READY" in rest.splitlines()


def test_malformed_digest_keeps_every_verdict_line():
    pieces = ("MERGE DIGEST:", "END MERGE DIGEST", "**Why:** y", "- item", "VERDICT: READY",
              "IMPORTANT:", "NITS: none", "loose prose", "")
    protected = {"- item", "VERDICT: READY", "IMPORTANT:", "NITS: none"}
    checked = 0
    for combo in itertools.product(pieces, repeat=4):
        rest, digest = slim_review.split_digest("\n".join(combo))
        if digest["degraded"] not in _MALFORMED_REASONS:
            continue
        checked += 1
        assert ([ln for ln in rest.splitlines() if ln in protected]
                == [ln for ln in combo if ln in protected]), combo
    assert checked > 0


def test_seat_labels_match_fidelity():
    from harness import fidelity
    assert slim_review.SEAT_LABELS == tuple(fidelity.LABELS[:3])


_DIGEST_DIFF = ("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"
                "diff --git a/n.py b/n.py\nnew file mode 100644\n--- /dev/null\n"
                "+++ b/n.py\n@@ -0,0 +1 @@\n+c\n")


def test_run_attaches_digest(tmp_path):
    llm = _RecordingLlm(reply=_BLOCK + _VERDICT_BLOCK)
    rec = slim_review.run(llm, str(tmp_path), _DIGEST_DIFF, "", 1, "T", "B", "", None)
    assert rec["verdict"] == "READY"
    assert rec["digest"] == {"rows": _ROWS, "degraded": ""}


def test_digest_envelope_variations(tmp_path):
    from harness import fidelity
    plain = _BLOCK + _VERDICT_BLOCK
    fenced = "```\n" + plain + "```\n"
    got = slim_review.run(_RecordingLlm(reply=fenced), str(tmp_path), _DIGEST_DIFF, "", 1,
                          "T", "B", "", None)
    want = slim_review.run(_RecordingLlm(reply=plain), str(tmp_path), _DIGEST_DIFF, "", 1,
                           "T", "B", "", None)
    assert got["digest"] == {"rows": _ROWS, "degraded": ""}
    assert _pick(got) == _pick(want)

    envelope = '{"result": "' + plain.replace("\n", "\\n") + '"}'
    rec = slim_review.run(_RecordingLlm(reply=envelope), str(tmp_path), _DIGEST_DIFF, "", 1,
                          "T", "B", "", None)
    assert rec["degraded"] == "JSON envelope"
    rows = fidelity.slim_digest_rows(rec, {}, {})
    assert len(rows) == 4
    for row, lbl in zip(rows[:3], fidelity.LABELS[:3]):
        assert row.startswith(f"{lbl} unavailable — "), row
    assert "Nothing beyond the required checks." not in "\n".join(rows)

    # An early degraded return from the seat carries no digest key at all. It still
    # prints four rows, with the seat rows naming the seat's own degraded reason.
    over = slim_review.run(_SpyLlm(), str(tmp_path),
                           _diff_of_size(slim_review.DIFF_FILE_CAP + 1), "", 1,
                           "T", "B", "", None)
    assert "digest" not in over
    rows = fidelity.slim_digest_rows(over, {}, {})
    assert len(rows) == 4
    for row, lbl in zip(rows[:3], fidelity.LABELS[:3]):
        assert row == f"{lbl} unavailable — {over['degraded']}", row


def test_run_degraded_has_no_digest(tmp_path, made):
    llm = _SpyLlm()
    diff = _diff_of_size(slim_review.DIFF_FILE_CAP + 1)
    rec = slim_review.run(llm, str(tmp_path), diff, "", 1, "T", "B", "", None)
    assert rec["degraded"] == "diff over 250000 bytes"
    assert "digest" not in rec


def test_slim_reviewer_def_names_proof_rule():
    with open(AGENT_DEF, encoding="utf-8") as fh:
        text = fh.read()
    assert "When the plan carries a `**Proof:**` line under `## Outcome`" in text
    assert "A named proof test that is missing from the diff, or that does not exercise the ask, is `important`." in text
    important_line = next(ln for ln in text.splitlines() if ln.startswith("`important` means"))
    assert "or a proof test that is missing from the diff or does not prove the ask" in important_line


def test_slim_reviewer_def_holds_button_change_without_success_press():
    with open(AGENT_DEF, encoding="utf-8") as fh:
        text = fh.read()
    section = text.split("## Button check\n", 1)[1].split("\n## ", 1)[0]
    assert "The test must reach the success result and check what was saved" in section
    assert ("Report `important` and name the control when no such test exists, "
            "or when the tests only check refusals.") in section
    assert "A `**Button test:** none:` line in the plan or PR body is also `important`" in section
    important_line = next(ln for ln in text.splitlines() if ln.startswith("`important` means"))
    assert "a miss on the button check" in important_line


def test_slim_reviewer_def_holds_no_test_proof():
    with open(AGENT_DEF, encoding="utf-8") as fh:
        text = fh.read()
    assert "A `**Proof:** no automated test:` line names no test" in text
    assert "always report that line as `important`" in text


def test_compose_sticky_writes_review_key():
    from harness import fidelity, review_done, slim_review
    T, F = "1" * 40, "c" * 40
    fid = {"verdict": "READY", "reviewed_tree": T}
    slim = {"important": ["a finding"], "degraded": False}
    args = ("rebase ok", "CI ok", fid, None, [], "", "NOT READY")

    def compose(**kw):
        return fidelity.compose_sticky(*args, slim=slim, **kw)

    keyed = compose(review_key=(T, F))
    lines = keyed.splitlines()
    key = review_done.sticky_fp_line(T, F)
    assert lines.count(key) == 1
    assert review_done.STICKY_FP_RE.fullmatch(key)
    assert slim_review.hold_line(slim) in lines
    non_blank = [ln for ln in lines if ln.strip()]
    assert non_blank[-1] == fidelity.STICKY_MARKER and non_blank[-2] == "NOT READY"
    plain = compose()
    assert review_done.STICKY_FP_PREFIX not in plain
    assert keyed.replace(key + "\n", "") == plain


def test_build_prompt_harness_section_outside_fences():
    section = "## jsb-native test result (harness)\n\n- State: failed"
    kw = dict(_FIXED, pr_body="```\nbody fence\n```", plan_text="# Plan\n```\nx\n```")
    prompt = slim_review.build_prompt(_small_diff(), **kw, harness_checks=section)
    assert prompt.count(section) == 1
    before = prompt[:prompt.index(section)]
    fence = None
    for line in before.splitlines():
        ticks = line[:len(line) - len(line.lstrip("`"))]
        if fence is None and len(ticks) >= 3:
            fence = ticks
        elif fence is not None and line == fence:
            fence = None
    assert fence is None, "the harness section sits inside an open fence"
    assert "Title: " in before and "## Changed files" not in before
    assert "## Plan" not in before


def test_build_prompt_empty_harness_section_byte_identical():
    plain = slim_review.build_prompt(_small_diff(), **_FIXED)
    assert slim_review.build_prompt(_small_diff(), **_FIXED, harness_checks="") == plain
    assert _sha(plain) == "46d30c971aa46c6214804427457a7d9710278ab3a676db9d0f7ee87c395b41ab"


def test_run_threads_harness_section_to_the_prompt(tmp_path):
    llm = _RecordingLlm()
    slim_review.run(llm, str(tmp_path), _small_diff(), "", 1, "T", "B", "", None,
                    harness_checks="## harness says")
    assert any("## harness says" in str(part) for part in llm.calls[0])


_LEFT_OUT = ["M lib/helper.py", "A tests/test_tool.py", "D gone.txt"]


def _note(prompt):
    return prompt.split("## Partial diff", 1)[1].split("\n\n## Changed files", 1)[0]


def test_partial_note_lists_every_left_out_file():
    plain = slim_review.build_prompt(_small_diff(), **_FIXED)
    prompt = slim_review.build_prompt(_small_diff(), **_FIXED, left_out=_LEFT_OUT)
    assert "```text\n" + "\n".join(_LEFT_OUT) + "\n```" in _note(prompt)
    assert prompt.index("## Partial diff") < prompt.index("## Diff")
    assert prompt.replace("## Partial diff" + _note(prompt) + "\n\n", "") == plain


def test_partial_note_forbids_missing_reports_for_listed_files():
    note = _note(slim_review.build_prompt(_small_diff(), **_FIXED, left_out=_LEFT_OUT))
    assert "Do not report a listed file" in note
    assert "missing from the diff or the PR" in note


def test_partial_note_keeps_unlisted_promises_reportable():
    note = _note(slim_review.build_prompt(_small_diff(), **_FIXED, left_out=_LEFT_OUT))
    assert "on neither list is still missing, and you report it as usual" in note


def test_partial_note_keeps_real_defects_reportable():
    note = _note(slim_review.build_prompt(_small_diff(), **_FIXED, left_out=_LEFT_OUT))
    assert "A real defect you see there is still a finding." in note
    assert "report the work only when it is not there" in note


@pytest.mark.parametrize("empty", [(), [], None])
def test_partial_note_empty_is_byte_identical(empty):
    plain = slim_review.build_prompt(_small_diff(), **_FIXED)
    prompt = slim_review.build_prompt(_small_diff(), **_FIXED, left_out=empty)
    assert prompt == plain
    # Nothing sits between the checklist and the file list, not even an empty part.
    assert f"- {slim_review.SECURITY_CHECKLIST[-1]}\n\n## Changed files" in prompt


def test_partial_note_cut_names_the_hidden_count():
    many = [f"A dir/file_{i:04d}.py" for i in range(400)]
    note = _note(slim_review.build_prompt(_small_diff(), **_FIXED, left_out=many))
    shown = note.count("A dir/file_")
    assert 0 < shown < 400
    assert f"The PR changes {400 - shown} more file(s)" in note
    assert "you report it as usual" not in note


def test_partial_note_backtick_path_stays_fenced():
    prompt = slim_review.build_prompt(_small_diff(), **_FIXED, left_out=["A we```ird.py"])
    assert "````text\nA we```ird.py\n````" in prompt


def test_cut_note_scopes_the_file_list_to_a_partial_diff():
    big = _big_diff()
    assert "names every file. Read" in slim_review.build_prompt(big, **_FIXED)
    assert "names every file in this diff. Read" in slim_review.build_prompt(
        big, **_FIXED, left_out=_LEFT_OUT)


def test_partial_prompt_with_every_part_full_stays_under_adapter_cap():
    many = [f"A dir/file_{i:04d}.py" for i in range(400)]
    prompt = slim_review.build_prompt(
        _big_diff(), "P" * 50_000, "", "t", "B" * 50_000, "/wt",
        master_context="M" * 50_000, diff_file="/d/pr.diff", left_out=many)
    assert len(prompt.encode()) <= slim_review.MAX_PROMPT_BYTES


def test_run_threads_left_out_to_the_prompt(tmp_path):
    prompts = []

    class _PromptLLM:
        def call_tooled(self, stage, model, prompt, **kw):
            prompts.append(prompt)
            return "VERDICT: READY\nIMPORTANT: none\nNITS: none\n"

    slim_review.run(_PromptLLM(), str(tmp_path), _small_diff(), "", 1, "t", "b", "",
                    lambda _m: None, left_out=_LEFT_OUT)
    assert "A tests/test_tool.py" in _note(prompts[0])


@pytest.mark.skipif(os.environ.get("SLIM_REVIEW_LIVE") != "1",
                    reason="live Opus seat run; set SLIM_REVIEW_LIVE=1")
def test_live_seat_does_not_report_left_out_file_as_missing(tmp_path):
    from harness.adapters.llm import ClaudeCli
    from harness.state import UsageLedger

    # The seat runs in tmp_path, and the CLI finds the reviewer agent under its cwd.
    agents = tmp_path / ".claude" / "agents"
    agents.mkdir(parents=True)
    (agents / "pr-slim-reviewer.md").write_text(Path(AGENT_DEF).read_text())
    (tmp_path / "bin").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "bin/tool.py").write_text("def double(n):\n    return n * 2\n")
    (tmp_path / "tests/test_tool.py").write_text(
        "from bin.tool import double\n\n\ndef test_double():\n    assert double(2) == 4\n")
    diff = ("diff --git a/bin/tool.py b/bin/tool.py\n--- a/bin/tool.py\n+++ b/bin/tool.py\n"
            "@@ -1,2 +1,2 @@\n def double(n):\n-    return n + n\n+    return n * 2\n")
    plan = "Change `double` in bin/tool.py and prove it with a new test, tests/test_tool.py."
    llm = ClaudeCli(UsageLedger(), out_dir=str(tmp_path))
    try:
        rec = slim_review.run(llm, str(tmp_path), diff, plan, 1, "fix: double", plan, "",
                              lambda _m: None, left_out=["A tests/test_tool.py"])
    finally:
        llm.close()
    assert not rec["degraded"], rec
    assert not [f for f in rec["important"] if "test_tool" in f], rec
