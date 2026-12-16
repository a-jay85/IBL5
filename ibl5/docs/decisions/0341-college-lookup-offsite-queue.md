---
description: The college web lookup runs in its own GitHub Actions workflow with no DB credential. It drains one draft year per run, every queue write goes through the prod-side queue script, and a college reaches a player table only when an admin approves it.
last_verified: 2026-12-15
---

# ADR-0341: College lookup runs as an off-site queue with admin approval

**Status:** Accepted
**Date:** 2026-12-11

## Context

Draft class CSVs from JSB carry no college. The upload accepts an optional college in field 36, after the 8 optional offseason columns (fields 28-35, left blank when unused), for a commissioner who already knows it. The `ibl_plr` rows drafted from 2005 to 2008 have blank colleges too. Finding a college takes a web search, which the prod host can't run. The sim-recap pipeline already runs Claude off the prod host and reaches prod over a forced-command SSH key (ADR-0093). A web lookup reads untrusted pages, so its output must never write a player table on its own.

After a draft class upload, the commissioner needs every blank-college prospect looked up and then reviewed by hand on `ibl5/collegeLookupReview.php` before any college reaches a player.

## Decision

Lookups live in the `ibl_college_lookups` queue table. The job runs in its own workflow, `.github/workflows/college-lookup.yml`. It starts on `workflow_dispatch` with a draft year (the Run button in Actions) or on the `college-lookup` repository_dispatch that the site sends after a draft class upload. It has no cron.

One run handles one draft year. `bin/college-lookup-tick --year=YYYY` claims rows one at a time until the queue is empty, an auth or usage-limit failure stops it, or its 30-minute budget ends. Each lookup runs `claude-sonnet-5-5` with only the `WebSearch,WebFetch` tools (`--tools`, no MCP servers, no settings files) and no DB credential, and sends the answer back over SSH.

Every queue write goes through the prod-side `ibl5/scripts/collegeLookupQueue.php`, which the SSH forced command in `bin/sim-recap-ssh-gate` allows by separate, anchored branches. The script validates the answer with `CollegeLookup\SuggestionValidator` and stores it as a suggestion only. A college reaches `ibl_plr` or `ibl_draft_class` only when an admin approves it on the review page.

A failed row returns to `pending` and carries the run's token in `parked_run`. The claim skips rows that carry the current token, so this run does not retry a row it already failed and the next run does. Five claims end a row as `unresolved` (`CollegeLookupRepository::MAX_ATTEMPTS`), and the review page still lets the admin type the college by hand. The tick posts one Discord summary of the failures to the sim-recap ops webhook and thread. A lookup that finds no college is parked as `prompt` and retried the same way. A low-confidence college is stored as `unresolved` for the admin and named in the Discord summary. Approving fills only blank colleges and never overwrites one. An approved draft-class college with no matching player is kept, and the next `.plr` import or class upload applies it.

This extends ADR-0093's boundary and is stricter than it. The recap tick holds a read credential; the college tick holds none.

## Alternatives Considered

- **A step inside the sim-recap `recap` job.** Rejected on the owner's decision of 2026-12-11. The recap job runs every sim and has its own time budget, and the lookup would couple two jobs that fail for different reasons.
- **A cron schedule.** Rejected because the queue is empty most days. A run starts when an upload queues rows or when the owner presses Run.
- **A fallback on the Mac poller.** Rejected because it needs a second host mode and a reinstall on every host change. A run that stops on an auth failure leaves its rows `pending` for the next run.
- **A `blocked_until` time hold on failed rows.** Rejected because a second quick press of Run would skip the rows that failed a minute ago.
- **An unbounded skip list passed to the claim.** Rejected because the list grows with every failure. A single token column stays one integer.
- **Direct writes.** The model's answer would go straight to the player tables. Rejected because a wrong or hostile web page would then change live data with no human check.

## Meta-tooling bar

A new workflow and a new `bin/` script add to the meta-tooling surface, so `.claude/rules/meta-tooling-bar.md` asks for a reason. No existing workflow can host the job. `sim-recap.yml` is the only candidate, and the owner asked on 2026-12-11 for a separate workflow so that a draft class upload can start it on demand. Its trigger (an upload or a button press) differs from every sim-recap trigger. The surface is live, since each draft class upload queues rows.

## Consequences

- Positive: a bad web answer stops at the review page. The admin can approve, edit, or reject it.
- Positive: the tick has no DB credential, so a leaked runner token can only claim, park, and store suggestions.
- Positive: an upload starts the lookup by itself, and a run drains the whole class instead of a few rows per sim.
- Negative: every college needs an admin click, so the backfill of the 2005 to 2008 drafts takes many review passes.
- Negative: the SSH gate carries more allowed command shapes, which its tests must keep anchored.
- Negative: the dispatch needs a GitHub token on the site. When it is missing or fails, the upload still succeeds and the owner presses Run.

## References

- `ibl5/migrations/234_college_lookup_queue.sql`
- `ibl5/classes/CollegeLookup/CollegeLookupRepository.php`
- `ibl5/classes/CollegeLookup/QueueCli.php`
- `ibl5/classes/CollegeLookup/SuggestionValidator.php`
- `ibl5/classes/CollegeLookup/UploadFollowUp.php`
- `ibl5/scripts/collegeLookupQueue.php`
- `ibl5/collegeLookupReview.php`
- `bin/college-lookup-tick`
- `bin/sim-recap-ssh-gate`
- `.github/workflows/college-lookup.yml`
- ADR-0093 (`ibl5/docs/decisions/0093-autonomous-agent-production-read-credential.md`)
