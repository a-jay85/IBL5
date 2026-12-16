# Database Migrations

This directory contains SQL migration scripts to improve the IBL5 database schema.

## Overview

These migrations improve the IBL5 database schema in a phased approach to minimize risk and downtime.

## Auto-Rollback Compatibility (New Migrations)

The production deploy workflow automatically reverts the last commit if post-deploy smoke tests fail. The runner never rolls back schema, so a reverted commit deploys old PHP code against the new schema. A reverted data-changing migration that shipped a down file is undone on that deploy (see Down files and automatic undo). For this to work safely, **new migrations must be backward-compatible** with the previous PHP version:

1. **Additive only**: Add columns with `DEFAULT` values or `NULL`; never remove or rename columns in the same deploy as PHP code that reads the new name
2. **No irreversible data transforms**: Data migrations that destroy the old format cannot be auto-rolled back; use a two-step deploy (schema first, data transform after confirming stability)
3. **Backward-compatible indexes**: Adding indexes is safe; removing indexes that existing PHP code depends on is not
4. **Two-step pattern for breaking changes**: Deploy 1 adds new column + PHP reads both old and new. Deploy 2 (after Deploy 1 is stable) removes old column.
5. **Slow migrations ship first**: The deploy pulls new code before it runs migrations, so for a few seconds new PHP runs against the old schema. If a migration is slow (a big backfill or table rebuild) and the same PR's PHP reads its new column, split it into two PRs. Ship the migration first, then the code that reads it.

If a reverted deploy still fails smoke tests (because the old code is incompatible with the new schema), the workflow sends a "manual intervention required" notification instead of reverting again.

### Enforcement

The `old-code-compat` job in `.github/workflows/migration-safety.yml` enforces this rule on every pull request that touches `ibl5/migrations/`. It builds a scratch database at the PR-head schema with `ibl5/bin/run-migrations-ci`, imports the production branch's `db-seed.sql`, and runs the production branch's `--group database` PHPUnit suite against it. When that suite fails, the job fails and names the migration whose dropped or renamed identifier appears in the failure text. The script is `bin/check-old-code-compat`, and ADR-0155 records the design.

A contract-phase change that removes something production still reads fails this job on purpose. When the break is intended, add a marker with a reason of at least 20 characters. Put it on an added line of the migration:

```sql
-- rollback-incompatible: <reason>
```

or in the PR body:

```html
<!-- rollback-incompatible: <reason> -->
```

The `destructive-migration:` marker does not bypass this job. Accepting data loss and accepting a broken rollback are separate decisions. Dropping a column that production no longer reads needs no marker, because production's tests still pass.

The job runs only on pull requests, so the PR-body marker is always visible to it. `run-migrations-ci` skips `.php` data migrations, so a PR that changes only `.php` migrations builds the same schema as master and passes without testing anything new. The check covers the code paths production's database-integration tests exercise and nothing beyond them.

Deploys that bring new migration files also take a full database dump first. The dump lands in `~/backups/db-predeploy/` on the prod host and the newest 10 are kept. To restore one, run `gunzip -c <file> | mysql <db>` on the host.

## Destructive Migration CI Scan

The `migration-safety.yml` workflow includes a **destructive migration scan** (`bin/check-destructive-migrations`) that blocks PRs and pushes containing these patterns in new or modified `.sql` and `.php` files under `ibl5/migrations/`. The scan works on whole statements: statements are split on `;` outside strings and comments, comments are removed and string literals masked, and a statement is scanned when any of its lines is added. `DELIMITER` blocks are not understood, and a `WHERE` inside a subquery counts as the statement's `WHERE`. In `.php` migrations SQL is read from string literals, heredocs and nowdocs, with dotted concatenation joined:

| Pattern | What it catches |
|---------|----------------|
| `drop-column` | `ALTER TABLE ... DROP COLUMN` |
| `drop-table` | `DROP TABLE` (suppressed when `IF EXISTS` + matching `CREATE TABLE` in same file) |
| `truncate` | `TRUNCATE [TABLE] ...` |
| `rename-column` | `ALTER TABLE ... RENAME COLUMN`, or `CHANGE [COLUMN] <old> <new>` with different names |
| `add-not-null-no-default` | `ADD COLUMN ... NOT NULL` without `DEFAULT` |
| `tighten-not-null` | `MODIFY [COLUMN] <col> ... NOT NULL`, or same-name `CHANGE`, without `DEFAULT` (false positive if the column was already `NOT NULL`; use the bypass marker) |
| `drop-index` | `DROP INDEX` / `DROP KEY` (suppressed when the same file adds an index with the same name) |
| `rename-table` | `RENAME TABLE ...` or `ALTER TABLE ... RENAME TO\|AS ...` |
| `delete-no-where` | `DELETE ... FROM` with no `WHERE` anywhere in the statement |
| `update-no-where` | `UPDATE ... SET` with no `WHERE` anywhere in the statement (`UPDATE ... JOIN` counts; `INSERT ... ON DUPLICATE KEY UPDATE` does not) |
| `rewrite-no-backup` | `UPDATE ... SET ... WHERE` or `DELETE ... WHERE` on an added line with no earlier backup fill in the same file or no undo script (see Reversible Data-Rewrite Migrations). Diff modes only. |
| `down-file-missing` | A data-rewrite statement in a `.sql` migration with no `<stem>.down.sql` beside it (see Down files and automatic undo). Diff modes only. |
| `down-not-dml` | A statement in a `.down.sql` file that is not `INSERT`, `UPDATE` or `DELETE`. Diff modes only. |
| `narrow-type` | `MODIFY` / `CHANGE` to a narrower type. The old type comes from `ibl5/docs/schema/current-schema.sql`, then a same-file definition; a column the dump does not know fires as unresolved |
| `drop-recreate-existing` | `DROP TABLE IF EXISTS` + `CREATE TABLE` of a table that already exists in the schema dump, the baseline, or an earlier-numbered migration |

The file `000_baseline_schema.sql` is always excluded from scanning.

### Bypass markers

When a destructive operation is intentional and reviewed, add a bypass marker that names each accepted trigger. A marker suppresses only the triggers it names.

