-- Repair ibl_hist seasons 1990 and 1998, which copied each player's prior-season line.
--
-- Cause: RefreshIblHistStep ranks ibl_plr_snapshots by stats_gm DESC, so a snapshot that
-- holds the prior season's line beat the season's own rows. 1990: phases
-- offseason-postdraft and offseason-postfa (the step now excludes offseason phases). 1998:
-- phase playoffs-rd1-gm4-7, whose played rows repeat each player's 1997 line.
--
-- Scope:
--   ibl_plr_snapshots: season_year = 1998 AND snapshot_phase = 'playoffs-rd1-gm4-7' AND
--     the row equals a 1997 snapshot of the same pid on stats_gm, stats_min, stats_pts,
--     stats_fgm, stats_fga, stats_reb, stats_ast. Clean data matches nothing.
--   ibl_hist: only the years among 1990 and 1998 that this database can rebuild from
--     snapshots. A 1990 or 1998 row with no qualifying snapshot is removed, as a pipeline
--     run would remove it. A database with no snapshots for a year keeps that year.
--
-- Backup and rollback: before any delete, INSERT IGNORE copies the affected rows into
-- ibl_plr_snapshots_backup_stale_copies and ibl_hist_backup_stale_copies. The .down.sql
-- beside this file restores both tables from them.
-- Idempotent: a second run leaves ibl_hist and ibl_plr_snapshots unchanged.
--
-- Guards. Each aborts with error 1242 (Subquery returns more than 1 row) before any
-- delete. Keep the SELECT IF form: MariaDB 10.11 raises nothing for the DO form.
--   (a) a rebuilt season still has more than 5 rows equal to the pid's prior-season
--       ibl_hist row on games, pts, minutes;
--   (b) a season this database has snapshots for would keep under half its rows.
-- The temporary table is named once per statement, as MariaDB requires.
--
-- rollback-incompatible: only production's SchemaInvariantTest FK-gap inventory breaks, since it pins the exact list of pid/teamid columns without an FK and the two FK-free _backup_stale_copies tables add four; production PHP never reads the backup tables

CREATE TABLE IF NOT EXISTS `ibl_plr_snapshots_backup_stale_copies` LIKE `ibl_plr_snapshots`;
CREATE TABLE IF NOT EXISTS `ibl_hist_backup_stale_copies` LIKE `ibl_hist`;

INSERT IGNORE INTO `ibl_plr_snapshots_backup_stale_copies`
SELECT s.*
FROM `ibl_plr_snapshots` s
WHERE s.season_year = 1998
  AND s.snapshot_phase = 'playoffs-rd1-gm4-7'
  AND s.stats_gm > 0
  AND EXISTS (
    SELECT 1
    FROM `ibl_plr_snapshots` p
    WHERE p.pid = s.pid
      AND p.season_year = 1997
      AND p.stats_gm = s.stats_gm
      AND p.stats_min = s.stats_min
      AND p.stats_pts = s.stats_pts
      AND p.stats_fgm = s.stats_fgm
      AND p.stats_fga = s.stats_fga
      AND p.stats_reb = s.stats_reb
      AND p.stats_ast = s.stats_ast
  );

INSERT IGNORE INTO `ibl_hist_backup_stale_copies`
SELECT * FROM `ibl_hist` WHERE `year` IN (1990, 1998);

CREATE TEMPORARY TABLE `ibl_hist_stage_stale_copies` LIKE `ibl_hist`;

