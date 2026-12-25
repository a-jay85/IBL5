<?php

declare(strict_types=1);

namespace RecordHolders;

use League\League;
use League\LeagueContext;
use RecordHolders\Contracts\RecordHoldersRepositoryInterface;

/**
 * Queries for player-level records: quadruple-doubles, all-star appearances,
 * single-game bests, and season-average bests.
 *
 * @phpstan-import-type PlayerSingleGameRecord from RecordHoldersRepositoryInterface
 * @phpstan-import-type PlayerSeasonRecord from RecordHoldersRepositoryInterface
 * @phpstan-import-type QuadrupleDoubleRecord from RecordHoldersRepositoryInterface
 * @phpstan-import-type AllStarRecord from RecordHoldersRepositoryInterface
 */
final class PlayerRecordRepository extends \Database\BaseMysqliRepository
{
    private const SEASON_YEAR_EXPRESSION = 'bs.season_year';

    /**
     * (game_type, stat) index per stat expression, used as a FORCE INDEX hint.
     * The optimizer otherwise picks idx_gt_rebounds for calc_points. Keys
     * mirror RecordStatDefinitions::STATS expressions.
     */
    private const STAT_INDEXES = [
        'bs.calc_points' => 'idx_gt_points',
        'bs.calc_rebounds' => 'idx_gt_rebounds',
        'bs.game_ast' => 'idx_gt_ast',
        'bs.game_stl' => 'idx_gt_stl',
        'bs.game_blk' => 'idx_gt_blk',
        'bs.game_tov' => 'idx_gt_tov',
        'bs.calc_fg_made' => 'idx_gt_fg_made',
        'bs.game_ftm' => 'idx_gt_ftm',
        'bs.game_3gm' => 'idx_gt_3gm',
    ];

    /** Candidate rows per stat. The outer JOIN to ibl_hist can drop rows, so never shrink it. */
    private const CANDIDATE_LIMIT = 500;

    public function __construct(\mysqli $db, ?LeagueContext $leagueContext = null)
    {
        parent::__construct($db, $leagueContext);
    }

