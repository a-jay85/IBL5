<?php

declare(strict_types=1);

namespace League;

use Database\BaseMysqliRepository;
use Repositories\PlayerTeamJoinQuery;
use Season\Season;

/**
 * League - IBL league-wide operations and queries
 *
 * Extends BaseMysqliRepository for standardized database access.
 * Provides league configuration, voting candidates, and team operations.
 *
 * @see BaseMysqliRepository For base class documentation and error codes
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 */
class League extends BaseMysqliRepository
{
    use PlayerTeamJoinQuery;

    const CONFERENCE_NAMES = array('Eastern', 'Western');
    const DIVISION_NAMES = array('Atlantic', 'Central', 'Midwest', 'Pacific');

    const EASTERN_CONFERENCE_TEAMIDS = array(1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 22, 25, 27);
    const WESTERN_CONFERENCE_TEAMIDS = array(6, 13, 14, 15, 16, 17, 18, 19, 20, 21, 23, 24, 26, 28);

    /** One `?` per team id in a conference constant (14 each). */
    private const CONFERENCE_TID_PLACEHOLDERS = '?,?,?,?,?,?,?,?,?,?,?,?,?,?';

    const ALL_STAR_BACKCOURT_POSITIONS = "'PG', 'SG'";
    const ALL_STAR_FRONTCOURT_POSITIONS = "'C', 'SF', 'PF'";

    const SOFT_CAP_MAX = 5000;
    const HARD_CAP_MAX = 7000;

    /** Games in a full IBL regular season (per team). */
    const REGULAR_SEASON_GAMES = 82;

    const FREE_AGENTS_TEAMID = 0;
    const FREE_AGENTS_TEAM_NAME = 'Free Agents';
    const MAX_REAL_TEAMID = 28;
    const ROOKIES_TEAMID = 40;
    const SOPHOMORES_TEAMID = 41;
    const ALL_STAR_AWAY_TEAMID = 50;
    const ALL_STAR_HOME_TEAMID = 51;

    /**
     * Check if a team ID represents a real franchise (not Free Agents, All-Star, Rookies, etc.)
     */
    public static function isRealFranchise(int $teamId): bool
    {
        return $teamId >= 1 && $teamId <= self::MAX_REAL_TEAMID;
    }

    /**
     * Constructor - inherits from BaseMysqliRepository
     *
     * @param \mysqli $db Active mysqli connection
     * @throws \RuntimeException If connection is invalid (error code 1002)
     */
    private string $league;

    public function __construct(\mysqli $db, ?LeagueContext $leagueContext = null)
    {
        parent::__construct($db, $leagueContext);
        $this->league = $leagueContext !== null ? $leagueContext->getCurrentLeague() : LeagueContext::LEAGUE_IBL;
    }

    /**
     * Get sim length in days from settings
     * 
     * @return int Sim length in days
     */
    public function getSimLengthInDays(): int
    {
        /** @var array{setting_value: string}|null $result */
        $result = $this->fetchOne(
            "SELECT setting_value FROM `ibl_settings` WHERE setting_key = ? AND league = ? LIMIT 1",
            "ss",
            "Sim Length in Days",
            $this->league
        );

        if ($result === null) {
            return 0;
        }

        return (int) $result['setting_value'];
    }

    /**
     * Get All-Star voting candidates for a conference/position
     *
     * @param string $votingCategory Voting category (e.g., 'EC-CF', 'WC-CB')
     * @return list<PlayerRow> All matching players
     */
    public function getAllStarCandidatesResult(string $votingCategory): array
    {
        if (strpos($votingCategory, 'EC') !== false) {
            $conferenceTids = self::EASTERN_CONFERENCE_TEAMIDS;
        } else {
            $conferenceTids = self::WESTERN_CONFERENCE_TEAMIDS;
        }

        if (strpos($votingCategory, 'CF') !== false) {
            $positions = self::ALL_STAR_FRONTCOURT_POSITIONS;
        } else {
            $positions = self::ALL_STAR_BACKCOURT_POSITIONS;
        }

        if (count($conferenceTids) !== 14) {
            throw new \LogicException('Conference constant must hold 14 team ids');
        }

        // $positions (fixed position-list constant) is a class constant, never user input.
        // The conference team ids are bound, one placeholder each.
        $query = "SELECT p.*, t.team_name AS teamname, t.team_city, t.color1, t.color2
        FROM `ibl_plr` p
        " . $this->playerTeamInnerJoin() . "
        WHERE p.pos IN (" . $positions . ")
          AND p.teamid IN (" . self::CONFERENCE_TID_PLACEHOLDERS . ")
          AND p.retired = 0
          AND p.stats_gm > '14'
        ORDER BY p.name, p.pid ASC";

        /** @var list<PlayerRow> */
        return $this->fetchAll($query, str_repeat('i', 14), ...$conferenceTids);
    }

