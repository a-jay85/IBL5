-- Olympics standings stored games back as 0 for every team. Recompute it from wins and losses
-- with the same formula as OlympicsFlatStandingsUpdater. Safe to run again.
-- destructive-migration[update-no-where,down-file-missing]: conf_gb and div_gb are derived from wins and losses and rebuilt on every updater run, so no source data is lost.
UPDATE ibl_olympics_standings s
JOIN (
    SELECT
        r.teamid,
        r.division,
        r.half_games,
        FIRST_VALUE(r.half_games) OVER (
            PARTITION BY r.conference
            ORDER BY r.win_pct DESC, r.w DESC, r.l ASC, r.teamid ASC
        ) AS conf_lead,
        FIRST_VALUE(r.half_games) OVER (
            PARTITION BY r.division
            ORDER BY r.win_pct DESC, r.w DESC, r.l ASC, r.teamid ASC
        ) AS div_lead
    FROM (
        SELECT
            t.teamid,
            t.conference,
            t.division,
            t.w,
            t.l,
            (t.w - t.l) / 2 AS half_games,
            IF(t.w + t.l > 0, t.w / (t.w + t.l), 0) AS win_pct
        FROM (
            SELECT
                teamid,
                COALESCE(conference, '') AS conference,
                COALESCE(division, '') AS division,
                CAST(COALESCE(wins, 0) AS SIGNED) AS w,
                CAST(COALESCE(losses, 0) AS SIGNED) AS l
            FROM ibl_olympics_standings
        ) t
    ) r
) g ON g.teamid = s.teamid
SET s.conf_gb = g.conf_lead - g.half_games,
    s.div_gb = IF(g.division = '', g.conf_lead, g.div_lead) - g.half_games;
