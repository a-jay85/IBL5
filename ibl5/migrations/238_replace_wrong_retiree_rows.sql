-- Migration: 238_replace_wrong_retiree_rows.sql
-- Purpose: a-jay85/IBL5-backlog#2483. retirement_year 2008 holds the seven 2007
--   retirees again, read from 07-08_40_playoffs.zip, a save made before JSB
--   closed 2007-08 (its .his ends at 2007). The right 2008 list is IBL5.ret in
--   08-09_01_preseason.zip (its .his ends at 2008).
-- Guard: changes rows only when all seven wrong jsb_pids sit under 2008, whether
--   or not other 2008 rows exist. An empty CI seed, a fixed DB and a partly
--   hand-edited set stay as they are.
-- Idempotent: after one run the guard counts 0 wrong rows and both statements no-op.
-- Rollback: delete the seven inserted 2008 rows and re-insert the seven deleted
--   ones: 327 Arvydas Sabonis, 1250 Jamal Murray, 2000 Gary Payton, 2750 Donta Smith,
--   3301 Frank Johnson II, 3307 Anthony Tolliver, 5318 Troy Bell (pid = jsb_pid).
-- destructive-migration[rewrite-no-backup,down-file-missing]: the deleted 2008 rows are wrong copies of the seven 2007 rows, which stay, so nothing is lost and a revert must not bring them back

SET @wrong_2008 := (SELECT COUNT(*) FROM ibl_jsb_retired_players
    WHERE retirement_year = 2008 -- literal-check: 2008 -> ibl_jsb_retired_players.retirement_year smallint(6) (per ibl5/docs/schema/current-schema.sql)
      AND jsb_pid IN (327, 1250, 2000, 2750, 3301, 3307, 5318)); -- literal-check: 327..5318 -> ibl_jsb_retired_players.jsb_pid int(11) (per ibl5/docs/schema/current-schema.sql)
SET @fix_2008 := (@wrong_2008 = 7);

DELETE FROM ibl_jsb_retired_players
 WHERE @fix_2008 = 1
   AND retirement_year = 2008 -- literal-check: 2008 -> ibl_jsb_retired_players.retirement_year smallint(6) (per ibl5/docs/schema/current-schema.sql)
   AND jsb_pid IN (327, 1250, 2000, 2750, 3301, 3307, 5318); -- literal-check: 327..5318 -> ibl_jsb_retired_players.jsb_pid int(11) (per ibl5/docs/schema/current-schema.sql)

INSERT IGNORE INTO ibl_jsb_retired_players (jsb_pid, player_name, retirement_year, pid)
SELECT r.jsb_pid, r.player_name, 2008, r.pid -- literal-check: 2008 -> ibl_jsb_retired_players.retirement_year smallint(6) (per ibl5/docs/schema/current-schema.sql)
  FROM (
    SELECT 1230 AS jsb_pid, 'Michael Jordan' AS player_name, 1230 AS pid -- literal-check: 1230 -> ibl_jsb_retired_players.pid int(11) (per ibl5/docs/schema/current-schema.sql)
    UNION ALL SELECT 3604, 'Mark Hendrickson', 3604 -- literal-check: 'Mark Hendrickson' -> ibl_jsb_retired_players.player_name varchar(64) (per ibl5/docs/schema/current-schema.sql)
    UNION ALL SELECT 1481, 'Lenny Wilkens', 1481 -- literal-check: 1481 -> ibl_jsb_retired_players.jsb_pid int(11) (per ibl5/docs/schema/current-schema.sql)
    UNION ALL SELECT 1237, 'Brandon Ingram', 1237 -- literal-check: 1237 -> ibl_jsb_retired_players.jsb_pid int(11) (per ibl5/docs/schema/current-schema.sql)
    UNION ALL SELECT 933, 'Rajon Rondo', 933 -- literal-check: 933 -> ibl_jsb_retired_players.jsb_pid int(11) (per ibl5/docs/schema/current-schema.sql)
    UNION ALL SELECT 2734, 'Josh Childress', 2734 -- literal-check: 2734 -> ibl_jsb_retired_players.jsb_pid int(11) (per ibl5/docs/schema/current-schema.sql)
    UNION ALL SELECT 2450, 'Keyon Dooling', 2450 -- literal-check: 2450 -> ibl_jsb_retired_players.jsb_pid int(11) (per ibl5/docs/schema/current-schema.sql)
  ) AS r
 WHERE @fix_2008 = 1;