**Per-file** (SQL comment on an added line, or a `//`, `#` or `/* */` comment in a `.php` migration):
```sql
-- destructive-migration[drop-column,drop-index]: <reason at least 20 characters>
```

**Per-PR** (HTML comment in the PR body, applies to every scanned file):
```html
<!-- destructive-migration[update-no-where]: <reason at least 20 characters> -->
```

Known tags: `drop-column`, `drop-table`, `truncate`, `rename-column`, `add-not-null-no-default`, `tighten-not-null`, `drop-index`, `rename-table`, `delete-no-where`, `update-no-where`, `narrow-type`, `drop-recreate-existing`, `rewrite-no-backup`, `down-file-missing`, `down-not-dml`. An unknown tag is an error. The reason must be at least 20 characters. Short reasons are rejected.

An untagged marker (`-- destructive-migration: <reason>`) is rejected in `--staged` and `--since` modes. `bin/check-destructive-migrations --full-scan` audits every tracked migration and still honours untagged markers, so historical files scan the same as before.

DDL run through a prepared statement is scanned too. For `PREPARE n FROM @v` the scanner takes the nearest preceding `SET @v = ...`, and scans each string literal in it that starts with `ALTER`, `CREATE`, `DROP`, `RENAME`, `TRUNCATE`, `DELETE` or `UPDATE` as a statement of its own. A hit is reported at the SET's line, so put any bypass marker on an added line of the same file as usual. The `'SELECT 1'` no-op branch of the usual `IF(<guard>, '<DDL>', 'SELECT 1')` idiom is skipped. SQL assembled with `CONCAT(...)` or bound by `SELECT ... INTO @v` is not scanned.

## Reversible Data-Rewrite Migrations

A migration that replaces existing values or deletes rows must keep the old data and ship a way to put it back. Reverting the merge does not undo an applied `UPDATE`. Migration 205 rewrote `ibl_gm_tenures.gm_display_name` with no copy, so its old values are gone.

The destructive scan enforces this with the `rewrite-no-backup` trigger. It runs on added lines (`--staged`, `--since`). `--full-scan` skips it, so applied migrations are not re-judged. The `down-file-missing` and `down-not-dml` triggers run in the same two modes, and `--full-scan` skips them too.

### What the trigger flags

- `UPDATE ... SET ... WHERE ...`, including `UPDATE ... JOIN`.
- `DELETE ... FROM ... WHERE ...`.

Statements with no `WHERE` keep their `update-no-where` and `delete-no-where` tags.

A `SET` passes as a backfill when its `WHERE` is a plain `AND` chain that holds `<col> IS NULL` for every assigned column, with the same table qualifier the `SET` uses. It only fills empty cells, so nothing is lost. A `WHERE` that holds `OR`, `||`, `XOR`, `NOT`, `!`, parentheses or a subquery counts as an overwrite, and so does every other `WHERE`.

### What satisfies it

The rewriting file needs both of these for each table it rewrites. In a multi-table `UPDATE` that is each table a `SET` column belongs to. In a multi-table `DELETE` it is each table in the delete list.

1. A backup fill earlier in the same file. This is an `INSERT IGNORE INTO <name> ... SELECT ... FROM <table>` placed before the rewrite, where `<name>` contains `backup`. Create the table with `CREATE TABLE IF NOT EXISTS ... LIKE`, as migrations 167 and 183 do. The `CREATE` may live in an earlier migration. The fill must live in the rewriting file.
2. An undo script in an `undo/` folder beside the migration, named after the migration's stem, for example `ibl5/migrations/undo/NNN_slug.sql` (example).
3. A down file beside the migration, named `<stem>.down.sql`. New data-rewrite migrations need it (trigger `down-file-missing`). The `undo/` script stays valid for `rewrite-no-backup`, and a down file also meets that trigger's undo-script half.

```sql
-- ibl5/migrations/NNN_slug.sql
CREATE TABLE IF NOT EXISTS my_table_backup_NNN LIKE my_table;
INSERT IGNORE INTO my_table_backup_NNN
  SELECT * FROM my_table WHERE status = 'old';
UPDATE my_table SET status = 'new' WHERE status = 'old';
```

```sql
-- ibl5/migrations/undo/NNN_slug.sql
UPDATE my_table, my_table_backup_NNN b
  SET my_table.status = b.status
  WHERE my_table.id = b.id;
-- for a DELETE, restore the rows instead:
-- INSERT IGNORE INTO my_table SELECT * FROM my_table_backup_NNN;
```

### Down files and automatic undo

- The file is `NNN_slug.down.sql` beside `NNN_slug.sql`. Every runner skips it as an up migration. `.php` migrations cannot have one.
- `php ibl5/bin/migrate` stores the down text and the up file's SHA-256 in `migrations.down_sql` and `migrations.up_sha256` when it applies the up. A `git revert` deletes both files, so the stored copy is the only one the undo uses.
- On each deploy the runner looks for applied rows with stored down SQL whose file is gone. It runs their down SQL newest first, each in one transaction with the delete of its `migrations` row, then applies pending migrations.
- It stops the deploy with a non-zero exit and changes nothing when a migration applied after a reverted one still exists, when a vanished row inside that run has no stored down SQL, or when a vanished row's checksum matches a current file (a rename). Vanished rows with no stored down SQL that are older than the run are ignored, as before.
- A down file holds only `INSERT`, `UPDATE` and `DELETE`, with no `;` inside a string literal, and restores only InnoDB tables. Its first line is `-- restores: table_a, table_b`.
- Backup-table pattern: the up creates the table with `CREATE TABLE IF NOT EXISTS ... LIKE`, fills it with `INSERT IGNORE INTO <backup> SELECT * FROM <table> WHERE ...`, then rewrites. The down restores deleted rows with `INSERT IGNORE INTO <table> SELECT * FROM <backup>` and overwritten values with a joined `UPDATE ... WHERE`. Rows come back with the same primary key (`table_id`). A script that re-inserts typed-in values gives them new ids.
- A later migration drops the backup table. Until then the pair can be reverted. After it, the guard stops a revert of the older migration because the dropping migration still exists.
- Never rename, renumber or squash an applied migration that has a down file. The runner stops on a byte-identical rename. It cannot tell an edited rename or a squash from a revert.
- `bin/predeploy-db-snapshot` dumps the database before any deploy that adds or deletes a migration file. That dump is the backstop.
- The hand-run undo scripts in `ibl5/scripts/undo/` stay where they are.

