---
description: The college web lookup runs off the prod host with no DB credential; every queue write goes through the prod-side queue script, and a college reaches a player table only when an admin approves it.
last_verified: 2026-12-09
---

# ADR-0333: College lookup runs as an off-site queue with admin approval

**Status:** Accepted
**Date:** 2026-12-09

## Context

Draft class CSVs from JSB carry no college. The `ibl_plr` rows drafted from 2005 to 2008 have blank colleges too. Finding a college takes a web search, which the prod host can't run. The sim-recap pipeline already runs Claude off the prod host and reaches prod over a forced-command SSH key (ADR-0093). A web lookup reads untrusted pages, so its output must never write a player table on its own.

## Decision

Lookups live in the `ibl_college_lookups` queue table. `bin/college-lookup-tick` claims one row, runs `claude` with only the `WebSearch,WebFetch` tools (`--tools`, no MCP servers, no settings files) and no DB credential, and sends the answer back over SSH. Every queue write goes through the prod-side `ibl5/scripts/collegeLookupQueue.php`, which the SSH forced command in `bin/sim-recap-ssh-gate` allows by a separate, anchored branch. That script validates the answer with `CollegeLookup\SuggestionValidator` and stores it as a suggestion only. A college reaches `ibl_plr` or `ibl_draft_class` only when an admin approves it on `ibl5/collegeLookupReview.php`. The tick runs as a step in the existing `recap` job of `.github/workflows/sim-recap.yml`, and the Mac poller runs it by hand with `SIM_RECAP_HOST_MODE=mac`. Failures park through the sim-recap `ParkPolicy` rules.

This extends ADR-0093's boundary and is stricter than it. The recap tick holds a read credential; the college tick holds none.

## Alternatives Considered

- **Call the lookup from `bin/sim-recap-tick`.** Rejected because it couples two jobs that fail for different reasons, and that script is already large.
- **A second launchd label on the Mac.** Rejected because it needs another plist and a reinstall on every host change.
- **Direct writes.** The model's answer would go straight to the player tables. Rejected because a wrong or hostile web page would then change live data with no human check.

## Consequences

- Positive: a bad web answer stops at the review page. The admin can approve, edit, or reject it.
- Positive: the tick has no DB credential, so a leaked runner token can only claim, park, and store suggestions.
- Negative: every college needs an admin click, so the backfill of the 2005 to 2008 drafts takes many review passes.
- Negative: the SSH gate carries one more allowed command shape, which its tests must keep anchored.

## References

- `ibl5/migrations/232_college_lookup_queue.sql`
- `ibl5/classes/CollegeLookup/CollegeLookupRepository.php`
- `ibl5/classes/CollegeLookup/QueueCli.php`
- `ibl5/classes/CollegeLookup/SuggestionValidator.php`
- `ibl5/scripts/collegeLookupQueue.php`
- `ibl5/collegeLookupReview.php`
- `bin/college-lookup-tick`
- `bin/sim-recap-ssh-gate`
- `.github/workflows/sim-recap.yml`
- ADR-0093 (`ibl5/docs/decisions/0093-autonomous-agent-production-read-credential.md`)
