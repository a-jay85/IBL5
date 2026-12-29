---
description: Scheduled launchd sweep that reaps merged worktrees via bin/cleanup --all and only surfaces stalled, unpushed and empty ones. The EMPTY rejection is superseded in part by ADR-0212. Safe-class reaping with archive-first restore added 2026-11-01.
last_verified: 2026-12-28
---

# ADR-0165: Scheduled merged-worktree GC

**Status:** Accepted
**Date:** 2026-10-03
**Deciders:** A-Jay

## Context

Merged worktrees pile up between production merges. `bin/cleanup --all` already reaps
only worktrees proven merged (PR MERGED, deleted remote that is an ancestor of master,
or own commits landed on master), skips in-use and dirty directories, and surfaces
stalled and unpushed work. Its only caller was `bin/merge-master-to-prod`, so the sweep
ran only on a prod merge. On 2026-10-03 the main checkout held 60 worktree directories
and 53 containers; a dry run found 17 stalled or unpushed worktrees that nothing
reported on a schedule. Backlog issue a-jay85/IBL5-backlog#25 asked for a scheduled GC.

## Decision

`bin/wt-gc-tick` runs hourly under the LaunchAgent `com.ibl5.wt-gc`, installed by
`bin/wt-gc-cron-setup --install-schedule`. It copies the `bin/wt-sync-tick` gates
(ADR-0106): a `WT_GC_ENABLED=0` kill switch, a fail-closed HID-idle gate (1800 s), a
single-flight PID lock, and `--dry-run` / `--force`. It adds a 6 h minimum interval
between real sweeps. Each sweep calls `bin/cleanup --all` with no destructive flag:
`--discard-generated`, `--discard-closed` and `--drop-merged-stashes` stay manual
opt-ins, because their own comments say a wrong merged verdict would destroy work.
The tick then runs `bin/wt-status` and logs STALLED and UNPUSHED worktrees by name
plus counts of STALLED, UNPUSHED, EMPTY, OPEN-PR and MERGED rows. It never reaps
EMPTY worktrees: a worktree that `bin/wt-new` created minutes ago has no commits and
classifies as EMPTY, and a timed sweep would race the session about to use it. The
label is registered in `bin/lib/launchd-expected-jobs.sh`, so
`bin/launchd-health-check` alerts when the job is missing or its last run failed.

## Alternatives Considered

- **Reap EMPTY worktrees too.** Rejected because it races fresh `bin/wt-new` scaffolds. A new worktree is EMPTY until its first commit, and an hourly sweep could delete it just before a session starts using it.
- **Pass the destructive opt-ins on a schedule.** Rejected because an unattended run would lose data on a wrong merged verdict.
- **Fold the sweep into `bin/wt-sync-tick`.** Rejected because that tick runs every 900 s with a zero-write cost guard. A sweep makes many `gh` calls and deletes directories, so mixing them breaks the tick's single responsibility and its ADR-0106 contract.
- **A daily `StartCalendarInterval`.** Rejected because a slot missed during sleep fires on wake while the operator is present, so the idle gate would skip it.

## Consequences

- Positive: Merged worktrees are reaped on the host without waiting for a prod merge.
- Positive: Stalled and unpushed worktrees show up by name in `wt-gc.log` on a schedule.
- Negative: The health check reports `missing:com.ibl5.wt-gc` on the host until `bin/wt-gc-cron-setup --install-schedule` runs after merge. That alert is the install reminder.
- Negative: Abandoned EMPTY scaffolds linger. The log reports their count, and the operator removes them by hand with `bin/cleanup <name>`.
- Negative: The tick parses the `Summary: N cleaned, M skipped` line of `bin/cleanup`. A format change makes the tick exit 1, which the health check reports.

## References

- `bin/wt-gc-tick`: the scheduled sweep driver.
- `bin/wt-gc-cron-setup`: launchd LaunchAgent installer (StartInterval 3600 s, label `com.ibl5.wt-gc`).
- `bin/test-wt-gc-tick`: regression harness for the tick, the emitter and worktree survival.
- `bin/cleanup`: the unchanged sweep the tick calls.
- `bin/wt-status`: the read-only classifier the tick counts.
- `bin/lib/launchd-expected-jobs.sh`: health-check registry that lists the label.
- `ibl5/docs/decisions/0106-local-worktree-sync-fast-forward.md`: the gate set this driver copies.

## Addendum 2026-10-22: Superseded in part by ADR-0212

The Alternatives Considered entry that rejected reaping EMPTY worktrees is superseded for worktrees older than 7 days. ADR-0212 reaps them only after re-proving at reap time that they have no own commits, a clean tracked tree, and no live-work signal. EMPTY worktrees younger than 7 days are still only surfaced.

**Superseded by:** `ibl5/docs/decisions/0212-wt-gc-reap-stale-junk.md`

## Addendum 2026-11-01: Archive-first reaping of safe classes

