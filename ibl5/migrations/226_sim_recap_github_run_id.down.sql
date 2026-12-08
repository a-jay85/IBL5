-- restores: ibl_sim_summaries
-- Reverses 226_sim_recap_github_run_id.sql. DML only.
-- Clears the run ids the up migration's column holds. The column itself stays:
-- ADR-0243 bans DDL in down files, so the runner refuses DROP COLUMN here.
-- The up migration uses ADD COLUMN IF NOT EXISTS, so it re-applies cleanly.
UPDATE `ibl_sim_summaries` SET `github_run_id` = NULL WHERE `github_run_id` IS NOT NULL;
