-- Backfill ibl_draft_picks.teampick_teamid and owner_teamid from the team names.
-- a-jay85/IBL5-backlog#2481: every 2014 pick holds teamid 0, and 2013 pickids 1455 and 1459 hold swapped owner ids.
-- Statement 1 is the guard. Its scalar subquery returns one row when every pick name maps to a real team (1..28)
-- and two or more rows otherwise, which raises MariaDB error 1242 under any sql_mode and aborts the migration.
-- rollback-incompatible: only production's SchemaInvariantTest FK-gap inventory breaks, since it pins the exact list of pid/teamid columns without an FK and the FK-free ibl_draft_picks_backup_237 table adds two, and production PHP never reads the backup table
SELECT (
  SELECT 1
    FROM ibl_draft_picks dp
    LEFT JOIN ibl_team_info tp ON tp.team_name = dp.teampick
    LEFT JOIN ibl_team_info towner ON towner.team_name = dp.ownerofpick
   WHERE tp.teamid IS NULL
      OR towner.teamid IS NULL
      OR tp.teamid NOT BETWEEN 1 AND 28
      OR towner.teamid NOT BETWEEN 1 AND 28
  UNION ALL
  SELECT 1
) AS draft_pick_name_guard;

CREATE TABLE IF NOT EXISTS ibl_draft_picks_backup_237 LIKE ibl_draft_picks;

INSERT IGNORE INTO ibl_draft_picks_backup_237
  SELECT dp.*
    FROM ibl_draft_picks dp
    JOIN ibl_team_info tp ON tp.team_name = dp.teampick
    JOIN ibl_team_info towner ON towner.team_name = dp.ownerofpick
   WHERE dp.teampick_teamid <> tp.teamid
      OR dp.owner_teamid <> towner.teamid;

UPDATE ibl_draft_picks dp
  JOIN ibl_team_info tp ON tp.team_name = dp.teampick
  JOIN ibl_team_info towner ON towner.team_name = dp.ownerofpick
   SET dp.teampick_teamid = tp.teamid,
       dp.owner_teamid = towner.teamid
 WHERE dp.teampick_teamid <> tp.teamid
    OR dp.owner_teamid <> towner.teamid;