The tick now removes six more classes of leftover state. Each removal is preceded by an archive, and each class has its own switch and age floor. ADR-0212 still governs the empty-worktree and stale-ref steps. This addendum extends them.

| Class | Switch | Age var (default) | Archive |
|---|---|---|---|
| Merged worktree with dirt | `WT_GC_REAP_DIRTY_ARCHIVE` | `WT_GC_DIRTY_ARCHIVE_DAYS` (3, days since merge) | `refs/wt-gc-archive/<stamp>/wt/<name>` (dirt commit on the tip) |
| Detached master snapshot | `WT_GC_REAP_DETACHED` | `WT_GC_DETACHED_DAYS` (3) | `refs/wt-gc-archive/<stamp>/wt/<name>` |
| Closed-PR worktree, remote gone | `WT_GC_REAP_CLOSED` | `WT_GC_CLOSED_DAYS` (7, days since close) | `wt/<name>` plus `heads/<branch>` |
| Stash on a gone branch or provably in master | `WT_GC_DROP_STASHES` | `WT_GC_STASH_DAYS` (7) | `refs/wt-gc-archive/<stamp>/stash/<sha>` |
| Backup ref with no matching PR | `WT_GC_REF_FALLBACK` | `WT_GC_BACKUP_FALLBACK_DAYS` (14) | `refs/wt-gc-archive/<stamp>/heads/<branch>` |
| Stopped `ibl5-*` container | `WT_GC_DOCKER_CONTAINERS` | `WT_GC_CONTAINER_DAYS` (14, days since exit) | `$WT_GC_TIPS_DIR/containers-<stamp>-<name>.json` |

`<stamp>` is the tick's start time in epoch seconds. `WT_GC_ARCHIVE_PRUNE` drops archive refs and container JSON files older than `WT_GC_ARCHIVE_DAYS` (90). A stamp that does not parse is kept. The tips-*.txt files stay as the human-readable index.

Restore:

- List archives: `git for-each-ref refs/wt-gc-archive/ --format='%(refname) %(objectname)'`
- Branch: `git branch <b> refs/wt-gc-archive/<stamp>/heads/<b>`
- Other ref: `git update-ref refs/<rest> refs/wt-gc-archive/<stamp>/<rest>`
- Worktree: `git worktree add ../<name>-restored refs/wt-gc-archive/<stamp>/wt/<name>`. If `git log -1 --format=%an` there prints `wt-gc`, the top commit holds the dirt, and `git reset --soft HEAD~1` returns it to the index.
- Stash: `git stash store -m restored refs/wt-gc-archive/<stamp>/stash/<sha>`
- Container: `bin/wt-up` recreates it. The JSON file records its config and mounts.

Never removed: open-PR worktrees, nightly autostashes, protected names, and anything a live-work probe reports in use. A probe error is a keep. The stopped-container step and the image prune never touch docker volumes. The dirty, detached and closed-PR worktree reaps call `wt-remove <name> --volumes`, so they do drop that worktree's own docker volumes. The closed-PR reap skips only OPEN-PR rows. An UNPUSHED or STALLED worktree whose PR was closed is archived and removed once it passes the closed-PR checks. Other UNPUSHED and STALLED worktrees stay. Every switch accepts `0` to disable its class without touching the others.

## Addendum 2026-11-11: idle worktree stacks are stopped

The tick stops a worktree's Docker stack when nobody has used it for a while. The stop keeps the DB volume, the images, the containers and `.wt-slug`.

| Class | Switch | Threshold | Archive |
|-------|--------|-----------|---------|
| Running worktree stack, no live work | WT_GC_STOP_IDLE_STACKS | WT_GC_STACK_IDLE_HOURS (24, hours since the php container started) | none (stop deletes nothing) |

The step reads `.wt-slug` files under the worktrees parent, so it never sees the main stack. It keeps any worktree where `_gc_live_work` finds work or fails. It stops through `bin/wt-down --stop`. Automouse calls the same command when it moves a plan to skipped/. `bin/wt-up` still gives a fresh DB. To resume a stopped stack with its DB, start its containers with `docker start`.

A stopped stack's containers are exited containers. The stopped-container step removes them after `WT_GC_CONTAINER_DAYS` (14), archiving their inspect JSON first. The volumes stay. After that, `docker start` has nothing to start, and `bin/wt-up` recreates the containers with a fresh DB. `--stop` leaves browser-sync running, so a stopped stack can leave a host browser-sync process behind.

## Addendum 2026-12-14: low-disk sweeps

**What happened.** On 2026-12-14 the idle gate skipped every hourly tick from 9:21 to 17:21. The operator was at the machine all day, so the HID idle time never reached 30 minutes. Twenty-eight merged worktrees waited, and free disk ran down to 18 GB.

