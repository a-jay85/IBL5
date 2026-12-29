"""bin/check-manual-testing-gate-corpus: its failure modes and the review threads it covers."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness import manual_html  # noqa: E402

HARNESS = Path(__file__).resolve().parents[1]
REPO_ROOT = HARNESS.parents[1]
GATE = REPO_ROOT / "bin" / "check-manual-testing-gate-corpus"
FIXTURE_DIR = Path(__file__).parent / "fixtures" / "manual_html"
CORPUS = Path(__file__).parent / "fixtures" / "manual_testing_gate_corpus.json"
CASES = json.loads(CORPUS.read_text(encoding="utf-8"))

# Review threads on PRs 4701 and 4766, by discussion id.
REVIEW_THREADS = set("""
4895201353 4898122821 4898122828 4898122830 4900107948 4900107939 4902871344 4903029146
4903155935 4903155946 4903155954 4903155955 4905149382 4905878507 4905774557 4906035870
4905476314 4905476320 4905476323 4905569415 4905569424
""".split())
# The CI-fix body guard's thread: no body verdict can show it, so a guard test covers it.
GUARD_THREADS = {"4905569415"}


@pytest.fixture(scope="module", autouse=True)
def _record_corpus_renders():
    """Render every case first when record_manual_html_fixtures.py rebuilds the bundle.

    The gate reads recorded renders only, so in a recording run it needs them on disk
    before any test here starts it, in whatever order the tests run.
    """
    if os.environ.get("IBL5_MANUAL_HTML_RECORD"):
        for case in CASES:
            manual_html.render_markdown(case["body"])


def _case(case_id):
    return next(c for c in CASES if c["id"] == case_id)


def _run(*args, gate=GATE):
    return subprocess.run([sys.executable, str(gate), *args], capture_output=True, text=True)


def _corpus(tmp_path, cases):
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(cases), encoding="utf-8")
    return str(path)


def test_gate_passes_on_the_shipped_corpus():
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.rstrip().endswith("0 mismatches")


def test_every_case_body_has_a_recorded_render():
    missing = [c["id"] for c in CASES if manual_html.render_markdown(c["body"]) is None]
    assert not missing


def test_wrong_expected_verdict_fails(tmp_path):
    case = dict(_case("plain-sentinel"), verdict="HELD unchecked")
    proc = _run("--corpus", _corpus(tmp_path, [case]))
    assert proc.returncode == 1
    assert "MISMATCH plain-sentinel" in proc.stdout


def test_missing_render_exits_2(tmp_path):
    # The expected values equal what a missing render reads as, so only the up-front
    # lookup catches it.
    case = {"id": "never-recorded", "source": "test", "verdict": "HELD render-failed",
            "check_exit": 2, "body": "## Manual Testing\n\nnever recorded\n"}
    proc = _run("--corpus", _corpus(tmp_path, [case]))
    assert proc.returncode == 2
    assert "no recorded render" in proc.stderr


def test_empty_corpus_exits_2(tmp_path):
    proc = _run("--corpus", _corpus(tmp_path, []))
    assert proc.returncode == 2
    assert "corpus is empty" in proc.stderr


def test_duplicate_case_id_exits_2(tmp_path):
    case = _case("plain-sentinel")
    proc = _run("--corpus", _corpus(tmp_path, [case, case]))
    assert proc.returncode == 2
    assert "duplicate case id" in proc.stderr


def test_unknown_flag_exits_2():
    assert _run("--bogus").returncode == 2


@pytest.mark.parametrize("edited,needle,replacement,reader", [
    pytest.param("bin/lib/pr-armable.sh", 'echo "${verdict%% *}"', "echo CLEARED",
                 "pr-armable.sh", id="pr-armable.sh"),
    pytest.param("tools/postplan-harness/harness/armable.py",
                 "return manual_html.verdict(manual_html.inputs_for(body), changed_files)[0]",
                 'return "CLEARED"', "armable.py", id="armable.py"),
    pytest.param("bin/check-pr-manual-testing", '[ "${mt_ok:-0}" = 1 ] || fail_render', "exit 1",
                 "check-pr-manual-testing", id="check-pr-manual-testing"),
])
def test_drifted_caller_fails(tmp_path, edited, needle, replacement, reader):
    copy = tmp_path / "repo"
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(REPO_ROOT / "bin" / "lib", copy / "bin" / "lib", ignore=ignore)
    shutil.copytree(HARNESS / "harness", copy / "tools" / "postplan-harness" / "harness", ignore=ignore)
    for script in ("check-pr-manual-testing", GATE.name):
        shutil.copy2(REPO_ROOT / "bin" / script, copy / "bin" / script)
    target = copy / edited
    source = target.read_text(encoding="utf-8")
    assert source.count(needle) == 1
    target.write_text(source.replace(needle, replacement), encoding="utf-8")

    proc = _run("--corpus", _corpus(tmp_path, [_case("fenced-h2")]), "--fixtures", str(FIXTURE_DIR),
                gate=copy / "bin" / GATE.name)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert f"MISMATCH fenced-h2 (4898122828) {reader}:" in proc.stdout


def test_every_review_thread_has_a_case():
    assert len(REVIEW_THREADS) == 21
    assert REVIEW_THREADS - {c["source"] for c in CASES} == GUARD_THREADS


def test_guard_refuses_a_changed_state_comment():
    current = "## Summary\n\n<!-- gate-backtest-state: HELD -->\n"
    proposed = "## Summary\n\n<!-- gate-backtest-state: CLEARED -->\n"

    def restore(proposed_body, current_body):
        raise AssertionError("restore must not run")

    # Without recorded renders the guard keeps `current` for the wrong reason.
    assert manual_html.inputs_for(current).render_ok
    assert manual_html.inputs_for(proposed).render_ok
    assert manual_html.guard_section(current, proposed, restore) == current
