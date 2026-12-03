-- backlog#1647: make `retired` NOT NULL DEFAULT 0 on ibl_plr and ibl_olympics_plr.
-- A NULL `retired` hides a player from every `retired = 0` query (the drafted-player bug
-- that migration 063 fixed).
--
-- Apply-time guard: if a row on the target database holds NULL, the guard SELECT raises
-- ERROR 1242 in every sql_mode and the runner stops before either ALTER. This migration
-- writes no row data. If it aborts, fix the rows by hand (migration 063 maps NULL to 0)
-- and run it again.
--
-- Forward bound: the two INSERT sites (DraftRepository, PlrParserRepository) write literal 0
-- and RetRepository writes literal 1. The Olympics context rewrites the table name for the
-- same statements. No application code writes NULL.
--
-- Idempotent: each ALTER runs only while information_schema reports the column nullable.
-- Rollback (no row changes in either direction):
--   ALTER TABLE `ibl_plr` MODIFY COLUMN `retired` tinyint(1) DEFAULT NULL COMMENT '1=retired from league';
--   ALTER TABLE `ibl_olympics_plr` MODIFY COLUMN `retired` tinyint(1) DEFAULT NULL COMMENT '1=retired from league';
--
-- rollback-incompatible: only the production branch JsbImport database tests expect a new player to read retired as NULL; production app code writes 0 or 1 and runs unchanged on this schema

SELECT IF(
  (SELECT COUNT(*) FROM `ibl_plr` WHERE `retired` IS NULL) > 0,
  (SELECT 1 UNION SELECT 2),
  0
);

SELECT IF(
  (SELECT COUNT(*) FROM `ibl_olympics_plr` WHERE `retired` IS NULL) > 0,
  (SELECT 1 UNION SELECT 2),
  0
);

SET @plr_retired_needs_alter = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ibl_plr'
    AND COLUMN_NAME = 'retired' AND IS_NULLABLE = 'YES'
);
SET @plr_retired_sql = IF(@plr_retired_needs_alter > 0, 'ALTER TABLE `ibl_plr` MODIFY COLUMN `retired` tinyint(1) NOT NULL DEFAULT 0 COMMENT \'1=retired from league\'', 'SELECT 1');
PREPARE _stmt FROM @plr_retired_sql; EXECUTE _stmt; DEALLOCATE PREPARE _stmt;

SET @oly_retired_needs_alter = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ibl_olympics_plr'
    AND COLUMN_NAME = 'retired' AND IS_NULLABLE = 'YES'
);
SET @oly_retired_sql = IF(@oly_retired_needs_alter > 0, 'ALTER TABLE `ibl_olympics_plr` MODIFY COLUMN `retired` tinyint(1) NOT NULL DEFAULT 0 COMMENT \'1=retired from league\'', 'SELECT 1');
PREPARE _stmt FROM @oly_retired_sql; EXECUTE _stmt; DEALLOCATE PREPARE _stmt;