### Undo script rules

- `bin/db-migrate` and `ibl5/bin/run-migrations-ci` glob only top-level `*.sql`, so a file in `undo/` never runs on its own. An operator applies it by hand, the way `bin/rollback-phantom-repair` restores the phantom-repair backups.
- Join with a `WHERE`, as above. The scan exempts `undo/` files from `rewrite-no-backup` only, so a restore with no `WHERE` still trips `update-no-where`.
- Never `DROP`, `TRUNCATE`, or `RENAME` in an undo script. The merge-danger check reads every `.sql` under `ibl5/migrations/` recursively and treats those statements as one-way.
- Drop the backup table in a later migration once the rewrite has held. That `DROP TABLE` trips `drop-table` and needs its own marker.

### When there is nothing to keep

Some rewrites lose nothing of value, such as a column an importer rebuilds on every run. Mark the statement with `-- destructive-migration[rewrite-no-backup]: <reason of at least 20 characters>` and say why the old values do not matter.

## Automated Migration Runner

Migrations are applied automatically during deployment via `ibl5/bin/migrate`. The runner:

1. Scans this directory for `.sql` and `.php` files
2. Compares against the `migrations` tracking table
3. Executes any pending migrations in order
4. Records each successful migration with a batch number

### Naming Convention for New Migrations

Use a sequential numbered prefix, taken from `bin/next-migration`:

```
NNN_description.sql
```

Example: `162_correct_game_of_that_day_comments.sql`

**Do not use timestamp-based filenames (`YYYYMMDD_HHMMSS_description.sql`) for new migrations.** The PHP runner (`ibl5/bin/migrate`) does apply them, but the CI runner (`ibl5/bin/run-migrations-ci`) selects files matching `^[0-9]{1,3}[a-z]?_` only, so a timestamp-named migration is skipped by every CI-built database — the schemas behind `tests.yml` and `e2e-tests.yml` simply lack it. A schema-changing one eventually surfaces as a `schema-parity-check` failure in `migration-safety.yml` (the bash path and the PHP path build different schemas); a data-only one diverges nothing and is never caught at all. The `migration-naming-check` job in the same workflow whitelists new `.sql` names to `NNN_description.sql`, so a timestamp (or any other shape) cannot land by accident.

The same applies to bare descriptive names (`add_*`, `fix-*`) — `run-migrations-ci` skips those too. Every `.sql` file in this directory already carries a numbered prefix; the surviving descriptive names are `.php` data migrations, which the CI runner does not apply at all.

### Sort Order

The runner executes migrations in this deterministic order:
1. **Numbered** (`001_*` through `999_*`) — natural sort
2. **Non-numbered** (`add_*`, `fix-*`, `create_*`, `migrate_*`) — alphabetical
3. **Timestamp-based** (`20260226_*`) — natural sort. Supported by the PHP runner, but **not** a naming option for new migrations — see the naming convention above.

### Numbering Gaps Are Intentional

The numbered migration sequence has gaps — numbers with no corresponding file. As of this writing the absent numbers in the `001`–`151` range are:

**018, 019, 020, 021, 022, 023, 111, 136, 146, 147, 148**

These gaps are **expected and harmless**. A number is intentionally absent when no migration file carries that numeric prefix and nothing in the sequence references it. Gaps arise when a number was reserved in a development branch (via `bin/next-migration`) that was later squashed, renumbered, or abandoned before merge — a normal artifact of multiple branches developing migrations in parallel. No migration was "lost."

**Rules for new migrations:**

- **Never reuse a gap number.** Do not "fill in" `019` or `111`. Filling a gap would place a brand-new migration *earlier* in natural-sort order than migrations that already ran in production, risking out-of-dependency-order execution on a fresh install.
- **Always take the next number after the current maximum** — run `bin/next-migration`, which prints the next available prefix by inspecting the main checkout. It considers numbered prefixes only, so an unmerged timestamp-named file in the tree cannot skew the number it hands out.

A handful of historical migrations carry a letter suffix (`033b`, `037b`, `037c`, `044b`). These share a base number with their unsuffixed sibling and sort naturally **after** it; they are legacy artifacts, not a convention to extend — prefer the next sequential number for new work. CI enforces this: the `migration-naming-check` job in `.github/workflows/migration-safety.yml` accepts only `NNN_description.sql` for newly added `.sql` files, so a letter suffix is rejected.

### CLI Usage

```bash
# Show pending migrations
cd ibl5 && php bin/migrate --status

# Run all pending migrations
cd ibl5 && php bin/migrate

# Seed tracking table with existing migrations (one-time bootstrap)
cd ibl5 && php bin/migrate-seed
```

## Migration Files

### 001_critical_improvements.sql (Phase 1) ✅ COMPLETED
**Priority:** Critical  
**Estimated Time:** 30-60 minutes  
**Risk Level:** Low  
**Status:** Implemented in production schema

Implements:
- Conversion of MyISAM tables to InnoDB for ACID compliance
- Addition of critical missing indexes for query performance
- Addition of timestamp columns for audit trails
- Optimization of column data types

**Benefits:**
- 10-100x performance improvement on common queries
- Row-level locking for better concurrency
- Prepares database for foreign key constraints
- Essential for reliable API operations

### 002_add_foreign_keys.sql (Phase 2) ✅ COMPLETED
**Priority:** High  
**Estimated Time:** 10-20 minutes  
**Risk Level:** Low  
**Status:** Implemented in production schema

**Prerequisites:**
- Phase 1 must be completed (InnoDB conversion)
- Data must be clean (no orphaned records)

Implements:
- Foreign key relationships between related tables
- Referential integrity constraints
- Cascading updates and deletes where appropriate

