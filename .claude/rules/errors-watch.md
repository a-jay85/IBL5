---
description: How bin/errors-watch reads Discord #errors and hands each problem to a headless Claude session. Covers state, problem keys, the verdict line, the owner path, the status emoji, limits, and how to turn it on or off.
last_verified: 2027-01-01
paths:
  - "bin/errors-watch"
  - "bin/errors-watch-setup"
  - "bin/lib/errors_intake.py"
  - "bin/lib/master-red-fix.sh"
  - "bin/lib/master_red_fix.py"
  - "bin/lib/master_red_literals.py"
  - "bin/lib/master_red_loads.py"
  - "bin/lib/master_red_shape.py"
  - "bin/lib/master-red-fix-prompt.txt"
  - "bin/test-master-red-fix"
---

# Errors-watch

`bin/errors-watch` runs from launchd every 180 s. It reads new #errors posts, gives each post a problem key, and starts a headless `claude -p` session for one key. The session runs with `--dangerously-skip-permissions`. Decision: `ibl5/docs/decisions/0337-errors-auto-handler.md`.

`bin/lib/errors_intake.py` reads only posts from the known webhook. It owns the keys and passes only allowlisted context keys. The prompt (`bin/lib/errors-handler-prompt.txt`) fences post text between random-nonce markers.

## State

State lives in `~/.claude/errors-watch` (`EW_STATE_DIR` overrides it).

