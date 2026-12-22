# bin/automouse/ — nightly autonomous implementation pipeline

Operational scripts for the **automouse** unattended workflow (ADR-0007). These
were moved out of a flat `bin/automouse-*` prefix into this directory; the
`automouse-` prefix is stripped because the directory name already provides the
context (same convention as `bin/lib/db-helpers.sh`).

## Data flow

```
queue/ ──► run ──► (per plan) claude -p impl  ──► handoff/<plan>.json
  ▲          │                 bin/post-plan-now --foreground ──► PR
  │          │                 (harness-first; Sonnet /post-plan fallback)
  │          └─► self-heal (top of run: requeue plans that now pass staleness)
queue ◄──── queue-reorder-ui (browser drag-reorder UI, writes queue order)
```

When `bin/plan-now` queues a plan from a `--kick` call, or a JSB parity port plan (slug `jsb-port-pl-<n>`), it starts `bin/automouse/run plan <slug>` right away under its own launchd label. `/plan-prompt` passes `--kick`, and automated callers such as `/reset-ready` and `/burndown` do not. It skips that start while automouse is disarmed, and the plan then waits for the next run. A parity port plan also skips while another runner is live. A `--kick` plan starts beside any live runner. Each run claims a plan through its own `queue/<plan>.md.lock`, so two runs never take the same plan. A `--kick` plan joins the queue with `queue add --front`: it goes ahead of every waiting plan, and running plans keep their entry names, so `bin/fleet-status` lists it near the top. Parity port plans append last.

## Scripts

| Script | Role |
|--------|------|
| `run` | Outer loop. Drains the queue, fires two `claude -p` invocations per plan (implementation, then post-plan review), manages logs/heartbeat, and schedules one-shot launchd runs (`run schedule "…"`, where a bare time already passed today means tomorrow) or temporary disarms with automatic re-enabling (`run disarm-tonight`, `run disarm-until "[YYYY-MM-DD] HH:MM [TZ]"`, with the same bare-time rule). Takes no argument or one of `plan <slug>`, `schedule`, `disarm-tonight`, `disarm-until`, `--resume-paused <sid>`, `--help`; anything else exits 2 before any side effect, so `run status` cannot start a real run. Holds the `SELF` absolute-path pin used to generate one-shot plists (ADR-0092). Validates each plan's `impl_model` **before** incrementing the attempt counter, disposing an unusable one to `skipped/` with a report so a typo never burns a retry. A plan's own `impl_minutes:` (60..180, `../lib/plan-impl-minutes`) raises that plan's impl cap above the 1h default; it defers to the next run, with no attempt burned, when less than its cap is left. |
| `queue` | Add/remove/list/requeue/reorder plans in the nightly queue. Enforces the `impl_model` ↔ Verification-Matrix consistency backstop via `../lib/plan-model-consistency`. Then runs the full `../check-plan` and refuses a failing plan; `--force` queues it anyway and writes a `.force-override` sidecar plus a line in `force-overrides.log`. `add <slug>` is a synonym of the bare form. `status` prints one next-action line per skipped, failed, paused, held, or forced plan. The listing's MODEL column is wide enough to render full model ids (`claude-sonnet-5-6`) unclipped. `ice <slug>…` (or `ice --all-except <slug>…`) parks queued plans in `icebox/` with their sidecars, `thaw` appends them back in order, and `icebox` lists them. `../usage-gate-coordinator` thaws the icebox by itself at the weekly usage reset, or when weekly use drops under 5%. `../fleet-status` shows the icebox under the queue. |
| `queue-reorder-ui` | Local browser UI to drag-reorder the queue; shells out to `queue reorder` and `../lib/automouse-reorder-router.php`. Also launched by the `reorder` link on `bin/fleet-status`'s queue header. |
| `self-heal` | Top-of-run recovery. Requeues plans skipped by the staleness gate that now pass `../check-plan-staleness` (only those carrying a `.md.staleness` sidecar marker). Moves a skipped plan whose branch has a merged PR to `done/`. |
| `skip-classify` | Reads a skip report and prints `CLASS=<a\|b\|c> RULE=<rule> CAUSE=<text>`. Class a is the owner's call and is the default. Class b is a plan defect the skip fixer may try. Rule `plan-mutation` is class b: the code is built and pushed and only an executable mutation row failed, read from a `PLAN-MUTATION-DEFECT:` line or from older report prose. Class c is the environment and is only reported. |
| `skip-fixer` | Wrapper that `run` launches as a detached launchd job for each skipped plan after the run ends. Class a posts to the owner, unless the plan's whole change is already on jsb-native main, in which case the wrapper moves the plan to `done/` and posts nothing. Class c only logs, and class b gets an Opus session that edits a work copy of the plan. The wrapper owns the run lock, the gates (matrix realiser, conformance, `../check-plan`), the commit and the `../post-plan-now --auto --plan` call. For rule `plan-mutation` the session may rewrite only the `match:`/`replace:` lines of the reported rows' mutation blocks, `../lib/plan-mutation-defect.sh` enforces that, and the PR merges on green CI. A BASELINE-FAILED row goes to the owner without a session. `run` caps launches at two per slug. `AUTOMOUSE_SKIP_FIXER=0` turns the launcher off, `dry` only logs the launch command. Decision: ADR-0299. |
| `prompt-skip-fixer` | The prompt text the skip fixer's Opus session reads. |
| `fixtures/` | Test inputs for the skip classifier (`skip-reports/`). |
| `prompt-impl` | The implementation-phase prompt text fed to `claude -p`. |
| `prompt-postplan` | The post-plan-phase prompt text (no longer invoked directly by the runner — `bin/post-plan-now --foreground` is invoked instead). |

