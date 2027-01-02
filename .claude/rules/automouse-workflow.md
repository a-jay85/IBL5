---
description: Automouse autonomous workflow (formerly "nightly") — launchd fires claude -p on a recurring schedule, running an implementation agent and then the compiled post-plan harness for each plan, with time guards and incremental checkpoints.
last_verified: 2027-01-01
paths: "bin/automouse/**"
---

# Automouse Autonomous Workflow

> **"Automouse" (formerly "nightly") is the autonomous plan-execution machinery (`bin/automouse/*`, this rule).** Either term means **`bin/automouse/run` fired by launchd**, draining the queue built by `bin/automouse/queue`. It is not a generic scheduler, so do not hunt through `cron`, `/schedule`, or `CronCreate`.

A headless `claude -p` process runs on a recurring schedule via macOS `launchd`. It loops through queued plans, with one `claude -p` implementation run per plan and then the compiled post-plan harness, until the queue is empty or the time guard is exceeded. `bin/automouse/run plan <slug>` runs one named plan with the same guards, then stops.

## Quick Reference

| Action | Command |
|--------|---------|
| Queue a plan (`bin/check-plan` must pass; `--force` overrides, logged; `--front` puts it ahead of every waiting plan) | `bin/automouse/queue [add] <slug> [--force] [--front]` |
| Show queue | `bin/automouse/queue` (no args) |
| Triage skipped/failed/paused/held/forced plans | `bin/automouse/queue status` |
| Remove a plan from queue | `bin/automouse/queue remove <slug>` |
| Reorder / dispose | `queue reorder <slug>…` · `queue dispose <slug> <done\|skipped>` |
| Check morning results | `ls ~/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/automouse/reports/` |
| Cancel the next run | `rm ~/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/automouse/queue/*.md` |
| Schedule a one-shot run | `bin/automouse/run schedule "2026-05-28 20:00 PDT"` (self-cleaning; date defaults to the next such time; TZ to local) |
| Run one plan (one-off, foreground) | `bin/automouse/run plan <slug>` (impl + post-plan for one plan, then stops; auto-queues if absent, rest of queue untouched) |
| Pause tonight's run (auto re-enables) | `bin/automouse/run disarm-tonight` (re-arms ~1 h after the skipped run; a manual `launchctl unload` stays off until re-armed by hand) |
| Pause until a given time | `bin/automouse/run disarm-until "2026-08-20 09:00 PDT"` (re-arms at the given time; a bare time already passed today means tomorrow; same caveat) |
| Disable the automouse job | `launchctl unload ~/Library/LaunchAgents/com.ibl5.automouse.plist` |
| Re-enable the automouse job | `launchctl load ~/Library/LaunchAgents/com.ibl5.automouse.plist` |
| Force-trigger now | `launchctl start com.ibl5.automouse` |
| Requeue skipped plans | `bin/automouse/queue requeue` |
| Skip the between-plans master canary | `AUTOMOUSE_SKIP_CANARY=1 bin/automouse/run` |
| Self-heal staleness-FP skips | `bin/automouse/self-heal` |
| Preview self-heal (no changes) | `bin/automouse/self-heal --dry-run` |
| Check today's logs (all runners) | `cat ~/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/automouse/logs/$(date +%Y-%m-%d)*.log` |
| Today's logs, newest first (suffix = runner pid) | `ls -t ~/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/automouse/logs/$(date +%Y-%m-%d)-*.log` |

### Disarm ordering and safety

Arm-before-disarm: `disarm-tonight` and `disarm-until` bootstrap the re-arm launchd agent before unloading the recurring job (failure keeps the pipeline running). Both refuse to act while a run is in flight. Breadcrumb: `~/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/automouse/.disarmed-until`. Repeated disarms evict prior `com.ibl5.automouse-rearm-*` agents first.

## Directory Layout

