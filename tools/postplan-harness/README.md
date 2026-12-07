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
| All twenty-one arming conditions (numbered 1-21, matching the `# condition (N)` comments in armable.py): 1 manual-testing clearance, 2 review finding >= 80, 3 unresolved MISSING items, 4 Phase 5 verify, 5 golden-snapshot headless, 6 depends-on merge order, 7 plan auto-merge hold, 8 feat commit-type floor, 9 PR-time safety verdict, 10 pipeline-authored floor, 11 unresolved review threads, 12 plan-fidelity verdict, 13 plan-slug drift, 14 conflict auto-resolved, 15 red CI check, 16 meta-checks, 17 gate backtest, 18 merge danger, 19 executable mutations, 20 removed guards, 21 reviewer arming hold (add-only). The harness is the only arming authority; no other engine exists (ADR-0284). | `safety-verdict`: condition (9), **add-only** holds (haiku) |
| CI-watch interpretation | `manual-classify`: plan-blind manual-step triage (haiku) |
| Phase 5.5 body-only round: eligibility (round outcome `body-only`, head tree equal to the prior review's `REVIEWED_TREE=`, plan hash unchanged, every prior finding under check 4) | `plan-fidelity-body-recheck-N`: prior body findings and numbered added body hunks vs. diff evidence (sonnet). Any decline runs the full Opus re-review. A READY WITH NOTES verdict whose kept notes are all `pr-copy` gets one extra body-only pass after the round loop; any `followup` note skips it |
| Side-effect gating + audit log | (code only, no LLM call) |

Phase 2 merges the branch's base, runs the local meta-check gate, then pushes to origin. The base is origin/master unless the branch is stacked. A stacked branch merges origin/<parent>, resolved by branch_base_merge_target in bin/lib/branch-base.sh (iblBase config, then gh baseRefName). A branch that records an iblBase no layer resolves stops with base-resolve and exit 3, and never falls back to master. When the lookup could not reach GitHub (ls-remote exit 128 or a timeout, or a gh network error), the helper returns 2 and the run stops with remote-unreachable and exit 76, which automouse treats as environmental. On a conflict against a parent, the --onto squash-trap fallback is skipped because it targets origin/master.

Before the Phase 2 commit a mechanical body pass (`harness/body_numbers.py`) corrects file, line, migration and ADR numbers in the PR body and annotates test-count mismatches. No model reads the body in Phase 2; the Phase 5.5 fidelity review's check 4 is the body-vs-diff gate. A missing or malformed Merge danger line degrades the run as `merge-danger` and holds arming. Phase 2 saves the line it wrote in `out/state/<slug>.merge-danger-line.json` (`harness/savedline.py`). A later phase whose round-start line equals that saved line re-judges the newest LLM line with the Phase 2 raise bar and may lower the Door to the mechanical floor. Any other later phase is raise-only. A mismatch writes a tombstone, which keeps that PR raise-only for good.

Add-only reviewer holds. The Phase 5.5 Opus reviewer also writes a `## SHADOW-ARMING` JSON block with typed answers for planned files and tests landed, the merge-danger door and the PR-body numbers. `harness/schemas.py` validates it, and bad output becomes `invalid:<kind>`. The harness stores the record at `fidelity.shadow` in `result.json` and logs a `phase5.5 shadow:` line in `audit.log`. Arming condition (21) holds when the block says `hold: true` for `merge_danger`, or for `planned_landed` on a run that has a plan; an item the final diff realises is dropped first. A `hold: false` clears nothing. `conformance.py` and `merge_danger.py` stay the only clearers of conditions (3) and (18). A missing, invalid or malformed block is neutral and logs `phase6.5: reviewer arming hold neutral`. Condition (21) stays out of the in-run fix round, the hold-repeat key and the held-unfixable marker. The second reviewer cannot clear it. `bench/compare_fidelity_shadow.py --add-only` counts the PRs the rule would newly hold over `out/live-*`. Its E1 to E7 flip criteria belonged to a full swap that is cancelled, and they remain as reviewer precision data.

Phase 5.0 resolves each plan path by exact-or-suffix match, then by unique basename (a directory the diff moved under one extra component still resolves; two same-named candidates stay `MISSING`). It re-runs once after a Phase 5.5 remediation commit, so a fix-up that authors the planned file clears arming condition (3) in the same run. Any path still `MISSING` is also handed to the Phase 5.5 fixer as a tagged work-list item. Before Phase 5 verify, `conformance_fix.py` gets one bounded round to write the plan-promised tests and files a pre-verify pass reports missing; whatever it leaves unresolved still flows into Phase 5.5's work list, so the overlap described here is now the second attempt, with the fidelity verdict in hand.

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

**Second-reviewer clear (ADR-0231).** A blind Opus seat may clear conditions 7, 10, 12 and 17. It runs only when every blocked condition is one of those four, and a floor keeps one-way and merge-rule changes with the owner. The UI path floor covers all four conditions: a PR that changes a UI file gets no seat. Condition 21 is never clearable, so a reviewer-added hold keeps the seat from running. Condition 7 also needs every `hold_trigger` token to be reviewer-clearable (`security-surface`, `gate-weakening`, `golden-snapshot`). The owner-held tokens include `bootstrap-hazard`, `security-irreducible` and `golden-new`, the must-ask shapes of gate 14. The verdict binds to the tree captured before the spawn, so any later push makes it stale. Each clear prints in the merge digest with the condition and the reviewer's reason.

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
  armable.py              twenty-one arming conditions (numbered 1-21, no gap)
  second_review.py        blind second-reviewer seat: prompt, verdict file, tree binding
  review.py               Phase 4 launch gates + bounded review/security/scoring calls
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
fixtures/reviewer-eval/corpus.json       confirmed bug cases + clean cases scored by bin/reviewer-eval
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
  clearance section, degraded fixtures) block arming; the LLM safety verdict
  can only ADD holds, never release one.
- **Human gates preserved.** `feat:` floor, `auto_merge: false`, golden-file
  and manual-testing holds all land in `SHIPPED_HELD`. Those are exactly the PRs a
  human had to merge before.
