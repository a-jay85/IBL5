-- restores: ibl_plr_snapshots, ibl_hist
-- Restores the rows the matching up migration deleted or rewrote. DML only.
INSERT IGNORE INTO `ibl_plr_snapshots`
SELECT * FROM `ibl_plr_snapshots_backup_stale_copies`;

DELETE FROM `ibl_hist`
WHERE `year` IN (SELECT b.`year` FROM `ibl_hist_backup_stale_copies` b);

INSERT INTO `ibl_hist`
SELECT * FROM `ibl_hist_backup_stale_copies`;
