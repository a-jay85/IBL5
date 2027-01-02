-- CI E2E seed data: minimal rows for Playwright smoke tests.
-- Imported AFTER migrations into the CI MariaDB service container.
--
-- RULES:
-- 1. Use INSERT ... ON DUPLICATE KEY UPDATE for any rows that may already
--    exist from migrations (e.g., ibl_settings). Plain INSERT fails with
--    ERROR 1062 Duplicate entry.
-- 2. Seed values must meet PHP WHERE-clause thresholds. For example, EOY MVP
--    requires stats_gm >= 41 AND stats_min / stats_gm >= 30. Always check
--    the PHP query before setting seed data values.

-- ============================================================
-- PHP-Nuke bootstrap tables
-- ============================================================

INSERT INTO nuke_config (
  sitename, nukeurl, site_logo, slogan, startdate, adminmail,
  anonpost, default_theme, overwrite_theme,
  foot1, foot2, foot3,
  commentlimit, anonymous, minpass, pollcomm, articlecomm,
  broadcast_msg, my_headlines, top, storyhome, user_news, oldnum,
  ultramode, banners, backend_title, backend_language, language, locale,
  multilingual, useflags, notify, notify_email, notify_subject,
  notify_message, notify_from, moderate, admingraphic,
  censor_mode, censor_replace,
  copyright, version_num, gfx_chk, nuke_editor, display_errors
) VALUES (
  'IBL5', 'http://localhost:8080/', '', 'Internet Basketball League', '2026-01-01',
  'admin@example.com',
  0, 'IBL', 1,
  '', '', '',
  4096, 'Anonymous', 5, 0, 0,
  0, 0, 10, 10, 0, 30,
  0, 0, '', 'en', 'english', 'en_US',
  0, 0, 0, '', '',
  '', '', 0, 1,
  0, '',
  '', '5.11', 0, 0, 0
);

-- ============================================================
-- IBL season bootstrap
-- ============================================================

INSERT INTO ibl_settings (setting_key, setting_value, league) VALUES
  ('Current Season Phase',        'Free Agency',  'ibl'),
  ('Current Season Ending Year',  '2026',         'ibl'),
  ('Allow Trades',                'No',           'ibl'),
  ('Allow Waiver Moves',          'No',           'ibl'),
  ('Show Draft Link',             'Off',          'ibl'),
  ('Free Agency Notifications',   'Off',          'ibl'),
  ('Sim Recap Discord Posting',   'Off',          'ibl'),
  ('Trivia Mode',                 'Off',          'ibl'),
  ('ASG Voting',                  'No',           'ibl'),
  ('EOY Voting',                  'No',           'ibl'),
  ('Sim Length in Days',           '7',            'ibl'),
  ('Current Season Phase',        'Preseason',    'olympics'),
  ('Current Season Ending Year',  '2026',         'olympics'),
  ('Sim Length in Days',           '3',            'olympics')
ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value);

INSERT INTO ibl_sim_dates (sim, start_date, end_date) VALUES
  (689, '2026-03-01', '2026-03-07');

-- ============================================================
-- Sim recap summaries (admin viewer — simSummaries.php)
-- Cleared first: migration 155 seeds MAX(ibl_sim_dates.sim) as a
-- done row with recap_text NULL, which would make the viewer's
-- row count and newest-first assertions nondeterministic.
-- ============================================================
DELETE FROM ibl_sim_game_recaps;
DELETE FROM ibl_sim_summaries;
INSERT INTO ibl_sim_summaries (sim, status, recap_text, intro_text, outro_text, themes_used, attempts, generated_at, created_at) VALUES
  (686, 'failed',  NULL, NULL, NULL, NULL, 2, NULL, '2026-02-08 09:00:00'),
  (687, 'pending', NULL, NULL, NULL, NULL, 0, NULL, '2026-02-15 09:00:00'),
  (688, 'done',    'Sim 688 recap: a wire-to-wire blowout behind a 41-point night from the rookie.', NULL, NULL, '["blowout","rookie"]', 1, '2026-02-22 10:05:00', '2026-02-22 09:00:00'),
  (689, 'done',    'Sim 689 recap: the Cannons erased a nine-point fourth-quarter deficit to win by three.', 'Another week of IBL action delivered drama from tip-off to the final buzzer.', 'The Cannons are one to watch as the season reaches its final stretch.', '["comeback"]', 1, '2026-03-01 10:05:00', '2026-03-01 09:00:00'),
  (690, 'done',    'Sim 690 full monolith recap. Boston edged Charlotte behind <@5> and <@12> down the stretch.', 'Boston came out with intensity.', 'A gritty performance to cap the week.', NULL, 1, '2026-03-14 10:05:00', '2026-03-14 09:00:00');
-- The per-game rows are inserted further down, after ibl_team_info: they carry
-- FKs to ibl_team_info(teamid), so inserting them here aborts the whole seed.

-- ============================================================
-- Teams (28 real franchises + Free Agents)
-- Only columns required by the app; others use table defaults.
-- ============================================================

INSERT INTO ibl_team_info (teamid, team_city, team_name, color1, color2, uuid) VALUES
  ( 0, '',             'Free Agents',  '888888', 'cccccc', 'b0000000-0000-0000-0000-000000000000'),
  ( 1, 'New York',     'Metros',       '003DA5', 'FF5733', 'b0000000-0000-0000-0000-000000000001'),
  ( 2, 'Los Angeles',  'Stars',        '552583', 'FDB927', 'b0000000-0000-0000-0000-000000000002'),
  ( 3, 'Chicago',      'Cougars',      'CE1141', '000000', 'b0000000-0000-0000-0000-000000000003'),
  ( 4, 'Detroit',      'Diesels',      '006BB6', 'ED174C', 'b0000000-0000-0000-0000-000000000004'),
  ( 5, 'Boston',       'Minutemen',    '007A33', 'BA9653', 'b0000000-0000-0000-0000-000000000005'),
  ( 6, 'Philadelphia', 'Rage',         'ED174C', '003DA5', 'b0000000-0000-0000-0000-000000000006'),
  ( 7, 'Orlando',      'Tropics',      '0077C0', '000000', 'b0000000-0000-0000-0000-000000000007'),
  ( 8, 'Miami',        'Monarchs',     '98002E', 'F9A01B', 'b0000000-0000-0000-0000-000000000008'),
  ( 9, 'Phoenix',      'Flames',       'E56020', '1D1160', 'b0000000-0000-0000-0000-000000000009'),
  (10, 'San Antonio',  'Spurs',        'C4CED4', '000000', 'b0000000-0000-0000-0000-000000000010'),
  (11, 'Portland',     'Pioneers',     'E03A3E', '000000', 'b0000000-0000-0000-0000-000000000011'),
  (12, 'Charlotte',    'Royals',       '1D428A', '00788C', 'b0000000-0000-0000-0000-000000000012'),
  (13, 'Houston',      'Apollos',      'CE1141', 'C4CED4', 'b0000000-0000-0000-0000-000000000013'),
  (14, 'Atlanta',      'Phoenixes',    'E03A3E', 'C1D32F', 'b0000000-0000-0000-0000-000000000014'),
  (15, 'Memphis',      'Blues',        '5D76A9', '12173F', 'b0000000-0000-0000-0000-000000000015'),
  (16, 'Minnesota',    'Blizzard',     '0C2340', '236192', 'b0000000-0000-0000-0000-000000000016'),
  (17, 'Toronto',      'Huskies',      'CE1141', '000000', 'b0000000-0000-0000-0000-000000000017'),
  (18, 'Milwaukee',    'Bucks',        '00471B', 'EEE1C6', 'b0000000-0000-0000-0000-000000000018'),
  (19, 'Denver',       'Nuggets',      '0E2240', 'FEC524', 'b0000000-0000-0000-0000-000000000019'),
  (20, 'Sacramento',   'Pilots',       '5A2D81', '63727A', 'b0000000-0000-0000-0000-000000000020'),
  (21, 'Dallas',       'Mavericks',    '00538C', '002B5E', 'b0000000-0000-0000-0000-000000000021'),
  (22, 'Cleveland',    'Cavaliers',    '6F263D', '041E42', 'b0000000-0000-0000-0000-000000000022'),
  (23, 'Seattle',      'Supersonics',  '006633', 'FFC200', 'b0000000-0000-0000-0000-000000000023'),
  (24, 'New Jersey',   'Nets',         '002A60', 'CD1041', 'b0000000-0000-0000-0000-000000000024'),
  (25, 'Washington',   'Generals',     '002B5C', 'E31837', 'b0000000-0000-0000-0000-000000000025'),
  (26, 'Indiana',      'Pacers',       '002D62', 'FDBB30', 'b0000000-0000-0000-0000-000000000026'),
  (27, 'Utah',         'Jazz',         '002B5C', '00471B', 'b0000000-0000-0000-0000-000000000027'),
  (28, 'Oklahoma City','Thunder',      '007AC1', 'EF6100', 'b0000000-0000-0000-0000-000000000028');

-- Per-game recaps for sims 689 and 690 (see the sim-summaries block above). Deferred to
-- here because ibl_sim_game_recaps FKs visitor_teamid/home_teamid to
-- ibl_team_info(teamid). Each natural key for sim 689 below has a matching pair of
-- ibl_box_scores_teams rows further down, so all three pass the admin viewer's
-- archived-box-score existence filter. Sim 690 row A (2026-03-10) has a matching
-- box score pair; row B (2026-03-11) has none and is intentionally orphaned.
INSERT INTO ibl_sim_game_recaps (sim, season_year, game_date, visitor_teamid, home_teamid, game_of_that_day, box_id, sort_order, recap_text) VALUES
  (689, 2026, '2026-02-20', 1, 2, 1, NULL, 0, '**Metros 105 @ Stars 98**\n<@1> · <@2>\nThe Metros dominated from the opening tip, cruising to a 105-98 victory.'),
  (689, 2026, '2026-03-03', 1, 3, 1, NULL, 1, '**Metros 117 @ Cougars 108**\n<@1> · <@3>\nA balanced offensive attack lifted the Metros past the Cougars in a tightly contested game.'),
  (689, 2026, '2026-03-05', 2, 1, 1, NULL, 2, '**Stars 95 @ Metros 88**\n<@2> · <@1>\nThe Stars held off a late Metros rally to steal a road win, 95-88.'),
  (690, 2026, '2026-03-10', 5, 12, 0, NULL, 0, 'The visiting team came out strong and never gave the lead back.'),
  (690, 2026, '2026-03-11', 5, 3, 0, NULL, 1, 'A grind-it-out road win in a game that never opened up.');

-- ============================================================
-- Standings (28 teams — FK to ibl_team_info)
-- ============================================================

-- Divisions must match League::DIVISION_NAMES = ['Atlantic', 'Central', 'Midwest', 'Pacific']
-- 7 teams per division: Atlantic & Central (Eastern), Midwest & Pacific (Western)
INSERT INTO ibl_standings (teamid, team_name, pct, league_record, wins, losses, conference, division) VALUES
  ( 1, 'Metros',       0.500, '20-20', 20, 20, 'Eastern',  'Atlantic'),
  ( 2, 'Stars',        0.500, '20-20', 20, 20, 'Western',  'Pacific'),
  ( 3, 'Cougars',      0.500, '20-20', 20, 20, 'Eastern',  'Central'),
  ( 4, 'Diesels',      0.500, '20-20', 20, 20, 'Eastern',  'Central'),
  ( 5, 'Minutemen',    0.500, '20-20', 20, 20, 'Eastern',  'Atlantic'),
  ( 6, 'Rage',         0.500, '20-20', 20, 20, 'Eastern',  'Atlantic'),
  ( 7, 'Tropics',      0.500, '20-20', 20, 20, 'Eastern',  'Atlantic'),
  ( 8, 'Monarchs',     0.500, '20-20', 20, 20, 'Eastern',  'Atlantic'),
  ( 9, 'Flames',       0.500, '20-20', 20, 20, 'Western',  'Pacific'),
  (10, 'Spurs',        0.500, '20-20', 20, 20, 'Western',  'Midwest'),
  (11, 'Pioneers',     0.500, '20-20', 20, 20, 'Western',  'Midwest'),
  (12, 'Royals',       0.500, '20-20', 20, 20, 'Eastern',  'Central'),
  (13, 'Apollos',      0.500, '20-20', 20, 20, 'Western',  'Midwest'),
  (14, 'Phoenixes',    0.500, '20-20', 20, 20, 'Eastern',  'Central'),
  (15, 'Blues',         0.500, '20-20', 20, 20, 'Western',  'Midwest'),
  (16, 'Blizzard',     0.500, '20-20', 20, 20, 'Western',  'Pacific'),
  (17, 'Huskies',      0.500, '20-20', 20, 20, 'Eastern',  'Atlantic'),
  (18, 'Bucks',        0.500, '20-20', 20, 20, 'Eastern',  'Central'),
  (19, 'Nuggets',      0.500, '20-20', 20, 20, 'Western',  'Pacific'),
  (20, 'Pilots',       0.500, '20-20', 20, 20, 'Western',  'Pacific'),
  (21, 'Mavericks',    0.500, '20-20', 20, 20, 'Western',  'Midwest'),
  (22, 'Cavaliers',    0.500, '20-20', 20, 20, 'Eastern',  'Central'),
  (23, 'Supersonics',  0.500, '20-20', 20, 20, 'Western',  'Pacific'),
  (24, 'Nets',         0.500, '20-20', 20, 20, 'Eastern',  'Atlantic'),
  (25, 'Generals',     0.500, '20-20', 20, 20, 'Eastern',  'Central'),
  (26, 'Pacers',       0.500, '20-20', 20, 20, 'Eastern',  'Central'),
  (27, 'Jazz',         0.500, '20-20', 20, 20, 'Western',  'Midwest'),
  (28, 'Thunder',      0.500, '20-20', 20, 20, 'Western',  'Pacific');

-- Clinch indicators for standings E2E tests
-- Y = clinched playoff berth, X = clinched division, W = clinched conference
UPDATE ibl_standings SET clinched_playoffs = 1 WHERE teamid = 1;
UPDATE ibl_standings SET clinched_division = 1 WHERE teamid = 2;
UPDATE ibl_standings SET clinched_conference = 1 WHERE teamid = 3;

-- ============================================================
-- Franchise seasons (required by trigger FK; 1 row per franchise)
-- ============================================================

INSERT INTO ibl_franchise_seasons (franchise_id, season_year, season_ending_year, team_city, team_name) VALUES
  ( 1, 2025, 2026, 'New York',      'Metros'),
  ( 2, 2025, 2026, 'Los Angeles',   'Stars'),
  ( 3, 2025, 2026, 'Chicago',       'Cougars'),
  ( 4, 2025, 2026, 'Detroit',       'Diesels'),
  ( 5, 2025, 2026, 'Boston',        'Minutemen'),
  ( 6, 2025, 2026, 'Philadelphia',  'Rage'),
  ( 7, 2025, 2026, 'Orlando',       'Tropics'),
  ( 8, 2025, 2026, 'Miami',         'Monarchs'),
  ( 9, 2025, 2026, 'Phoenix',       'Flames'),
  (10, 2025, 2026, 'San Antonio',   'Spurs'),
  (11, 2025, 2026, 'Portland',      'Pioneers'),
  (12, 2025, 2026, 'Charlotte',     'Royals'),
  (13, 2025, 2026, 'Houston',       'Apollos'),
  (14, 2025, 2026, 'Atlanta',       'Phoenixes'),
  (15, 2025, 2026, 'Memphis',       'Blues'),
  (16, 2025, 2026, 'Minnesota',     'Blizzard'),
  (17, 2025, 2026, 'Toronto',       'Huskies'),
  (18, 2025, 2026, 'Milwaukee',     'Bucks'),
  (19, 2025, 2026, 'Denver',        'Nuggets'),
  (20, 2025, 2026, 'Sacramento',    'Pilots'),
  (21, 2025, 2026, 'Dallas',        'Mavericks'),
  (22, 2025, 2026, 'Cleveland',     'Cavaliers'),
  (23, 2025, 2026, 'Seattle',       'Supersonics'),
  (24, 2025, 2026, 'New Jersey',    'Nets'),
  (25, 2025, 2026, 'Washington',    'Generals'),
  (26, 2025, 2026, 'Indiana',       'Pacers'),
  (27, 2025, 2026, 'Utah',          'Jazz'),
  (28, 2025, 2026, 'Oklahoma City', 'Thunder');

-- Historical franchise seasons for snapshot years 2024-2025
-- (ibl_hist refresh JOIN needs matching season_ending_year for team names)
INSERT INTO ibl_franchise_seasons (franchise_id, season_year, season_ending_year, team_city, team_name) VALUES
  ( 1, 2024, 2025, 'New York',     'Metros'),
  ( 2, 2024, 2025, 'Los Angeles',  'Stars'),
  ( 1, 2023, 2024, 'New York',     'Metros'),
  ( 2, 2023, 2024, 'Los Angeles',  'Stars');

-- Retired-era franchise identity. Franchise 10 is currently the San Antonio Spurs
-- (see ibl_team_info above), so this row's city/name differ from the live identity
-- and the HeadToHeadRecords `teams` axis must colour it from
-- ibl_franchise_era_branding rather than ibl_team_info.
INSERT INTO ibl_franchise_seasons (franchise_id, season_year, season_ending_year, team_city, team_name) VALUES
  (10, 2023, 2024, 'Charlotte',    'Hornets');

-- Retired franchise branding (ADR-0136). Migration 182 ships these same rows, but it
-- runs against an empty ibl_team_info (CI applies migrations *before* importing this
-- seed), so its INSERT IGNORE is silently rejected by fk_era_franchise. Re-insert them
-- here, after ibl_team_info is populated, so the era-branding join has data.
INSERT INTO ibl_franchise_era_branding (franchise_id, team_city, team_name, color1, color2) VALUES
  ( 4, 'Brooklyn',      'Nets',        '000000', 'FFFFFF'),
  (10, 'Charlotte',     'Hornets',     '00788C', '1D1160'),
  (16, 'Oklahoma City', 'Thunder',     '007AC1', 'EF6F31'),
  (16, 'Las Vegas',     'Thunder',     '1C1C1C', 'F5C518'),
  (17, 'San Antonio',   'Spurs',       'C4CED4', '000000'),
  (22, 'Seattle',       'Supersonics', '00653A', 'FFC200');