- **`auto_merge: docs-only-ready`.** Seeded only by `bin/docfix-run`. Condition (7) arms it when `docs_refresh_holds` (`harness/armable.py`) returns no clause for the realized PR; the shell twin is `pr_docs_refresh_hold` in `bin/lib/pr-armable.sh`, and `tests/test_armable_docs_refresh.py` pins parity. Any other value holds as unknown. `bin/docfix-split` opens one PR per non-empty pile. Only the auto pile carries `docs-only-ready`. The held review pile goes on a `docs-content-review-` branch with `auto_merge: false`, and the condition (7) branch clause rejects that prefix, so it never arms through `docs-only-ready`.
- **Degraded-review handling.** When a review agent's reply cannot be parsed, the harness records `degraded`, holds the PR, notes the failed agents on the PR body, and exits 0. The PR is open and held for manual merge.
- **ADR auto-draft is one-shot and gated.** The arm fires before the Phase 2 commit. `_commit_with_adr_draft` runs `bin/adr-check --commit` with the branch's commit messages as the bypass body, and on a denial runs one bounded `claude-opus-5-5` call (Read, Grep, Glob, Write; no Bash) that fills a file allocated by `bin/next-adr`. The draft is staged, not separately committed, so it lands in the Phase 2 commit. The harness validates the file (frontmatter, harness attribution as the first body line, no `no-adr` text, no stray edits), renumbers a `bin/check-numbering` collision on the still-empty template, and runs `bin/check-numbering`, `bin/check-prose` and `bin/adr-check` locally; `bin/check-docs --since` is deferred at this site to the commit-gate doc-staleness remediation arm that runs immediately after. Any failure re-raises the original denial, so the run exits 3 with the draft named in the DM and no other session starts. Stale-base denials are a push-time concept and cannot arise before the commit, which is the same structural guarantee by a shorter argument. `result.json` records `adr_drafted`, `adr_path` and `adr_draft_model`. `bin/post-plan-now` pins the main-checkout copy (ADR-0092), so the arm is live only after merge. `_push_with_adr_draft` remains at the Phase 5.5 push site as a backstop for a trigger introduced after the Phase 2 commit, and the `res.adr_drafted` guard keeps the total at one `claude-opus-5-5` call per run.
- **Fail-closed review carry-forward.** Phase 5.5 reuses the prior verdict from the PR's sticky comment instead of re-spawning the pinned Opus reviewer, but only when all three arms hold: the sticky's `**Reviewed diff:**` equals the `git patch-id --verbatim` of the branch diff under review, its `**Plan hash:**` equals the sha256 of the current plan file, and its terminal line is a non-remediated `READY` or `READY WITH NOTES`. The patch-id survives a clean rebase onto a newer `master`; the HEAD tree does not. A missing sticky, an unparseable field, a changed diff, an edited plan, a plan-blind run, a `NOT READY`, a verdict from a remediation round, or a matching sticky whose `/tmp/post-plan-fidelity-verdict-<PR>.md` is gone, blank, or empty above `## DIGEST` (log reason `verdict-file-missing`) all decline and the full review runs. The sticky composed after a carry still quotes that file, so a reboot that wiped `/tmp` would otherwise overwrite the prior sticky's real findings and digest with placeholders. Arming condition (12) sees an identical input either way, so the carry-forward can only remove a spawn, never manufacture a verdict.
- **Pre-fire review carry.** `bin/lib/prefire-verify --stage review` runs `runner.py --mode prefire-review` from the main checkout before the fire and writes `out/state/<slug>.prefire-review.json` through `harness/prefire_review.py`. The record holds the branch, the diff patch-id, the plan hash, `review_version`, the depth (always deep), whether agent A ran the root-cause check, the review arm in the review-cache shape, the run count (capped at 2) and the implementer's dispositions. A changed plan resets the run count and keeps earlier findings. A run past the cap makes no LLM call: it exits 1 and reprints the record's findings, or exits 0 for a clean record, only when the record reviewed this diff, and exits 3 otherwise. Post-plan's review arm reads it only when neither a review-cache hit nor an interdiff review applies. It carries the record only on an exact key match, posts the findings on its own PR head through `ReviewPhase.post_results`, saves the review-cache arm and sets the `prefire_carry` result field to the pre-fire run id. A missing record, a plan-blind run, another branch, a stacked branch, a changed diff, an edited plan, changed review code, a shallower depth, a `fix:` title with no root-cause check, or an arm that `restore_review` rejects each log `prefire-carry: declined (<reason>); full review runs` and drop the record. A rebase can move a file's hunks under an unchanged patch-id. The record's `hunks` field holds each file's new-side hunk ranges at review time. When a finding's file has moved, the carry finds the recorded hunk that holds the finding's line and shifts the line by how far that hunk's start moved, then logs `prefire-carry: remapped <path>:<old> -> <new>`. A finding on a file that did not move keeps its line. The carry still declines when the record has no `hunks` field, when the current hunks cannot be read, when the hunk count for a finding's file changed, when a range cannot be parsed, or when a finding's line sits in no recorded hunk of a moved file. A posting failure ends the run FAILED and keeps the record. Decision: `ibl5/docs/decisions/0316-prefire-code-review-carry.md`.
- **Own-change carry arm and the rerun report.** The full-context patch-id also hashes the 3 context lines around each hunk, so a clean `master` merge that edits a line next to a PR hunk moves it while the PR's own lines stay identical. The own-change arm covers that case. It hashes one context line per hunk, so a master edit directly beside a PR hunk, or a PR line moved next to different neighbours, moves the id and declines. It runs only after the strict arms decline with `diff-changed`, and it carries when all six hold: (1) the strict decline reason is `diff-changed`; (2) the one-context-line patch-id of the branch (`git diff -U1` piped to `git patch-id --verbatim`, the `own_change_diff` adapter call) is a readable 40-character hex id; (3) the sticky's `**Own change:**` line equals it; (4) the sticky has a `**Reviewed diff:**` line; (5) the strict predicate, re-run against that reviewed diff, passes (plan hash, non-delta prior, terminal non-remediated verdict); (6) the review-cache fidelity arm is reusable for the reviewed diff and its stored `own_id` equals the current one. Any miss declines and the full review runs. The decline log line ends `diff-id=<id> own-id=<id> own-arm=<token>`, and a carry logs `(own-change match, reviewed <12hex>)`. After an own-change carry, `**Reviewed diff:**` and the cache arm keep naming the diff the reviewer judged, so a later run can never strict-match a diff nobody reviewed. The caller label comes from `POSTPLAN_FIRED_BY` (lowercase letters, digits and dashes, at most 40 characters; unset or malformed reads as `unknown`) and lands in `result.json` as `fired_by` and in the log as `postplan: fired-by=<label>`. To count full reviews per PR before and after a change, run `python3 -I tools/postplan-harness/scripts/fidelity_rerun_report.py --out-dir tools/postplan-harness/out [--pre-window START..END] [--post-window START..END] [--json]`. The default pre window ends at the merge of the delta re-review (2026-10-27T18:33:33Z) and the post window starts there. The report reads only `out/live-*/audit.log` and `result.json`, writes nothing, and prints runs, distinct PRs, full reviews per PR, a runs-per-PR histogram, a kind and decline-reason table, an own-arm table and a fired-by split per window.
- **The sticky quotes the newest grade.** Once a remediation round is graded, the sticky comment's findings excerpt and merge digest come from that round's verdict file, and the header names it (`Plan-fidelity verdict: <word> (re-review after remediation round N)`). A round whose reviewer wrote no verdict word is skipped, so the excerpt always quotes a document that carries one; verdict 1 stays the source until some round is graded. The `REVIEWED_TREE=<sha>` record that `record_reviewed_tree` appends below `## DIGEST` is stripped out of the five digest lines, which otherwise carry it into the merge DM.
- **Bounded remediation loop.** Entry still keys on a `NOT READY` plan-fidelity verdict. Each round hands the fixer one work list: the union of arming holds (12) the bullets under the verdict's `## FINDINGS` heading (every pre-digest bullet when a verdict lacks that heading, and the whole body when neither yields a bullet), (3) plan-named files still missing, (16) failed meta-checks with their output, and (2) review findings scored at or above 80. Every item carries the hold it clears. Round 1 runs Sonnet 4.6 and round 2 onward run Opus 5.5, so a round that failed to clear the verdict escalates while a flaky call does not. `result.json` records `fidelity.rounds[]` with `model`, `work_list_sizes`, `retries` and `outcome` per round, plus a `models` list. A transient failure gets one retry inside the same round: no edits, `llm-invalid-output`, `llm-tooled-cli`, `llm-tooled-empty`, or a re-review that produced no verdict word. A terminal one ends the loop with the commit left local for the next run: `rebase-conflict`, `push-retry-cap`, `local-gate`, `gate-path-edit`. `push-failed` is the exception: it re-raises out of `_run_fidelity` and ends the run. `MAX_FIDELITY_ROUNDS` bounds the rounds and the fixer spawn count is at most twice that. The fixer prompt denies `.claude/rules/**`, `.github/workflows/**`, `bin/check-*` and `harness/armable.py`, and `denied_gate_edits` discards a commit that touched one before anything is pushed. One exception, the Phase 5.5 file-fix carve-out in the bullet below, lets the fixer commit a bounded edit to a rules file a blocking finding names. Arming conditions (7), (8), (13) and the `human-signoff` CI check are untouched by the loop, so a `feat:` PR with a fully cleared loop still waits for a human. The Phase 7 byte-budget carve-out in the next bullet never reaches this loop.
- **Bounded body recheck after a body-only round.** When a remediation round edits only the PR body, the harness first asks whether the prior review's findings were all PR-body findings. `fidelity.body_recheck` reads the prior verdict file and `fidelity.body_recheck_eligibility` (through `body_only_findings_text`) returns the bullets only when the failing-check set is exactly check 4 (4a, 4b and 4c count as 4), every `## FINDINGS` bullet carries a `[BLOCKING]` or `[NOTE]` marker, no bullet cites another check, and `REVIEW-COVERAGE` is `CURRENT` or absent. An unrecognised layout returns `None`. `fidelity.body_recheck` then requires the head tree to equal that file's `REVIEWED_TREE=` line and the plan hash to be unchanged, numbers the prior findings `F1..Fn` and the added or changed body hunks `H1..Hm` (`llm_calls.body_hunks`, a line diff of the body the prior review read against the new one), and runs one single-turn Sonnet call with the diff sections the findings and hunks name as evidence. `schemas.validate_body_recheck` demands every id exactly once with a closed status enum. The round passes only when every finding is `resolved` and every hunk is `supported`; it then writes a `READY` verdict file at the re-review path with the prior digest carried forward and `REVIEWED_TREE=` recorded, so `select_fidelity_verdict` and arming condition (12) read it exactly as they read a re-review. Every other outcome (ineligible, invalid output, a `HarnessError`, an `unresolved` finding, an `unsupported` hunk) falls through to the unchanged full Opus re-review. The recheck never writes `NOT READY`. `result.json` records `rounds[].review_kind` (`body-recheck` or `full`) and `rounds[].recheck_fallback_reason`. `bench/replay_body_only_recheck.py` replays the predicate over `out/live-*` and, with `--live`, the real call.
- **One fix round before the sticky verdict.** When the first arming evaluation holds on condition (2), (3), (11), (12), (14), (16) or (19), `harness/fix_round.py` runs one bounded round before anything is recorded or posted. It reuses `thread_ingestion.disposition_thread` for review threads and unthreaded findings, and `conformance_fix.remediate_missing` for MISSING items. An unthreaded finding enters the round unless an open trusted thread already carries its `(path, body prefix)`. A finding this run posted without a thread (line 0, or a line outside the diff) now reaches the fixer. A finding whose thread is gate-held stays out. When the thread fetch fails, the round skips every finding this run posted. A failed thread-id lookup (`gh.pr_thread_ids`) returns an empty set and reads as "no threads", so the fallback does not cover it. The recheck still discards a round that adds a holding finding. The record's `collect_skips` counts what was left out: `gate_held`, `open_thread` and `posted_no_fetch`. Both defer: no reply and no push happen inside the round. The round gets at most 8 items and 1200 seconds. A delta review and the conformance check then judge the new head. A new holding finding, a worse conformance result, a degraded review, a timeout or an error discards the round with `git.drop_commit`, so the original hold stands. An accepted round is pushed, the deferred replies are posted, and the unchanged `_evaluate_arm` re-reads every arming input on the new head. In the 21 days to 2026-11-12, 6 of 11 accepted rounds still held a target condition. Each held on a case the round has no fixer for (a NOT-APPLIED, UNDECIDED or BASELINE-FAILED mutation row, a new plan-fidelity blocker, or a gate-path finding), so a second round would not have lifted it ([backlog#1534](https://github.com/a-jay85/IBL5-backlog/issues/1534)). The harness may run a second round in the same run. Round 2 starts only when round 1 was accepted, the set of blocked target conditions after round 1 is a strict subset of the set before it, and the shared 1200-second deadline has time left. Round 2 keeps every round-1 discard rule. A discarded round 2 resets the tree to the round-1 head, so round 1's pushed commit stays. When round 2 runs, `fix-round.json` and the `result.json` `fix_round` key keep round 1's keys at the top level and add a `rounds` list holding both records. The sticky `Fix round:` line then ends with a `round 2:` clause. `holdrepeat` keeps a per-branch `fix_round` record capped at 3 attempts and skips a repeat on the same holds. `POSTPLAN_FIX_ROUND=0` turns it off; `bin/post-plan-now` passes the value through. A no-change round that restores the PR body drops every decline it deferred ([backlog#2118](https://github.com/a-jay85/IBL5-backlog/issues/2118)). The fixer may have answered a thread by editing the body, and the restore removed that text. No reply posts and the thread stays open, so its finding keeps holding conditions (2) and (11). The record gains `declines_kept_open`, and the sticky `Fix round:` line says how many declines stayed open. A round whose body restore reads `unchanged` posts its declines as before. The record is `fix-round.json` in the run dir and `result.json` `fix_round`; the sticky carries one `Fix round:` line. A security-audit item enters the round only while `bin/reviewer-eval bar` would pass (`harness/reviewer_bar.py`, ADR-0232). The bar is checked once, and only when such an item appears. Below the bar the item stays out and keeps holding condition (2), and the record gains `security_excluded` and `security_bar`. Security items also stay out when the 8-item cap would cut one of them, since the recheck rejects on any security hold. The record then gains `security_overflow`, and condition (2) keeps holding. A round that touched a security item rechecks the delta on an Opus security seat with the unchanged `security_prompt`. It rejects as `security-recheck-seat`, `security-recheck-degraded` or `security-recheck-not-clean` when the seat was not Opus, the security agent degraded, or any security-audit finding still holds. For (16), `harness/metafix.py` fixes only `check-prose-since`, `check-docs-since` and `check-docs-no-staleness` failures in non-gate `.md` files the PR changed, and the round keeps the fix only when the pre-push `bin/run-meta-checks-local` re-run passes. Any other failing meta-check keeps the hold and costs no model call.
  - **Work the round can take.** A hold on condition (3) gives the round work only while `confix_items` returns a MISSING item that Phase 5.0-pre did not try. When it returns none and no other target can act, the round skips before any `gh` call, with reason `no-fixable-conformance`. A round that collects nothing and runs no fixer ends `no-change` with reason `nothing-to-fix`. A plan-fidelity blocker that names a PR file as `path:LINE` in a code span now reaches the fidelity fixer. When every blocker is unplanned scope, the fidelity record reads `unplanned-scope-only`.
  - **HELD rows, condition (19).** A row whose mutation survived its check gets one test-only strengthen pass. The fixer may edit test paths only. A second mutation run must trip the row, or the round is discarded.
  - **NOT-APPLIED rows, condition (19).** A row whose `match` text finds zero matches gets a `match`-only repair. `harness/mutation_repair.py` checks the new text, which must match once in the same file and resemble the old text. The fix round checks each proposed row on its own. A row that passes is written to the repaired plan copy. A row that fails keeps its old match and is listed in `mutation.refused` as `<reason> row <id>`. A batch-level failure (`row-count-changed`, `row-order-changed`, `reparse-failed`, `proposal-mismatch`) still refuses every row. A new match less than 60% similar to the old one passes only when the branch diff removes a line holding the old match and adds a line holding the new match, in the same hunk of the same file. When git cannot produce the diff, that row is refused. Every accepted row must still trip its test in the mutation proof before the round keeps it. A mutation run on a copy of the plan at `<out_dir>/fix-round-plan.md` must then trip the row. The fixer never edits the plan file. The harness swaps the copy onto the plan path after the push, or at once when the round changed no code, and saves the original as `fix-round-plan.orig.md`. A rejected round or a failed push leaves the plan as it was.
  - **NOT READY blockers, condition (12).** A blocker naming a file in the PR gets one `fidelity.remediate` pass under the existing gate-owning path deny. Unplanned-scope blockers never reach it.
  - **ABSENT conflict review, condition (14).** The review is re-asked up to `CONFLICT_REREVIEW_ATTEMPTS` times. A review that stays absent keeps the hold, so absence never arms.
  - **Record.** Each applied repair appears in the sticky's `Fix round:` line and as a row in the merge digest, with its row id and file.
  **Nit round.** After the hold round, when the selected fidelity verdict is READY or READY WITH NOTES and review-posted nit threads are still open, the harness runs one nit round (`harness/nit_round.py`). It commits only on an armed run whose verdict came from the first fidelity pass, with the owner-approval box unchecked and no `human-approved` label. There the fixer gets each nit, up to `NIT_CAP`. The harness keeps a fix only when `harness/comment_diff.py` proves from the real commit diff that it changed comment or blank lines alone, in files the branch already touched and outside every gate path. Python is checked with the stdlib tokenizer, and shell with bash's own parser. Every other nit is filed as a backlog issue, and the harness resolves its thread with `Deferred to <link>` only after a real issue number comes back. Any other run is defer-only: it files and defers with no LLM call. `POSTPLAN_FIX_ROUND=0` turns off the nit round along with the hold round.

