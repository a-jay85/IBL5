"""The jsb-native proof check: which commit counts, which answers hold, and what it publishes.

Each test builds a real jsb-native repo and a real IBL5 repo in a temp folder. Only the fetch
and the GitHub reply are faked.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS_ROOT)

from harness import jsb_proof

# Spelled out, not read from the module, so a wrong constant there fails a test here.
TESTS = "tools/parity_loop/tests/"
PROOF_FILE = TESTS + "test_offseason_record.py"
PROOF_NAME = "test_happy_path_writes_contract_b"
FIXTURES = Path(__file__).parent / "fixtures" / "jsb_proof"
COMMAND = (f"`cd /w/jsb-m3/jsb-native && python3 -m pytest {PROOF_FILE} -q "
           f"-k {PROOF_NAME}`")
IBL5_PROOF = "`cd tools/postplan-harness && python3 -m pytest tests/test_x.py -k test_local`"


def _git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@localhost",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, text=True).stdout.strip()


def _commit(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "c")
    return _git(root, "rev-parse", "HEAD")


class World:
    """A jsb-native repo whose main head changed the proof test, plus an IBL5 repo."""

    def __init__(self, tmp, *, proof_file=PROOF_FILE, name=PROOF_NAME, allow=""):
        self.jsb, self.ibl5 = tmp / "jsb-native", tmp / "ibl5"
        for root in (self.jsb, self.ibl5):
            root.mkdir()
            _git(root, "init", "-q")
        _commit(self.ibl5, {"tools/a.py": "def test_local():\n    pass\n"})
        self.base = _commit(self.jsb, {
            TESTS + "skip_allowlist.txt": "# nodeid<TAB>reason\n" + allow,
            TESTS + "test_other.py": "def test_other():\n    pass\n"})
        self.sha = self.add({proof_file: f"def {name}():\n    pass\n"})

    def add(self, files):
        sha = _commit(self.jsb, files)
        _git(self.jsb, "update-ref", "refs/remotes/origin/main", sha)
        return sha

    def check(self, plan="", body="", gh=None, **kw):
        runs = gh if gh is not None else [run(self.sha)]
        reply = runs if callable(runs) else (
            lambda _path: {"total_count": len(runs), "check_runs": runs})
        kw.setdefault("fetch", lambda: None)
        kw.setdefault("jsb_root", self.jsb)
        return jsb_proof.check(plan_text=plan, pr_body=body, ibl5_root=self.ibl5,
                               gh_json=reply, **kw)


def run(sha, **over):
    return {"id": 1, "name": "parity-tests", "head_sha": sha, "status": "completed",
            "conclusion": "success", "app": {"slug": "github-actions"}, **over}


def plan_of(proof=COMMAND, sha=None, critical=""):
    marker = f"**jsb-native commit:** {sha}\n" if sha else ""
    files = f"\n## Critical Files\n\n{critical}\n" if critical else ""
    return f"# P\n\n## Outcome\n\n**Proof:** {proof}\n{marker}\n## Context\n\nwords\n{files}"


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


# ---------------------------------------------------------------- parsing (Row 11)

def test_marker_parses_full_sha(world):
    got = world.check(plan_of(sha=world.sha))
    assert (got.state, got.patch_key) == ("pass", world.sha)
    assert got.levels == ("jsb-native",)


@pytest.mark.parametrize("bad", ["short", "upper", "tail"])
def test_marker_short_sha_is_malformed(world, bad):
    text = {"short": world.sha[:12], "upper": "A" * 40, "tail": world.sha + " landed"}[bad]
    assert world.check(plan_of(sha=text)).state == "malformed-marker"


def test_two_marker_lines_are_malformed(world):
    sha = f"{world.sha}\n**jsb-native commit:** {world.base}"
    assert world.check(plan_of(sha=sha)).state == "malformed-marker"


def test_marker_ignores_midline_prose(world):
    prose = f"The line **jsb-native commit:** {world.sha} goes under Outcome."
    plan = plan_of(IBL5_PROOF).replace("**Proof:**", prose + "\n**Proof:**")
    assert world.check(plan).state == "none"


def test_marker_outside_the_outcome_section_is_ignored(world):
    plan = plan_of(IBL5_PROOF) + f"\n## Phase 1\n\n**jsb-native commit:** {world.sha}\n"
    assert world.check(plan).state == "none"


def test_proof_parses_pytest_command_shape():
    assert jsb_proof.parse_proof(COMMAND) == (PROOF_FILE, PROOF_NAME)
    tail = f"`python3 -m pytest {PROOF_FILE}::T::{PROOF_NAME}[a-b]`"
    assert jsb_proof.parse_proof(tail) == (PROOF_FILE, PROOF_NAME)


def test_proof_parses_bare_name_shape():
    assert jsb_proof.parse_proof(f"`{PROOF_NAME}`") == ("", PROOF_NAME)


def test_proof_parses_path_case_shape():
    line = f"`{PROOF_FILE}` case `{PROOF_NAME}` (jsb-native repo)"
    assert jsb_proof.parse_proof(line) == (PROOF_FILE, PROOF_NAME)


def test_proof_parses_dotted_unittest_shape():
    line = "`tests.test_m3_chain.DoneCheckTest.test_all_clean_one_head_is_done`"
    assert jsb_proof.parse_proof(line) == (
        TESTS + "test_m3_chain.py", "test_all_clean_one_head_is_done")


@pytest.mark.parametrize("proof", [
    f"`cd x/jsb-native && pytest {PROOF_FILE} -k 'test_a and test_b'`",
    f"`pytest {PROOF_FILE}`",
    "`cd x/jsb-native && pytest`"])
def test_proof_without_one_test_name_holds(world, proof):
    assert world.check(plan_of(proof, world.sha)).state == "proof-unparsed"


# ---------------------------------------------------------------- states (Row 12)

def test_green_clears(world):
    got = world.check(plan_of(sha=world.sha))
    assert got.state == "pass" and PROOF_NAME in got.reason


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "skipped", "neutral", None])
def test_red_holds(world, conclusion):
    got = world.check(plan_of(sha=world.sha), gh=[run(world.sha, conclusion=conclusion)])
    assert got.state == "failed"


def test_pending_holds(world):
    gh = [run(world.sha, status="in_progress", conclusion="success")]
    assert world.check(plan_of(sha=world.sha), gh=gh).state == "pending"


def test_missing_job_holds(world):
    assert world.check(plan_of(sha=world.sha), gh=[]).state == "missing-job"
    other = [run(world.sha, name="payload-guard")]
    assert world.check(plan_of(sha=world.sha), gh=other).state == "missing-job"


def _raise(_path):
    raise RuntimeError("HTTP 502 private text")


@pytest.mark.parametrize("gh", [
    _raise, lambda _p: {}, lambda _p: "nope", lambda _p: {"check_runs": [{"name": "parity-tests"}]}])
def test_api_error_holds(world, gh):
    got = world.check(plan_of(sha=world.sha), gh=gh)
    assert got.state == "could-not-run" and "private" not in got.reason


def test_truncated_run_list_holds_as_missing_answer(world):
    def gh(_path):
        return {"total_count": 101, "check_runs": [run(world.sha)]}
    assert world.check(plan_of(sha=world.sha), gh=gh).state == "could-not-run"


def test_fetch_failure_is_missing_answer(world):
    def fetch():
        raise RuntimeError("no network")
    assert world.check(plan_of(sha=world.sha), fetch=fetch).state == "could-not-run"


@pytest.mark.parametrize("root", [None, Path("/nonexistent/jsb-native")])
def test_missing_checkout_holds(world, root):
    assert world.check(plan_of(sha=world.sha), jsb_root=root).state == "could-not-run"


@pytest.mark.parametrize("entry", [
    PROOF_FILE + "::" + PROOF_NAME, PROOF_FILE + "::SomeClass::" + PROOF_NAME,
    "parity_loop/tests/test_offseason_record.py::" + PROOF_NAME, PROOF_FILE,
    PROOF_FILE + "::SomeClass"])
def test_skipped_proof_test_holds(tmp_path, entry):
    world = World(tmp_path, allow=f"{entry}\tneeds the real game binary\n")
    assert world.check(plan_of(sha=world.sha)).state == "skipped"


def test_parametrized_skipped_proof_holds(tmp_path):
    world = World(tmp_path, allow=f"{PROOF_FILE}::{PROOF_NAME}[a-1]\tneeds the binary\n")
    assert world.check(plan_of(sha=world.sha)).state == "skipped"


def test_unrelated_skipped_entry_clears(tmp_path):
    allow = (f"{PROOF_FILE}::test_elsewhere\tneeds the binary\n"
             f"{TESTS}test_other.py::{PROOF_NAME}\tneeds the binary\n")
    world = World(tmp_path, allow=allow)
    assert world.check(plan_of(sha=world.sha)).state == "pass"


def test_not_on_main_holds(world):
    off = _commit(world.jsb, {PROOF_FILE: f"def {PROOF_NAME}():\n    return\n"})
    assert world.check(plan_of(sha=off), gh=[run(off)]).state == "not-on-main"
    assert world.check(plan_of(sha="0" * 40), gh=[run("0" * 40)]).state == "not-on-main"


def test_stale_commit_holds(world):
    later = world.add({TESTS + "test_other.py": "def test_other():\n    return\n"})
    assert world.check(plan_of(sha=later), gh=[run(later)]).state == "stale"


def test_head_sha_mismatch_holds(world):
    assert world.check(plan_of(sha=world.sha), gh=[run(world.base)]).state == "missing-job"


def test_wrong_app_holds(world):
    for app in ({"slug": "other"}, {}, None):
        assert world.check(plan_of(sha=world.sha),
                           gh=[run(world.sha, app=app)]).state == "missing-job"


def test_latest_rerun_wins(world):
    old_red = run(world.sha, id=9, conclusion="failure")
    new_green = run(world.sha, id=10)
    plan = plan_of(sha=world.sha)
    assert world.check(plan, gh=[old_red, new_green]).state == "pass"
    old_green, new_red = dict(new_green, id=9), dict(old_red, id=10)
    assert world.check(plan, gh=[old_green, new_red]).state == "failed"


def test_no_marker_with_jsb_work_holds(world):
    got = world.check(plan_of())
    assert got.state == "no-marker" and got.patch_key == ""
    listed = plan_of(IBL5_PROOF, critical="- `jsb-native/tools/x.py` adds a thing")
    assert world.check(listed).state == "no-marker"
    rec = jsb_proof.apply_hold({"verdict": "READY", "important": []}, got)
    assert "**jsb-native commit:**" in rec["important"][0]


@pytest.mark.parametrize("cd", ["cd jsb-native", 'cd "jsb-native"', "cd ./jsb-native",
                                "cd /w/jsb-native"])
def test_no_marker_with_cd_into_jsb_holds(world, cd):
    plan = plan_of(f"`{cd} && python3 -m pytest -k test_nope`")
    assert world.check(plan).state == "no-marker"


def test_cd_into_a_longer_folder_name_is_neutral(world):
    plan = plan_of("`cd /w/jsb-native-tests-before-merge && python3 -m pytest -k test_local`")
    assert world.check(plan).state == "none"


@pytest.mark.parametrize("command", [
    "cd tools/parity_loop && python3 -m pytest tests/test_new.py",
    "cd tools/parity_loop && python3 -m pytest -k 'test_a or test_b'",
    "cd tools/vm && python3 -m pytest test_new.py"])
def test_proof_run_from_a_jsb_only_folder_holds(world, command):
    assert world.check(plan_of(f"`{command}`")).state == "no-marker"
    assert world.check(plan_of(f"`{command}`", world.sha)).state == "proof-unparsed"


def test_ibl5_proof_green_job_clears(world):
    plan = plan_of(IBL5_PROOF, world.sha, critical="- `jsb-native/tools/x.py` adds a thing")
    assert world.check(plan).state == "pass"
    assert world.check(plan, gh=[run(world.sha, conclusion="failure")]).state == "failed"
    bare = plan_of("`test_local`", world.sha)
    assert world.check(bare).state == "pass"
    none = plan_of("no automated test: a person looks at it", world.sha)
    assert world.check(none).state == "pass"


def test_proof_missing_from_the_commit_holds(world):
    for name in ("test_gone", "test_happy_path"):
        plan = plan_of(f"`{PROOF_FILE}` case `{name}`", world.sha)
        assert world.check(plan).state == "proof-missing"
    assert world.check(plan_of("`test_nowhere`", world.sha)).state == "proof-missing"


@pytest.mark.parametrize("shape", [
    "`{0}` in `test_moves.py`",
    "`cd tools/parity_loop && python3 -m pytest tests/test_moves.py -k {0}`",
    "`cd tools/parity_loop && python3 -m pytest tests/test_moves.py::{0}`",
    "`cd jsb-native && python3 -m pytest -k {0}`"])
def test_proof_without_a_jsb_path_is_still_checked(world, shape):
    """A name IBL5 does not define is looked up in jsb-native, never dropped."""
    assert world.check(plan_of(shape.format("test_nope"), world.sha)).state == "proof-missing"
    real = shape.format(PROOF_NAME)
    got = world.check(plan_of(real, world.sha))
    assert got.state == "pass" and PROOF_NAME in got.reason
    assert world.check(plan_of(real)).state == "no-marker"


def test_ibl5_shell_proof_is_not_searched_in_jsb(world):
    _commit(world.ibl5, {"bin/test-foo": "test_shell_case() {\n  :\n}\n"})
    got = world.check(plan_of("`bin/test-foo` case `test_shell_case`", world.sha))
    assert got.state == "pass" and "no jsb-native proof test was checked" in got.reason


def test_green_proof_in_two_files_is_ambiguous(world):
    sha = world.add({TESTS + "test_twin.py": f"def {PROOF_NAME}():\n    pass\n"})
    got = world.check(plan_of(f"`{PROOF_NAME}`", sha), gh=[run(sha)])
    assert got.state == "proof-ambiguous"


def test_green_before_the_skip_gate_holds(world):
    _git(world.jsb, "rm", "-q", TESTS + "skip_allowlist.txt")
    sha = world.add({PROOF_FILE: f"def {PROOF_NAME}():\n    return\n"})
    assert world.check(plan_of(sha=sha), gh=[run(sha)]).state == "pre-gate"


# ---------------------------------------------------------------- neutral (Row 13)

def _same_record(result):
    rec = {"verdict": "READY", "important": [], "nits": []}
    return jsb_proof.apply_hold(rec, result) is rec


def _no_network(*_a):
    raise AssertionError("a PR with no jsb-native work must not reach GitHub")


def test_no_jsb_work_is_neutral(world):
    for plan in (plan_of(IBL5_PROOF), plan_of("`test_local`"), "# P\n\nno outcome\n", ""):
        got = world.check(plan, gh=_no_network, fetch=_no_network)
        assert got.state == "none", (plan, got)
        assert _same_record(got)
        assert jsb_proof.harness_section(got) == ""
    assert _same_record(None) and jsb_proof.harness_section(None) == ""


def test_reference_only_path_is_neutral(world):
    plan = plan_of(IBL5_PROOF, critical="- `jsb-native/tools/x.py` (reference only)")
    assert world.check(plan).state == "none"


@pytest.mark.parametrize("mark,state", [
    ("(reference)", "none"), ("(read-only)", "none"), ("(read-only reference)", "none"),
    ("(verify)", "none"), ("(verification)", "none"), ("(template)", "none"),
    ("(no-edit)", "none"), ("(no-change)", "none"), ("(unchanged)", "none"),
    ("(context)", "none"), ("(conditional)", "no-marker"),
    ("(conditional: only if the reference moves)", "no-marker"), ("(new)", "no-marker")])
def test_critical_file_markers(world, mark, state):
    plan = plan_of(IBL5_PROOF, critical=f"- `jsb-native/tools/x.py` {mark}")
    assert world.check(plan).state == state


@pytest.mark.parametrize("entry,state", [
    ("- `$JW/tools/parity_loop/loop.py` (conditional; outside the IBL5 diff)", "no-marker"),
    ("- `$JW/parity/starts.json` (conditional; jsb-native file)", "no-marker"),
    ("- `tools/parity_loop/fixer.py` (Phase 4)", "no-marker"),
    ("- `/w/jsb-native/go.mod` (new)", "no-marker"),
    ("- `jsb-native/a.py` (reference: edited in the jsb-native scratch clone)", "no-marker"),
    ("- `jsb-native/a.py` (context: created in the jsb-native PR)", "no-marker"),
    ("- `jsb-native/a.py` (reference; outside the IBL5 diff)", "no-marker"),
    ("- `$JW/tools/vm/simdays.py` (read-only reference)", "none"),
    ("- `$HOME/.claude/settings.json` (new)", "none"),
    ("- `.gitignore` adds a `jsb-native/` stanza", "none"),
    ("- `bin/jsb-native-sync` (new)", "none"),
    ("Nothing under `jsb-native/` is copied into the repo.", "none"),
    ("- Nothing under `jsb-native/` is copied into the repo.", "none")])
def test_critical_file_path_decides(world, entry, state):
    """The entry's own path counts as work. A mention of the repo does not."""
    assert world.check(plan_of(IBL5_PROOF, critical=entry)).state == state


