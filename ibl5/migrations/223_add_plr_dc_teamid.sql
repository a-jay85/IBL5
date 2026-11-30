-- dc_teamid records the team whose GM last wrote this row's dc_* values.
-- NULL means no GM has written them. The JSB export treats a row whose
-- dc_teamid differs from teamid (or is NULL) as not submitted by the
-- current team (backlog#1977).
-- rollback-incompatible: only production's SchemaInvariantTest FK-gap inventory breaks, since it pins the exact list of pid/teamid columns without an FK and this migration adds ibl_plr.dc_teamid and ibl_olympics_plr.dc_teamid; pre-PR PHP never reads or writes dc_teamid
ALTER TABLE `ibl_plr`
  ADD COLUMN IF NOT EXISTS `dc_teamid` int(11) DEFAULT NULL
  COMMENT 'Team whose GM last wrote dc_* (NULL = none)';
UPDATE `ibl_plr` SET `dc_teamid` = `teamid` WHERE `dc_teamid` IS NULL;

ALTER TABLE `ibl_olympics_plr`
  ADD COLUMN IF NOT EXISTS `dc_teamid` int(11) DEFAULT NULL
  COMMENT 'Team whose GM last wrote dc_* (NULL = none)';
UPDATE `ibl_olympics_plr` SET `dc_teamid` = `teamid` WHERE `dc_teamid` IS NULL;
