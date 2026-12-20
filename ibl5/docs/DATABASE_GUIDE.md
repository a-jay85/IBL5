---
description: Schema reference and query patterns for IBL5 database work.
last_verified: 2026-12-09
---

# IBL5 Database Guide

## Quick Reference

### ⚠️ SCHEMA VERIFICATION REQUIREMENT
**Always reference `ibl5/migrations/000_baseline_schema.sql` (and subsequent migrations) for table/column names and relationships.** Never assume database structures exist without verification. This prevents hallucination of non-existent tables.

### Current Status
- **124 Base Tables** (all InnoDB) + **28 Views** (counted 2026-11-14 on a `ci-seed.sql` stack after migration 217)
- **Foreign Keys:** 46 constraints implemented
- **Indexes:** 619 (including primary keys)
- **API Ready:** ✅ Complete (Timestamps, UUIDs, Views)

### Key Tables
- **Players:** `ibl_plr` (main), `ibl_hist` (VIEW over `ibl_plr_snapshots`)
- **Teams:** `ibl_team_info`, `ibl_standings`
- **Trade suggestion feedback:** `ibl_trade_suggestion_feedback` (GM hide feedback on trade ideas; UNIQUE (`tid`, `deal_key`)).
- **Retired franchise identities:** `ibl_franchise_era_branding` (`id`, `franchise_id`, `team_city`, `team_name`, `color1`, `color2`); UNIQUE on the era triple, FK `franchise_id` → `ibl_team_info.teamid` ON DELETE CASCADE. Holds colors for identities `ibl_team_info` no longer carries, such as the Seattle Supersonics. Seeded by migration 182 and read by the HeadToHeadRecords `teams` and `gms` matrices (ADR-0136).
- **Games:** `ibl_schedule`, `ibl_box_scores`, `ibl_box_scores_teams`
- **Contracts:** `ibl_fa_offers`, `ibl_trade_*` tables
- **Draft:** `ibl_draft`, `ibl_draft_picks`

## Schema Location
- **Baseline:** `/ibl5/migrations/000_baseline_schema.sql` (production snapshot)
- **Migrations:** `/ibl5/migrations/` (001+ alter the baseline)

## Database Architecture

### Engine Status
- **InnoDB Tables (124):** All base tables. ACID transactions, row-level locking.
- **Views (28):** Computed views replacing denormalized tables (stats, win/loss, awards, franchise history)

### API-Ready Features ✅
1. **Timestamps:** 19 tables have `created_at`, `updated_at` for caching/ETags
2. **UUIDs:** 5 critical tables (players, teams, games, etc.) for secure public IDs
3. **Views:** 28 database views replacing denormalized tables and optimizing API queries
   - `vw_player_current` - Current season player data
   - `vw_team_standings` - Real-time standings
   - `vw_team_awards` - All team awards (Div/Conf/Lottery from `ibl_team_awards`, IBL Champions from `vw_playoff_series_results`, HEAT Champions from `ibl_box_scores_teams`)
   - `vw_franchise_summary` - All-time wins/losses/winpct/playoffs/titles per team. Wins and losses are summed from `ibl_team_season_records` (game_type 1), which `RefreshTeamSeasonRecordsStep` refreshes each sim. Totals can lag a box-score edit by one sim cycle, the same window as ADR-0015. After a one-off box-score repair, run the refresher (or the next sim) to bring them current.
   - `vw_playoff_series_results` - Playoff series outcomes derived from box scores
   - `vw_current_salary` - Salary resolution (replaces CASE pattern)
   - `vw_career_totals` - Regular season career totals
   - `vw_series_records` - Head-to-head records
   - Plus 20 additional views for stats, win/loss, and schedule data

### Foreign Key Relationships (46)
Core data integrity constraints implemented:
- `ibl_hist.pid` → `ibl_plr.pid`
- `ibl_draft_picks.tid` → `ibl_team_info.teamid`
- `ibl_box_scores.gameid` → `ibl_schedule.Date`
- And 43 more... (see `000_baseline_schema.sql` for complete list)