-- GM tenures for every franchise that carries seeded box scores (1, 2, 3, 5, 12).
-- The HeadToHeadRecords `gms` axis maps each game's franchise to the GM whose tenure
-- spans that game's season_year, so without these rows the gms matrix is empty.
-- end_season_year NULL = current tenure, which covers the seed's 2026 games.
--
-- gm_display_name must equal ibl_team_info.owner_name for the same franchise:
-- HeadToHeadRecordsController::resolveUserMatchKeys() highlights the logged-in
-- user's gms row by looking up owner_name and matching it against the axis key.
-- Franchise 1 therefore uses 'GM TestUser' (its seeded owner_name), not the CI
-- test account's username — that arrives from a repo secret and would not be
-- stable across environments. trg_gm_tenure_track adds a second, later-starting
-- tenure for franchise 1 when CI assigns gm_username; the gms lookup orders by
-- start_season_year then id, so the row below still wins.
INSERT INTO ibl_gm_tenures (franchise_id, gm_display_name, start_season_year, end_season_year, is_mid_season_start, is_mid_season_end) VALUES
  ( 1, 'GM TestUser',  2020, NULL, 0, 0),
  ( 2, 'GM Stars',     2020, NULL, 0, 0),
  ( 3, 'GM Cougars',   2020, NULL, 0, 0),
  ( 5, 'GM Minutemen', 2020, NULL, 0, 0),
  (12, 'GM Royals',    2020, NULL, 0, 0);

-- ============================================================
-- Players
--   pid=1,2: active on Metros (tid=1) for Compare Players + trading
--   pid=3:   retired for retirees toggle
--   pid=4,5: active on Stars (tid=2) for additional trading partner
--   pid=6,7: active on Phoenixes (tid=14, Atlanta) — first partner alphabetically by city
-- ordinal must be != 0 for players to appear in Compare Players datalist
-- ============================================================

INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (1, 'Test Player', 28, 28, 1, 'SG', 1,
   80, 75, 70, 65, 60, 72, 68, 70, 65,
   1, 3, 800, 880,
   0, 5,
   6, 4, 200, 'Test University',
   1, 5, 2021, 'Metros', 'Metros',
   41, 1260, 200, 450, 100, 120,
   60, 150, 40, 120, 180, 50,
   80, 20, 90,
   'a0000000-0000-0000-0000-000000000001'),
  (2, 'Test Player Two', 26, 27, 1, 'PF', 2,
   78, 72, 68, 63, 58, 70, 66, 68, 63,
   1, 2, 600, 660,
   0, 3,
   6, 8, 220, 'Test State',
   1, 12, 2023, 'Metros', 'Metros',
   41, 1260, 180, 400, 90, 110,
   40, 120, 50, 130, 150, 45,
   70, 25, 85,
   'a0000000-0000-0000-0000-000000000002'),
  (3, 'Retired Legend', 38, 30, 0, 'C', 0,
   60, 80, 75, 70, 65, 75, 70, 72, 67,
   0, 0, 0, 0,
   1, 15,
   7, 0, 250, 'Legend College',
   1, 1, 2011, 'Stars', 'Stars',
   500, 16000, 3000, 6500, 1500, 1800,
   200, 600, 800, 2200, 1500, 400,
   900, 300, 1200,
   'a0000000-0000-0000-0000-000000000003'),
    -- Retired namesake of the active Mavericks Guard (pid 38), for the Compare Players shared-name test
    (2650, 'Mavericks Guard', 36, 30, 0, 'PG', 900,
     60, 80, 75, 70, 65, 75, 70, 72, 67,
     0, 0, 0, 0,
     1, 15,
     6, 2, 190, 'Mavericks College',
     1, 1, 2011, 'Mavericks', 'Mavericks',
     0, 0, 0, 0, 0, 0,
     0, 0, 0, 0, 0, 0,
     0, 0, 0,
     'a0000000-0000-0000-0000-000000002650'),
  (4, 'Stars Guard', 25, 27, 2, 'PG', 1,
   82, 78, 72, 66, 62, 74, 70, 72, 67,
   1, 3, 1800, 1900,
   0, 4,
   6, 2, 190, 'Stars Academy',
   1, 8, 2022, 'Stars', 'Stars',
   41, 1300, 210, 460, 110, 130,
   65, 160, 35, 110, 200, 55,
   75, 15, 80,
   'a0000000-0000-0000-0000-000000000004'),
  (5, 'Stars Forward', 27, 28, 2, 'SF', 2,
   79, 74, 69, 64, 59, 71, 67, 69, 64,
   1, 2, 1400, 1500,
   0, 6,
   6, 7, 215, 'Stars College',
   2, 3, 2020, 'Stars', 'Stars',
   41, 1260, 190, 420, 95, 115,
   45, 130, 45, 140, 160, 48,
   65, 22, 88,
   'a0000000-0000-0000-0000-000000000005'),
  (6, 'Phoenixes Guard', 26, 28, 14, 'PG', 1,
   81, 76, 71, 65, 61, 73, 69, 71, 66,
   1, 3, 1700, 1800,
   0, 5,
   6, 1, 185, 'Phoenixes Academy',
   1, 10, 2021, 'Phoenixes', 'Phoenixes',
   41, 1260, 225, 490, 113, 135,
   60, 155, 38, 115, 190, 52,
   72, 18, 82,
   'a0000000-0000-0000-0000-000000000006'),
  (7, 'Phoenixes Center', 29, 29, 14, 'C', 2,
   83, 80, 74, 68, 64, 76, 72, 74, 69,
   1, 2, 1300, 1400,
   0, 7,
   6, 11, 240, 'Phoenixes College',
   1, 6, 2019, 'Phoenixes', 'Phoenixes',
   41, 1300, 220, 480, 115, 135,
   20, 60, 60, 160, 100, 40,
   60, 35, 95,
   'a0000000-0000-0000-0000-000000000007');

-- ============================================================
-- Free agent players (pid=10,11,12) for Free Agency E2E tests
-- Formula: draftYear + exp + cyt - cy = 2026 (season ending year)
-- With cy=0, cyt=0: draftYear + exp = 2026
-- ============================================================

INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, td,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp, bird,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (10, 'FA Guard', 26, 28, 1, 'SG', 3,
   80, 75, 70, 65, 60, 72, 68, 70, 65,
   0, 0, 0, 0,
   0, 5, 4,
   6, 3, 195, 'Guard Academy',
   1, 15, 2021, 'Metros', 'Metros',
   41, 1260, 208, 460, 104, 125,
   62, 155, 40, 120, 180, 50,
   80, 20, 90,
   'a0000000-0000-0000-0000-000000000010'),
  (11, 'FA Center', 30, 29, 0, 'C', 0,
   78, 72, 68, 63, 58, 70, 66, 68, 63,
   0, 0, 0, 0,
   0, 8, 0,
   7, 0, 250, 'Center College',
   1, 20, 2018, 'Stars', 'Stars',
   41, 1260, 174, 390, 86, 106,
   38, 115, 50, 130, 150, 45,
   70, 25, 85,
   'a0000000-0000-0000-0000-000000000011'),
  (12, 'FA Forward', 25, 27, 2, 'SF', 3,
   79, 74, 69, 64, 59, 71, 67, 69, 64,
   0, 0, 0, 0,
   0, 3, 2,
   6, 6, 210, 'Forward University',
   2, 5, 2023, 'Stars', 'Stars',
   41, 1260, 196, 432, 98, 119,
   47, 134, 45, 140, 160, 48,
   65, 22, 88,
   'a0000000-0000-0000-0000-000000000012');

-- Long-named player for depth chart mobile abbreviation test
-- "Konstantinos Papadopoulos" is long enough to trigger abbreviation → "K. Papadopoulos"
INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, td,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp, bird,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (200000030, 'Konstantinos Papadopoulos', 27, 28, 1, 'C', 6,
   80, 70, 65, 60, 55, 68, 64, 66, 61,
   1, 2, 400, 440,
   0, 4, 2,
   7, 0, 240, 'Athens Academy',
   2, 10, 2022, 'Metros', 'Metros',
   41, 1200, 170, 380, 80, 100,
   30, 90, 55, 150, 120, 35,
   60, 30, 75,
   'a0000000-0000-0000-0000-000000200030');

-- ============================================================
-- Mutation-submission fixtures (waivers + rookie option)
-- Synthetic high pids (200000031/032) mirror the 200000030 convention so they
-- never collide with real dev-DB players (pids 1-42 are already load-bearing in
-- this seed). The plan referenced pid=31/32 but those are taken (Draft Rookie 2026 holds pid 31
-- / Minutemen Guard holds pid 32), so these high pids are used instead.
-- ============================================================

-- pid=200000031 "Waive Target": Metros (tid=1) active player for the waive/drop
-- submission test (waivers-submission.spec.ts). reset-waiver-player restores
-- ordinal+droptime after a waive moves it to the waiver pool (ordinal='1000').
INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp, droptime,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (200000031, 'Waive Target', 27, 28, 1, 'SF', 20,
   78, 72, 68, 63, 58, 70, 66, 68, 63,
   1, 2, 1, 1,
   0, 4, 0,
   6, 7, 215, 'Waiver College',
   2, 30, 2022, 'Metros', 'Metros',
   41, 1260, 180, 400, 90, 110,
   40, 120, 50, 130, 150, 45,
   70, 25, 85,
   'a0000000-0000-0000-0000-000000200031');

-- pid=200000032 "Rookie Option Target": Metros (tid=1) round-1 rookie with exp=2
-- and salary_yr3=500 (final-year rookie salary, non-zero) / salary_yr4=0 (option
-- year, observable). canRookieOption() round-1 Free Agency path requires exp===2
-- and salary_yr4===0; the option write sets salary_yr4 to the exercised value.
INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2, salary_yr3, salary_yr4,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (200000032, 'Rookie Option Target', 23, 27, 1, 'PG', 21,
   80, 74, 69, 64, 59, 71, 67, 69, 64,
   1, 3, 1, 1, 500, 0,
   0, 2,
   6, 2, 190, 'Rookie College',
   1, 15, 2024, 'Metros', 'Metros',
   41, 1260, 190, 420, 95, 115,
   45, 130, 45, 140, 160, 48,
   65, 22, 88,
   'a0000000-0000-0000-0000-000000200032');

-- pid=200000034 "Rookie Option Rival Target": the other-team target for the rookie
-- option ownership refusal test. Monarchs (tid=8) copy of pid=200000032. The
-- controller refuses a player on another team before it checks eligibility.
-- Deactivated so the Monarchs 12-active depth chart baseline
-- (depth-chart-entry-submission.spec.ts) is unchanged. retired=1 so the Contracts
-- and Training Camp Ratings Diff pages (both filter retired = 0) and their visual
-- regression baselines are unchanged.
INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2, salary_yr3, salary_yr4,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (200000034, 'Rookie Option Rival Target', 23, 27, 8, 'PG', 21,
   80, 74, 69, 64, 59, 71, 67, 69, 64,
   1, 3, 1, 1, 500, 0,
   1, 2,
   6, 2, 190, 'Rookie College',
   1, 15, 2024, 'Monarchs', 'Monarchs',
   41, 1260, 190, 420, 95, 115,
   45, 130, 45, 140, 160, 48,
   65, 22, 88,
   'a0000000-0000-0000-0000-000000200034');
UPDATE ibl_plr SET dc_can_play_in_game = 0 WHERE pid = 200000034;

-- pid=200000033 "Extension Card Target": Metros (tid=1) veteran in his final
-- contract year (cy=2, cyt=2, salary_yr3=0 → next-year salary is 0), so
-- canRenegotiateContract() returns true in a non-Free-Agency phase. Owned by the
-- CI user and touched by NO other spec, so the negotiate happy path (and its
-- flippable trading card) renders deterministically under fullyParallel — unlike
-- pid=30, whose contract row is mutated by contract-extension-submission.spec.ts.
-- Uses a fresh pid (200000033) — 200000030/031/032 are already taken above
-- (200000030 is Konstantinos Papadopoulos, the depth-chart-mobile test player).
-- Deactivated (dc_can_play_in_game=0 below) so it does not disturb the Metros
-- 12-active roster baseline. exp=8 with draftround=1 stays off the rookie-option
-- path (wasRookieOptioned requires exp===4).
-- salary_yr2=600 (not 1650) — kept low so Metros' total cap stays ~5692, giving
-- ≥1200 headroom under HARD_CAP_MAX (7000). Offer 1 (receive pid=4 salary=1800,
-- send pid=2 salary=600; delta=1200) can then be accepted in the trade-review
-- "accept offer via UI" E2E test without hitting the hard-cap error.
INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (200000033, 'Extension Card Target', 30, 30, 1, 'SG', 22,
   85, 80, 75, 70, 65, 78, 74, 76, 71,
   2, 2, 1500, 600,
   0, 8,
   6, 3, 200, 'Veteran College',
   1, 5, 2018, 'Metros', 'Metros',
   41, 1260, 200, 440, 100, 120,
   50, 130, 35, 120, 150, 50,
   70, 15, 80,
   'a0000000-0000-0000-0000-000000200033');
-- Deactivate so the Metros active-roster baseline stays at exactly 12.
UPDATE ibl_plr SET dc_can_play_in_game = 0 WHERE pid = 200000033;

-- Cash consideration record for Free Agency placeholder filtering tests.
-- Cash entries live in ibl_cash_considerations (not ibl_plr) since migration 095.
-- Tests verify that cash rows appear in "Under Contract" and do NOT appear
-- in "Unsigned Free Agents" or "All Other Free Agents".
INSERT INTO ibl_cash_considerations (teamid, type, label, cy, cyt, salary_yr1, salary_yr2)
VALUES (1, 'cash', 'Cash from Trade', 1, 1, 300, 0);

-- Free agent demands
INSERT INTO ibl_demands (name, pid, dem1, dem2, dem3, dem4, dem5, dem6) VALUES
  ('FA Guard',   10, 800, 880, 960, 1040, 0, 0),
  ('FA Center',  11, 500, 550, 600, 0, 0, 0),
  ('FA Forward', 12, 400, 440, 480, 520, 560, 600);

-- Free agency offers (block.php clear_offers test)
-- Three pending offers — Metros bidding on the three FA players.
INSERT INTO ibl_fa_offers (name, pid, team, teamid, offer1, offer2, offer3, offer4, offer5, offer6,
                           modifier, random, perceivedvalue, mle, lle, offer_type) VALUES
  ('FA Guard',   10, 'Metros', 1, 700, 770, 840, 0, 0, 0,  1.0, 0.5, 1000.0, 0, 0, 0),
  ('FA Center',  11, 'Metros', 1, 480, 528, 0,   0, 0, 0,  1.0, 0.5, 600.0,  0, 0, 0),
  ('FA Forward', 12, 'Metros', 1, 380, 418, 460, 0, 0, 0,  1.0, 0.5, 550.0,  0, 0, 0);

-- All-Star Game team rows with default names (allStarRename test)
-- visitor_teamid=50 (ALL_STAR_AWAY_TEAMID), home_teamid=51 (ALL_STAR_HOME_TEAMID)
-- Names 'Team Away' / 'Team Home' make findAllStarGamesWithDefaultNames() return them.
-- Sim 690 row A: visitor_teamid=5, home_teamid=12, game_of_that_day=NULL (COALESCE
-- boundary — game recap stores gotd=0, box score NULL matches via COALESCE(NULL,0)=0).
INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
  game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points,
  home_q1_points, home_q2_points, home_q3_points, home_q4_points) VALUES
  ('2026-02-15', 50, 51, 1, 'Team Away',
   30, 60, 18, 22, 12, 28, 10, 28, 24, 8, 10, 5, 16,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2026-02-15', 50, 51, 1, 'Team Home',
   28, 58, 20, 25, 10, 25, 9, 26, 22, 7, 12, 4, 17,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2026-03-10', 5, 12, NULL, 'Minutemen',
   30, 60, 18, 22, 12, 28, 10, 28, 24, 8, 10, 5, 16,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2026-03-10', 5, 12, NULL, 'Royals',
   28, 58, 20, 25, 10, 25, 9, 26, 22, 7, 12, 4, 17,
   28, 26, 27, 24, 24, 25, 24, 25);

-- Free agent player history (needed for SeasonLeaderboards)
INSERT INTO ibl_plr_snapshots (
  pid, name, season_year, snapshot_phase, source_archive, teamid,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta, stats_3gm, stats_3ga,
  stats_orb, stats_reb, stats_ast, stats_stl, stats_blk, stats_tvr, stats_pf, stats_pts
) VALUES
  (10, 'FA Guard', 2026, 'finals', 'ci-seed', 1,
   41, 1260, 208, 460, 104, 125, 62, 155,
   40, 160, 180, 50, 20, 80, 90, 620),
  (11, 'FA Center', 2026, 'finals', 'ci-seed', 2,
   41, 1260, 174, 390, 86, 106, 38, 115,
   50, 180, 150, 45, 25, 70, 85, 530),
  (12, 'FA Forward', 2026, 'finals', 'ci-seed', 2,
   41, 1260, 196, 432, 98, 119, 47, 134,
   45, 185, 160, 48, 22, 65, 88, 565);

-- Team MLE/LLE flags: Metros have both exceptions available
UPDATE ibl_team_info SET has_mle = 1, has_lle = 1 WHERE teamid = 1;

-- ============================================================
-- Additional players for depth chart starters
-- Metros need PG, SF, C starters (pid=1 is SG, pid=2 is PF)
-- Cougars (tid=3) need players for NextSim opposing starters
-- ============================================================

INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (20, 'Metros PG', 27, 28, 1, 'PG', 3,
   80, 76, 70, 66, 60, 72, 68, 70, 65,
   1, 2, 300, 330,
   0, 4,
   6, 1, 185, 'PG University',
   1, 7, 2022, 'Metros', 'Metros',
   41, 1260, 230, 500, 110, 132,
   66, 162, 30, 100, 200, 55,
   75, 10, 80,
   'a0000000-0000-0000-0000-000000000020'),
  (21, 'Metros SF', 26, 27, 1, 'SF', 4,
   78, 74, 68, 64, 58, 70, 66, 68, 63,
   1, 2, 200, 220,
   0, 3,
   6, 6, 205, 'SF University',
   1, 15, 2023, 'Metros', 'Metros',
   41, 1260, 178, 396, 88, 108,
   40, 120, 35, 120, 140, 45,
   65, 20, 85,
   'a0000000-0000-0000-0000-000000000021'),
  (22, 'Metros Center', 29, 29, 1, 'C', 5,
   82, 78, 72, 68, 64, 76, 72, 74, 69,
   1, 2, 300, 330,
   0, 6,
   7, 0, 245, 'Center University',
   1, 3, 2020, 'Metros', 'Metros',
   41, 1300, 255, 545, 125, 150,
   25, 72, 60, 160, 100, 40,
   60, 35, 95,
   'a0000000-0000-0000-0000-000000000022'),
  (23, 'Cougars Guard', 26, 27, 3, 'PG', 1,
   79, 74, 69, 64, 59, 71, 67, 69, 64,
   1, 2, 1300, 1400,
   0, 4,
   6, 2, 190, 'Cougars Academy',
   1, 11, 2022, 'Cougars', 'Cougars',
   41, 1260, 195, 440, 100, 120,
   55, 140, 35, 110, 185, 50,
   70, 15, 80,
   'a0000000-0000-0000-0000-000000000023'),
  (24, 'Cougars Forward', 28, 28, 3, 'SF', 2,
   81, 76, 71, 66, 62, 73, 69, 71, 66,
   1, 3, 1500, 1600,
   0, 5,
   6, 7, 215, 'Cougars College',
   1, 9, 2021, 'Cougars', 'Cougars',
   41, 1300, 210, 460, 105, 125,
   45, 130, 45, 140, 160, 48,
   65, 22, 88,
   'a0000000-0000-0000-0000-000000000024'),
  -- Metros backup players (pid 25-29). The validator requires 12 active
  -- players and ≥3 assignments per position in Regular Season. Without
  -- these five, Metros has 7 players / 1-per-position and every depth-
  -- chart submission fails validation, which prevents E2E tests from
  -- exercising the success-path Post-Redirect-Get flow.
  (25, 'Metros Backup PG', 24, 27, 1, 'PG', 6,
   75, 70, 65, 60, 55, 67, 63, 65, 60,
   1, 2, 100, 110,
   0, 2,
   6, 2, 185, 'Backup U',
   2, 20, 2024, 'Metros', 'Metros',
   30, 600, 100, 230, 50, 60,
   30, 80, 20, 60, 90, 25,
   40, 10, 60,
   'a0000000-0000-0000-0000-000000000025'),
  (26, 'Metros Backup SF', 25, 27, 1, 'SF', 7,
   74, 69, 64, 59, 54, 66, 62, 64, 59,
   1, 2, 100, 110,
   0, 2,
   6, 6, 210, 'Backup U',
   2, 25, 2024, 'Metros', 'Metros',
   30, 600, 95, 220, 45, 55,
   20, 60, 30, 80, 70, 20,
   40, 15, 65,
   'a0000000-0000-0000-0000-000000000026'),
  (27, 'Metros Utility', 26, 28, 1, 'PF', 8,
   76, 71, 66, 61, 56, 68, 64, 66, 61,
   1, 2, 120, 130,
   0, 3,
   6, 9, 225, 'Utility U',
   2, 30, 2023, 'Metros', 'Metros',
   35, 800, 120, 280, 60, 72,
   15, 45, 40, 110, 80, 25,
   50, 30, 75,
   'a0000000-0000-0000-0000-000000000027'),
  (28, 'Metros Backup SF2', 23, 26, 1, 'SF', 9,
   73, 68, 63, 58, 53, 65, 61, 63, 58,
   1, 1, 80, 88,
   0, 1,
   6, 5, 205, 'Rookie U',
   2, 40, 2025, 'Metros', 'Metros',
   20, 360, 60, 145, 30, 36,
   15, 45, 15, 50, 45, 15,
   25, 10, 45,
   'a0000000-0000-0000-0000-000000000028'),
  (29, 'Metros Backup PF', 27, 28, 1, 'PF', 10,
   77, 72, 67, 62, 57, 69, 65, 67, 62,
   1, 3, 140, 155,
   0, 4,
   6, 8, 230, 'Backup U',
   1, 18, 2022, 'Metros', 'Metros',
   40, 1100, 150, 330, 70, 84,
   30, 90, 50, 140, 95, 30,
   55, 35, 85,
   'a0000000-0000-0000-0000-000000000029');

-- ============================================================
-- Placeholder player for LeagueStarters module
-- LeagueStartersService::getOrLoadPlaceholder() loads pid=4040404
-- as a stand-in for teams with no starter at a given position.
-- Without this row, Player::withPlayerID queries a nonexistent row
-- 24 times per position (for 24 teams without starters), slowing
-- the page under CI's PHP built-in server.
-- ============================================================
INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (4040404, 'No Starter', 0, 0, 0, 'C', 0,
   0, 0, 0, 0, 0, 0, 0, 0, 0,
   0, 0, 0, 0,
   0, 0,
   0, 0, 0, '',
   0, 0, 0, '', '',
   0, 0, 0, 0, 0, 0,
   0, 0, 0, 0, 0, 0,
   0, 0, 0,
   'a0000000-0000-ffff-0000-000004040404');

-- ============================================================
-- Depth chart starters (NextSim needs dc_*Depth=1 and *Depth=1)
-- ============================================================

-- Metros (tid=1): 5 distinct starters + depth so every position has ≥3
-- active assignments. The submit-path E2E tests need a default team that
-- passes Regular-Season validation (12 active, 3 per position) without
-- per-test form manipulation.
UPDATE ibl_plr SET dc_pg_depth = 1, pg_depth = 1 WHERE pid = 20;
UPDATE ibl_plr SET dc_sg_depth = 1, sg_depth = 1 WHERE pid = 1;
UPDATE ibl_plr SET dc_sf_depth = 1, sf_depth = 1 WHERE pid = 21;
UPDATE ibl_plr SET dc_pf_depth = 1, pf_depth = 1 WHERE pid = 2;
UPDATE ibl_plr SET dc_c_depth  = 1, c_depth  = 1 WHERE pid = 22;
-- FA Guard (pid=10) covers SG depth 2
UPDATE ibl_plr SET dc_sg_depth = 2 WHERE pid = 10;
-- Konstantinos Papadopoulos (pid=200000030) covers C depth 2
UPDATE ibl_plr SET dc_c_depth = 2 WHERE pid = 200000030;
-- Backups cover the remaining ≥3 slots: PG, SG, SF, PF, C all hit 3
UPDATE ibl_plr SET dc_pg_depth = 2, dc_sg_depth = 3 WHERE pid = 25;
UPDATE ibl_plr SET dc_sf_depth = 2 WHERE pid = 26;
UPDATE ibl_plr SET dc_pf_depth = 2, dc_pg_depth = 3, dc_c_depth = 3 WHERE pid = 27;
UPDATE ibl_plr SET dc_sf_depth = 3 WHERE pid = 28;
UPDATE ibl_plr SET dc_pf_depth = 3 WHERE pid = 29;
-- Extension Vet (pid=30) is the 13th Metros player; deactivate so baseline
-- is exactly 12 active — matching the Regular-Season validator requirement.
UPDATE ibl_plr SET dc_can_play_in_game = 0 WHERE pid = 30;

-- Stars (tid=2): pid=4 covers PG/SG/PF, pid=5 covers SF/C
UPDATE ibl_plr SET dc_pg_depth = 1, pg_depth = 1, dc_sg_depth = 1, sg_depth = 1, dc_pf_depth = 1, pf_depth = 1 WHERE pid = 4;
UPDATE ibl_plr SET dc_sf_depth = 1, sf_depth = 1, dc_c_depth = 1, c_depth = 1 WHERE pid = 5;

-- Cougars (tid=3): pid=23 covers PG/SG/PF, pid=24 covers SF/C
UPDATE ibl_plr SET dc_pg_depth = 1, pg_depth = 1, dc_sg_depth = 1, sg_depth = 1, dc_pf_depth = 1, pf_depth = 1 WHERE pid = 23;
UPDATE ibl_plr SET dc_sf_depth = 1, sf_depth = 1, dc_c_depth = 1, c_depth = 1 WHERE pid = 24;

-- Phoenixes (tid=14): pid=6 covers PG/SG/SF, pid=7 covers PF/C
UPDATE ibl_plr SET dc_pg_depth = 1, pg_depth = 1, dc_sg_depth = 1, sg_depth = 1, dc_sf_depth = 1, sf_depth = 1 WHERE pid = 6;
UPDATE ibl_plr SET dc_pf_depth = 1, pf_depth = 1, dc_c_depth = 1, c_depth = 1 WHERE pid = 7;
-- Mark these charts as written by each player's current team, the way a GM
-- submit does, so Next Sim and the engine bundle read them as fresh.
UPDATE ibl_plr SET dc_teamid = teamid WHERE pid IN (1, 2, 4, 5, 6, 7, 10, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 200000030);

-- ============================================================
-- Saved depth chart configs (for depth-chart-changes test)
-- Need at least 1 saved config so #saved-dc-select has >= 2 options
-- ============================================================

INSERT INTO ibl_saved_depth_charts (id, teamid, username, name, phase, season_year, sim_start_date, sim_number_start, is_active) VALUES
  (1, 1, 'A-Jay', 'Offensive Config', 'Free Agency', 2026, '2026-03-01', 689, 0),
  (2, 1, 'A-Jay', 'Defensive Config', 'Free Agency', 2026, '2026-03-01', 689, 0);

INSERT INTO ibl_saved_depth_chart_players (depth_chart_id, pid, player_name, ordinal, dc_pg_depth, dc_sg_depth, dc_sf_depth, dc_pf_depth, dc_c_depth, dc_can_play_in_game, dc_minutes, dc_of, dc_df, dc_oi, dc_di, dc_bh) VALUES
  (1, 1, 'Test Player', 1, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0),
  (1, 2, 'Test Player Two', 2, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0),
  (2, 1, 'Test Player', 1, 0, 1, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0),
  (2, 2, 'Test Player Two', 2, 0, 0, 0, 1, 0, 1, 0, 0, 1, 0, 0, 0);

-- ============================================================
-- Box scores (must be after players for FK constraint)
-- ============================================================

-- ibl_box_scores needs rows for Season date queries and career averages view.
-- Generated columns (game_type, season_year, calc_*) are computed automatically.
-- game_type=1 (regular season) when month is not 6 (playoffs), 10, or 0.
INSERT INTO ibl_box_scores (
  `game_date`, pid, name, pos, visitor_teamid, home_teamid, teamid,
  game_min, game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  `uuid`
) VALUES
  ('2026-03-07', 1, 'Test Player', 'SG', 2, 1, 1,
   32, 5, 10, 3, 4, 2, 5,
   2, 4, 5, 1, 2, 1, 3,
   '00000000-0000-0000-0000-000000000001'),
  ('2026-03-07', 2, 'Test Player Two', 'PF', 2, 1, 1,
   28, 4, 9, 2, 3, 1, 3,
   3, 5, 3, 2, 1, 2, 2,
   '00000000-0000-0000-0000-000000000002');

-- On this day: precomputed past-season moments for the homepage card.
-- CI sim 689 ends 2026-03-07, so the window centers on 03-07 and season 2026 is excluded.
-- Facts match the #3351 box-score rows (52-point game, 20/12/11 triple-double).
INSERT INTO ibl_on_this_day_moments (
  moment_key, kind, game_date, month_day, season_year,
  pid, player_name, teamid, team_name, opponent_teamid, opponent_name,
  facts_json, stat_label, game_of_that_day
) VALUES
  ('fifty_point:2024-03-07:1', 'fifty_point', '2024-03-07', '03-07', 2024,
   1, 'Test Player', 1, 'Metros', 2, 'Stars',
   '{"points":52,"rebounds":6,"assists":4,"steals":1,"blocks":0}', NULL, 1),
  ('triple_double:2021-03-07:2', 'triple_double', '2021-03-07', '03-07', 2021,
   2, 'Test Player Two', 1, 'Metros', 2, 'Stars',
   '{"points":20,"rebounds":12,"assists":11,"steals":1,"blocks":1}', NULL, 1);

-- Boxscore coverage: player-level rows for 2026-02-20 game 1 (Metros@Stars)
-- 4 Metros (visitor, tid=1) + 3 Stars (home, tid=2) = 7 rows
-- calc_points, calc_rebounds, calc_fg_made are generated columns
INSERT INTO ibl_box_scores (
  `game_date`, pid, name, pos, visitor_teamid, home_teamid, teamid,
  game_of_that_day, game_min, game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  `uuid`
) VALUES
  ('2026-02-20', 1, 'Test Player', 'SG', 1, 2, 1,
   1, 34, 6, 12, 4, 5, 3, 7,
   2, 5, 6, 2, 3, 1, 3,
   'b0000000-0000-0000-0000-000000000101'),
  ('2026-02-20', 2, 'Test Player Two', 'PF', 1, 2, 1,
   1, 30, 5, 11, 3, 4, 2, 5,
   3, 6, 4, 1, 2, 2, 4,
   'b0000000-0000-0000-0000-000000000102'),
  ('2026-02-20', 20, 'Metros PG', 'PG', 1, 2, 1,
   1, 36, 7, 14, 5, 6, 4, 9,
   1, 4, 8, 3, 4, 0, 2,
   'b0000000-0000-0000-0000-000000000103'),
  ('2026-02-20', 21, 'Metros SF', 'SF', 1, 2, 1,
   1, 28, 4, 10, 2, 3, 1, 4,
   3, 4, 3, 1, 2, 1, 3,
   'b0000000-0000-0000-0000-000000000104'),
  ('2026-02-20', 22, 'Metros Center', 'C', 1, 2, 1,
   1, 25, 4, 9, 3, 4, 0, 2,
   4, 5, 2, 1, 1, 1, 3,
   'b0000000-0000-0000-0000-000000000108'),
  ('2026-02-20', 25, 'Metros Backup PG', 'PG', 1, 2, 1,
   1, 18, 2, 6, 1, 2, 0, 3,
   0, 2, 4, 0, 1, 0, 1,
   'b0000000-0000-0000-0000-000000000109'),
  ('2026-02-20', 26, 'Metros Backup SF', 'SF', 1, 2, 1,
   1, 15, 2, 5, 1, 2, 1, 1,
   1, 3, 1, 0, 0, 2, 2,
   'b0000000-0000-0000-0000-000000000110'),
  ('2026-02-20', 27, 'Metros Utility', 'PF', 1, 2, 1,
   1, 12, 1, 4, 0, 1, 0, 1,
   2, 2, 0, 1, 0, 1, 1,
   'b0000000-0000-0000-0000-000000000111'),
  ('2026-02-20', 4, 'Stars Guard', 'PG', 1, 2, 2,
   1, 35, 6, 13, 4, 5, 3, 8,
   2, 5, 7, 2, 3, 0, 3,
   'b0000000-0000-0000-0000-000000000105'),
  ('2026-02-20', 5, 'Stars Forward', 'SF', 1, 2, 2,
   1, 32, 5, 11, 3, 4, 2, 6,
   4, 6, 5, 1, 2, 2, 4,
   'b0000000-0000-0000-0000-000000000106'),
  ('2026-02-20', 12, 'FA Forward', 'SF', 1, 2, 2,
   1, 26, 3, 8, 2, 3, 1, 4,
   2, 3, 3, 2, 1, 1, 2,
   'b0000000-0000-0000-0000-000000000107');

-- ============================================================
-- Player history (SeasonLeaderboards needs current-year stats)
-- ============================================================

INSERT INTO ibl_plr_snapshots (
  pid, name, season_year, snapshot_phase, source_archive, teamid,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta, stats_3gm, stats_3ga,
  stats_orb, stats_reb, stats_ast, stats_stl, stats_blk, stats_tvr, stats_pf, stats_pts
) VALUES
  (1, 'Test Player', 2026, 'finals', 'ci-seed', 1,
   41, 1260, 200, 450, 100, 120, 60, 150,
   40, 160, 180, 50, 20, 80, 90, 620),
  (2, 'Test Player Two', 2026, 'finals', 'ci-seed', 1,
   41, 1260, 180, 400, 90, 110, 40, 120,
   50, 180, 150, 45, 25, 70, 85, 530),
  (3, 'Retired Legend', 2025, 'finals', 'ci-seed', 2,
   41, 1300, 250, 500, 150, 180, 30, 100,
   80, 220, 100, 40, 50, 60, 100, 710),
  (4, 'Stars Guard', 2026, 'finals', 'ci-seed', 2,
   41, 1300, 210, 460, 110, 130, 65, 160,
   35, 145, 200, 55, 15, 75, 80, 660),
  (5, 'Stars Forward', 2026, 'finals', 'ci-seed', 2,
   41, 1260, 190, 420, 95, 115, 45, 130,
   45, 185, 160, 48, 22, 65, 88, 565),
  (6, 'Phoenixes Guard', 2026, 'finals', 'ci-seed', 14,
   41, 1260, 225, 490, 113, 135, 60, 155,
   38, 153, 190, 52, 18, 72, 82, 615),
  (7, 'Phoenixes Center', 2026, 'finals', 'ci-seed', 14,
   41, 1300, 220, 480, 115, 135, 20, 60,
   60, 220, 100, 40, 35, 60, 95, 610),
  -- RecordHolders: full-season row (games >= 50 threshold for season averages)
  (3, 'Retired Legend', 2024, 'finals', 'ci-seed', 2,
   55, 1800, 320, 650, 200, 240, 40, 130,
   100, 280, 130, 50, 60, 70, 120, 920),
  -- PlayerMovement: pid=4 played for Metros (tid=1) in 2025, now on Stars (tid=2)
  (4, 'Stars Guard', 2025, 'finals', 'ci-seed', 1,
   41, 1280, 200, 440, 100, 120, 60, 150,
   30, 140, 190, 50, 12, 70, 78, 620);

