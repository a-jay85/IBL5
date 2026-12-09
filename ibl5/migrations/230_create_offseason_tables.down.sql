-- destructive-migration[drop-table,down-not-dml]: drops only the two tables the matching up file creates, so no pre-existing data is lost
-- drops: ibl_offseason_step_log, ibl_draft_picks_history
-- Removes the two tables the matching up migration created. DDL only.
DROP TABLE IF EXISTS `ibl_offseason_step_log`;
DROP TABLE IF EXISTS `ibl_draft_picks_history`;