def test_unlanded_proof_beside_a_context_entry_holds(world):
    entry = "- `jsb-native/tools/parity_loop/tests/test_new.py` (context)"
    assert world.check(plan_of("`test_unlanded`", critical=entry)).state == "no-marker"
    assert world.check(plan_of("`test_local`", critical=entry)).state == "none"


@pytest.mark.parametrize("word", ["TBD", "pending"])
def test_placeholder_commit_holds(world, word):
    assert world.check(plan_of(IBL5_PROOF, word)).state == "malformed-marker"


def test_commented_out_test_is_not_a_proof(world):
    sha = world.add({PROOF_FILE: "# def test_ghost():\n#     pass\n"})
    for proof in (f"`{PROOF_FILE}` case `test_ghost`", "`test_ghost`"):
        assert world.check(plan_of(proof, sha), gh=[run(sha)]).state == "proof-missing"
    _commit(world.ibl5, {"tools/b.py": "# def test_happy_path():\n"})
    assert not jsb_proof._in_ibl5(world.ibl5, "test_happy_path")
    assert jsb_proof._in_ibl5(world.ibl5, "test_local")


def test_prose_mention_is_neutral(world):
    body = (f"This talks about jsb-native.\n**jsb-native commit:** {world.sha}\n"
            f"**Proof:** {COMMAND}\n<!-- outcome-line -->\n**Proof:** {IBL5_PROOF}\n"
            "<!-- /outcome-line -->\n")
    assert world.check(body=body).state == "none"
    plan = plan_of(IBL5_PROOF).replace("words", "jsb-native is mentioned here")
    assert world.check(plan, body=f"**jsb-native commit:** {world.sha}").state == "none"


