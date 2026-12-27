# postplan-harness: compiled `/post-plan`

A specialized, deterministic harness for the IBL5 `/post-plan` ship pipeline,
the most frequently repeated workflow in this machine's Claude Code history
(323 full runs in 30 days, ~9M gross tokens and ~108 model turns per run).
Historically, a general-purpose agent re-read the 11-phase skill and re-decided
every mechanical step turn-by-turn. This harness **compiles** the stable
procedure into code and keeps the LLM only where judgment is irreducible.

Status: INSTALLED (2026-07-16, explicit approval). `./run isolated
<worktree> --live` is the live mode: it pushes to origin, executes the seven
allowlisted `gh` mutations (each still audited to `out/actions.jsonl` with
`executed: true`), and watches CI. `bin/post-plan-now` in IBL5 invokes it,
and a harness crash posts the failure comment, sends the crash DM and stops (ADR-0284).
Without `--live`, every would-be side effect remains a typed intent record.

## What is code vs. what is still a model

| Owned by code (deterministic) | Retained LLM calls (bounded, typed, validated) |
|---|---|
| Phase sequencing + terminal states | `pr-copy`: commit/PR title + summary (sonnet). States no exact count its packet does not show; the diff is cut at `PR_COPY_DIFF_CAP` characters and the prompt says so when it is. Skipped when the PR is open and the tree is clean |
| Phase 2 pre-push meta-check gate (rebase → gate → push) | `prose-fix`: rewrites the flagged lines when `check-prose-since` is the only failing check (sonnet, then opus; at most 2 tool-enabled calls with Read/Grep/Glob/Edit). A diff check enforces the line scope, and a re-run of the real gate decides success. Doc-staleness remediation stays mechanical |
| Phase 3 diff classification (all flags) | `review-agent-a/b/d`: code review judgment (sonnet) |
| Phase 5 verify aggregation | `security-audit` (sonnet) for security judgment |
| Phase 5.0 plan→test/file conformance | `score-findings`: rubric confidence scoring (haiku) |
| All fifteen arming conditions that `evaluate` in armable.py emits (numbered 1-22; 2, 7, 9, 12, 20, 21 and 22 are retired; 7 is never reused): 1 manual-testing clearance, 3 unresolved MISSING items, 4 Phase 5 verify, 5 golden-snapshot headless, 6 depends-on merge order, 8 ui-review-floor, 10 pipeline-authored floor, 11 unresolved review threads, 13 plan-slug drift, 14 conflict auto-resolved, 15 red CI check, 16 meta-checks, 17 gate backtest, 18 merge danger, 19 executable mutations. The harness is the only arming authority; no other engine exists (ADR-0284). | none |
| CI-watch interpretation | `manual-classify`: plan-blind manual-step triage (haiku) |
| Side-effect gating + audit log | (code only, no LLM call) |

Phase 2 merges the branch's base, runs the local meta-check gate, then pushes to origin. The base is origin/master unless the branch is stacked. A stacked branch merges origin/<parent>, resolved by branch_base_merge_target in bin/lib/branch-base.sh (iblBase config, then gh baseRefName). A branch that records an iblBase no layer resolves stops with base-resolve and exit 3, and never falls back to master. When the lookup could not reach GitHub (ls-remote exit 128 or a timeout, or a gh network error), the helper returns 2 and the run stops with remote-unreachable and exit 76, which automouse treats as environmental. On a conflict against a parent, the --onto squash-trap fallback is skipped because it targets origin/master. A stacked branch with no recorded parent tip stops at base-resolve unless branch_base_heal_merged_parent shows the parent PR merged into master and no parent commit remains in the branch. It then sets iblBase to master, logs one line, and replays from the merge-base.

Before the Phase 2 commit a mechanical body pass (`harness/body_numbers.py`) corrects file, line, migration and ADR numbers in the PR body and annotates test-count mismatches. No model reads the body in Phase 2. The slim review seat reads the body against the diff. A missing or malformed Merge danger line degrades the run as `merge-danger` and holds arming. Phase 2 saves the line it wrote in `out/state/<slug>.merge-danger-line.json` (`harness/savedline.py`). A later phase whose round-start line equals that saved line re-judges the newest LLM line with the Phase 2 raise bar and may lower the Door to the mechanical floor. Any other later phase is raise-only. A mismatch writes a tombstone, which keeps that PR raise-only for good.


Phase 5.0 resolves each plan path by exact-or-suffix match, then by unique basename (a directory the diff moved under one extra component still resolves; two same-named candidates stay `MISSING`). Before Phase 5 verify, `conformance_fix.py` gets one bounded round to write the plan-promised tests and files a pre-verify pass reports missing; whatever it leaves unresolved holds arming through condition (3).

Every retained call: single turn, no tools, byte-capped input packet, JSON
output validated by `harness/schemas.py`, one bounded retry, usage recorded.
Invalid output is a typed failure. The harness never accepts it silently.

Two arming inputs get one stage-level retry when they miss. A real verdict is never retried. The read-only
`conflict-review` call is asked again once when its reply carries no verdict token or the
call failed for a non-terminal reason (a usage limit or expired login is never re-asked); a
second miss writes `CONFLICT-REVIEW=ABSENT` and condition (14) holds with `after 1 retry`.
Phase 6.5 re-applies this run's Phase 2 `**Merge danger:**` line once when the live body has
lost it; a clean-tree rerun wrote no line and never refills, and `ONE-WAY` or `MALFORMED` is a
verdict, so condition (18) holds with `state=MISSING after 1 retry` only after a refill that did
not land. `result.json` carries `retries` (`{"conflict-review": 1, "merge-danger": 1}` at most)
only when a retry ran. No per-run call cap exists to raise: the budget grows by at most one
`conflict-review` call per run.
Arming-path and gate-removed changes carry ` · Self-governing: yes` with a two-way Door, and
condition (18) holds them as `SELF-GOVERNING`. An arming-path change limited to Python files
under `harness/` drops the segment when the arming replay (ADR-0246) shows no loosened decision
over `harness/arming_replay_corpus.json`. Any replay failure keeps the segment, and the Why
records the record counts. The arm step re-checks a two-way body against the
diff floor, so a stripped segment or a hand-lowered Door still holds.

**Second-reviewer clear (removed).** No seat clears a condition any more. ADR-0231 added the blind second reviewer, and ADR-0328 replaced it with the slim review seat (`harness/slim_review.py`).

## Layout

