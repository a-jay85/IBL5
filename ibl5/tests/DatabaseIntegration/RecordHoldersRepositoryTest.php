<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use RecordHolders\RecordHoldersRepository;
use RecordHolders\RecordStatDefinitions;
use Updater\Steps\RefreshTeamSeasonRecordsStep;

#[Group('database')]
class RecordHoldersRepositoryTest extends DatabaseTestCase
{
    private RecordHoldersRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new RecordHoldersRepository($this->db);
    }

    // --- Quadruple Doubles ---

    public function testGetQuadrupleDoublesReturnsArrayStructure(): void
    {
        $result = $this->repo->getQuadrupleDoubles();

        self::assertIsArray($result);
        // If production DB has quad doubles, verify structure; otherwise empty is fine
        if ($result !== []) {
            $first = $result[0];
            self::assertArrayHasKey('pid', $first);
            self::assertArrayHasKey('name', $first);
            self::assertArrayHasKey('points', $first);
            self::assertArrayHasKey('rebounds', $first);
            self::assertArrayHasKey('assists', $first);
        }
    }

    public function testGetQuadrupleDoublesFindsQualifyingGame(): void
    {
        $pid = 200090401;
        $this->insertTestPlayer($pid, 'QuadDouble Test');

        // Snapshot row for season year 2098 (Jan date → season_year = 2098)
        $this->insertHistRow($pid, 'QuadDouble Test', 2098);

        // calc_points = 7*2 + 3 + 2*3 = 23 ≥ 10 ✓
        // calc_rebounds = 5 + 5 = 10 ≥ 10 ✓
        // gameAST = 10 ≥ 10 ✓
        // gameSTL = 10 ≥ 10 ✓  → 4 categories ≥ 10
        $this->insertPlayerBoxscoreRow(
            '2098-01-15', $pid, 'QuadDouble Test', 'PG', 2, 1, 1,
            minutes: 40,
            points2m: 7, points2a: 14,
            ftm: 3, fta: 4,
            points3m: 2, points3a: 5,
            orb: 5, drb: 5,
            ast: 10, stl: 10, blk: 10,
            tov: 2, pf: 2,
        );

        $result = $this->repo->getQuadrupleDoubles();

        $matches = array_filter(
            $result,
            static fn (array $r): bool => $r['pid'] === $pid && $r['date'] === '2098-01-15',
        );
        self::assertCount(1, $matches, 'quad-double must appear once — guards against UNION ALL join fan-out');

        $match = array_values($matches)[0];
        self::assertSame('QuadDouble Test', $match['name']);
        self::assertGreaterThanOrEqual(10, $match['rebounds']);
        self::assertGreaterThanOrEqual(10, $match['assists']);
        self::assertGreaterThanOrEqual(10, $match['steals']);
        self::assertGreaterThanOrEqual(10, $match['blocks']);
    }

    public function testGetQuadrupleDoublesReturnedWithoutAssists(): void
    {
        // A quad-double whose assists are BELOW 10 — the candidate CTE must still
        // capture the row via the steals/blocks legs, proving the UNION superset
        // is complete even when the assists leg misses.
        $pid = 200090411;
        $this->insertTestPlayer($pid, 'NoAssist QD');
        $this->insertHistRow($pid, 'NoAssist QD', 2098);

        // calc_points = 6*2 + 4 + 2*3 = 22 ≥ 10 ✓; calc_rebounds = 5 + 5 = 10 ✓;
        // ast 5 < 10; stl 10 ≥ 10 ✓; blk 10 ≥ 10 ✓ → 4 categories ≥ 10.
        $this->insertPlayerBoxscoreRow(
            '2098-01-20', $pid, 'NoAssist QD', 'C', 2, 1, 1,
            points2m: 6, orb: 5, drb: 5, ast: 5, stl: 10, blk: 10,
        );

        $result = $this->repo->getQuadrupleDoubles();

        $matches = array_filter(
            $result,
            static fn (array $r): bool => $r['pid'] === $pid && $r['date'] === '2098-01-20',
        );
        self::assertCount(1, $matches, 'quad-double without the assists leg must still be returned');
    }

    public function testGetQuadrupleDoublesExcludesThreeOfFiveWithRareStat(): void
    {
        // A CTE candidate (ast ≥ 10 puts it in the assists leg) that is only a
        // TRIPLE double — the 4-of-5 WHERE must still exclude it, proving the
        // candidate prune does not relax the qualifying filter.
        $pid = 200090412;
        $this->insertTestPlayer($pid, 'TripleOnly QD');
        $this->insertHistRow($pid, 'TripleOnly QD', 2098);

        // points 22 ✓; rebounds 10 ✓; ast 12 ✓; stl 3 < 10; blk 1 < 10 → only 3.
        $this->insertPlayerBoxscoreRow(
            '2098-01-21', $pid, 'TripleOnly QD', 'PG', 2, 1, 1,
            points2m: 6, orb: 5, drb: 5, ast: 12, stl: 3, blk: 1,
        );

        $result = $this->repo->getQuadrupleDoubles();

        $matches = array_filter(
            $result,
            static fn (array $r): bool => $r['pid'] === $pid && $r['date'] === '2098-01-21',
        );
        self::assertCount(0, $matches, 'triple-double candidate must not pass the 4-of-5 filter');
    }

    public function testGetQuadrupleDoublesDropsRowMissingHistSnapshot(): void
    {
        // A genuine quad-double whose player has NO ibl_hist snapshot for the
        // season — the inner JOIN on ibl_hist must drop it.
        $pid = 200090413;
        $this->insertTestPlayer($pid, 'NoHist QD');
        // deliberately NO insertHistRow — the season snapshot is absent

        $this->insertPlayerBoxscoreRow(
            '2098-01-22', $pid, 'NoHist QD', 'PF', 2, 1, 1,
            points2m: 7, orb: 5, drb: 5, ast: 10, stl: 10, blk: 10,
        );

        $result = $this->repo->getQuadrupleDoubles();

        $matches = array_filter(
            $result,
            static fn (array $r): bool => $r['pid'] === $pid && $r['date'] === '2098-01-22',
        );
        self::assertCount(0, $matches, 'quad-double without a hist snapshot must be dropped by the inner join');
    }

    public function testGetQuadrupleDoublesExcludesNonRealTeam(): void
    {
        // A quad-double in a game involving a non-real team (Rookies, id 40 >
        // MAX_REAL_TEAMID) — the team-id BETWEEN filter must exclude it.
        $pid = 200090414;
        $this->insertTestPlayer($pid, 'NonReal QD');
        $this->insertHistRow($pid, 'NonReal QD', 2098);

        $this->insertPlayerBoxscoreRow(
            '2098-01-23', $pid, 'NonReal QD', 'SF', 2, 40, 2,
            points2m: 7, orb: 5, drb: 5, ast: 10, stl: 10, blk: 10,
        );

        $result = $this->repo->getQuadrupleDoubles();

        $matches = array_filter(
            $result,
            static fn (array $r): bool => $r['pid'] === $pid && $r['date'] === '2098-01-23',
        );
        self::assertCount(0, $matches, 'quad-double in a non-real-team game must be excluded');
    }

    public function testGetQuadrupleDoublesOrdersByGameDateAsc(): void
    {
        // Two quad-doubles for the same player; insert the LATER date first so a
        // dropped ORDER BY would surface. Both dates map to season_year 2098.
        $pid = 200090415;
        $this->insertTestPlayer($pid, 'Ordered QD');
        $this->insertHistRow($pid, 'Ordered QD', 2098);

        $this->insertPlayerBoxscoreRow(
            '2098-03-20', $pid, 'Ordered QD', 'PG', 2, 1, 1,
            points2m: 7, orb: 5, drb: 5, ast: 10, stl: 10, blk: 10,
        );
        $this->insertPlayerBoxscoreRow(
            '2098-01-10', $pid, 'Ordered QD', 'PG', 2, 1, 1,
            points2m: 7, orb: 5, drb: 5, ast: 10, stl: 10, blk: 10,
        );

        $result = $this->repo->getQuadrupleDoubles();

        $dates = array_values(array_map(
            static fn (array $r): string => $r['date'],
            array_filter($result, static fn (array $r): bool => $r['pid'] === $pid),
        ));

        self::assertSame(
            ['2098-01-10', '2098-03-20'],
            $dates,
            'quad-doubles must be returned ordered by game_date ASC',
        );
    }

    // --- All-Star Appearances ---

    public function testGetMostAllStarAppearancesReturnsRows(): void
    {
        // Insert unique all-star awards
        $this->insertRow('ibl_awards', ['year' => 2096, 'award' => 'Eastern Conference All-Star', 'name' => 'AllStar Test']);
        $this->insertRow('ibl_awards', ['year' => 2097, 'award' => 'Eastern Conference All-Star', 'name' => 'AllStar Test']);
        $this->insertRow('ibl_awards', ['year' => 2098, 'award' => 'Eastern Conference All-Star', 'name' => 'AllStar Test']);

        $result = $this->repo->getMostAllStarAppearances();

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('name', $first);
        self::assertArrayHasKey('appearances', $first);
        self::assertGreaterThanOrEqual(1, $first['appearances']);
    }

    public function testMostAllStarAppearancesSplitsSharedNameByPid(): void
    {
        $this->insertTestPlayer(200010401, 'AllStar Twin');
        $this->insertTestPlayer(200010402, 'AllStar Twin');
        // 30 and 29 rows put both players in the top 5 of any seed.
        for ($year = 2060; $year < 2090; $year++) {
            $this->insertAwardRow('AllStar Twin', 'Eastern Conference All-Star', $year, 200010401);
            if ($year > 2060) {
                $this->insertAwardRow('AllStar Twin', 'Western Conference All-Star', $year, 200010402);
            }
        }

        $counts = [];
        foreach ($this->repo->getMostAllStarAppearances() as $row) {
            if ($row['name'] === 'AllStar Twin') {
                $counts[] = [$row['pid'], $row['appearances']];
            }
        }

        self::assertSame([[200010401, 30], [200010402, 29]], $counts);
    }

    // --- Team Half Scores ---

    public function testGetTopTeamHalfScoreFirstHalfDesc(): void
    {
        $this->insertTeamBoxscoreRow('2098-01-15', 'Metros', 1, 2, 1);

        $result = $this->repo->getTopTeamHalfScore('first', 'DESC');

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('teamid', $first);
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('value', $first);
        self::assertGreaterThan(0, $first['value']);
    }

    public function testGetTopTeamHalfScoreSecondHalfAsc(): void
    {
        $this->insertTeamBoxscoreRow('2098-01-15', 'Metros', 1, 2, 1);

        $result = $this->repo->getTopTeamHalfScore('second', 'ASC');

        self::assertNotSame([], $result);
        self::assertArrayHasKey('value', $result[0]);
    }

    // --- Largest Margin of Victory ---

    public function testGetLargestMarginOfVictoryReturnsRows(): void
    {
        // Insert team boxscores with different scores → non-zero margin
        $this->insertTeamBoxscoreRow('2098-01-15', 'Metros', 1, 2, 1);
        $this->insertTeamBoxscoreRow('2098-01-15', 'Sharks', 1, 2, 1);

        $result = $this->repo->getLargestMarginOfVictory('1=1');

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('winner_name', $first);
        self::assertArrayHasKey('loser_name', $first);
        self::assertArrayHasKey('margin', $first);
        self::assertGreaterThan(0, $first['margin']);
    }

    // --- Best/Worst Season Record ---

    public function testGetBestWorstSeasonRecordDesc(): void
    {
        $this->insertTeamBoxscoreRow('2098-01-15', 'Metros', 1, 2, 1);
        $this->insertTeamBoxscoreRow('2098-01-15', 'Sharks', 1, 2, 1);
        (new RefreshTeamSeasonRecordsStep($this->db))->rebuildWithinCurrentTransaction();

        $result = $this->repo->getBestWorstSeasonRecord('DESC');

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('year', $first);
        self::assertArrayHasKey('wins', $first);
        self::assertArrayHasKey('losses', $first);
    }

    public function testGetBestWorstSeasonRecordAsc(): void
    {
        $this->insertTeamBoxscoreRow('2098-01-15', 'Metros', 1, 2, 1);
        $this->insertTeamBoxscoreRow('2098-01-15', 'Sharks', 1, 2, 1);
        (new RefreshTeamSeasonRecordsStep($this->db))->rebuildWithinCurrentTransaction();

        $result = $this->repo->getBestWorstSeasonRecord('ASC');

        self::assertNotSame([], $result);
    }

    // --- Longest Streak ---

    /**
     * Insert team boxscore pair (both team entries) for a single game.
     *
     * @param string $visitorName Row name for the visitor entry. The default 'Sharks' has no
     *     ibl_team_info row in the test DB (teamid 2 is 'Stars'), so tests that join
     *     ibl_team_info by name must pass 'Stars'.
     */
    private function insertGamePair(string $date, int $homeScore, int $visitorScore, string $visitorName = 'Sharks'): void
    {
        $homeQ = (int) ($homeScore / 4);
        $visitorQ = (int) ($visitorScore / 4);

        foreach (['Metros', $visitorName] as $name) {
            $this->insertRow('ibl_box_scores_teams', [
                'game_date' => $date,
                'name' => $name,
                'game_of_that_day' => 1,
                'visitor_teamid' => 2,
                'home_teamid' => 1,
                'attendance' => 10000,
                'capacity' => 15000,
                'visitor_wins' => 0,
                'visitor_losses' => 0,
                'home_wins' => 0,
                'home_losses' => 0,
                'visitor_q1_points' => $visitorQ,
                'visitor_q2_points' => $visitorQ,
                'visitor_q3_points' => $visitorQ,
                'visitor_q4_points' => $visitorScore - 3 * $visitorQ,
                'visitor_ot_points' => 0,
                'home_q1_points' => $homeQ,
                'home_q2_points' => $homeQ,
                'home_q3_points' => $homeQ,
                'home_q4_points' => $homeScore - 3 * $homeQ,
                'home_ot_points' => 0,
                'game_2gm' => 30,
                'game_2ga' => 60,
                'game_ftm' => 15,
                'game_fta' => 20,
                'game_3gm' => 8,
                'game_3ga' => 22,
                'game_orb' => 10,
                'game_drb' => 30,
                'game_ast' => 20,
                'game_stl' => 8,
                'game_tov' => 12,
                'game_blk' => 5,
                'game_pf' => 18,
            ]);
        }
    }

    public function testGetLongestStreakWinning(): void
    {
        // Metros (home=1) win 3 consecutive games
        $this->insertGamePair('2098-01-15', 104, 80);
        $this->insertGamePair('2098-01-16', 110, 85);
        $this->insertGamePair('2098-01-17', 100, 90);

        $result = $this->repo->getLongestStreak('winning');

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('streak', $first);
        self::assertGreaterThanOrEqual(3, $first['streak']);
    }

    public function testGetLongestStreakLosing(): void
    {
        // Sharks (visitor=2) lose 3 consecutive games
        $this->insertGamePair('2098-01-15', 104, 80);
        $this->insertGamePair('2098-01-16', 110, 85);
        $this->insertGamePair('2098-01-17', 100, 90);

        $result = $this->repo->getLongestStreak('losing');

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('streak', $first);
        self::assertGreaterThanOrEqual(3, $first['streak']);
    }

    // --- Best/Worst Season Start ---

    public function testGetBestWorstSeasonStartBest(): void
    {
        $this->insertGamePair('2098-01-15', 120, 40);
        $this->insertGamePair('2098-01-16', 120, 40);
        $this->insertGamePair('2098-01-17', 120, 40);

        $result = $this->repo->getBestWorstSeasonStart('best');

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('wins', $first);
        self::assertGreaterThanOrEqual(3, $first['wins']);
    }

    public function testGetBestWorstSeasonStartWorst(): void
    {
        $this->insertGamePair('2098-01-15', 120, 40);
        $this->insertGamePair('2098-01-16', 120, 40);
        $this->insertGamePair('2098-01-17', 120, 40);

        $result = $this->repo->getBestWorstSeasonStart('worst');

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('losses', $first);
        self::assertGreaterThanOrEqual(3, $first['losses']);
    }

    // --- Player Single Game Batch ---

    public function testGetTopPlayerSingleGameBatchReturnsGroupedResults(): void
    {
        $pid = 200090402;
        $this->insertTestPlayer($pid, 'BatchPlayer Test');

        $this->insertHistRow($pid, 'BatchPlayer Test', 2098);

        $this->insertPlayerBoxscoreRow(
            '2098-01-15', $pid, 'BatchPlayer Test', 'PG', 2, 1, 1,
            minutes: 35, ast: 8, stl: 3,
        );

        $result = $this->repo->getTopPlayerSingleGameBatch(
            ['Points' => 'bs.calc_points', 'Assists' => 'bs.game_ast'],
            '1=1'
        );

        self::assertArrayHasKey('Points', $result);
        self::assertArrayHasKey('Assists', $result);
        self::assertNotSame([], $result['Points']);
        self::assertNotSame([], $result['Assists']);

        $pointsRecord = $result['Points'][0];
        self::assertArrayHasKey('pid', $pointsRecord);
        self::assertArrayHasKey('name', $pointsRecord);
        self::assertArrayHasKey('value', $pointsRecord);
    }

    public function testEveryRecordStatExpressionExecutesAgainstSchema(): void
    {
        $pid = 200090600;
        $this->insertTestPlayer($pid, 'StatDefs Test');
        $this->insertHistRow($pid, 'StatDefs Test', 2098);
        $this->insertPlayerBoxscoreRow('2098-01-15', $pid, 'StatDefs Test', 'PG', 2, 1, 1, minutes: 35);

        $expressions = [];
        foreach (RecordStatDefinitions::STATS as $definition) {
            $expressions[$definition['recordLabel']] = $definition['expression'];
        }

        $result = $this->repo->getTopPlayerSingleGameBatch($expressions, '1=1');

        foreach (array_keys($expressions) as $label) {
            self::assertArrayHasKey($label, $result);
            self::assertNotSame([], $result[$label], $label);
        }
    }

    public function testEveryRecordDateFilterExecutesAgainstSchema(): void
    {
        $expressions = [];
        foreach (RecordStatDefinitions::STATS as $definition) {
            $expressions[$definition['recordLabel']] = $definition['expression'];
        }

        foreach (RecordStatDefinitions::DATE_FILTERS as $gameType => $filter) {
            $result = $this->repo->getTopPlayerSingleGameBatch($expressions, $filter);
            self::assertSame([], array_diff_key($result, $expressions), $gameType);
        }
    }

    public function testGetTopPlayerSingleGameBatchOrdersDescAndCapsAtFive(): void
    {
        // 6 players with distinct calc_points (70..65); LIMIT 5 must drop the lowest.
        // calc_points = game_2gm * 2 + game_ftm + game_3gm * 3.
        $players = [
            [200090510, 35, 0], // 70
            [200090511, 34, 1], // 69
            [200090512, 34, 0], // 68
            [200090513, 33, 1], // 67
            [200090514, 33, 0], // 66
            [200090515, 32, 1], // 65 -> dropped
        ];
        foreach ($players as [$pid, $twos, $fts]) {
            $name = 'Pts' . $pid; // varchar(16): keep <= 16 chars
            $this->insertTestPlayer($pid, $name);
            $this->insertHistRow($pid, $name, 2099);
            $this->insertPlayerBoxscoreRow(
                '2099-03-03', $pid, $name, 'PG', 2, 1, 1,
                points2m: $twos, ftm: $fts, points3m: 0,
            );
        }

        $result = $this->repo->getTopPlayerSingleGameBatch(
            ['Most Points in a Single Game' => 'bs.calc_points'],
            "bs.game_date = '2099-03-03' AND bs.game_type = 1"
        );

        $records = $result['Most Points in a Single Game'];
        self::assertCount(5, $records);
        self::assertSame(200090510, $records[0]['pid']);
        self::assertSame(
            [70, 69, 68, 67, 66],
            array_map(static fn (array $r): int => $r['value'], $records),
        );
    }

    public function testGetTopPlayerSingleGameBatchDropsRowsMissingHistSnapshot(): void
    {
        // Player X: highest value but NO ibl_hist snapshot -> dropped by the INNER JOIN.
        $this->insertTestPlayer(200090520, 'NoHist X');
        $this->insertPlayerBoxscoreRow(
            '2099-03-10', 200090520, 'NoHist X', 'PG', 2, 1, 1,
            points2m: 35, ftm: 0, points3m: 0, // 70
        );
        // Player Y: lower value but WITH snapshot -> occupies the slot.
        $this->insertTestPlayer(200090521, 'HasHist Y');
        $this->insertHistRow(200090521, 'HasHist Y', 2099);
        $this->insertPlayerBoxscoreRow(
            '2099-03-10', 200090521, 'HasHist Y', 'PG', 2, 1, 1,
            points2m: 34, ftm: 1, points3m: 0, // 69
        );

        $result = $this->repo->getTopPlayerSingleGameBatch(
            ['Most Points in a Single Game' => 'bs.calc_points'],
            "bs.game_date = '2099-03-10' AND bs.game_type = 1"
        );

        $pids = array_map(
            static fn (array $r): int => (int) $r['pid'],
            $result['Most Points in a Single Game'],
        );
        self::assertNotContains(200090520, $pids);
        self::assertContains(200090521, $pids);
    }

    public function testGetTopPlayerSingleGameBatchExcludesNonRealTeamRows(): void
    {
        // Row on a non-real team (All-Star Away, teamid 50 > MAX_REAL_TEAMID) -> excluded by
        // the guard. Must reference an existing ibl_team_info row (FK fk_boxscore_home); 29
        // does not exist, so 50 is used as a real >MAX_REAL_TEAMID team.
        $this->insertTestPlayer(200090530, 'FakeTeam');
        $this->insertHistRow(200090530, 'FakeTeam', 2099);
        $this->insertPlayerBoxscoreRow(
            '2099-03-12', 200090530, 'FakeTeam', 'PG', 2, 1, 1,
            points2m: 35, ftm: 0, points3m: 0, // 70
            overrides: ['home_teamid' => 50],
        );
        // Real-team row with a lower value.
        $this->insertTestPlayer(200090531, 'RealTeam');
        $this->insertHistRow(200090531, 'RealTeam', 2099);
        $this->insertPlayerBoxscoreRow(
            '2099-03-12', 200090531, 'RealTeam', 'PG', 2, 1, 1,
            points2m: 34, ftm: 1, points3m: 0, // 69
        );

        $result = $this->repo->getTopPlayerSingleGameBatch(
            ['Most Points in a Single Game' => 'bs.calc_points'],
            "bs.game_date = '2099-03-12' AND bs.game_type = 1"
        );

        $pids = array_map(
            static fn (array $r): int => (int) $r['pid'],
            $result['Most Points in a Single Game'],
        );
        self::assertNotContains(200090530, $pids);
        self::assertContains(200090531, $pids);
    }

    public function testGetTopPlayerSingleGameBatchPreservesGameDateTiebreak(): void
    {
        // Same value; earlier game_date must rank first (value DESC, game_date ASC).
        $this->insertTestPlayer(200090540, 'Earlier');
        $this->insertHistRow(200090540, 'Earlier', 2099);
        $this->insertPlayerBoxscoreRow(
            '2099-04-01', 200090540, 'Earlier', 'PG', 2, 1, 1,
            points2m: 35, ftm: 0, points3m: 0, // 70
        );
        $this->insertTestPlayer(200090541, 'Later');
        $this->insertHistRow(200090541, 'Later', 2099);
        $this->insertPlayerBoxscoreRow(
            '2099-04-02', 200090541, 'Later', 'PG', 2, 1, 1,
            points2m: 35, ftm: 0, points3m: 0, // 70
        );

        $result = $this->repo->getTopPlayerSingleGameBatch(
            ['Most Points in a Single Game' => 'bs.calc_points'],
            "bs.game_date IN ('2099-04-01','2099-04-02') AND bs.game_type = 1"
        );

        $pids = array_map(
            static fn (array $r): int => (int) $r['pid'],
            $result['Most Points in a Single Game'],
        );
        self::assertSame([200090540, 200090541], $pids);
    }

    public function testGetTopPlayerSingleGameBatchReturnsFewerThanFiveWhenLimitNotReached(): void
    {
        // Only 3 qualifying rows -> the LIMIT 5 is never reached.
        foreach ([200090550, 200090551, 200090552] as $i => $pid) {
            $name = 'Few ' . $pid;
            $this->insertTestPlayer($pid, $name);
            $this->insertHistRow($pid, $name, 2099);
            $this->insertPlayerBoxscoreRow(
                '2099-04-05', $pid, $name, 'PG', 2, 1, 1,
                points2m: 30 - $i, ftm: 0, points3m: 0,
            );
        }

        $result = $this->repo->getTopPlayerSingleGameBatch(
            ['Most Points in a Single Game' => 'bs.calc_points'],
            "bs.game_date = '2099-04-05' AND bs.game_type = 1"
        );

        self::assertCount(3, $result['Most Points in a Single Game']);
    }

    // --- Team Single Game Batch ---

    public function testGetTopTeamSingleGameBatchReturnsGroupedResults(): void
    {
        $this->insertTeamBoxscoreRow('2098-01-15', 'Metros', 1, 2, 1);

        $result = $this->repo->getTopTeamSingleGameBatch(
            [
                'Points' => ['expression' => 'bs.game_2gm * 2 + bs.game_ftm + bs.game_3gm * 3', 'order' => 'DESC'],
                'Assists' => ['expression' => 'bs.game_ast', 'order' => 'DESC'],
            ],
            '1=1'
        );

        self::assertArrayHasKey('Points', $result);
        self::assertArrayHasKey('Assists', $result);
        self::assertNotSame([], $result['Points']);
    }

    /**
     * Regression: RecordBreakingDetector::formatTeamRecordMessage() declares
     * `int $newValue` under strict_types, so a string `value` is a fatal
     * TypeError that aborts the whole nightly announcement run.
     *
     * A mocked repository cannot reproduce this — the promotion happens inside
     * MySQL. Two UNION ALL branches aliasing source columns of differing
     * integer widths (`calc_points` smallint unsigned vs `game_ast` int) merge
     * to DECIMAL, which mysqlnd returns as a PHP string. One branch alone stays
     * a native int, so the single-stat case above does not catch it.
     */
    public function testGetTopTeamSingleGameBatchReturnsNativeIntsAcrossMixedWidthUnionBranches(): void
    {
        $this->insertTeamBoxscoreRow('2098-01-15', 'Metros', 1, 2, 1);

        $result = $this->repo->getTopTeamSingleGameBatch(
            [
                'team_points' => ['expression' => 'bs.calc_points', 'order' => 'DESC'],
                'team_assists' => ['expression' => 'bs.game_ast', 'order' => 'DESC'],
            ],
            '1=1'
        );

        self::assertNotSame([], $result['team_points']);
        $row = $result['team_points'][0];

        foreach (['teamid', 'box_id', 'game_of_that_day', 'oppTid', 'value'] as $field) {
            self::assertIsInt(
                $row[$field],
                sprintf('%s must be a native int, not a UNION-promoted DECIMAL string', $field),
            );
        }
    }

    /**
     * The player batch is the same UNION ALL shape as the team batch and is one
     * stat-set change away from the same DECIMAL promotion. It happens to
     * return native ints today; this pins that down.
     */
    public function testGetTopPlayerSingleGameBatchReturnsNativeIntsAcrossMixedWidthUnionBranches(): void
    {
        $pid = 200090560;
        $this->insertTestPlayer($pid, 'Union Type Test');
        $this->insertHistRow($pid, 'Union Type Test', 2099);
        $this->insertPlayerBoxscoreRow(
            '2099-04-09', $pid, 'Union Type Test', 'PG', 2, 1, 1,
            points2m: 20, ftm: 0, points3m: 0, ast: 11,
        );

        $result = $this->repo->getTopPlayerSingleGameBatch(
            [
                'points' => 'bs.calc_points',
                'assists' => 'bs.game_ast',
            ],
            "bs.game_date = '2099-04-09' AND bs.game_type = 1"
        );

        self::assertNotSame([], $result['points']);
        $row = $result['points'][0];

        foreach (['pid', 'teamid', 'box_id', 'game_of_that_day', 'oppTid', 'value'] as $field) {
            self::assertIsInt(
                $row[$field],
                sprintf('%s must be a native int, not a UNION-promoted DECIMAL string', $field),
            );
        }
    }

    // --- Top Season Average Batch ---

    public function testGetTopSeasonAverageBatchReturnsRows(): void
    {
        $result = $this->repo->getTopSeasonAverageBatch(
            ['PPG' => ['statColumn' => 'pts', 'gamesColumn' => 'games']],
            minGames: 10
        );

        self::assertArrayHasKey('PPG', $result);
        self::assertNotSame([], $result['PPG']);
        $first = $result['PPG'][0];
        self::assertArrayHasKey('pid', $first);
        self::assertArrayHasKey('name', $first);
        self::assertArrayHasKey('value', $first);
    }

    // --- Most Titles ---

    public function testGetMostTitlesByTypeReturnsRows(): void
    {
        // Insert a unique team award
        $this->insertRow('ibl_team_awards', [
            'year' => 2096,
            'name' => 'Metros',
            'award' => 'Test Title 2096',
        ]);
        $this->insertRow('ibl_team_awards', [
            'year' => 2097,
            'name' => 'Metros',
            'award' => 'Test Title 2097',
        ]);

        $result = $this->repo->getMostTitlesByType('Test Title');

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('count', $first);
        self::assertArrayHasKey('years', $first);
    }

    /**
     * Characterization test for the HEAT-champion branch (branch 3) of
     * getMostTitlesByType. Drives the branch directly with the 'HEAT' pattern
     * (no production caller does — see RecordHoldersService::500/504/508) so the
     * seeded game_type=3 rows actually flow through the relocated query path.
     *
     * GREEN against the inline CTE today; GREEN again after the CTE is relocated
     * to vw_heat_champions (migration 149) — the green-green preservation proof.
     */
    public function testGetMostTitlesByTypeHeatChampionsReadsFromView(): void
    {
        // game_type is a STORED GENERATED column (October month → 3); the
        // helper's default scores make the HOME team win, so Metros (home) is the
        // HEAT champion both years.
        $this->insertTeamBoxscoreRow('2097-10-16', 'HEAT 2097', 1, 9, 1); // home=Metros wins
        $this->insertTeamBoxscoreRow('2098-10-16', 'HEAT 2098', 1, 9, 1); // home=Metros wins

        $result = $this->repo->getMostTitlesByType('HEAT');

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('count', $first);
        self::assertArrayHasKey('years', $first);
        self::assertSame('Metros', $first['team_name']);
        self::assertSame(2, (int) $first['count']);
        self::assertSame('2097, 2098', $first['years']);
    }

    /**
     * Boundary test pinning the ROW_NUMBER tie-break inside the HEAT branch:
     * rn=1 = latest game_date DESC, then smallest game_of_that_day ASC. Seeds
     * three games in one year so a flip of EITHER ordering direction changes the
     * winner — the relocated view must select the same championship game.
     */
    public function testGetMostTitlesByTypeHeatChampionPicksFinalGameWinner(): void
    {
        // All home wins (helper defaults). Same year 2098.
        $this->insertTeamBoxscoreRow('2098-10-10', 'Early', 1, 9, 1);  // earlier date → Metros
        $this->insertTeamBoxscoreRow('2098-10-20', 'Final-g1', 1, 9, 2); // latest date, g1 → Stars (rn=1)
        $this->insertTeamBoxscoreRow('2098-10-20', 'Final-g2', 2, 9, 3); // latest date, g2 → Cougars

        $result = $this->repo->getMostTitlesByType('HEAT');

        // rn=1 = latest date (10-20) then smallest game_of_that_day (1) → Stars.
        $names = array_column($result, 'team_name');
        self::assertContains('Stars', $names);
        self::assertNotContains('Metros', $names, 'earlier-date game must not win (game_date DESC)');
        self::assertNotContains('Cougars', $names, 'higher game_of_that_day must not win (game_of_that_day ASC)');
    }

    // --- Announcement Cache ---

    public function testGetLastAnnouncedDateReturnsNullableString(): void
    {
        $result = $this->repo->getLastAnnouncedDate();

        // Contract: null when no cache entry, else a YYYY-MM-DD date string.
        // Single path-independent assertion so the test is meaningful on any seed.
        self::assertTrue(
            $result === null || preg_match('/^\d{4}-\d{2}-\d{2}$/', $result) === 1,
            'Expected null or a YYYY-MM-DD date string, got: ' . var_export($result, true)
        );
    }

    public function testMarkAnnouncementsProcessedAndRetrieve(): void
    {
        $this->repo->markAnnouncementsProcessed('2098-01-15');

        $result = $this->repo->getLastAnnouncedDate();

        self::assertSame('2098-01-15', $result);
    }

    // --- Unannounced Game Dates ---

    public function testGetUnannouncedGameDatesReturnsDateList(): void
    {
        $pid = 200090410;
        $this->insertTestPlayer($pid, 'UnannouncedTest');

        // Insert sim date range
        $this->insertRow('ibl_sim_dates', [
            'sim' => 90001,
            'start_date' => '2098-01-10',
            'end_date' => '2098-01-20',
        ]);

        // Insert boxscore within the sim date range
        $this->insertPlayerBoxscoreRow(
            '2098-01-15', $pid, 'UnannouncedTest', 'PG', 2, 1, 1,
            overrides: ['uuid' => 'rh-unan-0000-0000-000000000001'],
        );

        $result = $this->repo->getUnannouncedGameDates(null);

        self::assertIsArray($result);
        self::assertContains('2098-01-15', $result);
    }

    public function testGetUnannouncedGameDatesRespectsLastAnnouncedDate(): void
    {
        $this->insertRow('ibl_sim_dates', [
            'sim' => 90002,
            'start_date' => '2098-02-10',
            'end_date' => '2098-02-20',
        ]);

        $pid = 200090403;
        $this->insertTestPlayer($pid, 'Unannounced Test', ['pos' => 'SG', 'ordinal' => 2]);

        $this->insertPlayerBoxscoreRow(
            '2098-02-12', $pid, 'Unannounced Test', 'SG', 2, 1, 1,
            overrides: ['uuid' => 'rh-unan-bs12-0000-000000000001'],
        );
        $this->insertPlayerBoxscoreRow(
            '2098-02-18', $pid, 'Unannounced Test', 'SG', 2, 1, 1,
            overrides: ['uuid' => 'rh-unan-bs18-0000-000000000001'],
        );

        // With last announced = 2098-02-15, only dates after that should be returned
        $result = $this->repo->getUnannouncedGameDates('2098-02-15');

        self::assertNotContains('2098-02-12', $result);
        self::assertContains('2098-02-18', $result);
    }

    // --- Most Playoff Appearances ---

    public function testGetMostPlayoffAppearancesReturnsRows(): void
    {
        // vw_playoff_series_results is a thin pass-through over the
        // materialized ibl_playoff_series_results table — insert directly.
        $this->insertPlayoffSeriesResultRow(9098, 1, 1, 2, 'Metros', 'Sharks', 4, 1);

        $result = $this->repo->getMostPlayoffAppearances();

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('count', $first);
        self::assertArrayHasKey('years', $first);
    }

    // --- ORDER BY tie-breaker coverage ---

    public function testGetQuadrupleDoublesBreaksSameDateTieByBoxScoreId(): void
    {
        // Same date, same player-level stats; the higher pid is inserted first so it
        // gets the lower box-score id. Id order and pid order disagree.
        $this->insertTestPlayer(200091002, 'Tie QD Two');
        $this->insertHistRow(200091002, 'Tie QD Two', 2098);
        $this->insertTestPlayer(200091001, 'Tie QD One');
        $this->insertHistRow(200091001, 'Tie QD One', 2098);

        $idFirst = $this->insertPlayerBoxscoreRow(
            '2098-03-25', 200091002, 'Tie QD Two', 'PG', 2, 1, 1,
            points2m: 7, orb: 5, drb: 5, ast: 10, stl: 10, blk: 10,
        );
        $idSecond = $this->insertPlayerBoxscoreRow(
            '2098-03-25', 200091001, 'Tie QD One', 'PG', 2, 1, 1,
            points2m: 7, orb: 5, drb: 5, ast: 10, stl: 10, blk: 10,
        );
        self::assertLessThan($idSecond, $idFirst);

        $result = $this->repo->getQuadrupleDoubles();

        $pids = array_values(array_map(
            static fn (array $r): int => $r['pid'],
            array_filter(
                $result,
                static fn (array $r): bool => in_array($r['pid'], [200091001, 200091002], true),
            ),
        ));

        self::assertSame(
            [200091002, 200091001],
            $pids,
            'same-date quad-doubles must be ordered by box-score id ASC, not pid',
        );
    }

    public function testGetTopPlayerSingleGameBatchBreaksValueAndDateTieByPid(): void
    {
        // Higher pid inserted first -> lower box-score id, so scan order and pid order disagree.
        foreach ([200091011, 200091010] as $pid) {
            $name = 'PidTie ' . $pid;
            $this->insertTestPlayer($pid, $name);
            $this->insertHistRow($pid, $name, 2099);
            $this->insertPlayerBoxscoreRow(
                '2099-04-10', $pid, $name, 'PG', 2, 1, 1,
                points2m: 35, ftm: 0, points3m: 0, // 70
            );
        }

        $result = $this->repo->getTopPlayerSingleGameBatch(
            ['Most Points in a Single Game' => 'bs.calc_points'],
            "bs.game_date = '2099-04-10' AND bs.game_type = 1"
        );

        $pids = array_map(
            static fn (array $r): int => $r['pid'],
            $result['Most Points in a Single Game'],
        );
        self::assertSame([200091010, 200091011], $pids);
    }

    public function testGetTopPlayerSingleGameBatchGameDateOutranksPid(): void
    {
        // Earlier date must win even though its pid is higher.
        $this->insertTestPlayer(200091021, 'DateFirst');
        $this->insertHistRow(200091021, 'DateFirst', 2099);
        $this->insertPlayerBoxscoreRow(
            '2099-04-11', 200091021, 'DateFirst', 'PG', 2, 1, 1,
            points2m: 35, ftm: 0, points3m: 0, // 70
        );
        $this->insertTestPlayer(200091020, 'DateSecond');
        $this->insertHistRow(200091020, 'DateSecond', 2099);
        $this->insertPlayerBoxscoreRow(
            '2099-04-12', 200091020, 'DateSecond', 'PG', 2, 1, 1,
            points2m: 35, ftm: 0, points3m: 0, // 70
        );

        $result = $this->repo->getTopPlayerSingleGameBatch(
            ['Most Points in a Single Game' => 'bs.calc_points'],
            "bs.game_date IN ('2099-04-11','2099-04-12') AND bs.game_type = 1"
        );

        $pids = array_map(
            static fn (array $r): int => $r['pid'],
            $result['Most Points in a Single Game'],
        );
        self::assertSame([200091021, 200091020], $pids);
    }

    public function testGetTopSeasonAverageBatchBreaksValueTieByYearThenPid(): void
    {
        $years = [200091031 => 2096, 200091030 => 2097, 200091033 => 2095, 200091032 => 2095];
        foreach ($years as $pid => $year) {
            $name = 'AvgTie ' . $pid;
            $this->insertTestPlayer($pid, $name);
            $this->insertHistRow($pid, $name, $year, ['games' => 1, 'pts' => 999]);
        }

        $result = $this->repo->getTopSeasonAverageBatch(
            ['PPG' => ['statColumn' => 'pts', 'gamesColumn' => 'games']],
            minGames: 1,
        );

        self::assertArrayHasKey('PPG', $result);
        $pids = array_values(array_map(
            static fn (array $r): int => $r['pid'],
            array_filter(
                $result['PPG'],
                static fn (array $r): bool => array_key_exists($r['pid'], $years),
            ),
        ));

        self::assertSame([200091032, 200091033, 200091031, 200091030], $pids);
    }

    public function testGetTopSeasonAverageBatchExcludesBelowMinGames(): void
    {
        $this->insertTestPlayer(200091040, 'BelowMin');
        $this->insertHistRow(200091040, 'BelowMin', 2095, ['games' => 1, 'pts' => 999]);

        $result = $this->repo->getTopSeasonAverageBatch(
            ['PPG' => ['statColumn' => 'pts', 'gamesColumn' => 'games']],
            minGames: 2,
        );

        $pids = array_map(
            static fn (array $r): int => $r['pid'],
            $result['PPG'] ?? [],
        );
        self::assertNotContains(200091040, $pids);
    }

    public function testGetTopTeamHalfScoreBreaksValueAndDateTieByBoxScoreId(): void
    {
        // Both teams score 200 in the first half on the same date; Metros has the lower id.
        $this->insertGamePair('2098-02-20', 400, 400, 'Stars');

        $result = $this->repo->getTopTeamHalfScore('first', 'DESC');

        self::assertGreaterThanOrEqual(2, count($result));
        self::assertSame(200, $result[0]['value']);
        self::assertSame(200, $result[1]['value']);
        self::assertSame(
            ['Metros', 'Stars'],
            [$result[0]['team_name'], $result[1]['team_name']],
        );
    }

    public function testGetTopTeamSingleGameBatchBreaksValueAndDateTieByBoxScoreId(): void
    {
        $this->insertGamePair('2098-02-21', 100, 90, 'Stars');

        $result = $this->repo->getTopTeamSingleGameBatch(
            ['Assists' => ['expression' => 'bs.game_ast', 'order' => 'DESC']],
            "bs.game_date = '2098-02-21'"
        );

        self::assertArrayHasKey('Assists', $result);
        self::assertCount(2, $result['Assists']);
        self::assertSame(20, $result['Assists'][0]['value']);
        self::assertSame(20, $result['Assists'][1]['value']);
        self::assertSame(
            ['Metros', 'Stars'],
            [$result['Assists'][0]['team_name'], $result['Assists'][1]['team_name']],
        );
    }

    public function testGetTopTeamSingleGameBatchExcludesRowsOutsideDateFilter(): void
    {
        $this->insertGamePair('2098-02-21', 100, 90, 'Stars');

        $result = $this->repo->getTopTeamSingleGameBatch(
            ['Assists' => ['expression' => 'bs.game_ast', 'order' => 'DESC']],
            "bs.game_date = '2098-02-22'"
        );

        self::assertSame([], $result['Assists'] ?? []);
    }

    public function testGetBestWorstSeasonRecordBreaksPctAndWinsTieByYear(): void
    {
        // Visitor Sharks win 1901 (Metros 0-1); home Metros win 1902 (Sharks 0-1).
        // Both seasons are 0.000 with 0 wins, so only year can order them.
        $this->insertGamePair('1901-01-10', 90, 100);
        $this->insertGamePair('1902-01-10', 100, 90);
        (new RefreshTeamSeasonRecordsStep($this->db))->rebuildWithinCurrentTransaction();

        $result = $this->repo->getBestWorstSeasonRecord('ASC');

        self::assertGreaterThanOrEqual(2, count($result));
        self::assertSame([1901, 1902], [$result[0]['year'], $result[1]['year']]);
        self::assertSame(0, $result[0]['wins']);
        self::assertSame(0, $result[1]['wins']);
    }
}