@pytest.mark.parametrize("marker", ["full", "pending", "none"])
def test_body_written_from_the_plan_gives_the_plan_answer(world, marker):
    """A run that cannot find the plan reads the PR body the harness wrote from it."""
    from harness import classify
    sha = {"full": world.sha, "pending": "pending", "none": None}[marker]
    plan = plan_of(sha=sha)
    with_plan = world.check(plan)
    # The plan has no **Outcome:** line, so the runner passes None for it.
    body = classify.upsert_outcome_line(
        "## Summary\n\nDoes a thing.\n", None,
        f"{COMMAND}", jsb_proof.marker_lines(plan))
    without_plan = world.check(body=body)
    assert (without_plan.state, without_plan.patch_key) == (with_plan.state, with_plan.patch_key)
    assert with_plan.state == {"full": "pass", "pending": "malformed-marker",
                               "none": "no-marker"}[marker]


def test_pending_marker_without_outcome_line_still_holds_from_body(world):
    """Review r4970327016: no **Outcome:** line must not drop the jsb-native line."""
    from harness import classify
    plan = ("# P\n\n## Outcome\n\n**jsb-native commit:** pending\n\n## Context\n\nwords\n"
            "\n## Critical Files\n\n- `tools/parity_loop/loop.py`\n")
    assert world.check(plan).state == "malformed-marker"
    body = classify.upsert_outcome_line(
        "## Summary\n\nDoes a thing.\n", None, None, jsb_proof.marker_lines(plan))
    assert "**jsb-native commit:** pending" in body
    assert "Outcome to prove" not in body
    assert world.check(body=body).state == "malformed-marker"