```
runner.py                 phase sequencer (CLI)
run                       entry wrapper: replay | demo | isolated | test
harness/
  classify.py             Phase 3 port (flags, filtered diff, module extraction)
  planfile.py             plan location + frontmatter/matrix/Critical-Files parsing
  prosefix.py             Phase 2 bounded prose-fix pass for a sole check-prose-since failure (hit parser, diff scope check, sonnet→opus attempts)
  gatefix.py              local-gate auto-fixer: snapshot, gate-path guard, revert, one headless Opus attempt
  conformance.py          Phase 5.0 MISSING/MISSING-FILE/MISSING-METHOD/MISSING-PHASE detection (resolver: a trailing `:NNN`, `:NNN-MMM` or `:41,47` line suffix is dropped first; a glob token resolves by fnmatch against the changed paths; an exact path wins outright, then unique suffix, then unique basename; phase omission = any-hit resolver over the phase's **Files:** paths when it has a Files line, else over every cited path). MISSING-METHOD scans the diff hunks and, when the runner passes `read_file=git.read_worktree_file`, falls back to the PR working tree for files in the changed set only, so a method declared untouched elsewhere still holds. A plan token written with the literal `NNNN` placeholder (the form the architect contract prescribes) resolves like a renumbered ADR, a migration token written with the literal `NNN` placeholder (`ibl5/migrations/NNN_<slug>.sql`) resolves like a renumbered migration when exactly one changed migration carries the same suffix, and a full repo-relative directory token (`ibl5/classes/TradeSuggestions/`) resolves when any changed path sits under it while a short or bare directory token keeps the unique-basename rule, and the check reads `conformance_files()`, which adds a rename's old path to `changed_files()` so a renamed Critical File is not reported missing. A phase citation written with a leading / is kept only on an exact, path-suffix, or directory-prefix match, so /post-plan and /proc/self/fd/1 drop with a NON-REPO-CITATION: note while /ibl5/modules.php stays. A ~/ citation always drops. A phase that would hold is cleared with a HEADING-NAMED-PHASE: note when a bare word in its heading names a tracked file whose basename is unique in git ls-files and that file is in the diff (Dockerfile, workflow-continuity.md, never README.md). A phase that cites a contract number placeholder (`ibl5/migrations/NNN_<slug>.sql`, `ibl5/docs/decisions/NNNN-<slug>.md`) is cleared with a PLACEHOLDER-MATCHED-PHASE: note when a changed file in that directory carries the same suffix under any number. A hyphenated Required Test Methods bullet is one whole label checked by literal presence in the diff or a changed file. A Label: bullet followed only by a comma-separated list of backticked names requires each name. bench/replay_phase_omission.py replays these checks over out/live-* runs: compare classes 3 and 4 file the new notes, and `--methods RUN[,RUN...]|all` replays MISSING-METHOD with the diff from `gh pr diff <pr_number>`, cached under out/.pr-diffs/ bench/replay_missing_file.py replays condition (3) MISSING / MISSING-FILE over the same runs with two harness roots (`--before-root`, `--after-root`) and reports cleared, kept and regression items.
  conformance_fix.py      Phase 5.0-pre bounded fixer for MISSING-METHOD / test-path MISSING / MISSING-FILE / UNREALISED-ASSERTION; never MISSING-PHASE; post-checks revert anything outside plan-cited paths; result.json key conformance_fix; POSTPLAN_CONFORMANCE_FIX=0 disables
  scope_conformance.py    shells out to bin/lib/plan-scope-conformance and drops a new ADR plus its decisions README edit as expected; classify.render_scope_notes renders the PR-body `## Unplanned changes` block riskiest first with +added/-deleted counts, folds edits of 4 lines or fewer, collapses the list when more than half the changed paths (and at least 5) are unplanned, and inlines each path's reason from the pr-copy `## Unplanned change reasons` section; holds on none
  armable.py              fifteen arming conditions (numbered 1-22, see the table above)
  reviewer_eval.py        reviewer eval: corpus validate, run, score line, surface hash, mine, compare, check-claim
  ciwatch.py              Phase 7 outcome interpretation
  llm_calls.py            prompt builders for the non-review retained calls
  schemas.py              typed validation for every LLM output
  state.py                Classification / ArmDecision / RunResult / UsageLedger
  adapters/
    llm.py                claude -p adapter (single-turn, --tools "", usage-recording)
    ghad.py               RecordingGh — mutations become out/actions.jsonl intents
    gitad.py              LiveGit (push disabled by default) / ReplayGit (fixtures)
    verify.py             LiveVerify (phpstan/go; phpunit and shellcheck report ci because CI runs them) / ReplayVerify (recorded outputs)
tests/                    27 tests (pure logic + live-git tempdir + full replay runs)
fixtures/scenarios/<slug>/fixture.json   point-in-time inputs from 8 historical runs
fixtures/reviewer-eval/corpus.json       confirmed bug cases + clean cases kept for harness/reviewer_eval.py (its CLI wrapper and CI steps were removed)
bench/benchmark.py        Method-A replay benchmark + parity gates
report/report.html        self-contained benchmark report
out/                      per-run result.json, audit.log, actions.jsonl
```

## Run it

```bash
./run test                          # whole offline suite (no LLM calls); CI runs it, so agents run single files
                                    # instead (.claude/rules/postplan-harness-tests.md)
./run demo                          # offline demo: bundled fixture + canned LLM, $0
./run replay fixtures/scenarios/request-event-logging/fixture.json
                                    # historical replay with LIVE bounded LLM calls (~$0.10-0.25)
./run isolated <worktree-path>      # live git + live verify on a real worktree;
                                    # gh mutations record-only; push disabled
./run isolated <worktree-path> --live
                                    # INSTALLED mode: push origin, execute
                                    # allowlisted gh mutations, watch CI
