<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use Api\Repository\ApiPlayerStatsRepository;
use PHPUnit\Framework\Attributes\DataProvider;

/**
 * Tests ApiPlayerStatsRepository against real MariaDB —
 * career numbers and season history from ibl_hist, other career fields from vw_player_career_stats.
 *
 * The view sums ibl_hist too. getCareerStats() replaces the view's career numbers with its own totals,
 * so the tests of the view's numbers read the view directly.
 */
#[Group('database')]
class ApiPlayerStatsRepositoryTest extends DatabaseTestCase
{
    private const SEASON_2007 = [
        'games' => 70, 'minutes' => 2400, 'fgm' => 500, 'fga' => 1100, 'ftm' => 200, 'fta' => 250,
        'tgm' => 90, 'tga' => 240, 'orb' => 60, 'reb' => 310, 'ast' => 410, 'stl' => 110,
        'tvr' => 150, 'blk' => 30, 'pf' => 170, 'pts' => 1290,
    ];
    private const SEASON_2008 = [
        'games' => 80, 'minutes' => 2800, 'fgm' => 600, 'fga' => 1300, 'ftm' => 300, 'fta' => 360,
        'tgm' => 100, 'tga' => 270, 'orb' => 75, 'reb' => 365, 'ast' => 480, 'stl' => 125,
        'tvr' => 175, 'blk' => 45, 'pf' => 190, 'pts' => 1600,
    ];
    private const CORRUPT_CAREER = [
        'car_gm' => 83, 'car_min' => 1, 'car_fgm' => 81532, 'car_fga' => 1700, 'car_ftm' => 444,
        'car_fta' => 394, 'car_3gm' => 716, 'car_3ga' => 859, 'car_pts' => 164224,
    ];
    /** The averages are strings because mysqli returns DECIMAL columns as strings. */
    private const TWO_SEASON_NUMBERS = [
        'career_games' => 150, 'career_minutes' => 5200, 'career_points' => 2890, 'career_rebounds' => 675,
        'career_assists' => 890, 'career_steals' => 235, 'career_blocks' => 75,
        'ppg_career' => '19.3', 'rpg_career' => '4.5', 'apg_career' => '5.9',
        'fg_pct_career' => '0.458', 'ft_pct_career' => '0.820', 'three_pt_pct_career' => '0.373',
    ];
    private const NO_CAREER = [
        'career_games' => 0, 'career_minutes' => 0, 'career_points' => 0, 'career_rebounds' => 0,
        'career_assists' => 0, 'career_steals' => 0, 'career_blocks' => 0,
        'ppg_career' => null, 'rpg_career' => null, 'apg_career' => null,
        'fg_pct_career' => null, 'ft_pct_career' => null, 'three_pt_pct_career' => null,
    ];

