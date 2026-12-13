"""Every auto-merge arm site checks the outcome verdict or is listed with a reason (ADR-0336).

The sweep greps the arm command across the repo's tooling. A file that arms a PR must
either read the outcome verdict (``gated``) or appear in ``ALLOWED`` with a reason that
says why it needs no gate. A new arm site that is in neither list fails the test.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

ARM_RE = r"pr merge.*--auto|pr_merge_auto\("
SWEEP_DIRS = ("bin", "tools", ".claude/skills", ".claude/rules", ".github")
# A gated file must hold a real gate call. A bare mention (a comment, a log string such as
# "NOARM outcome-verdict-...") does not count, so deleting the call fails the sweep.
GATE_CALL_RE = re.compile(
    r'\$\(pr_outcome_hold "'
    r"|self\._outcome_guard\("
    r"|outcome_verdict\.state_for_pr\("
    r"|bin/outcome-verdict state --pr")

# reason: gated | owner-approval | prose-mention | dependabot | bot-pr
ALLOWED = {
    "bin/pr-triage": "gated",
    "bin/text-hold-recheck": "gated",
    "tools/postplan-harness/harness/adapters/ghad.py": "gated",
    "tools/postplan-harness/runner.py": "gated",
    ".claude/skills/pr-burndown/SKILL.md": "gated",
    # The owner approves the merge in chat; the rule tells the agent what to run.
    ".claude/rules/auto-commit.md": "owner-approval",
    ".claude/rules/engine-go.md": "prose-mention",
    ".claude/skills/ship/SKILL.md": "prose-mention",
    ".github/workflows/auto-mergeable-label.yml": "prose-mention",
    ".github/workflows/human-signoff.yml": "prose-mention",
    "bin/website-affecting": "prose-mention",
    # Dependabot bumps carry no plan and no outcome line; out of scope.
    ".github/workflows/dependabot-auto-merge.yml": "dependabot",
    # The weekly bot PR only adds corpus cases and a baseline; it carries no plan and no outcome line.
    ".github/workflows/reviewer-eval-grow.yml": "bot-pr",
}
REASONS = {"gated", "owner-approval", "prose-mention", "dependabot", "bot-pr"}


def _is_test_path(path: str) -> bool:
    if "/tests/" in f"/{path}" or "/fixtures/" in f"/{path}":
        return True
    if path.startswith("tools/postplan-harness/bench/"):
        return True
    name = path.rsplit("/", 1)[-1]
    return name.startswith("test-") or name.startswith("test_")


def scan(root: Path, dirs=SWEEP_DIRS, no_index: bool = False) -> list[str]:
    """Return every non-test file under ``dirs`` that holds an arm command."""
    argv = ["git", "-C", str(root), "grep"]
    if no_index:
        argv.append("--no-index")
    argv += ["-lE", ARM_RE, "--", *dirs]
    proc = subprocess.run(argv, capture_output=True, text=True)
    assert proc.returncode in (0, 1), proc.stderr
    return sorted(p for p in proc.stdout.splitlines() if p and not _is_test_path(p))


def problems(root: Path, hits: list[str]) -> list[str]:
    out = []
    for path in hits:
        reason = ALLOWED.get(path)
        if reason is None:
            out.append(f"{path}: arm site is neither gated nor listed in ALLOWED")
            continue
        assert reason in REASONS, (path, reason)
        if reason == "gated":
            text = (root / path).read_text(encoding="utf-8")
            calls = [ln for ln in text.splitlines()
                     if GATE_CALL_RE.search(ln) and not ln.lstrip().startswith("#")]
            if not calls:
                out.append(f"{path}: listed as gated but never reads the outcome verdict")
    return out


def test_every_arm_site_is_gated_or_listed():
    hits = scan(REPO)
    assert "bin/text-hold-recheck" in hits
    assert problems(REPO, hits) == []


def test_text_hold_recheck_calls_the_hold_before_the_arm():
    text = (REPO / "bin/text-hold-recheck").read_text(encoding="utf-8")
    hold = text.index('pr_outcome_hold "$PR"')
    arm = re.search(r"gh pr merge \"\$PR\" --auto", text)
    assert arm is not None and hold < arm.start()


def test_sweep_flags_new_ungated_site(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "new-armer").write_text(
        '#!/usr/bin/env bash\ngh pr merge "$1" --squash --auto\n', encoding="utf-8")
    hits = scan(tmp_path, dirs=("bin",), no_index=True)
    assert hits == ["bin/new-armer"]
    assert problems(tmp_path, hits) == [
        "bin/new-armer: arm site is neither gated nor listed in ALLOWED"]


def test_gated_site_needs_a_call_not_a_mention(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "text-hold-recheck").write_text(
        '#!/usr/bin/env bash\n# pr_outcome_hold runs here\n'
        'summary "NOARM outcome-verdict-missing"\ngh pr merge "$PR" --squash --auto\n',
        encoding="utf-8")
    hits = scan(tmp_path, dirs=("bin",), no_index=True)
    assert problems(tmp_path, hits) == [
        "bin/text-hold-recheck: listed as gated but never reads the outcome verdict"]