python3 bench/benchmark.py all      # full benchmark (see report/report.html)
```

`replay` is the **benchmark/development** command (point-in-time historical
inputs). `isolated` is the closest thing to normal use: point it at a real
worktree and it classifies, reviews, verifies, decides arming, and writes the
intent log, without touching GitHub.

## Safety model

- **No mutation escape hatch.** `RecordingGh` has no code path that executes a
  mutating `gh` command; `LiveGit.push()` raises `push-disabled` unless an
  explicit remote is injected. `LiveGh` (live mode) can only reach the seven
  fixed mutation commands its methods construct, and audits each execution.
- **Fail-closed arming.** Indeterminate inputs (UNKNOWN dep state, missing
  clearance section, degraded fixtures) block arming.
- **Human gates preserved.** UI-review floor, golden-file
  and manual-testing holds all land in `SHIPPED_HELD`. Those are exactly the PRs a
  human had to merge before.
- **Plan `golden_change:`.** Arming reads no merge verdict from a plan. The optional line-1 `golden_change: <reason>` key states why a golden snapshot or JSB capture changes, and the PR body's `Golden-change:` line quotes it. A value under 10 characters, or a bare YAML block marker such as `>`, would fail the Meta checks guard, so the harness skips it and tries trace evidence, then the parity lane, then a legacy token.
- **Legacy golden tokens.** A legacy reader maps the golden tokens an older plan named in its frontmatter (`golden-snapshot`, `golden-new`, `trace-pinned`) onto the PR body's `Golden-change:` line only. They arm or hold nothing.
- **Degraded-review handling.** When a review agent's reply cannot be parsed, the harness records `degraded`, holds the PR, notes the failed agents on the PR body, and exits 0. The PR is open and held for manual merge.
- **ADR auto-draft is one-shot and gated.** The arm fires before the Phase 2 commit. `_commit_with_adr_draft` runs `bin/adr-check --commit` with the branch's commit messages as the bypass body, and on a denial runs one bounded `claude-opus-5-6` call (Read, Grep, Glob, Write; no Bash) that fills a file allocated by `bin/next-adr`. The draft is staged, not separately committed, so it lands in the Phase 2 commit. The harness validates the file (frontmatter, harness attribution as the first body line, no `no-adr` text, no stray edits), renumbers a `bin/check-numbering` collision on the still-empty template, and runs `bin/check-numbering`, `bin/check-prose` and `bin/adr-check` locally; `bin/check-docs --since` is deferred at this site to the commit-gate doc-staleness remediation arm that runs immediately after. Any failure re-raises the original denial, so the run exits 3 with the draft named in the DM and no other session starts. Stale-base denials are a push-time concept and cannot arise before the commit, which is the same structural guarantee by a shorter argument. `result.json` records `adr_drafted`, `adr_path` and `adr_draft_model`. `bin/post-plan-now` pins the main-checkout copy (ADR-0092), so the arm is live only after merge. `_push_with_adr_draft` remains at the push site as a backstop for a trigger introduced after the Phase 2 commit, and the `res.adr_drafted` guard keeps the total at one `claude-opus-5-6` call per run.
- **Pre-fire review carry (removed).** The multi-agent review fan-out is gone, so `runner.py --mode prefire-review` prints `prefire-review: review fan-out removed; no record` to stderr and exits 3 right after argument parsing. `bin/lib/prefire-verify --stage review` maps rc 3 to its die-3 path. `harness/prefire_review.py` and the record format remain for the readers that survive. Decision: `ibl5/docs/decisions/0316-prefire-code-review-carry.md`, superseded by ADR-0328.
- **Phase 7 byte-budget carve-out (ADR-0184).** When the triaged failing checks are exactly `Static guards` and `bin/check-rules-byte-budget` fails a size cap on a rules file in the worktree before the fix (a failure that names only a capped skill file leaves the carve-out off), `_ci_fix_loop` tells the ci-fix fixer which `.claude/rules/*.md` files already in the PR diff it may shrink, and allows one new `*-detail.md` companion with a `paths:` list. `harness/rules_budget_carveout.py` re-checks the commit with git: each modified rules file must be smaller than before, each added one must be a companion with `paths:`, and any other gate-owning path, deletion or rename refuses the whole commit. It then reruns `bin/check-rules-byte-budget`, `bin/check-prose --since=origin/master` and `bin/check-docs --since=origin/master --no-staleness`. A refusal takes the existing `error:gate-path-edit` exit. Thread ingestion and prosefix keep the full deny.
- **Phase 4.5 unreachable-defect filing.** A fixer that declines a thread as `not-worth-it` may add a `followup` key (title, harm, trigger) when the defect is real and its fix needs a file it may not edit. `thread_ingestion.file_declined_followup` files it as a `maintenance` backlog issue through the per-PR follow-up cap, after the thread resolves. Only the harms `crash`, `wrong-value`, `lost-data` and `security` file. A malformed key files nothing, a title already filed under `maintenance` files nothing, matched on its first 60 normalised characters, and a filing failure is a log line.
- **Phase 4.5 outdated threads.** `_run_thread_ingestion_phase` calls `run_thread_ingestion` with `include_outdated=True`, so `list_trusted_open_threads <PR> --include-outdated` also returns trusted threads whose diff hunk is gone (`isOutdated`, `line` null). Earlier runs left those open for good: the shell default and `fetch_trusted_threads` both dropped them while `pr_unresolved_findings_hold` kept counting them, so arming condition (11) never cleared. The fixer gets no file excerpt for such a thread; the prompt says the anchor is gone, tells it to open the path on the current tree and search for what the finding names, and names DECLINE `already-fixed` as the expected verdict when the tree already addresses it. At most `MAX_OUTDATED_PER_PASS` (12) outdated threads run per pass, oldest `commentId` first; current threads are never capped. The rest stay open, keep holding (11), and are counted as `deferred_outdated` in `thread-ingestion.json` next to `outdated_found` and a per-thread `outdated` flag. A run of outdated threads the fixer keeps skipping can sit at the head of that cap and starve newer ones; the count makes it visible. Human-authored threads, labelled Nit and Pre-existing threads, gate-held threads and the fail-closed `None` on a `gh` failure are unchanged. Phase 4.5b keeps the live-hunk rule.
- **Phase 4.5b same-run thread remediation.** After the review worker is joined, the harness takes a second `pr_thread_ids` snapshot. Ids absent from the pre-posting snapshot whose `(path, body prefix)` match a finding this process posted through `post_review_findings` are this run's own threads. They go through the same Phase 4.5 fixer, packet, trust contract and commit/push/resolve path (`harness/same_run_threads.py`), once. A fix commit re-keys the Phase 7 CI watch to the new head, re-runs Phase 5.0 conformance, and triggers one review of the fix delta only; new findings from it are posted and left open. Fixed or declined findings leave the in-memory list arming condition (2) reads. Any thread the fixer skips, and any thread not posted by this process, still holds under condition (11). `result.json` records the pass under `thread_ingestion.same_run` only when it found candidates.
- **Phase 5.0-pre conformance fixer.** After Phase 4.5 and before the review worker starts, the harness runs the conformance check once without a Phase 5 status and hands the fixable items (`MISSING-METHOD:`, a test-path `MISSING:`, a non-denied `MISSING-FILE:`, `UNREALISED-ASSERTION:`) to one Sonnet round in `harness/conformance_fix.py`. `MISSING-PHASE:` and `UNMET-CONTRACT:` never reach it. The round has no Bash and runs with the gate-fix tool lists. It is skipped on a dirty tree or more than 6 fixable items. Its edits are reverted when it writes outside the plan-cited paths, touches a gate-owning path, removes or changes an existing line, passes the line caps, writes a test with a skip marker or no assertion, or leaves a promised method unwritten. A crash also reverts the tree. What survives is committed and pushed through the gate-fix wrappers, and the tree is refreshed so Phase 5 verify runs the new tests. This pass writes no `conformance-done` marker. Condition (3) is decided by the final Phase 5.0 pass alone, and its hold detail ends with `[conformance-fix: <reason>]`. `result.json` records the round under `conformance_fix`. `POSTPLAN_CONFORMANCE_FIX=0` disables it (ADR-0216).
- **Phase 7 re-arm after the fix loop.** When Phase 6.5 held and the fix loop ends with CI green, the harness re-runs the post-pr meta-checks on the current head, deletes the pre-push flag only on rc 0, and re-evaluates the same ArmInputs with (15), (16), (17) and current_tree refreshed. Re-arm is refused when the fix loop moved the head tree, because the review and conformance evidence belongs to the old tree. Arming is unchanged. The sticky verdict is re-posted before arming and result.json records the outcome under rearm.
- **Phase 7 Meta-checks skip.** When the only actionable red is `Meta checks` (the `All checks settled` aggregate aside), phase 2 recorded meta-check failures, and every failed step in the job's `--log-failed` output runs a `bin/<X>` matching a recorded name, `_ci_fix_loop` spends no ci-fix attempt and no rerun probe. It posts the survivor comment naming the check and returns the red outcome, so nothing arms. A missing or unattributed log, or a second actionable red, runs ci-fix as before. An in-progress log is refetched, and the loop skips the attempt when it never completes. Body checks such as `check-pr-manual-testing` skip in phase 2 and never reach its failure list, so they keep the PR-body proposal flow.
- **Phase 7 settled red.** `watch_live` returns an early red only when `regrace_verdict` finds no pending real check. When a failed job has restarted or rerun, `_ci_fix_loop` re-reads CI once before an attempt and skips the attempt if the job still has not settled. On a `run N is still in progress` refusal the loop reads the job log through the jobs API (`gh api` on `actions/jobs/<id>/logs`). A `job N` refusal, or a failed jobs API read, is refetched every 30 s for at most 300 s per attempt, then the attempt is skipped.
- **Phase 7 finished-log trim.** A finished run's `--log-failed` body gets the same trim for the ci-fix prompt, under a `failed step from gh run view --log-failed` header. The untrimmed copy stays beside it as `<check>.full.log`, and the prompt names both paths. The Meta-checks skip keeps reading the untrimmed log.
- **Condition (14) marker.** `_record_resolution` in `harness/adapters/gitad.py` appends the resolving HEAD SHA to `/tmp/postplan-conflict-resolved-<key>`, one line per resolution. At the start of every rebase, before `purge_verdict_artifacts`, `_reconcile_conflict_flag` classifies the marker with `classify_conflict_flag` (`harness/armable.py`). A marker whose recorded SHA is still an ancestor of HEAD is carried and keeps the hold. A marker whose every SHA has left the history (a squash or rebase) is stale. The harness deletes it and writes `postplan: conflict flag dropped as stale: <path> (...)` to stderr. An empty marker from the skill or from an older harness is stale only when two witnesses agree: no merge commit in `<base>..HEAD`, and every commit in that range newer than the marker. The base is `origin/master` on the plain rebase path and `pre_base` (`master_sha` or `ibl_base`) on the stacked path. Otherwise it is kept as unknown. A malformed or unreadable marker is kept, and so is any marker when git itself fails. A recorded SHA whose commit object is gone counts as left the history. A rewrite therefore drops an unreviewed resolution's hold. That is accepted, and the stderr line names the dropped SHA. `tests/test_conflict_flag_state.py` pins the classifier and `tests/test_gitad_rebase.py` pins the rebase-start behavior, including the [#3449](https://github.com/a-jay85/IBL5/pull/3449) shape.
- **Local gate auto-fix.** A `local-gate` denial at a commit or push site gets one headless fixer attempt and one retry, once per run (`res.gate_fix` non-empty means the attempt is spent). `harness/gatefix.py` runs `claude-opus-5-6` through `call_tooled` with Read, Grep, Glob, Edit and Write only (no Bash, `max_turns=30`, `timeout=900`), so the fixer can run no git command of its own, and the gate-fix path has no hook bypass. `tests/test_gatefix_no_bypass.py` scans every harness source for one. Its allowlist holds a single line, `core.hooksPath=/dev/null` in `harness/gate_backtest_replay.py`, which keeps hooks from running inside the scratch worktree of the backtest replay. A commit denial is fixed in the same commit and retried once. A push denial gets a separate `chore: auto-fix local pre-push gate denial` commit and one re-push; a dirty tree at a push site skips the fixer. An `adr` denial after the ADR drafter already ran is skipped. The fixer sits outermost, after the ADR drafter and the doc-staleness remediation.
  - **Guard.** A content-hash snapshot is taken before the attempt: a temp-index tree of tracked and untracked files, the bytes of ignored gate files, and the bytes of the out-of-repo roots (`~/.claude/hooks`, `~/.claude/settings*.json`, the git common dir's `hooks` and `config`, and `config.worktree`). Any change under `LOCAL_GATE_PATH_PREFIXES` (the gate-owning prefixes plus the git hooks, `.claude/hooks`, `bin/lib` and the harness itself) or under an out-of-repo root rejects the attempt. A `finally` block puts every changed file back, including on `UsagePause`.
  - **Rules carve-out.** When `bin/check-rules-byte-budget` already fails on more than a capped skill file and a rules `.md` file is in the diff against `origin/master`, the ADR-0184 rules (shrink only, at most one new `*-detail.md` with `paths:`, then the three post checks) apply to that file. That is the only exception to the guard.
  - **Failure.** A rejected, empty or timed-out attempt is reverted and the run fails closed with the original denial (exit 3). A retry that is still denied raises the ORIGINAL error and leaves the fixer's edits in the tree.
  - **Record.** `result.json` carries `gate_fix` (status, model, cost, files, gate class, phase, retry) and `audit.log` carries a `gatefix:` line. A fix whose retry passed adds a `gate-fix` marker block to the PR body. `actions.jsonl` gets no row, because the fixer issues no `gh` mutation and the PR body edit goes through the existing body-edit intent.


A bot-resolved rebase from `postplan-fix --headless` follows the same rules as a ladder resolution. It is proven against the branch as it stood before the fix, and it holds on condition 14 until `CONFLICT-REVIEW=CLEAN` exists for the rebased commit. `bin/postplan-fix` never pushes and never runs the proof.

**Conflict report (display-only).** When a model resolves a rebase conflict, `harness/conflict_report.py` writes a record beside the condition-(14) marker (`<marker>.report.json`) and the sticky gains a `### Conflict resolved by Claude` section. The section names the resolved files, why the merge check reads the review the way it does (including `verdict=ABSENT` after a later rebase purged the result file), and the unique lines from master or the branch that the resolved file lacks. The line check is mechanical: a per-side multiset diff against the merge base, with lines that moved to another file listed as moved. A line counts as moved only when the other file holds more copies than master and the branch each gave it. Each side is read at the path it gave the file, so a rename does not hide that side's lines. A file that may hold a rename git could not detect, or that a failed read touched, is counted as not compared. All untrusted text is escaped so it cannot form the sticky marker or a heading. A report failure prints one failure line and changes no verdict, exit code or arming condition. Nothing in `armable.py` reads the record, and the marker and the purge are untouched. Lost lines are read against the final amended tree at HEAD, so a line a later fix restored leaves the list. A line also has to be missing at the resolving commit, so a later commit's own deletion is not blamed on the resolution. A clean replay moves the record to the new SHA and keeps the original SHA for this check. The section is carried forward from the prior sticky when the record is gone, and when a `/tmp` wipe removes the marker too. When no recorded commit is left in the branch history, it reads as dropped only if the record proves none of the resolution's lines is at HEAD. Otherwise it says a later rebase rewrote the commit and some lines may remain. The retired skill (ADR-0284) ran the same code through `python3 -m harness.conflict_report`.

## Installation (executed 2026-07-16 with explicit approval)

1. ✅ `LiveGh` (`harness/adapters/ghad.py`) executes the seven allowlisted
   mutations behind `--live`. The allowlist is the method set; there is no
   generic gh escape hatch. Merge uses `--squash --auto` (no `--delete-branch`:
   benign-error in multi-worktree clones, and it permanently closes stacked
   child PRs).
2. ✅ `LiveGit(push_remote="origin")` enabled in `--live` only.
3. ✅ IBL5 `bin/post-plan-now` invokes `./run isolated <worktree> --live`
   under launchd. A harness crash posts the failure comment, sends the crash
   DM and stops (ADR-0284). A missing harness refuses with exit 1.
4. ✅ Phase 10 (preview) and Phase 9 memory WRITES stay interactive-side; the
   harness records a Phase 9 intent only.

Known scope reductions vs the full skill (accepted at install): no backlog
housekeeping (the skill's Phase 2.5 now fires on plan-blind PRs too via its
Trigger C, so this gap widened. A harness run ships no housekeeping on ANY
PR class), no worktree teardown, no Playwright E2E spec track, no
review Agent C (prior-PR feedback). The retired skill (ADR-0284) was the only place they ran.

Phase 6.7 (manual-testing execution) is no longer a scope reduction. The
harness brings the worktree Docker stack up peer-safely, executes the
machine-observable manual-testing rows (HTTP status and body assertions,
plus allowlisted CLI commands), and ticks the rows that pass. Arming
condition (1) can therefore clear headlessly. Perception rows are never
ticked and keep condition (1) held. Bring-up is bounded at 120 seconds and
each row at 30 seconds. Every failure mode leaves every box unticked. The
stack is never torn down. Exercise the pass by hand with
`python3 -m harness.manual_testing --pr <n> --worktree <path>`, which
probes and reports without writing to the PR.

## Conflict ladder

Before a rebase conflict reaches exit 3, a first resolution that fails the lost-work proof
goes through the conflict ladder in `harness/conflict_ladder.py`.
Rung 1 takes master's copy of each generated file and reruns its generator, with no model
call. It also regenerates a conflicted golden snapshot that both sides modified (`harness/snapshot_regen.py`): it deletes the file, reruns the one owning PHPUnit test on the host with `UPDATE_SNAPSHOTS=1` and `IBL_GOLDEN_CAPTURE=1`, restores any other file the run touched, then reruns the test with neither variable set. Only a passing second run lets the proof check that file against HEAD. Each regenerated file logs `phase2: snapshot regenerated: <path> via <test>`. The rung declines when no single owning test exists, the test fails or runs zero tests, or php or `ibl5/vendor` is missing. Rung 2 retries the resolver once on Opus with the exact LOST lines. Rung 3 runs one
headless `claude -p` session capped at $5, 20 minutes and 80 turns. The harness re-runs the
unchanged proof after every rung, and `result.json` records the outcome in `conflict_rung`.
Rung 4 runs one headless Sonnet 5.6 session capped at $5, 25 minutes and 100 turns on the same merge commit (`harness/conflict_fix.py`). It may edit the conflicted files, the branch's own files, and test files master added under `ibl5/tests/`, `bin/test-*` or `tools/postplan-harness/tests/`. The harness amends the merge commit and re-runs the proof. It runs at most once per branch head and master tip. The marker is a `<key>.sonnet-fix.json` file in the harness state dir, `tools/postplan-harness/out/state/`. The session cannot push, commit, fetch, run gh, or move any ref, and a moved ref or HEAD fails the rung. When it ran and the proof still failed, `blocked-ship.txt` adds a `Headless Sonnet fix:` line and the session's summary labelled as untrusted text.

When a rung above the first pass changed the resolution, the conflict report quotes the ladder's trail for that run (`RUNG_FMT` in `harness/conflict_report.py`) in the sticky. The trail stays out of `conflict_fix_summary`, which only a failed ladder sets.

**Pre-merged heads.** `bin/postplan-fix --headless` can rebase the branch onto its base (same resolver) before the harness runs. It passes that base to `harness.premerge record --base`. When it does, it writes `/tmp/postplan-premerged-<key>.json` through `python3 -m harness.premerge record` and records the condition-14 flag for the rebased commit. The harness's own sync is then a no-op. When the manifest's SHA equals HEAD, `_rebase_onto` writes the lost-work PRE patch from the pre-fix head, runs the strict `_prove_tree_equivalent`, and runs the conflict review on the manifest's files. A failed proof raises `rebase-conflict` before any push. If `origin/master` moved after the fix, `_rebase_onto` replays the pre-merged head onto it with `rebase --onto` and reruns the proof against the same pre-fix patch. A passing replay rebinds the manifest and the condition-14 marker to the new HEAD, then runs the conflict review. A replay conflict or a failed proof resets the head to the pre-merged SHA and stops the run without entering the ladder, because the ladder's review would cover only its own files. Rerun `bin/postplan-fix --headless` then.

## Held-unchanged skip

`bin/pr-cycle` Stage 1 skips a PR without calling the fleet when its
newest harness run (ignoring `rebased-held`) ended `shipped-held` on conditions only a human
clears, (1), (3), (8) or a stored (7), the patch-id equals the sticky `**Reviewed diff:**`, and
`python3 -m harness.holdrepeat human-only-eligible` exits **10**. That call reads the hold record
through `load_record`, so a missing or unreadable record, a foreign condition or a stale
fingerprint means the PR runs. `PR_CYCLE_SKIP_HELD_UNCHANGED=0` turns the skip off. A DIRTY or
BLOCKED-CHECK PR is exempt, so `bin/pr-cycle-tick` needs no filter: its retry cap already stops
a second rescue on an unchanged patch-id. A skipped PR stays in the your-turn DM under
`**Skipped (K)**` with the condition names after `waiting on:`. The skip never arms a PR.
New runs never record (7), which ADR-0364 retired. `harness/holdrepeat.py` still accepts it from
older hold records until slice 5 of that ADR.

Post-plan arms auto-merge only when the slim review seat ran on the head and does not hold the PR (ADR-0328). The other hold conditions on the sticky are advisory and do not stop the arm. An important finding or a degraded seat leaves the PR unarmed and held for the owner. A hold also turns off auto-merge on a PR that was armed. Once armed, the required CI checks, plus the `human-approved` label on a UI diff, decide the merge.

### Text-hold re-check on body edit

A held sticky carries one audit-trail line, `<!-- pr-ready-holds: v1 diff=<patch-id> held=<n>[:<STATE>],... -->`,
written by the harness above the verdict marker. `THR_RECORD_RE` in
`bin/lib/text-hold-recheck.sh` parses it, so the two change together. On a PR body edit,
`.github/workflows/text-hold-recheck.yml` dispatches `.github/workflows/text-hold-recheck-run.yml`
on master, which runs `bin/text-hold-recheck` with `CI_PAT`. It arms only when every recorded
hold is (20) or (18) in state `MISSING` or `MALFORMED`, the patch-id still equals `diff=`, the UI
floor passes, and both body checks now pass. A push never re-arms here. A push that changes the
diff changes its patch-id, and `bin/pr-cycle` re-runs full post-plan instead (ADR-0245).

## Rebase-only mode

`bin/pr-cycle` fires a DIRTY PR with `--rebase-only-prs=<N>` when the
PR's last hold record names only conditions (3), (8) or a stored (7), plus (18) when the record's
`hold_kinds` carries the matching owner-only kind (`18:self-governing`, `18:one-way`),
and its patch-id still equals the sticky `**Reviewed diff:**`. A bare (18) without its
kind never qualifies, and neither does condition (1). `PR_CYCLE_REBASE_ONLY_HELD=0` turns this off. The flag reaches the
harness as `--rebase-only` through `bin/post-plan-fleet` and `bin/post-plan-now`, where it also
implies `--state-changed`. The harness re-checks the record with
`python3 -m harness.holdrepeat rebase-eligible` and runs the full path when the record is
absent or names any other condition. (18) gets its kind only in state `SELF-GOVERNING` or
`ONE-WAY`. The owner merges those by hand, and a rebase cannot change either state. Its
`MISSING` and `MALFORMED` states never count. Before it rebases, the harness recomputes the hold
fingerprint (plan bytes, the branch diff and the harness gate code) and runs the full path
unless it equals the record's `fingerprint`. A PR with no plan file has an empty fingerprint
and always runs the full path. The `bin/pr-cycle` look-ahead reads the record by slug only, so
the harness check decides. An eligible run merges the branch's base (see Phase 2) with the usual
conflict resolver and lost-work proof, pushes, and ends with terminal `rebased-held` and exit
**0**. It runs no manual-test call and never posts the sticky verdict. Rebase-only runs no full review. It arms only when the slim hold line on the PR's last posted sticky does not hold, and a slim review of the files both the PR and the new master commits changed, with master's change shown to the reviewer, finds nothing important. A hold from that review raises the sticky's slim hold line, so the next run keeps it. A failed proof stops before the push. When the patch-id is unchanged, the run refreshes
the hold record's fingerprint so the next cycle still declines. A changed patch-id leaves the
record alone, and the next cycle reviews the new tree. A failed rebase-only run never falls
back to the skill. The fleet outcome word is `rebased`, and `bin/pr-cycle-tick` logs it
without charging an attempt. The same tick also removes a `post-plan-running` label that is at least `PCW_STALE_LABEL_MIN` minutes old when no post-plan run for the PR is alive, so a run that died stops holding the PR out of the merge line; `bin/pr-cycle-tick --dry-run` shows what it would remove. When a PR's only failure is the `All checks green` gate timing out on anchors that have since gone green on the same head, the tick runs `gh run rerun <id> --failed` in place of a rescue, at most `PCW_GATE_RERUN_CAP` (2) times per head SHA, and the gate's fail-closed check is unchanged (ADR-0167, addendum `gate-timeout reruns`).

### Red-CI rescue (--red-ci-rescue)

`bin/pr-cycle` fires a BLOCKED-CHECK PR with `--red-ci-rescue-prs=<N>` when
`python3 -m harness.holdrepeat human-only-eligible` returns 10 for its branch and its patch-id
still equals the sticky `**Reviewed diff:**`. `PR_CYCLE_RED_CI_RESCUE_HELD=0` turns this off.
The flag reaches the harness as `--red-ci-rescue` through `bin/post-plan-fleet` and
`bin/post-plan-now`, where it also implies `--state-changed`. It and `--rebase-only` are
mutually exclusive.

The harness re-checks the PR before it skips review. The last hold must be owner-only or
human-only (`human_only_names`) with a fingerprint equal to the live tree's. The record must
not hold a `red_ci_attempt_fp` for this tree. Nothing may be staged, local HEAD must equal its
tracking ref, the PR must be open, and auto-merge must not be armed. Any failed check or error
runs the full path and logs `phase2 red-ci-rescue: ignored (<reason>); running full path`.

An eligible run merges master and pushes through the rebase-only path. It then watches CI on
the new head. When a check other than `human-signoff` is red and every check has settled, it
records `red_ci_attempt_fp` and runs the ci-fix loop alone. It runs no review or
manual-test call. After ci-fix it disables auto-merge, whether the loop returned or raised.
`red_ci_rescue.outcome` in `result.json` names the branch: `green`, `signoff-only`,
`unsettled`, `patch-id-changed`, `push-failed`, `marker-failed`, `armed`, `ci-fixed` or
`ci-fix-failed`. Every branch ends with terminal `rebased-held`, and the run arms only when the last sticky's slim hold line does not hold and a slim review of the fix's changed files found no important finding.

When ci-fix pushed commits, the run posts an `Unreviewed ci-fix commits (red-CI rescue)`
comment listing them. It adds the same block above the sticky verdict's audit trail. Every
ci-fix run sends one DM naming the commits and the CI result. The list leaves out master
commits that a catch-up merge or rebase brought in. A ci-fix commit that stayed local, after a
gate-path edit or a failed push, stays out of the comment and the sticky block. The DM and the
`RESULT:` line name it as not pushed. The rescue runs one ci-fix-only
loop per tree. The next cycle on that tree runs the full path, review included.

## Exit codes

| rc | Meaning |
|----|---------|
| 0 | Success: PR opened, held for a manual gate, or already merged. |
| 1 | Generic harness failure. `bin/post-plan-now` posts the failure comment, sends the crash DM and stops. |
| 3 | Fail-closed sentinel. Causes include: (a) a rebase conflict the auto-resolver declined or could not certify; the harness classifies the conflict, regenerates a flagged generated file (today `ibl5/phpstan-baseline.neon`) or a both-modified golden snapshot instead of resolving it, attempts bounded per-file resolution on the rest, then requires the TREE-EQUIVALENT proof; rc=3 is returned when any of those refuses; a branch-added line the resolver adapted to a rewrite master made in the same file passes the proof only with a deterministic near-match, the resolver's own ADAPTED-LINE justification, and a per-line CONFIRMED verdict from a separate read-only reviewer, and every accepted line is written to audit.log; (b) a local pre-commit/pre-push gate denial (missing ADR, stale doc, rules byte budget); (c) an expired Claude CLI login (`llm-auth-expired`); the skill session would use the same login, so run `claude`, complete `/login`, and re-run `bin/post-plan-now`. Before it declines, the stacked replay squashes a conflicting linear range, retries a declined file once on Opus (2 per run, shared with the plain path), and gives the proof's LOST lines to one Opus retry (5 files at most). A successful auto-resolution holds auto-merge at condition (14) until a `CONFLICT-REVIEW=CLEAN` verdict from the read-only reviewer clears it. See `ibl5/docs/decisions/0134-harness-conflict-autoresolve.md` for the full decision. |

## Retries on LLM output and on the base fetch

`ClaudeCli.call` (`harness/adapters/llm.py`) re-asks once when a reply has no
parseable JSON or fails its schema. The re-ask sends the original prompt, which
already holds the JSON schema text, plus the parse error. A second failure raises
`llm-invalid-output`; the run ends FAILED with exit 1 and `bin/post-plan-now`
posts the failure comment, sends the crash DM and stops. `ClaudeCli.call` raises `llm-invalid-output` when a reply fails its purpose's validator twice, and it never substitutes a default value. A caller may still catch the error: `fidelity-notes` then returns no notes, and `manual-recheck` keeps every row held.

When the last reply is a short message (under 400 characters) that says
`Failed to authenticate` or `OAuth session expired`, the call raises
`llm-auth-expired` with detail `<purpose>: auth-expired: <reply>`.
`call_tooled` raises the same kind on an auth error envelope or a non-JSON auth
reply. The kind is in `_FAIL_CLOSED_KINDS`, so the run ends FAILED with exit 3
and `bin/post-plan-now` sends the blocked-ship DM and stops.
Run `claude`, complete `/login`, and re-run `bin/post-plan-now`. A longer reply
that only quotes those words stays `llm-invalid-output`.

A CLI envelope with `stop_reason` `refusal` or `subtype`
`model_refusal_no_fallback` raises `llm-refusal` from `call` and `call_tooled`.
The reply text never counts. The harness does not re-ask, and the conflict
ladder does not climb to another rung. The slim review, prose-fix and
conformance-fix seats re-raise it, so the run exits 1. A refused slim review
first turns off auto-merge.

Some steps record an LLM failure, a refusal included, and do not end the run
with it:

- A review-thread fix marks the thread `skipped`.
- The local-gate fixer records `fixer-error`, and the original gate denial stands.
- The manual-row recheck keeps the rows held.
- The conflict review leaves its verdict absent.
- A re-review of files after a rebase records a degraded review.
- The CI fix loop stops.

`bin/automouse/run` sets `POSTPLAN_REFUSAL_FILE`, and the harness writes that
side file when the latest model call was refused. A later good call removes it.

`harness/netretry.py` retries git and gh calls that fail with a known
network-transient error. It waits 5, 20, then 60 seconds, so a call gets four
attempts at most. The signatures are `kex_exchange_identification`,
`Operation timed out`, `Connection timed out`, `Connection reset by peer`,
`TLS handshake timeout`, and the Go HTTP shape `Post "https://...": EOF` (a
quoted URL followed by `: EOF`). Any other error fails on the first attempt with
the same kind and detail as before. `Could not read from remote repository` and
`Could not resolve host` on their own are not retried. When the retries run out,
the first error is raised and every wrapped call in the same process makes a
single attempt for the next 300 seconds. Each retry logs one warning on the
`harness.netretry` logger.

`gh pr create` also gets one retry after a GitHub API rate-limit error
(`API rate limit exceeded` or `API rate limit already exceeded`). The harness
then sleeps 60 seconds and sends one cheap GraphQL query,
`gh api graphql -f query={viewer{login}}`, with a 30-second timeout. It repeats
that step until the query succeeds or the sleeps add up to one hour. The harness
never reads a reset time from `gh api rate_limit`. On 2026-11-29 that endpoint
reported a different GraphQL pool, whose reset came 38 minutes after the block
had already lifted. Once the query succeeds, the harness lists open PRs for the
head branch. A PR it finds is returned without a second create. Otherwise the
create runs once more. A query that still fails after one hour, a failed
listing, or a second rate-limit error fails the run with the original `gh` error
plus a note that names the rate limit and the time waited. The wait never reads
or trips the 300-second outage latch. Other gh calls fail on a rate limit as
before.

An outer time limit can stop the run during this wait. `bin/automouse/run` gives
a whole post-plan run at most 90 minutes, and sometimes as little as 40. A run
stopped that way ends without the rate-limit note.

The wrapped calls are `LiveGit.fetch_base`, the lease `ls-remote`, `push` and
`push_ff` in `harness/adapters/gitad.py`, the fetch and `ls-remote` helpers in
`harness/gitutil.py`, and `LiveGh._gh` in `harness/adapters/ghad.py`.
`LiveGh._gh` retries only the argv shapes in `GH_RETRY_SAFE_SUBCOMMANDS` and
`api` GET calls. `pr create`, `pr comment` and the reviews POST retry only with a
landed check. Before the first attempt the harness snapshots the open PRs for the
branch, or the count of identical comments or reviews. If the failed attempt
landed anyway, it returns that result and makes no second call. A push counts as
landed when the remote branch tip already equals HEAD. A failed snapshot or
landed check means one attempt, and so does every other mutation. The
`cannot lock ref` fetch retry (`FETCH_LOCK_RETRIES`) keeps its own budget.

## Review outcome log

Phase 4.5 and a deterministic sweep append what happened to each review finding. The log is `tools/postplan-harness/out/state/review-outcomes.jsonl` in the main checkout (gitignored). Set `IBL_REVIEW_OUTCOMES_LOG` to point somewhere else. Logging never changes a run's result, counts or exit code.

One JSON object per line: `v, ts, pr, findingId, agent, score, outcome, source, basis, pipeline, reason, sha, origin`. `source` is `phase4.5` or `sweep`. `pipeline` is `harness` or `skill`. `origin` is `pre-existing`, `same-run`, or null for a sweep event.

| Outcome | Comes from |
|---------|------------|
| `fixed` | verdict FIX, DECLINE category `already-fixed`, or a sweep of an outdated thread |
| `declined-wrong` | DECLINE category `wrong` |
| `intentional` | DECLINE category `intentional` |
| `didnt-matter` | DECLINE category `not-worth-it`, a missing or unknown category, or a sweep of a thread resolved without a reply |

The schema version stays 1; `origin` is additive and readers ignore keys they do not name.

The sweep never reads who resolved a thread. A finding is logged once, and the first observation wins in the log. `report` keeps the last event per `(pr, findingId)`.

`report` prints two loop-health stats after the table. Cycles-to-pass counts the `phase4.5` outcome batches for each PR. Two consecutive events of one PR more than 300 seconds apart start a new batch. A PR falls in the `--since`/`--until` range by the day of its last `phase4.5` event. A review run that logged zero finding outcomes writes no event, so clean passes are invisible and the stat undercounts cycles. The revert count reads `git log origin/master` and counts commits whose subject starts with `Revert "`, bucketed by UTC commit month with that month's commit total beside it. If git fails, the text says the count is unavailable, `--json` carries `"reverts": null`, and the exit code stays 0. Read the two together: a reviewer change that cuts findings should come with no rise in reverts. In `--json` the stats sit under the `cycles` and `reverts` keys.

`agent` comes from the `<!-- agent: X -->` marker on the thread's first comment. The harness writes it on line 3 of every inline comment body (`render_body` in `harness/labels.py`) when the finding's agent matches `^[A-Za-z0-9_-]{1,32}$`. The skill poster (`bin/lib/post-review-findings.sh`) writes it when a finding carries `.agent`. A thread without the marker logs `unknown`. Harness comments posted before the marker existed carry none, so their rows stay `unknown`, and `report` prints a stderr note with their count. The text table lists every id in `REVIEW_AGENTS` (`harness/labels.py`) first, including those with no outcomes yet, then legacy ids seen in the log, then `unknown`.

```bash
bin/review-outcomes record --pr=12 --verdicts=/tmp/done.jsonl --threads=/tmp/all.jsonl
gh api graphql ... | bin/review-outcomes sweep --pr=12
bin/review-outcomes report --since=2026-10-01 --json
```

`report` counts outcomes per review agent and prints the share that was wrong or didn't matter. It leaves out rounds-to-pass because no field records it today.

## Conformance fixer back-test

Each row replays the conformance check over a held PR's plan and pipes the items through the classifier:

```bash
python3 -m harness.conformance <plan> <worktree> > /tmp/confix-<slug>.items
python3 -m harness.conformance_fix classify --plan <plan> --worktree <worktree> < /tmp/confix-<slug>.items
```

| PR | head | items | FIXABLE (kind per item) | UNFIXABLE (reason per item) |
|---|---|---|---|---|
| [#3491](https://github.com/a-jay85/IBL5/pull/3491) `updater-prior-season-eos-imports` | `9643ba1ea6` | 0 | none | none |
| [#3488](https://github.com/a-jay85/IBL5/pull/3488) `snapshot-helpers-fail-on-missing` | `94b97c6eb1` | 0 | none | none |
| [#3455](https://github.com/a-jay85/IBL5/pull/3455) `wt-gc-reap-stale-junk` | `092b5b9db6` | 0 | none | none |

Run on 2026-10-25. This is classification only: no fixer round was run against these PRs, and whether the fixer would have written a passing test is unknown until a real run after merge. The `harness.conformance` CLI reports only `MISSING:` and `MISSING-FILE:` items, so `MISSING-METHOD:` and `UNREALISED-ASSERTION:` holds do not show up in this replay. All three heads exit 0 with no items, so their condition (3) holds at the time of the 2026-10-24 triage came from item classes this CLI does not print, or were cleared by later commits.

## Parallel test runs

A bare `python3 -m pytest` from this directory, or `python3 -m pytest tools/postplan-harness/tests/` from the repo root, runs on 8 pytest-xdist workers with `--dist loadgroup`. `tests/parallel_default.py` makes that choice. Every run ends with one line naming it, for example `harness-pytest: workers=8 dist=loadgroup reason=whole-suite`.

These runs stay serial:

- A file or nodeid argument, or a `-k`, `-m`, `--lf`, `--sw`, `--pdb`, or `--trace` option.
- Any explicit `-n`. The caller's value wins, and `-n 0` forces serial.
- `-p no:xdist`, or an interpreter without pytest-xdist. Every test still runs and nothing errors.

Tests that time a real subprocess hang carry `xdist_group("real_timeout")`, so they share one worker. The group does not shield them from load on the other workers. Each one checks its reap through the `pid_reap_witness` fixture in `tests/conftest.py`. The fixture retries with a longer timeout (1, 2, then 4 seconds) while the child has not written its pid file, and fails when it never does.

A worker crash stops the run with a non-zero exit, the same way a crash stops a serial run. The plugin sets `--max-worker-restart 0` because xdist 3.8.0 requeues a crashed test under `loadgroup`, which can hang the run. An explicit `--max-worker-restart` still wins.

### Installing pytest-xdist

The automouse launchd jobs put `/opt/homebrew/bin` first on PATH, so they run `/opt/homebrew/bin/python3`. Homebrew marks that interpreter externally managed (PEP 668). Install into the scheme pytest already uses:

```bash
/opt/homebrew/bin/python3 -m pip show pytest | grep Location
/opt/homebrew/bin/python3 -m pip install --user --break-system-packages \
  pytest-xdist
/usr/local/bin/python3 -m pip install pytest-xdist
```

Drop `--user` when pytest's Location is outside `~/Library/Python`. To check what a launchd job sees:

```bash
LPATH=$(plutil -extract EnvironmentVariables.PATH raw \
  ~/Library/LaunchAgents/com.ibl5.automouse-cutover-check.plist)
env -i HOME="$HOME" PATH="$LPATH" sh -c \
  'command -v python3; python3 -c "import xdist; print(xdist.__version__)"'
```

## Gate reads header for partial applies

Each replay runs under a time bound. The bound is the run's `--per-replay-timeout` (default 60 s, `PER_REPLAY_TIMEOUT`) unless the gate's registry entry sets a larger `timeout`. The plan-file gates `bin/check-plan` and `bin/check-plan-staleness` use `PLAN_REPLAY_TIMEOUT` (180 s), because `bin/check-plan` took 26 to 31 s on a 187 to 324 KB plan on an idle machine. A replay that times out runs once more. A second timeout, or any other replay error, makes the verdict UNKNOWN, and condition 17 holds the PR. A gate file missing from an older merged-PR tree is skipped as `gate-absent` and never runs.

A gate may declare the repo files it reads with header lines such as `# gate-backtest-reads: config/* src/fx6.txt`. Each entry is an fnmatch glob relative to the repo root. The header matters only when a candidate fix PR's patch applies in part to an old tree. The replay credits the half-applied tree only when all four checks pass:

1. The gate declares a reads header. A gate without one gets `partial-no-reads`.
2. No skipped file matches a declared glob. A match gets `partial-gate-read`.
3. The gate passes on the half-applied tree.
4. The read probe finds no undeclared read. For each skipped file, the replay runs the gate again with the file absent and again with the file holding the bytes `gate-backtest-probe`. A verdict other than pass means the gate reads a file its header does not list, and the result is `partial-undeclared-read`. An error, a timeout, the total time cap, more than 8 skipped files, a symlink, or a path outside the tree gets `partial-probe-failed`. The replay restores each file after its probe.

The probe cannot see a read whose verdict stays the same in both states. Keep the header complete.