INSERT INTO `ibl_hist_stage_stale_copies`
SELECT
  snap.pid,
  snap.name,
  snap.season_year                                           AS `year`,
  snap.teamid                                                AS teamid,
  COALESCE(fs.team_name, '')                                 AS team,
  CAST(snap.stats_gm - snap.phantom_games AS SIGNED)         AS games,
  CAST(snap.stats_min AS SIGNED)                             AS minutes,
  CAST(snap.stats_fgm AS SIGNED)                             AS fgm,
  CAST(snap.stats_fga AS SIGNED)                             AS fga,
  CAST(snap.stats_ftm AS SIGNED)                             AS ftm,
  CAST(snap.stats_fta AS SIGNED)                             AS fta,
  CAST(snap.stats_3gm AS SIGNED)                             AS tgm,
  CAST(snap.stats_3ga AS SIGNED)                             AS tga,
  CAST(snap.stats_orb AS SIGNED)                             AS orb,
  CAST(snap.stats_reb AS SIGNED)                             AS reb,
  CAST(snap.stats_ast AS SIGNED)                             AS ast,
  CAST(snap.stats_stl AS SIGNED)                             AS stl,
  CAST(snap.stats_blk AS SIGNED)                             AS blk,
  CAST(snap.stats_tvr AS SIGNED)                             AS tvr,
  CAST(snap.stats_pf  AS SIGNED)                             AS pf,
  CAST(snap.stats_pts AS SIGNED)                             AS pts,
  CAST(COALESCE(snap.r_fga, 0) AS SIGNED)                    AS r_2ga,
  CAST(COALESCE(snap.r_fgp, 0) AS SIGNED)                    AS r_2gp,
  CAST(COALESCE(snap.r_fta, 0) AS SIGNED)                    AS r_fta,
  CAST(COALESCE(snap.r_ftp, 0) AS SIGNED)                    AS r_ftp,
  CAST(COALESCE(snap.r_3ga, 0) AS SIGNED)                    AS r_3ga,
  CAST(COALESCE(snap.r_3gp, 0) AS SIGNED)                    AS r_3gp,
  CAST(COALESCE(snap.r_orb, 0) AS SIGNED)                    AS r_orb,
  CAST(COALESCE(snap.r_drb, 0) AS SIGNED)                    AS r_drb,
  CAST(COALESCE(snap.r_ast, 0) AS SIGNED)                    AS r_ast,
  CAST(COALESCE(snap.r_stl, 0) AS SIGNED)                    AS r_stl,
  CAST(COALESCE(snap.r_blk, 0) AS SIGNED)                    AS r_blk,
  CAST(COALESCE(snap.r_tvr,       0) AS SIGNED)              AS r_tvr,
  CAST(COALESCE(snap.oo,          0) AS SIGNED)              AS r_oo,
  CAST(COALESCE(snap.r_drive_off, 0) AS SIGNED)              AS r_drive_off,
  CAST(COALESCE(snap.po,          0) AS SIGNED)              AS r_po,
  CAST(COALESCE(snap.r_trans_off, 0) AS SIGNED)              AS r_trans_off,
  CAST(COALESCE(snap.od,    0) AS SIGNED)                    AS r_od,
  CAST(COALESCE(snap.dd,    0) AS SIGNED)                    AS r_dd,
  CAST(COALESCE(snap.pd,    0) AS SIGNED)                    AS r_pd,
  CAST(COALESCE(snap.td,    0) AS SIGNED)                    AS r_td,
  CAST(COALESCE(CASE snap.cy
    WHEN 1 THEN snap.salary_yr1  WHEN 2 THEN snap.salary_yr2
    WHEN 3 THEN snap.salary_yr3  WHEN 4 THEN snap.salary_yr4
    WHEN 5 THEN snap.salary_yr5  WHEN 6 THEN snap.salary_yr6
    ELSE 0 END, 0) AS SIGNED)                                AS salary,
  CAST(COALESCE(snap.talent, 0)                  AS SIGNED)  AS talent,
  CAST(COALESCE(snap.skill, 0)                   AS SIGNED)  AS skill,
  CAST(COALESCE(snap.intangibles, 0)             AS SIGNED)  AS intangibles,
  CAST(COALESCE(snap.talent + snap.skill + snap.intangibles, 0) AS SIGNED) AS tsi_sum,
  CAST(COALESCE(snap.clutch, 0)                  AS SIGNED)  AS clutch,
  CAST(COALESCE(snap.consistency, 0)             AS SIGNED)  AS consistency,
  CAST(COALESCE(snap.age, 0)                     AS SIGNED)  AS age,
  CAST(COALESCE(snap.peak, 0)                    AS SIGNED)  AS peak,
  CAST(COALESCE(snap.salary_yr1, 0)               AS SIGNED)  AS salary_yr1,
  CAST(COALESCE(snap.salary_yr2, 0)               AS SIGNED)  AS salary_yr2,
  CAST(COALESCE(snap.salary_yr3, 0)               AS SIGNED)  AS salary_yr3,
  CAST(COALESCE(snap.salary_yr4, 0)               AS SIGNED)  AS salary_yr4,
  CAST(COALESCE(snap.salary_yr5, 0)               AS SIGNED)  AS salary_yr5,
  CAST(COALESCE(snap.salary_yr6, 0)               AS SIGNED)  AS salary_yr6,
  CAST(snap.phantom_games AS SIGNED)                         AS phantom_games