-- ============================================================
-- Draft picks (DraftHistory page)
-- ============================================================

INSERT INTO ibl_draft_picks (ownerofpick, owner_teamid, teampick, teampick_teamid, year, round) VALUES
  ('Metros',    1,  'Metros',    1,  2026, 1),
  ('Stars',     2,  'Stars',     2,  2026, 1),
  ('Phoenixes', 14, 'Phoenixes', 14, 2026, 1);

-- Franchise Record Book data (tables created by migration 037c_create_rcb_tables.sql)

-- League single-season records (scope=league, team_id=0)
INSERT INTO ibl_rcb_alltime_records (scope, teamid, record_type, stat_category, ranking, player_name, pid, stat_value, stat_raw, team_of_record, season_year) VALUES
  ('league', 0, 'single_season', 'ppg', 1, 'Test Player',     1, 15.5000, 155, 1, 2026),
  ('league', 0, 'single_season', 'ppg', 2, 'Test Player Two', 2, 13.9474, 139, 1, 2026),
  ('league', 0, 'single_season', 'rpg', 1, 'Test Player Two', 2, 4.7368,  47,  1, 2026),
  ('league', 0, 'single_season', 'rpg', 2, 'Test Player',     1, 4.0000,  40,  1, 2026),
  ('league', 0, 'single_season', 'apg', 1, 'Test Player',     1, 4.5000,  45,  1, 2026),
  ('league', 0, 'single_season', 'apg', 2, 'Test Player Two', 2, 3.9474,  39,  1, 2026);

-- Team single-season records for team_id=1 (Metros)
INSERT INTO ibl_rcb_alltime_records (scope, teamid, record_type, stat_category, ranking, player_name, pid, stat_value, stat_raw, team_of_record, season_year) VALUES
  ('team', 1, 'single_season', 'ppg', 1, 'Test Player',     1, 15.5000, 155, 1, 2026),
  ('team', 1, 'single_season', 'ppg', 2, 'Test Player Two', 2, 13.9474, 139, 1, 2026),
  ('team', 1, 'single_season', 'rpg', 1, 'Test Player Two', 2, 4.7368,  47,  1, 2026),
  ('team', 1, 'single_season', 'rpg', 2, 'Test Player',     1, 4.0000,  40,  1, 2026),
  ('team', 1, 'single_season', 'apg', 1, 'Test Player',     1, 4.5000,  45,  1, 2026),
  ('team', 1, 'single_season', 'apg', 2, 'Test Player Two', 2, 3.9474,  39,  1, 2026);

-- ============================================================
-- award History (ibl_awards — searched by AwardHistory module)
-- award names must contain 'MVP' for test search. pid is set by the
-- award UPDATE further down; non-player names keep a NULL pid.
-- ============================================================

INSERT INTO ibl_awards (year, award, name) VALUES
  (2026, 'Regular Season MVP',           'Test Player'),
  (2026, 'Defensive Player of the Year', 'Test Player Two'),
  (2025, 'Regular Season MVP',           'Test Player'),
  (2025, 'Rookie of the Year',           'Test Player Two'),
  (2026, 'Most Improved Player',         'Test Player');

-- ============================================================
-- Transaction History (nuke_stories — filtered by catid)
-- Category IDs: 1=Waiver Pool, 2=Trades, 3=Extensions,
--               8=Free Agency, 10=Rookie Extension, 14=Position Changes
-- ============================================================

INSERT INTO nuke_stories (catid, aid, title, time, hometext, bodytext, topic) VALUES
  (1,  'admin', 'Metros waive Test Bench Player',                       '2026-03-01 12:00:00', 'Waiver transaction details', '', 1),
  (2,  'admin', 'Metros trade Test Player Two to Stars for draft pick', '2026-02-15 10:00:00', 'Trade details',              '', 1),
  (2,  'admin', 'Stars trade Draft Pick to Cougars for Cash',           '2026-02-10 09:00:00', 'Trade details',              '', 1),
  (3,  'admin', 'Test Player extends with Metros for 3 years',         '2026-01-20 14:00:00', 'Extension details',          '', 1),
  (8,  'admin', 'Metros sign Free Agent Guard',                        '2025-12-01 08:00:00', 'Free agency signing',        '', 1),
  (14, 'admin', 'Test Player Two changes position from SF to PF',      '2026-03-02 11:00:00', 'Position change details',    '', 1);

-- ============================================================
-- Olympics seed data (minimal for E2E smoke tests)
-- ============================================================

INSERT INTO ibl_olympics_team_info (teamid, team_city, team_name, color1, color2, uuid) VALUES
  (1, 'USA',    'Eagles',  '002868', 'BF0A30', 'd0000000-0000-0000-0000-000000000001'),
  (2, 'Canada', 'Maple',   'FF0000', 'FFFFFF', 'd0000000-0000-0000-0000-000000000002'),
  (3, 'Spain',  'Bulls',   'AA151B', 'F1BF00', 'd0000000-0000-0000-0000-000000000003'),
  (4, 'France', 'Coqs',    '002395', 'ED2939', 'd0000000-0000-0000-0000-000000000004');

INSERT INTO ibl_olympics_standings (teamid, team_name, pct, league_record, wins, losses, conference, division, conf_gb, div_gb) VALUES
  (1, 'Eagles', 0.750, '3-1', 3, 1, 'Group A', '', 0.0, 0.0),
  (2, 'Maple',  0.500, '2-2', 2, 2, 'Group A', '', 1.0, 1.0),
  (3, 'Bulls',  0.500, '2-2', 2, 2, 'Group B', '', 0.0, 0.0),
  (4, 'Coqs',   0.250, '1-3', 1, 3, 'Group B', '', 1.0, 1.0);

INSERT INTO ibl_olympics_power (teamid, last_win, last_loss, streak) VALUES
  (1, 3, 1, 1),
  (2, 2, 2, 1),
  (3, 2, 2, 1),
  (4, 1, 3, 1);

INSERT INTO ibl_olympics_schedule (id, game_date, season_year, visitor_teamid, visitor_score, home_teamid, home_score, box_id, uuid) VALUES
  (1, '2026-07-01', 2026, 1, 95, 2, 88, 1, 'e0000000-0000-0000-0000-000000000001'),
  (2, '2026-07-01', 2026, 3, 82, 4, 79, 2, 'e0000000-0000-0000-0000-000000000002');

INSERT INTO ibl_olympics_league_config (season_ending_year, team_slot, team_name, conference, division, team_count) VALUES
  (2026, 1, 'Eagles', 'Group A', '', 4),
  (2026, 2, 'Maple',  'Group A', '', 4),
  (2026, 3, 'Bulls',  'Group B', '', 4),
  (2026, 4, 'Coqs',   'Group B', '', 4);

INSERT INTO ibl_olympics_plr (pid, name, teamid, pos) VALUES
  (1, 'Test Player', 1, 'SG');

-- A press imports Olympics.sch and keeps only games between real teams.
UPDATE ibl_olympics_team_info SET is_real_team = 1 WHERE teamid BETWEEN 1 AND 4;

-- ============================================================
-- Trade offers (for Trading review E2E tests)
-- Test user is on Metros (tid=1). Offers must involve Metros.
-- ============================================================

INSERT INTO ibl_trade_offers (id) VALUES (1), (2), (3), (4), (5), (6);

INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES
  -- Offer 1: Stars Guard (pid=4) from Stars to Metros, player (pid=2) from Metros to Stars
  (1, 4, '1', 'Stars', 'Metros', 'Metros'),
  (1, 2, '1', 'Metros', 'Stars', 'Metros'),
  -- Offer 2: Phoenixes Guard (pid=6) from Phoenixes to Metros, draft pick from Metros to Phoenixes
  (2, 6, '1', 'Phoenixes', 'Metros', 'Metros'),
  (2, 1, '0', 'Metros', 'Phoenixes', 'Metros'),
  -- Offers 3-6: extra offers so review card tests survive parallel consumption by submission tests
  -- Offer 3: Cougars Guard (pid=23) from Cougars to Metros
  (3, 23, '1', 'Cougars', 'Metros', 'Metros'),
  (3, 21, '1', 'Metros', 'Cougars', 'Metros'),
  -- Offer 4: Stars Forward (pid=5) from Stars to Metros
  (4, 5, '1', 'Stars', 'Metros', 'Metros'),
  (4, 20, '1', 'Metros', 'Stars', 'Metros'),
  -- Offer 5: Phoenixes Center (pid=7) from Phoenixes to Metros
  (5, 7, '1', 'Phoenixes', 'Metros', 'Metros'),
  (5, 22, '1', 'Metros', 'Phoenixes', 'Metros'),
  -- Offer 6: Cougars Forward (pid=24) from Cougars to Metros
  (6, 24, '1', 'Cougars', 'Metros', 'Metros'),
  (6, 27, '1', 'Metros', 'Cougars', 'Metros');

-- Offers 7-8 reserved for api-v1-rest.spec.ts (REST trade accept/decline happy paths).
-- approval='test' bypasses the Discord-ID gate in TradeAcceptController / TradeDeclineController.
-- Deliberately use non-Metros teams (Spurs/Flames and Minutemen/Royals) so these offers
-- do NOT appear on the Metros Trade Review page. This ensures clearTradeOffers() (which
-- spares ids 7-8) leaves 0 visible cards for the Metros test user in the empty-state test.
INSERT INTO ibl_trade_offers (id) VALUES (7), (8);
INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES
  (7, 43, '1', 'Spurs',      'Flames',    'test'),
  (7, 44, '1', 'Flames',     'Spurs',     'test'),
  (8, 32, '1', 'Minutemen',  'Royals',    'test'),
  (8, 33, '1', 'Royals',     'Minutemen', 'test');

-- One stored note for the Metros, so the review page shows a note card on every run.
-- Its offer id matches no real offer, and no spec dismisses it.
INSERT INTO `ibl_trade_notes` (`tradeofferid`, `teamid`, `note`, `items`)
SELECT 900001, `teamid`, 'This trade is no longer valid:\nThe Stars put Sample Player on waivers.', '[{"type":"player","description":"The Stars send Sample Player to the Metros.","notes":null,"from":"Stars","to":"Metros"}]'
FROM `ibl_team_info` WHERE `team_name` = 'Metros';

-- ============================================================
-- Stories for search pagination (need >10 results for "the")
-- ============================================================

INSERT INTO nuke_stories (catid, aid, title, time, hometext, bodytext, topic) VALUES
  (1, 'admin', 'The Cougars waive backup center',          '2026-02-20 10:00:00', 'The team needed the roster spot', '', 1),
  (1, 'admin', 'The Diesels claim forward off waivers',    '2026-02-19 10:00:00', 'The pickup bolsters the bench',   '', 1),
  (2, 'admin', 'The Minutemen complete trade with Tropics', '2026-02-18 10:00:00', 'The deal sends three players',    '', 1),
  (2, 'admin', 'The Monarchs acquire the number one pick', '2026-02-17 10:00:00', 'The draft pick was the centerpiece', '', 1),
  (3, 'admin', 'The Flames extend their star player',      '2026-02-16 10:00:00', 'The extension is for three years', '', 1),
  (8, 'admin', 'The Spurs sign free agent guard',          '2026-02-15 10:00:00', 'The signing fills the starting role', '', 1),
  (1, 'admin', 'The Pioneers waive the veteran forward',   '2026-02-14 10:00:00', 'The move clears cap space',       '', 1),
  (2, 'admin', 'The Royals trade for the young center',    '2026-02-13 10:00:00', 'The rebuild continues',           '', 1),
  (3, 'admin', 'The Apollos extend the franchise player',  '2026-02-12 10:00:00', 'The max deal locks them in',      '', 1),
  (8, 'admin', 'The Blues sign the top free agent',        '2026-02-11 10:00:00', 'The biggest signing of the period', '', 1),
  (1, 'admin', 'The Blizzard waive the backup guard',      '2026-02-10 10:00:00', 'The roster move was expected',     '', 1),
  (2, 'admin', 'The Huskies pull off the trade deadline deal', '2026-02-09 10:00:00', 'The swingman fits the system',   '', 1),
  (1, 'admin', 'The Bucks waive the reserve center',      '2026-02-08 10:00:00', 'The move opens the roster spot',  '', 1),
  (8, 'admin', 'The Nuggets sign the veteran shooter',    '2026-02-07 10:00:00', 'The addition fills the gap',      '', 1),
  (2, 'admin', 'The Pilots trade the young prospect',     '2026-02-06 10:00:00', 'The rebuild enters the next phase', '', 1),
  (3, 'admin', 'The Mavericks extend the all-star guard', '2026-02-05 10:00:00', 'The deal is the largest in IBL history', '', 1);

-- ============================================================
-- Saved depth chart configs (for depth-chart-changes.spec.ts)
-- ============================================================

INSERT INTO ibl_saved_depth_charts (id, teamid, username, name, phase, season_year, sim_start_date, sim_number_start, is_active) VALUES
  (1, 1, 'A-Jay', 'Offensive Config', 'Free Agency', 2026, '2026-03-01', 689, 0),
  (2, 1, 'A-Jay', 'Defensive Config', 'Free Agency', 2026, '2026-03-01', 689, 0)
ON DUPLICATE KEY UPDATE name = VALUES(name);

INSERT INTO ibl_saved_depth_chart_players (depth_chart_id, pid, player_name, ordinal, dc_pg_depth, dc_sg_depth, dc_sf_depth, dc_pf_depth, dc_c_depth, dc_can_play_in_game, dc_minutes, dc_of, dc_df, dc_oi, dc_di, dc_bh) VALUES
  (1, 1, 'Test Player One', 1, 1, 0, 0, 0, 0, 1, 30, 5, 5, 3, 3, 5),
  (1, 2, 'Test Player Two', 2, 0, 1, 0, 0, 0, 1, 28, 4, 6, 2, 4, 3),
  (2, 1, 'Test Player One', 1, 0, 0, 0, 1, 0, 1, 32, 3, 7, 2, 5, 4),
  (2, 2, 'Test Player Two', 2, 1, 0, 0, 0, 0, 1, 26, 6, 4, 4, 2, 6)
ON DUPLICATE KEY UPDATE player_name = VALUES(player_name);

-- ============================================================
-- Schedule games for NextSim (Metros games in sim 689 window)
-- ============================================================

INSERT INTO ibl_schedule (season_year, game_date, visitor_teamid, home_teamid, visitor_score, home_score, box_id, uuid) VALUES
  (2026, '2026-03-08', 1, 2,  0, 0, 0, 'c0000000-0000-0000-0000-000000000001'),
  (2026, '2026-03-10', 3, 1,  0, 0, 0, 'c0000000-0000-0000-0000-000000000002'),
  (2026, '2026-03-12', 1, 14, 0, 0, 0, 'c0000000-0000-0000-0000-000000000003');

-- ============================================================
-- Center block: League Leaders (block-Leaders.php) on the homepage.
-- index.php calls blocks("Center") when HOME_FILE is defined; the dispatcher
-- (LegacyFunctions::blocks) includes blocks/<blockfile> for an active center
-- row with an empty bkey. block-Leaders.php renders `.leaders-tabbed__leader-team`
-- links, making the 375px target-size a11y sweep non-vacuous for that selector
-- (0 occurrences on the CI seed before this row). content is NOT NULL with no
-- default, so it must be set explicitly ('' — the block include populates it).
-- view=0 → public. Players 1,2,4,5,6,7 have stats_gm>0, so the leaders query
-- returns rows. NOTE: this changes the full-page 'index' and 'error-invalid-module'
-- VR baselines (the 'article' anchor is settle-only, not a crop).
-- ============================================================
INSERT INTO nuke_blocks (bkey, title, content, bposition, weight, active, blockfile, view) VALUES
  ('', 'League Leaders', '', 'c', 1, 1, 'block-Leaders.php', 0);

-- ============================================================
-- Topics (nuke_topics) for Topics module E2E tests
-- PK is `id`, topicid is an auto-increment index
-- ============================================================

INSERT INTO nuke_topics (topicid, topicname, topicimage, topictext, counter, id) VALUES
  (1, 'IBL',      'IBL.gif',      'IBL News',      10, 1),
  (2, 'Trades',   'trades.gif',   'Trade News',     5, 2),
  (3, 'Draft',    'draft.gif',    'Draft Coverage',  3, 3);

-- Stories linked to topics (for topic card article lists)
INSERT INTO nuke_stories (catid, aid, title, time, hometext, bodytext, topic) VALUES
  (0, 'admin', 'Metros win season opener',             '2026-03-05 10:00:00', 'Great start to the season', '', 1),
  (0, 'admin', 'Stars acquire top free agent',          '2026-03-04 10:00:00', 'Big move for the Stars',    '', 1),
  (0, 'admin', 'Blockbuster trade shakes up the league', '2026-03-03 10:00:00', 'Three-team deal completed',  '', 2);

