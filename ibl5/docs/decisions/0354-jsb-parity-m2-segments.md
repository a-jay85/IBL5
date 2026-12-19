---
description: ADR-0354. The JSB parity loop runs milestone 2 with its own staged start (the 07-08 season) and a second playoff recording, and counts the milestone done only when both segments replay clean on one engine HEAD.
last_verified: 2026-12-19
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
- The playoff segment is a second recording. It is seeded from the clean regular-season recording's own last checkpoint and recorded with simdays' `playoffs: true` stop rule. A playoff miss reseeds from that same checkpoint.
- A milestone with a playoff segment is done only when a finished playoff recording and its whole parent chain replay clean in one `begin` step. One step means one engine HEAD.
- `ready` flips to true in the same jsb-native commit that adds this done check.

## Alternatives Considered

- A registry that maps each milestone id to its own done function. Rejected because it adds a layer for one caller, and the predicate already reads everything it needs from `milestones.json`.
- A synthetic target date past the season for the playoff record. Rejected because simdays waits for every scheduled game up to the target, the schedule file has no playoff games, and nobody has tested that stop condition.
- Store the engine commit on each replay result and compare them. Rejected because it needs a new ledger field and a staleness rule, while the prefix replay already runs the parent chain on the current HEAD every step.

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

## Addendum 2026-12-16: jsb-m3-offseason-record (offseason phase recorder, Contract B)

Milestone 3 needs JSB's End Season and Training Camp phases, with every random draw. A new recorder in jsb-native runs one phase on the offseason test VM and writes one folder. The other milestone 3 parts read that folder and call that entry point, so this addendum fixes both.

**Output folder (Contract B).** `pre/` is the save before the phase and `post/` is the save after it. The draws are the ones between tracehost marks 1 and 2. `jsb_draws.json.gz` is always there. `jsb_callers.json.gz` is there only when the hook has caller wrappers.

```text
phase.json            {"format":"jsb-offseason-phase/1","phase":"end-season"|"camp"}
pre/IBL5.plr          pre/IBL5.lge
post/IBL5.plr         post/IBL5.lge
replay.json           {"format":"jsb-replay/1","games":[[v,...]]}   not compressed, one list
jsb_draws.json.gz     jsb_callers.json.gz
```

**Entry point.** Callers use `record_phase(cfg, phase, pre_dir, out_dir, *, attempts=2) -> int` in `offseason_record.py` under `tools/parity_loop`. The command line takes `--phase`, `--pre` and `--out`. It returns 0 when the folder is written, and 2 for a bad command line. Every other code has a failure kind:

| Code | Kind | Tried again |
|---|---|---|
| 3 | `jsb-died` | yes |
| 7 | `config` | no |
| 8 | `unknown-popup` | yes |
| 9 | `not-done` | yes, when time ran out |
| 10 | `phase-blocked` | no |
| 11 | `hook-not-ready` | yes |
| 12 | `no-draws` | no |
| 13 | `transport` | yes |

A failed run writes no output folder. It writes `failure.json` with the kind, the code, the number of attempts and the pop-up dumps into `<out>.attempts/`. Each attempt keeps its logs in `attempt-<n>/` there. A bad phase name, config or pre save returns 7 before that folder is made.

**Rerun rule.** Every attempt first restores the whole live folder on the VM from a full copy of the pre save, with `robocopy /MIR`. The hash of the pre save names that copy, and a `.complete` file marks it as whole only after the build ends. The mirror leaves out `jumpshot.exe`, because Defender quarantines copies of it.

**Baseline.** The recorder needs a clean copy of `C:\JSB` at `C:\JSB_work\offseason\pristine` and returns 7 without it. The probe removed its own copy, so the loop routing work makes the copy once before its first run:

```powershell
robocopy C:\JSB C:\JSB_work\offseason\pristine /MIR /XF jumpshot.exe
```