`bin/test-automouse-*` (still in `bin/`, NOT here) are the test harnesses for these
scripts — they are tests, not operational pipeline members, and CI references them
by their `bin/test-automouse-*` paths.

## Loop-side terminal disposition

`bin/automouse/run` no longer depends on the post-plan agent's prose to learn that a
plan is finished. At two points it asks git-forge directly whether the plan's branch
already carries an **OPEN or MERGED** pull request, and if so it performs the
disposition itself: move the plan symlink `queue/` → `done/`, delete the handoff JSON,
clear the `.attempts` / `.failure` / `.cap-refunds` sidecars, and write
`reports/YYYY-MM-DD-done-<slug>.md` if the agent did not write one.

**An open PR counts as done.** `/post-plan` always opens the PR. It arms auto-merge unless the slim review seat holds the PR (ADR-0328). An important finding or a degraded seat leaves the PR unarmed and held for the owner. Once armed, only required checks, plus human-signoff on UI diffs, hold a merge, so a PR waiting on either is the pipeline's *normal* terminal state and never a failure. Agents that read "waiting" as "not success" used to leave
the plan in `queue/`, where it was re-claimed and re-post-planned on every iteration.
Creating the handoff seeds the attempt counter at 1, so the impl run's post-plan is
attempt 1 and a plan whose post-plan keeps failing gets at most `MAX_ATTEMPTS`
post-plan runs before the claim-time cap moves it to `skipped/`. A PR waiting on checks is a
success, so the loop-side check files it to `done/` before it burns those attempts.

The two check points:

| When | Condition | Effect |
|------|-----------|--------|
| **Claim time**, before the attempt counter increments | branch has a MERGED PR, or no handoff to resume **and** an OPEN PR. A merged PR wins over a leftover handoff: a paused post-plan that resumed and merged under `post-plan-now` leaves its handoff and lock behind | dispose to `done/`, release the lock, `continue`. Spends zero `claude -p` calls and burns zero attempts |
| **After post-plan exits**, only if the environmental breaker did not trip | plan still in `queue/` **and** branch has an OPEN/MERGED PR | dispose to `done/`, then fall through to the normal lock release and between-plans canary |

**Fail-closed.** Only a positive OPEN/MERGED answer triggers a disposition. A forge
error (auth, network, rate limit), no PR for the branch, or a CLOSED-only match all
fall through to the existing behaviour: the plan stays in `queue/` and retries as
before. The branch is taken from the handoff JSON's `branch` field when present and
derived from the plan slug otherwise; a wrong guess finds no PR and is therefore safe.

**The environmental breaker keeps precedence.** A usage-limit or auth exit still
refunds the attempt, writes an `env-stop` report, and stops the run — it is never
re-read as "done". The disposition check runs strictly after the breaker's `break`,
and `bin/test-automouse-postplan-disposition` asserts that ordering statically so the
guarantee cannot be refactored away.

