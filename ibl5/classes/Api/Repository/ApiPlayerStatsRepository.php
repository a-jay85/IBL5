<?php

declare(strict_types=1);

namespace Api\Repository;

use BasketballStats\StatsFormatter;
use Repositories\CareerTotalsQuery;

/**
 * @phpstan-import-type CareerTotalsRow from CareerTotalsQuery
 * @phpstan-type CareerStatsRow array{player_uuid: string, pid: int, name: string, career_games: int, career_minutes: int, career_points: int|float, career_rebounds: int, career_assists: int, career_steals: int, career_blocks: int, ppg_career: string|float|null, rpg_career: string|float|null, apg_career: string|float|null, fg_pct_career: string|float|null, ft_pct_career: string|float|null, three_pt_pct_career: string|float|null, playoff_minutes: int, draft_year: int|null, draft_round: int|null, draft_pick: int|null, drafted_by_team: string|null, draft_team_id: int|null, ...<string, mixed>}
 * @phpstan-type SeasonHistoryRow array{player_uuid: string, pid: int, name: string, year: int, teamid: int, team: string, team_uuid: string|null, team_city: string|null, team_name: string|null, games: int, minutes: int, fgm: int, fga: int, ftm: int, fta: int, tgm: int, tga: int, orb: int, reb: int, ast: int, stl: int, blk: int, tvr: int, pf: int, pts: int, salary: int, ...<string, mixed>}
 */
class ApiPlayerStatsRepository extends \Database\BaseMysqliRepository
{
    use CareerTotalsQuery;

    /**
     * Get career stats for a player by UUID.
     *
     * The view still reads the stored `ibl_plr.car_*` columns, which are corrupt for some players.
     * Its 13 career numbers are replaced here with the totals Compare Players shows. The ids, name,
     * playoff minutes, draft fields and timestamps come from the view.
     *
     * @return CareerStatsRow|null
     */
    public function getCareerStats(string $playerUuid): ?array
    {
        /** @var CareerStatsRow|null $row */
        $row = $this->fetchOne(
            'SELECT v.*, dt.teamid AS draft_team_id
             FROM vw_player_career_stats v
             LEFT JOIN `ibl_team_info` dt ON v.drafted_by_team = dt.team_name
             WHERE v.player_uuid = ?',
            's',
            $playerUuid
        );

        // Same rule as Compare Players: nothing fills ibl_olympics_hist, so keep the stored values.
        if ($row === null || $this->isOlympicsContext()) {
            return $row;
        }

        return [...$row, ...self::careerNumbers($this->fetchCareerTotals($row['pid']))];
    }

    /**
     * Career totals under the view's column names, with the view's rounding and null rules.
     *
     * @param CareerTotalsRow $totals
     * @return array{career_games: int, career_minutes: int, career_points: int, career_rebounds: int, career_assists: int, career_steals: int, career_blocks: int, ppg_career: string|null, rpg_career: string|null, apg_career: string|null, fg_pct_career: string|null, ft_pct_career: string|null, three_pt_pct_career: string|null}
     */
    private static function careerNumbers(array $totals): array
    {
        return [
            'career_games' => $totals['car_gm'],
            'career_minutes' => $totals['car_min'],
            'career_points' => $totals['car_pts'],
            'career_rebounds' => $totals['car_reb'],
            'career_assists' => $totals['car_ast'],
            'career_steals' => $totals['car_stl'],
            'career_blocks' => $totals['car_blk'],
            'ppg_career' => self::ratio($totals['car_pts'], $totals['car_gm'], 1),
            'rpg_career' => self::ratio($totals['car_reb'], $totals['car_gm'], 1),
            'apg_career' => self::ratio($totals['car_ast'], $totals['car_gm'], 1),
            'fg_pct_career' => self::ratio($totals['car_fgm'], $totals['car_fga'], 3),
            'ft_pct_career' => self::ratio($totals['car_ftm'], $totals['car_fta'], 3),
            'three_pt_pct_career' => self::ratio($totals['car_3gm'], $totals['car_3ga'], 3),
        ];
    }

    /**
     * ROUND(a / NULLIF(b, 0), n) as mysqli returns it: a DECIMAL string, or null when b is 0.
     */
    private static function ratio(int $numerator, int $denominator, int $decimals): ?string
    {
        if ($denominator === 0) {
            return null;
        }

        return StatsFormatter::formatPercentageWithDecimals($numerator, $denominator, $decimals);
    }

    /**
     * Get season-by-season history for a player by UUID.
     *
     * @return list<SeasonHistoryRow>
     */
    public function getSeasonHistory(string $playerUuid): array
    {
        /** @var list<SeasonHistoryRow> */
        return $this->fetchAll(
            'SELECT h.*, p.uuid AS player_uuid, t.uuid AS team_uuid, t.team_city, t.team_name
             FROM `ibl_hist` h
             JOIN `ibl_plr` p ON h.pid = p.pid
             LEFT JOIN `ibl_team_info` t ON h.teamid = t.teamid
             WHERE p.uuid = ?
             ORDER BY h.year DESC, h.pid ASC',
            's',
            $playerUuid
        );
    }
}