**The rule.** When the idle gate would exit, the tick reads the free space of the filesystem that holds the repo. If the value is readable and strictly below `WT_GC_LOW_DISK_GB` (default 50), the sweep runs anyway. This covers all three causes the gate treats as operator present: idle time under the threshold, a missing idle reader, and an unreadable idle value. The log line is `low disk (free <n>GB < <limit>GB) — sweeping with operator present, previews kept`. `WT_GC_LOW_DISK_GB=0` turns the bypass off. `WT_GC_DF` names the df binary and exists for tests. The check runs only where the idle gate would exit. A proven-idle sweep and a `--force` sweep run as before.

**What a low-disk sweep keeps.** The tick sets `WT_GC_KEEP_PREVIEWS=1` for this sweep and for no other. It never reads the value from the caller's environment. A worktree is kept when a preview is running. A preview runs when `.bs-sync.pid` or `.css-watch.pid` holds a live pid, or when `docker ps` lists `ibl5-php-<slug>`. `bin/cleanup` skips such a worktree or orphan directory. It also stops no preview helper and kills no leaked orphan on the worktrees it does clean. The reap steps keep the worktree through `_gc_live_work`, and the idle-stack step stops no running stack.

**Fail closed.** An unreadable disk, a failing df, or an invalid threshold means no bypass, and the tick waits as before. Unreadable preview state (a bad `.wt-slug`, a missing docker binary, a failing `docker ps`) keeps the worktree.

**Unchanged.** The 6h minimum-interval stamp still applies to a low-disk sweep, so at most one runs per 6 hours. Idle sweeps and `--force` sweeps still stop preview helpers on merged worktrees, as before.

**Dry run.** `--dry-run` now kills nothing. `kill_infra_processes` takes a dry-run flag. It removes no pid file and prints one `infra-kill: would stop pid=<pid>` line for each process it would have stopped. Because nothing is stopped, a dry run can skip a worktree on the in-use check that a real run would have cleaned after the stop.

## Addendum 2026-12-28: live jobs are matched to worktrees, and old repo copies in the temp dirs are deleted

**What happened.** Until now a loaded `com.ibl5.pr-cycle-*` or `com.ibl5.plan-now-*` job kept every worktree, because its label names none. All 17 sweeps that finished from 2026-12-22 to 2026-12-28 hit such a job and put off worktree reaps. Agent sessions had also left about 90 GB of scratch folders in the system temp dirs, and no step looked there.

**The rule for live jobs.**

- **pr-cycle** works only on open PRs. While it runs, the tick keeps a worktree whose branch or HEAD commit is the head of an open PR. The tick asks GitHub once per step.
- **plan-now** keeps its prompt at `plan-now-<TS>.prompt` in `WT_GC_PLAN_NOW_LOG_DIR` (default `/tmp`). While it runs, the tick keeps a worktree whose name or branch appears in that prompt.
- A failed GitHub call, a list too long to be complete, or a missing prompt keeps every worktree, as before. The queue, session, process and post-plan checks still run as well.

**The new step.** `tmp-copies` (`WT_GC_REAP_TMP_COPIES`) looks in `WT_GC_TMP_ROOTS` (default `/tmp` and `$TMPDIR`) for copies of this repo or of jsb-native, up to two folders below each root. It deletes the copy and leaves other files in the same scratch folder. It keeps a copy in each of these cases:

- Something in the scratch folder changed in the last `WT_GC_TMP_DAYS` (2) days.
- A process has a file open there or names the folder in its arguments. A folder whose name has a backslash or a character outside plain ASCII is always kept, because `lsof` and `ps` escape such a name.
- The folder holds a registered worktree.
- A repo in it has a commit that no ref in the main checkouts reaches. An unreferenced commit there does not count, because `git gc` can drop it. This covers clones, bare repos, linked worktrees and the reflog.
- A repo in it has a linked worktree somewhere else, which would break without it.
- A file in it has content that no ref in the main checkouts reaches. This covers new or edited files, files that `.gitignore` hides, and folders that only look like a copy. A ref under `refs/wt-gc-archive/` does not count, because it expires.
- A repo in it has uncommitted changes, including deletes, renames, mode changes and new files.
- A repo in it stores an object that the main checkouts lack, such as an edit that was staged and then dropped.
- A repo in it has a git config that names a filter command the main checkout lacks. `git status` would run that command.
- Another repo in the temp dirs borrows its objects (`git clone --shared` or `--reference`). If the search for borrowers fails, every copy is kept. A folder that disappears during the search does not count as a failure. A borrower outside the temp dirs, or in a folder that macOS protects, is not detected.
- It sits inside a copy that the step keeps.
- Its top level holds an entry that neither repo tracks, such as a report.
- Someone changes or opens it while the checks run. The step asks both questions again right before it deletes.
- Any of these checks fails.

There is no archive. A copy with no working `.git` has no commit to compare with, so a delete or rename in it is not noticed. Installed packages in `vendor/` and `node_modules/` are not checked and are lost with the copy. So is a plain file that someone put inside `.git/`, such as a note or an edited hook, because only git's own commits and objects are checked there. A container that mounts an idle copy is not detected.
