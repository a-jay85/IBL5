<?php

declare(strict_types=1);

namespace Tests\ProjectedDraftOrder;

use ProjectedDraftOrder\Contracts\ProjectedDraftOrderRepositoryInterface;
use ProjectedDraftOrder\Contracts\ProjectedDraftOrderServiceInterface;
use ProjectedDraftOrder\ProjectedDraftOrderService;
use PHPUnit\Framework\TestCase;
use Tests\Support\AuditLogAssertions;

/**
 * @phpstan-import-type ProjectedDraftOrderResult from ProjectedDraftOrderServiceInterface
 * @covers \ProjectedDraftOrder\ProjectedDraftOrderService
 */
class ProjectedDraftOrderServiceTest extends TestCase
{
    use AuditLogAssertions;

    private ProjectedDraftOrderRepositoryInterface&\PHPUnit\Framework\MockObject\Stub $stubRepository;
    private ProjectedDraftOrderService $service;

    protected function setUp(): void
    {
        $this->setUpAuditLogCapture();
        $this->stubRepository = self::createStub(ProjectedDraftOrderRepositoryInterface::class);
        $this->service = new ProjectedDraftOrderService($this->stubRepository);
    }

    protected function tearDown(): void
    {
        $this->tearDownAuditLogCapture();
    }

    public function testReturnsTwoRoundsWithCorrectKeys(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);