**Start state.** End Season starts from the 13 save files of the season 1 checkpoint, laid over the baseline. The other league files (`.car`, `.his`, `.ret`, `.awa`) come from the test VM's own `C:\JSB`.

**Milestones 1 and 2.** `STAGED_TOOLS` and the four staged files did not change. The recorder stages `offseason.py` by its own path.

**Probe.** Both phases ran on the test VM on 2026-12-16 with nobody clicking. End Season gave 64,342 draws and Camp gave 25,790. The VM's `jumpshot.exe` has SHA256 `EC3F305CCAE64D1D6F301D82BC98A2A4571A6B1486E6E8E3E21427F4457C5288`, the same as the parity VM. The recordings are in `parity/offseason-probe` in jsb-native.

## Addendum 2026-12-16: M3 offseason segments and season 2

Milestone 3 plays two seasons back to back with one offseason between them. The loop now records and checks that whole chain by itself, and `milestones.json` marks the milestone ready.

**Order.** The 07-08 season and its playoffs come first, then End Season, then Camp, then the 08-09 season and its playoffs. `next_offseason` names the phase to record, and only after the last replay found season 1 clean. Real roster moves go into the save before Camp and again before season 2. Each phase starts from the save the step before it left. The stored phases are listed in `jsb-native/parity/offseason/index.json`, which is written last so a crash leaves nothing half kept.

**Season 2.** It keeps season 1's start. The ledger flag `m3_season` turns it on, and `season2_active` reads that flag only when the current milestone has a second season. Its recordings carry `segment` set to `season2` next to their own `rec-` id. The first one has no parent and names the Camp recording it started from. Its calendar comes from the save itself. If a stored End Season or Camp goes missing while season 2 is on, `heal` turns season 2 off before the calendar is read. The loop goes back to season 1's last recording and records the missing phase again.

**Done check.** `_segment_gap` answers with a reason until one step has replayed every segment clean on one engine HEAD. The reason names the gap, such as `playoffs-segment`, and is `m3-chain` when there is no more exact name. Nothing clean is kept from an earlier step. If the engine HEAD moves during the step, the step counts for nothing and runs again. A phase recorded from an older season 1 save is dropped and recorded again. When a season 1 recording misses after season 2 has begun, the loop holds season 2, works on season 1, and comes back.

**Offseason misses.** The port runner needs a trace of one function call, and an offseason recording has none. So a miss fires a plan with `bin/plan-now --kick`, at most once a day for the same miss. It never enters `week["first_mismatch"]`, never reaches `_dispatch_row` and never calls `vm.restore`. After the fix merges, the loop replays the stored phases again without recording them again.

**Disk space.** The loop checks free space before it records. It deletes only replay day folders, which every replay rebuilds. It never deletes a recording. If space is still short it answers `retry` with the reason `disk-low`.

**Probe.** A script runs one full `begin` on scratch copies of both repos. It fails if the answer is `milestone-not-ready` or `start-not-default`.

## Addendum 2026-12-18: M4 settings week, M5 settings season, port claims and re-arm

The first three milestones replay saves where almost every depth-chart setting is zero. Two more milestones cover saves where the settings are set.

**New milestones.** `m4-settings-week` plays the first seven days of a league whose depth charts were made up to use every setting. `m5-settings-season` plays one whole real season, regular season and playoffs, from a league whose owners had set their depth charts. Each one starts when the milestone before it is done. A milestone may now carry a `days` count. The loop cuts the calendar to that many days, and every check that spans the season uses the cut calendar.

**Pinned start.** The start `0809-settings-week` is the clean save of the test league plus one stored depth-chart file. The registry holds the SHA256 of that file. A file with other bytes stops the stage with `start-plb-sha-mismatch` before anything is copied.

**Port claims.** Before the loop ports a routine, it looks for an open pull request or an unfinished plan that already names the routine's address. A hit answers `port-claimed-elsewhere` and the row waits. If the loop cannot run that check, it answers `port-claim-check-unavailable` and the row waits too. The loop skips its own port branches and its own integration branch, because those name the routines it has just fixed.

