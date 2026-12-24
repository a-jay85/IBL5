-- destructive-migration[drop-index]: the old unique key is swapped for a wider one in the same ALTER, so uniqueness never lapses and no row is removed or changed.
-- backlog#2560: uniqueness on (year, award, name) let only one of two same-name players keep an award they both won.
-- pid_key turns a NULL pid into 0, because a unique key treats NULLs as different. So two pids may share a
-- name, and rows with no pid stay unique by (year, award, name) as before.
-- Runs after the pid backfill. Every row was unique under the narrower key, so none can clash here.
-- Rollback: the old key can come back only while no two rows share (year, award, name). Removing pid_key,
-- the new key and the trigger loses nothing.
ALTER TABLE ibl_awards
  ADD COLUMN IF NOT EXISTS pid_key INT GENERATED ALWAYS AS (COALESCE(pid, 0)) STORED COMMENT 'pid, or 0 when pid is NULL; exists only for the unique key',
  ADD UNIQUE INDEX IF NOT EXISTS uk_year_award_name_pid (year, award, name, pid_key),
  DROP INDEX IF EXISTS uk_year_award_name;

-- A write that knows only the name must not add a second copy beside a row whose pid is known. PHP from
-- before the pid column writes this way, both during the deploy and after a code rollback. The trigger
-- gives such a row the stored pid, so the unique key sees the repeat.
CREATE OR REPLACE TRIGGER trg_awards_name_only_insert BEFORE INSERT ON ibl_awards FOR EACH ROW
  SET NEW.pid = COALESCE(NEW.pid, (SELECT MIN(a.pid) FROM ibl_awards a WHERE a.year = NEW.year AND a.award = NEW.award AND a.name = NEW.name));
