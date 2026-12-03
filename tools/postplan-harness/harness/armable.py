"""Phase 6.5 — the twenty-one arming conditions as pure, typed functions.

The numbers track the SKILL's condition numbers, not this list's position. The set is
now {1..21} with no gaps: condition (11) shells out to
`bin/lib/pr-armable.sh::pr_unresolved_findings_hold` for unresolved review-thread
findings, condition (14) reads the run-local conflict-resolved flag, condition (15)
probes for already-red CI checks at arm time, condition (16) checks the
pre-push local meta-check gate, and condition (17) holds when the gate backtest
flagged clean PRs or could not run. Condition (21) adds the Phase 5.5 reviewer's typed holds and never clears one.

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

from . import labels
from .classify import GOLDEN_PATHS, JSB_CAPTURE_PREFIX
from .sql_comments import migration_sections, strip_added_sql_comments
from .state import ArmDecision, Classification, ConditionResult, Finding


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
    """Extract lines in the `## Manual Testing` window. Returns None when the heading is absent."""
    lines = (body or "").splitlines()
    section: list[str] = []
    in_sec = False
    for l in lines:
        if re.match(r"^## Manual Testing", l):
            in_sec = True
            continue
        if in_sec and re.match(r"^## ", l):
            break
        if in_sec:
            section.append(l)
    if not in_sec:
        return None
    return section


def manual_testing_clearance(body: str, changed_files: Sequence[str] = ()) -> str:
    """pr_manual_testing_clearance port: CLEARED / HELD / UNKNOWN.

    Scan window: from `^## Manual Testing` to the next `^## ` line. Any body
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


def all_rows_ticked(body: str) -> bool:
    """True only when the Manual Testing window holds at least one harness-shaped
    checkbox row and every one of them is ticked."""
    section = _manual_section(body)
    if section is None:
        return False
    marks = [m.group(1) for m in (ROW_CHECKBOX_RE.match(l) for l in section) if m]
    return bool(marks) and all(c == "x" for c in marks)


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
C7_APPROVAL_REASONS = {
    "no-label": "no human-approved label",
    "no-record": "human-approved has no current approval record",
    "mismatch": "human-approved was given for an older diff",
    "error": "the owner approval could not be verified",
}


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


def resolve_owner_label(gh, pr, labels) -> str:
    """Runner entry for (8): who applied the newest `human-approved` label. 'unchecked' when
    the label is absent, else 'owner', 'not-owner' or 'error' (fail closed)."""
    if "human-approved" not in labels:
        return "unchecked"
    path = None
    try:
        events = gh.pr_events_json(pr)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            path = fh.name
            json.dump(events, fh)
        proc = subprocess.run(
            ["bash", "-c", 'source "$1" && hs_owner_label_ok "$2"', "_", str(HS_CLASSIFIER), fh.name],
            capture_output=True, text=True, timeout=30)
    except Exception:  # adapter, OS, subprocess or value error keeps (8) held
        return "error"
    finally:
        if path:
            Path(path).unlink(missing_ok=True)
    return {0: "owner", 1: "not-owner"}.get(proc.returncode, "error")