## Best Practices

### For Queries
- Use prepared statements with mysqli or PDO
- Reference `000_baseline_schema.sql` for table structures
- Leverage existing indexes for WHERE/JOIN clauses
- Use database views for complex API queries

### For Migrations
- Place all migrations in `/ibl5/migrations/`
- Use numbered prefixes (e.g., `003_my_migration.sql`)
- Test on development database first
- Never modify production schema directly
- Migration PRs are dry-run against a **filtered clone of production** by the Deploy Rehearsal CI job (`.github/workflows/deploy-rehearsal.yml`). Content-dependent failures (FK / UNIQUE / NOT-NULL on accumulated rows) surface on the PR. **Caveat:** `ibl_box_scores`, `ibl_box_scores_teams`, `ibl_plr_snapshots`, and `ibl_plb_snapshots` are sampled to the two most recent seasons, so failures that depend only on *older* rows in those tables are not caught — see `ibl5/docs/decisions/0059-rehearse-migrations-against-prod-clone.md`.

### For API Development
- Use UUIDs for all public identifiers
- Implement ETags using `updated_at` timestamps
- Query database views instead of joining multiple tables
- Follow REST best practices (see API_GUIDE.md)

### Loading a Phase Snapshot Locally

Phase snapshots capture the exact DB state at each season phase transition. To load one into a local worktree:

1. **Pull snapshots from prod** (requires `PROD_SSH_HOST` in `.env` or environment):
   ```bash
   bin/phase-snapshot-pull
   # Files land in ibl5/backups/phase-snapshots/
   ```

2. **Start a worktree from a snapshot** (skips live prod sync):
   ```bash
   bin/wt-up <slug> --snapshot ibl5/backups/phase-snapshots/<season>-<phase-slug>.sql.gz
   ```

3. **Load into an already-running worktree:**
   ```bash
   bin/db-sync-prod <slug> --snapshot ibl5/backups/phase-snapshots/<season>-<phase-slug>.sql.gz
   ```

`bin/db-sync-prod --snapshot` runs the same schema_migrations backfill and `bin/db-migrate` replay as a live prod sync, so worktree-local migrations are applied on top of the snapshot.

### For Refactoring Validation
- **Always verify refactored code against production (iblhoops.net)**
- Compare database queries and output between localhost and production
- Ensure query results return identical data (same rows, same order, same values)
- Check that data transformations produce identical output
- If results don't match exactly, refactoring is not complete
- Use database tools (e.g., query comparison, row diffing) to identify discrepancies
- This prevents unintended behavior changes from refactoring

## Character Sets & Collation
- **Legacy tables:** latin1_swedish_ci (PhpNuke)
- **Modern tables:** utf8mb4_unicode_ci (Laravel, new features)
- **Recommendation:** Gradually migrate to utf8mb4 for international support

## Performance Notes
- InnoDB conversion provided 10-100x improvement on concurrent operations
- Composite indexes provide 5-25x speedup on multi-column queries
- Row-level locking enables API concurrency without bottlenecks

## Table Categories

### IBL Core Tables (`ibl_*` prefix)
- **Player Data:** plr (main), hist (VIEW over plr_snapshots)
- **Statistics:** *_stats, *_career_avgs, *_career_totals (multiple seasons)
- **Games:** schedule, box_scores, box_scores_teams
- **Team Management:** team_info, standings (team_history dropped Feb 2026, replaced by `vw_franchise_summary` and `vw_team_awards` views)
- **Operations:** draft, fa_offers, trade_* tables
- **Awards/Voting:** awards, votes_ASG, votes_EOY

### PhpNuke Legacy (`nuke_*` prefix)
- **CMS:** stories, stories_cat, topics, blocks, config, counter, stats_*
- **Status:** Being retired; 10 tables remain (see STRATEGIC_PRIORITIES.md Section 1)

### Auth Tables
- **`auth_users`:** Authentication (email, password, username, roles)
- **User-to-team mapping:** `ibl_team_info.gm_username`