    /**
     * Get all injured players
     *
     * @return list<PlayerRow> All injured players
     */
    public function getInjuredPlayersResult(): array
    {
        /** @var list<PlayerRow> */
        return $this->fetchAll(
            "SELECT *
            FROM `ibl_plr`
            WHERE injured > 0
              AND retired = 0
            ORDER BY ordinal ASC, pid ASC"
        );
    }

    /**
     * Offseason waiver add list: players with no team and no next-season salary,
     * plus waived players. A player still on a roster signs through free agency,
     * even when the contract is ending.
     *
     * @param Season $season Current season
     * @return list<PlayerRow> All free agent players
     */
    public function getFreeAgentsResult(Season $season): array
    {
        /** @var list<PlayerRow> */
        return $this->fetchAll(
            "SELECT *
            FROM `ibl_plr`
            WHERE retired = 0
              AND (teamid = 0 OR ordinal > " . JsbConstants::WAIVERS_ORDINAL . ")
              AND ((CASE COALESCE(cy, 0) + 1
                  WHEN 1 THEN salary_yr1
                  WHEN 2 THEN salary_yr2
                  WHEN 3 THEN salary_yr3
                  WHEN 4 THEN salary_yr4
                  WHEN 5 THEN salary_yr5
                  WHEN 6 THEN salary_yr6
                  ELSE 0
              END = 0) OR (ordinal > " . JsbConstants::WAIVERS_ORDINAL . " AND name != '(no starter)'))
            ORDER BY name ASC, pid ASC"
        );
    }

    /**
     * Get all waived players
     *
     * @return list<PlayerRow> All waived players
     */
    public function getWaivedPlayersResult(): array
    {
        /** @var list<PlayerRow> */
        return $this->fetchAll(
            "SELECT *
            FROM `ibl_plr`
            WHERE ordinal > ?
              AND retired = 0
              AND name != '(no starter)'
            ORDER BY name ASC, pid ASC",
            "i",
            JsbConstants::WAIVERS_ORDINAL
        );
    }

    /**
     * Get MVP award candidates
     *
     * @return list<PlayerRow> All MVP candidates
     */
    public function getMVPCandidatesResult(): array
    {
        /** @var list<PlayerRow> */
        return $this->fetchAll(
            "SELECT p.*, t.team_name AS teamname, t.team_city, t.color1, t.color2
            FROM `ibl_plr` p
            " . $this->playerTeamInnerJoin() . "
            WHERE p.retired = 0
              AND p.stats_gm >= '41'
              AND p.stats_min / p.stats_gm >= '30'
            ORDER BY p.name, p.pid ASC"
        );
    }

    /**
     * Get Sixth Person of the Year award candidates
     *
     * @return list<PlayerRow> All Sixth Person candidates
     */
    public function getSixthPersonOfTheYearCandidatesResult(): array
    {
        /** @var list<PlayerRow> */
        return $this->fetchAll(
            "SELECT p.*, t.team_name AS teamname, t.team_city, t.color1, t.color2
            FROM `ibl_plr` p
            " . $this->playerTeamInnerJoin() . "
            WHERE p.retired = 0
              AND p.stats_min / p.stats_gm >= 15
              AND p.stats_gs / p.stats_gm <= '.5'
              AND p.stats_gm >= '41'
            ORDER BY p.name, p.pid ASC"
        );
    }

    /**
     * Get Rookie of the Year award candidates
     *
     * @return list<PlayerRow> All Rookie of the Year candidates
     */
    public function getRookieOfTheYearCandidatesResult(): array
    {
        /** @var list<PlayerRow> */
        return $this->fetchAll(
            "SELECT p.*, t.team_name AS teamname, t.team_city, t.color1, t.color2
            FROM `ibl_plr` p
            " . $this->playerTeamInnerJoin() . "
            WHERE p.retired = 0
              AND p.exp = '1'
              AND p.stats_gm >= '41'
            ORDER BY p.name, p.pid ASC"
        );
    }

    /**
     * Get GM of the Year award candidates
     *
     * @return array<int, array<string, mixed>> All GM candidates
     */
    public function getGMOfTheYearCandidatesResult(): array
    {
        return $this->fetchAll(
            "SELECT owner_name, team_city, team_name
            FROM `ibl_team_info`
            WHERE teamid BETWEEN 1 AND ?
            ORDER BY owner_name, teamid ASC",
            "i",
            self::MAX_REAL_TEAMID
        );
    }

    /**
     * Get all teams
     *
     * @return array<int, array<string, mixed>> All teams except free agents
     */
    public function getAllTeamsResult(): array
    {
        return $this->fetchAll(
            "SELECT *
            FROM `ibl_team_info`
            WHERE teamid BETWEEN 1 AND ?
            ORDER BY teamid ASC",
            "i",
            self::MAX_REAL_TEAMID
        );
    }
}