    /**
     * Fetch all quadruple-double performances in regular-season, playoff, and HEAT games.
     *
     * @return list<QuadrupleDoubleRecord>
     */
    public function getQuadrupleDoubles(): array
    {
        $query = "WITH _game_of_day AS " . self::GAME_OF_THAT_DAY_SUBQUERY . ",
            _qd_candidates AS (
                -- Provably-complete candidate prune: every quad-double has >= 2 of
                -- {ast,stl,blk} >= 10, so this UNION is a superset of qualifying rows.
                -- game_type IN (0,1,2,3) = the full domain of the generated column
                -- (a tautology), which lets each leg use its (game_type,<stat>) index
                -- as a range scan instead of a full table scan. UNION (not UNION ALL)
                -- dedups ids so the PK join below cannot fan rows out.
                SELECT id FROM `ibl_box_scores` WHERE game_type IN (0,1,2,3) AND game_ast >= 10
                UNION
                SELECT id FROM `ibl_box_scores` WHERE game_type IN (0,1,2,3) AND game_stl >= 10
                UNION
                SELECT id FROM `ibl_box_scores` WHERE game_type IN (0,1,2,3) AND game_blk >= 10
            )
            SELECT
                bs.pid,
                p.name,
                h.teamid AS teamid,
                h.team AS team_name,
                bs.game_date AS `date`,
                COALESCE(sch.box_id, 0) AS box_id,
                COALESCE(bst.game_of_that_day, 0) AS game_of_that_day,
                CASE WHEN h.teamid = bs.visitor_teamid THEN bs.home_teamid ELSE bs.visitor_teamid END AS oppTid,
                opp.team_name AS opp_team_name,
                bs.calc_points AS points,
                bs.calc_rebounds AS rebounds,
                bs.game_ast AS assists,
                bs.game_stl AS steals,
                bs.game_blk AS blocks
            FROM `ibl_box_scores` bs
            JOIN _qd_candidates c ON c.id = bs.id
            JOIN `ibl_plr` p ON p.pid = bs.pid
            JOIN `ibl_hist` h ON h.pid = bs.pid AND h.year = (" . self::SEASON_YEAR_EXPRESSION . ")
            LEFT JOIN `ibl_schedule` sch ON sch.game_date = bs.game_date
                AND sch.visitor_teamid = bs.visitor_teamid AND sch.home_teamid = bs.home_teamid
            LEFT JOIN _game_of_day bst ON bst.game_date = bs.game_date
                AND bst.visitor_teamid = bs.visitor_teamid AND bst.home_teamid = bs.home_teamid
            LEFT JOIN `ibl_team_info` opp ON opp.teamid = CASE
                WHEN h.teamid = bs.visitor_teamid THEN bs.home_teamid
                ELSE bs.visitor_teamid END
            WHERE (
                (CASE WHEN bs.calc_points >= 10 THEN 1 ELSE 0 END)
                + (CASE WHEN bs.calc_rebounds >= 10 THEN 1 ELSE 0 END)
                + (CASE WHEN bs.game_ast >= 10 THEN 1 ELSE 0 END)
                + (CASE WHEN bs.game_stl >= 10 THEN 1 ELSE 0 END)
                + (CASE WHEN bs.game_blk >= 10 THEN 1 ELSE 0 END)
            ) >= 4
                AND bs.visitor_teamid BETWEEN 1 AND " . League::MAX_REAL_TEAMID . "
                AND bs.home_teamid BETWEEN 1 AND " . League::MAX_REAL_TEAMID . "
            ORDER BY bs.game_date ASC, bs.id ASC";

        $rows = $this->fetchAll($query);

        /** @var list<QuadrupleDoubleRecord> $records */
        $records = [];
        foreach ($rows as $row) {
            /** @var array{pid: int, name: string, teamid: int, team_name: string, date: string, box_id: int, game_of_that_day: int, oppTid: int, opp_team_name: string, points: int, rebounds: int, assists: int, steals: int, blocks: int} $row */
            $records[] = [
                'pid' => $row['pid'],
                'name' => $row['name'],
                'teamid' => $row['teamid'],
                'team_name' => $row['team_name'],
                'date' => $row['date'],
                'box_id' => $row['box_id'],
                'game_of_that_day' => $row['game_of_that_day'],
                'oppTid' => $row['oppTid'],
                'opp_team_name' => $row['opp_team_name'],
                'points' => $row['points'],
                'rebounds' => $row['rebounds'],
                'assists' => $row['assists'],
                'steals' => $row['steals'],
                'blocks' => $row['blocks'],
            ];
        }

        return $records;
    }

    /**
     * Fetch top-N players by all-star game appearances.
     *
     * @return list<AllStarRecord>
     */
    public function getMostAllStarAppearances(): array
    {
        // Two players of one name can hold one award in one year; a name counts it once.
        $query = "SELECT a.name, h.pid, COUNT(*) AS appearances
            FROM (SELECT DISTINCT year, award, name FROM `ibl_awards`) a
            LEFT JOIN (SELECT DISTINCT pid, name FROM `ibl_hist`) h ON h.name = a.name
            WHERE a.award LIKE '%Conference All-Star'
            GROUP BY a.name, h.pid
            ORDER BY appearances DESC, a.name ASC
            LIMIT 5";

        $rows = $this->fetchAll($query);

        /** @var list<AllStarRecord> $records */
        $records = [];
        foreach ($rows as $row) {
            /** @var array{name: string, pid: int|null, appearances: int} $row */
            $records[] = [
                'name' => $row['name'],
                'pid' => $row['pid'] !== null ? (int) $row['pid'] : null,
                'appearances' => $row['appearances'],
            ];
        }

        return $records;
    }

