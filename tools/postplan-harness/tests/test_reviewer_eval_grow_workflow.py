"""The weekly workflow's lost-case alert, run from the real step scripts with a stub CLI."""
import itertools
import json
import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

from harness import reviewer_eval as re_
from harness import reviewer_eval_grow as grow

WORKFLOW = Path(__file__).resolve().parents[3] / ".github/workflows/reviewer-eval-grow.yml"
RUN_URL = "https://example.test/runs/1"
LOST_GATE = "always() && steps.weekly.outputs.lost != ''"
STUB = """#!/usr/bin/env bash
mkdir -p "$RUNNER_TEMP/rew"
if [ -n "$FAKE_OUTCOME" ]; then printf '%s' "$FAKE_OUTCOME" > "$RUNNER_TEMP/rew/outcome.json"; fi
exit "$FAKE_RC"
"""


def _steps():
    """Step blocks of the workflow, in file order. CI has no PyYAML, so split on the indent."""
    text = WORKFLOW.read_text(encoding="utf-8")
    return re.split(r"(?m)^ {6}(?=- )", text)[1:]


def _index(name):
    found = [i for i, s in enumerate(_steps()) if s.startswith(f"- name: {name}\n")]
    assert len(found) == 1, f"step {name!r} found {len(found)} times"
    return found[0]


def _step(name):
    return _steps()[_index(name)]


def _gate(name):
    return re.search(r"(?m)^ {8}if: (.+)$", _step(name)).group(1)


def _script(name):
    lines = _step(name).split("        run: |\n", 1)[1].splitlines()
    body = itertools.takewhile(lambda x: not x.strip() or x.startswith(" " * 10), lines)
    return textwrap.dedent("\n".join(body)) + "\n"


def _bash(script, cwd, env):
    """Run a step the way GitHub does when no shell is set: `bash -e <file>`."""
    path = cwd / "step.sh"
    path.write_text(script, encoding="utf-8")
    return subprocess.run(["bash", "-e", str(path)], cwd=cwd, env={**os.environ, **env},
                          capture_output=True, text=True)


def _weekly(tmp_path, outcome, rc=0):
    """Exit code and step outputs of the weekly step for one outcome.json."""
    stub = tmp_path / "bin" / "reviewer-eval"
    stub.parent.mkdir()
    stub.write_text(STUB, encoding="utf-8")
    stub.chmod(0o755)
    output = tmp_path / "output"
    output.touch()
    proc = _bash(_script("Grow, score, compare"), tmp_path, {
        "RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"), "DRY_RUN_INPUT": "false",
        "OPEN_PR": "", "FAKE_RC": str(rc),
        "FAKE_OUTCOME": "" if outcome is None else json.dumps(outcome)})
    return proc.returncode, dict(
        line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())


def _message(tmp_path, outputs):
    msg = tmp_path / "msg.txt"
    script = _script("Write lost-case alert")
    assert "/tmp/discord-msg.txt" in script
    proc = _bash(script.replace("/tmp/discord-msg.txt", str(msg)), tmp_path,
                 {"DROP": outputs["drop"], "LOST": outputs["lost"], "RUN_URL": RUN_URL})
    assert proc.returncode == 0, proc.stderr
    return msg.read_text(encoding="utf-8")


def _outcome(baseline, current):
    result = grow.compare_runs(re_.baseline_doc(None, baseline), re_.baseline_doc(None, current))
    return {"added": 1, "ran": True, "drop": result["drop"], "lost": result["lost"],
            "not_scored": []}


def test_lost_case_alerts_when_net_count_holds(tmp_path):
    outcome = _outcome({"a": True, "b": False}, {"a": False, "b": True})
    rc, outputs = _weekly(tmp_path, outcome)
    assert (rc, outputs["drop"], outputs["lost"]) == (0, "false", "a")
    assert _message(tmp_path, outputs) == (
        "Reviewer eval: the reviewer missed a case it used to catch. "
        f"The net hit count did not drop. Lost: a. {RUN_URL}\n")


def test_score_drop_keeps_its_message(tmp_path):
    outcome = _outcome({"a": True, "b": True}, {"a": False, "b": False})
    rc, outputs = _weekly(tmp_path, outcome, rc=1)
    assert (rc, outputs["drop"], outputs["lost"]) == (0, "true", "a, b")
    assert _message(tmp_path, outputs) == (
        "Reviewer eval: recall dropped on already-scored cases. Lost: a, b\n")


@pytest.mark.parametrize("outcome", [
    {"added": 1, "ran": True, "drop": False, "lost": []},
    {"added": 1, "ran": True, "drop": False},
    None,
], ids=["empty-list", "no-lost-key", "no-outcome-file"])
def test_no_lost_case_exports_empty(tmp_path, outcome):
    rc, outputs = _weekly(tmp_path, outcome)
    assert (rc, outputs["lost"]) == (0, "")


def test_both_alert_steps_use_the_lost_gate():
    assert _gate("Write lost-case alert") == LOST_GATE
    assert _gate("Send lost-case alert") == LOST_GATE
    assert _index("Send lost-case alert") == _index("Write lost-case alert") + 1


def test_alert_env_reads_the_weekly_outputs():
    step = _step("Write lost-case alert")
    assert "          DROP: ${{ steps.weekly.outputs.drop }}\n" in step
    assert "          LOST: ${{ steps.weekly.outputs.lost }}\n" in step


def test_bot_pr_still_gates_on_ran():
    assert _gate("Open the bot PR") == "steps.weekly.outputs.ran == 'true'"


def test_every_old_alert_still_fires():
    """Replay both verdicts over every hit/miss pair of three shared cases."""
    runs = [dict(zip("abc", hits)) for hits in itertools.product([True, False], repeat=3)]
    outcomes = [_outcome(b, c) for b in runs for c in runs]
    old = [o["drop"] for o in outcomes]
    new = [bool(o["lost"]) for o in outcomes]
    assert all(n for o, n in zip(old, new) if o)
    assert (len(outcomes), sum(old), sum(new)) == (64, 22, 37)
