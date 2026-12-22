-- backlog#2560: ibl_awards was keyed on player name only, so two players sharing a name shared awards.
-- NULL pid = the winner is not a known player, or the name is ambiguous for that season.
-- Additive. Rollback: remove idx_pid and pid; no other column changes, so nothing is lost.
ALTER TABLE ibl_awards
  ADD COLUMN IF NOT EXISTS pid INT NULL DEFAULT NULL COMMENT 'Winning player pid; NULL when unresolved',
  ADD INDEX IF NOT EXISTS idx_pid (pid);