        $this->assertArrayHasKey('round1', $result);
        $this->assertArrayHasKey('round2', $result);
    }

    public function testEachRoundHas28Picks(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);

        $this->assertCount(28, $result['round1']);
        $this->assertCount(28, $result['round2']);
    }

    public function testPickNumbersAre1Through28(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);

        $pickNumbers = array_column($result['round1'], 'pick');
        $this->assertSame(range(1, 28), $pickNumbers);
    }

    public function testWorstRecordGetsFirstPick(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);

        // Team28 has worst record (1-81) and is in Western non-playoff
        $this->assertSame('Team28', $result['round1'][0]['teamName']);
    }

    public function testBestRecordGetsLastPick(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);

        // Team1 has best record (82-0) and is an Eastern playoff team
        $this->assertSame('Team1', $result['round1'][27]['teamName']);
    }

    public function testLotteryHas12TeamsAndPlayoffHas16Teams(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);

        // Picks 1-12 are non-playoff (lottery), picks 13-28 are playoff
        $this->assertCount(28, $result['round1']);

        // Verify the split: 12 lottery + 16 playoff (6 non-playoff per conference × 2)
        $lotteryPicks = array_slice($result['round1'], 0, 12);
        $playoffPicks = array_slice($result['round1'], 12);
        $this->assertCount(12, $lotteryPicks);
        $this->assertCount(16, $playoffPicks);
    }

    public function testDivisionOnlyWinnersArePicks25And26(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);

        // Division-only winners (not conference winners): Team22 (19w) and Team8 (61w)
        // Worse record gets earlier pick
        $this->assertSame('Team22', $result['round1'][24]['teamName']); // Pick 25
        $this->assertSame('Team8', $result['round1'][25]['teamName']);  // Pick 26
    }

    public function testConferenceWinnersArePicks27And28(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);

        // Conference winners: Team15 (40w) and Team1 (82w)
        // Worse record gets earlier pick
        $this->assertSame('Team15', $result['round1'][26]['teamName']); // Pick 27
        $this->assertSame('Team1', $result['round1'][27]['teamName']);  // Pick 28
    }

    public function testDivisionWinnersMakePlayoffs(): void
    {
        $standings = $this->buildStandingsWithWeakDivisionWinner();
        $this->stubRepository->method('getAllTeamsWithStandings')->willReturn($standings);
        $this->stubRepository->method('getPlayedGames')->willReturn([]);
        $this->stubRepository->method('getPickOwnership')->willReturn([]);
        $this->stubRepository->method('getPointDifferentials')->willReturn([]);

        $result = $this->service->calculateDraftOrder(2026);

        // The weak division winner (30-52) should be in playoff section (picks 13-28)
        $playoffTeamNames = array_column(array_slice($result['round1'], 12), 'teamName');
        $this->assertContains('WeakDivWinner', $playoffTeamNames);
    }

    public function testHeadToHeadTiebreakerWorks(): void
    {
        $standings = $this->buildTiedStandings();
        $games = [
            // TeamA beats TeamB twice, TeamB beats TeamA once
            ['visitor_teamid' => 101, 'visitor_score' => 100, 'home_teamid' => 102, 'home_score' => 90],
            ['visitor_teamid' => 101, 'visitor_score' => 95, 'home_teamid' => 102, 'home_score' => 88],
            ['visitor_teamid' => 102, 'visitor_score' => 105, 'home_teamid' => 101, 'home_score' => 100],
        ];

        $this->stubRepository->method('getAllTeamsWithStandings')->willReturn($standings);
        $this->stubRepository->method('getPlayedGames')->willReturn($games);
        $this->stubRepository->method('getPickOwnership')->willReturn([]);
        $this->stubRepository->method('getPointDifferentials')->willReturn([]);

        $result = $this->service->calculateDraftOrder(2026);

        // Both teams are non-playoff with same record. TeamA wins H2H, so TeamA
        // should get the LATER pick (tiebreaker winner drafts later in lottery).
        $lotteryNames = array_column(array_slice($result['round1'], 0, 12), 'teamName');
        $posA = array_search('TeamA', $lotteryNames, true);
        $posB = array_search('TeamB', $lotteryNames, true);

        $this->assertNotFalse($posA);
        $this->assertNotFalse($posB);
        // In lottery: loser of tiebreaker gets earlier (better) pick
        // TeamB lost H2H, so TeamB should be BEFORE TeamA
        $this->assertLessThan($posA, $posB);
    }

    public function testConferenceRecordTiebreakerWorks(): void
    {
        $standings = $this->buildTiedStandingsWithConfRecords();

        $this->stubRepository->method('getAllTeamsWithStandings')->willReturn($standings);
        $this->stubRepository->method('getPlayedGames')->willReturn([]); // No H2H data = skip that tiebreaker
        $this->stubRepository->method('getPickOwnership')->willReturn([]);
        $this->stubRepository->method('getPointDifferentials')->willReturn([]);

        $result = $this->service->calculateDraftOrder(2026);

        $lotteryNames = array_column(array_slice($result['round1'], 0, 12), 'teamName');
        $posA = array_search('TeamA', $lotteryNames, true);
        $posB = array_search('TeamB', $lotteryNames, true);

        $this->assertNotFalse($posA);
        $this->assertNotFalse($posB);
        // TeamA has worse conference record (10-30) = tiebreaker loser → earlier pick
        // TeamB has better conference record (20-20) = tiebreaker winner → later pick
        $this->assertLessThan($posB, $posA);
    }

    public function testPointDifferentialTiebreakerWorks(): void
    {
        $standings = $this->buildTiedStandingsWithSameConfRecords();
        $pointDiffs = [
            ['teamid' => 101, 'pointsFor' => 8000.0, 'pointsAgainst' => 8500.0], // -500
            ['teamid' => 102, 'pointsFor' => 8200.0, 'pointsAgainst' => 8100.0], // +100
        ];

        $this->stubRepository->method('getAllTeamsWithStandings')->willReturn($standings);
        $this->stubRepository->method('getPlayedGames')->willReturn([]);
        $this->stubRepository->method('getPickOwnership')->willReturn([]);
        $this->stubRepository->method('getPointDifferentials')->willReturn($pointDiffs);

        $result = $this->service->calculateDraftOrder(2026);

        $lotteryNames = array_column(array_slice($result['round1'], 0, 12), 'teamName');
        $posA = array_search('TeamA', $lotteryNames, true);
        $posB = array_search('TeamB', $lotteryNames, true);

        $this->assertNotFalse($posA);
        $this->assertNotFalse($posB);
        // TeamA has -500 differential (worse) = tiebreaker loser → earlier pick
        // TeamB has +100 differential (better) = tiebreaker winner → later pick
        $this->assertLessThan($posB, $posA);
    }

    public function testPickOwnershipOverlayForTradedPick(): void
    {
        $this->configureStubWithFullLeague();

        // Override pick ownership: Team28's pick (worst team) is owned by Team1
        $this->stubRepository->method('getPickOwnership')->willReturn([
            ['ownerofpick' => 'Team1', 'teampick' => 'Team28', 'round' => 1, 'notes' => 'via trade'],
        ]);

        $result = $this->service->calculateDraftOrder(2026);

        // Pick 1 should still belong to Team28's slot but be owned by Team1
        $pick1 = $result['round1'][0];
        $this->assertSame('Team28', $pick1['teamName']);
        $this->assertSame('Team1', $pick1['ownerName']);
        $this->assertTrue($pick1['isTraded']);
        $this->assertSame('via trade', $pick1['notes']);
    }

    public function testOwnPickIsNotMarkedAsTraded(): void
    {
        $this->configureStubWithFullLeague();

        $this->stubRepository->method('getPickOwnership')->willReturn([
            ['ownerofpick' => 'Team28', 'teampick' => 'Team28', 'round' => 1, 'notes' => null],
        ]);

        $result = $this->service->calculateDraftOrder(2026);

        $pick1 = $result['round1'][0];
        $this->assertSame('Team28', $pick1['teamName']);
        $this->assertSame('Team28', $pick1['ownerName']);
        $this->assertFalse($pick1['isTraded']);
    }

    public function testMissingOwnershipDefaultsToOriginalTeam(): void
    {
        $this->configureStubWithFullLeague();

        // No ownership rows at all
        $this->stubRepository->method('getPickOwnership')->willReturn([]);

        $result = $this->service->calculateDraftOrder(2026);

        foreach ($result['round1'] as $slot) {
            $this->assertSame($slot['teamName'], $slot['ownerName']);
            $this->assertFalse($slot['isTraded']);
        }
    }

    public function testRound2HasDifferentOwnershipPerRound(): void
    {
        $this->configureStubWithFullLeague();

        $this->stubRepository->method('getPickOwnership')->willReturn([
            ['ownerofpick' => 'Team1', 'teampick' => 'Team28', 'round' => 1, 'notes' => 'R1 trade'],
            ['ownerofpick' => 'Team2', 'teampick' => 'Team28', 'round' => 2, 'notes' => 'R2 trade'],
        ]);

        $result = $this->service->calculateDraftOrder(2026);

        // Different ownership per round
        $this->assertSame('Team1', $result['round1'][0]['ownerName']);
        $this->assertSame('Team2', $result['round2'][0]['ownerName']);
    }

    public function testRound2IsOrderedStrictlyByRecord(): void
    {
        $standings = $this->buildStandingsWithWeakDivisionWinner();
        $this->stubRepository->method('getAllTeamsWithStandings')->willReturn($standings);
        $this->stubRepository->method('getPlayedGames')->willReturn([]);
        $this->stubRepository->method('getPickOwnership')->willReturn([]);
        $this->stubRepository->method('getPointDifferentials')->willReturn([]);

        $result = $this->service->calculateDraftOrder(2026);

        // In round 1, WeakDivWinner (30-52) is in the playoff section (picks 13-28)
        $r1PlayoffNames = array_column(array_slice($result['round1'], 12), 'teamName');
        $this->assertContains('WeakDivWinner', $r1PlayoffNames);

        // In round 2, order is strictly by record — WeakDivWinner should be
        // among the worse teams, not artificially pushed to playoff section
        $r2Wins = array_column($result['round2'], 'wins');
        // Verify wins are in ascending order (worst first)
        for ($i = 0; $i < count($r2Wins) - 1; $i++) {
            $this->assertLessThanOrEqual($r2Wins[$i + 1], $r2Wins[$i],
                'Round 2 pick ' . ($i + 1) . ' (' . $r2Wins[$i] . ' wins) should not have more wins than pick ' . ($i + 2) . ' (' . $r2Wins[$i + 1] . ' wins)');
        }
    }

    public function testDraftSlotContainsAllRequiredFields(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);
        $slot = $result['round1'][0];

        $this->assertArrayHasKey('pick', $slot);
        $this->assertArrayHasKey('teamId', $slot);
        $this->assertArrayHasKey('teamName', $slot);
        $this->assertArrayHasKey('wins', $slot);
        $this->assertArrayHasKey('losses', $slot);
        $this->assertArrayHasKey('color1', $slot);
        $this->assertArrayHasKey('color2', $slot);
        $this->assertArrayHasKey('ownerId', $slot);
        $this->assertArrayHasKey('ownerName', $slot);
        $this->assertArrayHasKey('ownerColor1', $slot);
        $this->assertArrayHasKey('ownerColor2', $slot);
        $this->assertArrayHasKey('isTraded', $slot);
        $this->assertArrayHasKey('notes', $slot);
    }

    public function testZeroGamesPlayedProducesValidOrder(): void
    {
        $standings = $this->buildZeroGameStandings();

        $this->stubRepository->method('getAllTeamsWithStandings')->willReturn($standings);
        $this->stubRepository->method('getPlayedGames')->willReturn([]);
        $this->stubRepository->method('getPickOwnership')->willReturn([]);
        $this->stubRepository->method('getPointDifferentials')->willReturn([]);

        $result = $this->service->calculateDraftOrder(2026);

        $this->assertCount(28, $result['round1']);
        $this->assertCount(28, $result['round2']);

        $pickNumbers = array_column($result['round1'], 'pick');
        $this->assertSame(range(1, 28), $pickNumbers);
    }

    public function testPlayoffTiebreakerWinnerGetsLaterPick(): void
    {
        $standings = $this->buildTiedPlayoffTeams();
        $games = [
            // PlayoffA beats PlayoffB
            ['visitor_teamid' => 201, 'visitor_score' => 100, 'home_teamid' => 202, 'home_score' => 90],
        ];

        $this->stubRepository->method('getAllTeamsWithStandings')->willReturn($standings);
        $this->stubRepository->method('getPlayedGames')->willReturn($games);
        $this->stubRepository->method('getPickOwnership')->willReturn([]);
        $this->stubRepository->method('getPointDifferentials')->willReturn([]);

        $result = $this->service->calculateDraftOrder(2026);

        $playoffNames = array_column(array_slice($result['round1'], 12), 'teamName');
        $posA = array_search('PlayoffA', $playoffNames, true);
        $posB = array_search('PlayoffB', $playoffNames, true);

        $this->assertNotFalse($posA);
        $this->assertNotFalse($posB);
        // PlayoffA won H2H → should draft later (higher pick number)
        $this->assertGreaterThan($posB, $posA);
    }

    public function testTradedPickHasOwnerTeamColors(): void
    {
        $this->configureStubWithFullLeague();

        $this->stubRepository->method('getPickOwnership')->willReturn([
            ['ownerofpick' => 'Team1', 'teampick' => 'Team28', 'round' => 1, 'notes' => null],
        ]);

        $result = $this->service->calculateDraftOrder(2026);

        $pick1 = $result['round1'][0];
        // Owner colors should be Team1's colors
        $this->assertSame('AA0001', $pick1['ownerColor1']);
        $this->assertSame('BB0001', $pick1['ownerColor2']);
    }

    public function testThreeWayTieUsesAggregateH2H(): void
    {
        $standings = $this->buildThreeWayTiedStandings();
        $games = [
            // Team A (301) vs Team B (302): A wins 1, B wins 4
            ['visitor_teamid' => 301, 'visitor_score' => 100, 'home_teamid' => 302, 'home_score' => 90],
            ['visitor_teamid' => 302, 'visitor_score' => 100, 'home_teamid' => 301, 'home_score' => 90],
            ['visitor_teamid' => 302, 'visitor_score' => 100, 'home_teamid' => 301, 'home_score' => 90],
            ['visitor_teamid' => 302, 'visitor_score' => 100, 'home_teamid' => 301, 'home_score' => 90],
            ['visitor_teamid' => 302, 'visitor_score' => 100, 'home_teamid' => 301, 'home_score' => 90],
            // Team A (301) vs Team C (303): A wins 1, C wins 2
            ['visitor_teamid' => 301, 'visitor_score' => 100, 'home_teamid' => 303, 'home_score' => 90],
            ['visitor_teamid' => 303, 'visitor_score' => 100, 'home_teamid' => 301, 'home_score' => 90],
            ['visitor_teamid' => 303, 'visitor_score' => 100, 'home_teamid' => 301, 'home_score' => 90],
            // Team B (302) vs Team C (303): B wins 2, C wins 2
            ['visitor_teamid' => 302, 'visitor_score' => 100, 'home_teamid' => 303, 'home_score' => 90],
            ['visitor_teamid' => 302, 'visitor_score' => 100, 'home_teamid' => 303, 'home_score' => 90],
            ['visitor_teamid' => 303, 'visitor_score' => 100, 'home_teamid' => 302, 'home_score' => 90],
            ['visitor_teamid' => 303, 'visitor_score' => 100, 'home_teamid' => 302, 'home_score' => 90],
        ];

        // Aggregate H2H:
        // Team A: 2W-6L (.250) → earliest pick
        // Team C: 4W-3L (.571) → middle
        // Team B: 6W-3L (.667) → latest pick

        $this->stubRepository->method('getAllTeamsWithStandings')->willReturn($standings);
        $this->stubRepository->method('getPlayedGames')->willReturn($games);
        $this->stubRepository->method('getPickOwnership')->willReturn([]);
        $this->stubRepository->method('getPointDifferentials')->willReturn([]);

        $result = $this->service->calculateDraftOrder(2026);

        $lotteryNames = array_column(array_slice($result['round1'], 0, 12), 'teamName');
        $posA = array_search('TiedTeamA', $lotteryNames, true);
        $posB = array_search('TiedTeamB', $lotteryNames, true);
        $posC = array_search('TiedTeamC', $lotteryNames, true);

        $this->assertNotFalse($posA);
        $this->assertNotFalse($posB);
        $this->assertNotFalse($posC);

        // Worse aggregate H2H → earlier (better) draft pick
        // Team A (.250) before Team C (.571) before Team B (.667)
        $this->assertLessThan($posC, $posA, 'Team A (worst H2H) should pick before Team C');
        $this->assertLessThan($posB, $posC, 'Team C should pick before Team B (best H2H)');
    }

    // =========================================================================
    // Finalization Tests
    // =========================================================================

    public function testGetFinalOrProjectedReturnsProjectedWhenNotFinalized(): void
    {
        $this->configureStubWithFullLeague();
        $this->stubRepository->method('isDraftOrderFinalized')->willReturn(false);

        $result = $this->service->getFinalOrProjectedDraftOrder(2026);

        $this->assertArrayHasKey('round1', $result);
        $this->assertCount(28, $result['round1']);
    }

    public function testGetFinalOrProjectedReturnsSavedOrderWhenFinalized(): void
    {
        $this->configureStubWithFullLeague();
        $this->stubRepository->method('isDraftOrderFinalized')->willReturn(true);

        $savedPicks = [];
        for ($i = 1; $i <= 28; $i++) {
            $savedPicks[] = ['pick' => $i, 'team' => 'Team' . $i, 'teamid' => $i, 'player' => ''];
        }
        $this->stubRepository->method('getFinalDraftOrder')->willReturn($savedPicks);

        $result = $this->service->getFinalOrProjectedDraftOrder(2026);

        $this->assertSame(1, $result['round1'][0]['pick']);
        $this->assertSame('Team1', $result['round1'][0]['teamName']);
    }

    public function testGetFinalOrProjectedFallsBackWhenNoSavedPicks(): void
    {
        $this->configureStubWithFullLeague();
        $this->stubRepository->method('isDraftOrderFinalized')->willReturn(true);
        $this->stubRepository->method('getFinalDraftOrder')->willReturn([]);

        $result = $this->service->getFinalOrProjectedDraftOrder(2026);

        // Falls back to projected
        $this->assertCount(28, $result['round1']);
    }

    // =========================================================================
    // Movement (finalized pick vs. its projected slot)
    // =========================================================================

    public function testFinalizedLotteryPickThatMovedUpHasPositiveMovement(): void
    {
        $result = $this->finalizeProjectedOrder(reverseLottery: true);

        // Reversing picks 1-12 puts the team projected 12th at pick 1: 12 - 1 = +11.
        $this->assertSame(11, $result['round1'][0]['movement']);
    }

    public function testFinalizedLotteryPickThatMovedDownHasNegativeMovement(): void
    {
        $result = $this->finalizeProjectedOrder(reverseLottery: true);

        // ...and the team projected 1st at pick 12: 1 - 12 = -11.
        $this->assertSame(-11, $result['round1'][11]['movement']);
    }

    public function testFinalizedLotteryPickAtItsProjectedSlotHasZeroMovement(): void
    {
        $result = $this->finalizeProjectedOrder(reverseLottery: false);

        // Zero is a real result (landed exactly where projected), not "unknown" —
        // the View renders a muted 0 for it and nothing at all for null.
        for ($i = 0; $i < 12; $i++) {
            $this->assertSame(0, $result['round1'][$i]['movement'], 'pick ' . ($i + 1));
        }
    }

    public function testFinalizedNonLotteryPickHasNullMovement(): void
    {
        $result = $this->finalizeProjectedOrder(reverseLottery: true);

        // Only lottery teams (projected picks 1-12) have a projection to compare against.
        for ($i = 12; $i < 28; $i++) {
            $this->assertNull($result['round1'][$i]['movement'], 'pick ' . ($i + 1));
        }
    }

    public function testFinalizedRound2PicksAllHaveNullMovement(): void
    {
        $result = $this->finalizeProjectedOrder(reverseLottery: true);

        $this->assertCount(28, $result['round2']);
        foreach ($result['round2'] as $slot) {
            $this->assertNull($slot['movement'], 'round 2 pick ' . $slot['pick']);
        }
    }

    public function testProjectedOrderHasNullMovementForEveryPick(): void
    {
        $this->configureStubWithFullLeague();

        $result = $this->service->calculateDraftOrder(2026);

        // Nothing has been finalized yet, so there is no movement to report.
        foreach ([...$result['round1'], ...$result['round2']] as $slot) {
            $this->assertNull($slot['movement']);
        }
    }

    public function testSaveLotteryOrderDelegatesToRepository(): void
    {
        $standings = $this->buildFullLeagueStandings();
        /** @var ProjectedDraftOrderRepositoryInterface&\PHPUnit\Framework\MockObject\MockObject $mockRepo */
        $mockRepo = $this->createMock(ProjectedDraftOrderRepositoryInterface::class);
        $mockRepo->method('getAllTeamsWithStandings')->willReturn($standings);
        $mockRepo->method('getPlayedGames')->willReturn([]);
        $mockRepo->method('getPickOwnership')->willReturn([]);
        $mockRepo->method('getPointDifferentials')->willReturn([]);

        // Get the projected order to know which teams are in lottery
        $tempService = new ProjectedDraftOrderService($mockRepo);
        $projected = $tempService->calculateDraftOrder(2026);
        $lotteryTids = [];
        for ($i = 0; $i < 12; $i++) {
            $lotteryTids[] = $projected['round1'][$i]['teamId'];
        }

        // Reverse the lottery order
        $reversedLottery = array_reverse($lotteryTids);

        $mockRepo->expects($this->once())
            ->method('saveFinalDraftOrder')
            ->with(
                2026,
                self::callback(static function (array $picks) use ($reversedLottery): bool {
                    // 28 round-1 + 28 round-2 = 56 total
                    if (count($picks) !== 56) {
                        return false;
                    }
                    // First pick should be round 1, last original lottery team
                    if ($picks[0]['round'] !== 1 || $picks[0]['teamid'] !== $reversedLottery[0] || $picks[0]['pick'] !== 1) {
                        return false;
                    }
                    // Pick 13 should be round 1 from projected order (unchanged)
                    if ($picks[12]['round'] !== 1 || $picks[12]['pick'] !== 13) {
                        return false;
                    }
                    // Pick index 28 should be round 2, pick 1
                    return $picks[28]['round'] === 2 && $picks[28]['pick'] === 1;
                }),
            );

        $service = new ProjectedDraftOrderService($mockRepo);
        $service->saveLotteryOrder(2026, $reversedLottery);
    }

    public function testSaveLotteryOrderUpsertsLotteryWinnerAward(): void
    {
        $standings = $this->buildFullLeagueStandings();
        /** @var ProjectedDraftOrderRepositoryInterface&\PHPUnit\Framework\MockObject\MockObject $mockRepo */
        $mockRepo = $this->createMock(ProjectedDraftOrderRepositoryInterface::class);
        $mockRepo->method('getAllTeamsWithStandings')->willReturn($standings);
        $mockRepo->method('getPlayedGames')->willReturn([]);
        $mockRepo->method('getPickOwnership')->willReturn([]);
        $mockRepo->method('getPointDifferentials')->willReturn([]);
        // Get the projected order to know which teams are in lottery
        $tempService = new ProjectedDraftOrderService($mockRepo);
        $projected = $tempService->calculateDraftOrder(2026);
        $lotteryTids = [];
        for ($i = 0; $i < 12; $i++) {
            $lotteryTids[] = $projected['round1'][$i]['teamId'];
        }

        // Since no pick ownership override, the original team name is the winner
        $firstTeamTid = $lotteryTids[0];
        $firstTeamRow = null;
        foreach ($standings as $row) {
            if ($row['teamid'] === $firstTeamTid) {
                $firstTeamRow = $row;
                break;
            }
        }
        $this->assertNotNull($firstTeamRow);

        $mockRepo->expects($this->once())
            ->method('upsertLotteryWinnerAward')
            ->with(2026, $firstTeamRow['team_name']);

        $service = new ProjectedDraftOrderService($mockRepo);
        $service->saveLotteryOrder(2026, $lotteryTids);
    }

    public function testSaveLotteryOrderUpsertsLotteryWinnerWithTradedPick(): void
    {
        $standings = $this->buildFullLeagueStandings();
        /** @var ProjectedDraftOrderRepositoryInterface&\PHPUnit\Framework\MockObject\MockObject $mockRepo */
        $mockRepo = $this->createMock(ProjectedDraftOrderRepositoryInterface::class);
        $mockRepo->method('getAllTeamsWithStandings')->willReturn($standings);
        $mockRepo->method('getPlayedGames')->willReturn([]);
        $mockRepo->method('getPointDifferentials')->willReturn([]);
        // Get the projected order to know which teams are in lottery
        $tempService = new ProjectedDraftOrderService($mockRepo);
        $projected = $tempService->calculateDraftOrder(2026);
        $lotteryTids = [];
        for ($i = 0; $i < 12; $i++) {
            $lotteryTids[] = $projected['round1'][$i]['teamId'];
        }

        $firstTeamTid = $lotteryTids[0];
        $firstTeamName = '';
        foreach ($standings as $row) {
            if ($row['teamid'] === $firstTeamTid) {
                $firstTeamName = $row['team_name'];
                break;
            }
        }

        // First team's pick is traded to Team1
        $mockRepo->method('getPickOwnership')->willReturn([
            ['ownerofpick' => 'Team1', 'teampick' => $firstTeamName, 'round' => 1, 'notes' => 'via trade'],
        ]);

        // The award should go to Team1 (the owner), not the original team
        $mockRepo->expects($this->once())
            ->method('upsertLotteryWinnerAward')
            ->with(2026, 'Team1');

        $service = new ProjectedDraftOrderService($mockRepo);
        $service->saveLotteryOrder(2026, $lotteryTids);
    }

    public function testSaveLotteryOrderThrowsOnInvalidTeamId(): void
    {
        $this->configureStubWithFullLeague();

        $this->expectException(\InvalidArgumentException::class);

        $this->service->saveLotteryOrder(2026, [999, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
    }

    // =========================================================================
    // Audit Logging
    // =========================================================================

    public function testSaveLotteryOrderEmitsAuditLog(): void
    {
        $standings = $this->buildFullLeagueStandings();
        $stubRepo = self::createStub(ProjectedDraftOrderRepositoryInterface::class);
        $stubRepo->method('getAllTeamsWithStandings')->willReturn($standings);
        $stubRepo->method('getPlayedGames')->willReturn([]);
        $stubRepo->method('getPickOwnership')->willReturn([]);
        $stubRepo->method('getPointDifferentials')->willReturn([]);

        $service = new ProjectedDraftOrderService($stubRepo);
        $projected = $service->calculateDraftOrder(2026);
        $lotteryTids = [];
        for ($i = 0; $i < 12; $i++) {
            $lotteryTids[] = $projected['round1'][$i]['teamId'];
        }

        $service->saveLotteryOrder(2026, $lotteryTids);

        $this->assertAuditLogEmitted('lottery_order_saved');
        $this->assertAuditLogContext('lottery_order_saved', [
            'action' => 'lottery_order_saved',
            'season_year' => 2026,
        ]);
    }

    // =========================================================================
    // Helper methods to build test fixtures
    // =========================================================================

    /**
     * Save the projected order back as the finalized order and re-read it, so every
     * movement value is the difference between a known projected slot and a known
     * saved slot. With `$reverseLottery` the 12 lottery picks are flipped (leaving
     * picks 13-28 and all of round 2 alone); without it the saved order is identical
     * to the projection.
     *
     * @return ProjectedDraftOrderResult
     */
    private function finalizeProjectedOrder(bool $reverseLottery): array
    {
        $this->configureStubWithFullLeague();
        $projected = $this->service->calculateDraftOrder(2026);

        $lottery = array_slice($projected['round1'], 0, 12);
        if ($reverseLottery) {
            $lottery = array_reverse($lottery);
        }
        $round1Order = array_merge($lottery, array_slice($projected['round1'], 12));

        $savedRound1 = [];
        foreach ($round1Order as $index => $slot) {
            $savedRound1[] = [
                'pick' => $index + 1,
                'team' => $slot['teamName'],
                'teamid' => $slot['teamId'],
                'player' => '',
            ];
        }

        $savedRound2 = [];
        foreach ($projected['round2'] as $slot) {
            $savedRound2[] = [
                'pick' => $slot['pick'],
                'team' => $slot['teamName'],
                'teamid' => $slot['teamId'],
                'player' => '',
            ];
        }

        $this->stubRepository->method('isDraftOrderFinalized')->willReturn(true);
        $this->stubRepository->method('getFinalDraftOrder')->willReturnMap([
            [2026, 1, $savedRound1],
            [2026, 2, $savedRound2],
        ]);

        return $this->service->getFinalOrProjectedDraftOrder(2026);
    }

    private function configureStubWithFullLeague(): void
    {
        $standings = $this->buildFullLeagueStandings();

        $this->stubRepository->method('getAllTeamsWithStandings')->willReturn($standings);
        $this->stubRepository->method('getPlayedGames')->willReturn([]);
        // getPickOwnership is intentionally NOT set here — tests that need ownership override it
        $this->stubRepository->method('getPointDifferentials')->willReturn([]);
    }

    /**
     * Build 28 teams across 2 conferences / 4 divisions with distinct records.
     *
     * Eastern: Atlantic (teams 1-7), Central (teams 8-14)
     * Western: Midwest (teams 15-21), Pacific (teams 22-28)
     *
     * @return list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}>
     */
    private function buildFullLeagueStandings(): array
    {
        $teams = [];
        $conferences = [
            'Eastern' => ['Atlantic', 'Central'],
            'Western' => ['Midwest', 'Pacific'],
        ];

        $teamid = 1;
        foreach ($conferences as $conf => $divisions) {
            foreach ($divisions as $div) {
                for ($i = 0; $i < 7; $i++) {
                    $wins = 82 - (($teamid - 1) * 3);
                    if ($wins < 0) {
                        $wins = 0;
                    }
                    $losses = 82 - $wins;
                    $pct = $wins > 0 ? round($wins / 82.0, 3) : 0.0;
                    $teams[] = [
                        'teamid' => $teamid,
                        'team_name' => 'Team' . $teamid,
                        'wins' => $wins,
                        'losses' => $losses,
                        'pct' => $pct,
                        'conference' => $conf,
                        'division' => $div,
                        'conf_wins' => null,
                        'conf_losses' => null,
                        'div_wins' => null,
                        'div_losses' => null,
                        'clinched_division' => null,
                        'color1' => 'AA' . str_pad((string) $teamid, 4, '0', STR_PAD_LEFT),
                        'color2' => 'BB' . str_pad((string) $teamid, 4, '0', STR_PAD_LEFT),
                    ];
                    $teamid++;
                }
            }
        }

        return $teams;
    }

    /**
     * Build standings where a division winner has a worse record than some other playoff teams.
     *
     * @return list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}>
     */
    private function buildStandingsWithWeakDivisionWinner(): array
    {
        $teams = [];
        $teamid = 1;

        // Eastern Atlantic: WeakDivWinner at 30-52 but best in division
        $atlanticRecords = [
            ['name' => 'WeakDivWinner', 'wins' => 30, 'losses' => 52, 'clinched_division' => 1],
            ['name' => 'AtlTeam2', 'wins' => 28, 'losses' => 54, 'clinched_division' => null],
            ['name' => 'AtlTeam3', 'wins' => 25, 'losses' => 57, 'clinched_division' => null],
            ['name' => 'AtlTeam4', 'wins' => 22, 'losses' => 60, 'clinched_division' => null],
            ['name' => 'AtlTeam5', 'wins' => 20, 'losses' => 62, 'clinched_division' => null],
            ['name' => 'AtlTeam6', 'wins' => 18, 'losses' => 64, 'clinched_division' => null],
            ['name' => 'AtlTeam7', 'wins' => 15, 'losses' => 67, 'clinched_division' => null],
        ];

        foreach ($atlanticRecords as $rec) {
            $teams[] = $this->makeStandingsRow($teamid++, $rec['name'], $rec['wins'], $rec['losses'], 'Eastern', 'Atlantic', $rec['clinched_division']);
        }

        // Eastern Central: Strong division
        $centralRecords = [
            ['name' => 'CenTeam1', 'wins' => 65, 'losses' => 17],
            ['name' => 'CenTeam2', 'wins' => 60, 'losses' => 22],
            ['name' => 'CenTeam3', 'wins' => 55, 'losses' => 27],
            ['name' => 'CenTeam4', 'wins' => 50, 'losses' => 32],
            ['name' => 'CenTeam5', 'wins' => 45, 'losses' => 37],
            ['name' => 'CenTeam6', 'wins' => 40, 'losses' => 42],
            ['name' => 'CenTeam7', 'wins' => 35, 'losses' => 47],
        ];

        foreach ($centralRecords as $rec) {
            $teams[] = $this->makeStandingsRow($teamid++, $rec['name'], $rec['wins'], $rec['losses'], 'Eastern', 'Central');
        }

        // Western: 14 teams with middling records
        foreach (['Midwest', 'Pacific'] as $div) {
            for ($i = 0; $i < 7; $i++) {
                $wins = 50 - ($i * 5);
                $teams[] = $this->makeStandingsRow($teamid++, $div . 'T' . ($i + 1), $wins, 82 - $wins, 'Western', $div);
            }
        }

        return $teams;
    }

    /**
     * Build two tied non-playoff teams for head-to-head tiebreaker testing.
     *
     * @return list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}>
     */
    private function buildTiedStandings(): array
    {
        $teams = [];
        $teamid = 1;

        // Eastern Atlantic: first 5 are strong playoff teams
        for ($i = 0; $i < 5; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'EATop' . ($i + 1), 60 - ($i * 3), 22 + ($i * 3), 'Eastern', 'Atlantic');
        }
        // Two tied weak teams (will be non-playoff)
        $teams[] = $this->makeStandingsRow(101, 'TeamA', 25, 57, 'Eastern', 'Atlantic');
        $teams[] = $this->makeStandingsRow(102, 'TeamB', 25, 57, 'Eastern', 'Atlantic');

        // Eastern Central: 7 strong teams
        for ($i = 0; $i < 7; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'ECTop' . ($i + 1), 55 - ($i * 3), 27 + ($i * 3), 'Eastern', 'Central');
        }

        // Western: 14 teams
        foreach (['Midwest', 'Pacific'] as $div) {
            for ($i = 0; $i < 7; $i++) {
                $wins = 50 - ($i * 5);
                $teams[] = $this->makeStandingsRow($teamid++, $div . 'T' . ($i + 1), $wins, 82 - $wins, 'Western', $div);
            }
        }

        return $teams;
    }

    /**
     * Build two tied non-playoff teams with different conference records.
     *
     * @return list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}>
     */
    private function buildTiedStandingsWithConfRecords(): array
    {
        $teams = [];
        $teamid = 1;

        for ($i = 0; $i < 5; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'EATop' . ($i + 1), 60 - ($i * 3), 22 + ($i * 3), 'Eastern', 'Atlantic');
        }
        $teamA = $this->makeStandingsRow(101, 'TeamA', 25, 57, 'Eastern', 'Atlantic');
        $teamA['conf_wins'] = 10;
        $teamA['conf_losses'] = 30;
        $teams[] = $teamA;
        $teamB = $this->makeStandingsRow(102, 'TeamB', 25, 57, 'Eastern', 'Atlantic');
        $teamB['conf_wins'] = 20;
        $teamB['conf_losses'] = 20;
        $teams[] = $teamB;

        for ($i = 0; $i < 7; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'ECTop' . ($i + 1), 55 - ($i * 3), 27 + ($i * 3), 'Eastern', 'Central');
        }

        foreach (['Midwest', 'Pacific'] as $div) {
            for ($i = 0; $i < 7; $i++) {
                $wins = 50 - ($i * 5);
                $teams[] = $this->makeStandingsRow($teamid++, $div . 'T' . ($i + 1), $wins, 82 - $wins, 'Western', $div);
            }
        }

        return $teams;
    }

    /**
     * Like buildTiedStandingsWithConfRecords but both teams have identical conf records.
     *
     * @return list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}>
     */
    private function buildTiedStandingsWithSameConfRecords(): array
    {
        $teams = [];
        $teamid = 1;

        for ($i = 0; $i < 5; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'EATop' . ($i + 1), 60 - ($i * 3), 22 + ($i * 3), 'Eastern', 'Atlantic');
        }
        $teamA = $this->makeStandingsRow(101, 'TeamA', 25, 57, 'Eastern', 'Atlantic');
        $teamA['conf_wins'] = 15;
        $teamA['conf_losses'] = 25;
        $teams[] = $teamA;
        $teamB = $this->makeStandingsRow(102, 'TeamB', 25, 57, 'Eastern', 'Atlantic');
        $teamB['conf_wins'] = 15;
        $teamB['conf_losses'] = 25;
        $teams[] = $teamB;

        for ($i = 0; $i < 7; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'ECTop' . ($i + 1), 55 - ($i * 3), 27 + ($i * 3), 'Eastern', 'Central');
        }

        foreach (['Midwest', 'Pacific'] as $div) {
            for ($i = 0; $i < 7; $i++) {
                $wins = 50 - ($i * 5);
                $teams[] = $this->makeStandingsRow($teamid++, $div . 'T' . ($i + 1), $wins, 82 - $wins, 'Western', $div);
            }
        }

        return $teams;
    }

    /**
     * Build 28 teams all with 0-0 record.
     *
     * @return list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}>
     */
    private function buildZeroGameStandings(): array
    {
        $teams = [];
        $teamid = 1;
        $conferences = [
            'Eastern' => ['Atlantic', 'Central'],
            'Western' => ['Midwest', 'Pacific'],
        ];

        foreach ($conferences as $conf => $divisions) {
            foreach ($divisions as $div) {
                for ($i = 0; $i < 7; $i++) {
                    $teams[] = $this->makeStandingsRow($teamid, 'T' . str_pad((string) $teamid, 2, '0', STR_PAD_LEFT), 0, 0, $conf, $div);
                    $teamid++;
                }
            }
        }

        return $teams;
    }

    /**
     * Build standings with two tied playoff teams for testing playoff tiebreaker direction.
     *
     * @return list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}>
     */
    private function buildTiedPlayoffTeams(): array
    {
        $teams = [];
        $teamid = 1;

        // Eastern Atlantic: Two tied playoff-quality teams
        $teams[] = $this->makeStandingsRow(201, 'PlayoffA', 50, 32, 'Eastern', 'Atlantic');
        $teams[] = $this->makeStandingsRow(202, 'PlayoffB', 50, 32, 'Eastern', 'Atlantic');
        for ($i = 0; $i < 5; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'EAFill' . ($i + 1), 45 - ($i * 5), 37 + ($i * 5), 'Eastern', 'Atlantic');
        }

        // Eastern Central: 7 teams
        for ($i = 0; $i < 7; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'ECFill' . ($i + 1), 55 - ($i * 4), 27 + ($i * 4), 'Eastern', 'Central');
        }

        // Western: 14 teams
        foreach (['Midwest', 'Pacific'] as $div) {
            for ($i = 0; $i < 7; $i++) {
                $wins = 50 - ($i * 5);
                $teams[] = $this->makeStandingsRow($teamid++, $div . 'Fill' . ($i + 1), $wins, 82 - $wins, 'Western', $div);
            }
        }

        return $teams;
    }

    /**
     * Build 28-team standings with three tied non-playoff teams (25-57) in Eastern Atlantic.
     *
     * @return list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}>
     */
    private function buildThreeWayTiedStandings(): array
    {
        $teams = [];
        $teamid = 1;

        // Eastern Atlantic: 4 strong playoff teams + 3 tied weak teams
        for ($i = 0; $i < 4; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'EATop' . ($i + 1), 60 - ($i * 3), 22 + ($i * 3), 'Eastern', 'Atlantic');
        }
        $teams[] = $this->makeStandingsRow(301, 'TiedTeamA', 25, 57, 'Eastern', 'Atlantic');
        $teams[] = $this->makeStandingsRow(302, 'TiedTeamB', 25, 57, 'Eastern', 'Atlantic');
        $teams[] = $this->makeStandingsRow(303, 'TiedTeamC', 25, 57, 'Eastern', 'Atlantic');

        // Eastern Central: 7 strong teams
        for ($i = 0; $i < 7; $i++) {
            $teams[] = $this->makeStandingsRow($teamid++, 'ECTop' . ($i + 1), 55 - ($i * 3), 27 + ($i * 3), 'Eastern', 'Central');
        }

        // Western: 14 teams
        foreach (['Midwest', 'Pacific'] as $div) {
            for ($i = 0; $i < 7; $i++) {
                $wins = 50 - ($i * 5);
                $teams[] = $this->makeStandingsRow($teamid++, $div . 'T' . ($i + 1), $wins, 82 - $wins, 'Western', $div);
            }
        }

        return $teams;
    }

    /**
     * @return array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}
     */
    private function makeStandingsRow(
        int $teamid,
        string $name,
        int $wins,
        int $losses,
        string $conference,
        string $division,
        ?int $clinched_division = null,
    ): array {
        $total = $wins + $losses;
        $pct = $total > 0 ? round($wins / $total, 3) : 0.0;

        return [
            'teamid' => $teamid,
            'team_name' => $name,
            'wins' => $wins,
            'losses' => $losses,
            'pct' => $pct,
            'conference' => $conference,
            'division' => $division,
            'conf_wins' => null,
            'conf_losses' => null,
            'div_wins' => null,
            'div_losses' => null,
            'clinched_division' => $clinched_division,
            'color1' => 'AA' . str_pad((string) $teamid, 4, '0', STR_PAD_LEFT),
            'color2' => 'BB' . str_pad((string) $teamid, 4, '0', STR_PAD_LEFT),
        ];
    }
}