    private ApiPlayerStatsRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new ApiPlayerStatsRepository($this->db);
    }

    // ── getCareerStats ──────────────────────────────────────────

    public function testGetCareerStatsReturnsHistoryTotalsForCorruptCareerColumns(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000085, 'DB Test Career Stats', [
            'uuid' => 'batch7-career-stats-00000085',
            ...self::CORRUPT_CAREER,
            'car_playoff_min' => 777,
            'draftyear' => 2006,
            'draftround' => 1,
            'draftpickno' => 4,
        ]);
        $this->insertPlayedSeason(200000085, 'DB Test Career Stats', 2007, self::SEASON_2007);
        $this->insertPlayedSeason(200000085, 'DB Test Career Stats', 2008, self::SEASON_2008);

        $stats = $this->repo->getCareerStats('batch7-career-stats-00000085');

        self::assertNotNull($stats);
        $this->assertCareerNumbers(self::TWO_SEASON_NUMBERS, $stats);
        self::assertSame('batch7-career-stats-00000085', $stats['player_uuid']);
        self::assertSame(200000085, $stats['pid']);
        self::assertSame('DB Test Career Stats', $stats['name']);
        // No playoff box score exists, so the stored car_playoff_min must not show.
        self::assertSame(0, $stats['playoff_minutes']);
        self::assertSame(2006, $stats['draft_year']);
        self::assertSame(1, $stats['draft_round']);
        self::assertSame(4, $stats['draft_pick']);
        self::assertIsString($stats['updated_at']);
    }

    public function testGetCareerStatsMatchesTheViewWhenStoredTotalsAreRight(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000086, 'DB Test Career Match', [
            'uuid' => 'batch7-career-match-00000086',
            'car_gm' => 150, 'car_min' => 5200, 'car_fgm' => 1100, 'car_fga' => 2400, 'car_ftm' => 500,
            'car_fta' => 610, 'car_3gm' => 190, 'car_3ga' => 510, 'car_orb' => 135, 'car_drb' => 540,
            'car_ast' => 890, 'car_stl' => 235, 'car_blk' => 75,
        ]);
        $this->insertPlayedSeason(200000086, 'DB Test Career Match', 2007, self::SEASON_2007);
        $this->insertPlayedSeason(200000086, 'DB Test Career Match', 2008, self::SEASON_2008);

        $viewRow = $this->viewRow(200000086);

        $stats = $this->repo->getCareerStats('batch7-career-match-00000086');

        // The view and the PHP totals agree on keys, order, types and rounding.
        self::assertSame([...$viewRow, 'draft_team_id' => null], $stats);
    }

    public function testGetCareerStatsReturnsZeroTotalsAndNullAveragesWithoutHistory(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000089, 'DB Test Career Rookie', [
            'uuid' => 'batch7-career-rookie-0000089',
            ...self::CORRUPT_CAREER,
        ]);

        $stats = $this->repo->getCareerStats('batch7-career-rookie-0000089');

        self::assertNotNull($stats);
        $this->assertCareerNumbers(self::NO_CAREER, $stats);
    }

    public function testGetCareerStatsLeavesOutHeatOnlySeasonAndSeasonInProgress(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000090, 'DB Test Career Cutoff', ['uuid' => 'batch7-career-cutoff-0000090']);
        $this->insertPlayedSeason(200000090, 'DB Test Career Cutoff', 2007, self::SEASON_2007);
        $this->insertPlayedSeason(200000090, 'DB Test Career Cutoff', 2008, self::SEASON_2008);
        $this->insertPlayedSeason(200000090, 'DB Test Career Cutoff', 2009, ['games' => 20]);
        $this->insertHistRow(200000090, 'DB Test Career Cutoff', 2006, ['games' => 9]);
        $this->insertSnapshot(200000090, 'DB Test Career Cutoff', 2006, 'post-heat', 9);

        $stats = $this->repo->getCareerStats('batch7-career-cutoff-0000090');

        self::assertNotNull($stats);
        $this->assertCareerNumbers(self::TWO_SEASON_NUMBERS, $stats);
    }

    public function testGetCareerStatsReturnsNullForUnknownUuid(): void
    {
        $result = $this->repo->getCareerStats('nonexistent-uuid-career');

        self::assertNull($result);
    }

    // ── vw_player_career_stats ──────────────────────────────────

    public function testGetCareerStatsReturnsPlayerData(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000285, 'DB Test View Totals', ['uuid' => 'view-totals-200000285']);
        $this->insertPlayedSeason(200000285, 'DB Test View Totals', 2008, ['games' => 60, 'minutes' => 2000]);
        $this->insertPlayedSeason(200000285, 'DB Test View Totals', 2007, ['games' => 40, 'minutes' => 1200]);

        $row = $this->viewRow(200000285);

        self::assertSame('view-totals-200000285', $row['player_uuid']);
        self::assertSame(100, $row['career_games']);
        self::assertSame(3200, $row['career_minutes']);
    }

    public function testGetCareerStatsIncludesCalculatedFields(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000286, 'DB Test View Averages', ['uuid' => 'view-avg-200000286']);
        $this->insertPlayedSeason(200000286, 'DB Test View Averages', 2008, [
            'games' => 50, 'minutes' => 1500, 'fgm' => 200, 'fga' => 400, 'ftm' => 80, 'fta' => 100,
            'tgm' => 30, 'tga' => 80, 'orb' => 25, 'reb' => 150, 'ast' => 150, 'stl' => 40,
            'blk' => 20, 'pts' => 510,
        ]);

        $row = $this->viewRow(200000286);

        self::assertSame(510, $row['career_points']); // ibl_hist.pts
        self::assertSame(150, $row['career_rebounds']); // ibl_hist.reb
        self::assertSame('10.2', $row['ppg_career']);
        self::assertSame('3.0', $row['rpg_career']);
        self::assertSame('3.0', $row['apg_career']);
        self::assertSame('0.500', $row['fg_pct_career']);
        self::assertSame('0.800', $row['ft_pct_career']);
        self::assertSame('0.375', $row['three_pt_pct_career']);
    }

    public function testCorruptStoredCareerColumnsAreIgnored(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000287, 'DB Test View Corrupt', [
            'uuid' => 'view-corrupt-200000287',
            'car_gm' => 65000,
            'car_min' => 9000000,
            'car_ast' => 9000000,
            'car_3gm' => 9000000,
        ]);
        $this->insertPlayedSeason(200000287, 'DB Test View Corrupt', 2008, [
            'games' => 50, 'minutes' => 1600, 'ast' => 150, 'pts' => 750,
        ]);

        $row = $this->viewRow(200000287);

        self::assertSame(50, $row['career_games']);
        self::assertSame(1600, $row['career_minutes']);
        self::assertSame(150, $row['career_assists']);
        self::assertSame(750, $row['career_points']);
    }

    public function testSeasonInProgressIsExcluded(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000288, 'DB Test View Current', ['uuid' => 'view-current-200000288']);
        $this->insertPlayedSeason(200000288, 'DB Test View Current', 2009, ['games' => 30]);
        $this->insertPlayedSeason(200000288, 'DB Test View Current', 2008, ['games' => 50]);

        self::assertSame(50, $this->viewRow(200000288)['career_games']);
    }

    #[DataProvider('excludedPhaseProvider')]
    public function testSeasonWithOnlyExcludedPhaseIsNotCounted(string $phase): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000289, 'DB Test View Excluded', ['uuid' => 'view-excluded-200000289']);
        $this->insertHistRow(200000289, 'DB Test View Excluded', 2008, ['games' => 7]);
        $this->insertSnapshot(200000289, 'DB Test View Excluded', 2008, $phase, 7);
        $this->insertPlayedSeason(200000289, 'DB Test View Excluded', 2007, ['games' => 50]);

        self::assertSame(50, $this->viewRow(200000289)['career_games']);
    }

    /**
     * @return iterable<string, array{string}>
     */
    public static function excludedPhaseProvider(): iterable
    {
        foreach (self::excludedPhases(self::refreshSelectSql()) as $phase) {
            yield $phase => [$phase];
        }
    }

    #[DataProvider('regularPhaseProvider')]
    public function testSeasonWithRegularPhaseIsCounted(string $phase): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000290, 'DB Test View Regular', ['uuid' => 'view-regular-200000290']);
        $this->insertHistRow(200000290, 'DB Test View Regular', 2008, ['games' => 50]);
        $this->insertSnapshot(200000290, 'DB Test View Regular', 2008, $phase, 50);

        self::assertSame(50, $this->viewRow(200000290)['career_games']);
    }

    /**
     * The last two are the near-miss names closest to the excluded lists.
     *
     * @return iterable<string, array{string}>
     */
    public static function regularPhaseProvider(): iterable
    {
        foreach (['end-of-season', 'playoffs', 'finals', 'mid-season', 'all-star'] as $phase) {
            yield $phase => [$phase];
        }
    }

    public function testSeasonWithHeatAndRegularSnapshotsIsCountedOnce(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000291, 'DB Test View Once', ['uuid' => 'view-once-200000291']);
        $this->insertHistRow(200000291, 'DB Test View Once', 2008, ['games' => 50]);
        foreach (['heat', 'end-of-season', 'playoffs'] as $phase) {
            $this->insertSnapshot(200000291, 'DB Test View Once', 2008, $phase, 50);
        }

        self::assertSame(50, $this->viewRow(200000291)['career_games']);
    }

    public function testSeasonWithoutGamesBearingSnapshotIsNotCounted(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000292, 'DB Test View No Games', ['uuid' => 'view-nogames-200000292']);
        $this->insertHistRow(200000292, 'DB Test View No Games', 2008, ['games' => 50]);
        $this->insertSnapshot(200000292, 'DB Test View No Games', 2008, 'end-of-season', 0);

        self::assertSame(0, $this->viewRow(200000292)['career_games']);
    }

    public function testPlayerWithoutHistoryGetsZeroTotalsAndNullAverages(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000293, 'DB Test View Rookie', ['uuid' => 'view-rookie-200000293']);

        $this->assertCareerNumbers([...self::NO_CAREER, 'playoff_minutes' => 0], $this->viewRow(200000293));
    }

    public function testPlayoffMinutesComeFromPlayoffBoxScores(): void
    {
        $this->insertTestPlayer(200000294, 'View Playoffs', [
            'uuid' => 'view-playoffs-200000294',
            'car_playoff_min' => 777,
        ]);
        $this->insertPlayerBoxscoreRow('2008-06-10', 200000294, 'View Playoffs', 'PG', 1, 2, 1, 30);

        $result = $this->db->query('SELECT minutes FROM ibl_playoff_career_totals WHERE pid = 200000294');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $totals = $result->fetch_assoc();
        self::assertIsArray($totals, 'the fixture box score is not a playoff game');
        self::assertEquals(30, $totals['minutes']);

        self::assertSame(30, $this->viewRow(200000294)['playoff_minutes']);
    }

    public function testCareerCountsAreIntegers(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200000295, 'DB Test View Types', ['uuid' => 'view-types-200000295']);
        $this->insertPlayedSeason(200000295, 'DB Test View Types', 2008, self::SEASON_2008);

        $row = $this->viewRow(200000295);

        $counts = [
            'career_games', 'career_minutes', 'career_points', 'career_rebounds',
            'career_assists', 'career_steals', 'career_blocks', 'playoff_minutes',
        ];
        foreach ($counts as $key) {
            self::assertIsInt($row[$key], $key);
        }
    }

    public function testViewDefinitionReadsNoStoredCareerColumn(): void
    {
        $result = $this->db->query('SHOW CREATE VIEW vw_player_career_stats');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);
        $definition = $row['Create View'];
        self::assertIsString($definition);

        self::assertStringContainsString('ibl_hist', $definition);
        self::assertDoesNotMatchRegularExpression('/`car_/', $definition);
    }

    public function testExcludedPhasesMatchesTheRefreshStep(): void
    {
        self::assertSame(
            [
                'post-preseason', 'pre-preseason', 'training-camp', 'pre-training-camp', 'post-training-camp',
                'preseason-x', 'heat', 'pre-heat', 'post-heat', 'heat-x', 'preseason', 'offseason-x',
            ],
            self::excludedPhases(self::refreshSelectSql()),
        );
    }

    public function testExcludedPhasesIgnoresSimilarSql(): void
    {
        self::assertSame(
            [],
            self::excludedPhases("(s.snapshot_phase IN ('mid-season') OR s.snapshot_phase LIKE 'x-%') DESC"),
        );
        self::assertSame([], self::excludedPhases("s.snapshot_phase = 'heat'"));
    }

    /**
     * The phases RefreshIblHistStep::SELECT_SQL excludes or demotes. A LIKE prefix yields one
     * sample name ending in "x".
     *
     * @return list<string>
     */
    public static function excludedPhases(string $sql): array
    {
        $phases = [];

        preg_match_all(
            "/\(s\.snapshot_phase IN \(([^)]*)\) OR s\.snapshot_phase LIKE '([^']*)%'\) ASC/",
            $sql,
            $demoted,
            PREG_SET_ORDER
        );
        foreach ($demoted as $match) {
            preg_match_all("/'([^']+)'/", $match[1], $names);
            array_push($phases, ...$names[1]);
            $phases[] = $match[2] . 'x';
        }

        preg_match_all("/s\.snapshot_phase <> '([^']+)'/", $sql, $excluded);
        array_push($phases, ...$excluded[1]);

        preg_match_all("/s\.snapshot_phase NOT LIKE '([^']+)%'/", $sql, $prefixes);
        foreach ($prefixes[1] as $prefix) {
            $phases[] = $prefix . '-x';
        }

        return $phases;
    }

    private static function refreshSelectSql(): string
    {
        $sql = (new \ReflectionClassConstant(\Updater\Steps\RefreshIblHistStep::class, 'SELECT_SQL'))->getValue();
        self::assertIsString($sql);

        return $sql;
    }

    /**
     * @return array<string, mixed>
     */
    private function viewRow(int $pid): array
    {
        $result = $this->db->query('SELECT * FROM vw_player_career_stats WHERE pid = ' . $pid);
        self::assertInstanceOf(\mysqli_result::class, $result);
        self::assertSame(1, $result->num_rows);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);

        return $row;
    }

    // ── getSeasonHistory ────────────────────────────────────────

    public function testGetSeasonHistoryReturnsYearlyData(): void
    {
        $this->insertTestPlayer(200000087, 'DB Test Season History', [
            'uuid' => 'batch7-season-hist-00000087',
        ]);

        $this->insertHistRow(200000087, 'DB Test Season History', 2025, [
            'teamid' => 1,
            'games' => 50,
            'pts' => 750,
        ]);
        $this->insertHistRow(200000087, 'DB Test Season History', 2024, [
            'teamid' => 1,
            'games' => 48,
            'pts' => 700,
        ]);

        $history = $this->repo->getSeasonHistory('batch7-season-hist-00000087');

        self::assertCount(2, $history);

        // Should be ordered by year DESC
        self::assertSame(2025, $history[0]['year']);
        self::assertSame(2024, $history[1]['year']);
    }

    public function testGetSeasonHistoryIncludesTeamData(): void
    {
        $this->insertTestPlayer(200000088, 'DB Test History Team', [
            'uuid' => 'batch7-hist-team-00000088',
        ]);

        $this->insertHistRow(200000088, 'DB Test History Team', 2025, [
            'teamid' => 1,
        ]);

        $history = $this->repo->getSeasonHistory('batch7-hist-team-00000088');

        self::assertNotSame([], $history);
        $row = $history[0];

        self::assertArrayHasKey('player_uuid', $row);
        self::assertArrayHasKey('team_uuid', $row);
        self::assertArrayHasKey('team_city', $row);
        self::assertArrayHasKey('team_name', $row);
    }

    public function testGetSeasonHistoryReturnsEmptyForUnknownUuid(): void
    {
        $result = $this->repo->getSeasonHistory('nonexistent-uuid-history');

        self::assertSame([], $result);
    }

    /**
     * A history season backed by the regular-season snapshot the refresh would have read.
     *
     * @param array<string, int> $overrides ibl_hist column overrides
     */
    private function insertPlayedSeason(int $pid, string $name, int $year, array $overrides): void
    {
        $this->insertHistRow($pid, $name, $year, $overrides);
        $this->insertSnapshot($pid, $name, $year, 'reg-sim20', $overrides['games'] ?? 50);
    }

    private function insertSnapshot(int $pid, string $name, int $year, string $phase, int $games): void
    {
        $this->insertRow('ibl_plr_snapshots', [
            'pid' => $pid,
            'name' => $name,
            'season_year' => $year,
            'snapshot_phase' => $phase,
            'source_archive' => 'test',
            'teamid' => 1,
            'stats_gm' => $games,
        ]);
    }

    private function setSeasonEndingYear(int $year): void
    {
        $stmt = $this->db->prepare(
            "INSERT INTO ibl_settings (setting_key, setting_value, league)
            VALUES ('Current Season Ending Year', ?, 'ibl')
            ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)"
        );
        self::assertNotFalse($stmt);
        $value = (string) $year;
        $stmt->bind_param('s', $value);
        $stmt->execute();
        $stmt->close();
    }

    /**
     * @param array<string, int|string|null> $expected
     * @param array<string, mixed> $row
     */
    private function assertCareerNumbers(array $expected, array $row): void
    {
        foreach ($expected as $key => $value) {
            self::assertSame($value, $row[$key], $key);
        }
    }
}