## Common Query Patterns

### Get Player with Current Stats
```php
$query = "SELECT p.*, h.* FROM ibl_plr p 
          LEFT JOIN ibl_hist h ON p.pid = h.pid 
          WHERE p.pid = ? AND h.year = ?";
```

### Team Roster
```php
$query = "SELECT * FROM ibl_plr 
          WHERE tid = ? 
          ORDER BY ordinal";
```

### Using Database Views (API)
```php
$query = "SELECT * FROM vw_player_current WHERE uuid = ?";
```

## Migration History
- **Phase 1 (Nov 1, 2025):** InnoDB conversion, critical indexes ✅
- **Phase 2 (Nov 2, 2025):** Foreign key constraints ✅
- **Phase 3 (Nov 4, 2025):** API preparation (timestamps, UUIDs, views) ✅
- **Migration 026 (Feb 2026):** Created `vw_playoff_series_results` view ✅
- **Migration 027 (Feb 2026):** Replaced win/loss tables with computed views ✅
- **Migration 028 (Feb 2026):** Replaced 9 stats tables with computed views ✅
- **Migration 030 (Feb 2026):** Dropped `ibl_team_history`, created `vw_team_awards` and `vw_franchise_summary` views ✅

## Additional Resources
- Baseline Schema: `/ibl5/migrations/000_baseline_schema.sql`
- Migration Scripts: `/ibl5/migrations/`
- **[Development Guide](DEVELOPMENT_GUIDE.md)** - Refactoring and testing
- **[API Guide](API_GUIDE.md)** - API development best practices
- **[Refactoring History](REFACTORING_HISTORY.md)** - Complete refactoring timeline

## Opaque Column Glossary

Every column below carries a SQL `COMMENT` in `ibl5/migrations/000_baseline_schema.sql`; this section is the human-discoverable index over those comments, not a duplication of them.

### ibl_plr Rating Columns (4.14)

The backlog item originally listed 6 rating columns (`oo`, `od`, `dd`, `po`, `pd`, `td`); `ibl_plr` actually has **8** — `do` (Drive offense) and `to` (Transition offense) are equally opaque and documented here for completeness. All are `tinyint` on a 1–5 scale. The sibling `r_*` columns use the expanded naming convention.

| Column | Meaning | `PlayerData.php` property |
|--------|---------|--------------------------|
| `oo` | Outside offense rating | `ratingOutsideOffense` |
| `od` | Outside defense rating | `ratingOutsideDefense` |
| `do` | Drive offense rating | `ratingDriveOffense` |
| `dd` | Drive defense rating | `ratingDriveDefense` |
| `po` | Post offense rating | `ratingPostOffense` |
| `pd` | Post defense rating | `ratingPostDefense` |
| `to` | Transition offense rating | `ratingTransitionOffense` |
| `td` | Transition defense rating | `ratingTransitionDefense` |

Source: `ibl5/classes/Player/PlayerData.php`.

### Contract-Year Columns (4.15)

| Column | Meaning |
|--------|---------|
| `cy` | Current contract year — `0` = unsigned, `1`–`6` = year number |
| `cyt` | Contract total years — `1`–`6` |

ADR-0010 Tier 4 explicitly excluded these columns from the snake_case rename sweep.

### Single-Word Domain Columns (4.16)

| Column | Meaning |
|--------|---------|
| `bird` | Consecutive years with team for Bird Rights eligibility (nullable) |
| `exp` | Years of NBA experience — **not** "expiring contract"; `exp` = experience |

### po_phantom_games contract

`po_phantom_games` (TINYINT UNSIGNED, default 0) lives on `ibl_plr_snapshots` and on its twin `ibl_olympics_plr_snapshots`. Migration 179 added it and set it to 1 on every phase row of 24 pids for season_year 1993. Each of those players has a phantom playoff game counted in the PLR file's playoff games (`po_stats_gm`).

Rules for any code that touches it:

- **Write and promotion paths keep the raw count.** `PlrParserService` writes `po_stats_gm` straight from the PLR file. `PlrParserRepository::promotePriorSeasonSnapshots` copies `po_phantom_games` forward, and the snapshot upsert column list leaves it out so a re-parse never overwrites it.
- **Subtract only in a derived or display layer.** A reader of `po_stats_gm` computes `CAST(po_stats_gm AS SIGNED) - CAST(po_phantom_games AS SIGNED)`. Both columns are UNSIGNED, so a bare `po_stats_gm - po_phantom_games` raises MariaDB ERROR 1690 when the result would go negative. `RefreshIblHistStep` uses the same cast for the regular-season `stats_gm - phantom_games`.
- **Never subtract it in a box-score view.** `ibl_playoff_stats` and `ibl_playoff_career_totals` count `ibl_box_scores` rows, and `Season1993PhantomRepair` already deletes the 1993 phantom box rows. Subtracting there would correct the same game twice.
- **No reader exists yet.** As of this note no class or module reads `po_stats_gm`, and `ibl_hist` has no playoff columns. The olympics twin has no reader either and is exempt until one appears.

`ibl5/tests/PlrParser/PoPhantomGamesConsumerContractTest.php` enforces the second and third rules. A new file under `ibl5/classes` or `ibl5/modules` that reads `po_stats_gm` without the signed correction fails it, and so does a playoff view definition in the schema dump that mentions `po_phantom_games`.

### Stat Prefix Groups (4.17)

Consumed by `ibl5/classes/Player/Stats/PlayerStats.php`. The prefixes follow a `<scope>_<stat>` convention:

| Prefix | Meaning | Example |
|--------|---------|---------|
| `sh_*` | Season high | `sh_pts` |
| `sp_*` | Playoff season high | `sp_pts` |
| `ch_*` | Career high — **not** "championship"; `ch_` = career high | `ch_pts` |
| `cp_*` | Career playoff high | `cp_pts` |
| `s_dd` | Season double doubles | — |
| `s_td` | Season triple doubles | — |
| `c_dd` | Career double doubles | — |
| `c_td` | Career triple doubles | — |

Depth-chart codes (`dc_of`, `dc_df`, `dc_oi`, `dc_di`, `dc_bh`) are documented in `ibl5/docs/JSB_FILE_FORMATS.md`.

## Statement Time Cap (Web Requests)

Every web request caps each SQL statement at 10 seconds. `ibl5/db/db.php` and `Database\PdoConnection` run `SET SESSION max_statement_time = 10` right after they connect. MariaDB aborts a statement that runs longer with error 1969 (`Query execution was interrupted (max_statement_time exceeded)`) and frees the connection. A repository query that times out is logged on the `db` channel with its SQL, and the `mysqli_sql_exception` is rethrown.

The cap exists because one slow homepage query, added by the On This Day feature in [PR 3351](https://github.com/a-jay85/IBL5/pull/3351), held 28 of 30 `max_user_connections` for up to two hours. Normal pages finish in under 0.5 seconds.

- CLI runs keep no cap. That covers cron jobs, migrations, PHPUnit and `bin/` scripts (`PHP_SAPI === 'cli'`). `php -S` reports `cli-server` and is capped like LiteSpeed.
- The sim updater (`ibl5/scripts/updateAllTheThings.php`) and the admin pages `uploadDraftClass.php`, `import-demands.php`, `faprep.php`, `simSummaries.php` and `fa-demands.php` lift the cap with `StatementTimeout::disable()` after their admin check. `StatementTimeoutExemptionsTest` fails if any other file calls it.
- To change the cap, set `$dbStatementTimeoutSeconds` (an int from 0 to 3600) in `config.local.php`. A value of `0` turns the cap off. An unset, out-of-range or non-int value falls back to 10.

## Need Help?
- Check `000_baseline_schema.sql` for table structures and relationships
- Review existing queries in codebase for patterns
- Use database views for complex API queries
- Follow migration best practices for schema changes