    /**
     * Fetch top-5 single-game records for each stat expression in one batched query.
     *
     * @param array<string, string> $statExpressions
     * @return array<string, list<PlayerSingleGameRecord>>
     */
    public function getTopPlayerSingleGameBatch(array $statExpressions, string $dateFilter): array
    {
        if ($statExpressions === []) {
            return [];
        }

        $thresholds = $this->fetchCandidateThresholds($statExpressions, $dateFilter);
        $unions = [];
        $params = [];
        foreach ($statExpressions as $label => $expression) {
            $candidate = self::buildCandidateQuery($expression, $dateFilter, $thresholds[$label] ?? null);
            array_push($params, ...$candidate['params']);
            $safeLabel = str_replace("'", "''", $label);
            $unions[] = "(SELECT
                    '" . $safeLabel . "' AS stat_type,
                    cand.pid,
                    p.name,
                    h.teamid AS teamid,
                    h.team AS team_name,
                    cand.game_date AS `date`,
                    COALESCE(sch.box_id, 0) AS box_id,
                    COALESCE(bst.game_of_that_day, 0) AS game_of_that_day,
                    CASE WHEN h.teamid = cand.visitor_teamid THEN cand.home_teamid ELSE cand.visitor_teamid END AS oppTid,
                    opp.team_name AS opp_team_name,
                    cand.value
                FROM (
                    " . $candidate['sql'] . "
                ) cand
                JOIN `ibl_plr` p ON p.pid = cand.pid
                JOIN `ibl_hist` h ON h.pid = cand.pid AND h.year = cand.season_year
                LEFT JOIN `ibl_schedule` sch ON sch.game_date = cand.game_date
                    AND sch.visitor_teamid = cand.visitor_teamid AND sch.home_teamid = cand.home_teamid
                LEFT JOIN _game_of_day bst ON bst.game_date = cand.game_date
                    AND bst.visitor_teamid = cand.visitor_teamid AND bst.home_teamid = cand.home_teamid
                LEFT JOIN `ibl_team_info` opp ON opp.teamid = CASE
                    WHEN h.teamid = cand.visitor_teamid THEN cand.home_teamid
                    ELSE cand.visitor_teamid END
                ORDER BY cand.value DESC, cand.game_date ASC, cand.pid ASC
                LIMIT 5)";
        }

        // CTE materializes game_of_that_day lookup once instead of per UNION ALL branch
        $cte = "WITH _game_of_day AS " . self::GAME_OF_THAT_DAY_SUBQUERY . "\n";
        $query = $cte . implode("\nUNION ALL\n", $unions);
        $rows = $this->fetchAll($query, str_repeat('i', count($params)), ...$params);

        /** @var array<string, list<PlayerSingleGameRecord>> $results */
        $results = [];
        foreach (array_keys($statExpressions) as $label) {
            $results[$label] = [];
        }

        // Same UNION ALL DECIMAL-promotion hazard as
        // TeamRecordRepository::getTopTeamSingleGameBatch(): the merged column
        // type depends on which stat expressions are in the batch, so never
        // trust the driver to hand these back as int.
        foreach ($rows as $row) {
            /** @var array{stat_type: string, pid: int|string, name: string, teamid: int|string, team_name: string, date: string, box_id: int|string, game_of_that_day: int|string, oppTid: int|string, opp_team_name: string, value: int|string} $row */
            $label = $row['stat_type'];
            $results[$label][] = [
                'pid' => (int) $row['pid'],
                'name' => $row['name'],
                'teamid' => (int) $row['teamid'],
                'team_name' => $row['team_name'],
                'date' => $row['date'],
                'box_id' => (int) $row['box_id'],
                'game_of_that_day' => (int) $row['game_of_that_day'],
                'oppTid' => (int) $row['oppTid'],
                'opp_team_name' => $row['opp_team_name'],
                'value' => (int) $row['value'],
            ];
        }

