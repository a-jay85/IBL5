-- Migration 235: vw_team_total_score scores NULL-quarter games from calc_points.
--
-- RecordHolders reads this view in TeamRecordRepository::getLargestMarginOfVictory and
-- getRegularSeasonGames (which feeds the longest-streak and season-start records). The
-- migration 121 body summed quarter columns only, so the restored 2004 Suns@Heat game
-- (ibl_box_scores_teams ids 104577 / 104578, NULL quarters by design) scored NULL for
-- both sides: its margin sorted last, and NULL > NULL credited the home team.
--
-- Same side-aware fallback as migration 199. calc_points is the row's own team, so the
-- visitor total reads the lower id of the pair and the home total reads the higher id.
-- The partner row comes from a LEFT JOIN on the pair key, so the view still returns one
-- row per ibl_box_scores_teams row and MariaDB can still merge it into the caller. A
-- subquery or window function in the SELECT list would force ALGORITHM=TEMPTABLE.
-- A row with no partner keeps its quarter sums. With NULL quarters it falls back to its
-- own calc_points for the visitor side and leaves the home side NULL.
-- CAST(... AS SIGNED) keeps both score columns signed bigint, because the margin query
-- subtracts them.

CREATE OR REPLACE VIEW `vw_team_total_score` AS
SELECT `b`.`game_date` AS `game_date`,
       `b`.`visitor_teamid` AS `visitor_teamid`,
       `b`.`home_teamid` AS `home_teamid`,
       `b`.`game_type` AS `game_type`,
       COALESCE(`b`.`visitor_q1_points` + `b`.`visitor_q2_points` + `b`.`visitor_q3_points` + `b`.`visitor_q4_points` + COALESCE(`b`.`visitor_ot_points`, 0),
                CAST(CASE WHEN `p`.`id` IS NULL OR `b`.`id` < `p`.`id` THEN `b`.`calc_points` ELSE `p`.`calc_points` END AS SIGNED)) AS `visitorScore`,
       COALESCE(`b`.`home_q1_points` + `b`.`home_q2_points` + `b`.`home_q3_points` + `b`.`home_q4_points` + COALESCE(`b`.`home_ot_points`, 0),
                CAST(CASE WHEN `b`.`id` > `p`.`id` THEN `b`.`calc_points` ELSE `p`.`calc_points` END AS SIGNED)) AS `homeScore`
FROM `ibl_box_scores_teams` `b`
LEFT JOIN `ibl_box_scores_teams` `p`
  ON `p`.`game_date` = `b`.`game_date`
 AND `p`.`visitor_teamid` = `b`.`visitor_teamid`
 AND `p`.`home_teamid` = `b`.`home_teamid`
 AND `p`.`game_of_that_day` <=> `b`.`game_of_that_day`
 AND `p`.`id` <> `b`.`id`;