@pytest.mark.parametrize("proof,entry", [
    (IBL5_PROOF, "- `jsb-native/tools/x.py` adds a thing"),
    (IBL5_PROOF, "- `tools/parity_loop/loop.py` adds a thing"),
    (IBL5_PROOF, "- `jsb-native/tools/x.py` (reference only)"),
    ("`test_unlanded`", "- `jsb-native/tools/x.py` (reference only)"),
    ("`test_local`", "- `jsb-native/tools/x.py` (reference only)"),
    (IBL5_PROOF, "- `jsb-native/tools/x.py` (reference only) edited in jsb-native"),
])
@pytest.mark.parametrize("marker", ["full", "none"])
def test_body_carries_critical_files_answer(world, proof, entry, marker):
    """Critical Files never reach the body; the files line must carry the same answer."""
    from harness import classify
    plan = plan_of(proof, {"full": world.sha, "none": None}[marker], critical=entry)
    body = classify.upsert_outcome_line(
        "## Summary\n\nDoes a thing.\n", None, proof, jsb_proof.marker_lines(plan))
    assert "tools/x.py" not in body and "loop.py" not in body
    got, want = world.check(body=body), world.check(plan)
    assert (got.state, got.patch_key) == (want.state, want.patch_key)


def test_garbled_files_line_holds(world):
    body = (f"<!-- outcome-line -->\n**Proof:** {IBL5_PROOF}\n**jsb-native files:** ???\n"
            "<!-- /outcome-line -->\n")
    assert world.check(body=body).state == "no-marker"


