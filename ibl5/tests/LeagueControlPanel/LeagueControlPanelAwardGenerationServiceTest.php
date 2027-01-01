<?php

declare(strict_types=1);

namespace Tests\LeagueControlPanel;

use JsbParser\LeadersHtmParser;
use LeagueControlPanel\LeagueControlPanelAwardGenerationService;
use LeagueControlPanel\Contracts\LeagueControlPanelRepositoryInterface;
use PHPUnit\Framework\TestCase;
use Voting\Contracts\VotingResultsServiceInterface;

/**
 * @covers \LeagueControlPanel\LeagueControlPanelAwardGenerationService
 */
class LeagueControlPanelAwardGenerationServiceTest extends TestCase
{
    /** @var LeagueControlPanelRepositoryInterface&\PHPUnit\Framework\MockObject\Stub */
    private LeagueControlPanelRepositoryInterface $stubRepository;

    /** @var VotingResultsServiceInterface&\PHPUnit\Framework\MockObject\Stub */
    private VotingResultsServiceInterface $stubVotingService;

    private LeagueControlPanelAwardGenerationService $service;
    private string $tempDir;

    /** @var list<string> */
    private const EXPECTED_CALL_SEQUENCE = [
        'upsertAward|Most Valuable Player (1st)|Player1',
        'upsertAward|Most Valuable Player (2nd)|Player2',
        'upsertAward|Most Valuable Player (3rd)|Player3',
        'upsertAward|Most Valuable Player (4th)|Player4',
        'upsertAward|Most Valuable Player (5th)|Player5',
        'upsertAward|6th Man Award (1st)|Six1',
        'upsertAward|6th Man Award (2nd)|Six2',
        'upsertAward|Rookie of the Year (1st)|Rook1',
        'upsertAward|Rookie of the Year (2nd)|Rook2',
        'upsertAward|Rookie of the Year (3rd)|Rook3',
        'upsertAward|Rookie of the Year (4th)|Rook4',
        'upsertAward|Rookie of the Year (5th)|Rook5',
        'upsertGmAward|BestGM',
        'upsertAward|Defensive Player of the Year (1st)|DPOY1',
        'upsertAward|Defensive Player of the Year (2nd)|DPOY2',
        'upsertAward|Defensive Player of the Year (3rd)|DPOY3',
        'upsertAward|Defensive Player of the Year (4th)|DPOY4',
        'upsertAward|Defensive Player of the Year (5th)|DPOY5',
        'upsertAward|Scoring Leader (1st)|S1',
        'upsertAward|Scoring Leader (2nd)|S2',
        'upsertAward|Scoring Leader (3rd)|S3',
        'upsertAward|Scoring Leader (4th)|S4',
        'upsertAward|Scoring Leader (5th)|S5',
        'upsertAward|Rebounding Leader (1st)|S1',
        'upsertAward|Rebounding Leader (2nd)|S2',
        'upsertAward|Rebounding Leader (3rd)|S3',
        'upsertAward|Rebounding Leader (4th)|S4',
        'upsertAward|Rebounding Leader (5th)|S5',
        'upsertAward|Assists Leader (1st)|S1',
        'upsertAward|Assists Leader (2nd)|S2',
        'upsertAward|Assists Leader (3rd)|S3',
        'upsertAward|Assists Leader (4th)|S4',
        'upsertAward|Assists Leader (5th)|S5',
        'upsertAward|Steals Leader (1st)|S1',
        'upsertAward|Steals Leader (2nd)|S2',
        'upsertAward|Steals Leader (3rd)|S3',
        'upsertAward|Steals Leader (4th)|S4',
        'upsertAward|Steals Leader (5th)|S5',
        'upsertAward|Blocks Leader (1st)|S1',
        'upsertAward|Blocks Leader (2nd)|S2',
        'upsertAward|Blocks Leader (3rd)|S3',
        'upsertAward|Blocks Leader (4th)|S4',
        'upsertAward|Blocks Leader (5th)|S5',
        'upsertAward|All-League First Team|Player1',
        'upsertAward|All-League First Team|Player2',
        'upsertAward|All-League First Team|Player3',
        'upsertAward|All-League First Team|Player4',
        'upsertAward|All-League First Team|Player5',
        'upsertAward|All-League Second Team|Player6',
        'upsertAward|All-League Second Team|Player7',
        'upsertAward|All-League Second Team|JsbB1',
        'upsertAward|All-League Second Team|JsbB2',
        'upsertAward|All-League Second Team|JsbB3',
        'upsertAward|All-League Third Team|JsbC1',
        'upsertAward|All-League Third Team|JsbC2',
        'upsertAward|All-League Third Team|JsbC3',
        'upsertAward|All-League Third Team|JsbC4',
        'upsertAward|All-League Third Team|JsbC5',
        'upsertAward|All-Rookie Team (1st)|Rook1',
        'upsertAward|All-Rookie Team (1st)|Rook2',
        'upsertAward|All-Rookie Team (1st)|Rook3',
        'upsertAward|All-Rookie Team (1st)|Rook4',
        'upsertAward|All-Rookie Team (1st)|Rook5',
        'upsertAward|All-Rookie Team (2nd)|Rook6',
        'upsertAward|All-Rookie Team (2nd)|All Rookie1P1',
        'upsertAward|All-Rookie Team (2nd)|All Rookie1P2',
        'upsertAward|All-Rookie Team (2nd)|All Rookie1P3',
        'upsertAward|All-Rookie Team (2nd)|All Rookie1P4',
        'upsertAward|All-Rookie Team (3rd)|All Rookie2P1',
        'upsertAward|All-Rookie Team (3rd)|All Rookie2P2',
        'upsertAward|All-Rookie Team (3rd)|All Rookie2P3',
        'upsertAward|All-Rookie Team (3rd)|All Rookie2P4',
        'upsertAward|All-Rookie Team (3rd)|All Rookie2P5',
        'upsertAward|All-Defensive Team (1st)|All Defense0P1',
        'upsertAward|All-Defensive Team (1st)|All Defense0P2',
        'upsertAward|All-Defensive Team (1st)|All Defense0P3',
        'upsertAward|All-Defensive Team (1st)|All Defense0P4',
        'upsertAward|All-Defensive Team (1st)|All Defense0P5',
        'upsertAward|All-Defensive Team (2nd)|All Defense1P1',
        'upsertAward|All-Defensive Team (2nd)|All Defense1P2',
        'upsertAward|All-Defensive Team (2nd)|All Defense1P3',
        'upsertAward|All-Defensive Team (2nd)|All Defense1P4',
        'upsertAward|All-Defensive Team (2nd)|All Defense1P5',
        'upsertAward|All-Defensive Team (3rd)|All Defense2P1',
        'upsertAward|All-Defensive Team (3rd)|All Defense2P2',
        'upsertAward|All-Defensive Team (3rd)|All Defense2P3',
        'upsertAward|All-Defensive Team (3rd)|All Defense2P4',
        'upsertAward|All-Defensive Team (3rd)|All Defense2P5',
    ];

    protected function setUp(): void
    {
        $this->stubRepository = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $this->stubRepository->method('runInTransaction')->willReturnCallback(static fn (callable $work): mixed => $work());
        $this->stubVotingService = self::createStub(VotingResultsServiceInterface::class);
        $this->service = new LeagueControlPanelAwardGenerationService($this->stubRepository, $this->stubVotingService);
        $this->tempDir = sys_get_temp_dir() . '/award_gen_test_' . uniqid();
        mkdir($this->tempDir);
    }

    protected function tearDown(): void
    {
        $files = glob($this->tempDir . '/*');
        if ($files !== false) {
            foreach ($files as $file) {
                unlink($file);
            }
        }
        rmdir($this->tempDir);
    }

    public function testReturnsErrorForMissingLeadersHtm(): void
    {
        $result = $this->service->generateSeasonAwards(2025, '/nonexistent/Leaders.htm');

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Failed to parse', $result['message']);
        $this->assertSame(0, $result['inserted']);
    }

