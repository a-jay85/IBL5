-- destructive-migration[rewrite-no-backup,down-file-missing]: fills a column the previous migration added, so no earlier value exists to back up.
-- backlog#2560: fill ibl_awards.pid. Only NULL rows are touched, so a re-run changes nothing.
-- Step 1: the one player of that name with an ibl_hist row for the award year.
UPDATE ibl_awards a
  JOIN (SELECT name, year, MIN(pid) AS pid FROM ibl_hist
         GROUP BY name, year HAVING COUNT(DISTINCT pid) = 1) h
    ON h.name = a.name AND h.year = a.year
   SET a.pid = h.pid
 WHERE a.pid IS NULL;
-- Step 2: no ibl_hist row for that name and year, one player in that season's snapshots.
UPDATE ibl_awards a
  JOIN (SELECT name, season_year, MIN(pid) AS pid FROM ibl_plr_snapshots
         GROUP BY name, season_year HAVING COUNT(DISTINCT pid) = 1) s
    ON s.name = a.name AND s.season_year = a.year
   SET a.pid = s.pid
 WHERE a.pid IS NULL
   AND NOT EXISTS (SELECT 1 FROM ibl_hist h WHERE h.name = a.name AND h.year = a.year);
-- Step 3: no season evidence at all, and exactly one ibl_plr row holds the name.
UPDATE ibl_awards a
  JOIN (SELECT name, MIN(pid) AS pid FROM ibl_plr
         GROUP BY name HAVING COUNT(*) = 1) p
    ON p.name = a.name
   SET a.pid = p.pid
 WHERE a.pid IS NULL
   AND NOT EXISTS (SELECT 1 FROM ibl_hist h WHERE h.name = a.name AND h.year = a.year)
   AND NOT EXISTS (SELECT 1 FROM ibl_plr_snapshots s WHERE s.name = a.name AND s.season_year = a.year);
