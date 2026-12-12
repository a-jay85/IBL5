-- destructive-migration[tighten-not-null]: false positive, the ALTER targets the table this file just created and only drops AUTO_INCREMENT
-- rollback-incompatible: only production's SchemaInvariantTest FK-gap inventory breaks, since it pins the exact list of pid/teamid columns without an FK and the FK-free ibl_draft_picks_history table adds two; production PHP never reads either new table
CREATE TABLE IF NOT EXISTS `ibl_draft_picks_history` LIKE `ibl_draft_picks`;
ALTER TABLE `ibl_draft_picks_history`
  MODIFY `pickid` int(11) NOT NULL COMMENT 'Original ibl_draft_picks.pickid; ibl_trade_info.itemid joins on it',
  ADD COLUMN `archived_at` timestamp NOT NULL DEFAULT current_timestamp() COMMENT 'When the offseason rollover moved the row';

CREATE TABLE IF NOT EXISTS `ibl_offseason_step_log` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `step_key` varchar(64) NOT NULL COMMENT 'OffseasonStepRegistry key',
  `season_year` smallint(5) unsigned NOT NULL COMMENT 'Current Season Ending Year when the step ran',
  `ran_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `actor` varchar(64) DEFAULT NULL COMMENT 'Admin username from AuthService::getUsername()',
  `summary` varchar(255) NOT NULL DEFAULT '' COMMENT 'What the run changed',
  PRIMARY KEY (`id`),
  KEY `idx_step_key_id` (`step_key`, `id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