def _ci_hold(files: list[str]) -> str:
    """Condition (8), CI half: a PR that edits a CI definition holds until `human-approved`."""
    try:
        proc = subprocess.run(["bash", str(UI_CLASSIFIER), "--ci-paths"],
                              input="\n".join(files) + "\n", capture_output=True,
                              text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return "ui classifier unavailable"
    if proc.returncode == 0:
        hits = [p.strip() for p in proc.stdout.splitlines() if p.strip()]
        return "CI workflow change awaiting human-signoff: " + ", ".join(hits)
    if proc.returncode == 1:
        return ""
    return "ui classifier error"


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
        return _ci_hold(files)
    return "ui classifier error"


# Second-review clear. A blind Opus seat may clear these holds, and only when every
# blocked condition is one of them and each passes its own check below. Anything else
# stays with the owner. The UI floor is deliberately broad: a false positive keeps a hold.
SECOND_REVIEW_CLEARABLE = frozenset({7, 10, 12, 17})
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
    (ADR-0292). An owner OK or a trace-pinned lift still clears it. Fails closed."""
    return (is_parity_branch(inp.branch) and not parity_lane_lifts(inp)
            and inp.owner_approval != "match" and not trace_pinned_lifts(inp))


PARITY_TOKEN_DETAIL = "hold_trigger outside the lane"


def parity_fallback_detail(inp) -> str:
    """Why the fallback hold fired. A path verdict of "ok" means the plan carried a hold
    token outside LANE_PLAN_TOKENS, so name the token, never the bare word "ok"."""
    if inp.parity_lane != "ok":
        return str(inp.parity_lane)
    extra = sorted(set(inp.plan_hold_triggers or ()) - LANE_PLAN_TOKENS)
    return f"{PARITY_TOKEN_DETAIL}: {', '.join(extra) or 'unknown'}"


def second_review_candidates(inp, cs) -> dict[int, str]:
    """{condition number: hold reason} the seat may rule on; {} keeps every hold."""
    blocked = {c.number: c for c in cs if c.blocked}
    blocked_nums = set(blocked)
    if not blocked_nums or not blocked_nums <= SECOND_REVIEW_CLEARABLE:
        return {}
    # The UI floor covers all four conditions: a UI-touching PR stays with the owner.
    if touches_ui(_ui_paths(inp)):
        return {}
    if 7 in blocked_nums:
        if inp.plan_auto_merge_value != "false" and not inp.plan_auto_merge_false:
            return {}
        if not plan_triggers_clearable(inp.plan_hold_triggers, inp.sql_equivalence_evidence):
            return {}
    if 12 in blocked_nums:
        selected, _ = select_fidelity_verdict(inp.fidelity_verdict, inp.fidelity_verdict_2,
                                              inp.fidelity_tree_2, inp.current_tree)
        # A verdict that never ran is indeterminate; only a real NOT READY with
        # gate-edit-only findings goes to the seat.
        if (selected or "").strip() != "NOT READY" or not inp.fidelity_gate_edit_only:
            return {}
    if 17 in blocked_nums and inp.gate_backtest_status != "HELD":
        return {}
    return {n: blocked[n].reason for n in blocked_nums}


def _apply_second_review(inp, cs, cands) -> list[str]:
    """Unblock each candidate a fresh CLEAN verdict names; note why on the rest."""
    if not cands:
        return []
    by_number = {c.number: c for c in cs}
    fresh = bool(inp.current_tree) and inp.second_review_tree == inp.current_tree
    if inp.second_review_verdict is None:
        why = inp.second_review_reject_reason
        note = f"absent, {why}" if why else "absent"
    elif not fresh:
        note = "stale tree"
    elif inp.second_review_verdict == "CLEAN":
        note = "no CLEARS line"
    else:
        note = f"{inp.second_review_verdict} {inp.second_review_reject_reason}".strip()
    cleared: list[str] = []
    for n in sorted(cands):
        c = by_number[n]
        if inp.second_review_verdict == "CLEAN" and fresh and n in inp.second_review_clears:
            c.blocked = False
            c.reason = ""
            cleared.append(f"({n}) {c.name}: {inp.second_review_clears[n]}")
        else:
            c.reason = f"{c.reason}; second reviewer: {note}"
    return cleared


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
    findings: list[Finding]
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
    fidelity_verdict: Optional[str] = None    # Phase 5.5 verdict word; None = never ran (blocks)
    degraded_agents: list[str] = field(default_factory=list)   # unparseable review agents
    plan_slug_drift: str = ""                 # plan adopted by slug drift -> hold
    unresolved_findings: Optional[list[str]] = None   # None = never consulted -> BLOCKS
    fidelity_verdict_2: Optional[str] = None          # re-review verdict word
    fidelity_tree_2: Optional[str] = None             # REVIEWED_TREE read off verdict 2
    current_tree: str = ""                            # git rev-parse HEAD^{tree}
    conflict_resolved: Optional[bool] = None          # None = never consulted -> BLOCKS
    conflict_verdict: Optional[str] = None            # verdict-file line 1; None = ABSENT -> HOLDS
    failed_checks: list[str] = field(default_factory=list)  # checks in gh's fail bucket at arm time
    aggregator_required: bool = False   # master protection requires AGGREGATOR_CONTEXT; False = (15) blocks
    meta_checks_status: str = "CLEARED"               # pre-push meta-check gate; "HELD"/"UNKNOWN" blocks
    gate_backtest_status: str = "NOT-APPLICABLE"      # gate replay verdict; "HELD"/"UNKNOWN"/other blocks
    gate_backtest_reason: str = ""                    # verdict reason, surfaced in the hold line
    merge_danger_state: str = "MISSING"   # runner._arm_merge_danger_state: classify_body re-checked against the diff floor; only "TWO-WAY" arms (fail-closed default)
    removed_guards_holds: Optional[list[str]] = None   # removed_guards.classify_body(body, flagged keys); None = never computed -> BLOCKS
    plan_auto_merge_value: Optional[str] = None   # raw line-1 `auto_merge:` value; None = absent
    owner_approval: str = "unchecked"   # (7) token from resolve_owner_approval
    owner_label: str = "unchecked"   # (8) token from resolve_owner_label; only "owner" lets human-approved count
    plan_hold_triggers: tuple = ()                # line-1 `hold_trigger:` tokens; under auto_merge: false, () keeps condition (7) with the owner, even inside the JSB parity lane
    sql_equivalence_evidence: str = "unchecked"   # sql_equivalence.arm_input_value(); only "ok" lets `sql-equivalent` reach the seat
    trace_pinned_evidence: str = "unchecked"   # trace_pinned.arm_input_value(); only "ok" with hold_trigger exactly trace-pinned lifts (5) and (7)
    parity_lane: str = "unchecked"   # parity_lane.arm_input_value(); only "ok" on a jsb-port-*/jsb-capture-* branch lifts (5) and (7) (ADR-0292)
    fidelity_gate_edit_only: bool = False         # every blocking fidelity finding is [GATE-EDIT]
    second_review_verdict: Optional[str] = None   # "CLEAN"/"REJECT"; None = the seat gave no verdict
    second_review_tree: Optional[str] = None      # tree the seat reviewed; must equal current_tree
    second_review_clears: dict = field(default_factory=dict)  # condition number -> reviewer reason
    second_review_reject_reason: str = ""         # REJECT text, or why the seat never ran; surfaced in the hold line
    fidelity_blocking_findings: tuple = ()        # hold (12) BLOCKING finding texts for the seat
    branch: str = ""                              # git.branch(); "" fails the docs-refresh branch clause (fail-closed)
    retried_stages: list[str] = field(default_factory=list)   # RunResult.retries keys; only decorates a no-verdict hold reason, never clears one
    conformance_fix_note: str = ""   # Phase 5.0-pre fixer summary appended to the condition-(3) hold line; "" = fixer did not run
    reviewer_arming_holds: list[str] = field(default_factory=list)  # fidelity.reviewer_arming_holds(); condition (21), add-only; [] = neutral


def select_fidelity_verdict(v1, v2, tree2, current_tree):
    """Skill parity: verdict 2 is tree-gated, verdict 1 is NOT.

    Verdict 1 is deliberately not tree-gated. Phase 6 commits between 5.5 and 6.5 on the
    ordinary path, so gating it would newly block every PR that arms today. A verdict 2
    whose REVIEWED_TREE is absent or mismatched is stale and falls back to verdict 1.
    """
    if v2 and tree2 and tree2 == current_tree:
        return v2, "verdict-2"
    return v1, "verdict-1"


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


def holding_findings(findings) -> list:
    """Findings that hold condition (2): score >= 80 and a label outside NON_HOLDING_LABELS.

    A missing, empty or unknown label holds as Important (fail-closed).
    """
    return [f for f in findings
            if (f.score or 0) >= 80
            and getattr(f, "label", None) not in labels.NON_HOLDING_LABELS]


def evaluate(inp: ArmInputs) -> ArmDecision:
    cs: list[ConditionResult] = []

    # New paths only, on purpose: a renamed-away spec's old path is no test evidence (backlog#1947).
    clearance = manual_testing_clearance(inp.pr_body, inp.classification.files)
    # Widened for the harness's deterministic tick pass: a section whose every
    # harness-shaped row is ticked clears, alongside the sentinel. Gated on HELD
    # so UNKNOWN (no `## Manual Testing` heading at all) still holds.
    ticked_clear = clearance == "HELD" and all_rows_ticked(inp.pr_body)
    cond1_held = clearance != "CLEARED" and not ticked_clear
    cs.append(ConditionResult(1, "manual-testing-clearance", cond1_held,
                              f"state={clearance}" if cond1_held else ""))

    # Only labels.NON_HOLDING_LABELS (nit, pre-existing) clear. A missing, empty or unknown
    # label such as "blocker" or "Nit" holds as Important (fail-closed), like prf_label.
    high = holding_findings(inp.findings)
    cs.append(ConditionResult(2, "review-finding>=80", bool(high),
                              "; ".join(f"{f.path}:{f.line} score={f.score}" for f in high)))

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
    #                          "false" clears when owner_approval == "match", on a
    #                          trace-pinned lift, or on a parity-lane lift whose plan names
    #                          a non-empty hold_trigger set inside LANE_PLAN_TOKENS
    #   DOCS_REFRESH_TOKEN  -> hold iff any docs-refresh clause fails on the REALIZED PR
    #   anything else       -> hold (unknown value, fail-closed; it armed silently before)
    val = inp.plan_auto_merge_value
    if inp.plan_auto_merge_false or val == "false":
        if inp.owner_approval == "match":
            c7_blocked, c7_reason = False, ""
        elif trace_pinned_lifts(inp) or (parity_lane_lifts(inp) and inp.plan_hold_triggers):
            # An empty token set keeps the owner hold: a held plan whose hold_trigger
            # line is missing or did not parse may hold for a reason written only in prose.
            c7_blocked, c7_reason = False, ""
        elif inp.owner_approval == "unchecked":
            c7_blocked, c7_reason = True, "plan declares auto_merge: false"
        else:
            c7_blocked, c7_reason = True, ("plan declares auto_merge: false; "
                + C7_APPROVAL_REASONS.get(inp.owner_approval, C7_APPROVAL_REASONS["error"]))
    elif val is None or val == "true":
        if parity_lane_fallback_holds(inp):
            c7_blocked, c7_reason = True, f"{PARITY_FALLBACK_REASON}: {parity_fallback_detail(inp)}"
        else:
            c7_blocked, c7_reason = False, ""
    elif val == DOCS_REFRESH_TOKEN:
        sel7, src7 = select_fidelity_verdict(inp.fidelity_verdict, inp.fidelity_verdict_2,
                                             inp.fidelity_tree_2, inp.current_tree)
        holds7 = docs_refresh_holds(inp.branch, inp.ui_paths if inp.ui_paths is not None else inp.classification.files,
                                    inp.merge_danger_state, sel7, rules_diffs=inp.docs_refresh_rules_diffs)
        c7_blocked = bool(holds7)
        c7_reason = (f"auto_merge: {DOCS_REFRESH_TOKEN} failed: " + ", ".join(holds7)
                     + f" (verdict source: {src7})") if holds7 else ""
    else:
        c7_blocked = True
        c7_reason = (f"unknown auto_merge value {val!r}; only true, false or "
                     f"{DOCS_REFRESH_TOKEN} are recognized")
    cs.append(ConditionResult(7, "plan-auto-merge-hold", c7_blocked, c7_reason))

    ui_labels = [l for l in inp.pr_labels
                 if l != "human-approved" or inp.owner_label == "owner"]
    u_hold = ui_hold(_ui_paths(inp), ui_labels)
    cs.append(ConditionResult(8, "ui-review-floor", bool(u_hold), u_hold))

    det_holds = deterministic_safety_holds(inp.classification, inp.pr_title,
                                           merge_danger_state=inp.merge_danger_state)
    all_holds = det_holds + list(inp.llm_safety_holds)
    if inp.degraded_agents:
        all_holds = all_holds + ["review unavailable: " + ", ".join(inp.degraded_agents)]
    cs.append(ConditionResult(9, "pr-time-safety-verdict", bool(all_holds), "; ".join(all_holds)))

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
    # position: (11) now lives directly above and (12) is plan-intent fidelity. Do not
    # renumber this to 11 or 12.
    cs.append(ConditionResult(13, "plan-slug-drift", bool(inp.plan_slug_drift),
                              f"plan '{inp.plan_slug_drift}' adopted by slug drift — "
                              "confirm it is this branch's plan"
                              if inp.plan_slug_drift else ""))

    # Condition (12) — NOT (11). The number tracks the skill's condition number, not
    # this list's position: the skill's condition (11) (unresolved review-thread
    # findings) reads the GitHub review-thread API and is not ported here. The
    # harness's condition (13) above is a different condition — master's
    # plan-slug-drift hold (PR #2164) — and does not correspond to the skill's
    # (11). Do not renumber this to 11.
    # Fail-closed and additive: this can only add a hold. `None` means Phase 5.5 never
    # ran, which is indeterminate, not clean.
    selected, source = select_fidelity_verdict(inp.fidelity_verdict, inp.fidelity_verdict_2,
                                               inp.fidelity_tree_2, inp.current_tree)
    fid = (selected or "").strip()
    fid_ok = fid in ("READY", "READY WITH NOTES")
    cs.append(ConditionResult(12, "plan-fidelity-verdict", not fid_ok,
                              f"fidelity verdict={selected!r} (source: {source}); "
                              "need READY or READY WITH NOTES"
                              if not fid_ok else ""))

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

    # Condition (20): removed guards. Every flagged removal needs a substantive body Reason.
    rg = inp.removed_guards_holds
    rg_blocked = rg is None or len(rg) > 0
    rg_reason = "state=UNCOMPUTED" if rg is None else "; ".join(rg)
    cs.append(ConditionResult(20, "removed-guards", rg_blocked, rg_reason if rg_blocked else ""))

    # Condition (21): reviewer arming hold. The Phase 5.5 reviewer's typed block may ADD a
    # hold for planned files or merge danger. It never clears (3) or (18). [] = neutral.
    rv = inp.reviewer_arming_holds
    cs.append(ConditionResult(21, "reviewer-arming-hold", bool(rv), "; ".join(rv) if rv else ""))

    # Post-pass: the only code here that releases a hold. Fail-closed on every path.
    cands = second_review_candidates(inp, cs)
    cleared = _apply_second_review(inp, cs, cands)
    return ArmDecision(armed=not any(c.blocked for c in cs), conditions=cs,
                       second_review_candidates=cands, second_review_cleared=cleared)