-- One story with a non-zero catid (15 = 'General', defined below) so the Topics
-- page renders a `.topic-card__cat` category chip. Without a catid>0 story whose
-- category has a non-empty title, TopicsView suppresses the chip (catId>0 &&
-- catTitle!=='' — TopicsView.php:367). This makes the 375px target-size a11y
-- sweep non-vacuous for `.topic-card__cat`. ihome=1 keeps it off the homepage
-- news feed (NewsRepository WHERE ihome='0' OR catid='0'), isolating the index
-- VR baseline change to the League Leaders block added below.
INSERT INTO nuke_stories (catid, aid, title, time, hometext, bodytext, topic, ihome) VALUES
  (15, 'admin', 'League roundup: category feature', '2026-03-06 10:00:00', 'Category-chip render fixture', '', 1, 1);

-- Categories for search filter dropdown
INSERT INTO nuke_stories_cat (catid, title) VALUES
  (15, 'General')
ON DUPLICATE KEY UPDATE title = VALUES(title);

-- ============================================================
-- Draft class prospects (for Draft E2E tests)
-- 4 undrafted + 2 already drafted
-- ============================================================

INSERT INTO ibl_draft_class (name, pos, age, team, fga, fgp, fta, ftp, r_3ga, r_3gp, orb, drb, ast, stl, tvr, blk, oo, r_drive_off, po, r_trans_off, od, dd, pd, td, talent, skill, intangibles, drafted, stamina) VALUES
  ('Prospect Guard',    'PG', 19, 'Duke',       60, 55, 50, 70, 40, 45, 30, 40, 65, 50, 45, 20, 60, 55, 40, 50, 55, 50, 40, 45, 70, 65, 60, 0, 75),
  ('Prospect Wing',     'SF', 20, 'Kentucky',   55, 50, 45, 65, 35, 40, 40, 50, 50, 45, 40, 30, 55, 50, 50, 45, 50, 55, 45, 50, 65, 60, 55, 0, 70),
  ('Prospect Big',      'C',  21, 'Gonzaga',    50, 55, 55, 60, 20, 30, 55, 60, 35, 30, 35, 55, 45, 40, 60, 35, 45, 40, 60, 40, 60, 55, 65, 0, 80),
  ('Prospect Shooter',  'SG', 19, 'Villanova',  65, 60, 40, 75, 60, 55, 25, 35, 45, 40, 50, 15, 65, 45, 35, 50, 50, 45, 35, 45, 55, 50, 50, 0, 68),
  ('Already Drafted PG','PG', 20, 'UCLA',       58, 52, 48, 68, 38, 42, 32, 42, 60, 48, 42, 18, 58, 52, 38, 48, 52, 48, 38, 42, 68, 62, 58, 1, 72),
  ('Already Drafted PF','PF', 21, 'Michigan',   52, 48, 50, 62, 25, 35, 48, 55, 40, 35, 38, 40, 50, 45, 55, 40, 48, 45, 55, 42, 62, 58, 60, 1, 76);

-- Update drafted prospects with team names
UPDATE ibl_draft_class SET team = 'Stars' WHERE name = 'Already Drafted PG';
UPDATE ibl_draft_class SET team = 'Cougars' WHERE name = 'Already Drafted PF';

-- ============================================================
-- Draft picks for round 1 (Metros pick 1 = on the clock)
-- Only need a few picks; pick 1 has empty player (on the clock)
-- ============================================================

INSERT INTO ibl_draft (year, team, teamid, player, round, pick, uuid) VALUES
  (2026, 'Metros',    1,  '', 1, 1, 'draft-uuid-r1p01'),
  (2026, 'Stars',     2,  '', 1, 2, 'draft-uuid-r1p02'),
  (2026, 'Cougars',   3,  '', 1, 3, 'draft-uuid-r1p03'),
  (2026, 'Diesels',   4,  '', 1, 4, 'draft-uuid-r1p04');

-- ============================================================
-- GM owner names (for EOY Voting GM of Year ballot)
-- ============================================================

UPDATE ibl_team_info SET owner_name = 'GM TestUser' WHERE teamid = 1;
UPDATE ibl_team_info SET owner_name = 'GM Stars'    WHERE teamid = 2;
UPDATE ibl_team_info SET owner_name = 'GM Cougars'  WHERE teamid = 3;
UPDATE ibl_team_info SET owner_name = 'GM Diesels'  WHERE teamid = 4;
UPDATE ibl_team_info SET owner_name = 'GM Minutemen' WHERE teamid = 5;
UPDATE ibl_team_info SET owner_name = 'GM Rage'     WHERE teamid = 6;
UPDATE ibl_team_info SET owner_name = 'GM Tropics'  WHERE teamid = 7;
UPDATE ibl_team_info SET owner_name = 'GM Monarchs' WHERE teamid = 8;
UPDATE ibl_team_info SET owner_name = 'GM Flames'   WHERE teamid = 9;
UPDATE ibl_team_info SET owner_name = 'GM Spurs'    WHERE teamid = 10;
UPDATE ibl_team_info SET owner_name = 'GM Pioneers' WHERE teamid = 11;
UPDATE ibl_team_info SET owner_name = 'GM Royals'   WHERE teamid = 12;
UPDATE ibl_team_info SET owner_name = 'GM Apollos'  WHERE teamid = 13;
UPDATE ibl_team_info SET owner_name = 'GM Phoenixes' WHERE teamid = 14;
UPDATE ibl_team_info SET owner_name = 'GM Blues'    WHERE teamid = 15;
UPDATE ibl_team_info SET owner_name = 'GM Blizzard' WHERE teamid = 16;
UPDATE ibl_team_info SET owner_name = 'GM Huskies'  WHERE teamid = 17;
UPDATE ibl_team_info SET owner_name = 'GM Bucks'    WHERE teamid = 18;
UPDATE ibl_team_info SET owner_name = 'GM Nuggets'  WHERE teamid = 19;
UPDATE ibl_team_info SET owner_name = 'GM Pilots'   WHERE teamid = 20;
UPDATE ibl_team_info SET owner_name = 'GM Mavericks' WHERE teamid = 21;
UPDATE ibl_team_info SET owner_name = 'GM Cavaliers' WHERE teamid = 22;
UPDATE ibl_team_info SET owner_name = 'GM Supersonics' WHERE teamid = 23;
UPDATE ibl_team_info SET owner_name = 'GM Nets'     WHERE teamid = 24;
UPDATE ibl_team_info SET owner_name = 'GM Generals' WHERE teamid = 25;
UPDATE ibl_team_info SET owner_name = 'GM Pacers'   WHERE teamid = 26;
UPDATE ibl_team_info SET owner_name = 'GM Jazz'     WHERE teamid = 27;
UPDATE ibl_team_info SET owner_name = 'GM Thunder'  WHERE teamid = 28;

-- ============================================================
-- Additional players for voting candidate coverage
-- NOTE: ASG ballot conference split uses League::WESTERN_CONFERENCE_TEAMIDS
-- constant (ids 6,13-21,23,24,26,28), NOT ibl_standings.conference.
-- pid 6,7 (Phoenixes/teamid=14) → WCF/WCB (teamid 14 is in WESTERN constant)
-- pid 43,44,32,33 (Spurs/Flames/Minutemen/Royals) → ECF/ECB (teamids 10,9,5,12
--   are in EASTERN constant despite ibl_standings.conference saying Western)
-- WCF needs: pid 7 (C/t14) = 1 → need 3 more on WESTERN teamids
-- WCB needs: pid 6 (PG/t14) = 1 → need 3 more on WESTERN teamids
-- ============================================================

INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  -- Spurs PG (Western/Midwest backcourt)
  (43, 'Spurs Guard', 25, 27, 10, 'PG', 1,
   80, 75, 70, 65, 60, 72, 68, 70, 65,
   1, 2, 500, 550,
   0, 3,
   6, 2, 190, 'Spurs Academy',
   1, 14, 2023, 'Spurs', 'Spurs',
   41, 1260, 218, 475, 106, 128,
   65, 160, 40, 120, 180, 50,
   80, 20, 90,
   'a0000000-0000-0000-0000-000000000043'),
  -- Flames SF (Western/Pacific frontcourt)
  (44, 'Flames Forward', 27, 28, 9, 'SF', 1,
   78, 74, 68, 64, 58, 70, 66, 68, 63,
   1, 2, 600, 660,
   0, 5,
   6, 7, 215, 'Flames College',
   1, 9, 2021, 'Flames', 'Flames',
   41, 1260, 186, 414, 93, 112,
   43, 126, 45, 140, 160, 48,
   65, 22, 88,
   'a0000000-0000-0000-0000-000000000044'),
  -- Minutemen SG (Eastern/Atlantic backcourt)
  (32, 'Minutemen Guard', 26, 27, 5, 'SG', 1,
   79, 73, 69, 63, 59, 71, 67, 69, 64,
   1, 2, 700, 770,
   0, 4,
   6, 3, 195, 'Minutemen Academy',
   1, 11, 2022, 'Minutemen', 'Minutemen',
   41, 1260, 191, 432, 98, 117,
   53, 136, 35, 110, 185, 50,
   70, 15, 80,
   'a0000000-0000-0000-0000-000000000032'),
  -- Royals PF (Eastern/Central frontcourt)
  (33, 'Royals Forward', 28, 28, 12, 'PF', 1,
   81, 76, 71, 66, 62, 73, 69, 71, 66,
   1, 2, 800, 880,
   0, 6,
   6, 8, 225, 'Royals College',
   1, 7, 2020, 'Royals', 'Royals',
   41, 1300, 210, 460, 105, 125,
   30, 80, 50, 150, 120, 42,
   60, 30, 90,
   'a0000000-0000-0000-0000-000000000033');

-- WCF/WCB players on WESTERN constant teams (ids 13,16,19,20,21).
-- Needed so ASG ballot has 4 WCF and 4 WCB candidates.
INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  -- Apollos SF (WCF — teamid=13 is in WESTERN_CONFERENCE_TEAMIDS)
  (34, 'Apollos Forward', 26, 27, 13, 'SF', 1,
   77, 72, 67, 63, 57, 69, 65, 67, 62,
   1, 2, 550, 605,
   0, 4,
   6, 6, 210, 'Apollos College',
   1, 12, 2022, 'Apollos', 'Apollos',
   41, 1260, 182, 410, 90, 108,
   40, 122, 44, 138, 155, 46,
   63, 21, 86,
   'a0000000-0000-0000-0000-000000000034'),
  -- Blizzard PF (WCF — teamid=16 is in WESTERN_CONFERENCE_TEAMIDS)
  (35, 'Blizzard Forward', 28, 29, 16, 'PF', 1,
   82, 77, 72, 67, 63, 74, 70, 72, 67,
   1, 2, 750, 825,
   0, 6,
   6, 9, 228, 'Blizzard College',
   1, 6, 2020, 'Blizzard', 'Blizzard',
   41, 1290, 215, 468, 108, 128,
   28, 76, 52, 154, 118, 43,
   62, 32, 91,
   'a0000000-0000-0000-0000-000000000035'),
  -- Nuggets C (WCF — teamid=19 is in WESTERN_CONFERENCE_TEAMIDS)
  (36, 'Nuggets Center', 29, 29, 19, 'C', 1,
   83, 78, 73, 68, 64, 75, 71, 73, 68,
   1, 2, 900, 990,
   0, 7,
   6, 11, 240, 'Nuggets College',
   1, 4, 2019, 'Nuggets', 'Nuggets',
   41, 1310, 225, 490, 118, 140,
   22, 60, 58, 168, 108, 40,
   58, 38, 94,
   'a0000000-0000-0000-0000-000000000036'),
  -- Pilots PG (WCB — teamid=20 is in WESTERN_CONFERENCE_TEAMIDS)
  (37, 'Pilots Guard', 25, 27, 20, 'PG', 1,
   78, 73, 68, 62, 58, 70, 66, 68, 63,
   1, 2, 480, 528,
   0, 3,
   6, 1, 185, 'Pilots Academy',
   1, 16, 2023, 'Pilots', 'Pilots',
   41, 1240, 210, 462, 102, 122,
   62, 154, 38, 118, 188, 52,
   78, 18, 88,
   'a0000000-0000-0000-0000-000000000037'),
  -- Mavericks SG (WCB — teamid=21 is in WESTERN_CONFERENCE_TEAMIDS)
  (38, 'Mavericks Guard', 27, 28, 21, 'SG', 1,
   80, 75, 70, 64, 60, 72, 68, 70, 65,
   1, 2, 650, 715,
   0, 5,
   6, 4, 192, 'Mavericks Academy',
   1, 10, 2021, 'Mavericks', 'Mavericks',
   41, 1260, 196, 444, 96, 114,
   58, 148, 36, 112, 182, 50,
   72, 16, 82,
   'a0000000-0000-0000-0000-000000000038'),
  -- Apollos PG (WCB — teamid=13 is in WESTERN_CONFERENCE_TEAMIDS)
  (39, 'Apollos Guard', 26, 27, 13, 'PG', 2,
   79, 74, 69, 63, 59, 71, 67, 69, 64,
   1, 2, 520, 572,
   0, 4,
   6, 3, 188, 'Apollos Academy',
   1, 13, 2022, 'Apollos', 'Apollos',
   41, 1255, 205, 456, 100, 120,
   60, 150, 37, 115, 185, 51,
   74, 17, 85,
   'a0000000-0000-0000-0000-000000000039');

-- Starters for new players (needed to appear in voting)
UPDATE ibl_plr SET dc_pg_depth = 1, pg_depth = 1 WHERE pid = 43;
UPDATE ibl_plr SET dc_sf_depth = 1, sf_depth = 1 WHERE pid = 44;
UPDATE ibl_plr SET dc_sg_depth = 1, sg_depth = 1 WHERE pid = 32;
UPDATE ibl_plr SET dc_pf_depth = 1, pf_depth = 1 WHERE pid = 33;
-- WCF/WCB players on Western constant teams
UPDATE ibl_plr SET dc_sf_depth = 1, sf_depth = 1 WHERE pid = 34;
UPDATE ibl_plr SET dc_pf_depth = 1, pf_depth = 1 WHERE pid = 35;
UPDATE ibl_plr SET dc_c_depth  = 1, c_depth  = 1 WHERE pid = 36;
UPDATE ibl_plr SET dc_pg_depth = 1, pg_depth = 1 WHERE pid = 37;
UPDATE ibl_plr SET dc_sg_depth = 1, sg_depth = 1 WHERE pid = 38;
UPDATE ibl_plr SET dc_pg_depth = 2, pg_depth = 2 WHERE pid = 39;

-- Player history for voting candidates (must have current year stats)
INSERT INTO ibl_plr_snapshots (
  pid, name, season_year, snapshot_phase, source_archive, teamid,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta, stats_3gm, stats_3ga,
  stats_orb, stats_reb, stats_ast, stats_stl, stats_blk, stats_tvr, stats_pf, stats_pts
) VALUES
  (43, 'Spurs Guard', 2026, 'finals', 'ci-seed', 10,
   41, 1260, 218, 475, 106, 128, 65, 160,
   40, 160, 180, 50, 20, 80, 90, 620),
  (44, 'Flames Forward', 2026, 'finals', 'ci-seed', 9,
   41, 1260, 186, 414, 93, 112, 43, 126,
   45, 185, 160, 48, 22, 65, 88, 565),
  (32, 'Minutemen Guard', 2026, 'finals', 'ci-seed', 5,
   41, 1260, 191, 432, 98, 117, 53, 136,
   35, 145, 185, 50, 15, 70, 80, 600),
  (33, 'Royals Forward', 2026, 'finals', 'ci-seed', 12,
   41, 1300, 210, 460, 105, 125, 30, 80,
   50, 200, 120, 42, 30, 60, 90, 590),
  (20, 'Metros PG', 2026, 'finals', 'ci-seed', 1,
   41, 1260, 230, 500, 110, 132, 66, 162,
   30, 130, 200, 55, 10, 75, 80, 620),
  (21, 'Metros SF', 2026, 'finals', 'ci-seed', 1,
   41, 1260, 178, 396, 88, 108, 40, 120,
   35, 155, 140, 45, 20, 65, 85, 530),
  (22, 'Metros Center', 2026, 'finals', 'ci-seed', 1,
   41, 1300, 255, 545, 125, 150, 25, 72,
   60, 220, 100, 40, 35, 60, 95, 610),
  (23, 'Cougars Guard', 2026, 'finals', 'ci-seed', 3,
   41, 1260, 195, 440, 100, 120, 55, 140,
   35, 145, 185, 50, 15, 70, 80, 600),
  (24, 'Cougars Forward', 2026, 'finals', 'ci-seed', 3,
   41, 1300, 210, 460, 105, 125, 45, 130,
   45, 185, 160, 48, 22, 65, 88, 565);

-- ============================================================
-- Played schedule games (covers win/loss, streak, record, score display)
-- ============================================================

-- Metros win as visitor (no box score link — box_id=0, no ibl_box_scores_teams row)
INSERT INTO ibl_schedule (season_year, game_date, visitor_teamid, home_teamid, visitor_score, home_score, box_id, uuid) VALUES
  (2026, '2026-02-20', 1, 2, 105, 98, 0, 'sched-played-01')
ON DUPLICATE KEY UPDATE visitor_score=VALUES(visitor_score);

-- Metros loss at home (no box score link)
INSERT INTO ibl_schedule (season_year, game_date, visitor_teamid, home_teamid, visitor_score, home_score, box_id, uuid) VALUES
  (2026, '2026-02-22', 3, 1, 110, 99, 0, 'sched-played-02')
ON DUPLICATE KEY UPDATE visitor_score=VALUES(visitor_score);

-- Metros win as visitor, legacy box_id=42
INSERT INTO ibl_schedule (season_year, game_date, visitor_teamid, home_teamid, visitor_score, home_score, box_id, uuid) VALUES
  (2026, '2026-02-24', 1, 4, 102, 95, 42, 'sched-played-03')
ON DUPLICATE KEY UPDATE visitor_score=VALUES(visitor_score);

