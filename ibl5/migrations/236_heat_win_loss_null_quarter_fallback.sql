-- Migration 236: the HEAT win/loss view counts a game with NULL quarter columns.
--
-- Every quarter sum on such a game is NULL, so the old view credited neither team. The view now
-- falls back to calc_points, a per-row generated column holding that row's own team total. The
-- lowest id of the pair is the visitor row and the highest id is the home row, so each side reads
-- its own row. One COALESCE on the grouped row would give both sides the same number.
--
-- Same pattern as ibl_team_win_loss in migration 199. HEAT filter and grouping are unchanged.

CREATE OR REPLACE VIEW `ibl_heat_win_loss` AS
with unique_games as (
  select `ibl_box_scores_teams`.`game_date` AS `game_date`,
         `ibl_box_scores_teams`.`visitor_teamid` AS `visitor_teamid`,
         `ibl_box_scores_teams`.`home_teamid` AS `home_teamid`,
         `ibl_box_scores_teams`.`game_of_that_day` AS `game_of_that_day`,
         min(`ibl_box_scores_teams`.`id`) AS `visitor_row_id`,
         max(`ibl_box_scores_teams`.`id`) AS `home_row_id`
  from `ibl_box_scores_teams`
  where `ibl_box_scores_teams`.`game_type` = 3 and year(`ibl_box_scores_teams`.`game_date`) < 9000
  group by `ibl_box_scores_teams`.`game_date`,`ibl_box_scores_teams`.`visitor_teamid`,`ibl_box_scores_teams`.`home_teamid`,`ibl_box_scores_teams`.`game_of_that_day`
),
scored_games as (
  select `u`.`game_date` AS `game_date`,
         `u`.`visitor_teamid` AS `visitor_teamid`,
         `u`.`home_teamid` AS `home_teamid`,
         coalesce(`v`.`visitor_q1_points` + `v`.`visitor_q2_points` + `v`.`visitor_q3_points` + `v`.`visitor_q4_points` + coalesce(`v`.`visitor_ot_points`,0), `v`.`calc_points`) AS `visitor_total`,
         coalesce(`v`.`home_q1_points` + `v`.`home_q2_points` + `v`.`home_q3_points` + `v`.`home_q4_points` + coalesce(`v`.`home_ot_points`,0), `h`.`calc_points`) AS `home_total`
  from `unique_games` `u`
  join `ibl_box_scores_teams` `v` on `v`.`id` = `u`.`visitor_row_id`
  join `ibl_box_scores_teams` `h` on `h`.`id` = `u`.`home_row_id`
),
team_games as (
  select `scored_games`.`visitor_teamid` AS `teamid`,
         `scored_games`.`game_date` AS `game_date`,
         if(`scored_games`.`visitor_total` > `scored_games`.`home_total`,1,0) AS `win`,
         if(`scored_games`.`visitor_total` < `scored_games`.`home_total`,1,0) AS `loss`
  from `scored_games`
  union all
  select `scored_games`.`home_teamid` AS `teamid`,
         `scored_games`.`game_date` AS `game_date`,
         if(`scored_games`.`home_total` > `scored_games`.`visitor_total`,1,0) AS `win`,
         if(`scored_games`.`home_total` < `scored_games`.`visitor_total`,1,0) AS `loss`
  from `scored_games`
)
select year(`tg`.`game_date`) AS `year`,
       `ti`.`team_name` AS `currentname`,
       coalesce(`fs`.`team_name`,`ti`.`team_name`) AS `namethatyear`,
       cast(sum(`tg`.`win`) as unsigned) AS `wins`,
       cast(sum(`tg`.`loss`) as unsigned) AS `losses`
from ((`team_games` `tg` join `ibl_team_info` `ti` on(`ti`.`teamid` = `tg`.`teamid`)) left join `ibl_franchise_seasons` `fs` on(`fs`.`franchise_id` = `tg`.`teamid` and `fs`.`season_ending_year` = year(`tg`.`game_date`) + 1))
group by `tg`.`teamid`,year(`tg`.`game_date`),`ti`.`team_name`,coalesce(`fs`.`team_name`,`ti`.`team_name`);