def test_marker_lines_skips_lines_outside_outcome(world):
    plan = plan_of() + f"\n## Phase 1\n\n**jsb-native commit:** {world.sha}\n"
    assert jsb_proof.marker_lines(plan) is None
    assert jsb_proof.marker_lines("") is None


# ---------------------------------------------------------------- output (Row 14)

def test_harness_section_omits_logs(world):
    noisy = run(world.sha, conclusion="failure", output={"title": "SECRET", "text": "SECRET"})
    got = world.check(plan_of(sha=world.sha), gh=[noisy])
    section = jsb_proof.harness_section(got)
    assert section.startswith("## jsb-native test result (harness)\n")
    for want in ("State: failed", world.sha, "Job: parity-tests"):
        assert want in section
    held = jsb_proof.apply_hold({"verdict": "READY", "important": ["first"]}, got)
    assert held["verdict"] == "NOT READY" and held["important"][0] == "first"
    assert held["important"][1].startswith(
        f"jsb-native tests not green: failed on {world.sha[:12]} (")
    assert "SECRET" not in section + json.dumps(held)


def _held_text(state, patch_key="a" * 40):
    result = SimpleNamespace(state=state, patch_key=patch_key,
                             reason="no answer yet")
    return jsb_proof.apply_hold({"verdict": "READY", "important": []}, result)["important"][-1]


@pytest.mark.parametrize("patch_key", ["a" * 40, ""])
@pytest.mark.parametrize("state", ["pending", "could-not-run"])
def test_transient_states_match_their_own_finding(state, patch_key):
    assert jsb_proof.is_transient_finding(_held_text(state, patch_key)) is True


@pytest.mark.parametrize("state", [
    "missing-job", "failed", "proof-ambiguous", "proof-missing", "pre-gate", "skipped",
    "stale", "no-marker", "malformed-marker"])
def test_settled_states_are_not_transient(state):
    assert jsb_proof.is_transient_finding(_held_text(state)) is False
    assert jsb_proof.is_transient_finding(_held_text(state, "")) is False


@pytest.mark.parametrize("text", [
    "jsb-native tests not green: pending on aaaaaaaaaaaa (x). Also `a.php:3` drops the lock",
    "jsb-native tests not green: pending on aaaaaaaaaaaa (x). Also `a.php:3` drops the lock (row is lost).",
    "jsb-native tests not green: pending on aaaaaaaaaaaa (x).\n`a.php:3` drops the lock (row is lost).",
    "`a.php:3` says jsb-native tests not green: pending on aaaaaaaaaaaa (x).",
    "jsb-native tests not green: pending on the owner's reply (see the thread).",
    "jsb-native tests not green: pending-review on aaaaaaaaaaaa (x).",
    "",
])
def test_near_miss_text_is_not_transient(text):
    assert jsb_proof.is_transient_finding(text) is False