Locked by `bin/test-automouse-postplan-disposition`; the agent-facing statement of the
same three outcomes lives in `bin/automouse/prompt-postplan` Step 4.

## launchd PATH: Homebrew bash first

Every repo script starts with `#!/usr/bin/env bash` and a guard that exits 2 under bash older than 4. launchd's default PATH (`/usr/bin:/bin:/usr/sbin:/sbin`) finds macOS `/bin/bash` 3.2, so `~/Library/LaunchAgents/com.ibl5.automouse.plist` must carry this dict. No repo script writes that plist, so this README is its source:

```xml
<key>EnvironmentVariables</key>
<dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
</dict>
```

The value matches `LSCHED_JOB_PATH` in `bin/lib/launchd-sched.sh`. Launchers that start a `/bin/bash -lc` login shell get their PATH from `~/.bash_profile`, so that file must run `brew shellenv`. `ljob_job_path` puts `/usr/local/bin` early, so keep `/usr/local/bin/bash` absent or at version 4 or newer. To add it to an installed plist:

```bash
P=~/Library/LaunchAgents/com.ibl5.automouse.plist
plutil -extract EnvironmentVariables raw "$P" >/dev/null 2>&1 \
  || plutil -insert EnvironmentVariables -dictionary "$P"
plutil -replace EnvironmentVariables.PATH \
  -string '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin' "$P"
plutil -lint "$P"
```

Reload the job with `launchctl bootout` and `launchctl bootstrap` only when no automouse run is live.

## Host-state runbook — REQUIRED after this rename merges

The rename from `bin/automouse-run` to `bin/automouse/run` touches **live host
state that lives outside the repo** and that the *running* pipeline reads. CI
cannot reach it, and the implementation run **deliberately did NOT touch it** —
repointing it before master carries the new path would brick the next nightly run
(and unloading the launchd job would SIGTERM the very run doing the work). Do these
steps **by hand on the Mac host, after this PR is merged to master and pulled**:

1. **Repoint the launchd ProgramArguments** in
   `~/Library/LaunchAgents/com.ibl5.automouse.plist` (ADR-0285). Set the array
   to `/bin/bash`, `-c`, `exec "$0" "$@"`, `<abs path>/bin/automouse/run`, and
   delete any `Program` key. The old path was `…/bin/automouse-run`.
2. **Reload the daemon** so it reads the new path:
   ```bash
   launchctl unload ~/Library/LaunchAgents/com.ibl5.automouse.plist
   launchctl load   ~/Library/LaunchAgents/com.ibl5.automouse.plist
   launchctl list com.ibl5.automouse    # confirm it resolves & is loaded
   ```
3. **Purge any live one-shot plists** still embedding the old path, then reschedule
   if desired:
   ```bash
   grep -l "bin/automouse-run" ~/Library/LaunchAgents/*.plist 2>/dev/null \
     | while read -r p; do launchctl unload "$p"; rm "$p"; done
   ```
4. ~~**Sweep `~/.claude/hooks/`**~~ — **already done (2026-08-09), before merge.**
   The three stale mentions (`bash-guard.sh` and `plans-write-guard.sh` deny-message
   text, `subagent-persist-gate.py` comment) were pure prose, so correcting them early
   could not break a running pipeline. These files live outside the repo, so the fix is
   **not** in this PR's diff and is **not** covered by CI or by a revert of this PR.
   Re-check (expect zero output):
   ```bash
   grep -rl "bin/automouse-run\|bin/automouse-queue\|bin/automouse-self-heal" \
     ~/.claude/hooks/
   ```

Until step 2 is done and verified, the nightly pipeline still runs from the old
main-checkout path. That is why this PR needs human merge + host verification.

## Branch names (`branch-slug`)

`bin/automouse/branch-slug pick <candidate> <plan-id>` picks the branch for one plan at impl Step 4. It skips any name that has a PR in any state, an origin branch, a local branch or a worktree, unless the local branch records this plan in `branch.<slug>.automousePlan`. `claim` writes that record right after `bin/wt-new`. A failed GitHub or git probe exits 1, and the impl run then drops its `.wt-fail` sentinel. Tests: cases b1 to b17 in `bin/test-automouse-postplan-disposition`.
