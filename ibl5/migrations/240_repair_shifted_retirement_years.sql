-- Migration: 240_repair_shifted_retirement_years.sql
-- Purpose: a-jay85/IBL5-backlog#2527. Every row from 1990 through 2007 holds the
--   retirees of closed season N at retirement_year N+1. A scan of all 755 saves in
--   the backups matched each closed season's .ret set to the DB rows one year
--   later, as an exact set. This moves each set back one season and deletes seven
--   1989 rows whose pid names a different person.
-- Trace:
--   * Closed 1990 and 1992 retired nobody, so 1990 and 1992 are empty after the
--     repair.
--   * For closed 2007 the migration keeps the seven names that 40 of the 41
--     post-close saves hold. The one other save (06-07_36_finals) adds Granger,
--     removed by migration 164.
--   * The seven 1989 rows come from the 88-89 saves, which carry no .his, and
--     their pid points at another player in ibl_plr. Stored name vs ibl_plr name:
--     59 Andre Turner vs Joe Barry Carroll, 129 Vinnie Johnson vs Sidney Lowe,
--     136 Steve Harris vs Dave Hoppen, 208 Rolando Ferreira vs Hakeem Olajuwon,
--     247 Mike Champion vs Charles Smith, 284 Jerome Whitehead vs Alton Lister,
--     300 Pace Mannion vs T.R. Dunn (I).
-- Guard: changes nothing unless rows 1989..2007 are exactly the 132 measured
--   (jsb_pid, retirement_year) tuples, with the seven 1989 rows also matching by
--   name. Any other state (the CI seed, an already-repaired table, a drifted
--   copy) is a silent no-op.
-- Order: deletes the 1989 rows first, then moves the oldest year first, so a
--   target year is always empty when rows land in it. pid 632 sits in two
--   adjacent years, so moving 2006 before 2005 would hit uk_jsb_pid_year.
-- Idempotent: after the repair the range holds 125 rows, so the guard is false on
--   any later run.
-- Untouched: 2008 rows, ibl_plr, and every row outside 1989..2007.
-- Rollback: move each year forward again, newest first (2006 back to 2007 for its
--   11 pids, and so on down to 1989 back to 1990). Then re-insert the seven 1989
--   rows with their names and pid = jsb_pid. That restores jsb_pid, player_name,
--   retirement_year and pid. id and created_at get new values.
-- literal-check: 1989..2008 -> ibl_jsb_retired_players.retirement_year smallint(6) (per ibl5/docs/schema/current-schema.sql)
-- literal-check: 1..5318 -> ibl_jsb_retired_players.jsb_pid int(11) (per ibl5/docs/schema/current-schema.sql)
-- literal-check: 'Rolando Ferreira' -> ibl_jsb_retired_players.player_name varchar(64) (per ibl5/docs/schema/current-schema.sql)
-- Date: 2026-12-19
-- destructive-migration[rewrite-no-backup,down-file-missing]: every row is named by a literal (jsb_pid, year) tuple and the header gives the manual rollback with the seven deleted names. bin/predeploy-db-snapshot dumps the whole database before this deploys

SET @rows_in_range_2527 = (
    SELECT COUNT(*) FROM ibl_jsb_retired_players
     WHERE retirement_year BETWEEN 1989 AND 2007
);

SET @before_hits_2527 = (
    SELECT COUNT(*) FROM ibl_jsb_retired_players
     WHERE (retirement_year = 1989 AND (jsb_pid, player_name) IN (
                (59, 'Andre Turner'), (129, 'Vinnie Johnson'), (136, 'Steve Harris'),
                (208, 'Rolando Ferreira'), (247, 'Mike Champion'),
                (284, 'Jerome Whitehead'), (300, 'Pace Mannion')))
        OR (retirement_year = 1990 AND jsb_pid IN (89,162,239,250,340,472))
        OR (retirement_year = 1992 AND jsb_pid IN (72,98,101,184,206,300))
        OR (retirement_year = 1994 AND jsb_pid IN (129,133,169,191,211,1296))
        OR (retirement_year = 1995 AND jsb_pid IN (23,59,87,156,158,172,318,323,665,1803))
        OR (retirement_year = 1996 AND jsb_pid IN (99,108,168,188,221,251,266,338,1294))
        OR (retirement_year = 1997 AND jsb_pid IN (49,86,183,306,310,330,331,1787))
        OR (retirement_year = 1998 AND jsb_pid IN (145,226))
        OR (retirement_year = 1999 AND jsb_pid IN (6,8,19,43,46,50,80,109,131,137,160,170,216,283,293,676))
        OR (retirement_year = 2000 AND jsb_pid IN (1,56,127,164,208,228,246,277))
        OR (retirement_year = 2001 AND jsb_pid IN (60,138,1798,1801))
        OR (retirement_year = 2002 AND jsb_pid IN (939,968))
        OR (retirement_year = 2003 AND jsb_pid IN (31,143,304,621,2759,4179,4187,4200))
        OR (retirement_year = 2004 AND jsb_pid IN (614,663,1797,1999,2446,2754))
        OR (retirement_year = 2005 AND jsb_pid IN (618,619,623,632,1235,1505,1534,1997,2028,2054,2057))
        OR (retirement_year = 2006 AND jsb_pid IN (614,622,632,928,5292))
        OR (retirement_year = 2007 AND jsb_pid IN (627,643,947,1498,1762,2728,2736,2749,3299,3300,3328,
                                                  327,1250,2000,2750,3301,3307,5318))
);