| Path | Holds |
|------|-------|
| `cursor` | newest post id read |
| `spool/`, `done/` | one JSON record per waiting or handled post |
| `keys/<key>/` | `pending.json`, `posts`, `after`, `cooldown_until`, `runs`, `last_run` |
| `runs/<sid>/` | `out.txt`, `err.txt`, `caused`, `launched` (labels of jobs the run submitted through `ljob_submit` in `bin/lib/launchd-job.sh`, kept after launchd drops them; the only record of which jobs are the run's own) |
| `daily/<date>` | one line per session started |
| `daily/<date>.counted` | one line per session that counts toward the daily cap |
| `keys/<key>/counted` | marks a running repeat that already counted, so its end does not count it again |
| `outbox/` | owner messages that failed to send. A `.sending` file is one being sent; after 15 min the next tick sends it again, so the owner may see it twice |
| `owned/<key>` | keys a run touched, kept 24 h |
| `marks/<id>` | the status emoji a post should carry, whether Discord has it, and which ones it may still carry. Kept 7 days |
| `react.last` | when the owner last heard that Discord refused an emoji |
| `handler-sends.tsv` | messages a handler run sent through `bin/discord-dm` |
| `held/<key>` | ids of the posts another job held, so their start checks the problem again. Dropped when all of them leave the spool |
| `master-red/` | `period.json` for the open red period with its tries, `closed/`, and `unread`, the count of failed steps in a row |
| `gone.log` | one line per close of posts whose problem ended while they waited |
| `jobs/`, `logs/`, `tick.lock` | submitted job scripts, their logs, the tick lock |

The first run only saves the cursor and starts nothing.

## Problem keys

The first match wins. A post that opens with a known phrase keeps that key even when it names a PR later. Except for a PHP error embed, the record also lists every `pr-N` and `pl-N` in the text as `aliases`, so a post about a job a run launched counts as that run's under any of its keys.

| Post | Key |
|------|-----|
| PHP error embed | `php-<channel>` |
| `skip-fixer <slug>:`, `<slug> did not ship.` or `post-plan-now: run FAILED on branch <slug> (exit`, each also after a `Nobody re-ran it within N min, ...` prefix | `slug-<slug>` |
| `Automouse run N skipped plans` | `automouse-run-N` |
| `Production deploy FAILED at step: S` | `ci-deploy-S` |
| `IBL5 master red: the automatic rerun step failed` | `ci-master-rerun` |
| `IBL5 master red: ` or `IBL5 master red 4h: ` | `ci-master-red` |
| `IBL5 smoke ` | `ci-smoke` |
| `Weekly mutation testing` | `ci-mutation-weekly` |
| `PR #N` or `/pull/N` anywhere | `pr-N` |
| `jsb-port-pl-N` anywhere | `pl-N` |
| anything else | `h-<12 hex of the first line>`, hashed after these become `0`: the value after `last applied migration:`, each lowercase hex word of 7 to 40 characters, the `unknown` in `SHA unknown`, and each run of digits |

## Verdict

The session's last non-empty line must be `ERRORS_VERDICT: FIXED`, `ALREADY_HANDLED`, `NOT_FIXED` or `NEEDS_OWNER`. Anything else, or a nonzero exit, counts as `NO_VERDICT`. The report also reads `ERRORS_SUMMARY`, `ERRORS_NEXT` and `ERRORS_TOUCHED`.

## Status emoji

The bot keeps one emoji on each webhook post in #errors:

| Emoji | Meaning |
|-------|---------|
| 👀 | a session is working on it, or a live session caused it |
| ⏳ | the watcher saw it and it waits: settling, behind another run, in a cooldown, or Claude is blocked |
| ✅ | `FIXED` or `ALREADY_HANDLED`, or the problem ended while the post waited |
| 🙋 | it went to the owner: `NOT_FIXED`, `NEEDS_OWNER`, or no session read it |
| ⚠️ | no verdict, the handler died, or its job did not start within 900 s |

`ew_mark` only records the wanted state. `ew_sync_marks` sends it at the end of each tick, and when a run starts and ends. A failed call never fails a tick or a run; the next tick tries again. One pass changes at most 25 posts. On HTTP 401 or 403 the owner hears once a day. Posts from any other author get no emoji, and neither do posts from before this feature.

## Owner path

- When Claude starts, one `started on <key>` line goes to #notices. A failed send is dropped, because a late one could arrive after the result.
- `FIXED` and `ALREADY_HANDLED` send one line to #notices. When the run caused posts, a "Posts this run caused:" block follows that line.
- Every other verdict sends #dev the summary, the next step, the resume command and the posts.
- Every message to the owner cuts each post at 1500 characters and links to the original.
- `usage-gate: ` and `IBL5 promotion held 4h: ` posts go straight to the owner. No session starts.
- Posts a handler run caused go into that run's report, or to the owner after it ends. The watcher spots them by `handler-sends.tsv` and `owned/<key>`.
- A post that arrives after a run's prompt is built was never read by Claude. The owner gets its link and text in #dev when the run ends, whatever the verdict.
- The owner also hears about a failed job start, a run that never finished, the daily cap, a post waiting over 24 h, a blocked Claude CLI or login, and a failing tick.

## Red master

Every tick first runs `bin/master-red-watch --state`. When a gating workflow is red, meaning its newest master run failed on attempt 2 or later and no recheck has passed since, the tick starts a fix session. That session has its own slot beside the 1-session limit below. Decision: `ibl5/docs/decisions/0370-master-red-auto-fix.md`.

- A red period gets 2 sessions at most, 600 s apart. When master went green unseen and is red again, the old period closes first, unless its fix PR can still land and only its own workflows are red. A new red commit during a session reaches it through `runs/<sid>/red-now.json`. `NEEDS_OWNER` with no PR ends the tries at once.
- Nothing starts while our fix PR is open or shipping, a ready PR already carries `hotfix`, the newest master commit is under 10 minutes old with no result, or Claude is blocked. The owner hears once per period about a `hotfix` hold or a blocked Claude.
- The tick judges the pushed head of our fix PR with `bin/lib/master_red_fix.py`, then adds `hotfix`. In an existing test file the check passes only comments, blank space and expected literals (`bin/lib/master_red_literals.py`). A library, class, Go file or data file passes only when production loads it (`bin/lib/master_red_loads.py`). It judges each new head again. A refused PR loses the label, becomes a draft and goes to the owner.
- The owner hears about each start, a give-up, a PR open 90 minutes after its check, the third failed step in a row, and the return to green after a session ran. What the session said comes with the label message.
- A red post gets an emoji and starts nothing. The 4 h post goes to the owner.
- While the Mac sleeps or is offline nothing starts. The next tick reads the live state.
- `bin/errors-watch --master-red-dry-run` prints the decision and the brief. Add `=<run id>` for a finished run. Harness: `bin/test-master-red-fix`.

## Limits

- 1 session at a time.
- 8 false or repeat sessions per day. A run counts when it ends `ALREADY_HANDLED` or with no verdict, or when its key had a run finish in the last 24 h. A repeat counts when it starts. A first run that ends `FIXED`, `NOT_FIXED` or `NEEDS_OWNER` is a real error and does not count.
- A post waits 60 s after the newest post of its key, and at most 300 s in total.
- A run stops 5400 s after it starts. At that point the handler stops `claude` and every process under it, tool shells in their own process groups included, and waits up to about 5 s for them to exit before it frees the slot. A process still alive after that wait can overlap the next run. A process that detached from the tree before the limit is out of its reach. 600 s after that, the reaper job or the next tick reports a run that never finished. Neither closes a run whose handler process is still alive.
- Each finished run starts a cooldown for its key: 6 h, doubled for each earlier run in the last 24 h, up to 24 h. Posts that arrive during the cooldown go to the owner in one summary when it ends.
- The watcher starts nothing while usage is in the stop zone, or while another job works on the same problem:
  - `pr-N`: a loaded `com.ibl5.post-plan-fleet-N` or `com.ibl5.prburndown-job-N-<epoch>` job, or a running `com.ibl5.pr-cycle-*` job with `--only` listing N in its process tree. A pr-cycle job with no `--only` holds nothing.
  - `pl-N`: the port lock, a loaded `com.ibl5.jsb-port-local-jsb-port-pl-N` job of any try, or a live parity loop run (`jsb-native/parity/state/loop.lock`) for at most 4 h after the post. The lock names no row, so it holds every `pl-*` post.
  - `slug-*`: a post-plan-now job, the skip-fixer, or a live worktree lock.
- A held post is checked once more right before its session starts. When the PR is merged or closed, or the parity run dir holds a later try of the row than the post names, the watcher closes the post with ✅, records it in `done/` and `gone.log`, and sends nothing. A failed `gh` call, an open PR, or any unclear answer starts the session.

## Turn on and pause

From the main checkout, run `bin/errors-watch-setup --install` to turn it on and `bin/errors-watch-setup --uninstall` to pause it. The launchd health check expects the job only while its plist is installed. When the job is missing, the health check posts to #dev, because only this job acts on #errors. `bin/errors-watch --dry-run` lists new posts and their keys without writing state.

Harness: `bin/test-errors-watch`.