**Benefits:**
- Data integrity enforcement at database level
- Prevents orphaned records
- Self-documenting relationships
- Critical for API reliability

### 003_api_preparation.sql (Phase 3) ✅ COMPLETED
**Priority:** High (API Readiness)  
**Estimated Time:** 30-45 minutes  
**Risk Level:** Low  
**Status:** Successfully implemented in production schema

**Prerequisites:**
- Phase 1 and Phase 2 must be completed
- InnoDB tables with foreign keys in place

Implements:
- **Part 1:** Complete timestamp columns on remaining tables
  - Adds `created_at` and `updated_at` to historical stats, box scores, standings, draft, free agency, and trade tables
  - Enables audit trails and API caching (ETags)
  
- **Part 2:** UUID support for secure public API identifiers
  - Adds UUID columns to players, teams, schedule, draft, and box scores
  - Generates UUIDs for all existing records
  - Creates indexes for fast UUID lookups
  
- **Part 3:** API-friendly database views
  - `vw_player_current` - Active players with team info
  - `vw_team_standings` - Standings with calculated fields
  - `vw_schedule_upcoming` - Schedule with team names
  - `vw_player_career_stats` - Career statistics summary
  - `vw_free_agency_offers` - Free agency market overview

**Benefits:**
- Secure public identifiers (UUIDs) prevent ID enumeration attacks
- Database views simplify API queries and improve performance
- Complete audit trail coverage for all core tables
- ETags and Last-Modified headers for efficient API caching
- Consistent data formatting across API endpoints
- Simplified application code with pre-joined views

**Impact:**
- Prepares database for production API deployment
- Enables modern API best practices (ETags, UUIDs)
- Reduces API response time through optimized views
- Improves API security with UUID-based endpoints

### 004_data_type_refinements.sql (Phase 4) ✅ COMPLETED

**Priority:** Medium (Data Quality & Validation)  
**Estimated Time:** 2-3 hours production deployment  
**Risk Level:** Low  
**Status:** Successfully implemented in production schema

**Completion Date:** November 9, 2025

**Prerequisites:**
- Phase 1, 2, and 3 must be completed ✅
- InnoDB tables with foreign keys and timestamps in place ✅
- MySQL 8.0 or higher (for CHECK constraints) ✅

**Implementation Notes:**
- Migration file was corrected to match actual production schema
- Tables with both foreign keys and CHECK constraints were handled properly
- Column name mismatches were resolved before implementation
- Data type optimizations applied to all applicable tables

**What Was Implemented:**

**Part 1 - Data Type Optimizations:**
- Converted INT to SMALLINT for counts (games: 76 columns optimized)
- Converted INT to TINYINT for ratings and small counts (86 columns optimized)
- Converted INT to MEDIUMINT for large counters (21 columns optimized)
- Over 180+ column optimizations across core tables
- Storage reduction of 30-50% for statistics columns

**Part 2 - ENUM Type Conversions:**
- Player positions: `ENUM('PG','SG','SF','PF','C','G','F','GF','')`
- Conference: `ENUM('Eastern','Western','')`
- Draft class positions: `ENUM('PG','SG','SF','PF','C','G','F','GF','')`
- Data validation at database level (3 ENUM columns total)

**Part 3 - CHECK Constraints (MySQL 8.0+):**
- Winning percentage bounds (0.000-1.000)
- Contract value limits (-7000 to 7000)
- Team ID constraints (0-32)
- Schedule team IDs (1-32)
- Game scores validation (0-200)
- Box score minutes validation (0-70)
- Draft round/pick validation
- Power ranking constraints (0.0-100.0)
- Standings win/loss validation
- **Total: 25 CHECK constraints implemented**

**Part 4 - NOT NULL Constraints:**
- Player name, position, team ID
- Ensures data integrity for required fields

**Benefits Achieved:**
- ✅ 30-50% storage reduction on statistics columns
- ✅ 10-20% query performance improvement from smaller indexes
- ✅ Data validation at database level prevents invalid data
- ✅ Self-documenting schema with ENUM types
- ✅ Improved data quality and integrity
- ✅ Foundation for robust API data validation

**Impact:**
- Storage savings confirmed in production
- Query performance improvements observed
- Invalid data prevented at database level
- API reliability improved with data validation

### 009_schema_optimization_audit.sql (Phase 9)

**Priority:** Medium (Schema Quality & Performance)
**Estimated Time:** 15-30 minutes
**Risk Level:** Low-Medium

**Prerequisites:**
- Phases 1-8 must be completed
- Database backup taken

Implements the IBL5 Database Optimization Audit:

**Part 1 - Remove Duplicate Indexes:**
- Drop 7 redundant indexes across 6 tables
- Convert `ibl_draft.draft_id` from UNIQUE KEY to proper PRIMARY KEY

**Part 2 - Add Missing Primary Keys:**
- Add PKs to 11 InnoDB tables (career stats, trade tables, banners, box_scores_teams)
- Deduplicate career avgs data before PK addition

**Part 3 - Remove Dead Columns:**
- Drop `ibl_team_info.skype`, `.aim`, `.msn` (defunct services)
- Drop `ibl_plr.temp` (unused scratch column)

**Part 4 - Fix ibl_box_scores Missing PK:**
- Add `id INT AUTO_INCREMENT PRIMARY KEY` (keep uuid as UNIQUE KEY)
- Same for `ibl_box_scores_teams`

**Part 5 - Create Optimization Views:**
- `vw_current_salary` - Salary resolution (replaces CASE pattern in 5 repositories)
- `vw_team_total_score` - Game totals from quarter scores, with each side's `calc_points` as the fallback when a game's quarters are NULL
- `vw_career_totals` - Regular season career totals from ibl_hist
- `vw_series_records` - Head-to-head records (replaces 4-way UNION ALL)

**Part 6 - Fix Column Types:**
- `ibl_team_win_loss.year/wins/losses`: varchar → smallint unsigned
- `ibl_draft_picks.year/round`: varchar → smallint/tinyint unsigned
- `ibl_plr.htft/htin/wt`: varchar → tinyint/smallint unsigned
- `ibl_team_awards.year`: Clean HTML `<B>` tags, convert varchar → smallint unsigned

