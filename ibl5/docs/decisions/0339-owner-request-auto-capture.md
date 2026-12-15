---
description: A plan-blind post-plan fire copies the owner's typed turns into the intent file by itself, and the outcome bot judges that PR against those words. Machine-written turns never count as the owner's.
last_verified: 2026-12-14
---

# ADR-0339: Capture the owner's request on a plan-blind fire

**Status:** Accepted
**Date:** 2026-12-09

## Context

The outcome bot (ADR-0336) reads its outcome from a plan. An ad-hoc PR has no plan, so the bot posted `Could not check` on every one and the PR stayed held. The owner's own words sit in the chat that made the PR. `bin/capture-intent` (ADR-0240) could copy them, but only when the session remembered to run it, and its list mixed the owner's turns with scheduled prompts and messages from other agents.

## Decision

`bin/post-plan-now` runs `bin/capture-intent --auto` before it detaches, whenever the branch has no plan file. These five rules decide whose words it copies:

1. The sources are the session that made the worktree and the session firing now. Each one counts only if it holds owner turns.
2. With both, every owner turn of both is copied in time order. An automouse creator session has none, so it drops out.
3. At least one source must be tied to the branch: it made the worktree, an earlier capture used it, or its transcript shows work on this branch. A creator with no owner turns ties nothing. With no tied source, the fire is refused and the message prints the hand-pick commands.
4. A source session that also worked on another branch is refused the same way. Live worktrees, intent files and the transcript's own rows all count as proof, so a removed worktree still counts. Turns over the 4000-byte cap are refused too. When no single turn fits under the cap, a pick cannot help, so the fire goes on with no file and the outcome bot holds the PR. Picks from several sessions add up in one file.
5. An intent file that already exists and passes its hash check is kept until the owner types a later message in a source session. The fire then captures again. When the file holds a hand pick, the fire is refused so a person picks again, and every later fire is refused until that new pick lands. The retired pick waits in `<branch>.md.repick`. A file older than the branch itself belongs to an earlier PR with the same name, so the fire replaces it. The old file moves to `<branch>.md.stale`.

A turn is the owner's when its transcript row says so. A `cli` row must carry `promptSource` `typed`. A `t3-code` row must match a message in the T3 state database that a user created and that carries no scheduled-task, sender-thread, notification or delegation key. Both `user/web` and `user/server` messages count. The match treats a T3 reference link and its transcript form as the same text, and it ignores the lines T3 adds for attachments. A row with any other `entrypoint`, or none, is dropped, and so is a turn the database cannot vouch for. A message the owner typed while the agent was working counts too. The transcript can hold it only as a `queued_command` attachment.

The intent file is now version 2: a `sessions` list with each session's T3 thread and source, plus a `session` on every turn. `harness/owner_intent.py` still reads version 1. The PR body names each source session and its thread.

`capture-intent --auto` exits 5 when it needs a hand pick. `bin/post-plan-now` then exits 11, but only in a shell that has a session id. A launchd resume, a `--resume-paused` run or a dependabot run warns and goes on.

On a plan-blind run the outcome bot reads the owner's request, writes down the one outcome it can check, tries it, and returns that outcome in its reply. The verdict comment shows it. A reply with no outcome is `Could not check`. The bot never reads the PR title, Summary or body span on such a run.

## Alternatives Considered

- **Let the bot read the PR Summary.** Rejected because the session that wrote the code also wrote the Summary, so the bot would grade the PR against its own claim.
- **Accept only `user/web` and `user/mobile` messages.** Rejected because it drops most owner messages and holds more PRs, while the four excluded keys already remove every machine message.
- **Refuse every fire that needs a hand pick.** Rejected because no one is there to pick turns for an unattended rescue fire. Those PRs hold at the outcome check anyway.

## Consequences

- Positive: an ad-hoc PR can reach `Works` with no hand step.
- Positive: the PR body says which chat asked for the work.
- Negative: plan-blind behavior PRs that always held can now arm on the bot's reading of the request. Condition (22) still needs `Works` on the current head.
- Negative: the T3 database schema is not ours. When T3 changes it, T3 turns stop counting and those PRs hold.

## References

- `bin/capture-intent`
- `bin/post-plan-now`
- `bin/test-post-plan-now-intent-capture`
- `tools/postplan-harness/harness/owner_intent.py`
- `tools/postplan-harness/harness/outcome_run.py` (example)
- `ibl5/docs/decisions/0240-owner-request-capture-for-second-reviewer.md`
- `ibl5/docs/decisions/0336-pr-outcome-proof.md`

## Addendum 2026-12-14

The owner-request capture stays, because the slim reviewer reads the intent file. ADR-0351 retires the outcome bot, so no bot judges a plan-blind PR against those words any more.
