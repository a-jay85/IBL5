<?php

declare(strict_types=1);

namespace Repositories;

use Settings\SettingName;

/**
 * The one copy of the career-totals query, shared by Compare Players and the player stats API.
 *
 * @phpstan-type CareerTotalsRow array{car_gm: int, car_min: int, car_fgm: int, car_fga: int, car_ftm: int, car_fta: int, car_3gm: int, car_3ga: int, car_orb: int, car_drb: int, car_reb: int, car_ast: int, car_stl: int, car_tvr: int, car_blk: int, car_pf: int, car_pts: int}
 *
 * @phpstan-require-extends \Database\BaseMysqliRepository
 */
trait CareerTotalsQuery
{
    /**
     * Career totals from finished seasons in `ibl_hist`.
     *
     * The stored `ibl_plr.car_*` columns are corrupt for some players, so callers show these totals instead.
     * Nothing fills `ibl_olympics_hist`, so callers check isOlympicsContext() first and keep the stored values there.
     *
     * Only seasons before `Current Season Ending Year` count. That setting moves on at the rollover
     * to the next season, not when the last game ends. So the row leaves out the season in progress,
     * and it still leaves out the just-finished season during Draft and Free Agency. That season
     * joins the row when the setting advances.
     *
     * RefreshIblHistStep puts a HEAT or training-camp line in `ibl_hist` when a player-season has no
     * other row. Those are not career games, so a season counts only when `ibl_plr_snapshots` holds
     * a regular-season or playoff row with games. The phase lists are copied from
     * RefreshIblHistStep::SELECT_SQL, and PhaseRankOrderConsistencyTest pins them.
     *
     * @return CareerTotalsRow
     * @throws \RuntimeException when the setting is missing or is not a four-digit year
     */
    private function fetchCareerTotals(int $pid): array
    {
        /** @var CareerTotalsRow|null $totals */
        $totals = $this->fetchOne(
            "SELECT
                CAST(COALESCE(SUM(h.games), 0) AS SIGNED) AS car_gm,
                CAST(COALESCE(SUM(h.minutes), 0) AS SIGNED) AS car_min,
                CAST(COALESCE(SUM(h.fgm), 0) AS SIGNED) AS car_fgm,
                CAST(COALESCE(SUM(h.fga), 0) AS SIGNED) AS car_fga,
                CAST(COALESCE(SUM(h.ftm), 0) AS SIGNED) AS car_ftm,
                CAST(COALESCE(SUM(h.fta), 0) AS SIGNED) AS car_fta,
                CAST(COALESCE(SUM(h.tgm), 0) AS SIGNED) AS car_3gm,
                CAST(COALESCE(SUM(h.tga), 0) AS SIGNED) AS car_3ga,
                CAST(COALESCE(SUM(h.orb), 0) AS SIGNED) AS car_orb,
                CAST(COALESCE(SUM(h.reb - h.orb), 0) AS SIGNED) AS car_drb,
                CAST(COALESCE(SUM(h.reb), 0) AS SIGNED) AS car_reb,
                CAST(COALESCE(SUM(h.ast), 0) AS SIGNED) AS car_ast,
                CAST(COALESCE(SUM(h.stl), 0) AS SIGNED) AS car_stl,
                CAST(COALESCE(SUM(h.tvr), 0) AS SIGNED) AS car_tvr,
                CAST(COALESCE(SUM(h.blk), 0) AS SIGNED) AS car_blk,
                CAST(COALESCE(SUM(h.pf), 0) AS SIGNED) AS car_pf,
                CAST(COALESCE(SUM(h.pts), 0) AS SIGNED) AS car_pts
            FROM `ibl_settings` s
            LEFT JOIN `ibl_hist` h
                ON h.pid = ? AND h.year < CAST(s.setting_value AS SIGNED)
                AND EXISTS (
                    SELECT 1 FROM `ibl_plr_snapshots` snap
                    WHERE snap.pid = h.pid AND snap.season_year = h.year
                        AND snap.stats_gm > 0 AND snap.snapshot_phase <> 'preseason' AND snap.snapshot_phase NOT LIKE 'offseason%'
                        AND NOT (snap.snapshot_phase IN ('post-preseason', 'pre-preseason', 'training-camp', 'pre-training-camp', 'post-training-camp') OR snap.snapshot_phase LIKE 'preseason-%')
                        AND NOT (snap.snapshot_phase IN ('heat', 'pre-heat', 'post-heat') OR snap.snapshot_phase LIKE 'heat-%')
                )
            WHERE s.setting_key = ? AND s.league = 'ibl' AND s.setting_value REGEXP '^[0-9]{4}$'
            GROUP BY s.setting_key, s.league",
            "is",
            $pid,
            SettingName::CurrentSeasonEndingYear->value
        );

        if ($totals === null) {
            throw new \RuntimeException('Current Season Ending Year setting is missing or is not a four-digit year; career totals not computed');
        }

        return $totals;
    }
}
