-- Add github_run_id to ibl_sim_summaries: the GitHub Actions run id that
-- workflow_dispatch returns when the updater queues a sim recap. The
-- simSummaries page builds the run link from this int and the configured repo.
-- Additive: nullable, no default change, so code that predates this column keeps working.
ALTER TABLE `ibl_sim_summaries`
  ADD COLUMN IF NOT EXISTS `github_run_id` BIGINT UNSIGNED NULL DEFAULT NULL
  COMMENT 'GitHub Actions run id from workflow_dispatch; NULL when unknown';
