-- Backfill blank ibl_plr.draftedby for past rookies.
--
-- The draft flow never wrote draftedby, and the .plr import leaves it blank,
-- so drafted players show no drafting team. This migration fills the blank
-- cells from two sources, in this order (the first writer wins, because every
-- later statement skips rows an earlier one filled):
--   1. slot match (year, round, pick) from ibl_draft
--   2. slot match from ibl_jsb_draft_results, with a name check
--   3. same-year unique-name match from ibl_draft
--   4. same-year unique-name match from ibl_jsb_draft_results
--
-- Static SQL, no user input, fills blanks only, never overwrites a value.
-- A slot or name fills only when exactly one usable source row and exactly
-- one blank ibl_plr row hold it. Team names longer than the varchar(16)
-- column are skipped. Every statement is idempotent on its own, so a run that
-- stops halfway is safe to re-run.
--
-- Year offset: ibl_draft.year and ibl_plr.draftyear hold the season's ending
-- year (DraftController stamps Season::endingYear). ibl_jsb_draft_results
-- .draft_year holds the beginning year, one less. Joined on the same year, a
-- jsb slot names a different player about 99% of the time; shifted by one,
-- the names agree. So every jsb join below uses draft_year + 1.
--
-- jsb player_name is cut to 16 characters, so a jsb name matches an ibl_plr
-- name when the two are equal, or when the jsb name is 16 characters long and
-- equals the first 16 characters of the ibl_plr name. The slot statement
-- still needs that name check: the same jsb slot holds a different player
-- in about 1 of 10 slots whose team is already known.
--
-- Statement 1 matches FillDraftedByStep::FILL_FROM_DRAFT_SQL, which keeps
-- running after every .plr import.
--
-- destructive-migration[rewrite-no-backup,down-file-missing]: every UPDATE writes only cells whose draftedby is blank (NULL or empty), so no existing value is replaced and there is nothing to back up or restore

UPDATE ibl_plr p
JOIN (
  SELECT `year` AS y, `round` AS r, `pick` AS k, MIN(team) AS team
  FROM ibl_draft
  WHERE team <> '' AND CHAR_LENGTH(team) <= 16
  GROUP BY `year`, `round`, `pick`
  HAVING COUNT(*) = 1
) s ON s.y = p.draftyear AND s.r = p.draftround AND s.k = p.draftpickno
JOIN (
  SELECT draftyear, draftround, draftpickno
  FROM ibl_plr
  WHERE COALESCE(draftedby, '') = '' AND draftround > 0
  GROUP BY draftyear, draftround, draftpickno
  HAVING COUNT(*) = 1
) u ON u.draftyear = p.draftyear AND u.draftround = p.draftround AND u.draftpickno = p.draftpickno
SET p.draftedby = s.team,
    p.draftedbycurrentname = IF(COALESCE(p.draftedbycurrentname, '') = '', s.team, p.draftedbycurrentname)
WHERE COALESCE(p.draftedby, '') = '' AND p.draftround > 0;

UPDATE ibl_plr p
JOIN (
  SELECT draft_year + 1 AS y, `round` AS r, pick AS k, MIN(team_name) AS team, MIN(player_name) AS nm
  FROM ibl_jsb_draft_results
  WHERE team_name <> '' AND CHAR_LENGTH(team_name) <= 16
  GROUP BY draft_year, `round`, pick
  HAVING COUNT(*) = 1
) s ON s.y = p.draftyear AND s.r = p.draftround AND s.k = p.draftpickno
  AND (s.nm = p.name OR (CHAR_LENGTH(s.nm) = 16 AND s.nm = LEFT(p.name, 16)))
JOIN (
  SELECT draftyear, draftround, draftpickno
  FROM ibl_plr
  WHERE COALESCE(draftedby, '') = '' AND draftround > 0
  GROUP BY draftyear, draftround, draftpickno
  HAVING COUNT(*) = 1
) u ON u.draftyear = p.draftyear AND u.draftround = p.draftround AND u.draftpickno = p.draftpickno
SET p.draftedby = s.team,
    p.draftedbycurrentname = IF(COALESCE(p.draftedbycurrentname, '') = '', s.team, p.draftedbycurrentname)
WHERE COALESCE(p.draftedby, '') = '' AND p.draftround > 0;

UPDATE ibl_plr p
JOIN (
  SELECT `year` AS y, player AS nm, MIN(team) AS team
  FROM ibl_draft
  WHERE team <> '' AND CHAR_LENGTH(team) <= 16
  GROUP BY `year`, player
  HAVING COUNT(*) = 1
) s ON s.y = p.draftyear AND s.nm = p.name
JOIN (
  SELECT draftyear, name
  FROM ibl_plr
  WHERE COALESCE(draftedby, '') = '' AND draftround > 0
  GROUP BY draftyear, name
  HAVING COUNT(*) = 1
) u ON u.draftyear = p.draftyear AND u.name = p.name
SET p.draftedby = s.team,
    p.draftedbycurrentname = IF(COALESCE(p.draftedbycurrentname, '') = '', s.team, p.draftedbycurrentname)
WHERE COALESCE(p.draftedby, '') = '' AND p.draftround > 0;

UPDATE ibl_plr p
JOIN (
  SELECT draft_year + 1 AS y, player_name AS nm, MIN(team_name) AS team
  FROM ibl_jsb_draft_results
  WHERE team_name <> '' AND CHAR_LENGTH(team_name) <= 16
  GROUP BY draft_year, player_name
  HAVING COUNT(*) = 1
) s ON s.y = p.draftyear
  AND (s.nm = p.name OR (CHAR_LENGTH(s.nm) = 16 AND s.nm = LEFT(p.name, 16)))
JOIN (
  SELECT draftyear, LEFT(name, 16) AS n16
  FROM ibl_plr
  WHERE COALESCE(draftedby, '') = '' AND draftround > 0
  GROUP BY draftyear, LEFT(name, 16)
  HAVING COUNT(*) = 1
) u ON u.draftyear = p.draftyear AND u.n16 = LEFT(p.name, 16)
SET p.draftedby = s.team,
    p.draftedbycurrentname = IF(COALESCE(p.draftedbycurrentname, '') = '', s.team, p.draftedbycurrentname)
WHERE COALESCE(p.draftedby, '') = '' AND p.draftround > 0;
