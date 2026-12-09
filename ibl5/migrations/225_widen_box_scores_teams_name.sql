-- Widen ibl_box_scores_teams.name (and the Olympics twin) from varchar(16) to varchar(32).
--
-- GMs rename All-Star teams through scripts/allStarRename.php. A 16-character cap
-- rejected names like "Eastern Conference" (18 characters). Widening keeps every
-- existing value, and the column's index (idx_gt_name_season) accepts 32 characters.
-- rollback-incompatible: only production's BoxScoresTeamsNameColumnTest pin of varchar(16) breaks; pre-PR PHP reads and writes names of 16 characters or fewer, which fit the wider column unchanged
ALTER TABLE `ibl_box_scores_teams`
  MODIFY COLUMN `name` varchar(32) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT ''
  COMMENT 'Denormalized team label snapshot (e.g. Team Home/Team Away); no FK by design';

ALTER TABLE `ibl_olympics_box_scores_teams`
  MODIFY COLUMN `name` varchar(32) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT ''
  COMMENT 'Denormalized team label snapshot (e.g. Team Home/Team Away); no FK by design';
