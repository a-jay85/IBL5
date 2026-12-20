from __future__ import annotations
import os
import re
import subprocess
import tempfile
from pathlib import Path
from .adapters.llm import MODEL_MAP
from .fidelity import (GATE_EDIT_DENY_TEXT, REMEDIATION_ALLOWED_TOOLS, REMEDIATION_DENIED_TOOLS,
                       denied_gate_edits)
from .rules_budget_carveout import carveout_prompt_text

CI_FIX_MODEL = "opus"                       # alias; call_tooled allowlists it
CI_FIX_MODEL_ID = MODEL_MAP[CI_FIX_MODEL]   # "claude-opus-5-5", used in the audit line
MAX_CI_FIX_ATTEMPTS = 3
PLAN_READONLY_NOTE = (
    "\n\nPlan files under ~/claude-plans/ are read-only for you. Never edit, move or "
    "rewrite one. If Plan checks fails because a plan-checks row is stale (a renamed "
    "test, a moved file), do not touch the plan or the PR body's plan-checks block. "
    "Name the stale row and what changed in your final message. The harness restores "
    "any plan edit and holds the PR for a human. One exception: when a REANCHOR "
    "section follows, you may edit only the match: and replace: lines of the rows it "
    "lists.")
REANCHOR_TEXT = (
    "REANCHOR: these plan mutation rows are NOT-APPLIED against the code as written. In "
    "the plan file, edit only their match: and replace: lines so each match occurs "
    "exactly once in its file and the replace makes the same change as before. Touch no "
    "other line. The harness re-runs each edited row and restores the plan if its check "
    "does not fail under the mutation.")
CI_FIX_COMMIT_MSG = "fix: address Phase 7 CI failures (attempt {n})"
SIGNOFF_CHECKS = frozenset({"human-signoff"})
# Jobs whose only failure mode is "an upstream job failed" (tests.yml `gate`:
# if: always(), needs: [...], exit 1 on any upstream failure). Never a fix target.
ROLLUP_CHECKS = frozenset({"Tests and Analysis"})
# Commit-status rollups with no Actions job. A red `All checks settled`
# (.github/workflows/all-checks-settled.yml) only mirrors other red checks, and it has
# no /actions/runs/N/job/M link, so failed_job_refs never matches it. triage() treats
# it as a rollup. It is not in ROLLUP_CHECKS because no workflow has a job of that name.
STATUS_ROLLUP_CHECKS = frozenset({"All checks settled"})
# Phase 7 Meta-checks skip (see _ci_fix_loop). "All checks settled" is the aggregate
# status from .github/workflows/all-checks-settled.yml; it is non-actionable for this
# predicate only. ROLLUP_CHECKS and triage() keep their meaning for every caller.
META_CHECK_NAME = "Meta checks"
META_SKIP_AGGREGATES = frozenset({"All checks settled"})
_STEP_BIN = re.compile(r"\bbin/([A-Za-z0-9_-]+)")
CI_FIX_ALLOWED_TOOLS = REMEDIATION_ALLOWED_TOOLS
# Ci-fix only: the harness judges and applies a proposed PR body. Phase 5.5's fixer
# shares REMEDIATION_DENIED_TOOLS and still needs raw `gh pr edit`.
CI_FIX_DENIED_TOOLS = REMEDIATION_DENIED_TOOLS + ("Bash(gh pr edit:*)",)
_RUN_LINK = re.compile(r"/actions/runs/(\d+)/job/(\d+)")
# gh's refusal when a log is not ready: "run N is still in progress; logs will be
# available when it is complete" (the job finished, its run did not) or "job N ..."
# (the job itself restarted).
_IN_PROGRESS = re.compile(r"\b(run|job) \d+ is still in progress\b")
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
JOB_LOG_MAX_LINES = 400
# Header label for a finished run's `gh run view --log-failed` body (trim_job_log).
FINISHED_LOG_LABEL = "failed step from gh run view --log-failed"
# Check-run states that mean the linked job finished red. Any other non-empty state
# (queued, running, or passed on a rerun) means the red may be superseded.
_RED_STATES = ("FAILURE", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "ERROR")