def test_cli_rejects_unknown_flag(tmp_path):
    body = tmp_path / "body.md"
    body.write_text("hi", encoding="utf-8")
    with pytest.raises(SystemExit) as stop:
        jsb_proof.main(["--body", str(body), "--ibl5-root", str(tmp_path),
                        "--jsb-root", str(tmp_path), "--bogus"])
    assert stop.value.code == 2


def test_cli_exit_codes(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(jsb_proof, "_fetch", lambda _root: None)
    body, plan, reply = (tmp_path / n for n in ("body.md", "plan.md", "gh.json"))
    body.write_text("", encoding="utf-8")
    reply.write_text(json.dumps({"total_count": 1, "check_runs": [run(world.sha)]}),
                     encoding="utf-8")
    args = ["--body", str(body), "--plan", str(plan), "--gh-fixture", str(reply),
            "--jsb-root", str(world.jsb), "--ibl5-root", str(world.ibl5)]
    for text, code, word in ((plan_of(sha=world.sha), 0, "pass:"), (plan_of(), 1, "no-marker:"),
                             (plan_of(IBL5_PROOF), 0, "none:")):
        plan.write_text(text, encoding="utf-8")
        assert jsb_proof.main(args) == code
        assert capsys.readouterr().out.startswith(word)


# ---------------------------------------------------------------- replays (Row 18)

def _replay(tmp_path, pr, proof_file, name):
    world = World(tmp_path, proof_file=proof_file, name=name)
    body = (FIXTURES / f"pr{pr}-body.md").read_text(encoding="utf-8")
    end = "<!-- /outcome-line -->"
    assert body.count(end) == 1
    marked = body.replace(end, f"**jsb-native commit:** {world.sha}\n{end}")
    assert world.check(body=body).state == "no-marker"
    assert world.check(body=marked).state == "pass"
    assert world.check(body=marked, gh=[run(world.sha, conclusion="failure")]).state == "failed"


def test_replay_pr4834_green_clears_absent_holds(tmp_path):
    _replay(tmp_path, 4834, PROOF_FILE, PROOF_NAME)


def test_replay_pr4839_green_clears_absent_holds(tmp_path):
    _replay(tmp_path, 4839, TESTS + "test_offseason_moves_real.py",
            "test_real_apply_twice_is_byte_stable_and_lands")


CHANGED_NOTES = [
    "(context: edited in the private jsb-native repo; the IBL5 diff stays empty)",
    "(context: edited in the separate jsb-native repo, outside this diff)",
    "(reference: committed to jsb-native main, outside this diff)",
    "(context: separate jsb-native repo, Phase 4)",
    "(context: jsb-native repo, committed there in Phases 4, 6, 7)",
    "(reference — modified in the jsb-native repo)",
    "(context — edited in the private jsb-native repo; the IBL5 diff stays empty)",
    "(reference — edited in the private jsb-native repo)",
    "(reference — gitignored nested repo, committed to jsb-native main, outside this diff)",
    "(context — NEW in the jsb-native repo)",
    "(context) — NEW in the jsb-native repo.",
    "(context: separate jsb-native repo, Phase 4)",
    "(context — jsb-native repo)",
    "(context — jsb-native repo, conditional)",
    "(context — edited in the separate jsb-native repo, outside this diff)",
    "(context — jsb-native repo, committed there in Phases 4, 6, 7)",
    "(no-edit): private repo; the Phase-2e note lands there under its own commit, never in the IBL5 diff.",
    "(reference — extended in jsb-native main)",
    "(reference: lands on jsb-native main)",
    "(reference) added to jsb-native main",
    "(reference) written in jsb-native",
    "(reference) not in this PR, changed there",
    "(reference) not in this PR but changed in jsb-native",
    "(reference) not only read, but edited there",
    "(no-edit) changed there",
    "(no-change: committed in jsb-native)",
    "(reference) nothing else in this PR needs the file changed there",
    "(reference) not edited there. A test is added in jsb-native",
    "(reference) no IBL5 diff - edited in jsb-native",
    "(reference) not in this PR though changed in jsb-native",
    "(reference) not in this PR, although edited there",
    "(reference) a file not in IBL5 that is edited in jsb-native",
    "(reference) not in IBL5, a file which is edited there",
    "(reference) no copy here where it is changed there",
    "(reference) not by the author who edited there",
    "(reference) not just modified in jsb-native; new tests too",
    "(reference) not merely edited there",
    "(reference) not an IBL5 file edited in jsb-native",
    "(reference) no IBL5 diff once edited there",
    "(reference) no IBL5 diff once it is edited there",
    "(reference) not visible here until changed in jsb-native",
    "(reference) nothing shows here until it is changed there",
    "(reference) updated in the jsb-native repo",
    "(context: edited in the private `jsb-native` repo)",
    "(reference) committed to `jsb-native` main",
    "(context: separate `jsb-native` repo, Phase 4)",
    "(context: `jsb-native/template.py` is its neighbour)",
    "(reference) not yet edited in jsb-native",
    "(reference) not yet been changed there",
    "(reference) edited in the gitignored jsb-native repo",
    "(reference) edited in the private gitignored jsb-native repo",
    "(reference) edited in our own private jsb-native repo",
    "(reference) changed in the sibling jsb-native checkout",
    "(reference) added in the sibling jsb-native checkout",
    "(reference) updated in the separate jsb-native repo",
    "(reference) edited in the tools folder of jsb-native",
    "(reference) edited inside jsb-native",
    "(reference) edited in the **jsb-native** repo",
    "(reference) edited in the _jsb-native_ repo",
    "(reference) edited in the [jsb-native](https://example.com) repo",
    "(reference) nothing except the driver is edited in jsb-native",
    "(reference) nothing other than the driver is changed there",
    "(reference) nothing in IBL5 gets edited in jsb-native",
    "(reference) none in this PR, changed there",
    "(reference) nothing in this diff is changed there",
    "(reference) edited in a-jay85/jsb-native",
    "(reference) edited in ~/GitHub/jsb-native",
    "(reference) edited in `~/GitHub/jsb-native`",
    "(reference) edited in the private, gitignored jsb-native repo",
    "(reference) edited in the (private) jsb-native repo",
    "(reference) edited in the nested repo (jsb-native)",
    "(reference) edited in the nested repo (jsb-native repo)",
    "(reference) file added in Phase 3 to jsb-native",
    "(reference) edited by Phase 4 in jsb-native",
    "(reference) committed in Phases 4, 6 and 7 to jsb-native main",
    "(reference) edited in Phase 4 there",
    "(reference) edited only in jsb-native",
    "(reference) outside the IBL5 diff",
    "(reference) not this diff",
]
READ_ONLY_NOTES = [
    "(reference)",
    "(read-only reference)",
    "(read-only reference: run in Phase 4)",
    "(reference) in the jsb-native repo; land protocol the driver reuses.",
    "(read-only reference) — the 216.58 derivation; outside doc-freshness scope, not edited.",
    "(read-only reference) — the source artifact for the formulas; NOT modified.",
    "(read-only reference) — NOT modified in the private jsb-native repo.",
    "(reference) — never edited in the private jsb-native repo.",
    "(read-only reference) — NOT modified in jsb-native.",
    "(reference) — never edited in the jsb-native repo.",
    "(read-only reference) — nothing is edited there.",
    "(read-only reference) nothing changed in jsb-native.",
    "(read-only reference) no file is changed there.",
    "(read-only reference) no file changed there.",
    "(read-only reference) not to be changed there.",
    "(read-only reference) never actually edited there.",
    "(read-only reference) it is not being changed there.",
    "(read-only reference) Nothing in this file is changed there.",
    "(read-only reference) isn't edited in jsb-native.",
    "(reference) never added to jsb-native.",
    "(reference: new file in the jsb-native scratch clone)",
    "(reference: edited only if an existing test needs the new entry)",
    "(context — jsb-native repo, left unchanged)",
    "(reference) never edited in the `jsb-native` repo.",
    "(read-only reference) read beside `jsb-native/tools/a.py`.",
    "(read-only reference) **not** edited in the **jsb-native** repo.",
    "(read-only reference) never edited in the gitignored jsb-native repo.",
    "(read-only reference) nothing is edited in the sibling jsb-native checkout.",
    "(reference) the gate is added in IBL5 for jsb-native plans.",
    "(reference) the caller is edited in this PR; jsb-native only reads it.",
    "(reference) the caller changed in this PR like jsb-native did.",
    "(reference) not edited by Phase 4 in jsb-native.",
    "(reference) never edited in a-jay85/jsb-native.",
    "(reference) nothing is edited in the (private) jsb-native repo.",
    "(reference) the gate is added in Phase 3 of this plan, jsb-native only runs it.",
    "(reference) the caller is edited in this checkout, the jsb-native driver reads it.",
    "(reference) the caller is edited in IBL5 (jsb-native only reads it).",
    "(reference) the hook is edited in bin/jsb-native-sync.",
]
CONTEXT_NOTES = [
    "(context: the session lock Phase 6 takes).",
    "(context: the routine hook the site template copies its rand hook from, left unchanged).",
    "(context)",
]


def _note_plan(note, outcome="Something works."):
    return ("## Outcome\n" + outcome + "\n\n## Critical Files\n"
            "- `jsb-native/tools/parity_loop/driver.py` " + note + "\n")


def _answer(plan):
    return jsb_proof.check(plan_text=plan, pr_body="", ibl5_root=Path("."), jsb_root=None).state


@pytest.mark.parametrize("note", CHANGED_NOTES)
def test_changed_there_note_counts_as_work(note):
    assert _answer(_note_plan(note)) == "no-marker"


@pytest.mark.parametrize("note", READ_ONLY_NOTES)
def test_read_only_note_stays_neutral(note):
    assert _answer(_note_plan(note)) == "none"


@pytest.mark.parametrize("note", CONTEXT_NOTES)
def test_context_note_without_the_repo_name_stays_neutral(note):
    assert _answer(_note_plan(note)) == "none"


@pytest.mark.parametrize("word", ["reference", "read-only", "read-only reference", "verify",
                                  "verification", "template", "no-edit", "no-change", "unchanged"])
def test_every_read_only_word_beats_the_repo_name(word):
    assert _answer(_note_plan(f"({word}) in the jsb-native repo")) == "none"


@pytest.mark.parametrize("note", CHANGED_NOTES + READ_ONLY_NOTES + CONTEXT_NOTES)
def test_needs_commit_line_agrees_with_check(note):
    plan = _note_plan(note)
    assert jsb_proof.needs_commit_line(plan) == (_answer(plan) == "no-marker")


def test_variable_path_entry_is_found_by_its_backticked_repo_name():
    plan = _note_plan("(conditional)").replace("`jsb-native/tools/parity_loop/driver.py`",
                                               "`$JW/parity/starts.json`")
    assert not jsb_proof.needs_commit_line(plan)
    assert jsb_proof.needs_commit_line(plan.replace("(conditional)",
                                                    "(conditional; `jsb-native` file)"))


def test_ibl5_variable_path_beside_the_repo_name_is_no_jsb_entry():
    plan = _note_plan("(modify) mirrors `jsb-native/tools/x.py`").replace(
        "`jsb-native/tools/parity_loop/driver.py`", "`$IBL5/bin/foo`")
    assert not jsb_proof.needs_commit_line(plan)
    assert jsb_proof.needs_commit_line(plan.replace("$IBL5/", "$JW/"))


def test_needs_commit_line_reads_only_the_outcome_section():
    line = "**jsb-native commit:** pending"
    assert not jsb_proof.needs_commit_line(_note_plan("(conditional)", line))
    assert jsb_proof.needs_commit_line(_note_plan("(conditional)") + "\n## Approach\n" + line + "\n")
    assert not jsb_proof.needs_commit_line("")


def test_marker_lines_says_changed_for_an_edited_there_note():
    assert jsb_proof.marker_lines(_note_plan(CHANGED_NOTES[0])) == "**jsb-native files:** changed"
    assert jsb_proof.marker_lines(_note_plan(READ_ONLY_NOTES[1])) == \
        "**jsb-native files:** reference only"


IBL5_ROOT = Path(__file__).resolve().parents[3]


def _check_plan(tmp_path, plan_text, env=None, cwd=IBL5_ROOT):
    plan = tmp_path / "jcl-fixture.md"
    plan.write_text(plan_text, encoding="utf-8")
    out = subprocess.run([str(IBL5_ROOT / "bin/check-plan"), str(plan)], cwd=cwd,
                         env=env, capture_output=True, text=True, timeout=120)
    return out.returncode, out.stdout + out.stderr


def test_check_plan_wants_the_commit_line(tmp_path):
    rc, out = _check_plan(tmp_path, _note_plan(CHANGED_NOTES[0]))
    assert rc != 0
    assert "[JCL] the plan shows jsb-native work" in out


def test_check_plan_takes_pending_and_read_only_plans(tmp_path):
    pending = _note_plan(CHANGED_NOTES[0], "**jsb-native commit:** pending")
    assert "[JCL]" not in _check_plan(tmp_path, pending)[1]
    assert "[JCL]" not in _check_plan(tmp_path, _note_plan(READ_ONLY_NOTES[3]))[1]


def test_check_plan_gives_a_remedy_that_clears_the_entry(tmp_path):
    """The mark alone cannot clear a note that also says the file was added there."""
    note = "(read-only reference: the helper added in jsb-native by an earlier PR)"
    _, out = _check_plan(tmp_path, _note_plan(note))
    assert "[JCL]" in out
    assert "drop any wording that says the file is edited, added, new, changed" in out
    assert "outside the IBL5 diff or not this diff" in out
    reworded = "(read-only reference: the helper an earlier jsb-native PR brought in)"
    assert "[JCL]" not in _check_plan(tmp_path, _note_plan(reworded))[1]


def test_check_plan_ignores_a_harness_package_in_the_current_directory(tmp_path):
    (tmp_path / "harness").mkdir()
    (tmp_path / "harness/__init__.py").write_text("")
    _, out = _check_plan(tmp_path, _note_plan(READ_ONLY_NOTES[0]), cwd=tmp_path)
    assert "[JCL]" not in out
    _, out = _check_plan(tmp_path, _note_plan(CHANGED_NOTES[0]), cwd=tmp_path)
    assert "[JCL] the plan shows jsb-native work" in out


def test_check_plan_reports_a_predicate_that_cannot_run(tmp_path):
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "python3").write_text("#!/bin/sh\nexit 1\n")
    (stub / "python3").chmod(0o755)
    env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}"}
    _, out = _check_plan(tmp_path, _note_plan(READ_ONLY_NOTES[0]), env)
    assert "[JCL] could not run" in out