```
~/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/automouse/
  queue/    NNN-<slug>.md symlinks to ~/claude-plans/ (run order below)
  done/     symlinks moved here after success, or when the impl agent finds the plan
            already merged under a prior PR
  skipped/  symlinks moved here when skipped (ambiguity/errors/poison-pill);
            a sibling <plan>.md.staleness marker tags a *staleness* skip (read by bin/automouse/self-heal)
  handoff/  JSON files bridging state from implementation to the post-plan step
  reports/  per-run markdown reports (YYYY-MM-DD-{done|skipped|env-stop|no-queue|error}-<slug>.md
            and YYYY-MM-DD-canary-park.md, slug-less, written at a plan boundary when the
            master health check fails); plus YYYY-MM-DD-costs.md (per-phase cost roll-up)
  logs/     claude -p output logs + launchd stdout/stderr
  force-overrides.log  one line per `queue --force` add
  *.archive/  startup archival: logs/reports/done/skipped entries idle >7 days are
              moved here (logs.archive/, reports.archive/, …) at run launch
```

### Cost accounting and the sidecar ledger

Each phase's cost lands in `reports/YYYY-MM-DD-costs.md` and the sidecar ledger `logs/YYYY-MM-DD.costs.jsonl`. Writers, backfill, null-cost rows, the Prov column and `peak_ctx`: `.claude/rules/automouse-workflow-detail.md` § Cost ledger columns.

### Effort trial for delegates

`AUTOMOUSE_DELEGATE_EFFORT_TRIAL` is an opt-in knob (`low-first`, `control`, or `ab`; unset or empty = off) for `### Delegate` packets. Values, start, log fields and keep-or-revert: `.claude/rules/automouse-workflow-detail.md` § Effort trial for delegates.

### Skip fixer

After a run, `bin/automouse/skip-classify` sorts each skip. A plan defect with a mechanical fix (class b) goes to `bin/automouse/skip-fixer`, which edits a plan copy, gates it and ships it as a PR that merges on green CI. Everything else goes to the owner as before. Off switch `AUTOMOUSE_SKIP_FIXER=0`. Gates, limits and tests: `.claude/rules/automouse-workflow-detail.md` § Skip fixer.

### Startup archival

At launch, `bin/automouse/run` moves any `logs/`, `reports/`, `done/`, or `skipped/` entry untouched for more than `NIGHTLY_ARCHIVE_AGE_DAYS` (default **7**) into `<dir>.archive/`. Symlinks are judged by their *own* mtime and still resolve after the move. `queue/` and `handoff/` are never touched. An archival error never aborts the run.

**Run order is the entry's `NNN-` prefix** (`queue_entries`, `bin/lib/automouse-queue-order.sh`).
Editing a plan never moves it. Enqueue appends +10; `reorder`/`renumber` rename to 010,
020, …. `normalize_queue` prefixes legacy bare entries once (old mtime order). Move
entries only via `queue dispose` (drops the prefix): `done/`, `skipped/`, locks and
sidecars use `<slug>.md`.

### Self-heal

Before the startup archival block, `bin/automouse/run` freshens local master (`git fetch` +
`merge --ff-only`); the same refresh runs at each plan boundary while plans remain queued (the
between-plans master canary). Then it runs `bin/automouse/self-heal`, a non-fatal step that
scans `skipped/`:

- **Heal** — a plan carrying a `<plan>.md.staleness` marker (skipped by the staleness gate, not
  for ambiguity / poison-pill; already-merged plans land in `done/`) is re-checked with
  `bin/check-plan-staleness`. If it passes, `bin/automouse/queue` requeues it and evicts its
  sidecars (a plan failing `bin/check-plan` stays in `skipped/`).
- **Reap** — a symlink whose plan file left `~/claude-plans` is deleted with its sidecars and
  named in the output. Runs before the marker gate, so a dead entry is reaped whatever the
  skip reason, and never requeues.
- **Merged sweep.** A plan whose branch has a merged PR moves to `done/` with its sidecars and
  handoff removed, whatever the skip reason. This catches a plan shipped by hand after automouse
  skipped it. The branch is the handoff's `branch`, else the slug. A `gh` error leaves it in `skipped/`.
- **Orphan watchers.** Reap rules: `.claude/rules/automouse-workflow-detail.md` § Orphan watcher reaping.
- **Dead-run files.** A `.heartbeat-<pid>-*` or `.cmdpid-<pid>-*` file whose pid is dead is deleted. A SIGKILLed run leaves these behind. `bin/fleet-status` counts only the `.heartbeat-*` files as stale heartbeats. A live pid keeps its files.