- **Plain-words holds in the sticky.** Each bullet under the sticky's `Auto-merge held:` line reads `- (N) <sentence>`. `harness/hold_text.py` writes the sentence from the condition's machine reason and keeps paths, PR numbers and check names. A condition number it does not know falls back to `name — reason`. The raw `name — reason` for every hold also goes into the audit trail as a `**Hold code:**` line. The text is display-only. `armable.py`'s reasons, result.json and the fleet DM are unchanged. `bin/lib/held-prs.sh` still reads the number from each `- (N) ` bullet.
- **Phase 7 byte-budget carve-out (ADR-0184).** When the triaged failing checks are exactly `Static guards` and `bin/check-rules-byte-budget` fails in the worktree before the fix, `_ci_fix_loop` tells the ci-fix fixer which `.claude/rules/*.md` files already in the PR diff it may shrink, and allows one new `*-detail.md` companion with a `paths:` list. `harness/rules_budget_carveout.py` re-checks the commit with git: each modified rules file must be smaller than before, each added one must be a companion with `paths:`, and any other gate-owning path, deletion or rename refuses the whole commit. It then reruns `bin/check-rules-byte-budget`, `bin/check-prose --since=origin/master` and `bin/check-docs --since=origin/master --no-staleness`. A refusal takes the existing `error:gate-path-edit` exit. Thread ingestion and prosefix keep the full deny; the Phase 5.5 fixer has its own, separate carve-out below.
- **Phase 4.5 unreachable-defect filing.** A fixer that declines a thread as `not-worth-it` may add a `followup` key (title, harm, trigger) when the defect is real and its fix needs a file it may not edit. `thread_ingestion.file_declined_followup` files it as a `maintenance` backlog issue through the per-PR follow-up cap, after the thread resolves. Only the harms `crash`, `wrong-value`, `lost-data` and `security` file. A malformed key files nothing, a title already filed under `maintenance` files nothing, matched on its first 60 normalised characters, and a filing failure is a log line. In a fix round the filing waits for `fix_round.flush`, so a discarded round files nothing.
- **Phase 5.5 note filing.** `fidelity.extract_notes` keeps `followup` notes only. A note citing only tooling paths (`bin/`, `tools/`, `.claude/`, `.github/`, `ibl5/docs/`) also needs a harm in `NOTE_HARMS`: crash, wrong value, lost data, security hole, or a gate that passes or blocks wrongly. Notes citing website paths, or no path, file without one.
- **Phase 4.5 outdated threads.** `_run_thread_ingestion_phase` calls `run_thread_ingestion` with `include_outdated=True`, so `list_trusted_open_threads <PR> --include-outdated` also returns trusted threads whose diff hunk is gone (`isOutdated`, `line` null). Earlier runs left those open for good: the shell default and `fetch_trusted_threads` both dropped them while `pr_unresolved_findings_hold` kept counting them, so arming condition (11) never cleared. The fixer gets no file excerpt for such a thread; the prompt says the anchor is gone, tells it to open the path on the current tree and search for what the finding names, and names DECLINE `already-fixed` as the expected verdict when the tree already addresses it. At most `MAX_OUTDATED_PER_PASS` (12) outdated threads run per pass, oldest `commentId` first; current threads are never capped. The rest stay open, keep holding (11), and are counted as `deferred_outdated` in `thread-ingestion.json` next to `outdated_found` and a per-thread `outdated` flag. A run of outdated threads the fixer keeps skipping can sit at the head of that cap and starve newer ones; the count makes it visible. Human-authored threads, labelled Nit and Pre-existing threads, gate-held threads and the fail-closed `None` on a `gh` failure are unchanged. Phase 4.5b keeps the live-hunk rule.
- **Phase 4.5b same-run thread remediation.** After the review worker is joined, the harness takes a second `pr_thread_ids` snapshot. Ids absent from the pre-posting snapshot whose `(path, body prefix)` match a finding this process posted through `post_review_findings` are this run's own threads. They go through the same Phase 4.5 fixer, packet, trust contract and commit/push/resolve path (`harness/same_run_threads.py`), once. A fix commit re-keys the Phase 7 CI watch to the new head, re-runs Phase 5.0 conformance, re-pins fidelity verdict 2 when one exists, and triggers one review of the fix delta only; new findings from it are posted and left open. Fixed or declined findings leave the in-memory list arming condition (2) reads. Any thread the fixer skips, and any thread not posted by this process, still holds under condition (11). `result.json` records the pass under `thread_ingestion.same_run` only when it found candidates.
- **Phase 5.0-pre conformance fixer.** After Phase 4.5 and before the review worker starts, the harness runs the conformance check once without a Phase 5 status and hands the fixable items (`MISSING-METHOD:`, a test-path `MISSING:`, a non-denied `MISSING-FILE:`, `UNREALISED-ASSERTION:`) to one Sonnet round in `harness/conformance_fix.py`. `MISSING-PHASE:` and `UNMET-CONTRACT:` never reach it. The round has no Bash and runs with the gate-fix tool lists. It is skipped on a dirty tree or more than 6 fixable items. Its edits are reverted when it writes outside the plan-cited paths, touches a gate-owning path, removes or changes an existing line, passes the line caps, writes a test with a skip marker or no assertion, or leaves a promised method unwritten. A crash also reverts the tree. What survives is committed and pushed through the gate-fix wrappers, and the tree is refreshed so Phase 5 verify runs the new tests. This pass writes no `conformance-done` marker. Condition (3) is decided by the final Phase 5.0 pass alone, and its hold detail ends with `[conformance-fix: <reason>]`. `result.json` records the round under `conformance_fix`. `POSTPLAN_CONFORMANCE_FIX=0` disables it (ADR-0216).
- **Notes round on READY WITH NOTES.** After the round loop, when the final verdict is READY WITH NOTES and every note `fidelity.extract_notes` kept is `pr-copy`, `runner._notes_body_round` runs one body-only pass before the notes are filed. The fix call is one Sonnet `llm.call` with no tools (`fidelity.fix_pr_copy_notes`), so the round edits the PR body only. The runner posts the new body through the same steps the body-only round uses, then calls `fidelity.body_recheck(..., notes=...)`. The findings are the kept `pr-copy` notes. A pass writes the READY verdict file and the run ends READY with no notes filed. A decline restores the prior PR body and files the notes as before, so the verdict never drops below READY WITH NOTES. Any `followup` note among the kept notes skips the round. `result.json` records `fidelity.notes_round.outcome`. The round never enters `MAX_FIDELITY_ROUNDS` and never appends to `rounds`.
- **Phase 5.5 file-fix carve-out (ADR-0204).** Before the remediation fixer spawns, `harness/fidelity_filefix.py` reads the `[BLOCKING]` bullets under the verdict's `## FINDINGS` heading and collects every `.claude/rules/*.md` file they name in a code span (full path, or a basename unique among the PR's changed files) that the PR diff against `origin/master` already touches. `fidelity.remediate` tells the fixer that set. After the commit it re-checks with git: each gate-owning hit must be in the set, be a modification, change at most 20 lines with at most 8 deletions, and keep its frontmatter identical apart from `last_verified`; at most 3 files and 40 lines in total. It then reruns `bin/check-rules-byte-budget`, `bin/check-prose --since=origin/master` and `bin/check-docs --since=origin/master --no-staleness`. Any refusal takes the existing `gate-path-edit` exit with the commit left local. Workflows, `bin/check-*`, `harness/armable.py` and the rest of `LOCAL_GATE_PATH_PREFIXES` never enter the set. The run log records the snapshot as `file-fix carve-out active for <files>` or `inactive (<reason>)`.
- **Phase 5.5 history-shape stop.** On a NOT READY verdict, harness/history_shape.py checks a stacked branch for a merge commit whose non-first parent is on origin/master but not on the base. When it finds one, the round loop records one `history-shape` decision and spawns no fixer. The verdict stays NOT READY, and the next action appears in the run log, in result.json under fidelity.history_shape, and as history-shape= on the RESULT line.
- **Phase 7 re-arm after the fix loop.** When Phase 6.5 held and the fix loop ends with CI green, the harness re-runs the post-pr meta-checks on the current head, deletes the pre-push flag only on rc 0, and re-evaluates the same ArmInputs with (15), (16), (17) and current_tree refreshed. Re-arm is refused when the fix loop moved the head tree, because the review and conformance evidence belongs to the old tree. After that refusal, `_rereview_fidelity_after_ci_fix` re-reviews plan fidelity on the head with `fidelity.re_review` when the passing verdict covered the Phase 6.5 tree, so the only change is the fix loop's own ledger commits. A returned verdict replaces verdict 2 and the sticky is re-posted with a **Re-reviewed tree:** line for the head, so `bin/owner-approve` can arm on the owner's approval without a second post-plan run. An indeterminate re-review leaves the sticky on the old tree and logs `phase7 re-review: indeterminate`; the next run reviews the new head. result.json records the step under `rearm.fidelity_rereview`. Arming is unchanged. The sticky verdict is re-posted before arming and result.json records the outcome under rearm.
- **Phase 7 Meta-checks skip.** When the only actionable red is `Meta checks` (the `All checks settled` aggregate aside), phase 2 recorded meta-check failures, and every failed step in the job's `--log-failed` output runs a `bin/<X>` matching a recorded name, `_ci_fix_loop` spends no ci-fix attempt and no rerun probe. It posts the survivor comment naming the check and returns the red outcome, so nothing arms. A missing or unattributed log, or a second actionable red, runs ci-fix as before. An in-progress log is refetched, and the loop skips the attempt when it never completes. Body checks such as `check-pr-manual-testing` skip in phase 2 and never reach its failure list, so they keep the PR-body proposal flow.
- **Phase 7 settled red.** `watch_live` returns an early red only when `regrace_verdict` finds no pending real check. When a failed job has restarted or rerun, `_ci_fix_loop` re-reads CI once before an attempt and skips the attempt if the job still has not settled. On a `run N is still in progress` refusal the loop reads the job log through the jobs API (`gh api` on `actions/jobs/<id>/logs`). A `job N` refusal, or a failed jobs API read, is refetched every 30 s for at most 300 s per attempt, then the attempt is skipped.
- **Condition (14) marker.** `_record_resolution` in `harness/adapters/gitad.py` appends the resolving HEAD SHA to `/tmp/postplan-conflict-resolved-<key>`, one line per resolution. At the start of every rebase, before `purge_verdict_artifacts`, `_reconcile_conflict_flag` classifies the marker with `classify_conflict_flag` (`harness/armable.py`). A marker whose recorded SHA is still an ancestor of HEAD is carried and keeps the hold. A marker whose every SHA has left the history (a squash or rebase) is stale. The harness deletes it and writes `postplan: conflict flag dropped as stale: <path> (...)` to stderr. An empty marker from the skill or from an older harness is stale only when two witnesses agree: no merge commit in `<base>..HEAD`, and every commit in that range newer than the marker. The base is `origin/master` on the plain rebase path and `pre_base` (`master_sha` or `ibl_base`) on the stacked path. Otherwise it is kept as unknown. A malformed or unreadable marker is kept, and so is any marker when git itself fails. A recorded SHA whose commit object is gone counts as left the history. A rewrite therefore drops an unreviewed resolution's hold. That is accepted, and the stderr line names the dropped SHA. `tests/test_conflict_flag_state.py` pins the classifier and `tests/test_gitad_rebase.py` pins the rebase-start behavior, including the [#3449](https://github.com/a-jay85/IBL5/pull/3449) shape.
- **Local gate auto-fix.** A `local-gate` denial at a commit or push site gets one headless fixer attempt and one retry, once per run (`res.gate_fix` non-empty means the attempt is spent). `harness/gatefix.py` runs `claude-opus-5-5` through `call_tooled` with Read, Grep, Glob, Edit and Write only (no Bash, `max_turns=30`, `timeout=900`), so the fixer can run no git command of its own, and the gate-fix path has no hook bypass. `tests/test_gatefix_no_bypass.py` scans every harness source for one. Its allowlist holds a single line, `core.hooksPath=/dev/null` in `harness/gate_backtest_replay.py`, which keeps hooks from running inside the scratch worktree of the backtest replay. A commit denial is fixed in the same commit and retried once. A push denial gets a separate `chore: auto-fix local pre-push gate denial` commit and one re-push; a dirty tree at a push site skips the fixer. An `adr` denial after the ADR drafter already ran is skipped. The fixer sits outermost, after the ADR drafter and the doc-staleness remediation.
  - **Guard.** A content-hash snapshot is taken before the attempt: a temp-index tree of tracked and untracked files, the bytes of ignored gate files, and the bytes of the out-of-repo roots (`~/.claude/hooks`, `~/.claude/settings*.json`, the git common dir's `hooks` and `config`, and `config.worktree`). Any change under `LOCAL_GATE_PATH_PREFIXES` (the gate-owning prefixes plus the git hooks, `.claude/hooks`, `bin/lib` and the harness itself) or under an out-of-repo root rejects the attempt. A `finally` block puts every changed file back, including on `UsagePause`.
  - **Rules carve-out.** When `bin/check-rules-byte-budget` already fails and a rules `.md` file is in the diff against `origin/master`, the ADR-0184 rules (shrink only, at most one new `*-detail.md` with `paths:`, then the three post checks) apply to that file. That is the only exception to the guard.
  - **Failure.** A rejected, empty or timed-out attempt is reverted and the run fails closed with the original denial (exit 3). A retry that is still denied raises the ORIGINAL error and leaves the fixer's edits in the tree.
  - **Record.** `result.json` carries `gate_fix` (status, model, cost, files, gate class, phase, retry) and `audit.log` carries a `gatefix:` line. A fix whose retry passed adds a `gate-fix` marker block to the PR body. `actions.jsonl` gets no row, because the fixer issues no `gh` mutation and the PR body edit goes through the existing body-edit intent.

- **Plan-hold label.** After the PR opens or updates, a live run syncs the orange `auto-merge-held-by-plan` label (`harness/plan_hold_label.py`). The harness adds it when the plan says `auto_merge: false` and at least one `hold_trigger:` token is owner-held, or no token is listed. Those PRs can never auto-merge without the owner. A plan whose tokens are all reviewer-clearable gets no label, because the second reviewer may clear it. A found plan with no hold loses the label, and a plan-blind run leaves it alone. On a `jsb-port-*` or `jsb-capture-*` branch, the harness also drops the label when the JSB parity lane in arming lifts the hold. That needs at least one `hold_trigger:` token, every token in `trace-pinned`, `golden-snapshot` or `golden-new`, and an `ok` from `harness/parity_lane.py` over the branch's `conformance_files()` against `origin/master`. Any error while the harness reads the lane keeps the label. The label syncs only when phase 2 opens or updates the PR, so a later commit that leaves the lane shows at the next run. Arming checks the lane again on its own.

- **Shadow fields only add holds.** `ArmInputs.reviewer_arming_holds` is the one field fed from the record, through `fidelity.reviewer_arming_holds`. `tests/test_fidelity_shadow.py` asserts that a hold adds condition (21) and leaves every other condition as it was, and that a clear, missing or invalid block changes nothing. On a stacked branch, a MISSING item counts as landed later only when it landed in both the `origin/master` diff and the review-base diff that the Phase 5.5 reviewer judged, so a file only the parent changed keeps the hold. `runner._landed_later_review_inputs` reads the review-base inputs and returns empty inputs on a git error, which keeps every hold. `bench/landed_later_base_corpus_diff.py` replays stored shadow records under both rules.

### Delta re-review (Phase 5.5)

- **When it fires.** A prior full review of the same branch, plan hash and harness `version` ended `READY`, `READY WITH NOTES` or `NOT READY` with no remediation commit. That run left an anchor record at `<state-dir>/<slug>.fidelity-delta.json`. The delta path runs when the sticky's `**Reviewed diff:**` matches the record's last reviewed diff id and the per-file patch-id delta since the anchor passes every limit: at most 200 changed lines, at most 8 files, at most 0.5 of the full diff's changed lines. It also needs no new or removed file, no path outside the plan (lockfiles and the phpstan baseline are exempt), and no gate-surface path (`fidelity.LOCAL_GATE_PATH_PREFIXES`).
- **Anchor reuse.** When every per-file patch-id equals the anchor's and every earlier check passes, no reviewer runs. The harness reuses the anchor verdict if the verdict file on disk is still the anchor's: usable, stamped with the anchor's reviewed tree, and parsing to the same verdict. A NOT READY anchor also needs countable blockers. A rewritten PR body is not re-graded.
- **What the reviewer sees.** Only the delta hunks, the anchor's findings excerpt, and the plan sections that name the touched files plus `## Critical Files`. The packet keys each anchor `[BLOCKING]` line as `[B1]`, `[B2]` and so on. The reviewer writes one line per key, `[B<n>] RESOLVED by <hunk>` or `[B<n>] UNRESOLVED`, and echoes `DELTA-ANCHOR: <run_id>`. The harness discards the reply and runs the full review when a key is missing, out of range or restated both ways, or when an UNRESOLVED key comes with a verdict lighter than `NOT READY`.
- **Chaining.** At most 2 consecutive deltas, each cumulative against the last full anchor. The third run is full. A delta run never becomes an anchor, never seeds carry-forward (log reason `prior-review-delta`), and never enters the review cache (`vet_fidelity`). An anchor reuse never enters the review cache. It leaves the record unchanged unless remediation changed the tree, which clears it.
- **Verdict handling.** Unchanged. A delta `NOT READY` lands in `verdict_1` and blocks arming through condition (12) like a full one.
- **Fail-closed.** Every decline reason in `fidelity_delta.DECLINE_REASONS` logs `phase5.5 fidelity: delta declined (<reason>)` and runs the full reviewer. Nothing is skipped. To force a full review by hand, delete the record file.
- **Audit trail.** The sticky comment gains `**Review kind:** delta (anchor <run_id>; N file(s), x/y changed lines since the last full review)`. The run log line gains `review_kind=delta`. An anchor reuse logs a carried-forward line naming `anchor-per-file-match`, and the sticky and `result.json` name the anchor run under reused-from.
- **Measured basis (2026-10-25).** Across 311 plan-unchanged consecutive packet pairs, 13 % of re-reviews qualify. Eligible packets are 5.3 KB at p50 against a 64 KB median plan.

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
Rung 4 runs one headless Sonnet 5.5 session capped at $5, 25 minutes and 100 turns on the same merge commit (`harness/conflict_fix.py`). It may edit the conflicted files, the branch's own files, and test files master added under `ibl5/tests/`, `bin/test-*` or `tools/postplan-harness/tests/`. The harness amends the merge commit and re-runs the proof. It runs at most once per branch head and master tip. The marker is a `<key>.sonnet-fix.json` file in the harness state dir, `tools/postplan-harness/out/state/`. The session cannot push, commit, fetch, run gh, or move any ref, and a moved ref or HEAD fails the rung. When it ran and the proof still failed, `blocked-ship.txt` adds a `Headless Sonnet fix:` line and the session's summary labelled as untrusted text.

When a rung above the first pass changed the resolution, the conflict report quotes the ladder's trail for that run (`RUNG_FMT` in `harness/conflict_report.py`) in the sticky. The trail stays out of `conflict_fix_summary`, which only a failed ladder sets.

**Pre-merged heads.** `bin/postplan-fix --headless` can rebase the branch onto its base (same resolver) before the harness runs. It passes that base to `harness.premerge record --base`. When it does, it writes `/tmp/postplan-premerged-<key>.json` through `python3 -m harness.premerge record` and records the condition-14 flag for the rebased commit. The harness's own sync is then a no-op. When the manifest's SHA equals HEAD, `_rebase_onto` writes the lost-work PRE patch from the pre-fix head, runs the strict `_prove_tree_equivalent`, and runs the conflict review on the manifest's files. A failed proof raises `rebase-conflict` before any push. If `origin/master` moved after the fix, `_rebase_onto` replays the pre-merged head onto it with `rebase --onto` and reruns the proof against the same pre-fix patch. A passing replay rebinds the manifest and the condition-14 marker to the new HEAD, then runs the conflict review. A replay conflict or a failed proof resets the head to the pre-merged SHA and stops the run without entering the ladder, because the ladder's review would cover only its own files. Rerun `bin/postplan-fix --headless` then.

## Held-unchanged skip

`bin/pr-cycle` Stage 1 skips a PR without calling the fleet when its
newest harness run (ignoring `rebased-held`) ended `shipped-held` on conditions only a human
clears, (1), (3), (7) or (8), the patch-id equals the sticky `**Reviewed diff:**`, and
`python3 -m harness.holdrepeat human-only-eligible` exits **10**. That call reads the hold record
through `load_record`, so a missing or unreadable record, a foreign condition or a stale
fingerprint means the PR runs. `PR_CYCLE_SKIP_HELD_UNCHANGED=0` turns the skip off. A DIRTY or
BLOCKED-CHECK PR is exempt, so `bin/pr-cycle-tick` needs no filter: its retry cap already stops
a second rescue on an unchanged patch-id. A skipped PR stays in the your-turn DM under
`**Skipped (K)**` with the condition names after `waiting on:`. The skip never arms a PR.

The skip also covers the holds that `bin/post-plan-now` declines as owner-only: merge-danger (18) in state `SELF-GOVERNING` or `ONE-WAY`, and a fidelity hold (12) whose blocking findings are all kept `[unplanned-scope]` items. `bin/pr-cycle` lets 12 and 18 through its condition filter, and `human-only-eligible` decides from the record's `hold_kinds`. These PRs show `waiting on: owner approval`. Inside a run, a body-only fix round that leaves only kept `[unplanned-scope]` blockers skips the step 4b re-review and records round outcome `kept-scope-owner-only`.

The repeat DM changes wording for the same set. When a hold repeats and every reason the DM
names is (3), (7) or (8), `_send_hold_repeat_dm` in `runner.py` says the PR is waiting on the
owner's approval, links the PR, and gives no `--force` advice. A repeat that names (13) keeps
the fix-or-force advice. The DM still fires once per recorded hold.

### Text-hold re-check on body edit

A held sticky carries one audit-trail line, `<!-- pr-ready-holds: v1 diff=<patch-id> held=<n>[:<STATE>],... -->`,
written by `fidelity.machine_hold_record` above the verdict marker. `THR_RECORD_RE` in
`bin/lib/text-hold-recheck.sh` parses it, so the two change together. On a PR body edit,
`.github/workflows/text-hold-recheck.yml` dispatches `.github/workflows/text-hold-recheck-run.yml`
on master, which runs `bin/text-hold-recheck` with `CI_PAT`. It arms only when every recorded
hold is (20) or (18) in state `MISSING` or `MALFORMED`, the patch-id still equals `diff=`, the UI
floor passes, and both body checks now pass. A push never re-arms here. A push that changes the
diff changes its patch-id, and `bin/pr-cycle` re-runs full post-plan instead (ADR-0245).

## Rebase-only mode

`bin/pr-cycle` fires a DIRTY PR with `--rebase-only-prs=<N>` when the
PR's last hold record names only conditions (3), (7) and (8), plus (12) or (18) when the record's
`hold_kinds` carries the matching owner-only kind (`12:kept-unplanned-scope`, `18:self-governing`,
`18:one-way`),
and its patch-id still equals the sticky `**Reviewed diff:**`. A bare (12) or (18) without its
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
**0**. It runs no review, fidelity or manual-test call, never posts the sticky verdict and never
arms. A failed proof stops before the push. When the patch-id is unchanged, the run refreshes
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
records `red_ci_attempt_fp` and runs the ci-fix loop alone. It runs no review, fidelity or
manual-test call. After ci-fix it disables auto-merge, whether the loop returned or raised.
`red_ci_rescue.outcome` in `result.json` names the branch: `green`, `signoff-only`,
`unsettled`, `patch-id-changed`, `push-failed`, `marker-failed`, `armed`, `ci-fixed` or
`ci-fix-failed`. Every branch ends with terminal `rebased-held`, and the run never arms.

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
posts the failure comment, sends the crash DM and stops. The re-ask never substitutes a default value, so an
invalid safety verdict can never pass as `{"holds": []}`.

When the last reply is a short message (under 400 characters) that says
`Failed to authenticate` or `OAuth session expired`, the call raises
`llm-auth-expired` with detail `<purpose>: auth-expired: <reply>`.
`call_tooled` raises the same kind on an auth error envelope or a non-JSON auth
reply. The kind is in `_FAIL_CLOSED_KINDS`, so the run ends FAILED with exit 3
and `bin/post-plan-now` sends the blocked-ship DM and stops.
Run `claude`, complete `/login`, and re-run `bin/post-plan-now`. A longer reply
that only quotes those words stays `llm-invalid-output`.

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
