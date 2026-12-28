---
description: Rationale for removing the 9998/9999 preseason sentinel year and using real season years instead, with a cleanup pipeline step for the Preseason→Regular Season transition.
last_verified: 2026-12-25
---

# ADR-0011: Remove Preseason Sentinel Year (9998/9999)

**Status:** Accepted
**Date:** 2026-04-25

## Context

The update pipeline (`updateAllTheThings.php`) shares a single `Season` object across all steps. During Preseason, `ScheduleUpdater::extractDate()` mutated `$season->beginningYear` to 9998 and `$season->endingYear` to 9999. Because all downstream steps (standings, boxscores, JSB imports, power rankings) share the same `Season` reference, this mutation corrupted every subsequent step:

- **Standings**: `fetchTeamMap()` queries `ibl_league_config WHERE season_ending_year = 9999` — finds nothing, inserts nothing.
- **Boxscores**: games stored with dates in `9998-11-XX` to `9999-05-XX` — invisible to season-year-filtered queries.
- **JSB imports**: career stats, trade history, and records written with `season_year = 9999`.
- **Front page**: sim dates intentionally skipped during Preseason, so chunk leaders show last season's data.
- **Team accomplishments**: awards inserted for year 9999 ("9999 IBL Champion Clippers").
- **Schedule**: `.sch` file present in backup archives but never extracted (`ExtractFromBackupStep::EXTENSIONS` omitted `'sch'`).

## Decision

1. **Delete `Season::IBL_PRESEASON_YEAR`** and all 9998/9999 override logic. Preseason now uses the real season years from `ibl_settings`.

2. **Add `CleanupPreseasonDataStep`** to the update pipeline. On the first Regular Season sim (detected by: phase is Regular Season, no sim dates exist for the current season, and preseason boxscores are present), this step deletes preseason data from `ibl_box_scores`, `ibl_box_scores_teams`, `ibl_team_awards`, `ibl_jsb_history`, `ibl_jsb_transactions`, `ibl_rcb_season_records`, and `ibl_plr_snapshots`. The Regular Season `.sco` file re-imports all played games.

3. **Extend `deletePreseasonBoxScores()`** to accept `int $seasonBeginningYear` and cover November through December (preseason games extend into December).

4. **Add `'sch'` to `ExtractFromBackupStep::EXTENSIONS`** so the schedule file is extracted from backup archives.

5. **One-time migration** (`122_remove_preseason_sentinel_data.sql`) purges any existing year-9999 data.

## Addendum — preseason rows and sim dates (2026-12-25) <!-- slop-ok -->

- **Game type.** The Consequences section says preseason boxscores share `game_type` (1) with Regular Season games. Migration `188_retag_preseason_box_score_game_type.sql` now gives September rows `game_type` 4 (`Season::IBL_PRESEASON_GAME_TYPE`).
- **Sim dates.** The Consequences section says `BoxscoreProcessor::updateSimDates()` skips writes during Preseason. That method now has no Preseason check. `CleanupPreseasonDataStep` deletes the September rows from `ibl_sim_dates` when it runs.
- **Cleanup trigger.** Decision item 2 also requires that no sim dates exist for the current season. The step now checks only that the phase is `'HEAT'` and that September team box scores exist.

## Consequences

- Tables that auto-overwrite each run (`ibl_schedule`, `ibl_standings`, `ibl_power`) need no cleanup.
- `ibl_sim_dates` is already protected — `BoxscoreProcessor::updateSimDates()` skips writes during Preseason.
- Preseason boxscores share the same `game_type` (1) and `season_year` as Regular Season games. The cleanup step runs before boxscore processing, so there is no collision window.
- 8 production files and 5 test files updated. The `IBL_PRESEASON_YEAR` constant is fully removed.

## Enforcement

- Destructive migration (`122`) triggers this ADR requirement.
- New pipeline step (`CleanupPreseasonDataStep`) is covered by unit tests.

## Addendum — preseason cleanup drift (2026-10-25) <!-- slop-ok -->

The Decision above is unchanged. Three of its figures no longer match the code.

- **Decision item 2.** The original says cleanup runs "on the first Regular Season sim". `ibl5/classes/Updater/Steps/CleanupPreseasonDataStep.php` now skips unless the phase is `'HEAT'`, so it runs on the first HEAT sim.
- **Decision item 3.** The original says the delete covers "November through December". `BoxscoreRepository::deletePreseasonBoxScores()` in `ibl5/classes/Boxscore/BoxscoreRepository.php` now deletes `-09-01` to `-09-30` of the season's beginning year.
- **Decision item 4.** The original says to add `'sch'` to `ExtractFromBackupStep::EXTENSIONS`. In `ibl5/classes/Updater/Steps/ExtractFromBackupStep.php` that constant is now `[]`. Every file type is read straight from the archive by `JsbSourceResolver`, so no extension list is needed.
