-- destructive-migration[down-not-dml,drop-column]: this down file reverses 226, which added the nullable github_run_id column; the column holds only a link id that GitHub keeps
ALTER TABLE `ibl_sim_summaries` DROP COLUMN `github_run_id`;
