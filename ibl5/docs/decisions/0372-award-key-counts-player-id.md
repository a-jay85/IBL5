---
description: ibl_awards is unique by year, award, name and player ID, a missing ID counts as 0, and a trigger keeps name-only writes from adding a second copy.
last_verified: 2026-12-23
---

# ADR-0372: The award key counts the player ID

**Status:** Accepted
**Date:** 2026-12-22

## Context

`ibl_awards` was unique by `(year, award, name)`. Two players who share a name and win the same award in one season, such as a title or an All-Star spot, could store only one row. The second player's award had nowhere to go, so no page could show it as his.

Some rows have no `pid`, because their name fits no player or more than one. MariaDB lets NULLs repeat in a unique key, so adding `pid` to the key would let those rows be stored twice. Production PHP from before migration 244 writes awards by name alone, and it runs on the new schema during a deploy and after a code rollback.

## Decision

Migration 249 adds a stored column `pid_key`, equal to `COALESCE(pid, 0)`, and makes `(year, award, name, pid_key)` the unique key. The same `ALTER` drops the old key.

The trigger `trg_awards_name_only_insert` handles an insert with no `pid`. When a row with the same year, award and name already has a `pid`, the trigger gives the new row the lowest one, so the unique key catches the repeat.

Writers compare names without apostrophes or quote marks. The column collation also ignores case, accents and trailing spaces. A writer that knows the `pid` first takes over a row stored under that name with no `pid`, then inserts. `AswRepository`, `AwaRepository` and `OffseasonRepository::insertChampionAwards()` do this.

The other writers find the `pid` this way:

- **Votes.** A ballot entry holds a name and a team. The writer matches the name in `ibl_plr` and uses the team to settle a shared name. When that finds no single player, it looks the name up the way it does for `Leaders.htm`.
- **`Leaders.htm`.** The writer matches the name in that season's `ibl_hist` and `ibl_plr_snapshots` rows, and uses the team to settle a shared name. It reads `ibl_plr` only when neither table has the name. `ibl_hist` holds only players with games, so the snapshots show a namesake who has none. The backfill, migration 245, follows the same rules without the team.
- **Unclear winner.** When two players fit, or nobody does, the row is stored without a `pid`, and the admin message says which. One row holds two such winners of one award.
- **Finals MVP.** The form has only a name, so it stays unlinked unless one player fits, and the message says why.
- **`.awa` import.** It takes over a stored row with no `pid` under the full name or the shortened `.car` name. A player who is not in `ibl_plr` stays unlinked, even when a namesake is, and the updater log says so.
- **Updater.** When last season has stat-leader rows with no `pid`, `PriorSeasonEndOfSeasonImportStep` reads the `.awa` file again. This pass only fills in a `pid` and adds no rows.

| `ibl_awards` writer | Passes a `pid`? | Takes over a row with no `pid`? |
|---|---|---|
| `AwaImporter` | Yes, when the `.awa` player number is in `ibl_plr`. Otherwise the row has none. | Yes, under the full name or the `.car` name |
| Control Panel award generation | Yes, when one player fits | Yes. It skips a filled stat-leader spot, unless that row has no `pid`. |
| Control Panel Finals MVP | No. The repository looks up the name. | Yes, when one player fits the name |
| `AswRepository` | Yes, from the `.asw` roster | Yes |
| `OffseasonRepository::insertChampionAwards()` | Yes, from the roster snapshot | Yes |

## Alternatives Considered

- **A plain key on `(year, award, name, pid)`**. Rejected because: two rows with no `pid` would both be stored. `AwardsUniquePerPidTest` fails on that key.
- **Store 0 in place of a NULL `pid`**. Rejected because: every reader and the backfill treat NULL as "unknown winner".
- **No trigger, with the check in PHP only**. Rejected because: production's older PHP would add a second copy during a deploy or after a rollback.

## Consequences

- Positive: two players who share a name each keep a title or an All-Star award.
- Positive: the new key is wider than the old one, so no stored row can clash and none is removed or changed.
- Neutral: a page that reads awards by name sees two rows for such a pair. Those queries keep one row per year, award and name, so the page shows the award once, as before.
- Negative: the old key can return only while no two rows share a year, award and name.
- Negative: a rule now lives in the database, where a reader of the PHP will not see it.

## References

- `ibl5/migrations/249_awards_unique_per_pid.sql`
- `ibl5/tests/DatabaseIntegration/AwardsUniquePerPidTest.php`
- `ibl5/classes/JsbParser/Repositories/AswRepository.php`
- `ibl5/classes/JsbParser/Repositories/AwaRepository.php`
- `ibl5/classes/OffseasonChecklist/OffseasonRepository.php`
- `ibl5/classes/JsbParser/Repositories/ResolvesAwardPid.php`
- `ibl5/classes/Voting/VotingRepository.php`
- `ibl5/classes/LeagueControlPanel/LeagueControlPanelAwardGenerationService.php`
- `ibl5/classes/LeagueControlPanel/LeagueControlPanelProcessor.php`
- `ibl5/classes/JsbParser/Importers/AwaImporter.php`
- `ibl5/classes/Updater/Steps/PriorSeasonEndOfSeasonImportStep.php`