FROM (
  SELECT
    s.*,
    ROW_NUMBER() OVER (
      PARTITION BY s.pid, s.season_year
      ORDER BY
        s.stats_gm DESC,
        CASE s.snapshot_phase
          WHEN 'playoffs'            THEN  0
          WHEN 'end-of-season'       THEN  1
          WHEN 'finals'              THEN  2
          WHEN 'post-heat'           THEN  3
          WHEN 'heat-finals'         THEN  4
          WHEN 'heat-end'            THEN  5
          WHEN 'conf-finals-gm4-7'   THEN  6
          WHEN 'conf-finals-gm1-3'   THEN  7
          WHEN 'playoffs-rd2-gm4-7'  THEN  8
          WHEN 'playoffs-rd2-gm1-3'  THEN  9
          WHEN 'playoffs-rd1-gm4-7'  THEN 10
          WHEN 'playoffs-rd1-gm1-3'  THEN 11
          WHEN 'heat-wb'             THEN 12
          WHEN 'heat-lb'             THEN 13
          ELSE 99
        END ASC,
        s.id DESC
    ) AS rn
  FROM `ibl_plr_snapshots` s
  WHERE s.stats_gm > 0 AND s.snapshot_phase <> 'preseason' AND s.snapshot_phase NOT LIKE 'offseason%'
    AND s.season_year IN (1990, 1998)
    AND NOT EXISTS (SELECT 1 FROM `ibl_plr_snapshots_backup_stale_copies` x WHERE x.id = s.id)
) snap
LEFT JOIN `ibl_franchise_seasons` fs
  ON snap.teamid = fs.franchise_id
  AND snap.season_year = fs.season_ending_year
WHERE snap.rn = 1;

-- Guard (a): a staged season must not repeat the prior season.
SELECT IF(
  (SELECT COUNT(*) FROM (
     SELECT a.`year`
     FROM `ibl_hist_stage_stale_copies` a
     JOIN `ibl_hist` b
       ON b.pid = a.pid
       AND b.`year` = a.`year` - 1
       AND b.games = a.games
       AND b.pts = a.pts
       AND b.minutes = a.minutes
     WHERE a.games > 0
     GROUP BY a.`year`
     HAVING COUNT(*) > 5
   ) AS copied_years) > 0,
  (SELECT 1 UNION SELECT 2),
  0
) AS guard_staged_copies;

-- Guard (b): a season this database has snapshots for keeps at least half its rows.
SELECT IF(
  (SELECT COUNT(*) FROM (
     SELECT h.`year`, COUNT(*) AS old_n
     FROM `ibl_hist` h
     WHERE h.`year` IN (1990, 1998)
       AND h.`year` IN (SELECT s.season_year FROM `ibl_plr_snapshots` s WHERE s.stats_gm > 0)
     GROUP BY h.`year`
   ) AS old_rows
   WHERE (SELECT COUNT(*) FROM `ibl_hist_stage_stale_copies` st
          WHERE st.`year` = old_rows.`year`) * 2 < old_rows.old_n) > 0,
  (SELECT 1 UNION SELECT 2),
  0
) AS guard_row_loss;

START TRANSACTION;

DELETE s
FROM `ibl_plr_snapshots` s
JOIN `ibl_plr_snapshots_backup_stale_copies` b ON b.id = s.id
WHERE s.season_year = 1998
  AND s.snapshot_phase = 'playoffs-rd1-gm4-7';

DELETE FROM `ibl_hist`
WHERE `year` IN (SELECT st.`year` FROM `ibl_hist_stage_stale_copies` st);

INSERT INTO `ibl_hist`
SELECT * FROM `ibl_hist_stage_stale_copies`;

COMMIT;