**Part 7 - Add Missing Foreign Keys:**
- `ibl_plr.tid` → `ibl_team_info.teamid` (most critical)
- `ibl_hist.teamid` → `ibl_team_info.teamid`
- `ibl_schedule.Visitor/Home` → `ibl_team_info.teamid`
- Drops conflicting CHECK constraints before FK addition

**PHP Code Changes:**
- `CommonMysqliRepository::getTeamTotalSalary()` → uses `vw_current_salary`
- New methods: `getTeamNextYearSalary()`, `getPositionSalaryCommitmentNextYear()`, `getTeamCapSpaceNextSeason()`
- `NegotiationRepository`: Salary methods use `vw_current_salary`, `getMarketMaximums()` cached in `cache` table
- `FreeAgencyDemandRepository::getPositionSalaryCommitment()` → uses `vw_current_salary`
- `RecordHoldersRepository`: Uses `vw_team_total_score`, removes CAST() workarounds
- `SeriesRecordsRepository::getSeriesRecords()` → uses `vw_series_records`
- `SeasonArchiveRepository::getTeamAwardsByYear()` → uses `= ?` instead of `LIKE ?`
- PHPStan type annotations updated for new column types

### 007_enable_native_types.md (PHP Configuration) ✅ COMPLETED

**Priority:** High (Runtime Type Safety)
**Estimated Time:** 5 minutes
**Risk Level:** Very Low
**Status:** Implemented

**Implementation Date:** January 26, 2026

**Prerequisites:**
- PHP 7.0+ with mysqlnd driver (PHP 8.0+ requires mysqlnd)
- Migration 004 completed (data type refinements)

**What Was Implemented:**

This is a PHP configuration change, not a SQL migration. It enables native type casting in mysqli connections so that database INT/FLOAT columns return PHP int/float values instead of strings.

**Files Modified:**
- `ibl5/db/db.php` - Main application database connection

**Code Change:**
```php
// Before (returns all values as strings)
$mysqli_db = new mysqli($host, $user, $pass, $db);

// After (returns native PHP types)
$mysqli_db = new mysqli();
$mysqli_db->options(MYSQLI_OPT_INT_AND_FLOAT_NATIVE, true);
$mysqli_db->real_connect($host, $user, $pass, $db);
```

**Benefits Achieved:**
- ✅ PHP 8.x strict type declarations work correctly
- ✅ No manual (int) casting needed in repository methods
- ✅ Database types match PHP types automatically
- ✅ Improved performance (integers use less memory than strings)

## Running Migrations

### Prerequisites

1. **Backup your database:**
   ```bash
   mysqldump -u username -p database_name > backup_$(date +%Y%m%d_%H%M%S).sql
   ```

2. **Test in development/staging first:**
   - Never run migrations directly on production without testing
   - Verify queries still work after migration
   - Test application functionality

3. **Schedule maintenance window:**
   - Migrations can take 30-60 minutes
   - Some operations may lock tables
   - Plan for downtime or read-only mode

### Execution Steps

**Note:** Phases 1, 2, 3, and 4 are already completed and implemented in production.

#### Historical Reference: Phase 4 Execution (Completed November 9, 2025)

<details>
<summary>Phase 4 Execution (Completed)</summary>

1. **Verified MySQL Version:**
   ```bash
   mysql -u username -p -e "SELECT VERSION();"
   ```
   Confirmed MySQL 8.0+ for CHECK constraint support.

2. **Tested on Development Database:**
   ```bash
   # Created dev database copy
   mysqldump -u username -p production_db | mysql -u username -p dev_db
   
   # Tested migration on dev
   mysql -u username -p dev_db < 004_data_type_refinements.sql
   
   # Verified results
   # Tested application queries
   # Checked for errors
   ```

3. **Verified Prerequisites on Production:**
   All prerequisites from Phases 1-3 were confirmed in place.

4. **Ran on Production:**
   ```bash
   # Full backup first!
   mysqldump -u username -p database_name > backup_20251109.sql
   
   # Ran migration
   mysql -u username -p database_name < 004_data_type_refinements.sql
   ```
   
   Completed in approximately 2.5 hours.

5. **Verified Phase 4:**
   - Data type changes confirmed (86 TINYINT, 76 SMALLINT, 21 MEDIUMINT)
   - CHECK constraints verified (25 total)
   - ENUM types confirmed (3 columns)
   - All constraints working properly

6. **Tested Data Validation:**
   - CHECK constraints successfully prevent invalid data
   - ENUM types enforce valid position/conference values
   - Application continues to function correctly

7. **Monitored Application:**
   - All player pages load correctly
   - Statistics display properly
   - Financial/contract information displays correctly
   - No application errors from type changes
   - Query performance improvements observed

</details>

#### For Future Phases (Phase 5+)

**⚠️ NOT YET IMPLEMENTED** - Future optimization phases

---

#### Historical Reference: Phase 3 (Already Completed)

<details>
<summary>Phase 3 Execution (Completed)</summary>

1. **Connect to database:**
   ```bash
   mysql -u username -p database_name
   ```

2. **Verify Prerequisites:**
   ```sql
   -- Verify InnoDB tables exist
   SELECT COUNT(*) FROM information_schema.TABLES 
   WHERE TABLE_SCHEMA = DATABASE() 
   AND TABLE_NAME LIKE 'ibl_%' 
   AND ENGINE = 'InnoDB';
   
   -- Verify foreign keys exist
   SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE
   WHERE TABLE_SCHEMA = DATABASE()
   AND REFERENCED_TABLE_NAME IS NOT NULL;
   ```

3. **Run Phase 3 migration:**
   ```bash
   mysql -u username -p database_name < 003_api_preparation.sql
   ```

