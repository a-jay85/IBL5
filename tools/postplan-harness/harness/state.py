"""Typed state, intermediate representations, and terminal states for the compiled post-plan harness."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from .manual_rows import ManualRow


class Phase5Status(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    SKIPPED = "skipped"


class TerminalState(str, Enum):
    SHIPPED_ARMED = "shipped-armed"          # PR open/updated, auto-merge armed
    SHIPPED_HELD = "shipped-held"            # PR open, auto-merge deliberately NOT armed
    DEGRADED = "degraded"                    # PR open+held; >=1 review agent unparseable
    NOTHING_TO_SHIP = "nothing-to-ship"      # clean tree, empty diff vs master
    ALREADY_SHIPPED = "already-shipped"      # branch PR already MERGED: diff vs master went empty, or it merged at the lease
    HOLD_REPEAT_DECLINED = "hold-repeat-declined"  # condition-3 MISSING set equals the prior hold's; stopped before any LLM call
    REBASED_HELD = "rebased-held"            # rebase-only (prior hold human-only {3,7,8}, plus 12 or 18 with their owner-only
                                             # kind, fingerprint unchanged) or red-CI rescue (prior hold owner-only or human-only,
                                             # fingerprint unchanged); merged master, pushed, no review, never armed
    FAILED = "failed"                        # typed failure aborted the run


OUTPUT_KEEP = 4000   # HarnessError.output keeps this many trailing characters
SUBPROCESS_TIMEOUT = "subprocess-timeout"   # HarnessError.kind for a bounded subprocess that hung
PRECOMMIT_HANG = "precommit-hang"   # HarnessError.kind: git commit's pre-commit hook outlived COMMIT_HOOK_TIMEOUT
MUTATION_JOURNAL_PENDING = "mutation-journal-pending"  # exec-mutation journal holds an unreverted edit (ADR-0199)


class HarnessError(Exception):
    """Typed failure. `kind` is a stable machine-readable failure class."""

    OUTPUT_KEEP = OUTPUT_KEEP

    def __init__(self, kind: str, detail: str, *, cmd: str = "", output: str = ""):
        self.kind = kind
        self.detail = detail
        self.cmd = cmd or ""
        self.output = (output or "")[-OUTPUT_KEEP:]
        # Uncut and unmasked: a reader that publishes masks this first, then cuts.
        self.full_output = output or ""
        super().__init__(f"{kind}: {detail}")


@dataclass
class Classification:
    """Phase 3 output — faithful port of the retired post-plan skill Phase 3 text (ported 2026-10-19) flags."""
    files: list[str] = field(default_factory=list)
    count_total: int = 0
    count_php: int = 0
    count_css: int = 0
    count_md: int = 0
    count_migration: int = 0
    count_test: int = 0
    count_e2e_specs: int = 0
    count_lock: int = 0
    count_snapshot: int = 0
    count_non_code: int = 0
    count_go: int = 0
    count_ibl5: int = 0
    go_touched_count: int = 0
    has_php: bool = False
    has_css: bool = False
    has_migration: bool = False
    has_test: bool = False
    has_e2e_specs: bool = False
    has_go: bool = False
    go_touched: bool = False
    engine_only: bool = False
    golden_changed: bool = False
    jsb_capture_changed: bool = False
    docs_only: bool = False
    css_only: bool = False
    migration_only: bool = False
    test_only: bool = False
    non_code_only: bool = False
    has_modified: bool = False
    has_comments_in_diff: bool = False
    has_shell: bool = False
    has_workflow: bool = False
    has_skill_prose: bool = False
    has_gm_visible: bool = False     # any changed path a league GM could see (classify._NON_RUNTIME denylist miss)
    count_shell: int = 0
    count_workflow: int = 0
    lines_php_changed: int = 0
    lines_shell_changed: int = 0
    e2e_spec_modules: list[str] = field(default_factory=list)
    has_e2e_prod_overlap: bool = False
    filtered_diff: str = ""          # migrations/lockfiles/snapshots stripped
    migration_diff: str = ""         # .sql migration sections only (condition 9); never written to result.json
    retro_registry_row: str = ""     # added `## Class registry` row (Phase 9 routing), if any

    def summary(self) -> str:
        return (
            f"total={self.count_total} php={self.count_php} css={self.count_css} md={self.count_md} "
            f"migration={self.count_migration} test={self.count_test} lock={self.count_lock} snapshot={self.count_snapshot}\n"
            f"DOCS_ONLY={self.docs_only} CSS_ONLY={self.css_only} MIGRATION_ONLY={self.migration_only} "
            f"TEST_ONLY={self.test_only} NON_CODE_ONLY={self.non_code_only}\n"
            f"HAS_PHP={self.has_php} HAS_CSS={self.has_css} HAS_MODIFIED={self.has_modified} "
            f"HAS_COMMENTS_IN_DIFF={self.has_comments_in_diff} LINES_PHP_CHANGED={self.lines_php_changed}\n"
            f"HAS_E2E_SPECS={self.has_e2e_specs} HAS_E2E_PROD_OVERLAP={self.has_e2e_prod_overlap}\n"
            f"HAS_GO={self.has_go} GO_TOUCHED={self.go_touched} ENGINE_ONLY={self.engine_only} "
            f"GOLDEN_CHANGED={self.golden_changed} COUNT_GO={self.count_go}\n"
            f"HAS_SHELL={self.has_shell} HAS_WORKFLOW={self.has_workflow} "
            f"HAS_SKILL_PROSE={self.has_skill_prose} COUNT_SHELL={self.count_shell} "
            f"COUNT_WORKFLOW={self.count_workflow} LINES_SHELL_CHANGED={self.lines_shell_changed}\n"
            f"HAS_GM_VISIBLE={self.has_gm_visible}"
        )


@dataclass
class PhaseInfo:
    """One `## Phase N:` / `## Step N:` section of a plan, as parsed by planfile.parse_phases.

    `evidence_paths` = backticked path tokens found in the phase heading and its own body.
    `bookkeeping` is True when the heading carries `[phases: S]` / `[phases: S/S]` (all-S tier
    marker), which exempts the phase from the omission check.
    `no_diff_reason` holds the reason of an honoured `**No diff:**` body marker, which also exempts
    the phase. `no_diff_rejected` is True when such a marker was seen with a reason under the floor.
    `heading_words` holds every whitespace token of the heading after the `Phase N:` prefix, with
    backticks and edge punctuation stripped, no `/`; conformance uses them for the heading-named-file
    clearance.
    `files_line_paths` holds the paths from the phase's `**Files:**` line(s); when conformance finds a
    repo-path candidate among them it checks only those.
    """
    number: int = 0
    heading: str = ""                                          # heading text after `## `, marker included
    evidence_paths: list[str] = field(default_factory=list)   # repo-relative-looking tokens, deduped, first-seen order
    bookkeeping: bool = False
    no_diff_reason: str = ""      # honoured `**No diff:** <reason>` body marker (reason >= 15 chars); "" = none
    no_diff_rejected: bool = False  # a `**No diff:**` line was seen but its reason was under the floor
    heading_words: list[str] = field(default_factory=list)  # bare heading tokens (backticks and edge punctuation stripped); conformance decides which name a file
    files_line_paths: list[str] = field(default_factory=list)  # leading paths of the phase's `**Files:**` line(s); [] = none, conformance keeps the mention scan


@dataclass
class PlanInfo:
    """Phase 1 output — located plan + parsed signals."""
    found: bool = False
    path: str = ""
    auto_merge_false: bool = False       # line-1 frontmatter `auto_merge: false`
    auto_merge_value: Optional[str] = None  # raw line-1 `auto_merge:` value; None = absent
    hold_triggers: tuple = ()               # line-1 `hold_trigger:` tokens; () = none recorded
    golden_change: str = ""                 # line-1 `golden_change:` reason for the PR body line
    legacy_golden_token: str = ""           # golden token an older plan named in its frontmatter
    has_matrix: bool = False
    has_security: bool = False
    has_reuse: bool = False
    planned_test_paths: list[str] = field(default_factory=list)
    no_change_test_paths: list[str] = field(default_factory=list)  # planned tokens every VR row marked `(no-change)`; conformance skips these
    run_only_test_paths: list[str] = field(default_factory=list)  # planned tokens every row marked `(run-only)`; conformance skips MISSING for these when the file is tracked
    reference_only_test_paths: dict[str, str] = field(default_factory=dict)  # planned token -> reason the plan declares it reference-only (planfile.parse_reference_only_test_paths); conformance skips MISSING when the file is tracked
    reference_only_refusals: dict[str, str] = field(default_factory=dict)  # planned token -> why a reference-only signal was vetoed; conformance records a REFERENCE-ONLY-REFUSED: note and keeps MISSING
    critical_files: list[tuple] = field(default_factory=list)  # (path, annotation, exempt)
    required_test_methods: list[str] = field(default_factory=list)
    backlog_issues: list[tuple] = field(default_factory=list)  # (kind, number); kind in {"closes", "refs"}
    deferral_hits: list[tuple] = field(default_factory=list)  # (text, line_no, key) from ## Out of Scope; see outofscope.py
    truly_manual_rows: list[ManualRow] = field(default_factory=list)
    # Truly-manual rows tagged post-merge:; rendered under ## After merge, never under ## Manual Testing
    post_merge_rows: list[ManualRow] = field(default_factory=list)
    # Verification Matrix rows whose Test type is PHPUnit / API-test / E2E /
    # Visual-regression / CLI-executable (planfile.count_executable_matrix_rows).
    # None = not parsed: plan-blind run, no matrix, or a PlanInfo(...) literal in a test.
    # Only an explicit 0 lets the runner write MANUAL_TESTING_SENTINEL_STATIC, so every
    # pre-existing literal keeps the covered-by sentinel.
    executable_row_count: Optional[int] = None
    security_section: str = ""
    reuse_section: str = ""
    hold_justification: str = ""
    outcome_line: Optional[str] = None   # `**Outcome:** ` text under `## Outcome` (ADR-0336)
    proof_line: Optional[str] = None     # `**Proof:** ` text under `## Outcome` (ADR-0351)
    no_adr_markers: list[str] = field(default_factory=list)  # raw `<!-- no-adr: ... -->` comments, in plan order
    close_calls: list[tuple[str, str, str]] = field(default_factory=list)  # exact-shape close-call lines (choice, other, reason), plan order
    variant_selection: Optional[str] = None            # "highest" when multi-variant selection ran
    rejected: list[str] = field(default_factory=list)  # basenames of non-selected candidates
    stop_condition: str = ""                                  # "" = absent
    evidence: list[str] = field(default_factory=list)         # [] = absent
    contract_error: str = ""                                  # "" = well-formed or absent
    slug_drift: str = ""   # basename adopted by prefix-drift resolution (branch slug != filename stem)
    # How the plan file was CHOSEN — the audit counterpart to `slug_drift`, which records only
    # what drift adopted. "" means one of three things (`found` disambiguates the last): the exact
    # `{slug}.md` derivation hit, a replay `content_override` supplied the body with no file
    # involved, or no plan was located at all. Non-empty values:
    #   "variant"           highest-numbered `{slug}-N.md` selection ran (see `variant_selection`)
    #   "drift"             adopted by `_resolve_drift`; also sets `slug_drift`, which HOLDS
    #                       auto-merge via condition (13)
    #   "override"          `--plan` named a file whose stem IS the branch slug
    #   "override-mismatch" `--plan` named a file whose stem is NOT the branch slug
    # `--plan` skips `_resolve_drift` entirely, so `slug_drift` stays "" and condition (13) reads
    # `blocked: false`. That is by design — naming the plan removes the guess the hold exists to
    # cover — but without this field an override run is byte-identical in audit.log and result.json
    # to a run where branch and filename simply agreed. "override-mismatch" reports exactly the
    # basename-vs-`{slug}.md` string comparison: slug derivation could not have reached this file
    # by exact name. It does NOT assert that a condition-(13) hold would otherwise have fired —
    # the derivation might equally have found nothing and run plan-blind.
    plan_source: str = ""
    # Phase 5.0 phase-omission inputs (planfile.parse_phases / parse_deferred_phase_numbers).
    # Both default empty, so a plan-blind run, a replay fixture, and every pre-existing
    # PlanInfo(...) literal in tests stay valid and produce zero MISSING-PHASE items.
    phases: list[PhaseInfo] = field(default_factory=list)
    deferred_phase_numbers: list[int] = field(default_factory=list)   # numbers named in `## Out of Scope`


@dataclass
class Finding:
    source: str          # "code-review" | "security-audit"
    agent: str           # A/B/C/D/security
    path: str
    line: int
    body: str
    score: Optional[int] = None
    severity_hint: str = "important"        # reviewer hint: "important" | "nit"; anything else => "important"
    preexisting_hint: bool = False          # reviewer says the defect predates the PR
    bug_class: str = ""                     # reviewer-named class, kebab-case
    other_instances: list = field(default_factory=list)   # ["path:line", ...]
    scorer_preexisting: bool = False        # scorer independently says pre-existing
    label: Optional[str] = None             # "important" | "nit" | "pre-existing"; set only by labels.classify


@dataclass
class ConditionResult:
    number: int
    name: str
    blocked: bool
    reason: str = ""
    warning: str = ""    # non-blocking surfaced warning (e.g. interactive golden)


@dataclass
class ArmDecision:
    armed: bool
    conditions: list[ConditionResult] = field(default_factory=list)

    @property
    def holds(self) -> list[ConditionResult]:
        return [c for c in self.conditions if c.blocked]


@dataclass
class LlmCallRecord:
    """Usage provenance for one bounded LLM call (provider-reported by claude CLI)."""
    purpose: str
    model: str
    input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    output_tokens: int = 0
    duration_ms: int = 0
    cost_usd: float = 0.0
    retries: int = 0
    ok: bool = True

    @property
    def gross_tokens(self) -> int:
        return (self.input_tokens + self.cache_creation_input_tokens
                + self.cache_read_input_tokens + self.output_tokens)

    @property
    def non_cached_tokens(self) -> int:
        # max(input - cache_read, 0) + output; claude CLI reports uncached input in
        # input_tokens and cache writes separately -> non-cached = in + cache_create + out
        return self.input_tokens + self.cache_creation_input_tokens + self.output_tokens


@dataclass
class UsageLedger:
    calls: list[LlmCallRecord] = field(default_factory=list)
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None

    def __post_init__(self):
        self._lock = threading.Lock()

    def add(self, rec: LlmCallRecord) -> None:
        with self._lock:
            self.calls.append(rec)

    def totals(self) -> dict:
        return {
            "llm_invocations": len(self.calls),
            "gross_tokens": sum(c.gross_tokens for c in self.calls),
            "non_cached_tokens": sum(c.non_cached_tokens for c in self.calls),
            "output_tokens": sum(c.output_tokens for c in self.calls),
            "cost_usd": round(sum(c.cost_usd for c in self.calls), 4),
            "retries": sum(c.retries for c in self.calls),
            "wall_seconds": round((self.finished_at or time.time()) - self.started_at, 1),
        }


@dataclass
class RunResult:
    terminal: TerminalState
    slug: str = ""
    pr_number: Optional[int] = None
    meta_checks_ok: bool = True
    meta_check_failures: list[dict] = field(default_factory=list)  # [{"name", "output"}] from the pre-push run
    classification: Optional[Classification] = None
    plan: Optional[PlanInfo] = None
    phase5: Optional[str] = None
    unresolved_conformance: list[str] = field(default_factory=list)
    arm: Optional[ArmDecision] = None
    ci_outcome: str = ""
    ci_head: Optional[str] = None  # commit ci_outcome is for: the remediation sha when Phase 5.5 made one
    final_pr_state: str = ""
    error: Optional[str] = None
    error_kind: Optional[str] = None   # stable HarnessError.kind of a FAILED run ("rebase-conflict", "local-gate", "git", "push-disabled", "push-retry-cap", "lostwork-unproved")
    error_cmd: Optional[str] = None            # command that failed (HarnessError.cmd); omitted from result.json when unset
    error_output_tail: Optional[str] = None    # last 4000 chars of that command's output (HarnessError.output)
    block_cause: Optional[str] = None          # RebaseBlockCause.render() of a rebase-conflict block; omitted from result.json when unset
    stacked_child_restart: Optional[str] = None   # adopted stacked child PRs that restarted this run
    backlog_closes: Optional[str] = None   # "backlog#N, backlog#M" or "none" GitHub will close on merge; None = not checked; omitted from result.json when unset
    conflict_rung: Optional[str] = None        # first-pass | regen | opus-retry | session | sonnet-fix | exhausted; omitted when no conflict
    conflict_fix_summary: Optional[str] = None   # "sonnet-fix: ..." trail entry when the rung ran and the ladder still failed
    sticky_comment_id: Optional[str] = None  # numeric id read back after the upsert; None = unconfirmed
    sticky_error: Optional[str] = None       # "sticky-post-failed" when the read-back found no comment
    retry_cap: Optional[str] = None  # reserved fail-closed seam: no production writer since the BEHIND cap stopped disarming (2026-10-04); any value still forces SHIPPED_HELD in _compute_terminal
    adr_drafted: bool = False               # Phase 2 commit gate (or the 5.5 push backstop): harness drafted a missing ADR
    adr_path: Optional[str] = None          # repo-relative path of the drafted ADR; set even when the re-push was denied
    adr_draft_model: Optional[str] = None   # MODEL_MAP id the drafter ran on
    gate_fix: dict = field(default_factory=dict)  # local-gate fixer record (harness/gatefix.py); omitted from result.json when empty
    conformance_fix: dict = field(default_factory=dict)  # Phase 5.0-pre fixer record (harness/conformance_fix.py); omitted from result.json when empty
    slim_review: dict = field(default_factory=dict)  # slim reviewer record (harness/slim_review.py); omitted from result.json when empty
    thread_ingestion: dict = field(default_factory=dict)  # Phase 4.5 tallies, see harness/thread_ingestion.py
    degraded_agents: list[str] = field(default_factory=list)  # purposes whose reply was unparseable
    ledger: Optional[UsageLedger] = None
    scored_findings: list[dict] = field(default_factory=list)
    manual_demotions: list[dict] = field(default_factory=list)
    manual_testing: dict = field(default_factory=dict)  # Phase 6.7 record; popped when empty
    run_id: str = ""                          # basename(out_dir); popped when empty
    reused_from: dict = field(default_factory=dict)  # arm -> producing run id; popped when empty
    retries: dict[str, int] = field(default_factory=dict)  # stage -> extra attempts this run ("conflict-review", "merge-danger"); popped when empty
    review_delta: list[str] = field(default_factory=list)  # interdiff-reviewed paths; popped when empty
    prefire_carry: str = ""  # pre-fire review run id the Phase 4 review carried; popped when empty
    rearm: dict | None = None  # RunResult.rearm: Phase 7 re-arm outcome after the fix loop; None = never ran
    hold_repeat: dict | None = None  # Phase 6.5 advisory record (action, key, repeat_count, reasons, dm); arming never reads it
    review_owed: dict | None = None  # review-owed decision (fidelity.fire_review_owed); omitted from result.json when unset
    rebase_only: dict | None = None  # rebase-only mode record (eligible, hold, pre/post patch-id, pushed, noop, record_refreshed); omitted from result.json when unset
    red_ci_rescue: dict | None = None  # red-CI rescue record (outcome, ci_fix_ran, ci_fix_commits, ci_fix_local_commits, final_ci_exit, attempt_marked); omitted from result.json when unset
    jsb_proof: object | None = None  # jsb_proof.check StageResult; None = the check did not run; omitted from result.json when unset
    thread_rescue: dict | None = None  # thread-rescue record (outcome, held_for_owner, fixed, pushed_head); omitted from result.json when unset
    fired_by: str = "unknown"  # POSTPLAN_FIRED_BY caller label (attribution only; never read by a decision)
    pause_edit_sid: Optional[str] = None  # S of a recorded interrupted edit (ADR-0143 addendum 2026-10-10); omitted from result.json when unset
    audit: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        d = asdict(self)
        for key in ("error_cmd", "error_output_tail", "block_cause", "gate_fix", "conformance_fix", "slim_review",
                    "pause_edit_sid", "conflict_rung", "conflict_fix_summary", "rearm", "rebase_only", "review_owed", "red_ci_rescue", "thread_rescue", "jsb_proof", "backlog_closes"):   # unset → result.json byte-identical
            if not d.get(key):
                d.pop(key, None)
        if self.classification:
            d["classification"].pop("filtered_diff", None)  # keep result.json small
            d["classification"].pop("migration_diff", None)  # keep result.json small
        if d.get("plan"):                       # unambiguous slug → keep result.json byte-identical
            if not d["plan"].get("variant_selection"):
                d["plan"].pop("variant_selection", None)
            if not d["plan"].get("rejected"):
                d["plan"].pop("rejected", None)
            if not d["plan"].get("required_test_methods"):
                d["plan"].pop("required_test_methods", None)
            if not d["plan"].get("backlog_issues"):
                d["plan"].pop("backlog_issues", None)
            if not d["plan"].get("deferral_hits"):
                d["plan"].pop("deferral_hits", None)
            if not d["plan"].get("no_adr_markers"):
                d["plan"].pop("no_adr_markers", None)
            if not d["plan"].get("slug_drift"):
                d["plan"].pop("slug_drift", None)
            if not d["plan"].get("plan_source"):
                d["plan"].pop("plan_source", None)
        if not self.manual_testing:
            d.pop("manual_testing", None)   # keep existing replay goldens byte-identical
        for key in ("run_id", "reused_from", "review_delta", "prefire_carry", "retries"):   # review cache; unset → byte-identical
            if not d.get(key):
                d.pop(key, None)
        return json.dumps(d, indent=1, default=str)
