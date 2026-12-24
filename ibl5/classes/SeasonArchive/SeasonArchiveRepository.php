<?php

declare(strict_types=1);

namespace SeasonArchive;

use Database\BaseMysqliRepository;
use League\League;
use League\LeagueContext;
use Repositories\TeamAwardSql;
use SeasonArchive\Contracts\SeasonArchiveRepositoryInterface;

/**
 * SeasonArchiveRepository - Data access layer for season archive
 *
 * Retrieves awards, playoff results, team awards, HEAT standings,
 * GM history, and team colors from the database.
 *
 * @phpstan-import-type AwardRow from \SeasonArchive\Contracts\SeasonArchiveRepositoryInterface
 * @phpstan-import-type PlayoffRow from \SeasonArchive\Contracts\SeasonArchiveRepositoryInterface
 * @phpstan-import-type TeamAwardRow from \SeasonArchive\Contracts\SeasonArchiveRepositoryInterface
 * @phpstan-import-type GmAwardWithTeamRow from \SeasonArchive\Contracts\SeasonArchiveRepositoryInterface
 * @phpstan-import-type GmTenureWithTeamRow from \SeasonArchive\Contracts\SeasonArchiveRepositoryInterface
 * @phpstan-import-type HeatWinLossRow from \SeasonArchive\Contracts\SeasonArchiveRepositoryInterface
 *
 * @see SeasonArchiveRepositoryInterface For the interface contract
 * @see \Database\BaseMysqliRepository For base class documentation
 */