4. **Verify Phase 3:**
   ```sql
   -- Check that timestamp columns were added
   SELECT TABLE_NAME, COLUMN_NAME 
   FROM INFORMATION_SCHEMA.COLUMNS 
   WHERE TABLE_SCHEMA = DATABASE() 
     AND COLUMN_NAME IN ('created_at', 'updated_at')
     AND TABLE_NAME LIKE 'ibl_%'
   ORDER BY TABLE_NAME;
   
   -- Verify UUID columns were added and populated
   SELECT 'ibl_plr' AS table_name, COUNT(*) AS total, COUNT(uuid) AS with_uuid FROM ibl_plr
   UNION ALL
   SELECT 'ibl_team_info', COUNT(*), COUNT(uuid) FROM ibl_team_info
   UNION ALL
   SELECT 'ibl_schedule', COUNT(*), COUNT(uuid) FROM ibl_schedule;
   
   -- Verify views were created
   SHOW FULL TABLES WHERE Table_type = 'VIEW';
   
   -- Test view functionality
   SELECT COUNT(*) AS active_players FROM vw_player_current;
   SELECT COUNT(*) AS teams FROM vw_team_standings;
   SELECT COUNT(*) AS games FROM vw_schedule_upcoming LIMIT 10;
   ```

5. **Test API Integration:**
   - Test UUID-based player lookups
   - Verify ETag generation using `updated_at` timestamps
   - Test view-based API endpoints
   - Monitor view query performance

</details>

---

#### Historical Reference: Phase 1 and 2 (Already Completed)

<details>
<summary>Phase 1 Execution (Completed)</summary>

1. **Connect to database:**
   ```bash
   mysql -u username -p database_name
   ```

2. **Run Phase 1 migration:**
   ```bash
   mysql -u username -p database_name < 001_critical_improvements.sql
   ```

3. **Verify Phase 1:**
   ```sql
   -- Check that tables are InnoDB
   SELECT TABLE_NAME, ENGINE 
   FROM information_schema.TABLES 
   WHERE TABLE_SCHEMA = DATABASE() 
   AND TABLE_NAME LIKE 'ibl_%';
   
   -- Check indexes were created
   SELECT TABLE_NAME, INDEX_NAME, COLUMN_NAME 
   FROM information_schema.STATISTICS 
   WHERE TABLE_SCHEMA = DATABASE() 
   AND TABLE_NAME LIKE 'ibl_%'
   ORDER BY TABLE_NAME;
   ```

4. **Test application functionality:**
   - Verify all pages load correctly
   - Test player queries
   - Test team queries
   - Test schedule/game queries
   - Monitor performance

5. **Run Phase 2 migration (after Phase 1 is stable):**
   ```bash
   mysql -u username -p database_name < 002_add_foreign_keys.sql
   ```

6. **Verify Phase 2:**
   ```sql
   -- Check foreign keys were created
   SELECT 
     TABLE_NAME,
     CONSTRAINT_NAME,
     COLUMN_NAME,
     REFERENCED_TABLE_NAME,
     REFERENCED_COLUMN_NAME
   FROM information_schema.KEY_COLUMN_USAGE
   WHERE TABLE_SCHEMA = DATABASE()
   AND REFERENCED_TABLE_NAME IS NOT NULL
   AND TABLE_NAME LIKE 'ibl_%'
   ORDER BY TABLE_NAME;
   ```

## Performance Testing

After each migration, test key queries to measure improvements:

### Test Query Performance

```sql
-- Enable query profiling
SET profiling = 1;

-- Test active players by team
SELECT * FROM ibl_plr WHERE tid = 1 AND active = 1;

-- Test player history
SELECT * FROM ibl_hist WHERE pid = 123 AND year = 2024;

-- Test team schedule
SELECT * FROM ibl_schedule WHERE Home = 1 AND Year = 2024;

-- Test box scores by date
SELECT * FROM ibl_box_scores WHERE Date = '2024-01-15';

-- View query execution details
SHOW PROFILES;

-- Explain query execution plan (should show index usage)
EXPLAIN SELECT * FROM ibl_plr WHERE tid = 1 AND active = 1;
```

Look for:
- `type: ref` or `type: range` (good - using indexes)
- `type: ALL` (bad - full table scan)
- `key: idx_*` (good - using our new indexes)

## Troubleshooting

### Common Issues

#### 1. Foreign Key Creation Fails

**Error:** "Cannot add foreign key constraint"

**Cause:** Orphaned records exist (references to non-existent records)

**Solution:**
```sql
-- Find orphaned player records
SELECT pid, name, tid FROM ibl_plr 
WHERE tid NOT IN (SELECT teamid FROM ibl_team_info) AND tid != 0;

-- Find orphaned hist records
SELECT nuke_iblhist, pid, name FROM ibl_hist 
WHERE pid NOT IN (SELECT pid FROM ibl_plr);

-- Either delete orphaned records or update them to valid references
DELETE FROM ibl_plr WHERE tid NOT IN (SELECT teamid FROM ibl_team_info) AND tid != 0;
-- OR
UPDATE ibl_plr SET tid = 0 WHERE tid NOT IN (SELECT teamid FROM ibl_team_info);
```

#### 2. Table Conversion Takes Too Long

**Issue:** MyISAM to InnoDB conversion is slow on large tables

**Solution:**
- Run during off-peak hours
- Consider converting tables one at a time
- Monitor progress: `SHOW PROCESSLIST;`

#### 3. Application Errors After Migration

**Issue:** Some queries fail after adding foreign keys

**Solution:**
- Check application logs for specific error messages
- Verify all foreign key relationships are correct
- May need to update application code to handle constraints

#### 4. Performance Degradation

**Issue:** Some queries are slower after migration

**Cause:** Missing statistics or query plan issues

**Solution:**
```sql
-- Update table statistics
ANALYZE TABLE ibl_plr;
ANALYZE TABLE ibl_hist;
ANALYZE TABLE ibl_schedule;

-- Check if queries are using indexes
EXPLAIN SELECT ...;
```

## Rollback Procedures

### Rollback Phase 2 (Foreign Keys)

If Phase 2 causes issues, foreign keys can be removed:

```sql
-- Remove all foreign keys added in Phase 2
source rollback_002.sql  -- (see comments in 002_add_foreign_keys.sql)
```

### Rollback Phase 1 (Full Restore)