-- Played game with router-compatible UUID for api/v1/games/{uuid}/boxscore E2E coverage.
INSERT INTO ibl_schedule (season_year, game_date, visitor_teamid, home_teamid, visitor_score, home_score, box_id, uuid) VALUES
  (2026, '2026-02-26', 1, 2, 108, 99, 0, 'c1000000-0000-0000-0000-000000000001')
ON DUPLICATE KEY UPDATE visitor_score=VALUES(visitor_score);

-- Metros win as visitor in the last-sim window (matches box_scores_teams below).
-- Required for the Last-Sim Recap card on the News page: card visibility is
-- gated on `ibl_schedule` rows inside the sim window.
INSERT INTO ibl_schedule (season_year, game_date, visitor_teamid, home_teamid, visitor_score, home_score, box_id, uuid) VALUES
  (2026, '2026-03-03', 1, 3, 107, 91, 0, 'sched-recap-01')
ON DUPLICATE KEY UPDATE visitor_score=VALUES(visitor_score);

-- ============================================================
-- Box score team pairs (offense/defense footer stats)
-- Each game needs TWO rows (one per team) for the defense subquery self-JOIN.
-- Generated columns: game_type=1 (regular), =2 (June/playoffs)
-- season_year: month>=10 → year+1, else year (Feb 2026 → 2026)
-- ============================================================

-- Regular season pair: 2026-02-20, Metros(visitor=1) vs Stars(home=2), game_type=1
-- Quarter-points backfilled so the boxscore page header shows real scores
-- (q1+q2+q3+q4+COALESCE(ot,0)): Metros 28+26+27+24=105, Stars 24+25+24+25=98
INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
  game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points,
  home_q1_points, home_q2_points, home_q3_points, home_q4_points) VALUES
  ('2026-02-20', 1, 2, 1, 'Metros',
   28, 55, 18, 22, 10, 25, 9, 28, 22, 7, 11, 4, 16,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2026-02-20', 1, 2, 1, 'Stars',
   25, 58, 15, 20, 8, 22, 7, 25, 19, 6, 13, 3, 18,
   28, 26, 27, 24, 24, 25, 24, 25)
ON DUPLICATE KEY UPDATE game_2gm=VALUES(game_2gm), game_2ga=VALUES(game_2ga),
  game_ftm=VALUES(game_ftm), game_fta=VALUES(game_fta), game_3gm=VALUES(game_3gm),
  game_3ga=VALUES(game_3ga), game_orb=VALUES(game_orb), game_drb=VALUES(game_drb),
  game_ast=VALUES(game_ast), game_stl=VALUES(game_stl), game_tov=VALUES(game_tov),
  game_blk=VALUES(game_blk), game_pf=VALUES(game_pf),
  visitor_q1_points=VALUES(visitor_q1_points), visitor_q2_points=VALUES(visitor_q2_points),
  visitor_q3_points=VALUES(visitor_q3_points), visitor_q4_points=VALUES(visitor_q4_points),
  home_q1_points=VALUES(home_q1_points), home_q2_points=VALUES(home_q2_points),
  home_q3_points=VALUES(home_q3_points), home_q4_points=VALUES(home_q4_points);

-- Router-compatible UUID pair: 2026-02-26, Metros(visitor=1) vs Stars(home=2)
-- Quarter sums: Metros 29+27+26+26=108, Stars 25+24+25+25=99
INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
  game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points,
  home_q1_points, home_q2_points, home_q3_points, home_q4_points) VALUES
  ('2026-02-26', 1, 2, 1, 'Metros',
   30, 57, 19, 23, 11, 26, 10, 29, 23, 8, 10, 5, 17,
   29, 27, 26, 26, 25, 24, 25, 25),
  ('2026-02-26', 1, 2, 1, 'Stars',
   26, 59, 16, 21, 9, 23, 8, 26, 20, 7, 12, 4, 19,
   29, 27, 26, 26, 25, 24, 25, 25)
ON DUPLICATE KEY UPDATE game_2gm=VALUES(game_2gm), game_2ga=VALUES(game_2ga),
  game_ftm=VALUES(game_ftm), game_fta=VALUES(game_fta), game_3gm=VALUES(game_3gm),
  game_3ga=VALUES(game_3ga), game_orb=VALUES(game_orb), game_drb=VALUES(game_drb),
  game_ast=VALUES(game_ast), game_stl=VALUES(game_stl), game_tov=VALUES(game_tov),
  game_blk=VALUES(game_blk), game_pf=VALUES(game_pf),
  visitor_q1_points=VALUES(visitor_q1_points), visitor_q2_points=VALUES(visitor_q2_points),
  visitor_q3_points=VALUES(visitor_q3_points), visitor_q4_points=VALUES(visitor_q4_points),
  home_q1_points=VALUES(home_q1_points), home_q2_points=VALUES(home_q2_points),
  home_q3_points=VALUES(home_q3_points), home_q4_points=VALUES(home_q4_points);

-- Sim-range pair: 2026-03-03 (inside last sim [2026-03-01..2026-03-07]), Metros vs Cougars
-- Quarter and pre-game-record columns populated for the Last-Sim Recap card.
INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
  visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points, visitor_ot_points,
  home_q1_points, home_q2_points, home_q3_points, home_q4_points, home_ot_points,
  visitor_wins, visitor_losses, home_wins, home_losses,
  game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf) VALUES
  ('2026-03-03', 1, 3, 1, 'Metros',
   28, 25, 30, 24, 0,
   22, 26, 21, 22, 0,
   38, 22, 30, 30,
   30, 60, 20, 24, 9, 20, 11, 30, 24, 8, 10, 5, 15),
  ('2026-03-03', 1, 3, 1, 'Cougars',
   28, 25, 30, 24, 0,
   22, 26, 21, 22, 0,
   38, 22, 30, 30,
   27, 56, 16, 21, 7, 19, 8, 26, 20, 5, 14, 2, 19)
ON DUPLICATE KEY UPDATE game_2gm=VALUES(game_2gm), game_2ga=VALUES(game_2ga),
  game_ftm=VALUES(game_ftm), game_fta=VALUES(game_fta), game_3gm=VALUES(game_3gm),
  game_3ga=VALUES(game_3ga), game_orb=VALUES(game_orb), game_drb=VALUES(game_drb),
  game_ast=VALUES(game_ast), game_stl=VALUES(game_stl), game_tov=VALUES(game_tov),
  game_blk=VALUES(game_blk), game_pf=VALUES(game_pf),
  visitor_q1_points=VALUES(visitor_q1_points), visitor_q2_points=VALUES(visitor_q2_points),
  visitor_q3_points=VALUES(visitor_q3_points), visitor_q4_points=VALUES(visitor_q4_points),
  home_q1_points=VALUES(home_q1_points), home_q2_points=VALUES(home_q2_points),
  home_q3_points=VALUES(home_q3_points), home_q4_points=VALUES(home_q4_points);

-- Second sim-window game: 2026-03-05 (inside last sim), Metros (home) vs Stars.
-- Metros lose 88-95. Gives the recap card 2 tabs so keyboard-nav E2E tests can exercise multi-tab behavior.
INSERT INTO ibl_schedule (season_year, game_date, visitor_teamid, home_teamid, visitor_score, home_score, box_id, uuid) VALUES
  (2026, '2026-03-05', 2, 1, 95, 88, 0, 'sched-recap-02')
ON DUPLICATE KEY UPDATE visitor_score=VALUES(visitor_score);

INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
  visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points, visitor_ot_points,
  home_q1_points, home_q2_points, home_q3_points, home_q4_points, home_ot_points,
  visitor_wins, visitor_losses, home_wins, home_losses,
  game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf) VALUES
  ('2026-03-05', 2, 1, 1, 'Stars',
   25, 23, 27, 20, 0,
   20, 24, 22, 22, 0,
   31, 29, 38, 23,
   28, 55, 18, 22, 10, 24, 9, 27, 21, 7, 11, 4, 16),
  ('2026-03-05', 2, 1, 1, 'Metros',
   25, 23, 27, 20, 0,
   20, 24, 22, 22, 0,
   31, 29, 38, 23,
   25, 52, 15, 20, 8, 21, 7, 24, 18, 5, 13, 3, 18)
ON DUPLICATE KEY UPDATE game_2gm=VALUES(game_2gm), game_2ga=VALUES(game_2ga),
  game_ftm=VALUES(game_ftm), game_fta=VALUES(game_fta), game_3gm=VALUES(game_3gm),
  game_3ga=VALUES(game_3ga), game_orb=VALUES(game_orb), game_drb=VALUES(game_drb),
  game_ast=VALUES(game_ast), game_stl=VALUES(game_stl), game_tov=VALUES(game_tov),
  game_blk=VALUES(game_blk), game_pf=VALUES(game_pf),
  visitor_q1_points=VALUES(visitor_q1_points), visitor_q2_points=VALUES(visitor_q2_points),
  visitor_q3_points=VALUES(visitor_q3_points), visitor_q4_points=VALUES(visitor_q4_points),
  home_q1_points=VALUES(home_q1_points), home_q2_points=VALUES(home_q2_points),
  home_q3_points=VALUES(home_q3_points), home_q4_points=VALUES(home_q4_points);

-- Playoffs pair: 2026-06-05 (June → game_type=2), Metros vs Stars
INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
  game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points,
  home_q1_points, home_q2_points, home_q3_points, home_q4_points) VALUES
  ('2026-06-05', 1, 2, 1, 'Metros',
   26, 52, 14, 18, 11, 28, 10, 27, 21, 9, 12, 6, 17,
   25, 23, 26, 24, 22, 24, 23, 22),
  ('2026-06-05', 1, 2, 1, 'Stars',
   24, 50, 12, 16, 9, 24, 6, 24, 18, 5, 15, 4, 20,
   25, 23, 26, 24, 22, 24, 23, 22)
ON DUPLICATE KEY UPDATE game_2gm=VALUES(game_2gm), game_2ga=VALUES(game_2ga),
  game_ftm=VALUES(game_ftm), game_fta=VALUES(game_fta), game_3gm=VALUES(game_3gm),
  game_3ga=VALUES(game_3ga), game_orb=VALUES(game_orb), game_drb=VALUES(game_drb),
  game_ast=VALUES(game_ast), game_stl=VALUES(game_stl), game_tov=VALUES(game_tov),
  game_blk=VALUES(game_blk), game_pf=VALUES(game_pf),
  visitor_q1_points=VALUES(visitor_q1_points), visitor_q2_points=VALUES(visitor_q2_points),
  visitor_q3_points=VALUES(visitor_q3_points), visitor_q4_points=VALUES(visitor_q4_points),
  home_q1_points=VALUES(home_q1_points), home_q2_points=VALUES(home_q2_points),
  home_q3_points=VALUES(home_q3_points), home_q4_points=VALUES(home_q4_points);

-- HEAT pair: 2025-10-18 (October -> game_type=3, season_year=2026), Metros vs Stars.
-- Gives the HeadToHeadRecords `heat` phase filter real data to match; without it the
-- heat matrix is empty for every dimension.
INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
  game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points,
  home_q1_points, home_q2_points, home_q3_points, home_q4_points) VALUES
  ('2025-10-18', 1, 2, 1, 'Metros',
   27, 54, 16, 20, 10, 26, 9, 26, 22, 8, 11, 5, 16,
   24, 26, 25, 27, 23, 25, 24, 26),
  ('2025-10-18', 1, 2, 1, 'Stars',
   25, 53, 14, 19, 8, 23, 7, 25, 19, 6, 13, 4, 18,
   24, 26, 25, 27, 23, 25, 24, 26)
ON DUPLICATE KEY UPDATE game_2gm=VALUES(game_2gm), game_2ga=VALUES(game_2ga),
  game_ftm=VALUES(game_ftm), game_fta=VALUES(game_fta), game_3gm=VALUES(game_3gm),
  game_3ga=VALUES(game_3ga), game_orb=VALUES(game_orb), game_drb=VALUES(game_drb),
  game_ast=VALUES(game_ast), game_stl=VALUES(game_stl), game_tov=VALUES(game_tov),
  game_blk=VALUES(game_blk), game_pf=VALUES(game_pf),
  visitor_q1_points=VALUES(visitor_q1_points), visitor_q2_points=VALUES(visitor_q2_points),
  visitor_q3_points=VALUES(visitor_q3_points), visitor_q4_points=VALUES(visitor_q4_points),
  home_q1_points=VALUES(home_q1_points), home_q2_points=VALUES(home_q2_points),
  home_q3_points=VALUES(home_q3_points), home_q4_points=VALUES(home_q4_points);

-- Retired-era pair: 2023-10-14 (October -> game_type=3 HEAT, season_year=2024),
-- Metros(visitor=1) at Hornets(home=10). Both franchises carry a 2023-2024 row in
-- ibl_franchise_seasons, so the HeadToHeadRecords `teams` axis resolves this game to
-- the retired "Charlotte Hornets" era. The View hides any era with no games, so
-- without this pair the Hornets branding row would never render.
-- It is a HEAT game on purpose: `ibl_team_win_loss` (a view over this table) counts
-- only game_type=1, and the LeagueControlPanel tradition update aborts on any
-- completed season that is not exactly 82 games. A regular-season date here would
-- give Metros and Spurs a 1-game 2024 season and break that mutator test.
INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
  game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points,
  home_q1_points, home_q2_points, home_q3_points, home_q4_points) VALUES
  ('2023-10-14', 1, 10, 1, 'Metros',
   27, 54, 16, 20, 10, 26, 9, 26, 20, 8, 12, 5, 17,
   24, 25, 23, 24, 26, 25, 27, 24),
  ('2023-10-14', 1, 10, 1, 'Hornets',
   29, 56, 17, 21, 11, 27, 10, 28, 23, 7, 11, 4, 16,
   24, 25, 23, 24, 26, 25, 27, 24)
ON DUPLICATE KEY UPDATE game_2gm=VALUES(game_2gm), game_2ga=VALUES(game_2ga),
  game_ftm=VALUES(game_ftm), game_fta=VALUES(game_fta), game_3gm=VALUES(game_3gm),
  game_3ga=VALUES(game_3ga), game_orb=VALUES(game_orb), game_drb=VALUES(game_drb),
  game_ast=VALUES(game_ast), game_stl=VALUES(game_stl), game_tov=VALUES(game_tov),
  game_blk=VALUES(game_blk), game_pf=VALUES(game_pf),
  visitor_q1_points=VALUES(visitor_q1_points), visitor_q2_points=VALUES(visitor_q2_points),
  visitor_q3_points=VALUES(visitor_q3_points), visitor_q4_points=VALUES(visitor_q4_points),
  home_q1_points=VALUES(home_q1_points), home_q2_points=VALUES(home_q2_points),
  home_q3_points=VALUES(home_q3_points), home_q4_points=VALUES(home_q4_points);

-- Rivalries fixture: 5 HEAT 1-vs-2 games in October 2003 (season 2004) lift the
-- Metros/Stars franchise pair to exactly 10 meetings so it qualifies as a rivalry. The
-- dates predate every ibl_gm_tenures row (2020), so the GM TestUser/GM Stars pair stays at 5.
-- HEAT (game_type 3), because ibl_team_win_loss counts only regular-season games: a partial
-- 2004 regular season there trips the Update Tradition 82-game anomaly check.
-- Team rows only (no ibl_box_scores player rows). Stat values copy the 2026-02-20 1-vs-2 pair.
INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
  game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points,
  home_q1_points, home_q2_points, home_q3_points, home_q4_points) VALUES
  ('2003-10-05', 1, 2, 1, 'Metros',
   28, 55, 18, 22, 10, 25, 9, 28, 22, 7, 11, 4, 16,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2003-10-05', 1, 2, 1, 'Stars',
   25, 58, 15, 20, 8, 22, 7, 25, 19, 6, 13, 3, 18,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2003-10-10', 2, 1, 1, 'Metros',
   28, 55, 18, 22, 10, 25, 9, 28, 22, 7, 11, 4, 16,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2003-10-10', 2, 1, 1, 'Stars',
   25, 58, 15, 20, 8, 22, 7, 25, 19, 6, 13, 3, 18,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2003-10-15', 1, 2, 1, 'Metros',
   28, 55, 18, 22, 10, 25, 9, 28, 22, 7, 11, 4, 16,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2003-10-15', 1, 2, 1, 'Stars',
   25, 58, 15, 20, 8, 22, 7, 25, 19, 6, 13, 3, 18,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2003-10-20', 2, 1, 1, 'Metros',
   28, 55, 18, 22, 10, 25, 9, 28, 22, 7, 11, 4, 16,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2003-10-20', 2, 1, 1, 'Stars',
   25, 58, 15, 20, 8, 22, 7, 25, 19, 6, 13, 3, 18,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2003-10-25', 1, 2, 1, 'Metros',
   28, 55, 18, 22, 10, 25, 9, 28, 22, 7, 11, 4, 16,
   28, 26, 27, 24, 24, 25, 24, 25),
  ('2003-10-25', 1, 2, 1, 'Stars',
   25, 58, 15, 20, 8, 22, 7, 25, 19, 6, 13, 3, 18,
   28, 26, 27, 24, 24, 25, 24, 25)
ON DUPLICATE KEY UPDATE game_2gm=VALUES(game_2gm), game_2ga=VALUES(game_2ga),
  game_ftm=VALUES(game_ftm), game_fta=VALUES(game_fta), game_3gm=VALUES(game_3gm),
  game_3ga=VALUES(game_3ga), game_orb=VALUES(game_orb), game_drb=VALUES(game_drb),
  game_ast=VALUES(game_ast), game_stl=VALUES(game_stl), game_tov=VALUES(game_tov),
  game_blk=VALUES(game_blk), game_pf=VALUES(game_pf),
  visitor_q1_points=VALUES(visitor_q1_points), visitor_q2_points=VALUES(visitor_q2_points),
  visitor_q3_points=VALUES(visitor_q3_points), visitor_q4_points=VALUES(visitor_q4_points),
  home_q1_points=VALUES(home_q1_points), home_q2_points=VALUES(home_q2_points),
  home_q3_points=VALUES(home_q3_points), home_q4_points=VALUES(home_q4_points);

