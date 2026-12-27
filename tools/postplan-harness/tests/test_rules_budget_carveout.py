"""The ci-fix rules carve-out activates on a rules-file size cap failure and nothing else."""
from __future__ import annotations

import os
import shutil
import subprocess
import types
from pathlib import Path

import pytest

from harness import gatefix, rules_budget_carveout as rbc

REAL_SCRIPT = Path(__file__).resolve().parents[3] / rbc.BUDGET_SCRIPT

_RESIDENT = ("FAIL  /w/.claude/rules/a.md  6000 bytes  always-loaded (path-unscoped) tier  "
             "cap 5200  over by 800  -- trim prose\n")
_LAZY = ("FAIL  /w/.claude/rules/a-detail.md  17000 bytes  lazy (path-scoped) tier  "
         "cap 16000  over by 1000  -- compress this companion\n")
_AGGREGATE = "FAIL  aggregate path-unscoped rules: 16000 bytes  (total budget 15500)\n"
_CAPPED = ("FAIL  .claude/skills/reset-ready/SKILL.md  29000 bytes  capped file  "
           "cap 28000  over by 1000  -- cut wording\n")
_GLOB = "FAIL  a.md  paths: glob matches no tracked file: nope/**\n"
_ALLOWLIST = "FAIL  always-loaded rule NOT in allowlist (add a paths: key):\nstray\n"
_STUB = ("FAIL  a-detail.md is path-scoped but .claude/rules/a.md no longer names it "
         "— payload unreachable\n")
_UNKNOWN = "FAIL  a.md  some check added later\n"


def _snapshot(output: str) -> rbc.Carveout:
    proc = types.SimpleNamespace(returncode=1, stdout="", stderr=output)
    git = types.SimpleNamespace(changed_files=lambda base: [".claude/rules/a.md"])
    return rbc.snapshot([rbc.BUDGET_CHECK_NAME], git, "/w", run=lambda *a, **k: proc)


@pytest.mark.parametrize("output", [
    pytest.param(_RESIDENT, id="resident-cap"),
    pytest.param(_LAZY, id="lazy-cap"),
    pytest.param(_AGGREGATE, id="aggregate"),
    pytest.param(_GLOB + _RESIDENT, id="size-plus-glob"),
    pytest.param(_CAPPED + _LAZY, id="size-plus-capped"),
])
def test_size_cap_failure_activates(output):
    assert _snapshot(output).active


@pytest.mark.parametrize("output", [
    pytest.param(_GLOB, id="check3-only"),
    pytest.param(_STUB, id="check4-only"),
    pytest.param(_ALLOWLIST, id="allowlist-only"),
    pytest.param(_UNKNOWN, id="unknown-fail-line"),
    pytest.param(_GLOB + _CAPPED, id="glob-plus-capped"),
    pytest.param("", id="no-fail-line"),
])
def test_no_size_cap_failure_stays_inactive(output):
    carveout = _snapshot(output)
    assert not carveout.active
    assert carveout.reason == rbc.NO_SIZE_CAP_REASON


@pytest.mark.parametrize("output", [
    pytest.param(_GLOB, id="check3-only"),
    pytest.param(_UNKNOWN, id="unknown-fail-line"),
])
def test_local_hook_probe_stays_inactive_without_a_size_cap(output):
    proc = types.SimpleNamespace(returncode=1, stdout="", stderr=output)

    def run(argv, **kwargs):
        if argv[0] == rbc.BUDGET_SCRIPT:
            return proc
        return types.SimpleNamespace(returncode=0, stdout=".claude/rules/a.md\0", stderr="")

    carveout = gatefix._carveout_of("/w", "tree", run=run)
    assert not carveout.active
    assert carveout.reason == rbc.NO_SIZE_CAP_REASON


def test_capped_file_only_keeps_its_own_reason():
    assert _snapshot(_CAPPED).reason == rbc.ONLY_CAPPED_REASON


def test_matched_text_tracks_the_real_gate_script(tmp_path):
    """Run the real gate so a reworded size-cap message fails here."""
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    git("-c", "user.name=T", "-c", "user.email=t@example.com",
        "commit", "-q", "--allow-empty", "-m", "base")
    git("update-ref", "refs/remotes/origin/master", "HEAD")
    rules = tmp_path / ".claude/rules"
    rules.mkdir(parents=True)
    (rules / "work-triage.md").write_text("resident rule\n" * 10)
    (rules / "lazy.md").write_text('---\npaths: "nope/**"\n---\n' + "lazy rule\n" * 10)
    capped = tmp_path / ".claude/skills/reset-ready/SKILL.md"
    capped.parent.mkdir(parents=True)
    capped.write_text("s" * 28001)
    git("add", "-A")
    script = tmp_path / "gate"
    shutil.copy(REAL_SCRIPT, script)
    env = {**os.environ, "RULES_RESIDENT_BUDGET": "10", "RULES_LAZY_BUDGET": "10",
           "RULES_TOTAL_BUDGET": "10",
           # CI sets this to the PR's base, which this repo has no ref for.
           "GITHUB_BASE_REF": "master"}
    proc = subprocess.run([str(script)], cwd=tmp_path, env=env,
                          capture_output=True, text=True)

    fails = [ln for ln in proc.stderr.splitlines() if ln.startswith("FAIL  ")]
    size = [ln for ln in fails if rbc._SIZE_CAP_FAIL_RE.match(ln)]
    assert len(size) == 3, proc.stderr
    assert any("lazy (path-scoped) tier" in ln for ln in size), size
    assert any("always-loaded (path-unscoped) tier" in ln for ln in size), size
    assert any(ln.startswith("FAIL  aggregate ") for ln in size), size
    other = "\n".join(ln for ln in fails if ln not in size)
    assert "capped file" in other and "matches no tracked file" in other, proc.stderr
    assert not rbc.has_size_cap_failure(types.SimpleNamespace(stdout="", stderr=other))
