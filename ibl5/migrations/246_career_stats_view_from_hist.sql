-- Migration 246: vw_player_career_stats sums career totals from ibl_hist.
--
-- The view used to read the stored ibl_plr.car_* columns, and some of those hold corrupt values
-- (one player showed 164946 career points in 83 games). It now sums ibl_hist, one row per
-- finished season.
--
-- A season counts only when:
--   * its year is before the 'Current Season Ending Year' setting, so the season in progress
--     stays out, as it did with car_*; and
--   * ibl_plr_snapshots holds a games-bearing regular-season or playoff snapshot for it.
--     RefreshIblHistStep writes a HEAT or camp line into ibl_hist when a player-season has
--     nothing better.
-- Repositories\CareerTotalsQuery applies the same two rules.
--
-- playoff_minutes read ibl_plr.car_playoff_min, which is 0 for every player. It now reads the
-- playoff box-score totals in ibl_playoff_career_totals.
--
-- Column names and order are unchanged. Counts are cast to SIGNED because SUM() returns DECIMAL,
-- which mysqli hands to PHP as a string.
--
-- rollback-incompatible: only the production branch ApiPlayerStatsRepository database tests expect this view to echo stored ibl_plr.car_* values; production PHP reads the same columns and types and runs unchanged on this schema

CREATE OR REPLACE VIEW `vw_player_career_stats` AS
SELECT
  `p`.`uuid`        AS `player_uuid`,
  `p`.`pid`         AS `pid`,
  `p`.`name`        AS `name`,
  CAST(COALESCE(`c`.`games`, 0) AS SIGNED)    AS `career_games`,
  CAST(COALESCE(`c`.`minutes`, 0) AS SIGNED)  AS `career_minutes`,
  CAST(COALESCE(`c`.`pts`, 0) AS SIGNED)      AS `career_points`,
  CAST(COALESCE(`c`.`reb`, 0) AS SIGNED)      AS `career_rebounds`,
  CAST(COALESCE(`c`.`ast`, 0) AS SIGNED)      AS `career_assists`,
  CAST(COALESCE(`c`.`stl`, 0) AS SIGNED)      AS `career_steals`,
  CAST(COALESCE(`c`.`blk`, 0) AS SIGNED)      AS `career_blocks`,
  ROUND(`c`.`pts` / NULLIF(`c`.`games`, 0), 1) AS `ppg_career`,
  ROUND(`c`.`reb` / NULLIF(`c`.`games`, 0), 1) AS `rpg_career`,
  ROUND(`c`.`ast` / NULLIF(`c`.`games`, 0), 1) AS `apg_career`,
  ROUND(`c`.`fgm` / NULLIF(`c`.`fga`, 0), 3)   AS `fg_pct_career`,
  ROUND(`c`.`ftm` / NULLIF(`c`.`fta`, 0), 3)   AS `ft_pct_career`,
  ROUND(`c`.`tgm` / NULLIF(`c`.`tga`, 0), 3)   AS `three_pt_pct_career`,
  CAST(COALESCE(`po`.`minutes`, 0) AS SIGNED)  AS `playoff_minutes`,
  `p`.`draftyear`   AS `draft_year`,
  `p`.`draftround`  AS `draft_round`,
  `p`.`draftpickno` AS `draft_pick`,
  `p`.`draftedby`   AS `drafted_by_team`,
  `p`.`created_at`  AS `created_at`,
  `p`.`updated_at`  AS `updated_at`
FROM `ibl_plr` `p`
LEFT JOIN (
  SELECT
    `h`.`pid`          AS `pid`,
    SUM(`h`.`games`)   AS `games`,
    SUM(`h`.`minutes`) AS `minutes`,
    SUM(`h`.`fgm`)     AS `fgm`,
    SUM(`h`.`fga`)     AS `fga`,
    SUM(`h`.`ftm`)     AS `ftm`,
    SUM(`h`.`fta`)     AS `fta`,
    SUM(`h`.`tgm`)     AS `tgm`,
    SUM(`h`.`tga`)     AS `tga`,
    SUM(`h`.`reb`)     AS `reb`,
    SUM(`h`.`ast`)     AS `ast`,
    SUM(`h`.`stl`)     AS `stl`,
    SUM(`h`.`blk`)     AS `blk`,
    SUM(`h`.`pts`)     AS `pts`
  FROM `ibl_hist` `h`
  WHERE `h`.`year` < (
      SELECT CAST(`s`.`setting_value` AS SIGNED)
      FROM `ibl_settings` `s`
      WHERE `s`.`setting_key` = 'Current Season Ending Year' AND `s`.`league` = 'ibl'
    )
    AND EXISTS (
      SELECT 1
      FROM `ibl_plr_snapshots` `snap`
      WHERE `snap`.`pid` = `h`.`pid`
        AND `snap`.`season_year` = `h`.`year`
        AND `snap`.`stats_gm` > 0
        AND `snap`.`snapshot_phase` <> 'preseason'
        AND `snap`.`snapshot_phase` NOT LIKE 'offseason%'
        AND NOT (`snap`.`snapshot_phase` IN ('post-preseason', 'pre-preseason', 'training-camp', 'pre-training-camp', 'post-training-camp') OR `snap`.`snapshot_phase` LIKE 'preseason-%')
        AND NOT (`snap`.`snapshot_phase` IN ('heat', 'pre-heat', 'post-heat') OR `snap`.`snapshot_phase` LIKE 'heat-%')
    )
  GROUP BY `h`.`pid`
) `c` ON `c`.`pid` = `p`.`pid`
LEFT JOIN `ibl_playoff_career_totals` `po` ON `po`.`pid` = `p`.`pid`;
