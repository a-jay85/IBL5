"""A plan carries no merge verdict any more (the `auto_merge:` / `hold_trigger:` keys and the
hold-justification section were removed, and arming condition number 7 is retired). This scan
fails when a tracked file outside `ALLOWED` names the retired flag again."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

PATTERNS = (
    r"auto_merge:[[:space:]]*(true|false|docs-only-ready)",
    r"hold_trigger",
    r"Automouse Hold Justification",
    r"plan_auto_merge",
    r"plan-auto-merge-hold",
    r"docs-only-ready",
    r"auto-merge-held-by-plan",
    r"[Cc]ondition \(?7\)?([^0-9]|$)",
)

# Path (or directory prefix ending in "/") -> why it may still name the retired flag.
ALLOWED: dict[str, str] = {
    "ibl5/docs/decisions/": "ADR history",
    "ibl5/docs/retrospective-class-registry.md": "history",
    "bin/check-plan": "ignored-keys comment and crammed-line check",
    "tools/postplan-harness/harness/planfile.py": "legacy golden-token reader",
    "tools/postplan-harness/runner.py": "legacy reason text",
    "tools/postplan-harness/harness/armable.py": "retired number",
    "bin/automouse/prompt-impl": "older-plans note",
    "engine/internal/calibrate/threept_undershoot_archive_test.go": "archive comment",
    "tools/postplan-harness/tests/fixtures/": "frozen data",
    "tools/postplan-harness/fixtures/": "frozen data",
    "bin/fixtures/": "frozen data",
    "bin/automouse/fixtures/": "frozen data",
    "bin/test-architect-contract-split": "names the deliberately removed text",
    "bin/test-automouse-depends-on": "feeds old keys on purpose",
    "bin/test-automouse-skip-fixer": "feeds old keys on purpose",
    "bin/test-burndown": "feeds old keys on purpose",
    "bin/test-check-adr-append-only": "feeds old keys on purpose",
    "bin/test-check-plan": "feeds old keys on purpose",
    "bin/test-docfix-run": "feeds old keys on purpose",
    "bin/test-plan-index": "feeds old keys on purpose",
    "bin/test-plan-now": "feeds old keys on purpose",
    "bin/test-plan-tier-hint": "feeds old keys on purpose",
    "bin/test-post-plan-fleet": "pins that stored condition 7 records still parse",
    "bin/test-pr-burndown-gadget": "pins that stored condition 7 records still parse",
    "bin/test-pr-cycle": "pins that stored condition 7 records still parse",
    "bin/test-pr-refire-after-job": "feeds old keys on purpose",
    "bin/test-pr-triage": "pins that stored condition 7 records still parse",
    "ibl5/tests/Cli/PrTriageCliTest.php": "pins that stored condition 7 records still parse",
    "tools/postplan-harness/tests/test_already_shipped_and_hold_reason.py": "pins that stored condition 7 records still parse",
    "tools/postplan-harness/tests/test_backlog_closes.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_conformance_phase_files_line.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_conformance_phases_mode.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_conformance_seam.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_findings_and_golden_line.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_holdrepeat_human_only.py": "pins that stored condition 7 records still parse",
    "tools/postplan-harness/tests/test_plan_flag_arming_parity.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_planfile.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_post_plan_now_fallback.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_rebase_only_runner.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_replay_missing_file.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_scope_conformance.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_trace_pinned_replay.py": "feeds old keys on purpose",
    "tools/postplan-harness/tests/test_plan_merge_flag_retired.py": "this file",
}


def _allowed(path: str, allowed: dict[str, str]) -> bool:
    return any(path == key or (key.endswith("/") and path.startswith(key)) for key in allowed)


def _grep(root: Path) -> list[str]:
    cmd = ["git", "grep", "-nE"]
    for pat in PATTERNS:
        cmd += ["-e", pat]
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    if proc.returncode > 1:
        raise RuntimeError(f"git grep failed ({proc.returncode}): {proc.stderr.strip()}")
    hits = []
    for line in proc.stdout.splitlines():
        path, lineno, _ = line.split(":", 2)
        hits.append(f"{path}:{lineno}")
    return hits


def scan(root: Path, allowed: dict[str, str] | None = None) -> list[str]:
    """`path:line` hits of any pattern outside `allowed`. A git grep exit above 1 raises."""
    allowed = ALLOWED if allowed is None else allowed
    return [hit for hit in _grep(root) if not _allowed(hit.split(":", 1)[0], allowed)]


def test_no_plan_merge_flag_outside_allowlist():
    assert scan(REPO_ROOT) == []


def test_every_allowlist_entry_still_matches():
    paths = {hit.split(":", 1)[0] for hit in _grep(REPO_ROOT)}
    dead = [key for key in ALLOWED if not any(_allowed(p, {key: ""}) for p in paths)]
    assert dead == []


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name, body in files.items():
        (tmp_path / name).write_text(body)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    return tmp_path


def test_scan_reports_a_planted_reference(tmp_path):
    planted = {
        "p0.txt": "auto_merge: false\n",
        "p1.txt": "hold_trigger: ui\n",
        "p2.txt": "## Automouse Hold Justification\n",
        "p3.txt": "inp.plan_auto_merge\n",
        "p4.txt": "plan-auto-merge-hold\n",
        "p5.txt": "token docs-only-ready\n",
        "p6.txt": "<!-- auto-merge-held-by-plan -->\n",
        "p7.txt": "see condition (7) here\n",
    }
    api = {"api.txt": "pr_auto_merge_armed auto_merge_enabled pull_request.auto_merge\n"}
    root = _repo(tmp_path, {**planted, **api})
    reported = {hit.split(":", 1)[0] for hit in scan(root, allowed={})}
    assert reported == set(planted)


def test_scan_near_miss_numbers(tmp_path):
    files = {
        "a.txt": "condition (17) holds\n",
        "b.txt": "condition 70 holds\n",
        "c.txt": "condition (7) holds\n",
        "d.txt": "it was condition 7.\n",
    }
    root = _repo(tmp_path, files)
    reported = {hit.split(":", 1)[0] for hit in scan(root, allowed={})}
    assert reported == {"c.txt", "d.txt"}