**Coverage line.** The loop's reports do not carry this line. A person gets it by running `tools/parity_loop/settings_coverage.py` in jsb-native by hand. The line starts with `settings dice places hit`. It counts the dice calls that only run when a setting is on, out of the 22 known ones.

**Re-arm.** The loop disables its hourly watcher when the last milestone is done. A plain install cannot load a disabled label. `bin/jsb-parity-watch-setup --rearm` enables the label first and then installs. After the merge, `bin/post-merge-steps/jsb-parity-rearm` runs it, starts the watcher and waits for launchd to count one more clean run. The scheduled task is turned on by a Claude session, since a shell script cannot do it.

## Addendum 2026-12-18: the loop measures which JSB branches its recordings run

A replay only proves the engine right on the JSB code a recording ran. The loop now counts that code. A branch here is one side of a conditional jump inside a game routine. The code is in `tools/branch_coverage/` in jsb-native, and nothing it captures comes into this repo.

**Markers.** While the loop records a game day, it can place a one-time marker on each branch. At its first hit inside a game routine, a marker writes one byte and removes itself. A hit outside a game routine does nothing, and the marker stays. It reads and changes nothing in JSB. A branch that cannot be marked safely, such as one that is too short, is reported as `unmeasured`.

**Trial first.** Markers stay off until a trial on the test VM passes. The trial records the same days with and without markers. It passes only when every dice roll matches, the recording takes at most 1.5 times as long and at least 85% of branches can carry a marker. `trial.json` holds the verdict. While it says `pending`, the loop's `begin` answers `branch-trial` and runs the trial itself once the VM is up.

**Report.** `python3 -m tools.branch_coverage report` writes `report.md`, which counts each routine's `ran`, `never-ran` and `unmeasured` branches. `report.json` also lists the ids of the `never-ran` branches. A branch that shares its target with another path never counts as `ran`, because the marker cannot tell which path arrived.

**Sorting.** Every never-run branch gets an entry in `triage.json`. It is `reachable` (a season can get there), `unreachable`, or `text` (it only picks words on screen). Each entry says why. `check` exits 1 while a never-run branch has no entry. `begin` answers `branch-triage` when a recording leaves new branches unsorted.

**Filing.** A branch that can happen and is not ported becomes a backlog issue. `begin` answers `branch-file` for this. Each branch gets its own issue. A branch that already has an issue, open or closed, is never filed again. There is no limit per run.

**Engine map.** `engine_map.json` ties JSB addresses to engine functions. A check fails when a listed function or a cited address no longer exists.

**Names in the jsb-native code.** These are the exact strings to search for there:

- `inventory.py` writes `branches.json`. `PATCH_BYTES` is the space a marker needs, and a branch with less room is `unmeasured`.
- `marker_hook.js` is the marker script. Its `l.detach();` call removes a marker after the first hit inside a game routine.
- `loop_hook.py` is what the loop calls. `pending_action` picks the next step. `JSB_BC_MARKERS` set to `on` or `off` overrides the trial verdict, any other value is an error, and unset or empty follows `MARKERS_DEFAULT_VERDICT`.
- `trial.py` holds the limits, such as `SLOWDOWN_BOUND`.
- `universe.py` reads the starting routines and the dice routines from `roots.json`. The raw dice routine at `0x60b20c` is listed there as `0x0060b20c`.
- `triage.py` is the `check` command and `engine_map.py` is the `map-check` command.
- `filer.py` files the issues. `CODE_SHAPES` rejects any text that looks like decompiled code. `BC_GH` names another `gh` program for tests.
- `test_branch_coverage_report.py` checks all seven dice rolls in one routine against a list checked by hand. The list is in `branch_coverage_fixtures/`, next to the test in `tools/parity_loop/tests/`.
- `emulate.py` does not exist. It is a fallback to build only if a trial fails.