SET @repair_2527 = (@rows_in_range_2527 = 132 AND @before_hits_2527 = 132);

DELETE FROM ibl_jsb_retired_players
 WHERE @repair_2527 = 1 AND retirement_year = 1989
   AND jsb_pid IN (59,129,136,208,247,284,300);

UPDATE ibl_jsb_retired_players SET retirement_year = 1989
 WHERE @repair_2527 = 1 AND retirement_year = 1990 AND jsb_pid IN (89,162,239,250,340,472);
UPDATE ibl_jsb_retired_players SET retirement_year = 1991
 WHERE @repair_2527 = 1 AND retirement_year = 1992 AND jsb_pid IN (72,98,101,184,206,300);
UPDATE ibl_jsb_retired_players SET retirement_year = 1993
 WHERE @repair_2527 = 1 AND retirement_year = 1994 AND jsb_pid IN (129,133,169,191,211,1296);
UPDATE ibl_jsb_retired_players SET retirement_year = 1994
 WHERE @repair_2527 = 1 AND retirement_year = 1995 AND jsb_pid IN (23,59,87,156,158,172,318,323,665,1803);
UPDATE ibl_jsb_retired_players SET retirement_year = 1995
 WHERE @repair_2527 = 1 AND retirement_year = 1996 AND jsb_pid IN (99,108,168,188,221,251,266,338,1294);
UPDATE ibl_jsb_retired_players SET retirement_year = 1996
 WHERE @repair_2527 = 1 AND retirement_year = 1997 AND jsb_pid IN (49,86,183,306,310,330,331,1787);
UPDATE ibl_jsb_retired_players SET retirement_year = 1997
 WHERE @repair_2527 = 1 AND retirement_year = 1998 AND jsb_pid IN (145,226);
UPDATE ibl_jsb_retired_players SET retirement_year = 1998
 WHERE @repair_2527 = 1 AND retirement_year = 1999 AND jsb_pid IN (6,8,19,43,46,50,80,109,131,137,160,170,216,283,293,676);
UPDATE ibl_jsb_retired_players SET retirement_year = 1999
 WHERE @repair_2527 = 1 AND retirement_year = 2000 AND jsb_pid IN (1,56,127,164,208,228,246,277);
UPDATE ibl_jsb_retired_players SET retirement_year = 2000
 WHERE @repair_2527 = 1 AND retirement_year = 2001 AND jsb_pid IN (60,138,1798,1801);
UPDATE ibl_jsb_retired_players SET retirement_year = 2001
 WHERE @repair_2527 = 1 AND retirement_year = 2002 AND jsb_pid IN (939,968);
UPDATE ibl_jsb_retired_players SET retirement_year = 2002
 WHERE @repair_2527 = 1 AND retirement_year = 2003 AND jsb_pid IN (31,143,304,621,2759,4179,4187,4200);
UPDATE ibl_jsb_retired_players SET retirement_year = 2003
 WHERE @repair_2527 = 1 AND retirement_year = 2004 AND jsb_pid IN (614,663,1797,1999,2446,2754);
UPDATE ibl_jsb_retired_players SET retirement_year = 2004
 WHERE @repair_2527 = 1 AND retirement_year = 2005 AND jsb_pid IN (618,619,623,632,1235,1505,1534,1997,2028,2054,2057);
UPDATE ibl_jsb_retired_players SET retirement_year = 2005
 WHERE @repair_2527 = 1 AND retirement_year = 2006 AND jsb_pid IN (614,622,632,928,5292);
UPDATE ibl_jsb_retired_players SET retirement_year = 2006
 WHERE @repair_2527 = 1 AND retirement_year = 2007 AND jsb_pid IN (627,643,947,1498,1762,2728,2736,2749,3299,3300,3328);