    public function testInsertsIndividualAwardsFromVotes(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            [
                'title' => 'Most Valuable Player',
                'rows' => [
                    ['name' => 'LeBron James, Lakers', 'votes' => 20, 'pid' => 1],
                    ['name' => 'Stephen Curry, Clippers', 'votes' => 15, 'pid' => 2],
                    ['name' => 'Kevin Durant, Nets', 'votes' => 10, 'pid' => 3],
                    ['name' => 'Giannis, Bucks', 'votes' => 8, 'pid' => 4],
                    ['name' => 'Jokic, Nuggets', 'votes' => 5, 'pid' => 5],
                ],
            ],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        $expectedAwards = [
            [2025, 'Most Valuable Player (1st)', 'LeBron James'],
            [2025, 'Most Valuable Player (2nd)', 'Stephen Curry'],
            [2025, 'Most Valuable Player (3rd)', 'Kevin Durant'],
            [2025, 'Most Valuable Player (4th)', 'Giannis'],
            [2025, 'Most Valuable Player (5th)', 'Jokic'],
        ];

        $callIndex = 0;
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$callIndex, $expectedAwards): int {
                if ($callIndex < count($expectedAwards)) {
                    $expected = $expectedAwards[$callIndex];
                    $this->assertSame($expected[0], $year);
                    $this->assertSame($expected[1], $award);
                    $this->assertSame($expected[2], $name);
                }
                $callIndex++;
                return 1; // inserted
            });

        $leadersPath = $this->writeMinimalLeadersHtm();
        $result = $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertTrue($result['success']);
        $this->assertGreaterThan(0, $result['inserted']);
    }

    public function testInsertsGmOfTheYear(): void
    {
        $mockRepository = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mockRepository->method('runInTransaction')->willReturnCallback(static fn (callable $work): mixed => $work());
        $stubVotingService = self::createStub(VotingResultsServiceInterface::class);
        $service = new LeagueControlPanelAwardGenerationService($mockRepository, $stubVotingService);

        $stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            [
                'title' => 'GM of the Year',
                'rows' => [
                    ['name' => 'BestGM', 'votes' => 20, 'pid' => 0],
                ],
            ],
        ]);

        $mockRepository->expects($this->once())
            ->method('upsertGmAward')
            ->with(2025, 'BestGM')
            ->willReturn(1);

        $mockRepository->method('upsertAward')->willReturn(1);

        $leadersPath = $this->writeMinimalLeadersHtm();
        $result = $service->generateSeasonAwards(2025, $leadersPath);

        $this->assertTrue($result['success']);
    }

    public function testSkipsBlankBallotLabels(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            [
                'title' => 'Most Valuable Player',
                'rows' => [
                    ['name' => '(No Selection Recorded)', 'votes' => 5, 'pid' => 0],
                    ['name' => 'Real Player, Team', 'votes' => 3, 'pid' => 1],
                ],
            ],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        $capturedNames = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$capturedNames): int {
                if (str_starts_with($award, 'Most Valuable Player')) {
                    $capturedNames[] = $name;
                }
                return 1;
            });

        $leadersPath = $this->writeMinimalLeadersHtm();
        $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertNotContains('(No Selection Recorded)', $capturedNames);
        $this->assertContains('Real Player', $capturedNames);
    }

    public function testAllLeagueTeamsUseVoteThenJsbFill(): void
    {
        // 7 MVP vote-getters (fills first team + 2 of second team)
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            [
                'title' => 'Most Valuable Player',
                'rows' => [
                    ['name' => 'Player1, T1', 'votes' => 20, 'pid' => 1],
                    ['name' => 'Player2, T2', 'votes' => 18, 'pid' => 2],
                    ['name' => 'Player3, T3', 'votes' => 15, 'pid' => 3],
                    ['name' => 'Player4, T4', 'votes' => 12, 'pid' => 4],
                    ['name' => 'Player5, T5', 'votes' => 10, 'pid' => 5],
                    ['name' => 'Player6, T6', 'votes' => 8, 'pid' => 6],
                    ['name' => 'Player7, T7', 'votes' => 5, 'pid' => 7],
                ],
            ],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        /** @var array<string, list<string>> $awardsByTeam */
        $awardsByTeam = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$awardsByTeam): int {
                if (str_starts_with($award, 'All-League')) {
                    $awardsByTeam[$award][] = $name;
                }
                return 1;
            });

        $leadersPath = $this->writeLeadersHtmWithTeams();
        $this->service->generateSeasonAwards(2025, $leadersPath);

        // First team should have players 1-5 from votes
        $this->assertSame(['Player1', 'Player2', 'Player3', 'Player4', 'Player5'], $awardsByTeam['All-League First Team'] ?? []);

        // Second team: players 6-7 from votes + 3 from JSB fill
        $secondTeam = $awardsByTeam['All-League Second Team'] ?? [];
        $this->assertSame('Player6', $secondTeam[0]);
        $this->assertSame('Player7', $secondTeam[1]);
        $this->assertCount(5, $secondTeam);
    }

    public function testDuplicatePlayersSkippedInTeamFill(): void
    {
        // Player1 appears in both votes and JSB — should not be added twice
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            [
                'title' => 'Most Valuable Player',
                'rows' => [
                    ['name' => 'Player1, T1', 'votes' => 20, 'pid' => 1],
                ],
            ],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        $allNames = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$allNames): int {
                if (str_starts_with($award, 'All-League')) {
                    $allNames[] = $name;
                }
                return 1;
            });

        // JSB has Player1 on All-League 1st team — should be skipped in fill
        $leadersPath = $this->writeLeadersHtmWithDuplicatePlayer();
        $this->service->generateSeasonAwards(2025, $leadersPath);

        // Player1 should appear exactly once across all teams
        $player1Count = count(array_filter($allNames, static fn (string $n): bool => $n === 'Player1'));
        $this->assertSame(1, $player1Count);
    }

    public function testCountsInsertedVsSkipped(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        $callCount = 0;
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function () use (&$callCount): int {
                $callCount++;
                // Alternate between inserted (1) and already exists (2)
                return ($callCount % 2 === 0) ? 2 : 1;
            });

        $leadersPath = $this->writeMinimalLeadersHtm();
        $result = $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertTrue($result['success']);
        $this->assertGreaterThan(0, $result['inserted']);
        $this->assertGreaterThan(0, $result['skipped']);
        $this->assertSame($result['inserted'] + $result['skipped'], (int) preg_replace('/.*Total: (\d+)\..*/', '$1', $result['message']));
    }

    public function testRepositoryCallSequenceIsPinned(): void
    {
        $mvpRows = [];
        for ($i = 1; $i <= 7; $i++) {
            $mvpRows[] = ['name' => 'Player' . $i . ', T' . $i, 'votes' => 30 - $i, 'pid' => $i];
        }
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => $mvpRows],
            [
                'title' => 'Sixth Man of the Year',
                'rows' => [
                    ['name' => 'Six1, T', 'votes' => 5, 'pid' => 21],
                    ['name' => 'Six2, T', 'votes' => 4, 'pid' => 22],
                ],
            ],
            [
                'title' => 'Rookie of the Year',
                'rows' => [
                    ['name' => 'Rook1, T', 'votes' => 9, 'pid' => 31],
                    ['name' => 'Rook2, T', 'votes' => 8, 'pid' => 32],
                    ['name' => 'Rook3, T', 'votes' => 7, 'pid' => 33],
                    ['name' => 'Rook4, T', 'votes' => 6, 'pid' => 34],
                    ['name' => 'Rook5, T', 'votes' => 5, 'pid' => 35],
                    ['name' => 'Rook6, T', 'votes' => 4, 'pid' => 36],
                ],
            ],
            [
                'title' => 'GM of the Year',
                'rows' => [
                    ['name' => 'BestGM', 'votes' => 20, 'pid' => 0],
                ],
            ],
        ]);

        /** @var list<string> $calls */
        $calls = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$calls): int {
                $calls[] = "upsertAward|{$award}|{$name}";
                return 1;
            });
        $this->stubRepository->method('upsertGmAward')
            ->willReturnCallback(function (int $year, string $name) use (&$calls): int {
                $calls[] = "upsertGmAward|{$name}";
                return 1;
            });

        $leadersPath = $this->writeLeadersHtmWithTeams();
        $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertSame(self::EXPECTED_CALL_SEQUENCE, $calls);
    }

    public function testGmAwardAlreadyExistingCountsAsSkipped(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            [
                'title' => 'GM of the Year',
                'rows' => [
                    ['name' => 'BestGM', 'votes' => 20, 'pid' => 0],
                ],
            ],
        ]);

        $awardCalls = 0;
        $this->stubRepository->method('upsertGmAward')->willReturn(2);
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function () use (&$awardCalls): int {
                $awardCalls++;
                return 1;
            });

        $leadersPath = $this->writeMinimalLeadersHtm();
        $result = $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertSame(1, $result['skipped']);
        $this->assertSame($awardCalls, $result['inserted']);
    }

    public function testMissingLeadersHtmWritesNothing(): void
    {
        $mockRepository = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mockRepository->expects($this->never())->method('upsertAward');
        $mockRepository->expects($this->never())->method('upsertGmAward');

        $stubVotingService = self::createStub(VotingResultsServiceInterface::class);
        $stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            [
                'title' => 'GM of the Year',
                'rows' => [
                    ['name' => 'BestGM', 'votes' => 20, 'pid' => 0],
                ],
            ],
        ]);
        $service = new LeagueControlPanelAwardGenerationService($mockRepository, $stubVotingService);

        $result = $service->generateSeasonAwards(2025, '/nonexistent/Leaders.htm');

        $this->assertFalse($result['success']);
        $this->assertSame(0, $result['inserted']);
        $this->assertSame(0, $result['skipped']);
    }

    public function testVoteGettersBeyondFifteenNeverReachTeamAwards(): void
    {
        $mvpRows = [];
        for ($i = 1; $i <= 17; $i++) {
            $mvpRows[] = ['name' => 'Player' . $i . ', T' . $i, 'votes' => 40 - $i, 'pid' => $i];
        }
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => $mvpRows],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        /** @var array<string, list<string>> $awardsByTeam */
        $awardsByTeam = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$awardsByTeam): int {
                if (str_starts_with($award, 'All-League')) {
                    $awardsByTeam[$award][] = $name;
                }
                return 1;
            });

        $leadersPath = $this->writeLeadersHtmWithTeams();
        $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertSame(
            ['Player11', 'Player12', 'Player13', 'Player14', 'Player15'],
            $awardsByTeam['All-League Third Team'] ?? []
        );

        $allLeague = array_merge(...array_values($awardsByTeam));
        $this->assertCount(15, $allLeague);
        $this->assertNotContains('Player16', $allLeague);
        $this->assertNotContains('Player17', $allLeague);
    }

    public function testEmptyVoteCategoriesFillTeamsFromJsbAndWriteNoRankedVoteAwards(): void
    {
        $mockRepository = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mockRepository->method('runInTransaction')->willReturnCallback(static fn (callable $work): mixed => $work());
        $stubVotingService = self::createStub(VotingResultsServiceInterface::class);
        $service = new LeagueControlPanelAwardGenerationService($mockRepository, $stubVotingService);

        $stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        $mockRepository->expects($this->never())->method('upsertGmAward');

        /** @var list<array{string, string}> $captured */
        $captured = [];
        $mockRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$captured): int {
                $captured[] = [$award, $name];
                return 1;
            });

        $leadersPath = $this->writeLeadersHtmWithTeams();
        $service->generateSeasonAwards(2025, $leadersPath);

        /** @var array<string, list<string>> $awardsByTeam */
        $awardsByTeam = [];
        foreach ($captured as [$award, $name]) {
            $this->assertFalse(str_starts_with($award, 'Most Valuable Player'), $award);
            $this->assertFalse(str_starts_with($award, '6th Man Award'), $award);
            $this->assertFalse(str_starts_with($award, 'Rookie of the Year'), $award);
            if (str_starts_with($award, 'All-League')) {
                $awardsByTeam[$award][] = $name;
            }
        }

        $this->assertSame(['JsbA1', 'JsbA2', 'JsbA3', 'JsbA4', 'JsbA5'], $awardsByTeam['All-League First Team'] ?? []);
        $this->assertSame(['JsbB1', 'JsbB2', 'JsbB3', 'JsbB4', 'JsbB5'], $awardsByTeam['All-League Second Team'] ?? []);
        $this->assertSame(['JsbC1', 'JsbC2', 'JsbC3', 'JsbC4', 'JsbC5'], $awardsByTeam['All-League Third Team'] ?? []);
    }

    public function testRankedAwardsStopAtAvailableNames(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            [
                'title' => 'Sixth Man of the Year',
                'rows' => [
                    ['name' => 'Six1, T', 'votes' => 5, 'pid' => 21],
                    ['name' => 'Six2, T', 'votes' => 4, 'pid' => 22],
                ],
            ],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        /** @var list<string> $captured */
        $captured = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$captured): int {
                if (str_starts_with($award, '6th Man Award')) {
                    $captured[] = $award;
                }
                return 1;
            });

        $leadersPath = $this->writeMinimalLeadersHtm();
        $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertSame(['6th Man Award (1st)', '6th Man Award (2nd)'], $captured);
    }

    public function testAllDefensiveTeamsAreWrittenFromLeadersHtmInOrder(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        /** @var array<string, list<string>> $awardsByTeam */
        $awardsByTeam = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$awardsByTeam): int {
                if (str_starts_with($award, 'All-Defensive')) {
                    $awardsByTeam[$award][] = $name;
                }
                return 1;
            });

        $leadersPath = $this->writeLeadersHtmWithTeams();
        $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertSame(
            ['All Defense0P1', 'All Defense0P2', 'All Defense0P3', 'All Defense0P4', 'All Defense0P5'],
            $awardsByTeam['All-Defensive Team (1st)'] ?? []
        );
        $this->assertSame(
            ['All Defense1P1', 'All Defense1P2', 'All Defense1P3', 'All Defense1P4', 'All Defense1P5'],
            $awardsByTeam['All-Defensive Team (2nd)'] ?? []
        );
        $this->assertSame(
            ['All Defense2P1', 'All Defense2P2', 'All Defense2P3', 'All Defense2P4', 'All Defense2P5'],
            $awardsByTeam['All-Defensive Team (3rd)'] ?? []
        );
    }

    public function testSuccessMessageReportsExactCounts(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            [
                'title' => 'GM of the Year',
                'rows' => [
                    ['name' => 'BestGM', 'votes' => 20, 'pid' => 0],
                ],
            ],
        ]);

        $this->stubRepository->method('upsertGmAward')->willReturn(1);
        $awardCalls = 0;
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function () use (&$awardCalls): int {
                $awardCalls++;
                return $awardCalls === 1 ? 1 : 2;
            });

        $leadersPath = $this->writeMinimalLeadersHtm();
        $result = $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertSame('Season awards generated: 2 inserted, 74 already existed. Total: 76.', $result['message']);
    }

    public function testConstructorTakesOnlyRepositoryAndVotingService(): void
    {
        $constructor = (new \ReflectionClass(LeagueControlPanelAwardGenerationService::class))->getConstructor();
        $this->assertNotNull($constructor);

        $typeNames = [];
        foreach ($constructor->getParameters() as $param) {
            $type = $param->getType();
            $this->assertInstanceOf(\ReflectionNamedType::class, $type);
            $typeNames[] = $type->getName();
        }

        $this->assertSame(
            [LeagueControlPanelRepositoryInterface::class, VotingResultsServiceInterface::class],
            $typeNames
        );
    }

    public function testServiceHoldsOnlyRepositoryAndVotingServiceProperties(): void
    {
        $propertyTypes = [];
        foreach ((new \ReflectionClass(LeagueControlPanelAwardGenerationService::class))->getProperties() as $prop) {
            $type = $prop->getType();
            $this->assertInstanceOf(\ReflectionNamedType::class, $type);
            $propertyTypes[$prop->getName()] = $type->getName();
        }

        $this->assertSame(
            [
                'repository' => LeagueControlPanelRepositoryInterface::class,
                'votingResultsService' => VotingResultsServiceInterface::class,
            ],
            $propertyTypes
        );
    }

    public function testPublicMethodsAreGenerationAndTheSharedNote(): void
    {
        $names = array_map(
            static fn (\ReflectionMethod $method): string => $method->getName(),
            (new \ReflectionClass(LeagueControlPanelAwardGenerationService::class))
                ->getMethods(\ReflectionMethod::IS_PUBLIC)
        );
        sort($names);

        $this->assertSame(['__construct', 'generateSeasonAwards', 'unlinkedNote'], $names);
    }

    public function testServiceCallsOnlyAwardRepositoryMethods(): void
    {
        $mockRepository = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mockRepository->expects($this->never())->method(
            self::logicalNot(self::logicalOr(
                self::equalTo('upsertAward'),
                self::equalTo('upsertGmAward'),
                self::equalTo('leaderSpotIsFilled'),
                self::equalTo('findPlayerName'),
                self::equalTo('renameAward'),
                self::equalTo('findHeldAwards'),
                self::equalTo('deleteAward'),
                self::equalTo('runInTransaction'),
                self::equalTo('findAwardPids'),
                self::equalTo('awardHasNoPid'),
            ))
        );
        $mockRepository->method('runInTransaction')->willReturnCallback(static fn (callable $work): mixed => $work());
        $mockRepository->method('upsertAward')->willReturn(1);
        $mockRepository->method('upsertGmAward')->willReturn(1);

        $stubVoting = self::createStub(VotingResultsServiceInterface::class);
        $stubVoting->method('getEndOfYearResults')->willReturn([
            [
                'title' => 'Most Valuable Player',
                'rows' => [['name' => 'Player1, T1', 'votes' => 10, 'pid' => 1]],
            ],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            [
                'title' => 'GM of the Year',
                'rows' => [['name' => 'BestGM', 'votes' => 5, 'pid' => 0]],
            ],
        ]);

        $service = new LeagueControlPanelAwardGenerationService($mockRepository, $stubVoting);
        $result = $service->generateSeasonAwards(2025, $this->writeMinimalLeadersHtm());

        $this->assertTrue($result['success']);
    }

    public function testEmptyVoteCategoriesReportZeroInsertedWhenAllAwardsExist(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        $awardCalls = 0;
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function () use (&$awardCalls): int {
                $awardCalls++;
                return 2;
            });

        $leadersPath = $this->writeMinimalLeadersHtm();
        $result = $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertSame(0, $result['inserted']);
        $this->assertSame($awardCalls, $result['skipped']);
    }

    public function testFilledStatLeaderSpotIsSkippedAndCounted(): void
    {
        $this->stubRepository->method('leaderSpotIsFilled')
            ->willReturnCallback(
                static fn (int $year, string $award): bool => $award === 'Scoring Leader (1st)'
            );
        $written = [];
        $result = $this->generateRecordingAwards($written);

        $this->assertArrayNotHasKey('Scoring Leader (1st)', $written);
        $this->assertSame(['S2'], $written['Scoring Leader (2nd)']);
        $this->assertSame(1, $result['skipped']);
    }

    public function testStatLeaderIsWrittenUnderPlayerTableName(): void
    {
        $this->stubRepository->method('findPlayerName')
            ->willReturnCallback(static fn (string $name): ?string => $name === 'S1' ? "S'1" : null);
        $written = [];
        $this->generateRecordingAwards($written);

        $this->assertSame(["S'1"], $written['Scoring Leader (1st)']);
    }

    public function testStatLeaderKeepsLeadersHtmNameWhenNoPlayerMatches(): void
    {
        $this->stubRepository->method('findPlayerName')->willReturn(null);
        $written = [];
        $this->generateRecordingAwards($written);

        $this->assertSame(['S1'], $written['Scoring Leader (1st)']);
    }

    public function testSixthStatLeaderIsNotWritten(): void
    {
        $written = [];
        $this->generateRecordingAwards($written, 6);

        $scoringAwards = array_values(array_filter(
            array_keys($written),
            static fn (string $award): bool => str_starts_with($award, 'Scoring Leader')
        ));
        $this->assertSame(
            [
                'Scoring Leader (1st)',
                'Scoring Leader (2nd)',
                'Scoring Leader (3rd)',
                'Scoring Leader (4th)',
                'Scoring Leader (5th)',
            ],
            $scoringAwards
        );
        $this->assertNotContains(['S6'], $written);
    }

    public function testDpoyAndTeamAwardsIgnoreSpotCheckAndUseThePlayerTableName(): void
    {
        $this->stubRepository->method('leaderSpotIsFilled')->willReturn(true);
        $this->stubRepository->method('findPlayerName')->willReturn('Changed');
        $written = [];
        $this->generateRecordingAwards($written);

        // Only the spot check is for stat leaders; every name-only award takes the ibl_plr spelling.
        $this->assertSame(['Changed'], $written['Defensive Player of the Year (1st)']);
        $this->assertSame(array_fill(0, 5, 'Changed'), $written['All-Defensive Team (1st)']);
        $this->assertSame([], preg_grep('/ Leader \(/', array_keys($written)));
    }

    public function testVotedPlayerIsNotRepeatedUnderLeadersHtmSpelling(): void
    {
        $leadersPath = $this->writeLeadersHtmWithTeams();
        $rawName = LeadersHtmParser::parseFile($leadersPath)['teams']['All-League Second Team'][0]['name'];
        $this->stubRepository->method('findPlayerName')
            ->willReturnCallback(static fn (string $name): ?string => $name === $rawName ? "O'Voted" : null);
        $votes = [];
        foreach (["O'Voted", 'V2', 'V3', 'V4', 'V5'] as $i => $name) {
            $votes[] = ['name' => $name . ', T', 'votes' => 10 - $i, 'pid' => $i + 1];
        }
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => $votes],
        ]);
        /** @var array<string, list<string>> $namesByAward */
        $namesByAward = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$namesByAward): int {
                $namesByAward[$award][] = $name;
                return 1;
            });

        $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertContains("O'Voted", $namesByAward['All-League First Team']);
        $this->assertCount(5, $namesByAward['All-League Second Team']);
        $this->assertNotContains("O'Voted", $namesByAward['All-League Second Team']);
        $this->assertNotContains($rawName, $namesByAward['All-League Second Team']);
        $this->assertNotContains($rawName, $namesByAward['All-League Third Team']);
    }

    public function testDpoyAndDefensiveTeamsUsePlayerTableName(): void
    {
        $this->stubRepository->method('findPlayerName')->willReturnCallback(
            static fn (string $name): ?string => ['DPOY1' => "DPOY'1", 'All Defense0P1' => "All Defense0P'1"][$name] ?? null
        );
        $written = [];
        $this->generateRecordingAwards($written);

        $this->assertSame(["DPOY'1"], $written['Defensive Player of the Year (1st)']);
        $this->assertSame(['DPOY2'], $written['Defensive Player of the Year (2nd)']);
        $this->assertSame("All Defense0P'1", $written['All-Defensive Team (1st)'][0]);
    }

    public function testRowsUnderLeadersHtmSpellingAreRenamedBeforeSaving(): void
    {
        $this->stubRepository->method('findPlayerName')
            ->willReturnCallback(static fn (string $name): ?string => $name === 'DPOY1' ? "DPOY'1" : null);
        $searched = [];
        $this->stubRepository->method('findHeldAwards')->willReturnCallback(
            static function (int $year, array $awards, string $name) use (&$searched): array {
                // The team fill also looks up every other player.
                if (!in_array($name, ['DPOY1', "DPOY'1"], true)) {
                    return [];
                }
                $searched[] = $awards;
                return $name === 'DPOY1' ? ['Defensive Player of the Year (1st)'] : [];
            }
        );
        /** @var array<string, list<string>> $written */
        $written = [];
        $renames = [];
        $this->stubRepository->method('renameAward')->willReturnCallback(
            function (int $year, string $award, string $old, string $new) use (&$written, &$renames): int {
                $renames[] = [$year, $award, $old, $new, isset($written['Defensive Player of the Year (1st)'])];
                return 1;
            }
        );
        $this->generateRecordingAwards($written);

        $ranks = [];
        foreach (['(1st)', '(2nd)', '(3rd)', '(4th)', '(5th)'] as $rank) {
            $ranks[] = 'Defensive Player of the Year ' . $rank;
        }
        $this->assertSame([$ranks, $ranks], $searched);
        $this->assertSame([[2025, 'Defensive Player of the Year (1st)', 'DPOY1', "DPOY'1", false]], $renames);
    }

    public function testUnknownAndMatchingNamesAreNotRenamed(): void
    {
        $this->stubRepository->method('findPlayerName')
            ->willReturnCallback(static fn (string $name): ?string => $name === 'DPOY1' ? 'DPOY1' : null);
        $this->stubRepository->method('findHeldAwards')
            ->willReturnCallback(static fn (int $year, array $awards): array => $awards);
        $changes = 0;
        $countChange = static function () use (&$changes): int {
            $changes++;
            return 1;
        };
        $this->stubRepository->method('renameAward')->willReturnCallback($countChange);
        $this->stubRepository->method('deleteAward')->willReturnCallback($countChange);
        $written = [];
        $this->generateRecordingAwards($written);

        $this->assertSame(0, $changes);
        $this->assertSame(['DPOY1'], $written['Defensive Player of the Year (1st)']);
        $this->assertSame(['DPOY2'], $written['Defensive Player of the Year (2nd)']);
    }

    public function testStatLeaderRowsAreNeverRenamed(): void
    {
        $this->stubRepository->method('findPlayerName')
            ->willReturnCallback(static fn (string $name): ?string => $name === 'S1' ? "S'1" : null);
        $renames = 0;
        $this->stubRepository->method('renameAward')->willReturnCallback(function () use (&$renames): int {
            $renames++;
            return 0;
        });
        $this->stubRepository->method('findHeldAwards')
            ->willReturnCallback(static fn (int $year, array $awards): array => $awards);
        $this->stubRepository->method('deleteAward')->willReturnCallback(function () use (&$renames): int {
            $renames++;
            return 0;
        });
        $written = [];
        $this->generateRecordingAwards($written);

        $this->assertSame(0, $renames);
        $this->assertSame(["S'1"], $written['Scoring Leader (1st)']);
    }

    /** @return array<string, array{string, list<string>, list<string>}> leader, renamed rows, deleted rows */
    public static function twiceSavedDpoyLeaders(): array
    {
        $first = 'Defensive Player of the Year (1st)';
        $second = 'Defensive Player of the Year (2nd)';

        return [
            'ranked on one of the rows' => ['DPOY2', [$second], [$first]],
            'ranked on neither row' => ['DPOY3', [], [$first, $second]],
        ];
    }

    /**
     * @param list<string> $renamed
     * @param list<string> $deleted
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('twiceSavedDpoyLeaders')]
    public function testTwiceSavedDpoyKeepsOnlyTheRowThisRunGives(string $leader, array $renamed, array $deleted): void
    {
        $this->stubRepository->method('findPlayerName')
            ->willReturnCallback(static fn (string $name): ?string => $name === $leader ? "O'Leader" : null);
        $this->stubRepository->method('findHeldAwards')->willReturnCallback(
            static fn (int $year, array $awards, string $name): array => $name === $leader
                ? ['Defensive Player of the Year (1st)', 'Defensive Player of the Year (2nd)']
                : []
        );
        $seen = ['rename' => [], 'delete' => []];
        $this->stubRepository->method('renameAward')->willReturnCallback(
            static function (int $year, string $award) use (&$seen): int {
                $seen['rename'][] = $award;
                return 1;
            }
        );
        $this->stubRepository->method('deleteAward')->willReturnCallback(
            static function (int $year, string $award) use (&$seen): int {
                $seen['delete'][] = $award;
                return 1;
            }
        );
        $written = [];
        $this->generateRecordingAwards($written);

        $this->assertSame(['rename' => $renamed, 'delete' => $deleted], $seen);
    }

    /** @return array<string, array{string, list<string>, list<string>}> leader, renamed rows, deleted rows */
    public static function onceSavedDpoyLeaders(): array
    {
        $second = 'Defensive Player of the Year (2nd)';

        return [
            'now ranked higher' => ['DPOY1', [], [$second]],
            'still ranked there' => ['DPOY2', [$second], []],
            'now ranked lower' => ['DPOY3', [], [$second]],
        ];
    }

    /**
     * @param list<string> $renamed
     * @param list<string> $deleted
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('onceSavedDpoyLeaders')]
    public function testOnceSavedDpoyIsRenamedOnlyAtTheRankThisRunGives(string $leader, array $renamed, array $deleted): void
    {
        $changes = $this->recordRowChanges($leader, 'Defensive Player of the Year (2nd)');
        $written = [];
        $this->generateRecordingAwards($written);

        $this->assertSame(['rename' => $renamed, 'delete' => $deleted], $changes->getArrayCopy());
    }

    public function testVotedPlayersOnlyMisspelledRowOnAnotherTeamIsDeleted(): void
    {
        $changes = $this->recordRowChanges('Twin', 'All-League Second Team');
        $stored = $this->captureAllLeague([]);
        $service = new LeagueControlPanelAwardGenerationService($this->stubRepository, $this->mvpVotes([["O'Leader, Jets", 7]]));

        $service->generateSeasonAwards(2025, $this->writeLeaders(allLeagueSecond: [['Twin', 'Jets']]));

        $this->assertSame(['rename' => [], 'delete' => ['All-League Second Team']], $changes->getArrayCopy());
        $this->assertSame([['All-League First Team', "O'Leader", 7]], $stored->getArrayCopy());
    }

    /**
     * Save one award row under a misspelled name, and record how the run changes it.
     *
     * @return \ArrayObject<string, list<string>> Awards renamed and deleted
     */
    private function recordRowChanges(string $misspelled, string $savedAward): \ArrayObject
    {
        /** @var \ArrayObject<string, list<string>> $changes */
        $changes = new \ArrayObject(['rename' => [], 'delete' => []]);
        $this->stubRepository->method('findPlayerName')
            ->willReturnCallback(static fn (string $name): ?string => $name === $misspelled ? "O'Leader" : null);
        $this->stubRepository->method('findHeldAwards')->willReturnCallback(
            static fn (int $year, array $awards, string $name): array => $name === $misspelled
                ? array_values(array_intersect($awards, [$savedAward]))
                : []
        );
        $this->stubRepository->method('renameAward')->willReturnCallback(
            static function (int $year, string $award) use ($changes): int {
                $changes['rename'] = [...$changes['rename'] ?? [], $award];
                return 1;
            }
        );
        $this->stubRepository->method('deleteAward')->willReturnCallback(
            static function (int $year, string $award) use ($changes): int {
                $changes['delete'] = [...$changes['delete'] ?? [], $award];
                return 1;
            }
        );
        return $changes;
    }

    public function testTwiceSavedPlayerKeepsHisOwnRowNotHisNamesakes(): void
    {
        $first = 'Defensive Player of the Year (1st)';
        $second = 'Defensive Player of the Year (2nd)';
        $this->stubNoVotes();
        $this->stubRepository->method('findAwardPids')->willReturnCallback(
            static fn (int $year, string $name, string $team = ''): array => $team === 'Jets' ? [7] : [8]
        );
        $this->stubRepository->method('findPlayerName')->willReturn("Tw'in");
        $this->stubRepository->method('findHeldAwards')->willReturnCallback(
            static fn (int $year, array $awards, string $name, ?int $pid = null): array => $name === 'Twin' && $pid === 8
                ? [$first, $second]
                : []
        );
        $renamed = [];
        $this->stubRepository->method('renameAward')->willReturnCallback(
            static function (int $year, string $award, string $old, string $new, ?int $pid = null) use (&$renamed): int {
                $renamed[] = [$award, $pid];
                return 1;
            }
        );

        $this->service->generateSeasonAwards(2025, $this->writeLeaders(dpoy: [['Twin', 'Jets'], ['Twin', 'Sharks']]));

        $this->assertSame([[$second, 8]], $renamed);
    }

    public function testRowsUnderTwoSpellingsDoNotHoldThePlayerToEitherTeam(): void
    {
        $this->stubNoVotes();
        $this->stubRepository->method('findPlayerName')->willReturn("Twin O'Neal");
        $this->stubRepository->method('findHeldAwards')->willReturnCallback(
            static fn (int $year, array $awards, string $name): array => match ($name) {
                'Twin ONeal' => ['All-League Second Team'],
                'Twin Oneal' => ['All-League Third Team'],
                default => [],
            }
        );
        $stored = $this->captureAllLeague([]);

        $this->service->generateSeasonAwards(
            2025,
            $this->writeLeaders(allLeagueFirst: [['Twin ONeal', 'Jets']], allLeagueSecond: [['Twin Oneal', 'Jets']]),
        );

        $this->assertSame([['All-League First Team', "Twin O'Neal", null]], $stored->getArrayCopy());
    }

    /** @return array<string, array{list<int>, ?int}> ids the name fits, rows the cleanup may touch */
    public static function cleanupScopes(): array
    {
        return [
            'one player' => [[7], 7],
            'nobody on the season roster' => [[], null],
            'two players share the name' => [[7, 8], 0],
        ];
    }

    /** @param list<int> $pids */
    #[\PHPUnit\Framework\Attributes\DataProvider('cleanupScopes')]
    public function testCleanupOnlyTouchesRowsThatCanBeThisPlayer(array $pids, ?int $scope): void
    {
        $this->stubNoVotes();
        $this->stubRepository->method('findAwardPids')->willReturn($pids);
        $this->stubRepository->method('findPlayerName')->willReturn("Tw'in");
        $this->stubRepository->method('findHeldAwards')->willReturnCallback(
            static fn (int $year, array $awards, string $name): array => $name === 'Twin'
                ? ['Defensive Player of the Year (1st)']
                : []
        );
        $scopes = [];
        $this->stubRepository->method('renameAward')->willReturnCallback(
            static function (int $year, string $award, string $old, string $new, ?int $pid = null) use (&$scopes): int {
                $scopes[] = $pid;
                return 1;
            }
        );

        $this->service->generateSeasonAwards(2025, $this->writeLeaders(dpoy: [['Twin', 'Sharks']]));

        $this->assertSame([$scope], $scopes);
    }

    /**
     * Run generation with empty votes and record every name written per award.
     *
     * @param array<string, list<string>> $written
     * @return array{success: bool, message: string, inserted: int, skipped: int}
     */
    private function generateRecordingAwards(array &$written, int $statLeaderCount = 5): array
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([]);
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$written): int {
                $written[$award][] = $name;
                return 1;
            });

        return $this->service->generateSeasonAwards(2025, $this->writeLeadersHtmWithTeams($statLeaderCount));
    }

    public function testVotePidIsPassedOnForRankedAndTeamAwards(): void
    {
        $repository = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $repository->method('runInTransaction')->willReturnCallback(static fn (callable $work): mixed => $work());
        $repository->expects($this->never())->method('findAwardPids');
        // A vote that carries a pid is never unclear, so there is nothing to check afterwards.
        $repository->expects($this->never())->method('awardHasNoPid');
        $calls = [];
        $repository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name, ?int $pid = null) use (&$calls): int {
                $calls[] = [$award, $name, $pid];
                return 1;
            });

        $service = new LeagueControlPanelAwardGenerationService($repository, $this->mvpVotes([['Twin, Sharks', 1]]));
        $service->generateSeasonAwards(2025, $this->writeLeaders());

        $this->assertSame(
            [['Most Valuable Player (1st)', 'Twin', 1], ['All-League First Team', 'Twin', 1]],
            $calls
        );
    }

    public function testVoteWithoutPidLooksUpByNameAndTheTeamInItsLabel(): void
    {
        $repository = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $repository->method('runInTransaction')->willReturnCallback(static fn (callable $work): mixed => $work());
        $repository->expects($this->exactly(2))
            ->method('findAwardPids')
            ->with(2025, 'Twin', 'Sharks')
            ->willReturn([200000002]);
        $pids = [];
        $repository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name, ?int $pid = null) use (&$pids): int {
                $pids[] = $pid;
                return 1;
            });

        $service = new LeagueControlPanelAwardGenerationService($repository, $this->mvpVotes([['Twin, Sharks', 0]]));
        $service->generateSeasonAwards(2025, $this->writeLeaders());

        $this->assertSame([200000002, 200000002], $pids);
    }

    public function testTwoVoteGettersOfOneNameWithTwoPidsAreBothStored(): void
    {
        $stored = $this->captureAllLeague([]);
        $service = new LeagueControlPanelAwardGenerationService(
            $this->stubRepository,
            $this->mvpVotes([['Twin, Sharks', 200000001], ['Twin, Jets', 200000002]]),
        );
        $service->generateSeasonAwards(2025, $this->writeLeaders());

        $this->assertSame(
            [['All-League First Team', 'Twin', 200000001], ['All-League First Team', 'Twin', 200000002]],
            $stored->getArrayCopy()
        );
    }

    /**
     * @return array<string, array{int, list<int>, list<?int>}>
     */
    public static function leadersTwinProvider(): array
    {
        return [
            'another pid gets a spot' => [200000001, [200000002], [200000001, 200000002]],
            'same pid is the same man' => [200000001, [200000001], [200000001]],
            'unknown Leaders.htm pid is the same man' => [200000001, [], [200000001]],
        ];
    }

    /**
     * @param list<int> $leadersPids
     * @param list<?int> $expectedPids
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('leadersTwinProvider')]
    public function testLeadersTwinTakesASpotOnlyWithADifferentKnownPid(int $votePid, array $leadersPids, array $expectedPids): void
    {
        $stored = $this->captureAllLeague(['Jets' => $leadersPids]);
        $service = new LeagueControlPanelAwardGenerationService(
            $this->stubRepository,
            $this->mvpVotes([['Twin, Sharks', $votePid]]),
        );
        $service->generateSeasonAwards(2025, $this->writeLeaders(allLeagueFirst: [['Twin', 'Jets']]));

        $this->assertSame($expectedPids, array_column($stored->getArrayCopy(), 2));
    }

    public function testUnclearVoteGetterBlocksAKnownLeadersTwin(): void
    {
        $stored = $this->captureAllLeague(['Sharks' => [200000001, 200000002], 'Jets' => [200000002]]);
        $service = new LeagueControlPanelAwardGenerationService($this->stubRepository, $this->mvpVotes([['Twin, Sharks', 0]]));
        $service->generateSeasonAwards(2025, $this->writeLeaders(allLeagueFirst: [['Twin', 'Jets']]));

        $this->assertSame([null], array_column($stored->getArrayCopy(), 2));
    }

    public function testEveryAwardStepReportsItsUnclearWinners(): void
    {
        $shared = ['Voter', 'DPOY1', 'Stat1', 'All LeagueP1', 'All DefenseP1'];
        $this->stubRepository->method('findAwardPids')->willReturnCallback(
            static fn (int $year, string $name): array => in_array($name, $shared, true) ? [200000001, 200000002] : [200000003]
        );
        $this->stubRepository->method('awardHasNoPid')->willReturn(true);
        $this->stubRepository->method('upsertAward')->willReturn(1);
        $service = new LeagueControlPanelAwardGenerationService($this->stubRepository, $this->mvpVotes([['Voter, Sharks', 0]]));

        $result = $service->generateSeasonAwards(2025, $this->writeMinimalLeadersHtm());

        preg_match_all('/(?<=\\. )[^.]+(?= is not linked to a player)/', $result['message'], $notes);
        $this->assertSame(
            [
                'Most Valuable Player (1st) for Voter',
                'Defensive Player of the Year (1st) for DPOY1',
                'Scoring Leader (1st) for Stat1',
                'Rebounding Leader (1st) for Stat1',
                'Assists Leader (1st) for Stat1',
                'Steals Leader (1st) for Stat1',
                'Blocks Leader (1st) for Stat1',
                'All-League First Team for Voter',
                'All-League First Team for All LeagueP1',
                'All-Defensive Team (1st) for All DefenseP1',
            ],
            $notes[0]
        );
    }

    /** @return array<string, array{list<int>, bool, ?int, string}> pids, row has no pid, pid written, reason */
    public static function matchCounts(): array
    {
        return [
            'nobody, no pid stored' => [[], true, null, 'no player has that name'],
            'nobody, row has a pid' => [[], false, null, ''],
            'one player' => [[7], true, 7, ''],
            'two players, no pid stored' => [[7, 8], true, null, 'two players share that name'],
            'two players, row has a pid' => [[7, 8], false, null, ''],
        ];
    }

    /** @param list<int> $pids */
    #[\PHPUnit\Framework\Attributes\DataProvider('matchCounts')]
    public function testNoteAndPidFollowTheNumberOfMatches(array $pids, bool $noPid, ?int $pid, string $reason): void
    {
        $repository = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $repository->method('runInTransaction')->willReturnCallback(static fn (callable $work): mixed => $work());
        $repository->method('findAwardPids')->willReturn($pids);
        $repository->method('awardHasNoPid')->willReturn($noPid);
        $repository->expects($this->once())->method('findPlayerName')->with('Twin', $pid)->willReturn("Tw'in");
        $repository->expects($this->once())->method('upsertAward')
            ->with(2025, 'Defensive Player of the Year (1st)', "Tw'in", $pid)->willReturn(1);
        $this->stubNoVotes();
        $service = new LeagueControlPanelAwardGenerationService($repository, $this->stubVotingService);

        $result = $service->generateSeasonAwards(2025, $this->writeLeaders(dpoy: [['Twin', 'Sharks']]));

        $note = $reason === '' ? ''
            : " Defensive Player of the Year (1st) for Tw'in is not linked to a player because {$reason}.";
        $this->assertSame('Season awards generated: 1 inserted, 0 already existed. Total: 1.' . $note, $result['message']);
    }

    /** @return array<string, array{bool, int}> the spot has a row without a pid, writes expected */
    public static function filledSpots(): array
    {
        return ['his row lacks a pid' => [true, 1], 'spot is done' => [false, 0]];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('filledSpots')]
    public function testFilledSpotIsWrittenOnlyToGiveARowItsPid(bool $noPid, int $writes): void
    {
        $repository = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $repository->method('runInTransaction')->willReturnCallback(static fn (callable $work): mixed => $work());
        $repository->method('leaderSpotIsFilled')->willReturn(true);
        $repository->method('awardHasNoPid')->willReturn($noPid);
        $repository->method('findAwardPids')->willReturn([7]);
        $written = [];
        $repository->method('upsertAward')->willReturnCallback(function (int $year, string $award) use (&$written): int {
            $written[] = $award;
            return 2;
        });
        $this->stubNoVotes();
        $service = new LeagueControlPanelAwardGenerationService($repository, $this->stubVotingService);

        $result = $service->generateSeasonAwards(2025, $this->writeLeadersHtmWithTeams(1));

        $this->assertSame(0, $result['inserted']);
        $this->assertCount($writes, array_keys($written, 'Scoring Leader (1st)', true));
    }

    public function testOneManUnderTwoSpellingsTakesOneTeamSpot(): void
    {
        $stored = $this->captureAllLeague([]);
        $service = new LeagueControlPanelAwardGenerationService($this->stubRepository, $this->mvpVotes([["Twin O'Neal, Sharks", 7]]));

        $service->generateSeasonAwards(2025, $this->writeLeaders(allLeagueFirst: [['twin ONeal', 'Jets']]));

        $this->assertSame([['All-League First Team', "Twin O'Neal", 7]], $stored->getArrayCopy());
    }

    public function testAccentedLetterInAnotherCaseIsTheSameMan(): void
    {
        $stored = $this->captureAllLeague([]);
        $service = new LeagueControlPanelAwardGenerationService($this->stubRepository, $this->mvpVotes([['Émile Twin, Sharks', 7]]));

        $service->generateSeasonAwards(2025, $this->writeLeaders(allLeagueFirst: [['émile Twin', 'Jets']]));

        $this->assertSame([['All-League First Team', 'Émile Twin', 7]], $stored->getArrayCopy());
    }

    public function testNoteBlamesASharedNameOnlyFromTwoMatchesUp(): void
    {
        $reasons = array_map(
            static fn (int $matches): string => LeagueControlPanelAwardGenerationService::unlinkedNote('MVP', 'Twin', $matches),
            [1, 2]
        );

        $this->assertSame(
            [
                'MVP for Twin is not linked to a player because no player has that name.',
                'MVP for Twin is not linked to a player because two players share that name.',
            ],
            $reasons
        );
    }

    public function testSkippedSharedNameIsReportedForItsOwnLeadersListOnly(): void
    {
        $this->stubRepository->method('findAwardPids')->willReturn([200000001, 200000002]);
        $this->stubRepository->method('awardHasNoPid')->willReturn(false);
        $this->stubRepository->method('upsertAward')->willReturn(1);
        $service = new LeagueControlPanelAwardGenerationService($this->stubRepository, $this->mvpVotes([['Twin, Sharks', 0]]));

        $result = $service->generateSeasonAwards(
            2025,
            $this->writeLeaders(allLeagueFirst: [['Twin', 'Jets']], allLeagueSecond: [['Other', 'Jets']]),
        );

        // The Second and Third Teams also look at the higher list and say nothing about it.
        $this->assertStringEndsWith(
            ' Total: 3. Twin was skipped for All-League First Team because two players share that name and one already has a spot.',
            $result['message']
        );
        $this->assertSame(1, substr_count($result['message'], 'was skipped'));
    }

    public function testSkippedPlayerWithAUniqueNameIsNotReported(): void
    {
        $this->stubRepository->method('findAwardPids')->willReturn([200000001]);
        $this->stubRepository->method('upsertAward')->willReturn(1);
        $service = new LeagueControlPanelAwardGenerationService($this->stubRepository, $this->mvpVotes([['Solo, Sharks', 200000001]]));

        $result = $service->generateSeasonAwards(2025, $this->writeLeaders(allLeagueFirst: [['Solo', 'Sharks']]));

        $this->assertStringEndsWith(' Total: 2.', $result['message']);
    }

    private function stubNoVotes(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([]);
    }

    /**
     * @param list<array{string, int}> $votes [vote label, pid]
     * @return VotingResultsServiceInterface&\PHPUnit\Framework\MockObject\Stub
     */
    private function mvpVotes(array $votes): VotingResultsServiceInterface
    {
        $rows = [];
        foreach ($votes as [$label, $pid]) {
            $rows[] = ['name' => $label, 'votes' => 10, 'pid' => $pid];
        }
        $stub = self::createStub(VotingResultsServiceInterface::class);
        $stub->method('getEndOfYearResults')->willReturn([['title' => 'Most Valuable Player', 'rows' => $rows]]);
        return $stub;
    }

    /**
     * @param array<string, list<int>> $pidsByTeam
     * @return \ArrayObject<int, array{string, string, ?int}> Every All-League write
     */
    private function captureAllLeague(array $pidsByTeam): \ArrayObject
    {
        /** @var \ArrayObject<int, array{string, string, ?int}> $stored */
        $stored = new \ArrayObject();
        $this->stubRepository->method('findAwardPids')
            ->willReturnCallback(static fn (int $year, string $name, string $team = ''): array => $pidsByTeam[$team] ?? []);
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(static function (int $year, string $award, string $name, ?int $pid = null) use ($stored): int {
                if (str_starts_with($award, 'All-League')) {
                    $stored[] = [$award, $name, $pid];
                }
                return 1;
            });
        return $stored;
    }

    /**
     * Write a Leaders.htm holding only the given players.
     *
     * @param list<array{string, string}> $dpoy [name, team]
     * @param list<array{string, string}> $allLeagueFirst [name, team]
     * @param list<array{string, string}> $allLeagueSecond [name, team]
     */
    private function writeLeaders(array $dpoy = [], array $allLeagueFirst = [], array $allLeagueSecond = []): string
    {
        $html = '<table><tr><th>po</th><th>defensive player</th><th>team</th></tr>';
        foreach ($dpoy as [$name, $team]) {
            $html .= '<tr><td>PG</td><td>' . $name . '</td><td>' . $team . '</td></tr>';
        }
        $html .= '<tr><th></th><th>All League 1st</th><th></th><th></th><th>All League 2nd</th><th></th><th></th><th>All League 3rd</th><th></th></tr>';
        for ($i = 0; $i < max(count($allLeagueFirst), count($allLeagueSecond)); $i++) {
            [$first, $firstTeam] = $allLeagueFirst[$i] ?? ['', ''];
            [$second, $secondTeam] = $allLeagueSecond[$i] ?? ['', ''];
            $html .= '<tr><td>PG</td><td>' . $first . '</td><td>' . $firstTeam . '</td><td>PG</td><td>' . $second
                . '</td><td>' . $secondTeam . '</td><td>PG</td><td></td><td></td></tr>';
        }
        $path = $this->tempDir . '/Leaders.htm';
        file_put_contents($path, $html . '</table>');
        return $path;
    }

    /**
     * Write a minimal Leaders.htm with all required sections (empty players).
     */
    private function writeMinimalLeadersHtm(): string
    {
        $html = '<html><body><pre><table>';

        // DPOY
        $html .= '<tr><th>po</th><th>defensive player</th><th>team</th></tr>';
        for ($i = 1; $i <= 5; $i++) {
            $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>DPOY' . $i . '</td><td>Team' . $i . '</td></tr>';
        }

        // Stat leaders
        foreach (['scoring leader', 'rebound leader', 'assists leader', 'steals leader', 'blocks leader'] as $stat) {
            $html .= '<tr><th>po</th><th>' . $stat . '</th><th>team</th><th>ppg</th></tr>';
            for ($i = 1; $i <= 5; $i++) {
                $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>Stat' . $i . '</td><td>Team' . $i . '</td><td>10.0</td></tr>';
            }
        }

        // Teams
        foreach (['All League', 'All Defense', 'All Rookie'] as $prefix) {
            $html .= '<tr><th></th><th>' . $prefix . ' 1st</th><th></th><th></th><th>' . $prefix . ' 2nd</th><th></th><th></th><th>' . $prefix . ' 3rd</th><th></th></tr>';
            $html .= '<tr><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th></tr>';
            for ($i = 1; $i <= 5; $i++) {
                $html .= '<tr>';
                for ($t = 0; $t < 3; $t++) {
                    $teamNum = $t * 5 + $i;
                    $html .= '<td CLASS=tdp>PG</td><td CLASS=tdp>' . $prefix . 'P' . $teamNum . '</td><td>T' . $teamNum . '</td>';
                }
                $html .= '</tr>';
            }
        }

        $html .= '</table></pre></body></html>';
        $path = $this->tempDir . '/Leaders.htm';
        file_put_contents($path, $html);
        return $path;
    }

    /**
     * Write Leaders.htm with known All-League teams for testing fill logic.
     */
    private function writeLeadersHtmWithTeams(int $statLeaderCount = 5): string
    {
        $html = '<html><body><pre><table>';

        // DPOY (required)
        $html .= '<tr><th>po</th><th>defensive player</th><th>team</th></tr>';
        for ($i = 1; $i <= 5; $i++) {
            $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>DPOY' . $i . '</td><td>T</td></tr>';
        }

        // Stat leaders (required)
        foreach (['scoring leader', 'rebound leader', 'assists leader', 'steals leader', 'blocks leader'] as $stat) {
            $html .= '<tr><th>po</th><th>' . $stat . '</th><th>team</th><th>ppg</th></tr>';
            for ($i = 1; $i <= $statLeaderCount; $i++) {
                $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>S' . $i . '</td><td>T</td><td>10.0</td></tr>';
            }
        }

        // All League teams — JSB fill players
        $html .= '<tr><th></th><th>All League 1st</th><th></th><th></th><th>All League 2nd</th><th></th><th></th><th>All League 3rd</th><th></th></tr>';
        $html .= '<tr><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th></tr>';
        // JSB fill names that don't overlap with vote-getters
        $jsbNames = [
            ['JsbA1', 'JsbB1', 'JsbC1'],
            ['JsbA2', 'JsbB2', 'JsbC2'],
            ['JsbA3', 'JsbB3', 'JsbC3'],
            ['JsbA4', 'JsbB4', 'JsbC4'],
            ['JsbA5', 'JsbB5', 'JsbC5'],
        ];
        foreach ($jsbNames as $row) {
            $html .= '<tr>';
            foreach ($row as $name) {
                $html .= '<td CLASS=tdp>PG</td><td CLASS=tdp>' . $name . '</td><td>T</td>';
            }
            $html .= '</tr>';
        }

        // All Defense and All Rookie (required)
        foreach (['All Defense', 'All Rookie'] as $prefix) {
            $html .= '<tr><th></th><th>' . $prefix . ' 1st</th><th></th><th></th><th>' . $prefix . ' 2nd</th><th></th><th></th><th>' . $prefix . ' 3rd</th><th></th></tr>';
            $html .= '<tr><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th></tr>';
            for ($i = 1; $i <= 5; $i++) {
                $html .= '<tr>';
                for ($t = 0; $t < 3; $t++) {
                    $html .= '<td CLASS=tdp>PG</td><td CLASS=tdp>' . $prefix . $t . 'P' . $i . '</td><td>T</td>';
                }
                $html .= '</tr>';
            }
        }

        $html .= '</table></pre></body></html>';
        $path = $this->tempDir . '/Leaders.htm';
        file_put_contents($path, $html);
        return $path;
    }

    /**
     * Write Leaders.htm where All-League 1st team contains "Player1" (duplicate with votes).
     */
    private function writeLeadersHtmWithDuplicatePlayer(): string
    {
        $html = '<html><body><pre><table>';

        // DPOY
        $html .= '<tr><th>po</th><th>defensive player</th><th>team</th></tr>';
        for ($i = 1; $i <= 5; $i++) {
            $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>D' . $i . '</td><td>T</td></tr>';
        }

        // Stat leaders
        foreach (['scoring leader', 'rebound leader', 'assists leader', 'steals leader', 'blocks leader'] as $stat) {
            $html .= '<tr><th>po</th><th>' . $stat . '</th><th>team</th><th>ppg</th></tr>';
            for ($i = 1; $i <= 5; $i++) {
                $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>S' . $i . '</td><td>T</td><td>10.0</td></tr>';
            }
        }

        // All League — Player1 appears in JSB 1st team (will duplicate with votes)
        $html .= '<tr><th></th><th>All League 1st</th><th></th><th></th><th>All League 2nd</th><th></th><th></th><th>All League 3rd</th><th></th></tr>';
        $html .= '<tr><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th></tr>';
        $names1 = ['Player1', 'JsbA2', 'JsbA3', 'JsbA4', 'JsbA5'];
        $names2 = ['JsbB1', 'JsbB2', 'JsbB3', 'JsbB4', 'JsbB5'];
        $names3 = ['JsbC1', 'JsbC2', 'JsbC3', 'JsbC4', 'JsbC5'];
        for ($i = 0; $i < 5; $i++) {
            $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>' . $names1[$i] . '</td><td>T</td>';
            $html .= '<td CLASS=tdp>PG</td><td CLASS=tdp>' . $names2[$i] . '</td><td>T</td>';
            $html .= '<td CLASS=tdp>PG</td><td CLASS=tdp>' . $names3[$i] . '</td><td>T</td></tr>';
        }

        // All Defense and All Rookie
        foreach (['All Defense', 'All Rookie'] as $prefix) {
            $html .= '<tr><th></th><th>' . $prefix . ' 1st</th><th></th><th></th><th>' . $prefix . ' 2nd</th><th></th><th></th><th>' . $prefix . ' 3rd</th><th></th></tr>';
            $html .= '<tr><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th></tr>';
            for ($i = 1; $i <= 5; $i++) {
                $html .= '<tr>';
                for ($t = 0; $t < 3; $t++) {
                    $html .= '<td CLASS=tdp>PG</td><td CLASS=tdp>' . $prefix . $t . 'P' . $i . '</td><td>T</td>';
                }
                $html .= '</tr>';
            }
        }

        $html .= '</table></pre></body></html>';
        $path = $this->tempDir . '/Leaders.htm';
        file_put_contents($path, $html);
        return $path;
    }

    public function testPlayerPushedOffFirstTeamByVotesLandsOnSecondTeam(): void
    {
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            [
                'title' => 'Rookie of the Year',
                'rows' => [
                    ['name' => 'Baylor, T', 'votes' => 9, 'pid' => 1],
                    ['name' => 'Williamson, T', 'votes' => 8, 'pid' => 2],
                    ['name' => 'Abdul-Jabbar, T', 'votes' => 7, 'pid' => 3],
                    ['name' => 'Garland, T', 'votes' => 6, 'pid' => 4],
                    ['name' => 'Drexler, T', 'votes' => 5, 'pid' => 5],
                ],
            ],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        /** @var array<string, list<string>> $awardsByTeam */
        $awardsByTeam = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$awardsByTeam): int {
                if (str_starts_with($award, 'All-Rookie')) {
                    $awardsByTeam[$award][] = $name;
                }
                return 1;
            });

        $leadersPath = $this->writeLeadersHtmWithRookieTeams([
            ['Garland', 'Barrett', 'Baylor', 'Williamson', 'Abdul-Jabbar'],
            ['Kent', 'Drexler', 'Hunter', 'Jackson Jr', 'Theis'],
            ['Morant', 'White', 'Worthy', 'Steinberga', 'Claxton'],
        ]);
        $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertSame(
            ['Baylor', 'Williamson', 'Abdul-Jabbar', 'Garland', 'Drexler'],
            $awardsByTeam['All-Rookie Team (1st)'] ?? [],
        );
        $this->assertSame(
            ['Kent', 'Hunter', 'Jackson Jr', 'Theis', 'Barrett'],
            $awardsByTeam['All-Rookie Team (2nd)'] ?? [],
        );
        $this->assertSame(
            ['Morant', 'White', 'Worthy', 'Steinberga', 'Claxton'],
            $awardsByTeam['All-Rookie Team (3rd)'] ?? [],
        );

        $all = array_merge(...array_values($awardsByTeam));
        $this->assertCount(15, $all);
        $this->assertSame($all, array_values(array_unique($all)));
    }

    public function testThirdTeamFillsFromFirstThenSecondTeamLeftovers(): void
    {
        $voted = ['V1', 'V2', 'V3', 'V4', 'V5', 'V6', 'V7', 'V8', 'V9', 'V10'];
        $rows = [];
        foreach ($voted as $i => $name) {
            $rows[] = ['name' => $name . ', T', 'votes' => 20 - $i, 'pid' => $i + 1];
        }
        $this->stubVotingService->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => $rows],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        /** @var array<string, list<string>> $awardsByTeam */
        $awardsByTeam = [];
        $this->stubRepository->method('upsertAward')
            ->willReturnCallback(function (int $year, string $award, string $name) use (&$awardsByTeam): int {
                if (str_starts_with($award, 'All-Rookie')) {
                    $awardsByTeam[$award][] = $name;
                }
                return 1;
            });

        // Votes fill the first two teams, and V9/V10 leave two holes on the JSB third team.
        $leadersPath = $this->writeLeadersHtmWithRookieTeams([
            ['FirstLeft', 'V1', 'V2', 'V3', 'V4'],
            ['SecondLeftA', 'SecondLeftB', 'V5', 'V6', 'V7'],
            ['V9', 'Third1', 'Third2', 'Third3', 'V10'],
        ]);
        $this->service->generateSeasonAwards(2025, $leadersPath);

        $this->assertSame(array_slice($voted, 0, 5), $awardsByTeam['All-Rookie Team (1st)'] ?? []);
        $this->assertSame(array_slice($voted, 5), $awardsByTeam['All-Rookie Team (2nd)'] ?? []);
        $this->assertSame(
            ['Third1', 'Third2', 'Third3', 'FirstLeft', 'SecondLeftA'],
            $awardsByTeam['All-Rookie Team (3rd)'] ?? [],
        );
    }

    /**
     * Write Leaders.htm with the given All Rookie teams and filler for other required sections.
     *
     * @param list<list<string>> $rookieTeams Three teams of five names (1st, 2nd, 3rd)
     */
    private function writeLeadersHtmWithRookieTeams(array $rookieTeams): string
    {
        $html = '<html><body><pre><table>';
        $html .= '<tr><th>po</th><th>defensive player</th><th>team</th></tr>';
        $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>D1</td><td>T</td></tr>';
        foreach (['scoring leader', 'rebound leader', 'assists leader', 'steals leader', 'blocks leader'] as $stat) {
            $html .= '<tr><th>po</th><th>' . $stat . '</th><th>team</th><th>ppg</th></tr>';
            $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>S1</td><td>T</td><td>10.0</td></tr>';
        }
        foreach (['All League', 'All Defense', 'All Rookie'] as $prefix) {
            $html .= '<tr><th></th><th>' . $prefix . ' 1st</th><th></th><th></th><th>' . $prefix . ' 2nd</th><th></th><th></th><th>' . $prefix . ' 3rd</th><th></th></tr>';
            $html .= '<tr><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th></tr>';
            for ($i = 0; $i < 5; $i++) {
                $html .= '<tr>';
                for ($t = 0; $t < 3; $t++) {
                    $name = $prefix === 'All Rookie' ? $rookieTeams[$t][$i] : $prefix . $t . 'P' . $i;
                    $html .= '<td CLASS=tdp>PG</td><td CLASS=tdp>' . $name . '</td><td>T</td>';
                }
                $html .= '</tr>';
            }
        }
        $html .= '</table></pre></body></html>';
        $path = $this->tempDir . '/Leaders.htm';
        file_put_contents($path, $html);
        return $path;
    }
}
