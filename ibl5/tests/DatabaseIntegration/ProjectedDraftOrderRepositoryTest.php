<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use League\League;
use ProjectedDraftOrder\ProjectedDraftOrderRepository;

/**
 * Database integration tests for ProjectedDraftOrderRepository.
 *
 * Tests read queries and write operations (saveFinalDraftOrder).
 * Write operations use transactional() with savepoint support, so
 * DatabaseTestCase's transaction rollback handles all cleanup.
 */
#[Group('database')]
class ProjectedDraftOrderRepositoryTest extends DatabaseTestCase
{
    private ProjectedDraftOrderRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new ProjectedDraftOrderRepository($this->db);
    }

    public function testGetAllTeamsWithStandingsReturnsJoinedRows(): void
    {
        $result = $this->repo->getAllTeamsWithStandings();

        self::assertCount(28, $result);
        $first = $result[0];
        self::assertArrayHasKey('teamid', $first);
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('wins', $first);
        self::assertArrayHasKey('losses', $first);
        self::assertArrayHasKey('conference', $first);
        self::assertArrayHasKey('division', $first);
        self::assertArrayHasKey('color1', $first);

        // Should only include real teams (1-28)
        foreach ($result as $row) {
            self::assertGreaterThanOrEqual(1, $row['teamid']);
            self::assertLessThanOrEqual(League::MAX_REAL_TEAMID, $row['teamid']);
        }
    }

    public function testGetPlayedGamesFiltersUnplayed(): void
    {
        // Seed schedule has season_year=2025, visitor_score=85, home_score=104 (played)
        // Insert an unplayed game (scores=0)
        $this->insertRow('ibl_schedule', [
            'season_year' => 2025,
            'box_id' => 0,
            'game_date' => '2025-02-01',
            'visitor_teamid' => 1,
            'visitor_score' => 0,
            'home_teamid' => 2,
            'home_score' => 0,
            'uuid' => 'sched-test-unplayed-000000000001',
        ]);

        $result = $this->repo->getPlayedGames(2025);

        // All returned games should have scores > 0
        foreach ($result as $row) {
            self::assertGreaterThan(0, $row['visitor_score']);
            self::assertGreaterThan(0, $row['home_score']);
        }
    }

    public function testGetPlayedGamesFiltersByYear(): void
    {
        // Insert played game for year 2099
        $this->insertRow('ibl_schedule', [
            'season_year' => 2099,
            'box_id' => 0,
            'game_date' => '2099-01-15',
            'visitor_teamid' => 2,
            'visitor_score' => 90,
            'home_teamid' => 1,
            'home_score' => 100,
            'uuid' => 'sched-test-yr2099-000000000001',
        ]);

        $result = $this->repo->getPlayedGames(2099);

        self::assertCount(1, $result);
        self::assertSame(90, $result[0]['visitor_score']);
    }

    public function testGetPickOwnershipFiltersRoundsOneAndTwo(): void
    {
        // Insert picks for rounds 1, 2, and 3
        $this->insertRow('ibl_draft_picks', [
            'ownerofpick' => 'Metros',
            'owner_teamid' => 1,
            'teampick' => 'Metros',
            'teampick_teamid' => 1,
            'year' => 2099,
            'round' => 1,
            'notes' => 'Test R1',
        ]);
        $this->insertRow('ibl_draft_picks', [
            'ownerofpick' => 'Metros',
            'owner_teamid' => 1,
            'teampick' => 'Metros',
            'teampick_teamid' => 1,
            'year' => 2099,
            'round' => 2,
            'notes' => 'Test R2',
        ]);
        $this->insertRow('ibl_draft_picks', [
            'ownerofpick' => 'Metros',
            'owner_teamid' => 1,
            'teampick' => 'Metros',
            'teampick_teamid' => 1,
            'year' => 2099,
            'round' => 3,
            'notes' => 'Test R3',
        ]);

        $result = $this->repo->getPickOwnership(2099);

        foreach ($result as $row) {
            self::assertContains($row['round'], [1, 2], 'Only rounds 1-2 should be returned');
        }
        self::assertCount(2, $result);
    }

    public function testGetPickOwnershipReadsRolledOverPicksFromHistory(): void
    {
        // After the offseason rollover, the finished draft's traded pick lives only in history.
        $this->insertRow('ibl_draft_picks_history', [
            'pickid' => 990000101,
            'ownerofpick' => 'Stars',
            'owner_teamid' => 2,
            'teampick' => 'Metros',
            'teampick_teamid' => 1,
            'year' => 2099,
            'round' => 1,
            'notes' => 'Traded R1',
        ]);
        $this->insertRow('ibl_draft_picks_history', [
            'pickid' => 990000102,
            'ownerofpick' => 'Metros',
            'owner_teamid' => 1,
            'teampick' => 'Metros',
            'teampick_teamid' => 1,
            'year' => 2098,
            'round' => 1,
            'notes' => 'Other year',
        ]);

        $result = $this->repo->getPickOwnership(2099);

        self::assertSame([
            ['ownerofpick' => 'Stars', 'teampick' => 'Metros', 'round' => 1, 'notes' => 'Traded R1'],
        ], $result);
    }

    public function testGetPointDifferentialsAggregates(): void
    {
        // Insert two played games for year 2099
        $this->insertRow('ibl_schedule', [
            'season_year' => 2099,
            'box_id' => 0,
            'game_date' => '2099-02-10',
            'visitor_teamid' => 2,
            'visitor_score' => 90,
            'home_teamid' => 1,
            'home_score' => 110,
            'uuid' => 'sched-ptdiff-001-000000000001',
        ]);
        $this->insertRow('ibl_schedule', [
            'season_year' => 2099,
            'box_id' => 0,
            'game_date' => '2099-02-12',
            'visitor_teamid' => 1,
            'visitor_score' => 95,
            'home_teamid' => 2,
            'home_score' => 100,
            'uuid' => 'sched-ptdiff-002-000000000001',
        ]);

        $result = $this->repo->getPointDifferentials(2099);

        self::assertNotSame([], $result);
        // Find Metros (teamid=1): Game 1 home: 110 scored, 90 allowed. Game 2 visitor: 95 scored, 100 allowed.
        $metros = null;
        foreach ($result as $row) {
            if ($row['teamid'] === 1) {
                $metros = $row;
                break;
            }
        }
        self::assertNotNull($metros);
        // The casts are load-bearing: mysqli returns SUM as a numeric-string, which the
        // @var float annotation overstates. phpstan 2.2.5 and earlier trusted that
        // annotation and called them useless; 2.2.6 honours treatPhpDocTypesAsCertain
        // here, so the ignores it needed are now stale.
        self::assertSame(205.0, (float) $metros['pointsFor']); // 110 + 95
        self::assertSame(190.0, (float) $metros['pointsAgainst']); // 90 + 100
    }

    public function testGetPlayedGamesExcludesJuneGames(): void
    {
        // November and January are regular season; June is Season::IBL_PLAYOFF_MONTH.
        $this->insertScheduleRow(2099, '2098-11-15', 2, 91, 1, 101);
        $this->insertScheduleRow(2099, '2099-01-15', 1, 92, 2, 102);
        $this->insertScheduleRow(2099, '2099-06-05', 2, 99, 1, 109);

        $result = $this->repo->getPlayedGames(2099);

        self::assertCount(2, $result);
        $visitorScores = array_column($result, 'visitor_score');
        sort($visitorScores);
        self::assertSame([91, 92], $visitorScores);
    }

    public function testGetPlayedGamesCountsMay31ButExcludesJune1(): void
    {
        $this->insertScheduleRow(2099, '2099-05-31', 2, 93, 1, 103);
        $this->insertScheduleRow(2099, '2099-06-01', 1, 94, 2, 104);

        $result = $this->repo->getPlayedGames(2099);

        self::assertCount(1, $result);
        self::assertSame(93, $result[0]['visitor_score']);
    }

    public function testGetPointDifferentialsExcludesJuneGames(): void
    {
        // Regular season: team 2 at team 1, 90-110.
        $this->insertScheduleRow(2099, '2099-02-10', 2, 90, 1, 110);
        // June playoff game: team 1 at team 2, 100-80. It must count for neither side.
        // Team 1 sits in the visitor half of the UNION, team 2 in the home half,
        // so each half's month filter and the bind order are all pinned.
        $this->insertScheduleRow(2099, '2099-06-05', 1, 100, 2, 80);

        $byTeam = $this->pointDifferentialsByTeam(2099);

        self::assertArrayHasKey(1, $byTeam);
        self::assertArrayHasKey(2, $byTeam);
        self::assertSame(110.0, $byTeam[1]['for']);
        self::assertSame(90.0, $byTeam[1]['against']);
        self::assertSame(90.0, $byTeam[2]['for']);
        self::assertSame(110.0, $byTeam[2]['against']);
    }

    public function testGetPointDifferentialsCountsMay31ButExcludesJune1(): void
    {
        $this->insertScheduleRow(2099, '2099-05-31', 2, 95, 1, 105);
        $this->insertScheduleRow(2099, '2099-06-01', 1, 120, 2, 85);

        $byTeam = $this->pointDifferentialsByTeam(2099);

        self::assertArrayHasKey(1, $byTeam);
        self::assertArrayHasKey(2, $byTeam);
        self::assertSame(105.0, $byTeam[1]['for']);
        self::assertSame(95.0, $byTeam[1]['against']);
        self::assertSame(95.0, $byTeam[2]['for']);
        self::assertSame(105.0, $byTeam[2]['against']);
    }

    /**
     * mysqli returns SUM as a numeric string, so the casts are load-bearing
     * (same reason as testGetPointDifferentialsAggregates).
     *
     * @return array<int, array{for: float, against: float}>
     */
    private function pointDifferentialsByTeam(int $seasonYear): array
    {
        $byTeam = [];
        foreach ($this->repo->getPointDifferentials($seasonYear) as $row) {
            $byTeam[$row['teamid']] = [
                'for' => (float) $row['pointsFor'],
                'against' => (float) $row['pointsAgainst'],
            ];
        }

        return $byTeam;
    }

    public function testIsDraftOrderFinalizedReturnsFalse(): void
    {
        // Explicitly set to 'No' within the transaction to avoid relying on seed/production state
        $stmt = $this->db->prepare("UPDATE ibl_settings SET setting_value = 'No' WHERE setting_key = 'Draft Order Finalized'");
        self::assertNotFalse($stmt);
        $stmt->execute();
        $stmt->close();

        self::assertFalse($this->repo->isDraftOrderFinalized());
    }

    public function testSaveFinalDraftOrderInsertsPicks(): void
    {
        $picks = [
            ['round' => 1, 'pick' => 1, 'team' => 'Metros', 'teamid' => 1],
            ['round' => 1, 'pick' => 2, 'team' => 'Sharks', 'teamid' => 2],
        ];

        $this->repo->saveFinalDraftOrder(2099, $picks);

        // Verify via direct query
        $stmt = $this->db->prepare("SELECT pick, team FROM ibl_draft WHERE year = 2099 AND round = 1 ORDER BY pick");
        self::assertNotFalse($stmt);
        $stmt->execute();
        $result = $stmt->get_result();
        $rows = $result->fetch_all(MYSQLI_ASSOC);
        $stmt->close();

        self::assertCount(2, $rows);
        self::assertSame('Metros', $rows[0]['team']);
        self::assertSame('Sharks', $rows[1]['team']);
    }

    public function testSaveFinalDraftOrderPersistsEveryPickOnce(): void
    {
        $picks = [
            ['round' => 1, 'pick' => 1, 'team' => 'Metros', 'teamid' => 1],
            ['round' => 1, 'pick' => 2, 'team' => 'Sharks', 'teamid' => 2],
            ['round' => 2, 'pick' => 1, 'team' => 'Sharks', 'teamid' => 2],
            ['round' => 2, 'pick' => 2, 'team' => 'Metros', 'teamid' => 1],
        ];

        $this->repo->saveFinalDraftOrder(2098, $picks);

        $result = $this->db->query(
            "SELECT round, pick, team, teamid, player, uuid FROM `ibl_draft` WHERE year = 2098 ORDER BY round, pick"
        );
        self::assertInstanceOf(\mysqli_result::class, $result);
        $rows = $result->fetch_all(MYSQLI_ASSOC);

        // Independent count: one stored row per submitted pick, no duplicates.
        self::assertCount(count($picks), $rows);
        foreach ($picks as $index => $pick) {
            self::assertSame($pick['round'], $rows[$index]['round']);
            self::assertSame($pick['pick'], $rows[$index]['pick']);
            self::assertSame($pick['team'], $rows[$index]['team']);
            self::assertSame($pick['teamid'], $rows[$index]['teamid']);
            self::assertSame('', $rows[$index]['player']);
        }
        $uuids = array_column($rows, 'uuid');
        self::assertCount(count($picks), array_unique($uuids), 'Every inserted slot gets its own UUID()');
        foreach ($uuids as $uuid) {
            self::assertIsString($uuid);
            self::assertNotSame('', $uuid);
        }
        self::assertTrue($this->repo->isDraftOrderFinalized());
    }

    public function testSaveFinalDraftOrderSetsFinalized(): void
    {
        $picks = [
            ['round' => 1, 'pick' => 1, 'team' => 'Metros', 'teamid' => 1],
        ];

        $this->repo->saveFinalDraftOrder(2099, $picks);

        self::assertTrue($this->repo->isDraftOrderFinalized());
    }

    public function testSaveFinalDraftOrderDeletesOldEmptySlots(): void
    {
        // Pre-insert an empty draft slot
        $this->insertRow('ibl_draft', [
            'year' => 2099,
            'round' => 1,
            'pick' => 1,
            'team' => 'OldTeam',
            'teamid' => 1,
            'player' => '',
            'uuid' => 'draft-old-slot-0000-000000000001',
        ]);

        $picks = [
            ['round' => 1, 'pick' => 1, 'team' => 'Metros', 'teamid' => 1],
        ];

        $this->repo->saveFinalDraftOrder(2099, $picks);

        // Verify old slot was replaced
        $rows = $this->repo->getFinalDraftOrder(2099, 1);
        self::assertCount(1, $rows);
        self::assertSame('Metros', $rows[0]['team']);
    }

    public function testGetFinalDraftOrderReturnsSavedPicks(): void
    {
        $picks = [
            ['round' => 1, 'pick' => 1, 'team' => 'Metros', 'teamid' => 1],
            ['round' => 1, 'pick' => 2, 'team' => 'Sharks', 'teamid' => 2],
            ['round' => 2, 'pick' => 1, 'team' => 'Sharks', 'teamid' => 2],
        ];

        $this->repo->saveFinalDraftOrder(2099, $picks);

        $round1 = $this->repo->getFinalDraftOrder(2099, 1);
        self::assertCount(2, $round1);
        self::assertSame(1, $round1[0]['pick']);
        self::assertSame(2, $round1[1]['pick']);

        $round2 = $this->repo->getFinalDraftOrder(2099, 2);
        self::assertCount(1, $round2);
    }

    public function testIsDraftStartedReturnsTrueWhenPlayerFilled(): void
    {
        // Insert a draft row with a player name
        $this->insertRow('ibl_draft', [
            'year' => 2099,
            'round' => 1,
            'pick' => 1,
            'team' => 'Metros',
            'teamid' => 1,
            'player' => 'John Doe',
            'uuid' => 'draft-started-0000-000000000001',
        ]);

        self::assertTrue($this->repo->isDraftStarted(2099));
    }

    public function testIsDraftStartedReturnsFalseWhenEmpty(): void
    {
        self::assertFalse($this->repo->isDraftStarted(9999));
    }

    public function testUpsertLotteryWinnerAwardInsertsRow(): void
    {
        $this->repo->upsertLotteryWinnerAward(2099, 'Metros');

        // Verify via direct query
        $stmt = $this->db->prepare(
            "SELECT name FROM ibl_team_awards WHERE year = 2099 AND Award = 'IBL Draft Lottery Winners'"
        );
        self::assertNotFalse($stmt);
        $stmt->execute();
        $result = $stmt->get_result();
        $row = $result->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame('Metros', $row['name']);
    }

    public function testUpsertLotteryWinnerAwardUpdatesExisting(): void
    {
        $this->repo->upsertLotteryWinnerAward(2099, 'Metros');
        $this->repo->upsertLotteryWinnerAward(2099, 'Sharks');

        $stmt = $this->db->prepare(
            "SELECT name FROM ibl_team_awards WHERE year = 2099 AND Award = 'IBL Draft Lottery Winners'"
        );
        self::assertNotFalse($stmt);
        $stmt->execute();
        $result = $stmt->get_result();
        $row = $result->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame('Sharks', $row['name']);
    }
}
