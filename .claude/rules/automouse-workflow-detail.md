---
description: Automouse workflow detail. The plan autonomy contract (stop_condition and evidence frontmatter), the cost ledger columns, environmental stops and attempt refunds, and the delegate effort trial. Companion to automouse-workflow.md; attaches on the same paths.
last_verified: 2026-12-27
paths: "bin/automouse/**"
---

# Automouse Workflow Detail

Companion to `.claude/rules/automouse-workflow.md`.

## Plan frontmatter: the autonomy contract

Two **optional** line-1 fields let a plan declare *when it is done*, so `/post-plan` can hold a PR whose deliverable never landed. They are a **unit**: **both or neither**. Exactly one is a `bin/check-plan` `[K]` violation.

**`stop_condition:`** is a closed enum. Any other value, **including empty**, is rejected.

- `tests-green`: holds unless Phase 5 status is `pass` (`fail`, `skipped` and *no status recorded* all fail).
- `evidence-present`: no executable track (docs / tooling-only). Done when the declared artifacts are in the diff. No run-outcome check.

**`evidence:`** is a **single line** (not a YAML block list) of comma-separated repo-relative path tokens. Surrounding whitespace is ignored. It needs **one token minimum**, and each token must appear in the PR's changed-file list at post-plan time. Name the **deliverable artifacts**, never Verification Matrix rows.

**Neither field grants merge authority.** An unmet contract only **adds** a hold; a satisfied one never arms a PR. A plan carries no merge verdict. An important slim-review finding or a degraded seat leaves the PR unarmed and held for the owner (ADR-0328). Once armed, only required checks, plus human-signoff on UI diffs, hold a PR.

**Malformed values fail at authoring time**, before a run is spent. `bin/check-plan` `[K]` names the specific defect. Unknown keys stay **silently ignored**. This adds two *recognised* keys and no reject-unknown-key rule.

```yaml
stop_condition: tests-green
evidence: bin/lib/plan-autonomy-contract, bin/test-check-plan
```

Every parser is **line-1-anchored** (frontmatter only, to the closing `---`), so the example above never self-selects. Enforced by `bin/lib/plan-autonomy-contract`, `bin/check-plan` `[K]`, `/post-plan` Phase 5.0.

## Cost ledger columns

**Writers and null-cost rows.** `bin/automouse/run` writes one JSON object per priced phase; `bin/automouse/backfill-costs` fills history. The weekly aggregate reads the sidecar. A phase the usage gate paused before it started writes no row in either file. A phase that ran without cost data keeps its `?` row. The weekly aggregate drops a null-cost `unknown` row when a priced row shares its date, plan and phase, so sidecars written before the skip still count right.

**Recomputed vs. harness cost.** The harness `result` event undercounts: it sums only the top-level `usage` of the main transcript, missing `usage.iterations[]` entries and all subagent transcripts. `bin/lib/automouse-pricer` recomputes from transcripts after the phase exits, because subagent transcripts are still flushing when `result` fires.