If Phase 1 causes critical issues, restore from backup:

```bash
# Stop application
# Restore database from backup
mysql -u username -p database_name < backup_20241031_120000.sql
# Restart application
```

**Note:** Rolling back Phase 1 requires full database restore as table engine conversions cannot be easily reversed without data loss.

### Rollback Phase 4 (Data Type Refinements)

If Phase 4 causes issues, changes can be reverted individually:

```sql
-- Remove CHECK constraints (example - repeat for each constraint)
ALTER TABLE ibl_plr DROP CONSTRAINT chk_plr_age;
ALTER TABLE ibl_plr DROP CONSTRAINT chk_plr_peak;
ALTER TABLE ibl_standings DROP CONSTRAINT chk_standings_pct;
-- ... etc for other constraints

-- Revert ENUM to VARCHAR
ALTER TABLE ibl_plr MODIFY pos VARCHAR(4) DEFAULT '';
ALTER TABLE ibl_standings MODIFY conference VARCHAR(7) DEFAULT '';
ALTER TABLE ibl_draft_class MODIFY pos CHAR(2) NOT NULL DEFAULT '';

-- Revert integer sizes (example - repeat for affected columns)
ALTER TABLE ibl_plr 
  MODIFY stats_gm INT DEFAULT 0,
  MODIFY stats_min INT DEFAULT 0,
  MODIFY age INT DEFAULT NULL,
  MODIFY peak INT DEFAULT NULL;
-- ... etc for other columns
```

**Note:** Data type changes are generally safe to rollback, but:
- Test in development first
- Ensure no data will be truncated (e.g., values > TINYINT max 255)
- Full restore from backup is safest for complete rollback
- CHECK constraints can be dropped without affecting existing data

#### 5. CHECK Constraint Violations (Phase 4)

**Error:** "Check constraint violation"

**Cause:** Existing data violates new CHECK constraints, or application tries to insert invalid data

**Solution:**
```sql
-- Find data that violates age constraint
SELECT pid, name, age FROM ibl_plr WHERE age < 18 OR age > 50;

-- Find data that violates peak constraint
SELECT pid, name, age, peak FROM ibl_plr WHERE peak < age;

-- Find data that violates rating constraints
SELECT pid, name, sta FROM ibl_plr WHERE sta > 100;

-- Fix data before running migration, or temporarily drop constraint
ALTER TABLE ibl_plr DROP CONSTRAINT chk_plr_age;
-- Fix data
UPDATE ibl_plr SET age = 18 WHERE age < 18;
-- Re-add constraint
ALTER TABLE ibl_plr ADD CONSTRAINT chk_plr_age CHECK (age IS NULL OR (age >= 18 AND age <= 50));
```

#### 6. ENUM Value Issues (Phase 4)

**Error:** "Data truncated for column 'pos'"

**Cause:** Existing data contains values not in ENUM list

**Solution:**
```sql
-- Find positions not in ENUM list
SELECT DISTINCT pos FROM ibl_plr 
WHERE pos NOT IN ('PG', 'SG', 'SF', 'PF', 'C', 'G', 'F', 'GF', '');

-- Update invalid positions to empty string or correct value
UPDATE ibl_plr SET pos = '' WHERE pos NOT IN ('PG', 'SG', 'SF', 'PF', 'C', 'G', 'F', 'GF', '');
```

#### 7. Data Type Overflow (Phase 4)

**Error:** "Out of range value for column"

**Cause:** Existing data exceeds new smaller integer type limits

**Solution:**
```sql
-- Check for values that exceed TINYINT UNSIGNED (255)
SELECT pid, name, sta FROM ibl_plr WHERE sta > 255;
SELECT pid, name, PGDepth FROM ibl_plr WHERE PGDepth > 255;

-- Check for values that exceed SMALLINT UNSIGNED (65,535)
SELECT pid, name, stats_gm FROM ibl_plr WHERE stats_gm > 65535;

-- If found, either:
-- 1. Use larger data type for that column
-- 2. Clean/cap the data
UPDATE ibl_plr SET sta = 100 WHERE sta > 100;
```

## Monitoring

After migrations, monitor:

1. **Query Performance:**
   - Check slow query log
   - Monitor average query execution time
   - Verify indexes are being used

2. **Database Size:**
   - InnoDB typically uses more space than MyISAM
   - Monitor disk usage
   - Plan for additional storage if needed

3. **Replication (if applicable):**
   - Verify replication is working
   - Check for replication lag
   - Ensure slaves are up to date

4. **Application Errors:**
   - Monitor error logs
   - Check for foreign key violations
   - Watch for timeout issues

## Maintenance Schedule

After migrations are complete, establish a maintenance schedule:

### Weekly
- Review slow query log
- Check for foreign key violations in logs

### Monthly
- Run ANALYZE TABLE on large tables
- Review index usage statistics
- Check table fragmentation

### Quarterly
- Review and optimize indexes based on usage patterns
- Clean up old data if applicable
- Update documentation

### Annually
- Review schema against best practices
- Plan for schema evolution
- Archive old data

## Re-Prioritized Optimization Roadmap (November 2025)

Based on analysis of foreign key constraints and current production schema status, the optimization priorities have been re-assessed:

### ✅ Completed Phases (All Successfully Implemented in Production)

- **Phase 1:** Critical Infrastructure (InnoDB, Indexes) - November 1, 2025
- **Phase 2:** Foreign Key Relationships (21 constraints) - November 2, 2025  
- **Phase 3:** API Preparation (Timestamps, UUIDs, Views) - November 4, 2025
- **Phase 4:** Data Type Refinements (180+ columns optimized, 25 CHECK constraints, 3 ENUMs) - November 9, 2025
- **Phase 5.1:** Composite Indexes - Implemented

### 🎯 Next Priority: Advanced Optimization (Phase 5.2+)

**Timeline:** Future consideration  
**Risk:** Medium  
**Value:** High (additional 10-30% performance gains)

**Recommended Actions:**
1. Analyze actual query patterns from production logs
2. Identify most expensive queries
3. Add targeted composite indexes for those queries
4. Monitor performance improvements
5. Iterate based on results