SURVIVOR_TITLE = "Phase 7 CI fix loop: failures remain"
# Last line of every survivor comment. LiveGh.post_review_summary keys its one-per-PR
# upsert on it; adapters/ghad.py keeps an equal copy (CI_SURVIVOR_MARKER).
SURVIVOR_MARKER = "<!-- ci-fix-survivor -->"
FLAKY_TITLE = "Phase 7 CI: flaky failure cleared by re-run"


def triage(failed: list[str]) -> tuple[str, list[str]]:
    """Classify CI failures into green / rollup-only / actionable.

    Drops SIGNOFF_CHECKS names, then splits the rest into rollups and actionable
    names, preserving input order and de-duplicating. Returns:
    - ("green", []) when nothing remains after dropping signoff (includes failed == []).
    - ("rollup-only", [<rollup names>]) when only rollups remain.
    - ("actionable", [<non-rollup names>]) otherwise. Rollups are never in this list.
    """
    seen: set[str] = set()
    remaining: list[str] = []
    for name in failed:
        if name in SIGNOFF_CHECKS:
            continue
        if name not in seen:
            seen.add(name)
            remaining.append(name)

    if not remaining:
        return ("green", [])

    all_rollups = ROLLUP_CHECKS | STATUS_ROLLUP_CHECKS
    rollups = [n for n in remaining if n in all_rollups]
    actionable = [n for n in remaining if n not in all_rollups]

    if not actionable:
        return ("rollup-only", rollups)

    return ("actionable", actionable)


def failed_job_refs(checks: list[dict], names: list[str]) -> dict[str, tuple[str, str]]:
    """Map actionable check names to (run_id, job_id) from `gh pr checks` JSON.

    Input is the parsed `gh pr checks <pr> --json name,state,link` array. For each
    entry whose `name` is in `names`, apply _RUN_LINK to `link` and map
    name -> (run_id, job_id). An entry whose link does not match is omitted (a
    third-party status check has no Actions run).
    """
    name_set = set(names)
    result: dict[str, tuple[str, str]] = {}
    for entry in checks:
        name = entry.get("name", "")
        if name not in name_set:
            continue
        link = entry.get("link", "") or ""
        m = _RUN_LINK.search(link)
        if m:
            result[name] = (m.group(1), m.group(2))
    return result


def meta_only(names: list[str]) -> bool:
    """True when the only actionable red, ignoring META_SKIP_AGGREGATES, is Meta checks.
    `names` is the actionable list from triage(), so human-signoff and the
    Tests and Analysis rollup are already gone."""
    rest = [n for n in names if n not in META_SKIP_AGGREGATES]
    return rest == [META_CHECK_NAME]


def meta_log_steps(log_text: str) -> list[str]:
    """Failed step names from a `gh run view --log-failed` body for the Meta checks
    job, in first-seen order. Lines without the `<job>\\t<step>\\t` prefix are ignored,
    so an "is still in progress" body yields []. The runner detects that body with
    `log_in_progress` and refetches."""
    steps: list[str] = []
    for line in (log_text or "").splitlines():
        parts = line.split("\t", 2)
        if len(parts) < 3 or parts[0] != META_CHECK_NAME:
            continue
        step = parts[1].strip()
        if step and step not in steps:
            steps.append(step)
    return steps


def log_in_progress(text: str) -> str | None:
    """"run" or "job" when gh refused a log fetch because that run or job is still in
    progress, else None. Only the first non-blank line counts."""
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        if "\t" in line:  # a real --log-failed row
            return None
        m = _IN_PROGRESS.search(line)
        return m.group(1) if m else None
    return None