-- Regular-season rows materialized from the box scores above by RefreshTeamSeasonRecordsStep. vw_franchise_summary reads them. Regenerate with the refresher SQL whenever the box-score rows above change.
INSERT INTO ibl_team_season_records (team_id, year, game_type, currentname, namethatyear, wins, losses) VALUES
  (1, 2026, 1, 'Metros', 'Metros', 3, 1),
  (2, 2026, 1, 'Stars', 'Stars', 1, 2),
  (3, 2026, 1, 'Cougars', 'Cougars', 0, 1),
  (5, 2026, 1, 'Minutemen', 'Minutemen', 1, 0),
  (12, 2026, 1, 'Royals', 'Royals', 0, 1),
  (50, 2026, 1, 'All-Star Away', 'All-Star Away', 1, 0),
  (51, 2026, 1, 'All-Star Home', 'All-Star Home', 0, 1);

-- ============================================================
-- Power rankings (covers SOS tier dots, SOS summary)
-- ============================================================

INSERT INTO ibl_power (teamid, ranking, last_win, last_loss, streak_type, streak, sos, remaining_sos, sos_rank, remaining_sos_rank) VALUES
  (1, 72.0, 7, 3, 'W', 3, 0.510, 0.523, 5, 4),
  (2, 58.0, 6, 4, 'W', 1, 0.490, 0.480, 12, 14),
  (3, 47.0, 5, 5, 'L', 2, 0.505, 0.498, 8, 9),
  (4, 35.0, 4, 6, 'L', 3, 0.470, 0.455, 18, 17)
ON DUPLICATE KEY UPDATE ranking=VALUES(ranking), last_win=VALUES(last_win), last_loss=VALUES(last_loss),
  streak_type=VALUES(streak_type), streak=VALUES(streak), sos=VALUES(sos),
  remaining_sos=VALUES(remaining_sos), sos_rank=VALUES(sos_rank), remaining_sos_rank=VALUES(remaining_sos_rank);

-- ============================================================
-- June game (covers playoff month relabeling + reorder)
-- ============================================================

INSERT INTO ibl_schedule (season_year, game_date, visitor_teamid, home_teamid, visitor_score, home_score, box_id, uuid) VALUES
  (2026, '2026-06-05', 1, 2, 0, 0, 0, 'sched-playoff-june-01')
ON DUPLICATE KEY UPDATE visitor_score=VALUES(visitor_score);

-- ============================================================
-- Injury data (Injuries module E2E tests)
-- Set 'injured' column > 0 on a player to appear on Injuries page
-- ============================================================

UPDATE ibl_plr SET injured = 5 WHERE pid = 5;
UPDATE ibl_plr SET injured = 3 WHERE pid = 7;

-- ============================================================
-- All-Star appearance data (AllStarAppearances module)
-- award must match '%Conference All-Star' pattern
-- ============================================================

INSERT INTO ibl_awards (year, award, name) VALUES
  (2026, 'Eastern Conference All-Star', 'Test Player'),
  (2025, 'Eastern Conference All-Star', 'Test Player'),
  (2024, 'Eastern Conference All-Star', 'Test Player'),
  (2026, 'Western Conference All-Star', 'Stars Guard'),
  (2025, 'Western Conference All-Star', 'Stars Guard');

-- ============================================================
-- News article for News module tests (needs ihome=0 or catid=0
-- to show on News index)
-- ============================================================

INSERT INTO nuke_stories (catid, aid, title, time, hometext, bodytext, topic, ihome, comments, counter) VALUES
  (0, 'admin', 'Welcome to the new IBL season', '2026-03-10 10:00:00',
   'The new season is here with exciting changes and new rosters.',
   'Full article body text with details about the upcoming season.',
   1, 0, 2, 10);

-- ============================================================
-- Rookie players for EOY ROY ballot (exp=1, stats_gm >= 41)
-- Needed so duplicate EOY test doesn't fail on missing ROY
-- ============================================================

INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (40, 'Rookie Guard', 20, 25, 4, 'PG', 1,
   75, 70, 65, 60, 55, 68, 64, 66, 61,
   1, 3, 300, 330,
   0, 1,
   6, 2, 185, 'Rookie University',
   1, 1, 2025, 'Diesels', 'Diesels',
   41, 1260, 168, 396, 77, 96,
   46, 122, 30, 100, 170, 45,
   70, 12, 75,
   'a0000000-0000-0000-0000-000000000040'),
  (41, 'Rookie Wing', 21, 26, 11, 'SF', 1,
   73, 68, 63, 58, 53, 66, 62, 64, 59,
   1, 3, 250, 275,
   0, 1,
   6, 6, 205, 'Rookie College',
   1, 3, 2025, 'Pioneers', 'Pioneers',
   41, 1260, 170, 400, 75, 95,
   40, 110, 35, 110, 140, 40,
   60, 18, 80,
   'a0000000-0000-0000-0000-000000000041'),
  (42, 'Rookie Big', 22, 27, 15, 'C', 1,
   77, 72, 67, 62, 57, 70, 66, 68, 63,
   1, 3, 200, 220,
   0, 1,
   7, 0, 240, 'Rookie State',
   1, 5, 2025, 'Blues', 'Blues',
   41, 1300, 200, 440, 90, 110,
   15, 40, 55, 150, 80, 35,
   55, 30, 90,
   'a0000000-0000-0000-0000-000000000042');

-- Rookie player history (for stats to show on ballot)
INSERT INTO ibl_plr_snapshots (
  pid, name, season_year, snapshot_phase, source_archive, teamid,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta, stats_3gm, stats_3ga,
  stats_orb, stats_reb, stats_ast, stats_stl, stats_blk, stats_tvr, stats_pf, stats_pts
) VALUES
  (40, 'Rookie Guard', 2026, 'finals', 'ci-seed', 4,
   41, 1260, 168, 396, 77, 96, 46, 122,
   30, 130, 170, 45, 12, 70, 75, 540),
  (41, 'Rookie Wing', 2026, 'finals', 'ci-seed', 11,
   41, 1260, 170, 400, 75, 95, 40, 110,
   35, 145, 140, 40, 18, 60, 80, 495),
  (42, 'Rookie Big', 2026, 'finals', 'ci-seed', 15,
   41, 1300, 200, 440, 90, 110, 15, 40,
   55, 205, 80, 35, 30, 55, 90, 540);

-- ============================================================
-- Depth Chart E2E isolation team: Monarchs (tid=8)
--
-- These 12 players exist solely for depth-chart-entry-submission.spec.ts.
-- A cookie-based team override (_test_dc_team) makes the DC page render
-- this team instead of the logged-in user's Metros. Because no other spec
-- touches tid=8, the roster is immune to parallel-worker mutations from
-- trading/extension/waiver specs.
--
-- Layout: 5 starters (PG/SG/SF/PF/C), 7 backups covering ≥3 per position.
-- ============================================================

INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  -- Starters
  (100, 'DC Test PG',  27, 28, 8, 'PG', 1,
   80, 75, 70, 65, 60, 72, 68, 70, 65,
   1, 3, 800, 880,
   0, 5,
   6, 2, 190, 'DC University',
   1, 5, 2021, 'Monarchs', 'Monarchs',
   41, 1260, 200, 450, 100, 120,
   60, 150, 30, 100, 200, 55,
   75, 10, 80,
   'dc000000-0000-0000-0000-000000000100'),
  (101, 'DC Test SG',  26, 27, 8, 'SG', 2,
   78, 72, 68, 63, 58, 70, 66, 68, 63,
   1, 2, 600, 660,
   0, 3,
   6, 4, 195, 'DC State',
   1, 12, 2023, 'Monarchs', 'Monarchs',
   41, 1260, 180, 400, 90, 110,
   50, 130, 35, 110, 170, 48,
   65, 15, 85,
   'dc000000-0000-0000-0000-000000000101'),
  (102, 'DC Test SF',  28, 28, 8, 'SF', 3,
   79, 74, 69, 64, 59, 71, 67, 69, 64,
   1, 2, 700, 770,
   0, 4,
   6, 6, 210, 'DC College',
   1, 8, 2022, 'Monarchs', 'Monarchs',
   41, 1260, 190, 420, 95, 115,
   45, 130, 45, 140, 160, 48,
   60, 22, 88,
   'dc000000-0000-0000-0000-000000000102'),
  (103, 'DC Test PF',  29, 29, 8, 'PF', 4,
   82, 78, 72, 68, 64, 76, 72, 74, 69,
   1, 3, 900, 990,
   0, 6,
   6, 8, 225, 'DC Academy',
   1, 3, 2020, 'Monarchs', 'Monarchs',
   41, 1300, 210, 460, 110, 130,
   30, 80, 50, 150, 100, 40,
   55, 35, 90,
   'dc000000-0000-0000-0000-000000000103'),
  (104, 'DC Test C',   27, 28, 8, 'C',  5,
   81, 76, 71, 66, 62, 73, 69, 71, 66,
   1, 2, 500, 550,
   0, 5,
   7, 0, 245, 'DC Tech',
   1, 6, 2021, 'Monarchs', 'Monarchs',
   41, 1300, 220, 480, 115, 135,
   20, 55, 60, 160, 90, 38,
   50, 30, 95,
   'dc000000-0000-0000-0000-000000000104'),
  -- Backups (7 players covering ≥3 non-injured per position)
  (105, 'DC Backup PG', 24, 27, 8, 'PG', 6,
   75, 70, 65, 60, 55, 67, 63, 65, 60,
   1, 2, 100, 110,
   0, 2,
   6, 1, 185, 'Backup U',
   2, 20, 2024, 'Monarchs', 'Monarchs',
   30, 600, 100, 230, 50, 60,
   30, 80, 20, 60, 90, 25,
   40, 10, 60,
   'dc000000-0000-0000-0000-000000000105'),
  (106, 'DC Backup SG', 25, 27, 8, 'SG', 7,
   74, 69, 64, 59, 54, 66, 62, 64, 59,
   1, 2, 100, 110,
   0, 2,
   6, 3, 190, 'Backup U',
   2, 25, 2024, 'Monarchs', 'Monarchs',
   30, 600, 95, 220, 45, 55,
   25, 70, 25, 70, 80, 22,
   38, 12, 65,
   'dc000000-0000-0000-0000-000000000106'),
  (107, 'DC Backup SF', 26, 28, 8, 'SF', 8,
   76, 71, 66, 61, 56, 68, 64, 66, 61,
   1, 2, 120, 130,
   0, 3,
   6, 5, 205, 'Backup U',
   2, 30, 2023, 'Monarchs', 'Monarchs',
   35, 800, 120, 280, 60, 72,
   20, 55, 40, 110, 70, 28,
   45, 18, 75,
   'dc000000-0000-0000-0000-000000000107'),
  (108, 'DC Backup PF', 23, 26, 8, 'PF', 9,
   73, 68, 63, 58, 53, 65, 61, 63, 58,
   1, 1, 80, 88,
   0, 1,
   6, 7, 220, 'Backup U',
   2, 35, 2025, 'Monarchs', 'Monarchs',
   20, 360, 60, 145, 30, 36,
   15, 40, 30, 80, 50, 18,
   30, 15, 50,
   'dc000000-0000-0000-0000-000000000108'),
  (109, 'DC Backup C',  25, 27, 8, 'C',  10,
   77, 72, 67, 62, 57, 69, 65, 67, 62,
   1, 3, 140, 155,
   0, 4,
   7, 0, 240, 'Backup U',
   2, 18, 2022, 'Monarchs', 'Monarchs',
   40, 1100, 150, 330, 70, 84,
   10, 30, 55, 140, 75, 30,
   48, 28, 85,
   'dc000000-0000-0000-0000-000000000109'),
  (110, 'DC Utility A', 26, 27, 8, 'PG', 11,
   76, 70, 66, 61, 57, 68, 64, 66, 61,
   1, 2, 150, 165,
   0, 3,
   6, 2, 195, 'Utility U',
   2, 22, 2023, 'Monarchs', 'Monarchs',
   35, 800, 110, 260, 55, 66,
   28, 75, 25, 75, 85, 24,
   42, 14, 70,
   'dc000000-0000-0000-0000-000000000110'),
  -- Expiring 1-year deal (cy=1 of 1, next-year salary 0) so this Monarchs
  -- bench player is extension-eligible — lets the D-10 IDOR E2E render the
  -- ExtensionOffer form under the auth-isolated (Monarchs) session to mint a
  -- valid 'extension' CSRF token. current_salary stays salary_yr1 (130), so
  -- Monarchs cap math is unchanged.
  (111, 'DC Utility B', 27, 28, 8, 'SF', 12,
   78, 73, 68, 63, 58, 70, 66, 68, 63,
   1, 1, 130, 0,
   0, 3,
   6, 6, 210, 'Utility U',
   2, 28, 2023, 'Monarchs', 'Monarchs',
   35, 800, 115, 270, 58, 70,
   22, 60, 38, 100, 75, 26,
   44, 20, 72,
   'dc000000-0000-0000-0000-000000000111');

-- Monarchs DC test team: depth chart starters + position assignments
-- Starters: 100=PG, 101=SG, 102=SF, 103=PF, 104=C
UPDATE ibl_plr SET dc_pg_depth = 1, pg_depth = 1 WHERE pid = 100;
UPDATE ibl_plr SET dc_sg_depth = 1, sg_depth = 1 WHERE pid = 101;
UPDATE ibl_plr SET dc_sf_depth = 1, sf_depth = 1 WHERE pid = 102;
UPDATE ibl_plr SET dc_pf_depth = 1, pf_depth = 1 WHERE pid = 103;
UPDATE ibl_plr SET dc_c_depth  = 1, c_depth  = 1 WHERE pid = 104;
-- Backups: each position gets ≥3 total assignments
UPDATE ibl_plr SET dc_pg_depth = 2, dc_sg_depth = 2 WHERE pid = 105;
UPDATE ibl_plr SET dc_sg_depth = 3, dc_sf_depth = 2 WHERE pid = 106;
UPDATE ibl_plr SET dc_sf_depth = 3               WHERE pid = 107;
UPDATE ibl_plr SET dc_pf_depth = 2, dc_c_depth = 2 WHERE pid = 108;
UPDATE ibl_plr SET dc_c_depth  = 3, dc_pf_depth = 3 WHERE pid = 109;
UPDATE ibl_plr SET dc_pg_depth = 3               WHERE pid = 110;
UPDATE ibl_plr SET dc_pf_depth = 4               WHERE pid = 111;

-- Saved depth chart configs for DC test team (Monarchs tid=8)
INSERT INTO ibl_saved_depth_charts (id, teamid, username, name, phase, season_year, sim_start_date, sim_number_start, is_active) VALUES
  (10, 8, 'A-Jay', 'DC Test Offense', 'Free Agency', 2026, '2026-03-01', 689, 0),
  (11, 8, 'A-Jay', 'DC Test Defense', 'Free Agency', 2026, '2026-03-01', 689, 0);

INSERT INTO ibl_saved_depth_chart_players (depth_chart_id, pid, player_name, ordinal, dc_pg_depth, dc_sg_depth, dc_sf_depth, dc_pf_depth, dc_c_depth, dc_can_play_in_game, dc_minutes, dc_of, dc_df, dc_oi, dc_di, dc_bh) VALUES
  (10, 100, 'DC Test PG', 1, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0),
  (10, 101, 'DC Test SG', 2, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0),
  (11, 100, 'DC Test PG', 1, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0),
  (11, 101, 'DC Test SG', 2, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0);

-- ============================================================
-- API Key for E2E tests
-- Raw key: "e2e-test-key-do-not-use-in-production"
-- SHA-256 hash: computed below
-- ============================================================
INSERT INTO ibl_api_keys (key_hash, key_prefix, owner_name, permission_level, rate_limit_tier, is_active)
VALUES (
  SHA2('e2e-test-key-do-not-use-in-production', 256),
  'e2e-test',
  'E2E Test Suite',
  'public',
  'unlimited',
  1
) ON DUPLICATE KEY UPDATE is_active = 1;

-- Standard-tier key — exercises the X-RateLimit-Limit: 60 tier signal.
-- Raw key: "e2e-standard-tier-key"
INSERT INTO ibl_api_keys (key_hash, key_prefix, owner_name, permission_level, rate_limit_tier, is_active)
VALUES (
  SHA2('e2e-standard-tier-key', 256),
  'e2e-std',
  'E2E Standard Tier',
  'public',
  'standard',
  1
) ON DUPLICATE KEY UPDATE is_active = 1, rate_limit_tier = 'standard';

-- Revoked key (is_active = 0) — every lookup resolves to null → 401.
-- Raw key: "e2e-revoked-key"
INSERT INTO ibl_api_keys (key_hash, key_prefix, owner_name, permission_level, rate_limit_tier, is_active)
VALUES (
  SHA2('e2e-revoked-key', 256),
  'e2e-rvk',
  'E2E Revoked Key',
  'public',
  'standard',
  0
) ON DUPLICATE KEY UPDATE is_active = 0;


-- ============================================================
-- Voting Results test data (ASG and EOY ballots)
-- Vote names use "Player Name, Team" format matching extractPlayerName().
-- Player names match ibl_plr.name so PIDs resolve and player links render.
-- ============================================================
-- ASG table has no PK/UNIQUE — delete first for idempotency on re-runs
DELETE FROM ibl_votes_ASG WHERE teamid IN (1, 2);
INSERT INTO ibl_votes_ASG (teamid, team_city, team_name, east_f1, east_f2, east_b1, east_b2, west_f1, west_f2, west_b1, west_b2) VALUES
  (1, 'Test', 'Metros', 'Test Player, Metros', 'Test Player Two, Metros', 'Stars Guard, Stars', 'FA Guard, Metros',
   'FA Forward, Stars', 'FA Center, Stars', 'Test Player, Metros', 'Stars Guard, Stars'),
  (2, 'Test', 'Stars', 'Test Player, Metros', 'Stars Guard, Stars', 'Test Player Two, Metros', 'FA Guard, Metros',
   'FA Forward, Stars', 'Test Player, Metros', 'FA Center, Stars', 'Stars Guard, Stars');