class SeasonArchiveRepository extends BaseMysqliRepository implements SeasonArchiveRepositoryInterface
{
    public function __construct(\mysqli $db, ?LeagueContext $leagueContext = null)
    {
        parent::__construct($db, $leagueContext);
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getAllSeasonYears()
     */
    public function getAllSeasonYears(): array
    {
        $rows = $this->fetchAll(
            // @phpstan-ignore ibl.orderByMissingTiebreaker (DISTINCT year is the whole select list, so year alone is a total order)
            "SELECT DISTINCT year FROM `ibl_awards` WHERE year > 1 ORDER BY year ASC"
        );

        $years = [];
        foreach ($rows as $row) {
            /** @var array{year: int} $row */
            $years[] = $row['year'];
        }

        return $years;
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getAwardsByYear()
     */
    public function getAwardsByYear(int $year): array
    {
        /** @var list<AwardRow> */
        return $this->fetchAll(
            // Two players of one name can hold one award in one year; a name is listed once.
            "SELECT year, award, name, MIN(table_id) AS table_id FROM `ibl_awards` WHERE year = ? GROUP BY year, award, name ORDER BY award ASC, table_id ASC",
            "i",
            $year
        );
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getPlayoffResultsByYear()
     */
    public function getPlayoffResultsByYear(int $year): array
    {
        /** @var list<PlayoffRow> */
        return $this->fetchAll(
            // @phpstan-ignore ibl.orderByMissingTiebreaker (year is fixed by WHERE; a team wins at most one series per round, so round + winner is unique)
            "SELECT year, round, winner, loser, winner_games, loser_games FROM vw_playoff_series_results WHERE year = ? ORDER BY round ASC, winner ASC",
            "i",
            $year
        );
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getTeamAwardsByYear()
     */
    public function getTeamAwardsByYear(int $year, int $heatYear): array
    {
        /** @var list<TeamAwardRow> */
        return $this->fetchAll(
            self::buildTeamAwardsByYearQuery(),
            "iiiss",
            $year,
            $year,
            $year,
            sprintf('%04d-01-01', $heatYear),
            sprintf('%04d-01-01', $heatYear + 1)
        );
    }

    /**
     * Inlined team awards query with year predicate pushed into each UNION branch.
     *
     * Uses window functions instead of correlated subqueries.
     */
    private static function buildTeamAwardsByYearQuery(): string
    {
        return "SELECT year, name, award, id
            FROM `ibl_team_awards`
            WHERE year = ?

            UNION ALL

            SELECT ranked.year, ranked.name, 'IBL Champions' AS award, 0 AS id
            FROM (
                SELECT
                    psr.year,
                    psr.winner AS name,
                    psr.round,
                    MAX(psr.round) OVER (PARTITION BY psr.year) AS max_round,
                    COUNT(*) OVER (PARTITION BY psr.year, psr.round) AS series_in_round
                FROM vw_playoff_series_results psr
                WHERE psr.year = ?
            ) ranked
            WHERE ranked.round = ranked.max_round AND ranked.series_in_round = 1

            UNION ALL

            SELECT ranked.year, ranked.name, ranked.award, 0 AS id
            FROM (
                SELECT
                    psr.year AS year,
                    psr.winner AS name,
                    CONCAT(lc.conference, ' Conference Champions') AS award,
                    COUNT(*) OVER (PARTITION BY psr.year, lc.conference) AS series_in_conf
                " . TeamAwardSql::CONFERENCE_CHAMPION_JOIN . "
                WHERE psr.round = 3
                  AND psr.year = ?
                  AND psr.winner_games >= NULLIF(CAST(SUBSTRING_INDEX(lc.playoff_round3_format, ' ', 1) AS UNSIGNED), 0)
            ) ranked
            WHERE ranked.series_in_conf = 1

            UNION ALL

            SELECT hc.year, ti.team_name AS name, 'IBL HEAT Champions' AS award, 0 AS id
            FROM (
                " . TeamAwardSql::HEAT_WINNER_SUBSELECT . " AND bst.game_date >= ? AND bst.game_date < ?
            ) hc
            JOIN `ibl_team_info` ti ON ti.teamid = hc.winner_tid
            WHERE hc.rn = 1

            ORDER BY " . TeamAwardSql::AWARD_HIERARCHY_CASE . ", award ASC, name ASC, id ASC";
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getAllGmAwardsWithTeams()
     */
    public function getAllGmAwardsWithTeams(): array
    {
        /** @var list<GmAwardWithTeamRow> */
        return $this->fetchAll(
            "SELECT ga.year, ga.award, ga.name AS gm_display_name, ti.team_name, ga.table_id
            FROM `ibl_gm_awards` ga
            JOIN `ibl_gm_tenures` gt ON ga.name = gt.gm_display_name
                AND ga.year >= gt.start_season_year
                AND (gt.end_season_year IS NULL OR ga.year <= gt.end_season_year)
            JOIN `ibl_team_info` ti ON gt.franchise_id = ti.teamid
            ORDER BY ga.year ASC, ga.table_id ASC, gt.id ASC"
        );
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getAllGmTenuresWithTeams()
     */
    public function getAllGmTenuresWithTeams(): array
    {
        /** @var list<GmTenureWithTeamRow> */
        return $this->fetchAll(
            "SELECT gt.gm_display_name, gt.start_season_year, gt.end_season_year, ti.team_name
            FROM `ibl_gm_tenures` gt
            JOIN `ibl_team_info` ti ON gt.franchise_id = ti.teamid
            ORDER BY gt.start_season_year ASC, gt.id ASC"
        );
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getHeatWinLossByYear()
     */
    public function getHeatWinLossByYear(int $heatYear): array
    {
        /** @var list<HeatWinLossRow> */
        return $this->fetchAll(
            "SELECT hwl.year, hwl.currentname, hwl.namethatyear, hwl.wins, hwl.losses
            FROM `ibl_heat_win_loss` hwl
            JOIN `ibl_team_info` ti ON ti.team_name = hwl.currentname
            WHERE hwl.year = ?
                AND ti.teamid BETWEEN 1 AND " . League::MAX_REAL_TEAMID . "
            ORDER BY hwl.wins DESC, hwl.losses ASC, ti.teamid ASC",
            "i",
            $heatYear
        );
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getTeamColors()
     */
    public function getTeamColors(): array
    {
        $rows = $this->fetchAllRealTeams(\TeamOrderBy::TeamId);

        $colors = [];
        foreach ($rows as $row) {
            /** @var array{teamid: int, team_name: string, color1: string, color2: string} $row */
            $colors[$row['team_name']] = [
                'color1' => $row['color1'],
                'color2' => $row['color2'],
                'teamid' => $row['teamid'],
            ];
        }

        return $colors;
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getTeamColorsByYear()
     */
    public function getTeamColorsByYear(): array
    {
        $rows = $this->fetchAll(
            "SELECT fs.season_ending_year, fs.franchise_id AS teamid, fs.team_name,
                    COALESCE(NULLIF(eb.color1, ''), ti.color1) AS color1,
                    COALESCE(NULLIF(eb.color2, ''), ti.color2) AS color2
            FROM `ibl_franchise_seasons` fs
            JOIN `ibl_team_info` ti ON ti.teamid = fs.franchise_id
            LEFT JOIN `ibl_franchise_era_branding` eb
                   ON eb.franchise_id = fs.franchise_id
                  AND eb.team_city COLLATE utf8mb4_unicode_ci = fs.team_city
                  AND eb.team_name COLLATE utf8mb4_unicode_ci = fs.team_name
            WHERE fs.franchise_id BETWEEN 1 AND " . League::MAX_REAL_TEAMID
        );

        $byYear = [];
        foreach ($rows as $row) {
            /** @var array{season_ending_year: int, teamid: int, team_name: string, color1: string, color2: string} $row */
            $byYear[$row['season_ending_year']][$row['team_name']] = [
                'color1' => $row['color1'],
                'color2' => $row['color2'],
                'teamid' => $row['teamid'],
            ];
        }

        return $byYear;
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getPlayerIdsByNames()
     */
    public function getPlayerIdsByNames(array $names): array
    {
        $rows = $this->fetchAllInList(
            "SELECT pid, name FROM `ibl_plr` WHERE name IN ({IN})",
            's',
            $names
        );

        /** @var array<string, int> $map */
        $map = [];
        foreach ($rows as $row) {
            $name = is_string($row['name']) ? $row['name'] : '';
            $pid = is_int($row['pid']) ? $row['pid'] : 0;
            $map[$name] = $pid;
        }

        return $map;
    }

    /**
     * @see SeasonArchiveRepositoryInterface::getTeamConferences()
     */
    public function getTeamConferences(): array
    {
        $rows = $this->fetchAll(
            "SELECT team_name, conference FROM `ibl_standings` WHERE conference <> ''"
        );

        $map = [];
        foreach ($rows as $row) {
            /** @var array{team_name: string, conference: string} $row */
            $map[$row['team_name']] = $row['conference'];
        }

        return $map;
    }
}