def trim_job_log(raw: str, max_lines: int = JOB_LOG_MAX_LINES,
                 label: str = "raw jobs API log") -> str:
    """The failed step of a raw jobs-API log. Strips ANSI escapes, keeps from the last
    `##[group]` line at or before the first `##[error]` line to the end (the whole log
    when no line has `##[error]`), then the last `max_lines` lines, under a header
    naming the kept range. When that tail cap would drop the first `##[error]` (later
    steps made the log long), the window instead ends a quarter of `max_lines` after
    that error, so the model still sees the failure.
    `label` names the source in the header; the default keeps the jobs-API header."""
    lines = _ANSI.sub("", raw or "").splitlines()
    start = 0
    first_err = next((i for i, ln in enumerate(lines) if "##[error]" in ln), None)
    if first_err is not None:
        start = next((i for i in range(first_err, -1, -1) if "##[group]" in lines[i]), 0)
    start = max(start, len(lines) - max_lines)
    end = len(lines)
    if first_err is not None and start > first_err:
        end = min(len(lines), first_err + max_lines // 4 + 1)
        start = max(0, end - max_lines)
    kept = lines[start:end]
    header = f"({label}: lines {start + 1}-{start + len(kept)} of {len(lines)})"
    return "\n".join([header, *kept]) + "\n"


def unsettled_refs(checks: list[dict], names: list[str]) -> list[str]:
    """Names whose linked Actions row (the last row per name, the one failed_job_refs
    links to) is no longer a finished red. A missing state keeps today's behavior and
    counts as settled. Rows without an Actions link are skipped."""
    wanted = set(names)
    last: dict[str, str] = {}
    for entry in checks:
        name = entry.get("name", "")
        if name in wanted and _RUN_LINK.search(entry.get("link", "") or ""):
            last[name] = str(entry.get("state") or "").upper()
    return [n for n in names if last.get(n, "") not in ("", *_RED_STATES)]


def attribute_meta_failure(log_text: str, recorded: list[str]) -> list[str]:
    """Phase-2 check names that account for EVERY failed Meta checks step, or [].

    A step is accounted for when it runs `bin/<X>` and a recorded name N equals X or
    starts with `X-` (phase 2's `check-prose-since` matches CI's `bin/check-prose`).
    Returns [] (fail open, ci-fix runs) when the log has no parseable step, when any
    step matches no recorded name, or when `recorded` holds only "unknown"."""
    names = [n for n in (recorded or []) if n and n != "unknown"]
    steps = meta_log_steps(log_text)
    if not names or not steps:
        return []
    matched: list[str] = []
    for step in steps:
        bins = _STEP_BIN.findall(step)
        hits = [n for n in names
                if any(n == b or n.startswith(b + "-") for b in bins)]
        if not hits:
            return []
        for n in hits:
            if n not in matched:
                matched.append(n)
    return matched


def meta_skip_note(checks: list[str]) -> str:
    """Survivor-comment and log reason for a skipped ci-fix. Names every check."""
    joined = ", ".join(checks)
    return (f"ci-fix skipped: {META_CHECK_NAME} failed on {joined}, which phase 2 "
            f"already reported locally (META-CHECKS FAILED). ci-fix cannot edit "
            f"gate-owned files and the phase 2 fix pass did not clear it, so no "
            f"LLM attempt was spent")


GATE_TEST_PREFIX = "bin/test-check-"
CIFIX_GATE_TEST_DENY_TEXT = (
    "Do NOT edit any bin/test-check-* file. Each one is a gate's self-test. When one "
    "fails, a human decides whether the gate or its test is wrong, and the harness "
    "refuses a fix commit that touches one."
)


def ci_fix_denied_edits(paths: list[str]) -> list[str]:
    """Paths in a ci-fix commit the harness refuses: every gate-owning path
    (fidelity.denied_gate_edits) plus every bin/test-check-* self-test. Only
    ci-fix applies the second half (backlog#2079)."""
    hits = list(denied_gate_edits(paths))
    hits += [p for p in paths if p.startswith(GATE_TEST_PREFIX) and p not in hits]
    return hits


def ci_fix_prompt(pr_number, attempt: int, names: list[str], log_paths: dict[str, str],
                  diff_path: str, prior: list[str], *, dep_advisory: bool = False,
                  proposal_path: str = "", rules_carveout: tuple[str, ...] = (),
                  full_log_paths: dict[str, str] | None = None,
                  reanchor_rows: str = "") -> str:
    """Build the Opus prompt for a CI fix attempt. `reanchor_rows` is the harness's
    `plan-exec-mutations match` report for the plan's NOT-APPLIED rows (backlog#2441)."""
    lines = [
        f"Fix the failing CI checks for PR #{pr_number}.",
        "",
        "Failing checks and their log files:",
    ]
    full = full_log_paths or {}
    for name in names:
        if name in log_paths and name in full:
            lines.append(f"  - {name}: {log_paths[name]} (trimmed to the failed step; "
                         f"full log: {full[name]})")
        elif name in log_paths:
            lines.append(f"  - {name}: {log_paths[name]}")
        else:
            lines.append(f"  - {name}: (no Actions log: third-party check)")

    lines += [
        "",
        f"Diff path (origin/master...HEAD patch): {diff_path}",
        "",
        "Assume this PR's diff caused each failure listed unless the log shows otherwise. Find the root cause and fix it in this PR.",
        "",
        "Do NOT change a test's expected value, snapshot, baseline, fixture count or hardcoded total just to make it match new output. Change one only when the PR intentionally changed the thing it counts, and name the diff line that did so in your reply.",
        "",
        "Reply FLAKY (and make NO edits) only for an infrastructure failure: runner outage, network timeout, cancelled job. A dependency security advisory is never FLAKY, even when this diff did not touch the dependency.",
        "",
        GATE_EDIT_DENY_TEXT,
        "",
        CIFIX_GATE_TEST_DENY_TEXT,
        *(["", carveout_prompt_text(rules_carveout)] if rules_carveout else []),
        "",
        "The following Bash commands are denied: git push, git commit, gh pr merge, gh pr review, gh api, gh pr edit are denied; the harness commits and pushes.",
        "",
        f"This is attempt {attempt} of {MAX_CI_FIX_ATTEMPTS}.",
    ]

    if dep_advisory:
        lines += [
            "",
            'JS Dependency Audit (bun) is red. If the advisory names a patched version, fix it here: bump the package or add an "overrides" entry in ibl5/package.json, then regenerate ibl5/bun.lock with "cd ibl5 && bun install". Do not edit .github/workflows.',
        ]

    if proposal_path:
        lines += [
            "",
            f'If a PR-body check (Meta checks) fails, do NOT run gh pr edit (it is denied). Write the complete proposed PR body to {proposal_path}. The harness reviews it and applies it. Never add or change a no-adr marker, post-merge-recipe-ok, or anything under "## Manual Testing"; such a proposal is refused and left for a human.',
        ]

    if reanchor_rows:
        lines += ["", REANCHOR_TEXT, *reanchor_rows.splitlines()]

    if prior:
        lines.append("")
        lines.append("Previous attempts:")
        for p in prior:
            lines.append(f"  - {p}")

    return "\n".join(lines) + "\n" + PLAN_READONLY_NOTE


PLAN_CHECK_NAME = "Plan checks"
OWN_GATE_PREFIX = "bin/check-"
# Reds allowed beside Meta checks for the own-gate skip. Plan checks also needs a
# row the job runs for the same gate (plan_runs_gate, through plan-checks-block).
OWN_GATE_COMPANIONS = frozenset({PLAN_CHECK_NAME})
_PLAN_GATE_TOKEN = re.compile(r"(?<![\w./-])bin/(?:test-)?(check-[\w-]+)")


def gate_for_recorded(name: str, gate_paths: list[str]) -> str | None:
    """The bin/check-* path in gate_paths that phase-2 record `name` self-tests, or None.

    Only `test-check-Y` maps, and only to bin/check-Y. A `check-Y` or
    `check-Y-<suffix>` record (phase 2's check-prose-since) is the gate judging PR
    content, which ci-fix may be able to fix, so it matches no gate. An empty,
    missing or "unknown" record matches no gate."""
    if not name or not name.startswith("test-check-"):
        return None
    by_stem = {p[len("bin/"):]: p for p in gate_paths if p.startswith(OWN_GATE_PREFIX)}
    return by_stem.get(name[len("test-"):])


PLAN_CHECKS_BLOCK = Path(__file__).resolve().parents[3] / "bin" / "lib" / "plan-checks-block"
PLAN_CHECKS_TIMEOUT_S = 120


def plan_ci_rows(plan_text: str, *, tool: Path | None = None, log=None) -> list[str] | None:
    """Commands the Plan checks job runs for plan_text, or None when they cannot be read.

    Runs bin/lib/plan-checks-block encode, then decode, so the rows are the job's
    own selection: plan_matrix_rows, then row_runs_in_ci, deduped. The path comes
    from this file, so the harness runs the main checkout's copy (ADR-0092) and a
    PR cannot change its own verdict. A tool failure writes one line to log."""
    if not (plan_text or "").strip():
        return None
    tool = tool or PLAN_CHECKS_BLOCK

    def unread(why: str) -> None:
        if log:
            log(f"phase7 ci-fix: plan-checks-block could not read the plan rows ({why}); "
                "no own-gate skip on a red Plan checks")

    try:
        with tempfile.TemporaryDirectory(prefix="cifix-plan-rows.") as tmp:
            plan_path = os.path.join(tmp, "plan.md")
            body_path = os.path.join(tmp, "body.md")
            out_dir = os.path.join(tmp, "out")
            os.mkdir(out_dir)
            with open(plan_path, "w", encoding="utf-8") as fh:
                fh.write(plan_text)
            enc = subprocess.run([str(tool), "encode", plan_path], capture_output=True,
                                 text=True, timeout=PLAN_CHECKS_TIMEOUT_S, check=False)
            if enc.returncode != 0:
                unread(f"encode exit {enc.returncode}")
                return None
            with open(body_path, "w", encoding="utf-8") as fh:
                fh.write(enc.stdout)
            dec = subprocess.run([str(tool), "decode", body_path, out_dir],
                                 capture_output=True, text=True,
                                 timeout=PLAN_CHECKS_TIMEOUT_S, check=False)
            if dec.returncode != 0:
                unread(f"decode exit {dec.returncode}")
                return None
            with open(os.path.join(out_dir, "rows.tsv"), encoding="utf-8") as fh:
                return [line.split("\t", 1)[1] for line in fh.read().splitlines() if "\t" in line]
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as exc:
        unread(exc.__class__.__name__)
        return None


def plan_runs_gate(plan_text: str, gate_paths: list[str], log=None) -> bool:
    """True when a row the Plan checks job runs (plan_ci_rows) names bin/check-Y or
    bin/test-check-Y for a gate in gate_paths. False when the rows cannot be read."""
    stems = {p[len("bin/"):] for p in gate_paths}
    rows = plan_ci_rows(plan_text, log=log)
    if not rows:
        return False
    return any(tok in stems for cmd in rows for tok in _PLAN_GATE_TOKEN.findall(cmd))


def own_gate_attribution(names: list[str], recorded: list[str], gate_paths: list[str],
                         plan_text: str, log=None) -> list[str]:
    """Sorted bin/check-* paths that explain the red, or [] to run ci-fix as today.

    Fires only when Meta checks is red, every other actionable red is an aggregate
    (META_SKIP_AGGREGATES) or a companion (OWN_GATE_COMPANIONS), and EVERY phase-2
    record maps to a gate in gate_paths. A red Plan checks also needs plan_runs_gate."""
    rest = [n for n in names if n not in META_SKIP_AGGREGATES]
    if META_CHECK_NAME not in rest:
        return []
    if any(n != META_CHECK_NAME and n not in OWN_GATE_COMPANIONS for n in rest):
        return []
    gates: list[str] = []
    for rec in recorded or []:
        gate = gate_for_recorded(rec, gate_paths)
        if gate is None:
            return []
        if gate not in gates:
            gates.append(gate)
    if PLAN_CHECK_NAME in rest and not plan_runs_gate(plan_text, gates, log=log):
        return []
    return sorted(gates)


def gate_harness_path(gate: str) -> str:
    """bin/test-check-Y for gate bin/check-Y: the self-test that phase 2 recorded."""
    return "bin/test-" + gate[len("bin/"):]


def own_gate_skip_note(gates: list[str], recorded: list[str]) -> str:
    """Survivor-comment and log reason for an own-gate skip. Names every gate file."""
    joined = ", ".join(f"{g} (self-test {gate_harness_path(g)})" for g in gates)
    return (f"ci-fix skipped: {META_CHECK_NAME} failed on {', '.join(recorded)}, which "
            f"phase 2 already reported locally. The failing gate {joined} is a file this "
            f"PR changes, and ci-fix cannot edit gate-owned files or gate self-tests, so a "
            f"human must patch the gate or its self-test: {joined}.")


FIXER_REPLY_LIMIT = 6_000  # chars per quoted fixer reply; the #4202 reply was 1,804
FIXER_REPLY_KEEP = 3       # newest replies quoted; 3 x 6,000 stays far below GitHub's 65,536


def defang_markers(text: str) -> str:
    """Break every HTML comment opener in text a PR comment quotes. Scripts trust
    `<!-- pr-ready-verdict -->` in comments that the owner's gh login posts, and this
    harness posts as that login. One pass of str.replace cannot rebuild an opener,
    because the inserted space splits it, so a second pass changes nothing."""
    return text.replace("<!--", "< !--")


def survivor_comment(survivors: list[str], attempts: list[str], flaky: bool, *,
                     refused: list[tuple[int, str, str]] = (),
                     replies: list[tuple[int, str, str]] = ()) -> str:
    """Markdown PR comment body for surviving CI failures.

    No heading — post_review_summary(pr, title, body) prepends '## <title>'.
    `refused` holds (attempt, reason, quoted_block) for each PR-body proposal the
    harness refused; the caller redacts and fences the block. Every text field is
    passed through defang_markers, so SURVIVOR_MARKER is the body's only `<!--` opener.
    `replies` holds (attempt, outcome, quoted_block) for attempts that shipped no fix.
    The last line is SURVIVOR_MARKER, which keeps one survivor comment per PR.
    Raises ValueError when survivors is empty.
    """
    if not survivors:
        raise ValueError("survivor_comment called with empty survivors list")

    lines = []
    for name in survivors:
        lines.append(f"- {defang_markers(name)}")
    for audit in attempts:
        lines.append(f"- {defang_markers(audit)}")
    lines.append("A human needs to look at these before merging.")
    if refused:
        lines += ["", "### Proposed PR body (refused, needs a human)"]
        for attempt, reason, block in refused:
            reason = defang_markers(reason)
            block = defang_markers(block)
            lines += ["", f"Attempt {attempt}, refused: {reason}. A human may apply it "
                          "with gh pr edit after review.", block]
    if replies:
        lines += ["", "### Fixer reply (no fix shipped)"]
        for attempt, result, reply in list(replies)[-FIXER_REPLY_KEEP:]:
            result = defang_markers(result)
            reply = defang_markers(reply)
            lines += ["", f"Attempt {attempt} ended {result}. The fixer's diagnosis and any "
                          "patch it proposed follow.", reply]
    return "\n".join(lines) + "\n\n" + SURVIVOR_MARKER


def flaky_comment(names: list[str]) -> str:
    """Body only for a flaky-failure cleared by re-run.

    Export title: FLAKY_TITLE = "Phase 7 CI: flaky failure cleared by re-run".
    One bullet per name, and the line about no code change.
    """
    lines = []
    for check in names:
        lines.append(f"- {defang_markers(check)}")
    lines.append(r"No code change was made. The failed jobs passed on a single `gh run rerun --failed`.")
    return "\n".join(lines) + "\n"
