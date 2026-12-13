"""Phase 6.5 — the arming conditions as pure, typed functions.

The numbers track the SKILL's condition numbers, not this list's position. The set is
{1..20} minus the retired (12): condition (11) shells out to
`bin/lib/pr-armable.sh::pr_unresolved_findings_hold` for unresolved review-thread
findings, condition (14) reads the run-local conflict-resolved flag, condition (15)
probes for already-red CI checks at arm time, condition (16) checks the
pre-push local meta-check gate, and condition (17) holds when the gate backtest
flagged clean PRs or could not run. Conditions (12) and (21) are retired with the
Phase 5.5 fidelity review (ADR-0328); the remaining numbers are unchanged.

Sole arming authority. Ported from the retired post-plan skill Phase 6.5 (2026-10-19); the skill carries no arming logic.
Shell halves live in bin/lib/pr-armable.sh. Historically each condition was a separate model-driven
Bash turn; here the whole AND-of-not-blocked set is one deterministic pass.

Fail-closed: any indeterminate input BLOCKS (a false HOLD costs one manual
merge; a false ARM ships unreviewed code).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

from . import outcome_verdict
from .classify import GOLDEN_PATHS, JSB_CAPTURE_PREFIX
from .sql_comments import migration_sections, strip_added_sql_comments
from .state import ArmDecision, Classification, ConditionResult


# Condition (7), conditional form. A plan whose line-1 frontmatter reads
# `auto_merge: docs-only-ready` (seeded only by bin/docfix-run) arms when every
# docs-refresh clause passes on the REALIZED PR. Shell twin: pr_docs_refresh_hold
# in bin/lib/pr-armable.sh; tests/test_armable_docs_refresh.py pins parity.
DOCS_REFRESH_TOKEN = "docs-only-ready"
DOCS_REFRESH_BRANCH_PREFIX = "docs-stale-refresh-"
_DOCS_REFRESH_CLASS_README = re.compile(r"ibl5/classes/.*/README\.md")

# Required aggregator context (ADR-0149). bin/check-composite-contracts A2 pins this
# literal to the --context= of .github/workflows/all-checks-settled.yml and to bin/lib/pr-armable.sh.
AGGREGATOR_CONTEXT = "All checks settled"

GOLDEN_PATH = "engine/internal/sim/testdata/golden.json"
SENTINEL_RE = re.compile(r"^\s*No manual testing needed", re.IGNORECASE)
# Tail-clause AND gate (pr_manual_testing_clearance parity, bin/lib/pr-armable.sh).
# Strips the sentinel prefix plus any hyphen / en-dash / em-dash run to isolate the tail.
SENTINEL_PREFIX_RE = re.compile(r"^\s*No manual testing needed\s*[—–-]*\s*", re.IGNORECASE)
# (tail keyword, required changed-file pattern). Each named type needs one matching file.
TAIL_TYPE_RULES = (
    (re.compile(r"\b(e2e|playwright)\b", re.IGNORECASE), re.compile(r"^ibl5/tests/e2e/.*\.spec\.ts$")),
    (re.compile(r"\b(unit|phpunit)\b", re.IGNORECASE), re.compile(r"^ibl5/tests/.*Test\.php$")),
    (re.compile(r"\bintegration\b", re.IGNORECASE), re.compile(r"^ibl5/tests/DatabaseIntegration/")),
)
DEP_LINE = re.compile(r"^\s*depends-on:", re.IGNORECASE)

# The harness's own row shape, shared with manual_rows.render_rows
# (`- [ ] **Row {n}** — …`), manual-rows.sh's `^\- \[[ x]\] \*\*` filter, and
# tick-rows.sh's `- [ ] **<id>**` substitution. Deliberately NOT "any - [x]":
# unrelated ticked bullets appear in real bodies and must not clear the gate.
ROW_CHECKBOX_RE = re.compile(r"^- \[([ x])\] \*\*[^*]+\*\*")
# Any unchecked box anywhere in the window, fenced or not, under any list marker
# GitHub renders as a task box: `-`, `*`, `+`, `1.`, `1)`, also inside a `>`
# quote (shell twin's `^[[:space:]]*(>[[:space:]]*)*([-*+]|[0-9]+[.)])[[:space:]]+\[ \]`
# grep). It outranks both the sentinel and ticked rows.
UNCHECKED_BOX_RE = re.compile(r"^\s*(?:>\s*)*(?:[-*+]|\d+[.)])\s+\[ \]")
# A fence line: a run of 3+ backticks or tildes (shell twin's awk `mt_fence`).
# `_fence_step` opens on any such line and closes only on the same character
# with a run at least as long and nothing after it but whitespace, so a
# ```` ```bash ```` line inside a `~~~` fence is fence content, not a closer.
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")


def _fence_step(line: str, opener: str | None) -> tuple[bool, str | None]:
    """Advance fence state by one line. `opener` is the open fence's run, or None.

    Returns (line is an opening or closing fence, new opener).
    """
    m = FENCE_RE.match(line)
    if not m:
        return False, opener
    run = m.group(1)
    if opener is None:
        return True, run
    if run[0] == opener[0] and len(run) >= len(opener) and not m.group(2).strip():
        return True, None
    return False, opener


_COMMENT_OPEN_RE = re.compile(r" {0,3}<!--")


def _uncomment_lines(body: str) -> list[str]:
    """The body's lines with every HTML comment block outside a fence blanked.

    One output line per input line, so callers can zip it with the raw lines.
    GitHub hides a comment block, so a `## ` line or a box inside one must not
    open, close or clear a Manual Testing window. As in GitHub's Markdown, a
    block opens only on a line that starts with `<!--` (up to 3 spaces first)
    and hides every line through the one holding `-->`; an unclosed one hides
    the rest of the body. A `<!--` later in a line, such as one in backticks,
    hides nothing. Same as the shell twin's `_pr_mt_uncomment` awk.
    """
    out: list[str] = []
    opener: str | None = None
    in_comment = False
    for line in (body or "").splitlines():
        if in_comment:
            in_comment = "-->" not in line
            out.append("")
            continue
        is_fence, opener = _fence_step(line, opener)
        if is_fence or opener is not None:
            out.append(line)
            continue
        start = _COMMENT_OPEN_RE.match(line)
        if start:
            in_comment = "-->" not in line[start.end():]
            out.append("")
            continue
        out.append(line)
    return out


# Condition (9) deterministic hold-trigger surface (the enumerable subset; the
# bounded LLM verdict may ADD holds on top — never release one).
# Raw regex: it matches SQL comment text too, so both callers blank comments with
# sql_comments.strip_added_sql_comments first. Condition (9) scans only the added lines of up
# .sql migrations (Classification.migration_diff minus *.down.sql), and it defers to merge
# danger: a diff whose merge_danger_state is TWO-WAY (prove_revertible, PR #3915) does not
# hold here. Condition (18) still holds every other state.
DESTRUCTIVE_SQL = re.compile(
    r"^\+.*\b(DROP\s+TABLE|DROP\s+COLUMN|ALTER\s+TABLE\s+\S+\s+RENAME|RENAME\s+COLUMN|TRUNCATE)\b",
    re.IGNORECASE | re.MULTILINE,
)
# Up .sql migrations only. A .down.sql file runs at revert time, never at deploy, and merge
# danger trigger 1 still scans it (an unpaired or unproven down file keeps (18) held).
_UP_SQL_MIGRATION_RE = re.compile(r"^ibl5/migrations/(?!.*\.down\.sql$).*\.sql$")


def _manual_section(body: str) -> list[str] | None:
    """Extract every `## Manual Testing` window. Returns None when the heading is absent.

    Same windows as the shell twin's `_pr_mt_window` awk in bin/lib/pr-armable.sh.
    Fence state (``` / ~~~) is tracked across the whole body, and `## ` lines
    inside a fence are ignored. Outside a fence, `## Manual Testing` opens a
    window even while one is open, and any other `## ` line closes it. A fenced
    `## Manual Testing` example opens nothing, a fenced `## rerun` line does not
    hide the rows after it, and a second heading cannot hide its rows. HTML
    comment blocks outside fences are blanked first (`_uncomment_lines`). Fence
    lines inside a window are kept so the ticked-row count can see them. The
    `## ` heading lines themselves are left out; the shell keeps them, but no
    box, row, fence or sentinel pattern can match a `## ` line.
    """
    section: list[str] = []
    seen = False
    in_range = False
    opener: str | None = None
    for l in _uncomment_lines(body):
        is_fence, opener = _fence_step(l, opener)
        fence = opener is not None
        if is_fence:
            if in_range:
                section.append(l)
            continue
        if not fence and re.match(r"^## Manual Testing", l):
            in_range = seen = True
            continue
        if not fence and re.match(r"^## ", l):
            in_range = False
            continue
        if in_range:
            section.append(l)
    if not seen:
        return None
    return section


def manual_testing_clearance(body: str, changed_files: Sequence[str] = ()) -> str:
    """pr_manual_testing_clearance port: CLEARED / HELD / UNKNOWN.

    Scan window: from each `^## Manual Testing` to the next `^## ` line
    (`_manual_section` joins every window, as the shell `_pr_mt_window` awk does). Any body
    section the runner appends must therefore either sit BEFORE this heading or
    emit no `^#`-anchored line; classify.upsert_manual_confirmation does the
    former and classify._neutralize_headings the latter. Pinned by
    tests/test_hold_justification.py.

    Tail clause: when `changed_files` is non-empty, the FIRST sentinel line's
    tail is scanned for e2e/playwright, unit/phpunit, integration keywords;
    every named type needs a matching changed file or the result is HELD.
    Empty `changed_files` skips the check (callers that cannot supply a list).
    """
    section = _manual_section(body)
    if section is None:
        return "UNKNOWN"
    if any(UNCHECKED_BOX_RE.match(l) for l in section):
        return "HELD"
    sentinel = next((l for l in section if SENTINEL_RE.match(l)), None)
    if sentinel is None:
        return "HELD"
    if not changed_files:
        return "CLEARED"
    tail = SENTINEL_PREFIX_RE.sub("", sentinel, count=1)
    for keyword_re, file_re in TAIL_TYPE_RULES:
        if keyword_re.search(tail) and not any(file_re.search(f) for f in changed_files):
            return "HELD"
    return "CLEARED"


def meta_checks_flag_path(branch: str, tmp_dir: str = "/tmp") -> str:
    """The pre-push meta-checks failure flag for a branch.

    Spelling must stay byte-identical to the shell side
    (`/tmp/ibl5-meta-checks-prepush-<branch with / -> ->.failed`): Phase 2 writes it,
    Phase 6.5 reads it for condition (16), and Phase 7's post-fix re-run deletes it.
    `tmp_dir` exists so tests never touch the real /tmp.
    """
    return os.path.join(tmp_dir, f"ibl5-meta-checks-prepush-{branch.replace('/', '-')}.failed")


def meta_checks_clearance(flag_path: str, post_pr_rc: int) -> str:
    """Three-state clearance for condition (16): pre-push flag file or post-pr run.

    Flag file checked first — a pre-push failure outranks a passing post-pr run.
    """
    if os.path.exists(flag_path):
        return "HELD"
    if post_pr_rc == 0:
        return "CLEARED"
    if post_pr_rc == 1:
        return "HELD"
    return "UNKNOWN"


def _unfenced(lines: list[str]) -> list[str]:
    """Drop lines inside ``` / ~~~ fences, and the fence lines themselves."""
    out: list[str] = []
    opener: str | None = None
    for l in lines:
        is_fence, opener = _fence_step(l, opener)
        if is_fence:
            continue
        if opener is None:
            out.append(l)
    return out


def all_rows_ticked(body: str) -> bool:
    """True only when the Manual Testing window holds no unchecked box anywhere
    and at least one unfenced harness-shaped row, every one of them ticked."""
    section = _manual_section(body)
    if section is None:
        return False
    if any(UNCHECKED_BOX_RE.match(l) for l in section):
        return False
    marks = [m.group(1) for m in (ROW_CHECKBOX_RE.match(l) for l in _unfenced(section)) if m]
    return bool(marks) and all(c == "x" for c in marks)


def manual_testing_verdict(body: str, changed_files: Sequence[str] = ()) -> str:
    """Condition (1) state, identical to shell pr_manual_testing_clearance."""
    clearance = manual_testing_clearance(body, changed_files)
    if clearance == "HELD" and all_rows_ticked(body):
        return "CLEARED"
    return clearance


def dep_numbers(body: str) -> list[int]:
    """Anchored `Depends-on:` lines only (inline prose mentions ignored)."""
    nums: list[int] = []
    for l in (body or "").splitlines():
        if DEP_LINE.match(l):
            nums.extend(int(n) for n in re.findall(r"\d+", l))
    return nums


UI_CLASSIFIER = Path(__file__).resolve().parents[3] / "bin" / "lib" / "ui-change-classifier.sh"
HS_CLASSIFIER = Path(__file__).resolve().parents[3] / "bin" / "lib" / "human-signoff-classifier.sh"
OWNER_APPROVAL_STATES = frozenset({"match", "no-label", "no-record", "mismatch", "error"})


def owner_approval_state(labels, comments, base_ref, head_ref, cwd) -> str:
    """Owner-approval half of condition (7): the hs_approval_state token. Fail closed."""
    if "human-approved" not in labels:
        return "no-label"
    if not isinstance(comments, list):
        return "error"
    path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            path = fh.name
            json.dump(comments, fh)
        proc = subprocess.run(
            ["bash", "-c", 'source "$1" && hs_approval_state "$2" "$3" "$4" "$5"', "_",
             str(HS_CLASSIFIER), base_ref, head_ref, path, ",".join(labels)],
            cwd=cwd, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return "error"
    finally:
        if path:
            Path(path).unlink(missing_ok=True)
    state = proc.stdout.strip()
    return state if state in OWNER_APPROVAL_STATES else "error"


DIFF_FP_RE = re.compile(r"[0-9a-f]{40}")


def current_diff_fingerprint(base_ref: str, head_ref: str, cwd: str) -> Optional[str]:
    """hs_diff_fingerprint for base...head, or None on any failure (fail closed)."""
    try:
        out = subprocess.run(
            ["bash", "-c", 'source "$1" && hs_diff_fingerprint "$2" "$3"', "_",
             str(HS_CLASSIFIER), base_ref, head_ref],
            cwd=cwd, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    fp = out.stdout.strip()
    return fp if out.returncode == 0 and DIFF_FP_RE.fullmatch(fp) else None


def resolve_owner_approval(gh, git, pr, labels, cwd, plan_false: bool, branch=None) -> str:
    """Runner entry for (7): 'unchecked' unless the plan says auto_merge: false, or the
    branch is a JSB parity branch carrying `human-approved`. The parity case lets an owner
    OK clear the off-lane fallback hold (ADR-0292). Without the label it stays 'unchecked',
    so an unapproved parity PR resolves exactly as before."""
    if not plan_false and not (is_parity_branch(branch) and "human-approved" in labels):
        return "unchecked"
    if "human-approved" not in labels:
        return "no-label"
    try:
        base_ref = f"origin/{gh.pr_base_ref()}"
        git.fetch_base(base_ref)
        comments = gh.pr_comments_json(pr)
    except Exception:  # any read failure keeps (7) held
        return "error"
    return owner_approval_state(labels, comments, base_ref, "HEAD", cwd)


def ui_hold(files: list[str], labels: list[str]) -> str:
    """Condition (8): a UI-touching PR holds until `human-approved`. Fail closed."""
    if "human-approved" in labels:
        return ""
    try:
        proc = subprocess.run(["bash", str(UI_CLASSIFIER), "--paths"],
                              input="\n".join(files) + "\n", capture_output=True,
                              text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return "ui classifier unavailable"
    if proc.returncode == 0:
        hits = [p.strip() for p in proc.stdout.splitlines() if p.strip()]
        if not hits:
            return "UI-touching PR awaiting human-signoff"
        return "UI-touching PR awaiting human-signoff: " + ", ".join(hits)
    if proc.returncode == 1:
        return ""
    return "ui classifier error"


# Plan triggers a sql-equivalence verdict of "ok" may vouch for.
CLEARABLE_PLAN_TRIGGERS = frozenset({"security-surface", "gate-weakening", "golden-snapshot", "sql-equivalent"})
# Tokens the seat may rule on only after a harness-checked evidence verdict is "ok".
# A missing, failed or stale verdict keeps the owner hold (fail closed).
EVIDENCE_GATED_PLAN_TRIGGERS = frozenset({"sql-equivalent"})
# The owner-held tokens. Arming holds these the same way it holds an unknown token. They are
# listed so the vocabulary is explicit and a test can pin that the two sets never overlap.
# bootstrap-hazard, security-irreducible and golden-new are the must-ask shapes of gate 14(e),
# 14(b) and 14(f); their dischargeable siblings keep the clearable tokens above. On a
# jsb-port-*/jsb-capture-* branch inside the parity lane, golden-new is lifted (ADR-0292).
OWNER_HELD_PLAN_TRIGGERS = frozenset({
    "ui", "truly-manual", "schema", "merge-rule", "gate-removal", "one-way", "unresolved-fork",
    "other", "bootstrap-hazard", "security-irreducible", "golden-new",
})
# The self-cleared tokens never reach the seat. trace-pinned lifts conditions (5) and (7)
# only when harness.trace_pinned returns "ok" and it is the plan's only token. The JSB
# parity lane (ADR-0292) also lifts trace-pinned, golden-snapshot and golden-new; see
# LANE_PLAN_TOKENS below.
SELF_CLEARED_PLAN_TRIGGERS = frozenset({"trace-pinned"})
UI_PATH_PREFIXES = ("ibl5/design/", "ibl5/themes/", "ibl5/templates/", "ibl5/jslib/", "ibl5/modules/", "ibl5/images/")
UI_PATH_SUFFIXES = (".css", ".js", ".html", ".twig", "View.php")


def touches_ui(files) -> bool:
    return any(f.startswith(UI_PATH_PREFIXES) or f.endswith(UI_PATH_SUFFIXES) for f in files)


def _ui_paths(inp) -> list[str]:
    """Paths the UI floor and the golden hold classify: both sides of a rename when the caller supplies them."""
    return inp.ui_paths if inp.ui_paths is not None else inp.classification.files


def _golden_flags(inp) -> tuple[bool, bool]:
    """(golden snapshot changed, JSB capture changed) over both sides of a rename.

    classify() sees a rename's new path only, so a rename away from a golden path
    leaves its flags False. _ui_paths adds the old path; OR-ing the classification
    flags keeps every hold the new-path list already raised."""
    paths = _ui_paths(inp)
    golden = inp.classification.golden_changed or any(p in GOLDEN_PATHS for p in paths)
    jsb = inp.classification.jsb_capture_changed or any(p.startswith(JSB_CAPTURE_PREFIX) for p in paths)
    return golden, jsb


def plan_triggers_clearable(triggers, sql_equivalence_evidence: str) -> bool:
    """True when condition (7)'s plan tokens may go to the seat. Fails closed."""
    tokens = set(triggers or ())
    if not tokens or not tokens <= CLEARABLE_PLAN_TRIGGERS:
        return False
    if tokens & EVIDENCE_GATED_PLAN_TRIGGERS and sql_equivalence_evidence != "ok":
        return False
    return True


def trace_pinned_lifts(inp) -> bool:
    """True only when the plan names exactly trace-pinned, its evidence is "ok",
    and no raw JSB capture changed. Fails closed."""
    return (set(inp.plan_hold_triggers or ()) == SELF_CLEARED_PLAN_TRIGGERS
            and inp.trace_pinned_evidence == "ok"
            and not _golden_flags(inp)[1])


PARITY_BRANCH_PREFIXES = ("jsb-port-", "jsb-capture-")
# hold_trigger tokens a parity-lane PR may carry; any other token keeps condition (7) as today.
# golden-new is here because gate 14(f) assigns it to captures and to uncaptured golden ports.
LANE_PLAN_TOKENS = frozenset({"trace-pinned", "golden-snapshot", "golden-new"})
PARITY_FALLBACK_REASON = "JSB parity branch outside the parity lane"


def is_parity_branch(branch) -> bool:
    return isinstance(branch, str) and branch.startswith(PARITY_BRANCH_PREFIXES)


def parity_lane_lifts(inp) -> bool:
    """True only on a parity branch whose path fence said "ok" and whose plan carries no
    hold token outside LANE_PLAN_TOKENS (ADR-0292). An empty token set passes here so a
    plan-blind or auto_merge: true parity PR arms; condition (7)'s auto_merge: false branch
    also requires a non-empty token set. Fails closed."""
    return (is_parity_branch(inp.branch) and inp.parity_lane == "ok"
            and set(inp.plan_hold_triggers or ()) <= LANE_PLAN_TOKENS)


def parity_lane_fallback_holds(inp) -> bool:
    """A parity PR off the lane keeps the owner hold every port plan carried before the lane
    (ADR-0292). A trace-pinned lift still clears it. Fails closed."""
    return (is_parity_branch(inp.branch) and not parity_lane_lifts(inp)
            and not trace_pinned_lifts(inp))


PARITY_TOKEN_DETAIL = "hold_trigger outside the lane"


def parity_fallback_detail(inp) -> str:
    """Why the fallback hold fired. A path verdict of "ok" means the plan carried a hold
    token outside LANE_PLAN_TOKENS, so name the token, never the bare word "ok"."""
    if inp.parity_lane != "ok":
        return str(inp.parity_lane)
    extra = sorted(set(inp.plan_hold_triggers or ()) - LANE_PLAN_TOKENS)
    return f"{PARITY_TOKEN_DETAIL}: {', '.join(extra) or 'unknown'}"


def deterministic_safety_holds(cls: Classification, title: str, *,
                               merge_danger_state: str = "MISSING") -> list[str]:
    """Condition (9)'s enumerable hold-triggers. The bounded LLM verdict (when
    enabled) can only APPEND to this list.

    Scans the comment-stripped added lines of up .sql migrations only, so schema-dump, doc and
    code text, SQL comments and down files never hold here. When merge_danger_state is TWO-WAY,
    merge danger trigger 1 already ran this scan and prove_revertible released it, so (9)
    defers. Any other state, the fail-closed default included, holds."""
    holds: list[str] = []
    if merge_danger_state == "TWO-WAY":
        return holds
    sql = strip_added_sql_comments(migration_sections(cls.migration_diff or "", _UP_SQL_MIGRATION_RE))
    if cls.has_migration and DESTRUCTIVE_SQL.search(sql):
        holds.append("destructive/schema-tightening migration in realized diff")
    return holds


@dataclass
class ArmInputs:
    """Everything Phase 6.5 consumes — carried state only, never recomputed."""
    pr_body: str
    pr_title: str
    pr_labels: list[str]
    classification: Classification
    unresolved_conformance: list[str]
    phase5_status: Optional[str]              # "pass"|"fail"|"skipped"|None(=indeterminate)
    plan_auto_merge_false: bool
    headless: bool
    dep_state_lookup: Callable[[int], str]    # pr number -> state ("MERGED"/"OPEN"/"UNKNOWN")
    # Condition (19) — executable mutation claims (ADR-0199); first defaulted fields, since
    # a dataclass cannot default a field ahead of the required ones above. None = the step did not run (holds).
    exec_mutations_holding: Optional[tuple[str, ...]] = None
    exec_mutations_tree_suspect: bool = True
    # Condition (19), ADR-0244: hold reasons from the Plan checks step. None (the
    # default) means the step did not run and holds, so a forgotten field fails closed.
    plan_checks_holding: Optional[tuple[str, ...]] = None
    ui_paths: Optional[list[str]] = None  # git.conformance_files(): lists a rename's source too; None = classification.files
    docs_refresh_rules_diffs: Optional[dict[str, str]] = None  # split_docs_refresh_rules_diffs(); None = never captured -> rules paths hold
    llm_safety_holds: list[str] = field(default_factory=list)  # bounded-LLM ADDed holds
    plan_slug_drift: str = ""                 # plan adopted by slug drift -> hold
    unresolved_findings: Optional[list[str]] = None   # None = never consulted -> BLOCKS
    review_terminal: Optional[str] = None             # slim seat terminal word (READY / NOT READY); None or "" = seat did not run
    current_tree: str = ""                            # git rev-parse HEAD^{tree}
    conflict_resolved: Optional[bool] = None          # None = never consulted -> BLOCKS
    conflict_verdict: Optional[str] = None            # verdict-file line 1; None = ABSENT -> HOLDS
    failed_checks: list[str] = field(default_factory=list)  # checks in gh's fail bucket at arm time
    aggregator_required: bool = False   # master protection requires AGGREGATOR_CONTEXT; False = (15) blocks
    meta_checks_status: str = "CLEARED"               # pre-push meta-check gate; "HELD"/"UNKNOWN" blocks
    gate_backtest_status: str = "NOT-APPLICABLE"      # gate replay verdict; "HELD"/"UNKNOWN"/other blocks
    gate_backtest_reason: str = ""                    # verdict reason, surfaced in the hold line
    merge_danger_state: str = "MISSING"   # runner._arm_merge_danger_state: classify_body re-checked against the diff floor; only "TWO-WAY" arms (fail-closed default)
    plan_auto_merge_value: Optional[str] = None   # raw line-1 `auto_merge:` value; None = absent
    owner_approval: str = "unchecked"   # (7) token from resolve_owner_approval
    plan_hold_triggers: tuple = ()                # line-1 `hold_trigger:` tokens; under auto_merge: false, () keeps condition (7) with the owner, even inside the JSB parity lane
    sql_equivalence_evidence: str = "unchecked"   # sql_equivalence.arm_input_value(); only "ok" lets `sql-equivalent` reach the seat
    trace_pinned_evidence: str = "unchecked"   # trace_pinned.arm_input_value(); only "ok" with hold_trigger exactly trace-pinned lifts (5) and (7)
    parity_lane: str = "unchecked"   # parity_lane.arm_input_value(); only "ok" on a jsb-port-*/jsb-capture-* branch lifts (5) and (7) (ADR-0292)
    branch: str = ""                              # git.branch(); "" fails the docs-refresh branch clause (fail-closed)
    retried_stages: list[str] = field(default_factory=list)   # RunResult.retries keys; only decorates a no-verdict hold reason, never clears one
    conformance_fix_note: str = ""   # Phase 5.0-pre fixer summary appended to the condition-(3) hold line; "" = fixer did not run
    outcome_state: str = "missing"   # condition (22): outcome_verdict state on this head; only "works" arms a behavior diff


def docs_refresh_verdict(inputs: "ArmInputs") -> Optional[str]:
    """Condition (7)'s docs-refresh review word: the slim seat's terminal word.

    `docs_refresh_holds` holds on anything but exactly READY, so a seat that did not
    run (None or "") still records the hold.
    """
    return inputs.review_terminal


DOCS_REFRESH_RULES_PREFIXES = (".claude/rules/", "engine/.claude/rules/")
_RULES_DATE_RE = re.compile(r"last_verified: [0-9]{4}-[0-9]{2}-[0-9]{2}")
_RULES_INDEX_RE = re.compile(r"index [0-9a-f]+\.\.[0-9a-f]+ 100644")
_RULES_HUNK_RE = re.compile(r"@@ -1(,[0-9]+)? \+1(,[0-9]+)? @@")


def docs_refresh_rules_path(path: str) -> bool:
    """A `.md` file under .claude/rules/ or engine/.claude/rules/, any depth."""
    return path.endswith(".md") and path.startswith(DOCS_REFRESH_RULES_PREFIXES)


def split_docs_refresh_rules_diffs(diff: Optional[str],
                                   files: Sequence[str]) -> Optional[dict[str, str]]:
    """Per-path sections of a unified diff, for rules paths in `files` only.

    None in means the diff was never captured, and None comes back out (every
    rules path then holds). A section starts at the exact line
    `diff --git a/<p> b/<p>`; a quoted or renamed header matches nothing, so
    that path has no section and holds. A path appearing twice gets both
    sections joined, and the second `diff --git` line fails the predicate.
    """
    if diff is None:
        return None
    lines = diff.split("\n")
    if lines and lines[-1] == "":  # a diff ends in a newline
        lines.pop()
    wanted = {f"diff --git a/{p} b/{p}": p for p in files if docs_refresh_rules_path(p)}
    out: dict[str, list[str]] = {}
    cur: Optional[str] = None
    for ln in lines:
        if ln.startswith("diff --git "):
            cur = wanted.get(ln)
        if cur is not None:
            out.setdefault(cur, []).append(ln)
    return {p: "\n".join(ls) for p, ls in out.items()}


def docs_refresh_rules_date_only(path: str, section: Optional[str]) -> bool:
    """Shell twin: pr_docs_refresh_rules_date_only. True only when `section` is a
    lone, strictly advancing `last_verified:` bump inside the YAML frontmatter.

    Fail-closed: no section, a mode/rename/new/deleted/binary header, a hunk not
    starting at line 1, a second hunk, a `\\ No newline` line, a blank line with
    no leading space, a frontmatter `---` not visible in context, or any second
    changed line returns False.
    """
    if not docs_refresh_rules_path(path) or section is None:
        return False
    lines = section.split("\n")
    if lines[0] != f"diff --git a/{path} b/{path}":
        return False
    i = 1
    while i < len(lines) and not lines[i].startswith("@@"):
        ln = lines[i]
        if not (_RULES_INDEX_RE.fullmatch(ln) or ln in (f"--- a/{path}", f"+++ b/{path}")):
            return False
        i += 1
    if i >= len(lines) or not _RULES_HUNK_RE.match(lines[i]):
        return False
    minus = plus = 0
    old_line: Optional[str] = None
    new_line: Optional[str] = None
    prev = ""
    fm_open = fm_closed = in_fm = False
    for n, ln in enumerate(lines[i + 1:]):
        tag, text = ln[:1], ln[1:]
        if tag == " ":
            if n == 0 and text == "---":
                fm_open = True
            elif text == "---":
                fm_closed = True
        elif tag == "-":
            minus += 1
            if minus == 1:
                old_line = text
                in_fm = fm_open and not fm_closed
        elif tag == "+":
            plus += 1
            if prev == "-" and new_line is None:
                new_line = text
        else:
            return False
        prev = tag
    if minus != 1 or plus != 1:
        return False
    if old_line is None or new_line is None:
        return False
    if not in_fm:
        return False
    if not (_RULES_DATE_RE.fullmatch(old_line) and _RULES_DATE_RE.fullmatch(new_line)):
        return False
    old_date = old_line.removeprefix("last_verified: ")
    new_date = new_line.removeprefix("last_verified: ")
    if not new_date > old_date:
        return False
    return True


def docs_refresh_path_ok(path: str) -> bool:
    """Shell twin: pr_docs_refresh_path_ok. Default-deny docs allowlist.

    `.md` under ibl5/docs/, a class README at ibl5/classes/*/README.md (the bash
    `*` spans `/`, hence `.*` here), or the root README.md. Any .claude/ path,
    bin/, .github/, tests, code, config, or non-.md file is rejected.
    """
    if not path.endswith(".md"):
        return False
    return (path.startswith("ibl5/docs/")
            or _DOCS_REFRESH_CLASS_README.fullmatch(path) is not None
            or path == "README.md")


def docs_refresh_holds(head_ref: Optional[str], files: Sequence[str],
                       merge_danger_state: Optional[str], verdict: Optional[str],
                       rules_diffs: Optional[dict[str, str]] = None) -> list[str]:
    """Shell twin: pr_docs_refresh_hold. One `docs-refresh:<clause>` string per
    FAILED clause, in the shell's fixed order; empty list = every clause passed.
    A rules path passes only when `docs_refresh_rules_date_only` accepts its
    section from `rules_diffs`; None or a missing entry holds with the same
    `docs-refresh:paths:<path>` token.
    """
    holds: list[str] = []
    ref = head_ref or ""
    if not ref.startswith(DOCS_REFRESH_BRANCH_PREFIX):
        holds.append(f"docs-refresh:branch:{ref or '<empty>'}")
    paths = [p for p in files if p]
    if not paths:
        holds.append("docs-refresh:paths:empty")
    else:
        def _ok(p: str) -> bool:
            return docs_refresh_path_ok(p) or docs_refresh_rules_date_only(p, (rules_diffs or {}).get(p))
        bad = next((p for p in paths if not _ok(p)), None)
        if bad is not None:
            holds.append(f"docs-refresh:paths:{bad}")
    md = merge_danger_state or "MISSING"
    if md != "TWO-WAY":
        holds.append(f"docs-refresh:merge-danger:{md}")
    word = (verdict or "").strip()
    if word != "READY":
        holds.append(f"docs-refresh:verdict:{word or '<none>'}")
    return holds


def conflict_flag_path(branch: str, tmp_dir: str = "/tmp") -> str:
    """The Python spelling of the skill's `rev-parse --abbrev-ref HEAD | tr '/:' '--'` key."""
    return os.path.join(tmp_dir,
                        "postplan-conflict-resolved-" + branch.translate(str.maketrans("/:", "--")))


_SHA_LINE = re.compile(r"^[0-9a-f]{40}$")

FLAG_ABSENT = "absent"
FLAG_CARRIED = "carried"    # at least one recorded SHA is an ancestor of HEAD -> hold stays
FLAG_STALE = "stale"        # every recorded SHA (or the legacy witnesses) prove a rewrite
FLAG_UNKNOWN = "unknown"    # unreadable, malformed, or legacy with no rewrite proof -> hold stays


def record_conflict_resolution(branch: str, sha: str, tmp_dir: str = "/tmp") -> str:
    """Append the resolving HEAD SHA (one per line) to the condition-(14) marker.
    Returns the marker path. A malformed SHA raises so a bad caller cannot write a
    marker the classifier would later treat as unknown."""
    sha = sha.strip()
    if not _SHA_LINE.match(sha):
        raise ValueError(f"record_conflict_resolution: not a full SHA: {sha!r}")
    path = conflict_flag_path(branch, tmp_dir)
    with open(path, "a") as fh:
        fh.write(sha + "\n")
    return path


def classify_conflict_flag(
    flag_path: str,
    notes_path: str,
    is_ancestor: Callable[[str], bool],
    legacy_rewritten: Callable[[float], bool],
) -> tuple[str, str]:
    """Decide what the condition-(14) marker at flag_path describes.

    Returns (state, detail). States: FLAG_ABSENT, FLAG_CARRIED, FLAG_STALE, FLAG_UNKNOWN.
    - SHA lines (written by record_conflict_resolution): CARRIED when any SHA is an
      ancestor of HEAD, STALE when none is.
    - Legacy empty marker (skill or pre-change harness): STALE only when
      legacy_rewritten(floor) says so, where floor is the newest mtime among the flag
      and the notes file. Anything else is UNKNOWN (fail closed).
    - Any read error or a non-SHA non-blank line is UNKNOWN (fail closed).
    """
    if not os.path.lexists(flag_path):
        return FLAG_ABSENT, ""
    try:
        with open(flag_path, encoding="utf-8") as fh:
            raw = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        return FLAG_UNKNOWN, f"unreadable marker: {exc.__class__.__name__}"
    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    bad = [l for l in lines if not _SHA_LINE.match(l)]
    if bad:
        return FLAG_UNKNOWN, f"malformed marker line: {bad[0][:60]!r}"
    if lines:
        for sha in lines:
            if is_ancestor(sha):
                return FLAG_CARRIED, f"recorded resolution {sha} is in HEAD history"
        return FLAG_STALE, ("recorded resolution(s) " + ", ".join(s[:12] for s in lines)
                            + " absent from HEAD history (history rewritten)")
    try:
        floor = os.path.getmtime(flag_path)
        if os.path.exists(notes_path):
            floor = max(floor, os.path.getmtime(notes_path))
    except OSError as exc:
        return FLAG_UNKNOWN, f"legacy marker mtime unreadable: {exc.__class__.__name__}"
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(floor))
    if legacy_rewritten(floor):
        return FLAG_STALE, (f"legacy empty marker from {stamp}: no merge commit in range and "
                            "every branch commit is newer than the marker")
    return FLAG_UNKNOWN, (f"legacy empty marker from {stamp}: a merge commit or an older "
                          "commit is still in range; keeping the hold")


def conflict_verdict_for(branch: str, tmp_dir: str = "/tmp") -> Optional[str]:
    """Read the SHA sidecar then the verdict file; return line 1 stripped, or None on any failure."""
    key = branch.translate(str.maketrans("/:", "--"))
    sidecar = os.path.join(tmp_dir, f"postplan-conflict-sha-{key}.txt")
    try:
        sha = open(sidecar).read().strip()
        if not sha:
            return None
        verdict_file = os.path.join(tmp_dir, f"postplan-conflict-verdict-{key}-{sha}.ok")
        return open(verdict_file).readline().rstrip() or None
    except OSError:
        return None


def evaluate(inp: ArmInputs) -> ArmDecision:
    cs: list[ConditionResult] = []

    # New paths only, on purpose: a renamed-away spec's old path is no test evidence (backlog#1947).
    # manual_testing_verdict folds the all-ticked clear into the sentinel
    # clearance (backlog#2332); UNKNOWN (no heading) still holds.
    clearance = manual_testing_verdict(inp.pr_body, inp.classification.files)
    cond1_held = clearance != "CLEARED"
    cs.append(ConditionResult(1, "manual-testing-clearance", cond1_held,
                              f"state={clearance}" if cond1_held else ""))

    cs.append(ConditionResult(3, "unresolved-MISSING-items", bool(inp.unresolved_conformance),
                              "; ".join(inp.unresolved_conformance)
                              + (f" [conformance-fix: {inp.conformance_fix_note}]"
                                 if inp.conformance_fix_note and inp.unresolved_conformance else "")))

    p5 = inp.phase5_status
    # Three-state on the value, fail-closed (backlog #654): only "pass" and "skipped"
    # clear. None means no status was recorded (Phase 5 never reached its END),
    # which is indeterminate and holds, matching the skill block's absent-file arm.
    p5_blocked = p5 not in ("pass", "skipped")
    if p5 == "fail":
        p5_reason = "Phase 5 deterministic failure"
    elif p5 is None:
        p5_reason = "Phase 5 status never recorded (indeterminate, not clean)"
    elif p5_blocked:
        p5_reason = f"Phase 5 status unrecognised: {p5!r}"
    else:
        p5_reason = ""
    cs.append(ConditionResult(4, "phase5-verify", p5_blocked, p5_reason))

    golden_hit, jsb_hit = _golden_flags(inp)
    golden = golden_hit or jsb_hit
    lifted = golden and (trace_pinned_lifts(inp) or parity_lane_lifts(inp))
    blocked = golden and inp.headless and not lifted
    # Name what actually changed, so the plain-words hold line (hold_text) can say it.
    what = " and ".join(name for name, hit in (
        ("golden snapshot", golden_hit),
        ("JSB capture", jsb_hit)) if hit)
    c5 = ConditionResult(5, "golden-snapshot-headless", blocked,
                         f"{what} changed in headless mode" if blocked else "")
    if lifted:
        c5.warning = ("golden or capture change cleared by the JSB parity lane (harness.parity_lane)"
                      if parity_lane_lifts(inp)
                      else "golden change cleared by trace-pinned evidence (harness.trace_pinned)")
    elif golden and not inp.headless:
        c5.warning = ("golden.json changed: simulation behavior changed. Confirm this was an "
                      "intentional `make -C engine golden-update`, not a masked regression")
    cs.append(c5)

    unmerged = []
    for n in dep_numbers(inp.pr_body):
        state = "UNKNOWN"
        try:
            state = inp.dep_state_lookup(n) or "UNKNOWN"
        except Exception:
            state = "UNKNOWN"
        if state != "MERGED":       # fail-closed on UNKNOWN
            unmerged.append(f"#{n}({state})")
    cs.append(ConditionResult(6, "depends-on-merge-order", bool(unmerged), ", ".join(unmerged)))

    # Condition (7), plan-time hold, four-way on the raw frontmatter value:
    #   absent / "true"     -> no hold, except a jsb-port-*/jsb-capture-* branch off the
    #                          JSB parity lane holds (PARITY_FALLBACK_REASON, ADR-0292)
    #   "false"             -> hold (the bool stays authoritative
    #                          so callers that only set it keep their meaning)
    #                          "false" clears on a
    #                          trace-pinned lift, or on a parity-lane lift whose plan names
    #                          a non-empty hold_trigger set inside LANE_PLAN_TOKENS
    #   DOCS_REFRESH_TOKEN  -> hold iff any docs-refresh clause fails on the REALIZED PR
    #   anything else       -> hold (unknown value, fail-closed; it armed silently before)
    val = inp.plan_auto_merge_value
    if inp.plan_auto_merge_false or val == "false":
        if trace_pinned_lifts(inp) or (parity_lane_lifts(inp) and inp.plan_hold_triggers):
            # An empty token set keeps the owner hold: a held plan whose hold_trigger
            # line is missing or did not parse may hold for a reason written only in prose.
            c7_blocked, c7_reason = False, ""
        else:
            c7_blocked, c7_reason = True, "plan declares auto_merge: false"
    elif val is None or val == "true":
        if parity_lane_fallback_holds(inp):
            c7_blocked, c7_reason = True, f"{PARITY_FALLBACK_REASON}: {parity_fallback_detail(inp)}"
        else:
            c7_blocked, c7_reason = False, ""
    elif val == DOCS_REFRESH_TOKEN:
        holds7 = docs_refresh_holds(inp.branch, inp.ui_paths if inp.ui_paths is not None else inp.classification.files,
                                    inp.merge_danger_state, docs_refresh_verdict(inp),
                                    rules_diffs=inp.docs_refresh_rules_diffs)
        c7_blocked = bool(holds7)
        c7_reason = (f"auto_merge: {DOCS_REFRESH_TOKEN} failed: " + ", ".join(holds7)
                     + " (verdict source: slim-review)") if holds7 else ""
    else:
        c7_blocked = True
        c7_reason = (f"unknown auto_merge value {val!r}; only true, false or "
                     f"{DOCS_REFRESH_TOKEN} are recognized")
    cs.append(ConditionResult(7, "plan-auto-merge-hold", c7_blocked, c7_reason))

    u_hold = ui_hold(_ui_paths(inp), inp.pr_labels)
    cs.append(ConditionResult(8, "ui-review-floor", bool(u_hold), u_hold))

    pipe = "pipeline-authored" in inp.pr_labels
    cs.append(ConditionResult(10, "pipeline-authored-floor", pipe,
                              "pipeline-authored label present" if pipe else ""))

    # Condition (11) — any unresolved review thread. The shell-out lives in
    # adapters/ghad.py::unresolved_findings and returns one `unresolved-finding:N`
    # entry per scored open thread and `unresolved-finding:-` per unscored one
    # (human prose, bot note, outdated anchor, deleted root comment). Every entry
    # holds; the split below is for the reason text only. Trust and authorship are
    # never consulted here: thread_ingestion.py decides what a run may ACT on,
    # this decides whether the PR may merge. None / api-error / cap stay fail-closed.
    # Threads whose first comment carries a trusted <!-- label: nit --> or
    # <!-- label: pre-existing --> marker are dropped by pr_unresolved_findings_hold
    # before this list is built; this grader never parses labels and still holds on
    # any non-empty list.
    uf = inp.unresolved_findings
    if uf is None:
        r = "unresolved review-thread state not consulted — fail-closed"
    elif "unresolved-findings-api-error" in uf:
        r = "cannot verify review-thread state (GitHub API error) — fail-closed"
    elif "unresolved-findings-cap" in uf:
        r = "review-thread list hit the 100-thread page cap — fail-closed"
    elif uf:
        unscored = sum(1 for x in uf if x == "unresolved-finding:-")
        scored = len(uf) - unscored
        r = (f"{len(uf)} unresolved review thread(s) ({scored} scored, {unscored} unscored): "
             + " ".join(uf))
    else:
        r = ""
    cs.append(ConditionResult(11, "unresolved-review-threads", bool(r), r))

    # Condition (13). The number tracks the skill's condition number, not this list's
    # position: (11) now lives directly above and (12) is retired. Do not
    # renumber this to 11 or 12.
    cs.append(ConditionResult(13, "plan-slug-drift", bool(inp.plan_slug_drift),
                              f"plan '{inp.plan_slug_drift}' adopted by slug drift — "
                              "confirm it is this branch's plan"
                              if inp.plan_slug_drift else ""))

    # Condition (14) — this BRANCH carries a /post-plan auto-resolved rebase conflict.
    # The flag outlives the run that wrote it: SKILL.md Phase 2 creates it and nothing
    # ever deletes it, so an earlier skill run on this branch still holds here.
    # Clearing path: flag True + verdict exactly "CONFLICT-REVIEW=CLEAN". Every other
    # state — flag None, flag True with ABSENT/FOUND-PROBLEM/None verdict — holds.
    if inp.conflict_resolved is None:
        r = "conflict-resolved flag not consulted — fail-closed"
    elif inp.conflict_resolved:
        verdict = inp.conflict_verdict
        if verdict == "CONFLICT-REVIEW=CLEAN":
            r = ""
        else:
            observed = repr(verdict) if verdict is not None else "ABSENT"
            retried = (" after 1 retry"
                       if verdict == "CONFLICT-REVIEW=ABSENT"
                       and "conflict-review" in inp.retried_stages else "")
            r = (f"this branch carries a /post-plan auto-resolved rebase conflict — "
                 f"conflict-review verdict={observed}{retried}; need CONFLICT-REVIEW=CLEAN")
    else:
        r = ""
    cs.append(ConditionResult(14, "conflict-auto-resolved", bool(r), r))

    # Condition (15) — checks already in gh's `fail` bucket on the PR's current head.
    # FAIL-OPEN ON PENDING CHECKS: `probe_failed_checks` returning [] means "no failure
    # proven at arm time", never "all checks are green". A check that has not yet
    # reported is invisible to the probe and therefore clears (15). This condition
    # catches fast-failing checks that are already red when the arming decision runs —
    # it does NOT wait for slow checks to settle (that is Phase 7's job). An empty
    # `failed_checks` list is a deliberate pass-through, not a green signal: the only
    # correct way to clear a real hold is to fix CI and re-run, never to assume
    # absence of a probe result means success. Additive: can only ADD a hold, never
    # release one. The one exception: demotion to a warning happens only when
    # `aggregator_required` is True, which the runner sets from live branch protection.
    # The default False keeps the block, so a harness that never consults protection
    # behaves exactly as before.
    red = ", ".join(inp.failed_checks)
    if inp.failed_checks and inp.aggregator_required:
        c15 = ConditionResult(15, "red-ci-check", False, "")
        c15.warning = (f"red CI check(s): {red} — arming anyway; the required "
                       f"'{AGGREGATOR_CONTEXT}' context keeps the merge blocked until green")
    else:
        c15 = ConditionResult(15, "red-ci-check", bool(inp.failed_checks), red)
    cs.append(c15)

    # Condition (16) — pre-push meta-check gate flag or post-pr run failure.
    mc = inp.meta_checks_status
    mc_blocked = mc != "CLEARED"
    cs.append(ConditionResult(16, "meta-checks", mc_blocked,
                              f"state={mc}" if mc_blocked else ""))

    # Condition (17) — gate backtest: a changed gate flagged clean PRs, or its replay failed.
    gb = inp.gate_backtest_status
    gb_blocked = gb not in ("NOT-APPLICABLE", "CLEARED")
    gb_reason = f"state={gb}" + (f"; {inp.gate_backtest_reason}" if inp.gate_backtest_reason else "")
    cs.append(ConditionResult(17, "gate-backtest", gb_blocked, gb_reason if gb_blocked else ""))

    # Condition (18) — merge danger door: only a well-formed two-way line arms.
    md = inp.merge_danger_state
    md_blocked = md != "TWO-WAY"
    md_retried = " after 1 retry" if md == "MISSING" and "merge-danger" in inp.retried_stages else ""
    cs.append(ConditionResult(18, "merge-danger", md_blocked,
                              f"state={md}{md_retried}" if md_blocked else ""))

    # condition (19) — executable mutations and Plan checks (ADR-0244): the Plan checks CI
    # job has not failed and post-plan confirmed its block and label. The local mutation
    # fields stay for a caller that still fills them. Fail-closed, additive.
    xm = inp.exec_mutations_holding
    pc = inp.plan_checks_holding
    xm_blocked = (xm is None or bool(xm) or inp.exec_mutations_tree_suspect
                  or pc is None or bool(pc))
    if xm is None:
        parts = ["executable-mutation step did not run"]
    else:
        parts = (["tree not verified clean after mutation"] if inp.exec_mutations_tree_suspect
                 else []) + list(xm)
    parts += ["plan-checks step did not run"] if pc is None else list(pc)
    xm_reason = "; ".join(parts)[:300]
    cs.append(ConditionResult(19, "exec-mutations", xm_blocked, xm_reason if xm_blocked else ""))

    # condition (22) — outcome verdict (ADR-0336). Fail closed: a missing exempt list raises.
    # Stays out of the second-reviewer clear set (7, 10, 17), so no seat can clear it.
    files = _ui_paths(inp)
    needs = outcome_verdict.needs_outcome(files)
    if needs and inp.outcome_state != "works":
        cs.append(ConditionResult(22, "outcome-verdict", True,
                                  f"outcome verdict is {inp.outcome_state} on this head; "
                                  "the outcome bot must report Works first"))
    else:
        cs.append(ConditionResult(22, "outcome-verdict", False, ""))

    return ArmDecision(armed=not any(c.blocked for c in cs), conditions=cs)