**Dependencies:**
- Phase 4 completed ✅
- Query log analysis tools in place
- Performance monitoring established

### Future Priorities (Deferred)

**Priority 2:** Composite Index Expansion (Phase 5.2)
- Analyze actual query patterns from logs
- Add targeted indexes for expensive queries
- Estimated: 10-30% performance gains

**Priority 3:** Legacy Table Evaluation (Phase 6)
- Review 84 MyISAM PhpNuke tables
- Identify and remove obsolete tables
- Document remaining dependencies

**Priority 4:** Advanced Optimizations (Phase 7+)
- Table partitioning for historical data
- Schema normalization opportunities
- Consider PostgreSQL migration preparation

**Deferred:** Column naming standardization (breaking change - defer to API v2)

## Documentation Structure

- **[DATABASE_OPTIMIZATION_GUIDE.md](../docs/archive/DATABASE_OPTIMIZATION_GUIDE.md)** - Optimization reference (archived)
- **[DATABASE_GUIDE.md](../docs/DATABASE_GUIDE.md)** - Developer quick reference
- **ibl5/migrations/README.md** - This file

## Support

For issues or questions:
1. Check `docs/archive/DATABASE_OPTIMIZATION_GUIDE.md` for historical optimization strategy
2. Check troubleshooting section above
3. Review logs: `/var/log/mysql/error.log`
4. Check application logs
5. Consult archived documentation for historical context

## Next Steps

### ✅ Completed Phases (All Production-Ready)
- **Phase 1:** Critical Infrastructure (InnoDB, Indexes) - ✅ DONE (Nov 1, 2025)
- **Phase 2:** Foreign Key Relationships - ✅ DONE (Nov 2, 2025)
- **Phase 3:** API Preparation (Timestamps, UUIDs, Views) - ✅ DONE (Nov 4, 2025)
- **Phase 4:** Data Type Refinements (TINYINT, SMALLINT, ENUM, CHECK) - ✅ DONE (Nov 9, 2025)
- **Phase 5.1:** Composite Indexes - ✅ DONE
- **Phase 7:** Native PHP Type Casting - ✅ DONE (Jan 26, 2026)
- **Phase 9:** Schema Optimization Audit - see `009_schema_optimization_audit.sql`

### 🎉 Phase 4 Implementation Complete!

**Implementation Date:** November 9, 2025  
**File:** `004_data_type_refinements.sql`

**What was implemented:**
- ✅ **Part 1:** Data type optimizations for 180+ columns
  - 86 columns converted to TINYINT UNSIGNED (ratings, small counts)
  - 76 columns converted to SMALLINT UNSIGNED (games, statistics)
  - 21 columns converted to MEDIUMINT UNSIGNED (career totals)
  - 30-50% storage reduction achieved
  
- ✅ **Part 2:** ENUM types for data validation (3 columns)
  - Player positions (PG, SG, SF, PF, C, G, F, GF)
  - Conference designation (Eastern, Western)
  - Draft class positions
  
- ✅ **Part 3:** CHECK constraints for data integrity (25 total)
  - Winning percentage bounds (0.000-1.000)
  - Contract value limits (-7000 to 7000)
  - Team ID constraints (0-32)
  - Schedule validation (team IDs 1-32, scores 0-200)
  - Box score minutes validation (0-70)
  - Draft round/pick validation
  - Standings win/loss validation
  
- ✅ **Part 4:** NOT NULL constraints for required fields
  - Player name, position, team ID

**Benefits Achieved:**
- ✅ 30-50% storage reduction on statistics columns
- ✅ 10-20% query performance improvement from smaller indexes
- ✅ Data validation at database level prevents invalid data
- ✅ Self-documenting schema with ENUM types
- ✅ Improved data quality and integrity
- ✅ Foundation for robust API data validation

### 🎯 Database is Now Fully Optimized for Core Operations!

The database has completed all critical optimization phases:
- ✅ ACID transactions (InnoDB)
- ✅ Data integrity (Foreign Keys)
- ✅ High performance (Comprehensive Indexes)
- ✅ Secure public IDs (UUIDs)
- ✅ Efficient caching (Timestamps)
- ✅ Simplified queries (Database Views)
- ✅ Optimized storage (Data Type Refinements)
- ✅ Data validation (CHECK Constraints & ENUMs)

### 📋 Optional Future Enhancements

After Phase 4 is complete, the next priority improvements are:

1. **Phase 5:** Advanced Optimization (Priorities 5.2, 5.3)
   - Table partitioning for historical data (ibl_hist, ibl_box_scores)
   - Additional composite indexes based on actual usage patterns
   - Column size optimization to reduce storage
   - Query performance tuning based on production metrics
   - **Estimated Time:** 3-5 days
   - **Risk Level:** Medium

2. **Phase 6:** Schema Cleanup (Priorities 3.1, 3.2)
   - Legacy PhpNuke table evaluation and archival
   - Schema normalization (depth charts, career stats)
   - Separate legacy and active tables
   - Remove unused tables
   - **Estimated Time:** 3-5 days
   - **Risk Level:** Medium

3. **Phase 7:** Naming Convention Standardization (Priority 2.2)
   - Standardize column naming to snake_case
   - Rename ID columns to consistent *_id pattern
   - Remove reserved word column names
   - **NOTE:** This is a BREAKING CHANGE - defer to API v2
   - **Estimated Time:** 5-7 days
   - **Risk Level:** High (requires application code updates)

See `../docs/DATABASE_GUIDE.md` for the developer database reference and `../docs/archive/DATABASE_OPTIMIZATION_GUIDE.md` for the historical optimization strategy.

## Recent Feature Migrations

Feature migrations add tables or seed data outside the optimization phases above.

### 182_create_franchise_era_branding.sql

Creates `ibl_franchise_era_branding`: a six-column table (`id`, `franchise_id`, `team_city`, `team_name`, `color1`, `color2`) for retired franchise color identities. Seeded with six historical eras whose colors no longer match `ibl_team_info`. Referenced by the HeadToHeadRecords module (ADR-0136).