`--dry-run` previews all five without acting; the summary counts healed / still-stale / reaped / merged, orphan watchers reaped / spared, and dead-run files removed.

## How It Works

1. **Daytime:** Work with Claude in plan mode. After approval, queue the plan: `bin/automouse/queue <slug>`. It refuses a plan failing `bin/check-plan`; `--force` skips it (`<plan>.md.force-override`, logged). `impl_model` gates still apply.
2. **On schedule:** `launchd` fires `bin/automouse/run`
3. **Loop:** For each queued plan (oldest first), `bin/automouse/run` runs these steps in order:
   - **Implementation agent** (`bin/automouse/prompt-impl`): creates worktree, implements the plan, makes checkpoint commits, runs a pre-handoff conformance check (Step 6.6), a rubric self-review plus deleted-guard check (Step 6.8), writes a handoff file. Model per-plan via `impl_model:` (six values: `sonnet`/`claude-sonnet-5-6` → Sonnet (legacy: `claude-sonnet-5-5`, `claude-sonnet-4-6`), `haiku`/`claude-haiku-5-5` (legacy `claude-haiku-4-5`) → Haiku, `opus`/`claude-opus-5-6` (legacy: `claude-opus-5-5`) or absent → Opus; validated by `bin/lib/plan-impl-model`; other values rejected before the counter). Declare `sonnet` when the design is resolved and every behavior-changing step has a machine-checkable row. A plan whose only Opus reason is Truly-manual rows may also run on `sonnet` when it declares `manual_judge: opus`. Post-plan runs `bin/post-plan-now` (the compiled harness only; ADR-0284).
   - **Opus judge** (`bin/automouse/prompt-judge`; runs for a plan declaring `manual_judge: opus`, and for a non-Opus plan carrying a Truly-manual row): the runner spawns a read-only `claude -p --model claude-opus-5-6` in the worktree. It rules on rows tagged `opus-judge:` and reviews the final diff. A pass lets post-plan fire. Any other outcome, including a crash or a missing marker, moves the plan to `skipped/` with a `skipped-<slug>` report. The judge never ticks a row and never releases a merge hold. Decision: ADR 0221.
   - **Post-plan** (`bin/post-plan-now --foreground`, run in the handoff's worktree): runs the compiled harness (review seat, PR, CI watch, auto-merge arming). The harness writes no completion report. When the branch has an OPEN or MERGED PR, `dispose_plan_done` in `bin/automouse/run` moves the plan to `done/` and writes the report if none exists. The post-plan cap-kill hold (see Guards) keeps the plan queued instead.
4. **Guards:** The loop stops when the queue is empty or ~4h45m have elapsed. Plans that fail 3 times (after genuine, full-length attempts) are moved to `skipped/` as poison pills. Post-plan starts only when at least 40 minutes (`MIN_PP_SECS`) of that budget remain; otherwise the run defers it to the next run with the handoff kept, and the deferral does not count as a failed attempt.
   - Environmental failures stop the run cleanly. A usage/rate limit, auth error, or any transient that kills an agent refunds the attempt and breaks the loop, leaving the **entire queue intact** to resume next run. Watchdog, refund, plan-defect and retry rules: `automouse-workflow-detail.md` § Environmental stops and attempt refunds; the post-plan cap-kill hold: same file § Post-plan cap-kill hold.
5. **After a run:** Check `gh pr list` for new PRs, read reports for details

## Headless Mode

`bin/automouse/run` sets `CLAUDE_HEADLESS=1`. Inside the run, `bin/post-plan-now --auto` then skips its fire, because the runner ships the plan itself. The harness never starts a preview environment.

## Long impl phases: `impl_minutes:` and `bin/long-job`

A plan whose impl work runs a job over 30 minutes (a JSB VM recording) sets line-1 `impl_minutes: 60..180` (default 60; `bin/lib/plan-impl-minutes`, gate `[IM]`). The runner caps that plan's impl at `min(minutes, 180) * 60` s (`MAX_IMPL_SECS_LONG` 10800) and defers it, with no attempt burned, to the next run when less than its cap is left. The impl runs the job with `bin/long-job start <slug> -- <cmd>` and repeated foreground `bin/long-job wait <slug>` (exit 75 = still running). A job still running at 90% ends the attempt with no handoff, and the next attempt re-attaches.

## Plan frontmatter: the autonomy contract

Two optional line-1 fields, `stop_condition:` and `evidence:`, let a plan declare when it is done. Detail: `.claude/rules/automouse-workflow-detail.md`.

## UI PRs cannot auto-merge

A UI PR is gated by the required `human-signoff` check and never auto-merges unattended. It waits for a human to apply the `human-approved` label after inspection (ADR-0062). The check holds on a UI path, a gating VR gallery cell or a diff the classifier cannot judge, and never reads the title (`bin/lib/ui-change-classifier.sh`). A `feat:` PR with no UI path can merge without the label. The label covers one diff: a changing push removes it, a clean rebase that leaves the diff unchanged keeps it (the fingerprint covers changed lines only). Post-plan arms other PRs once the slim review seat and the /pr-review done marker allow it (ADR-0328, ADR-0332). Check `gh pr list` for UI PRs awaiting your label.

## `depends_on:` hold gate

A plan can declare prerequisites in its YAML frontmatter. When a plan is picked from the queue, `bin/automouse/run` calls `bin/lib/plan-depends-on` to evaluate the key before touching the attempt counter. If any dependency is unmet, the plan is **held** (not attempted) and a `.depends-hold` sidecar is written to `queue/<plan>.md.depends-hold`.

**Frontmatter syntax:**

```yaml
---
depends_on:
  - 2099          # PR number — held until merged
  - other-plan    # plan slug: held until other-plan.md is in done/ or skipped/ and its branch has a merged PR
---
```

Inline scalar form also works: `depends_on: 2099`.

A slug dependency needs two things. `<slug>.md` must be in `done/` or `skipped/` (else `unmet`, with no `gh` call). For a slug in `done/`, the latest PR with head branch `<slug>` must be `MERGED`. When another plan claimed it, or it has no open PR and this slug claimed a branch, the gate asks for the branches that `automouseclaim.<branch>.plan` in git config records for the slug: an open PR on any is `unmet`, else a merged PR on an unclaimed `<slug>` is `met`, else the newest claim decides. A PR that ended before the plan file was last written counts as no PR. An `OPEN` PR stays `unmet`. A PR closed unmerged (`closed-unmerged`), no PR (`no-pr`), or a failed `gh` query (`gh-error`) is `unresolvable`: a human decides whether the dependent plan still runs. A slug in `skipped/` is `met` only when its branch has a PR merged after the plan file was last written. Anything else, a `gh` error included, stays `unmet`.

**Three-state verdict** (from `bin/lib/plan-depends-on`):

| Verdict | Meaning |
|---------|---------|
| `met` | All deps satisfied (or key absent). Proceed to impl. |
| `unmet:<dep>` | Dep resolved cleanly but not yet merged/done. Hold. |
| `unresolvable:<dep>:<reason>` | Dep cannot be evaluated. Hold. Reasons: `gh-error`, `bad-value`, `empty-value`, `no-done-dir`, `unreadable-plan`, `closed-unmerged`, `no-pr`. |

**Hold lifecycle:**

- A held plan stays in `queue/` with a `.depends-hold` sidecar and is skipped every pick cycle (the attempt counter never increments).
- `bin/automouse/self-heal` scans `queue/*.depends-hold` on every run and removes the sidecar when the dep is now `met`, re-enabling the plan for the next pick.
- An `unresolvable` verdict is never cleared automatically. `self-heal` logs a warning and keeps the hold until a human fixes the dependency (reopens and merges the PR, or edits `depends_on:`).
- An orphan sidecar (plan left `queue/`) is reaped by `self-heal`. `bin/automouse/queue remove` never touches `.depends-hold`, so that reap is the only cleanup path.

**Run-scoped dedup:** once a plan is held within a run, it is skipped for the rest of that run (`DEPENDS_HELD`). When every plan in the queue is held, the run terminates cleanly rather than spinning.
