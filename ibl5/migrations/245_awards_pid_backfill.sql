-- destructive-migration[rewrite-no-backup,down-file-missing]: fills a column the previous migration added, so no earlier value exists to back up.
-- backlog#2560: fill ibl_awards.pid. Only NULL rows are touched, so a re-run changes nothing.
-- Names are compared without apostrophes, quotes or backticks. The column collation already ignores
-- case, accents and trailing spaces. This must give the same answer as ResolvesAwardPid.php.
-- Step 1: the one player of that name with an ibl_hist or ibl_plr_snapshots row for the award year.
-- ibl_hist holds only players with games, so the snapshots are read too: two players fit, no pid.
UPDATE ibl_awards a
  JOIN (SELECT name_key, year, MIN(pid) AS pid
          FROM (SELECT REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(name, '\'', ''), '"', ''), '’', ''), '‘', ''), '`', '') AS name_key, year, pid FROM ibl_hist
                UNION
                SELECT REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(name, '\'', ''), '"', ''), '’', ''), '‘', ''), '`', ''), season_year, pid FROM ibl_plr_snapshots) u
         GROUP BY name_key, year HAVING COUNT(DISTINCT pid) = 1) s
    ON s.name_key = REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(a.name, '\'', ''), '"', ''), '’', ''), '‘', ''), '`', '') AND s.year = a.year
   SET a.pid = s.pid
 WHERE a.pid IS NULL;
-- Step 2: neither table has that name for that year, and exactly one ibl_plr row holds it.
UPDATE ibl_awards a
  JOIN (SELECT REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(name, '\'', ''), '"', ''), '’', ''), '‘', ''), '`', '') AS name_key, MIN(pid) AS pid FROM ibl_plr
         GROUP BY name_key HAVING COUNT(*) = 1) p
    ON p.name_key = REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(a.name, '\'', ''), '"', ''), '’', ''), '‘', ''), '`', '')
  LEFT JOIN (SELECT REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(name, '\'', ''), '"', ''), '’', ''), '‘', ''), '`', '') AS name_key, year FROM ibl_hist
             UNION
             SELECT REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(name, '\'', ''), '"', ''), '’', ''), '‘', ''), '`', ''), season_year FROM ibl_plr_snapshots) s
    ON s.name_key = p.name_key AND s.year = a.year
   SET a.pid = p.pid
 WHERE a.pid IS NULL AND s.name_key IS NULL;