INSERT INTO ibl_votes_EOY (teamid, team_city, team_name, mvp_1, mvp_2, mvp_3, six_1, six_2, six_3, roy_1, roy_2, roy_3, gm_1, gm_2, gm_3) VALUES
  (1, 'Test', 'Metros', 'Test Player, Metros', 'Stars Guard, Stars', 'Test Player Two, Metros',
   'FA Guard, Metros', 'FA Forward, Stars', 'Test Player Two, Metros',
   'Rookie Guard, Diesels', 'Rookie Wing, Pioneers', 'Rookie Big, Blues',
   'TestUser', 'Stars GM', 'Blues GM'),
  (2, 'Test', 'Stars', 'Stars Guard, Stars', 'Test Player, Metros', 'FA Forward, Stars',
   'FA Guard, Metros', 'Stars Guard, Stars', 'Test Player Two, Metros',
   'Rookie Guard, Diesels', 'Rookie Big, Blues', 'Rookie Wing, Pioneers',
   'Stars GM', 'TestUser', 'Blues GM')
ON DUPLICATE KEY UPDATE
  team_city = VALUES(team_city),
  team_name = VALUES(team_name),
  mvp_1 = VALUES(mvp_1),
  mvp_2 = VALUES(mvp_2),
  mvp_3 = VALUES(mvp_3),
  six_1 = VALUES(six_1),
  six_2 = VALUES(six_2),
  six_3 = VALUES(six_3),
  roy_1 = VALUES(roy_1),
  roy_2 = VALUES(roy_2),
  roy_3 = VALUES(roy_3),
  gm_1 = VALUES(gm_1),
  gm_2 = VALUES(gm_2),
  gm_3 = VALUES(gm_3);

-- ============================================================
-- Round 2 draft picks (ProjectedDraftOrder round separator tests)
-- ============================================================

INSERT INTO ibl_draft_picks (ownerofpick, owner_teamid, teampick, teampick_teamid, year, round) VALUES
  ('Metros',    1,  'Metros',    1,  2026, 2),
  ('Stars',     2,  'Stars',     2,  2026, 2),
  ('Phoenixes', 14, 'Phoenixes', 14, 2026, 2)
ON DUPLICATE KEY UPDATE ownerofpick = VALUES(ownerofpick);

-- ============================================================
-- Additional news articles (homepage flow tests)
-- ============================================================

INSERT INTO nuke_stories (catid, aid, title, time, hometext, bodytext, topic, ihome, comments, counter) VALUES
  (0, 'admin', 'Trade deadline approaches', '2026-03-08 14:00:00',
   'Teams are making final moves before the deadline.',
   'Full details about trade deadline activity.', 1, 0, 5, 25),
  (0, 'admin', 'All-Star Game recap', '2026-03-05 18:00:00',
   'The Eastern Conference won the All-Star Game.',
   'Complete recap of the All-Star festivities.', 1, 0, 3, 15);

-- ============================================================
-- Drafted rookie with draftyear=2026 (DraftHistory year detail tests)
-- DraftHistory module queries ibl_plr.draftyear, not ibl_draft.
-- ============================================================

INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, td,
  cy, cyt, salary_yr1,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (31, 'Draft Rookie 2026', 20, 25, 2, 'PG', 5,
   70, 65, 60, 55, 50, 62, 58, 60, 55,
   1, 3, 500,
   0, 0,
   6, 2, 185, 'Draft College',
   1, 1, 2026, 'Stars', 'Stars',
   10, 300, 30, 80, 20, 30,
   10, 30, 5, 15, 25, 8,
   12, 3, 15,
   'plr-uuid-00000000-0000-000000000031')
ON DUPLICATE KEY UPDATE name = VALUES(name), draftyear = VALUES(draftyear);

-- ============================================================
-- Extension-eligible player on Metros (contract extension flow tests)
-- cy = cyt = 2 → final contract year → eligible for extension
-- ============================================================

INSERT INTO ibl_plr (
  pid, name, age, peak, teamid, pos, ordinal,
  stamina, oo, od, r_drive_off, dd, po, pd, r_trans_off, r_tvr,
  cy, cyt, salary_yr1, salary_yr2,
  retired, exp,
  htft, htin, wt, college,
  draftround, draftpickno, draftyear, draftedby, draftedbycurrentname,
  stats_gm, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta,
  stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl,
  stats_tvr, stats_blk, stats_pf,
  uuid
) VALUES
  (30, 'Extension Vet', 30, 30, 1, 'SG', 6,
   85, 80, 75, 70, 65, 78, 74, 76, 71,
   2, 2, 1500, 1650,
   0, 8,
   6, 3, 200, 'Veteran College',
   1, 5, 2018, 'Metros', 'Metros',
   41, 1260, 200, 440, 100, 120,
   50, 130, 35, 120, 150, 50,
   70, 15, 80,
   'a0000000-0000-0000-0000-000000000030')
ON DUPLICATE KEY UPDATE name = VALUES(name), teamid = VALUES(teamid), cy = VALUES(cy), cyt = VALUES(cyt),
  salary_yr1 = VALUES(salary_yr1), salary_yr2 = VALUES(salary_yr2);

-- ============================================================
-- NOTE: Test user (auth_users) is created by the
-- workflow via PHP bcrypt hash at runtime — not seeded here.
-- ============================================================

-- ============================================================
-- Refresh materialized ibl_hist table from seeded snapshots.
-- CI runs migrations BEFORE seed data, so migration 109's initial INSERT
-- finds empty ibl_plr_snapshots. This populates ibl_hist from the rows above.
-- The phase-rank CASE mirrors RefreshIblHistStep::SELECT_SQL; PhaseRankOrderConsistencyTest asserts it.
-- ============================================================
DELETE FROM ibl_hist;
INSERT INTO ibl_hist
SELECT
  snap.pid, snap.name, snap.season_year AS `year`, snap.teamid AS teamid,
  COALESCE(fs.team_name, '') AS team,
  CAST(snap.stats_gm - snap.phantom_games AS SIGNED) AS games,
  CAST(snap.stats_min AS SIGNED) AS minutes,
  CAST(snap.stats_fgm AS SIGNED) AS fgm, CAST(snap.stats_fga AS SIGNED) AS fga,
  CAST(snap.stats_ftm AS SIGNED) AS ftm, CAST(snap.stats_fta AS SIGNED) AS fta,
  CAST(snap.stats_3gm AS SIGNED) AS tgm, CAST(snap.stats_3ga AS SIGNED) AS tga,
  CAST(snap.stats_orb AS SIGNED) AS orb, CAST(snap.stats_reb AS SIGNED) AS reb,
  CAST(snap.stats_ast AS SIGNED) AS ast, CAST(snap.stats_stl AS SIGNED) AS stl,
  CAST(snap.stats_blk AS SIGNED) AS blk, CAST(snap.stats_tvr AS SIGNED) AS tvr,
  CAST(snap.stats_pf  AS SIGNED) AS pf,  CAST(snap.stats_pts AS SIGNED) AS pts,
  CAST(COALESCE(snap.r_fga, 0) AS SIGNED) AS r_2ga, CAST(COALESCE(snap.r_fgp, 0) AS SIGNED) AS r_2gp,
  CAST(COALESCE(snap.r_fta, 0) AS SIGNED) AS r_fta, CAST(COALESCE(snap.r_ftp, 0) AS SIGNED) AS r_ftp,
  CAST(COALESCE(snap.r_3ga, 0) AS SIGNED) AS r_3ga, CAST(COALESCE(snap.r_3gp, 0) AS SIGNED) AS r_3gp,
  CAST(COALESCE(snap.r_orb, 0) AS SIGNED) AS r_orb, CAST(COALESCE(snap.r_drb, 0) AS SIGNED) AS r_drb,
  CAST(COALESCE(snap.r_ast, 0) AS SIGNED) AS r_ast, CAST(COALESCE(snap.r_stl, 0) AS SIGNED) AS r_stl,
  CAST(COALESCE(snap.r_blk, 0) AS SIGNED) AS r_blk, CAST(COALESCE(snap.r_tvr,  0) AS SIGNED) AS r_tvr,
  CAST(COALESCE(snap.oo, 0) AS SIGNED) AS r_oo, CAST(COALESCE(snap.r_drive_off, 0) AS SIGNED) AS r_drive_off,
  CAST(COALESCE(snap.po, 0) AS SIGNED) AS r_po, CAST(COALESCE(snap.r_trans_off, 0) AS SIGNED) AS r_trans_off,
  CAST(COALESCE(snap.od, 0) AS SIGNED) AS r_od, CAST(COALESCE(snap.dd, 0) AS SIGNED) AS r_dd,
  CAST(COALESCE(snap.pd, 0) AS SIGNED) AS r_pd, CAST(COALESCE(snap.td, 0) AS SIGNED) AS r_td,
  CAST(COALESCE(CASE snap.cy
    WHEN 1 THEN snap.salary_yr1 WHEN 2 THEN snap.salary_yr2 WHEN 3 THEN snap.salary_yr3
    WHEN 4 THEN snap.salary_yr4 WHEN 5 THEN snap.salary_yr5 WHEN 6 THEN snap.salary_yr6
    ELSE 0 END, 0) AS SIGNED) AS salary,
  CAST(COALESCE(snap.talent, 0) AS SIGNED) AS talent,
  CAST(COALESCE(snap.skill, 0) AS SIGNED) AS skill,
  CAST(COALESCE(snap.intangibles, 0) AS SIGNED) AS intangibles,
  CAST(COALESCE(snap.talent + snap.skill + snap.intangibles, 0) AS SIGNED) AS tsi_sum,
  CAST(COALESCE(snap.clutch, 0) AS SIGNED) AS clutch,
  CAST(COALESCE(snap.consistency, 0) AS SIGNED) AS consistency,
  CAST(COALESCE(snap.age, 0) AS SIGNED) AS age,
  CAST(COALESCE(snap.peak, 0) AS SIGNED) AS peak,
  CAST(COALESCE(snap.salary_yr1, 0) AS SIGNED) AS salary_yr1, CAST(COALESCE(snap.salary_yr2, 0) AS SIGNED) AS salary_yr2,
  CAST(COALESCE(snap.salary_yr3, 0) AS SIGNED) AS salary_yr3, CAST(COALESCE(snap.salary_yr4, 0) AS SIGNED) AS salary_yr4,
  CAST(COALESCE(snap.salary_yr5, 0) AS SIGNED) AS salary_yr5, CAST(COALESCE(snap.salary_yr6, 0) AS SIGNED) AS salary_yr6,
  CAST(snap.phantom_games AS SIGNED) AS phantom_games
FROM (
  SELECT s.*, ROW_NUMBER() OVER (
    PARTITION BY s.pid, s.season_year
    ORDER BY (s.snapshot_phase IN ('post-preseason', 'pre-preseason', 'training-camp', 'pre-training-camp', 'post-training-camp') OR s.snapshot_phase LIKE 'preseason-%') ASC,
             (s.snapshot_phase IN ('heat', 'pre-heat', 'post-heat') OR s.snapshot_phase LIKE 'heat-%') ASC,
      s.stats_gm DESC,
      CASE s.snapshot_phase
        WHEN 'playoffs' THEN 0 WHEN 'end-of-season' THEN 1 WHEN 'finals' THEN 2
        WHEN 'post-heat' THEN 3 WHEN 'heat-finals' THEN 4 WHEN 'heat-end' THEN 5
        WHEN 'conf-finals-gm4-7' THEN 6 WHEN 'conf-finals-gm1-3' THEN 7
        WHEN 'playoffs-rd2-gm4-7' THEN 8 WHEN 'playoffs-rd2-gm1-3' THEN 9
        WHEN 'playoffs-rd1-gm4-7' THEN 10 WHEN 'playoffs-rd1-gm1-3' THEN 11
        WHEN 'heat-wb' THEN 12 WHEN 'heat-lb' THEN 13 ELSE 99
      END ASC, s.id DESC
  ) AS rn FROM ibl_plr_snapshots s WHERE s.stats_gm > 0 AND s.snapshot_phase <> 'preseason' AND s.snapshot_phase NOT LIKE 'offseason%'
) snap
LEFT JOIN ibl_franchise_seasons fs
  ON snap.teamid = fs.franchise_id AND snap.season_year = fs.season_ending_year
WHERE snap.rn = 1;

-- ============================================================
-- Non-admin user for phase-gating E2E tests:
-- Created at CI runtime by the "Create regular (non-admin) test user"
-- step in .github/actions/setup-docker-e2e/action.yml.
-- Credentials read from IBL_TEST_USER_REGULAR / IBL_TEST_PASS_REGULAR
-- (defaults: 'ci-e2e-regular' / 'e2e-regular-pass'). The password
-- default is kept ≤20 chars because the login form has maxlength=20
-- (see YourAccountView.php) — longer defaults get silently truncated
-- by Playwright's fill() and login fails.
-- roles_mask=0, no ibl_team_info row — exercises the authenticated
-- non-admin "no franchise" code path.
-- ============================================================

-- ============================================================
-- Read-module interaction coverage seed (PR: read-module-interaction-coverage)
-- Deterministic fixtures for tightened filter/sort/tab/replay E2E tests.
-- ============================================================

-- OneOnOneGame replay (one-on-one-game.spec.ts) — table starts empty.
-- Columns match OneOnOneGameRepository::getGameById(): gameid, playbyplay,
-- winner, loser, winscore, lossscore, owner. winner/loser are plain name
-- strings rendered verbatim by OneOnOneGameView::renderGameReplay().
INSERT INTO ibl_one_on_one (gameid, playbyplay, winner, loser, winscore, lossscore, owner) VALUES
  (1, '<p>E2E seeded one-on-one replay.</p>', 'Test Player', 'Test Player Two', 21, 15, 'ibl_demo')
ON DUPLICATE KEY UPDATE winner = VALUES(winner);

-- AwardHistory deterministic name-vs-year sort (award-history.spec.ts).
-- Unique award token "E2E Sort Award" isolates exactly two rows so a
-- name-sort (Alpha before Zeta) is observably distinct from a year-sort
-- (2024 Zeta before 2025 Alpha). The pid UPDATE below leaves these non-player
-- names with a NULL pid and they still render, so no ibl_plr rows are required.
INSERT INTO ibl_awards (year, award, name) VALUES
  (2024, 'E2E Sort Award', 'Zeta Award Winner'),
  (2025, 'E2E Sort Award', 'Alpha Award Winner');

-- The seed loads after migrations, so the pid backfill never sees these rows. Set pid here.
UPDATE ibl_awards a
  JOIN (SELECT name, MIN(pid) AS pid FROM ibl_plr GROUP BY name HAVING COUNT(*) = 1) p ON p.name = a.name
   SET a.pid = p.pid
 WHERE a.pid IS NULL;

-- SeasonHighs playoff-window box score (season-highs.spec.ts seasonPhase=Playoffs).
-- Playoff window is {endingYear}-06-01..-06-30 (Season::IBL_PLAYOFF_MONTH=6).
-- A June 2026 row makes the Playoffs stat-leader tables render real data
-- instead of an empty phase. game_type / season_year / calc_* are generated.
INSERT INTO ibl_box_scores (
  `game_date`, pid, name, pos, visitor_teamid, home_teamid, teamid,
  game_of_that_day, game_min, game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
  game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
  `uuid`
) VALUES
  ('2026-06-15', 1, 'Test Player', 'SG', 2, 1, 1,
   1, 38, 9, 16, 6, 7, 4, 8,
   3, 6, 7, 2, 2, 1, 3,
   'b0000000-0000-0000-0000-000000000601'),
  ('2026-06-15', 4, 'Stars Guard', 'PG', 2, 1, 2,
   1, 36, 7, 15, 5, 6, 3, 7,
   2, 5, 9, 3, 3, 0, 2,
   'b0000000-0000-0000-0000-000000000602');

-- College lookup review page (college-lookup-review.spec.ts, draft-class-upload.spec.ts).
-- plr rows reuse ibl_plr pid 2 'Test Player Two' and pid 3 'Retired Legend' seeded
-- above; the spec never approves a valid value on them, so their college stays put.
-- draft_class rows use names no ibl_plr or ibl_draft_class row carries, so an
-- approve writes no player row. Exactly one row is 'pending': the upload spec
-- expects Queued = fixture rows + 1. The <img> suggestion is seeded past the
-- validator on purpose to prove the page escapes model output.
INSERT INTO ibl_college_lookups
  (target_kind, pid, player_name, pos, age, draft_year, status, suggested_college, confidence, source_url)
VALUES
  ('draft_class', 0, 'E2E College Duke', 'PG', 20, 2026, 'suggested', 'Duke', 'high', 'https://example.com/e2e-duke'),
  ('plr', 2, 'Test Player Two', 'PF', NULL, 2023, 'unresolved', NULL, 'low', NULL),
  ('plr', 3, 'Retired Legend', 'C', NULL, 2011, 'suggested', '<img src=x onerror=alert(1)>', 'medium', 'javascript:alert(1)'),
  ('draft_class', 0, 'E2E College Reject', 'SF', 21, 2026, 'suggested', 'Kentucky', 'high', NULL),
  ('draft_class', 0, 'E2E College NoCsrf', 'C', 22, 2026, 'suggested', 'Kansas', 'medium', NULL),
  ('draft_class', 0, 'E2E College Pending', 'SG', 19, 2026, 'pending', NULL, NULL, NULL)
ON DUPLICATE KEY UPDATE
  status = VALUES(status),
  suggested_college = VALUES(suggested_college),
  confidence = VALUES(confidence),
  source_url = VALUES(source_url),
  approved_college = NULL,
  reviewed_at = NULL;
