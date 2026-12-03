---
description: Prod and Mac runbook for the Discord Approve and Fix first buttons on a held PR. Covers deploy, the Mac poller install, the state files and how to read a lost press.
last_verified: 2026-12-02
---

# Approve Buttons Runbook

A held PR DM can carry an **Approve** and a **Fix first** button. A press is recorded on prod. A Mac job picks it up and runs `bin/owner-approve`. The decision record is `ibl5/docs/decisions/0262-discord-approve-buttons.md`.

## Prod side

The bot reuses `PLAN_REVIEW_OWNER_DISCORD_ID`. An empty value turns the three approve routes off, and each answers 503. Nobody else can press a button, because the handler compares the presser to that id before it answers.

Deploy is the normal `dist/` copy, then `pm2 restart iblbot`. Presses go to `data/approve-clicks.jsonl`, a sibling of `dist/` that a `dist/`-only deploy never overwrites. The `.gitignore` in this directory already ignores `data/`.

Routes, all on 127.0.0.1:50000 and all reached from the Mac over ssh:

| Route | Use |
|-------|-----|
| `POST /discordApproveDM` | Body `{ pr, head_sha }`, plus an optional `display` object. Mints a token and sends the button DM. |
| `GET /approveClicks` | Presses that are not yet claimed, inside the 1h claim window. |
| `POST /approveClicks/claim` | Body `{ nonce }`. 200 with the record, 404 unknown, 409 already claimed, 410 lapsed. |

A token lives 24h. A new button for the same PR replaces the older one.

## Display fields

`POST /discordApproveDM` accepts an optional `display` object, built by `bin/pr-burndown-gadget --format=discord-json`. Every value in it is display text only. The bot neutralizes and caps each one, and never uses it for routing or custom ids.

`bin/approve-click-tick` falls back to the plain `{pr, head_sha}` body when the gadget fails, or runs longer than `APPROVE_CLICK_GADGET_TIMEOUT` seconds (default 30). A DM sent that way shows `Could not read` in each status field.

The bot needs a deploy for the new layout. Until it restarts, it ignores `display` and sends the old DM.

## Mac side

Install once, from the main checkout, after the PR has merged:

```bash
bin/approve-click-cron-setup --install
```

This loads `com.ibl5.approve-click-tick`, which runs `bin/approve-click-tick --tick` every 180s and logs to `~/Library/Logs/approve-click-tick.log`. Remove it with `bin/approve-click-cron-setup --uninstall`. The job needs `gh`, `jq` and a working `ssh iblhoops.net`.

`bin/post-plan-fleet` calls `bin/approve-click-tick --send-button=<pr>` right after the held DM. That call needs no headless override and arms nothing.

Read the pending presses by hand:

```bash
ssh iblhoops.net "curl -s http://localhost:50000/approveClicks"
```

## State files

The Mac ledger is `~/.local/state/approve-click/clicks/<nonce>/`. Each marker file is written once.

| File | Meaning |
|------|---------|
| `claimed` | The Mac took this press. It never runs twice. |
| `record.json` | The press as the bot returned it. |
| `started` | The runner is about to call `bin/owner-approve`. When this write fails, the runner stops and owner-approve does not run. An empty `started` file counts as a failed write. |
| `outcome` | The exit code and the last `RESULT:` line. |
| `reported` | The outcome DM went out. |
| `seen-again` | The bot listed a taken press again, and one DM said so. |

## A "claimed but never ran" DM

The Mac took the press but owner-approve never ran. Either the tick stopped midway, or the runner could not write its `started` marker. Nothing was approved. Run `bin/owner-approve <N>` by hand if you still want it.

## Older buttons and a new button DM

A new button DM retires the PR's older buttons only after Discord accepts it. When the send fails, the older button keeps working. When you press an older button while the new DM is on its way, your press stands and the new button is retired.

## A "started but recorded no outcome" DM

The runner died after it began. Look at the PR comments for the owner approval, then run `bin/owner-approve <N>` by hand if the PR is not armed. The press stays consumed and nothing re-runs it.

## Fix first

The press records a condition of up to 300 characters. The runner posts it on the PR as a fix request, and the DM says so. It approves nothing and arms nothing. After the fix lands, approve the PR again: run `bin/owner-approve <N> "<words>"` on the Mac.

## One-time check after deploy

Before the first held notice carries buttons, run the `GET /approveClicks` command above. It must answer `{"clicks":[]}`.
