---
description: How a sender opts into bin/alert-fix, which tries a headless Claude fix before an owner alert goes out. Covers the three outcomes, recipes, the allowlist fence, the spam guard and the env seams.
last_verified: 2026-12-09
paths:
  - "bin/alert-fix"
  - "bin/lib/alert-fix-recipes.sh"
  - "bin/discord-dm"
---

# Alert-fix

`bin/alert-fix` sits in front of `bin/discord-dm`. A sender that opts in calls it instead of the DM command. A headless Claude then tries to fix the problem before the owner hears about it. Decision: `ibl5/docs/decisions/0327-alert-fix-first.md`.

## Outcomes

1. Claude fixed it and the runner's own check confirmed it. One note goes to #notices through `bin/discord-dm --notice`. The owner gets no DM.
2. Claude did not fix it, timed out, crashed, or claimed a fix that the check rejected. The owner gets the original alert plus `Tried:` and `Next step:`.
3. The alert needs a decision, or Claude cannot run. The owner gets the alert at once and no fixer starts.

Any failure inside the dispatcher sends the original alert plainly. The alert is never dropped.

## Opting a sender in

Call `bin/alert-fix --recipe NAME --key KEY --wt PATH --pr N [--error] [--decision] -- MESSAGE`. Flags take the space form only. A bad flag exits 2 and sends the last argument word plainly.

- `--key` names the thing that broke, such as `pr-4360`. It must match `^[A-Za-z0-9._:-]{1,80}$`. A key that varies per run (a timestamp, a log name) defeats the lock and the backoff, so the dispatcher sends such an alert plainly.
- `--wt` must sit under the worktree root. The main checkout never qualifies.
- `--decision` marks an alert that needs the owner's choice. The dispatcher sends it at once.
- The dispatcher exits 1 when an owner send it made itself failed, so the sender can retry.

Keep the old send as the else branch of an executable check, so a missing or turned-off dispatcher changes nothing. Add harness cases for the routed and the plain path.

Never opt in `usage-gate-coordinator` (its alerts fire because Claude cannot run) or the stuck-PR messages. `bin/errors-watch` reads #errors separately and sends usage-gate posts straight to the owner; see `.claude/rules/errors-watch.md`.

Today one sender opts in: `bin/wt-gc-tick` (recipe `wt-gc-unpushed`). Its env seam `WT_GC_ALERT_FIX` turns the route off when set to an empty value, and its harness exports that empty value.

## Recipes

A recipe lives in `bin/lib/alert-fix-recipes.sh` and has seven parts: a name check, an allowlist, a prompt, a runner-side check, a phrase naming that check, a next step for the owner, and a `step` action. A new recipe needs all seven, plus a case in `bin/test-alert-fix` that asserts its allowlist holds no forbidden grant.

The fixer ends its last line with `ALERT_FIX: FIXED <what>`, `ALERT_FIX: NOT_FIXED <why>` or `ALERT_FIX: NEEDS_OWNER <decision>`. A FIXED claim counts only after the recipe's check passes. `bin/alert-fix step RECIPE ACTION` is the one way a fixer may push, and it refuses unless a fixer run called it.

## The fence

The fixer gets the recipe's `--allowedTools` list and a fixed deny list in the `DENY` array of `bin/alert-fix`. The deny list blocks merge, ready, approve, push, `gh api`, hooks, gates, workflows, the dispatcher itself and `~/.claude`. Deny wins over allow. `--allowedTools` adds to whatever settings load, so the runner passes `--setting-sources project`: the user settings, with their broad `Bash`, `Edit` and `Write` allows, never reach the fixer. The runner never passes the skip-permissions flag, and `bin/check-claude-cli-invocation` fails a PR that adds it.

## Spam guard

State lives under `~/.claude/state/alert-fix`. One lock per recipe and key allows one fixer at a time. A repeat that arrives during a run is counted and folded into the final message as `Seen N times`. After a failed attempt the key cools down for `ALERT_FIX_WINDOW` seconds (3600), doubling per failure up to `ALERT_FIX_MAX_BACKOFF` (86400). A repeat inside the cooldown goes to the owner with a `cooling down` note. A repeat within `ALERT_FIX_HOLD_SECS` (1800) after a confirmed fix goes to the owner as `came back`. A daily cap of `ALERT_FIX_DAILY_CAP` (6) limits spawns across all keys.

A pending record is written before the fixer starts. A reaper job, scheduled for the timeout plus a grace period, delivers the alert when the runner was killed. `bin/alert-fix --reap` does the same by hand.

## Tunables

Numeric variables take the default when unset, empty or not a number. A stale lock is reclaimed after `ALERT_FIX_LOCK_TTL` (2700 s). A fixer run stops at `ALERT_FIX_TIMEOUT` (1800 s). The reaper waits `ALERT_FIX_GRACE` (300 s) past that. `bin/alert-fix --print-config` prints the live values. The seams for tests are `ALERT_FIX_STATE_DIR`, `ALERT_FIX_DM_CMD`, `ALERT_FIX_CLAUDE_BIN`, `ALERT_FIX_LAUNCHCTL`, `ALERT_FIX_WT_ROOT`, `ALERT_FIX_REGISTRY`, `ALERT_FIX_GH_BIN`, `ALERT_FIX_NOW` and `ALERT_FIX_CRASH_AT`.

## Setup

The #notices webhook URL lives in `~/.iblbot-notices-webhook-url` with mode 600. `bin/discord-dm` never prints it.

Harness: `bin/test-alert-fix`, run one case with `--case NAME`.
