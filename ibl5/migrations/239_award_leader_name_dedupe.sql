-- destructive-migration[rewrite-no-backup,down-file-missing]: deletes stat-leader rows that copy a same-spot ibl_plr-name row and renames the rest to their ibl_plr name; scripts/undo/ holds the table_id undo. No down file: the old-code-compat gate cannot apply one yet.
-- backlog#2484: AwaImporter wrote .car names (cut at 16 characters, no "(I)" suffix); an older writer dropped apostrophes.
-- Canonical name = ibl_plr.name. Scope: award LIKE '% Leader (%)' only.
-- Step 1: delete a cut-off or apostrophe-less copy when its ibl_plr-name twin holds the same (year, award).
-- A copy whose own name is a real ibl_plr name is a different player and stays (a true tie).
DELETE c FROM ibl_awards c
  JOIN ibl_awards f
    ON f.year = c.year
   AND f.award = c.award
   AND f.table_id <> c.table_id
 WHERE c.award LIKE '% Leader (%)'
   AND EXISTS (SELECT 1 FROM ibl_plr pf WHERE pf.name = f.name)
   AND NOT EXISTS (SELECT 1 FROM ibl_plr pc WHERE pc.name = c.name)
   AND (
        (CHAR_LENGTH(f.name) > 16 AND LEFT(f.name, 16) = c.name)
     OR (f.name LIKE '%''%' AND c.name NOT LIKE '%''%' AND REPLACE(f.name, '''', '') = c.name)
   );
-- Step 2: delete a suffix-less copy ("John Stockton") when the suffixed twin ("John Stockton (I)") holds the
-- same spot, the suffixed player has an ibl_hist row that year, and no player with the bare name does.
-- pid 5262 "John Stockton" plays 2005-2009, so his 2005 and 2008 rows have no twin and stay.
DELETE c FROM ibl_awards c
  JOIN ibl_awards f
    ON f.year = c.year
   AND f.award = c.award
   AND f.table_id <> c.table_id
 WHERE c.award LIKE '% Leader (%)'
   AND f.name LIKE CONCAT(c.name, ' (%)')
   AND EXISTS (SELECT 1 FROM ibl_plr pf JOIN ibl_hist hf ON hf.pid = pf.pid AND hf.year = f.year WHERE pf.name = f.name)
   AND NOT EXISTS (SELECT 1 FROM ibl_plr pc JOIN ibl_hist hc ON hc.pid = pc.pid AND hc.year = c.year WHERE pc.name = c.name);
-- Step 3: rename a remaining cut-off or apostrophe-less row to its one ibl_plr match. Ambiguous prefixes stay.
UPDATE ibl_awards a
  JOIN ibl_plr p
    ON (CHAR_LENGTH(p.name) > 16 AND LEFT(p.name, 16) = a.name)
    OR (p.name LIKE '%''%' AND a.name NOT LIKE '%''%' AND REPLACE(p.name, '''', '') = a.name)
   SET a.name = p.name
 WHERE a.award LIKE '% Leader (%)'
   AND NOT EXISTS (SELECT 1 FROM ibl_plr x WHERE x.name = a.name)
   AND (SELECT COUNT(DISTINCT y.name) FROM ibl_plr y
         WHERE (CHAR_LENGTH(y.name) > 16 AND LEFT(y.name, 16) = a.name)
            OR (y.name LIKE '%''%' AND a.name NOT LIKE '%''%' AND REPLACE(y.name, '''', '') = a.name)) = 1;
-- Step 4: rename a remaining suffix-less row when exactly one suffixed player was active that year
-- and no bare-name player was. Re-running finds nothing to delete or rename.
UPDATE ibl_awards a
  JOIN ibl_plr p ON p.name LIKE CONCAT(a.name, ' (%)')
  JOIN ibl_hist h ON h.pid = p.pid AND h.year = a.year
   SET a.name = p.name
 WHERE a.award LIKE '% Leader (%)'
   AND NOT EXISTS (SELECT 1 FROM ibl_plr pc JOIN ibl_hist hc ON hc.pid = pc.pid AND hc.year = a.year WHERE pc.name = a.name)
   AND (SELECT COUNT(DISTINCT y.name) FROM ibl_plr y JOIN ibl_hist hy ON hy.pid = y.pid AND hy.year = a.year
         WHERE y.name LIKE CONCAT(a.name, ' (%)')) = 1;
