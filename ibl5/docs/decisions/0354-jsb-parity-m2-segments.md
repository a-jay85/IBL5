---
description: ADR-0354. The JSB parity loop runs milestone 2 with its own staged start (the 07-08 season) and a second playoff recording, and counts the milestone done only when both segments replay clean on one engine HEAD.
last_verified: 2026-12-15
---

# ADR-0354: JSB parity milestone 2 segments

**Status:** Accepted
**Date:** 2026-12-15
**Deciders:** repo owner

## Context

Milestone 1 of the parity loop records the 08-09 regular season from the default opening-day start. Milestone 2 asks for one full past season through the last playoff game. The loop had no way to switch to the 07-08 start by itself, no second recording for the playoffs, and one done check that only looked at a single recording. With `ready` set to true and no new check, the loop would have judged milestone 2 by milestone 1's recording and skipped ahead.

## Decision

`milestones.json` owns each milestone's start (the `start` key) and its playoff need (`resume_points` holds `playoffs-start`).

- The record path stages and selects the milestone's start. `begin` answers `record` with the reason `start-switch` until that start is selected, so the 08-09 recording is never replayed for milestone 2.
- The playoff segment is a second recording. It is seeded from the clean regular-season recording's own last checkpoint and recorded with simdays' `playoffs: true` stop rule. A playoff miss reseeds from that same checkpoint, never from opening day.
- A milestone with a playoff segment is done only when a finished playoff recording and its whole parent chain replay clean in one `begin` step. One step means one engine HEAD.
- `ready` flips to true in the same jsb-native commit that adds this done check.

## Alternatives Considered

- **A registry that maps each milestone id to its own done function.** Rejected because: it adds a layer for one caller, and the predicate already reads everything it needs from `milestones.json`.
- **A synthetic target date past the season for the playoff record.** Rejected because: simdays waits for every scheduled game up to the target, the schedule file has no playoff games, and nobody has tested that stop condition.
- **Store the engine commit on each replay result and compare them.** Rejected because: it needs a new ledger field and a staleness rule, while the prefix replay already runs the parent chain on the current HEAD every step.

## Consequences

- Positive: milestone 1 and the 08-09 calendar behave as before, because every new branch reads a key milestone 1 does not have.
- Positive: a crash at any point of staging reruns safely, because a half-written start directory is deleted and staged again.
- Negative: the playoff segment has no recording of its own until the loop reaches the end of the regular season, so the first playoff run is untested against a real VM.
- Negative: milestone 3 (backlog issue 2351) adds its own start key when it lands.

## Names in the jsb-native code

The code lives in another repo, so this list gives a reader of this repo the exact strings to search for:

- `milestones.start` and `milestones.playoffs` read the current milestone's start and playoff need.
- `parity/starts.json` registers the starts. The live m2 `start` must name one of them.
- A staged start holds a `start.json` file. A rerun of staging leaves its bytes unchanged.
- A VM error while staging answers `retry` with the reason `start-stage-failed` and selects nothing.
- The done check returns the reason `milestone-start` when the recording does not come from the milestone's start, and `playoffs-segment` when the regular season is clean but the playoff recording is missing.

## References

- ADR-0300 ([JSB parity local mode](0300-jsb-parity-local-mode.md)) for the day PRs that the new done check holds back until the playoffs exist.
- The loop code is in the separate jsb-native repo: `loop.py`, `milestones.py` and `milestones.json` under `tools/parity_loop`.