**Prov column:** `recomputed` (no anomaly flagged), `recomputed-anomalous` (>$0.01 below harness or duration mismatch), `unknown` (no transcript, e.g. aged out after ~30 days; harness figure kept), `harness-ledger` (harness's `result.json` usage ledger; harness-only runs exiting 0 or 3).

**`peak_ctx`:** main transcript occupancy over `usage.iterations[]` (top-level `usage` sums them), excluding side-call iterations and sub-agents; pre-2026-08-26 rows read high. Reported cost is a floor: compaction surcharge is separate, a `low–high` range in "Surcharge est ($)" for recomputed(-anomalous) rows with a compaction, else an em-dash (—).

## Post-plan exit 76: GitHub unreachable

When the post-plan harness cannot reach GitHub, it stops with kind `remote-unreachable` and exit 76. A failed `git fetch`, `push`, `ls-remote` or `pull` raises it once netretry gives up on an outage shape (publickey, DNS, timeout, HTTP 5xx). `bin/lib/branch-base.sh` raises it by returning 2 when a base lookup could not ask GitHub. `bin/post-plan-now` passes 76 through. `bin/automouse/run` treats 76 as environmental at any duration. It refunds the attempt, writes the env-stop report and stops the loop with the plan still queued, so the next run claims it first. A base that origin reports absent, a rebase conflict and a local gate denial still exit 3 and move the plan to skipped/.

## Post-plan exit 14: detached HEAD

Exit 14 means the worktree is on a detached HEAD, for example mid-rebase. The loop moves the plan to `skipped/`, writes a report, keeps the worktree, and starts the next plan. The spawn passes `--allow-test-only`, so the exit 5 refusal for an open PR with test-only changes cannot reach the loop.

## Orphan watcher reaping

A heartbeat watcher exits on its next tick once its run's pid is gone. Older orphans are reaped only when user-owned, PPID 1, running `bin/automouse/run` under bash, with a direct `sleep 60` child and no live `.heartbeat-<pid>-*` file naming their pid or pgid. `SINGLE_PLAN` runs skip self-heal. Tests: `bin/test-automouse-env-breaker`, `bin/test-automouse-self-heal`.

## Effort trial for delegates

`AUTOMOUSE_DELEGATE_EFFORT_TRIAL` turns on an opt-in trial for `### Delegate` packets. It is off by default. Unset or empty leaves the impl prompt byte-identical to a run without the knob, and `bin/test-automouse-escalation` pins that.

| Value | What the impl session does |
|---|---|
| `low-first` | First attempt at effort low. A packet whose check fails or cannot run gets one fresh attempt at effort high. |
| `control` | First attempt at effort high, set explicitly. Checks run and are logged. No retry. |
| `ab` | `bin/automouse/run` picks `low-first` or `control` per plan from the `cksum` parity of the plan name. |
| any other value | Logged as ignored in the run log. The trial stays off. |

The check is the packet's own `**Self-verify:**` command. The impl session runs it in the foreground after every delegate in the batch has reported, and its exit code decides the retry. A failed first attempt's diff stays in the tree and the retry rewrites it.

**Starting it.** Set the variable on the job that launches `bin/automouse/run`. For launchd: add `AUTOMOUSE_DELEGATE_EFFORT_TRIAL` with value `ab` to the `EnvironmentVariables` dict of `~/Library/LaunchAgents/com.ibl5.automouse.plist`, then reload it with `launchctl bootout` and `launchctl bootstrap`. For a T3 scheduled task or a one-off run, prefix the command: `AUTOMOUSE_DELEGATE_EFFORT_TRIAL=ab bin/automouse/run`. `run` hands the arm to the impl session on a trailing `DELEGATE_EFFORT_TRIAL=<arm>` prompt line.

**Inherited effort.** Today's delegates pass no `effort`. A surface with no flag takes the CLI default for its model. Captures on Opus 5.5 showed a `medium` default that the user `effortLevel` in `~/.claude/settings.json` did not change (see § Effort in `agent-tiering-fable.md`). Both the default and the `effortLevel` behaviour are unconfirmed on Opus 5.6 and Sonnet 5.6. Today's delegates may run at medium. No delegate transcript records an effort field, so the inherited level could not be confirmed. The `control` arm passes high explicitly, so its baseline means all-high whatever inheritance does.

**Log.** Each attempt is one row in `<nightly>/logs/<plan>.delegate-attempts.jsonl`, written by `bin/measure-delegate-cost --record-attempt`. The fields are `plan`, `phase`, `arm`, `attempt`, `effort`, `check_exit`, `check_result` and `ts`. The nightly dir sits outside the repo. `archive_stale logs` moves old files to `logs.archive/` with the cost ledger, and the reader reads both.

**Keep or revert.** Run `bin/measure-delegate-cost --trial`, adding `--json` for machine output. It prints `INSUFFICIENT` until each arm has at least 30 plans and 100 packets. A plan with any `inherited` attempt is left out of its arm. Past that floor it prints `KEEP` only when the `low-first` final packet pass rate is at least the `control` rate and the `low-first` median cost per completed plan is lower. Otherwise it prints `REVERT`. On `REVERT`, unset the variable. On `KEEP`, flipping the default is a separate plan.

## Environmental stops and attempt refunds

Each stop writes a `YYYY-MM-DD-env-stop-<slug>.md` report. Post-plan exit 76 (GitHub unreachable) counts at any duration. The watchdog stall threshold is **30 min, not 10**, because an asynchronous `Agent` delegate emits nothing on the parent's stream while it works. A deliberate impl disposition (to `done/` or `skipped/`) is an outcome; the loop continues. A `bin/wt-new` failure is a counted attempt; the agent drops `<plan>.wt-fail` and the loop defers the plan. A plan defect at impl Step 6.7 (matrix rows that cannot be realised) ends the plan after one attempt. The agent writes `<plan>.plan-defect` (line 1 a fixed marker, then the failing rows) only when no test or lint run is red and the stop is not the time budget. The loop then moves the plan to `skipped/` with a `skipped-<slug>` report naming the rows. A `DIVERGED-CONFLICT` or `DIVERGED-DIRTY` verdict from `bin/wt-sync-tick --only` sends the plan to `skipped/` after one claim, burns no attempt, and keeps the worktree. A held queue lock leaves the attempt counted, so `MAX_ATTEMPTS` bounds the re-claims. A garbled or absent marker keeps the normal retries. A `cannot resume into worktree` refusal retries once with the worktree path; a second counts and defers. `MAX_ATTEMPTS` bounds retries. A wall-clock cap-timeout is refunded like a transient failure, but only a bounded number of times per plan, and does not break the loop. Exact signatures, thresholds and refund limits: `should_impl_env_stop()`, `impl_cap_timeout()`, `should_refund_cap_timeout()`. Locked by `bin/test-automouse-env-breaker`, `bin/test-automouse-impl-cap-timeout` and `bin/test-automouse-repeat-failure`.

A model refusal is not an environmental stop. The run moves the plan to `skipped/` after one try, writes a report headed `# Model refused:`, and goes on to the next plan. The verdict comes from the `.refusal-<pid>-<phase>` side file. A `model_refusal_fallback` event never skips a plan. The post-plan harness raises `llm-refusal`, exits 1 and does not re-ask. Under automouse a refused ship step skips the plan only when the branch has no open or merged PR. With an open PR the plan keeps the normal PR handling, and the run writes a `<date>-refused-<slug>.md` report. A failed PR lookup leaves the plan queued. A refusal after impl has written its handoff counts as success. By hand, reword the plan and run the `cd … && bin/post-plan-now --plan …` command in the report.

## Post-plan cap-kill hold

Post-plan uses `postplan_cap_timeout()` (classifies 124/137/143 against `REMAINING_SECS`) and `should_hold_postplan_disposal()`: a cap-killed OPEN PR whose review verdict predates the run is held in `queue/`; `notify_postplan_hold()` DMs the PR URL. Locked by `bin/test-automouse-postplan-disposition`.

## Skip fixer

After a run ends, `launch_skip_fixers` in `bin/automouse/run` submits one detached launchd job for each plan the run skipped that has a fresh report and no staleness marker. The job runs `bin/automouse/skip-fixer <slug>`. `bin/automouse/skip-classify` sorts the report into a class. Class a is the owner's call and is the default, and its job posts the "needs you" note. Class b is a plan defect, such as a matrix row with no realised check, and only class b starts an Opus session. Class c is the environment, and its job only logs. Decision: `ibl5/docs/decisions/0299-automouse-skip-fixer.md`.

Every fixer fix ships as a PR that merges on green CI like any other PR (ADR-0323). The wrapper owns every gate, the commit and the ship call. The Opus session edits a work copy of the plan under the run dir, plus the test files its scope allows. The live plan stays untouched until the install.

1. After the session, the wrapper runs the matrix realiser, plan conformance and `bin/check-plan` from the main checkout.
2. It installs the copy with one rename and calls `bin/post-plan-now --auto --plan <plan>`.

Each exit before the ship call takes the fixer commit off the branch and puts the original plan back. When the ship call refuses or pauses, the commit and the installed plan both stay. The wrapper then stops the worktree stack, except on exit 6 (another run holds it) and exit 75 (replayed later).

The wrapper fails the fix when the session changed the main checkout: tracked or untracked content, a HEAD move outside `origin/master`, a git hook or the local git config.

Limits:

- **Run lock.** `skip-fixer/run.lock` allows one fixer at a time.
- **Supersede stamp.** The skipped link's mtime at launch. A moved stamp means a newer skip or a requeue owns the plan, so the fix does not ship. Editing the plan does not move the stamp. An edit to the live plan during the run fails the fix: the original bytes go back and the edit is saved as `plan.moved.md` in the run dir.
- **Attempt cap.** `bin/automouse/run` launches at most two fixers per slug. A hand run of `skip-fixer` has no cap.
- **Dead-fixer sweep.** `sweep_dead_fixers` in `bin/automouse/run` posts to the owner when a fixer claim is older than 2 hours with no outcome.
- **Usage pause.** A fixer drains or stops in the usage-gate zone. `bin/post-plan-now` exit 75 means paused, and the wrapper posts nothing.
- **Owner posts.** A class a skip, a failed gate and an `UNSURE` verdict each post once. `send_skip_errors` leaves a skip out of its batch post when a fixer owns it.

Switch: `AUTOMOUSE_SKIP_FIXER=0` turns the launcher off, `dry` only logs the launch command, `on` is the default. Preview what one fixer would do with `bin/automouse/skip-fixer --dry-run <slug>`. A live launch needs `NIGHTLY_DIR` to equal the account's real dir, set through `SKIP_FIXER_ACCOUNT_HOME`. Tests: `bin/test-automouse-skip-fixer`.

A refusal report carries the owner-hold line, so no fixer starts.
