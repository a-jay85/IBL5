"""Phase 7 ci-fix shipping helpers: the bun-audit catch-up trigger, the PR-body
proposal filter, and the fresh Meta checks wait after a body edit.

Pure helpers. Never imports runner (circular); redaction and the body signature are
passed in by the caller.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass, replace

from . import cifix, classify, gitutil, manual_html, secret_scan

BUN_AUDIT_CHECK = "JS Dependency Audit (bun)"     # job name in .github/workflows/tests.yml
META_CHECK_NAME = cifix.META_CHECK_NAME                   # job name in .github/workflows/pr-meta-checks.yml
DEP_FILES = ("ibl5/package.json", "ibl5/bun.lock")
PROPOSAL_FILENAME = "proposed-pr-body.md"
PROPOSAL_MAX_BYTES = 60_000                         # GitHub caps a PR body at 65,536 chars
QUOTE_LIMIT = 1_500
_OVERSIZE = "\0oversize"
_WAIVER_LINE = re.compile(r"(?i)no[-_ ]?adr|post-merge-recipe-ok")
_MANUAL_SENTINEL = re.compile(r"(?i)no manual testing (is )?needed")
_MANUAL_HEADING = re.compile(r"(?m)^##\s+Manual Testing\s*$")
_GREEN_STATES = {"SUCCESS", "SKIPPED", "NEUTRAL"}
_RED_STATES = {"FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"}


# The helper lives in cifix.defang_markers so survivor_comment can use it without an
# import cycle. The private name stays because tests/test_cifix_ship.py calls it.
_defang_markers = cifix.defang_markers


# ---------------------------------------------------------------------------
# Bun-audit trigger
# ---------------------------------------------------------------------------

def bun_audit_failed(names: list[str]) -> bool:
    return BUN_AUDIT_CHECK in names


def master_dep_files_changed(worktree: str | None, *, run_git=None) -> bool:
    """True iff origin/master changed a JS dependency file since this branch's merge
    base. Never fetches (the caller does). Any git failure reads as False, so a broken
    probe means "no catch-up", never a spurious rebase."""
    if not worktree:
        return False
    run = run_git or gitutil._default_run_git
    try:
        base = run(["merge-base", "HEAD", "origin/master"], worktree)
        if base.returncode != 0 or not (base.stdout or "").strip():
            return False
        diff = run(["diff", "-z", "--name-only", f"{base.stdout.strip()}..origin/master",
                    "--", *DEP_FILES], worktree)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if diff.returncode != 0:
        return False
    return bool((diff.stdout or "").strip())


# ---------------------------------------------------------------------------
# PR-body proposal filter
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BodyVerdict:
    action: str      # "apply" | "refuse" | "noop" | "absent"
    reason: str
    body: str = ""
    plan_checks_changed: bool = False   # refused, and the plan-checks rows differ or are unread


def read_proposal(fix_dir: str) -> str | None:
    path = os.path.join(fix_dir, PROPOSAL_FILENAME)
    try:
        if os.path.getsize(path) > PROPOSAL_MAX_BYTES:
            return _OVERSIZE
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def _waiver_lines(body: str) -> list[str]:
    return [ln.strip() for ln in body.splitlines() if _WAIVER_LINE.search(ln)]


def _outcome_span_text(body: str) -> str | None:
    span = classify.outcome_line_span(body)
    return None if span is None else body[span[0]:span[1]]


def _plan_checks_view(body: str) -> tuple[int, int, str] | None:
    """Every part of body that holds plan-checks markers, for equality only: both
    marker counts and the text from the first marker to the last, or None without
    markers. A malformed block has no end of its own, so it runs to the end of the
    body. Line endings fold as in bin/lib/plan-checks-block decode."""
    text = re.sub(r"\r\n?", "\n", body or "")
    marks = (classify.PLAN_CHECKS_BEGIN, classify.PLAN_CHECKS_END)
    hits = list(re.finditer("|".join(map(re.escape, marks)), text))
    if not hits:
        return None
    begins, ends = (text.count(m) for m in marks)
    well_formed = ends == 1 and classify.extract_plan_checks(text) is not None
    stop = hits[-1].end() if well_formed else len(text)
    return begins, ends, text[hits[0].start():stop]


def _comment_lines(text: str) -> list[str]:
    """Every HTML comment in text, terminated or not."""
    return re.findall(r"<!--.*?(?:-->|\Z)", text or "", re.S)


PLAN_CHECKS_REFUSAL = "plan-checks block change"


def judge_proposal(current: str, proposed: str | None, *,
                   signature=str.strip) -> BodyVerdict:
    """Decide whether the harness may apply an agent-proposed PR body. A proposal that
    adds or alters any waiver or attestation is refused whole: models in the harness
    never write a gate's bypass (the adr_draft precedent). `reason` names the first
    refusal found; `plan_checks_changed` is set whichever refusal that was."""
    verdict = _judge(current, proposed, signature)
    if proposed is None:
        return verdict
    changed = (proposed == _OVERSIZE
               or _plan_checks_view(proposed) != _plan_checks_view(current))
    if changed and verdict.action == "noop":
        verdict = BodyVerdict("refuse", PLAN_CHECKS_REFUSAL)
    return replace(verdict, plan_checks_changed=changed and verdict.action == "refuse")


def _judge(current: str, proposed: str | None, signature) -> BodyVerdict:
    if proposed is None:
        return BodyVerdict("absent", "no proposal file")
    if proposed == _OVERSIZE or not proposed.strip():
        return BodyVerdict("refuse", "empty or oversize proposal")
    if signature(proposed) == signature(current):
        return BodyVerdict("noop", "proposal matches the live body")
    if _waiver_lines(proposed) != _waiver_lines(current):
        return BodyVerdict("refuse", "waiver change (no-adr / post-merge-recipe-ok)")
    if _outcome_span_text(proposed) != _outcome_span_text(current):
        # The slim reviewer reads this span from the live body (ADR-0351); a model never rewrites it.
        return BodyVerdict("refuse", "outcome line change")
    if _plan_checks_view(proposed) != _plan_checks_view(current):
        # The Plan checks job runs the rows it decodes from this block.
        return BodyVerdict("refuse", PLAN_CHECKS_REFUSAL)
    manual = "## Manual Testing change"
    if len(_MANUAL_HEADING.findall(proposed)) != len(_MANUAL_HEADING.findall(current)):
        return BodyVerdict("refuse", manual)
    if _comment_lines(proposed) != _comment_lines(current):
        # Rendering drops HTML comments, so the section check below cannot see them.
        # Markers such as gate-backtest-state live in comments, and bin/pr-triage reads
        # them from the body; a model never edits one.
        return BodyVerdict("refuse", "HTML comment change")
    # The rendered section the arming gate reads (manual_html) must stay identical.
    # guard_section returns `current` when neither the proposal nor its Markdown restore
    # renders the same section: that is a refusal ("Manual Testing section changed on
    # render; keeping the posted body"). A restored body that renders the same section
    # is posted in place of the proposal.
    proposed = manual_html.guard_section(
        current, proposed, lambda p, c: classify.restore_manual_testing_section(p, c)[0])
    if proposed == current:
        return BodyVerdict("refuse", manual)
    if len(_MANUAL_SENTINEL.findall(proposed)) > len(_MANUAL_SENTINEL.findall(current)):
        return BodyVerdict("refuse", manual)
    return BodyVerdict("apply", "benign body edit", body=proposed)


def _fence_for(body: str) -> str:
    """A tilde fence longer than any tilde run in body, so a quoted ~~~ cannot close it."""
    longest = max((len(run) for run in re.findall(r"~+", body)), default=0)
    return "~" * max(3, longest + 1)


QUOTE_WITHHELD = "(Proposal withheld: the gitleaks secret scan did not clear it.)"
QUOTE_OVERSIZE = "(Proposal not quoted: it is over the size limit.)"


def mask_public(text: str, redact, mask=secret_scan.mask_secrets) -> str:
    """`text` with credentials masked and harness markers defanged, ready to post in public.
    `mask` also drops invisible characters, so nothing after it can join a secret or a marker.
    Raises secret_scan.ScanUnavailable when the scan cannot run: the caller withholds the text.
    The scan comes before `redact`, which rewrites words such as `token` that gitleaks needs."""
    return _defang_markers(redact(mask(text or "")))


def quote_proposal(text: str, redact, mask=secret_scan.mask_secrets, *, limit: int = QUOTE_LIMIT) -> str:
    """Redacted, secret-masked, bounded proposal in a tilde fence (a PR body may hold
    backtick fences). When the gitleaks scan fails, the text is withheld, never quoted."""
    if text == _OVERSIZE:
        return QUOTE_OVERSIZE
    try:
        body = mask_public(text, redact, mask)
    except secret_scan.ScanUnavailable:
        return QUOTE_WITHHELD
    if len(body) > limit:
        body = body[:limit] + "\n… (truncated)"
    body = body.rstrip(chr(10))
    fence = _fence_for(body)
    return f"{fence}\n{body}\n{fence}"


# ---------------------------------------------------------------------------
# Fresh Meta checks wait
# ---------------------------------------------------------------------------

def _newest_meta_run(checks: list[dict]) -> tuple[int, str] | None:
    newest = None
    for entry in checks:
        refs = cifix.failed_job_refs([entry], [META_CHECK_NAME])
        if META_CHECK_NAME not in refs:
            continue
        run_id = int(refs[META_CHECK_NAME][0])
        if newest is None or run_id > newest[0]:
            newest = (run_id, (entry.get("state") or "").upper())
    return newest


def wait_for_fresh_meta_run(checks_fn, baseline_run_id: str | None, *, deadline: float,
                            sleep=None, now=None, poll_secs: int = 20) -> str:
    """Wait for a Meta checks run newer than `baseline_run_id` to conclude. A body edit
    keeps the head SHA, so only a higher run id proves the result reflects the edit.
    CANCELLED is a superseded run (cancel-in-progress), never red. Returns "green",
    "red" or "indeterminate"."""
    sleep, now = sleep or time.sleep, now or time.time   # resolved per call, patchable
    baseline = int(baseline_run_id) if baseline_run_id else None
    while True:
        newest = _newest_meta_run(checks_fn() or [])
        if newest and (baseline is None or newest[0] > baseline):
            if newest[1] in _GREEN_STATES:
                return "green"
            if newest[1] in _RED_STATES:
                return "red"
        if now() >= deadline:
            return "indeterminate"
        sleep(poll_secs)


def meta_run_id(checks: list[dict]) -> str | None:
    """Newest Meta checks run id in `gh pr checks` JSON, or None."""
    newest = _newest_meta_run(checks or [])
    return str(newest[0]) if newest else None