        return $results;
    }

    /**
     * Value at row CANDIDATE_LIMIT of each stat's DESC order, one round trip.
     * Null when fewer rows match or that row's value is NULL; the caller then
     * skips the cut, which keeps the old full-scan result.
     *
     * @param array<string, string> $statExpressions
     * @return array<string, int|null>
     */
    private function fetchCandidateThresholds(array $statExpressions, string $dateFilter): array
    {
        $branches = [];
        foreach ($statExpressions as $label => $expression) {
            $safeLabel = str_replace("'", "''", $label);
            $branches[] = "(SELECT '" . $safeLabel . "' AS stat_type, (
                    SELECT " . $expression . "
                    FROM `ibl_box_scores` bs" . self::indexHint($expression) . "
                    " . self::candidateWhere($dateFilter) . "
                    ORDER BY " . $expression . " DESC
                    LIMIT 1 OFFSET " . (self::CANDIDATE_LIMIT - 1) . "
                ) AS threshold)";
        }

        $thresholds = [];
        foreach ($this->fetchAll(implode("\nUNION ALL\n", $branches)) as $row) {
            /** @var array{stat_type: string, threshold?: int|string|null} $row */
            $value = $row['threshold'] ?? null;
            $thresholds[$row['stat_type']] = $value === null ? null : (int) $value;
        }

        return $thresholds;
    }

    /**
     * Inner candidate query for one stat: top CANDIDATE_LIMIT rows by value
     * DESC, game_date ASC, id ASC. A non-null threshold adds `<expr> >= ?`.
     * The `>=` keeps every row tied at the cut, so the LIMIT tiebreak sees the
     * same leading rows as the unfiltered query.
     *
     * @return array{sql: string, params: list<int>}
     */
    private static function buildCandidateQuery(string $expression, string $dateFilter, ?int $threshold): array
    {
        $thresholdClause = '';
        $params = [];
        if ($threshold !== null) {
            $thresholdClause = "\n                    AND " . $expression . ' >= ?';
            $params[] = $threshold;
        }

        // $expression and $dateFilter come from RecordStatDefinitions constants, never user input.
        // The chain starts with a variable so the SQL-concatenation rule sees a fragment, not a statement.
        $select = "SELECT
                    bs.pid,
                    bs.game_date,
                    bs.visitor_teamid,
                    bs.home_teamid,
                    (" . self::SEASON_YEAR_EXPRESSION . ") AS season_year,
                    ";
        $sql = $select . $expression . " AS value
                FROM `ibl_box_scores` bs" . self::indexHint($expression) . "
                " . self::candidateWhere($dateFilter) . $thresholdClause . "
                ORDER BY " . $expression . " DESC, bs.game_date ASC, bs.id ASC
                LIMIT " . self::CANDIDATE_LIMIT;

        return ['sql' => $sql, 'params' => $params];
    }

    private static function candidateWhere(string $dateFilter): string
    {
        // @phpstan-ignore ibl.sqlStringConcatenation ($dateFilter is a RecordStatDefinitions::DATE_FILTERS constant, never user input)
        return "WHERE " . $dateFilter . "
                    AND bs.visitor_teamid BETWEEN 1 AND " . League::MAX_REAL_TEAMID . "
                    AND bs.home_teamid BETWEEN 1 AND " . League::MAX_REAL_TEAMID;
    }

    private static function indexHint(string $expression): string
    {
        $index = self::STAT_INDEXES[$expression] ?? null;

        return $index === null ? '' : ' FORCE INDEX (`' . $index . '`)';
    }

    /**
     * Fetch top-5 season average records for each stat column in one batched query.
     *
     * @param array<string, array{statColumn: string, gamesColumn: string}> $statColumns
     * @return array<string, list<PlayerSeasonRecord>>
     */
    public function getTopSeasonAverageBatch(array $statColumns, int $minGames = 50): array
    {
        if ($statColumns === []) {
            return [];
        }

        $unions = [];
        foreach ($statColumns as $label => $columns) {
            $safeColumn = preg_replace('/[^a-zA-Z0-9_]/', '', $columns['statColumn']);
            $safeGames = preg_replace('/[^a-zA-Z0-9_]/', '', $columns['gamesColumn']);
            if ($safeColumn === null || $safeColumn === '' || $safeGames === null || $safeGames === '') {
                continue;
            }
            $safeLabel = str_replace("'", "''", $label);
            $unions[] = "(SELECT
                    '" . $safeLabel . "' AS stat_type,
                    h.pid,
                    h.name,
                    h.teamid,
                    h.team,
                    h.year,
                    ROUND(h." . $safeColumn . " / h." . $safeGames . ", 1) AS value
                FROM `ibl_hist` h
                WHERE h." . $safeGames . " >= " . $minGames . "
                    AND h.teamid BETWEEN 1 AND " . League::MAX_REAL_TEAMID . "
                ORDER BY value DESC, h.year ASC, h.pid ASC
                LIMIT 5)";
        }

        if ($unions === []) {
            return [];
        }

        $query = implode("\nUNION ALL\n", $unions);
        $rows = $this->fetchAll($query);

        /** @var array<string, list<PlayerSeasonRecord>> $results */
        $results = [];
        foreach (array_keys($statColumns) as $label) {
            $results[$label] = [];
        }

        foreach ($rows as $row) {
            /** @var array{stat_type: string, pid: int, name: string, teamid: int, team: string, year: int, value: float} $row */
            $label = $row['stat_type'];
            $results[$label][] = [
                'pid' => $row['pid'],
                'name' => $row['name'],
                'teamid' => $row['teamid'],
                'team' => $row['team'],
                'year' => $row['year'],
                'value' => $row['value'],
            ];
        }

        return $results;
    }
}
