-- Optional offseason columns on ibl_draft_class.
--
-- The JSB offseason export writes a new .plr row for every drafted rookie. A
-- rookie row needs height, weight, peak age, clutch, consistency, a games and
-- average-minutes pair for the Calculate Stats line, and personal fouls. The
-- draft-class CSV can now carry them (uploadDraftClass.php, fields 28-35).
--
-- Every column is NULL by default. NULL means "use the export-time default"
-- (PlrRookieDefaults, or the position average for height and weight), so a
-- 27-column legacy file keeps importing.
--
-- ADD COLUMN IF NOT EXISTS makes a re-run a no-op.

ALTER TABLE ibl_draft_class
  ADD COLUMN IF NOT EXISTS height_in TINYINT UNSIGNED NULL DEFAULT NULL COMMENT 'Height in inches; NULL = position average at export',
  ADD COLUMN IF NOT EXISTS weight_lb SMALLINT UNSIGNED NULL DEFAULT NULL COMMENT 'Weight in pounds; NULL = position average at export',
  ADD COLUMN IF NOT EXISTS peak_age TINYINT UNSIGNED NULL DEFAULT NULL COMMENT 'Peak age; NULL = age + 6 at export',
  ADD COLUMN IF NOT EXISTS clutch TINYINT UNSIGNED NULL DEFAULT NULL COMMENT 'Clutch rating 0-9; NULL = 2 at export',
  ADD COLUMN IF NOT EXISTS consistency TINYINT UNSIGNED NULL DEFAULT NULL COMMENT 'Consistency rating 0-9; NULL = 2 at export',
  ADD COLUMN IF NOT EXISTS games TINYINT UNSIGNED NULL DEFAULT NULL COMMENT 'Games in the Calculate Stats line; NULL = 82 at export',
  ADD COLUMN IF NOT EXISTS avg_min TINYINT UNSIGNED NULL DEFAULT NULL COMMENT 'Average minutes per game in the Calculate Stats line, 24-48; NULL = 34 at export',
  ADD COLUMN IF NOT EXISTS pf SMALLINT UNSIGNED NULL DEFAULT NULL COMMENT 'Personal fouls in the Calculate Stats line; NULL = 74 per 1000 minutes at export';
