<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use Api\Repository\ApiPlayerStatsRepository;

/**
 * Tests ApiPlayerStatsRepository against real MariaDB —
 * career numbers and season history from ibl_hist, other career fields from vw_player_career_stats.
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
        self::assertSame(777, $stats['playoff_minutes']);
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

        $result = $this->db->query('SELECT * FROM vw_player_career_stats WHERE pid = 200000086');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $viewRow = $result->fetch_assoc();
        self::assertIsArray($viewRow);

        $stats = $this->repo->getCareerStats('batch7-career-match-00000086');

        // Same keys, order, types and rounding as the view gave before.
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
