<?php

declare(strict_types=1);

namespace Tests\Extension;

use PHPUnit\Framework\TestCase;
use Extension\ExtensionService;
use Extension\Contracts\ExtensionOfferEvaluatorInterface;
use Extension\Contracts\ExtensionRepositoryInterface;
use Negotiation\Contracts\NegotiationServiceInterface;
use Player\Player;
use Team\Contracts\TeamCapCalculatorInterface;
use Team\Contracts\TeamQueryRepositoryInterface;
use Tests\WideUnit\Mocks\MockDatabase;
use Extension\ExtensionOfferEvaluator;
use PHPUnit\Framework\Attributes\DataProvider;
use Psr\Log\LoggerInterface;
use Season\Season;
use Team\TeamCapCalculator;
use Trading\Contracts\BuyoutLedgerRepositoryInterface;

/**
 * ExtensionServiceTest - Tests for ExtensionService
 *
 * Uses DI with interface stubs for isolated unit testing.
 *
 * @covers \Extension\ExtensionService
 */
class ExtensionServiceTest extends TestCase
{
    private const DEMANDS_UNAVAILABLE = "Unable to calculate this player's demands. No changes were made.";

    private MockDatabase $mockDb;

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();
    }

    // ============================================
    // ERROR HANDLING TESTS
    // ============================================

    public function testReturnsErrorWhenPlayerNotFound(): void
    {
        $service = new ExtensionService($this->mockDb);
        $extensionData = [
            'offer' => ['year1' => 1000, 'year2' => 1100, 'year3' => 1200, 'year4' => 0, 'year5' => 0],
            'playerID' => 99999,
        ];

        $result = $service->processExtension($extensionData);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Player not found', $result['error']);
    }

    public function testReturnsErrorWhenTeamNotFound(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData(['teamname' => null])]);

        $service = new ExtensionService($this->mockDb);
        $extensionData = [
            'playerID' => 1,
            'offer' => ['year1' => 1000, 'year2' => 1100, 'year3' => 1200, 'year4' => 0, 'year5' => 0],
        ];

        $result = $service->processExtension($extensionData);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Team not found', $result['error']);
    }

    // ============================================
    // VALIDATION ROUTING
    // ============================================

    public function testValidationErrorRoutesBackCorrectly(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData()]);

        $service = new ExtensionService($this->mockDb, negotiationService: $this->negotiation(2805, 3));
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => ['year1' => 0, 'year2' => 1100, 'year3' => 1200, 'year4' => 0, 'year5' => 0],
        ];

        $result = $service->processExtension($extensionData);

        $this->assertFalse($result['success']);
        $this->assertArrayHasKey('error', $result);
        $this->assertStringContainsString('Year1', $result['error']);
    }

    // ============================================
    // RESULT STRUCTURE TESTS
    // ============================================

    public function testAcceptedExtensionResultStructure(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData([
            'loyalty' => 5,
            'contract_wins' => 60,
            'contract_losses' => 22,
        ])]);

        $service = new ExtensionService($this->mockDb, negotiationService: $this->negotiation(2805, 3));
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => ['year1' => 1000, 'year2' => 1100, 'year3' => 1200, 'year4' => 0, 'year5' => 0],
        ];

        $result = $service->processExtension($extensionData);

        $this->assertTrue($result['success']);
        $this->assertTrue($result['accepted']);
        $this->assertArrayHasKey('message', $result);
        $this->assertArrayHasKey('offerValue', $result);
        $this->assertArrayHasKey('demandValue', $result);
        $this->assertArrayHasKey('modifier', $result);
        $this->assertArrayHasKey('extensionYears', $result);
        $this->assertArrayHasKey('offerInMillions', $result);
        $this->assertArrayHasKey('offerDetails', $result);
        $this->assertArrayHasKey('discordNotificationSent', $result);
        $this->assertArrayHasKey('discordChannel', $result);
        $this->assertSame(3, $result['extensionYears']);
    }

    public function testRejectedExtensionResultStructure(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData([
            'loyalty' => 1,
            'winner' => 5,
            'tradition' => 5,
            'contract_wins' => 20,
            'contract_losses' => 62,
            'contract_avg_w' => 1200,
            'contract_avg_l' => 3800,
        ])]);

        $service = new ExtensionService($this->mockDb, negotiationService: $this->negotiation(2423, 3));
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => ['year1' => 900, 'year2' => 950, 'year3' => 1000, 'year4' => 0, 'year5' => 0],
        ];

        $result = $service->processExtension($extensionData);

        $this->assertTrue($result['success']);
        $this->assertFalse($result['accepted']);
        $this->assertArrayHasKey('message', $result);
        $this->assertArrayHasKey('refusalMessage', $result);
        $this->assertArrayHasKey('offerValue', $result);
        $this->assertArrayHasKey('demandValue', $result);
        $this->assertArrayHasKey('modifier', $result);
        $this->assertArrayHasKey('extensionYears', $result);
        $this->assertSame('refuses', $result['refusalMessage']);
    }

    /**
     * @return array<string, array{array<string, int>, array{year1: int, year2: int, year3: int, year4: int, year5: int}, bool}>
     */
    public static function discordOutcomeProvider(): array
    {
        return [
            'accepted' => [
                ['loyalty' => 5, 'contract_wins' => 60, 'contract_losses' => 22],
                ['year1' => 1000, 'year2' => 1100, 'year3' => 1200, 'year4' => 0, 'year5' => 0],
                true,
            ],
            'rejected' => [
                ['loyalty' => 1, 'winner' => 5, 'tradition' => 5, 'contract_wins' => 20, 'contract_losses' => 62, 'contract_avg_w' => 1200, 'contract_avg_l' => 3800],
                ['year1' => 900, 'year2' => 950, 'year3' => 1000, 'year4' => 0, 'year5' => 0],
                false,
            ],
        ];
    }

    /**
     * @param array<string, int> $overrides
     * @param array{year1: int, year2: int, year3: int, year4: int, year5: int} $offer
     */
    #[DataProvider('discordOutcomeProvider')]
    public function testDiscordNotificationSentIsTrueOnBothOutcomes(array $overrides, array $offer, bool $expectedAccepted): void
    {
        $this->mockDb->setMockData([$this->getFullMockData($overrides)]);
        $service = new ExtensionService($this->mockDb, negotiationService: $this->negotiation($expectedAccepted ? 2805 : 2423, 3));
        $result = $service->processExtension([
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => $offer,
        ]);

        $this->assertTrue($result['success']);
        $this->assertSame($expectedAccepted, $result['accepted']);
        $this->assertTrue($result['discordNotificationSent']);
        $this->assertSame('#extensions', $result['discordChannel']);
    }

    // ============================================
    // EXTENSION YEAR COUNTING
    // ============================================

    public function testFourYearExtensionSetsCorrectYears(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData([
            'loyalty' => 5,
            'contract_wins' => 60,
            'contract_losses' => 22,
        ])]);

        $service = new ExtensionService($this->mockDb, negotiationService: $this->negotiation(3549, 4));
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => ['year1' => 1000, 'year2' => 1050, 'year3' => 1063, 'year4' => 1063, 'year5' => 0],
        ];

        $result = $service->processExtension($extensionData);

        $this->assertTrue($result['success']);
        $this->assertSame(4, $result['extensionYears']);
    }

    // ============================================
    // DEMAND NORMALIZATION
    // ============================================

    public function testTotalYearsDemandsFormatIsNormalized(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData([
            'loyalty' => 1,
            'winner' => 5,
            'contract_wins' => 15,
            'contract_losses' => 67,
            'contract_avg_w' => 1000,
            'contract_avg_l' => 4000,
        ])]);

        $service = new ExtensionService($this->mockDb, negotiationService: $this->negotiation(6000, 3));
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => ['year1' => 900, 'year2' => 950, 'year3' => 1000, 'year4' => 0, 'year5' => 0],
        ];

        $result = $service->processExtension($extensionData);

        $this->assertTrue($result['success']);
        $this->assertFalse($result['accepted']);
        $this->assertEqualsWithDelta(2000.0, $result['demandValue'], 1.0);
    }

    // ============================================
    // BUG FIX: POSITION SALARY EXCLUDES EXTENDED PLAYER
    // ============================================

    public function testBuildEvaluationContextExcludesExtendedPlayerFromPositionSalary(): void
    {
        $extendedPlayerPid = 1;
        $teammatePid = 2;

        $mockData = $this->getFullMockData([
            'pid' => $extendedPlayerPid,
            'loyalty' => 5,
            'contract_wins' => 60,
            'contract_losses' => 22,
        ]);
        $this->mockDb->setMockData([$mockData]);

        $stubTeamQueryRepo = self::createStub(TeamQueryRepositoryInterface::class);

        $playerRow = $mockData;
        $playerRow['pid'] = $extendedPlayerPid;
        $playerRow['salary_yr2'] = 900;

        $teammateRow = $mockData;
        $teammateRow['pid'] = $teammatePid;
        $teammateRow['name'] = 'Teammate';
        $teammateRow['salary_yr2'] = 500;

        $stubTeamQueryRepo->method('getPlayersUnderContractByPosition')
            ->willReturn([$playerRow, $teammateRow]);

        // getTotalNextSeasonSalaries now lives on TeamCapCalculator — capture the
        // rows it receives there to assert the extended player was filtered out.
        $capturedRows = null;
        $stubTeamCapCalculator = self::createStub(TeamCapCalculatorInterface::class);
        $stubTeamCapCalculator->method('getTotalNextSeasonSalaries')
            ->willReturnCallback(function (array $rows) use (&$capturedRows): int {
                $capturedRows = $rows;
                return 500;
            });

        $service = new ExtensionService(
            $this->mockDb,
            'localhost',
            null,
            null,
            null,
            $stubTeamQueryRepo,
            $stubTeamCapCalculator,
            negotiationService: $this->negotiation(2805, 3)
        );

        $result = $service->processExtension([
            'teamName' => 'Miami Cyclones',
            'playerID' => $extendedPlayerPid,
            'offer' => ['year1' => 1000, 'year2' => 1100, 'year3' => 1200, 'year4' => 0, 'year5' => 0],
        ]);

        $this->assertTrue($result['success']);
        $this->assertNotNull($capturedRows);
        $capturedPids = array_map(static fn(array $row): int => (int) $row['pid'], $capturedRows);
        $this->assertNotContains($extendedPlayerPid, $capturedPids, 'Extended player should be excluded from position salary calculation');
        $this->assertContains($teammatePid, $capturedPids, 'Teammate should remain in position salary calculation');
    }

    /**
     * @return array<string, array{bool, bool, int}>
     */
    public static function moneyCommittedPhaseProvider(): array
    {
        return [
            'Regular Season' => [false, false, 800],
            'Playoffs' => [true, false, 1100],
            'Free Agency' => [true, true, 1100],
        ];
    }

    /**
     * Pins PR #2140: extension pricing reads the next-season basis through
     * advancesContractYears(), so Playoffs already prices teammates at cy+2 like
     * the offseason. The extended player (pid 1) is excluded before summing by
     * ExtensionService::buildEvaluationContext().
     */
    #[DataProvider('moneyCommittedPhaseProvider')]
    public function testMoneyCommittedAtPositionUsesPhaseAwareNextSeasonBasis(bool $advances, bool $offseason, int $expected): void
    {
        $mockData = $this->getFullMockData([
            'pid' => 1,
            'loyalty' => 5,
            'contract_wins' => 60,
            'contract_losses' => 22,
        ]);
        $this->mockDb->setMockData([$mockData]);

        $extendedRow = array_merge($mockData, ['pid' => 1, 'cy' => 1, 'cyt' => 5, 'salary_yr2' => 900, 'salary_yr3' => 950]);
        $teammateA = array_merge($mockData, ['pid' => 2, 'name' => 'Teammate A', 'cy' => 1, 'cyt' => 5, 'salary_yr2' => 500, 'salary_yr3' => 700]);
        $teammateB = array_merge($mockData, ['pid' => 3, 'name' => 'Teammate B', 'cy' => 1, 'cyt' => 5, 'salary_yr2' => 300, 'salary_yr3' => 400]);

        $stubTeamQueryRepo = self::createStub(TeamQueryRepositoryInterface::class);
        $stubTeamQueryRepo->method('getPlayersUnderContractByPosition')
            ->willReturn([$extendedRow, $teammateA, $teammateB]);

        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn($advances);
        $season->method('isOffseasonPhase')->willReturn($offseason);

        $calculator = new TeamCapCalculator(
            $this->mockDb,
            $stubTeamQueryRepo,
            self::createStub(BuyoutLedgerRepositoryInterface::class),
            $season
        );

        $evaluator = new class extends ExtensionOfferEvaluator {
            /** @var array<string, mixed>|null */
            public ?array $captured = null;

            public function evaluateOffer(array $offer, array $demands, array $teamFactors, array $playerPreferences): array
            {
                $this->captured = $teamFactors;
                return parent::evaluateOffer($offer, $demands, $teamFactors, $playerPreferences);
            }
        };

        $service = new ExtensionService(
            $this->mockDb,
            'localhost',
            null,
            null,
            $evaluator,
            $stubTeamQueryRepo,
            $calculator,
            negotiationService: $this->negotiation(2805, 3)
        );

        $result = $service->processExtension([
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => ['year1' => 1000, 'year2' => 1100, 'year3' => 1200, 'year4' => 0, 'year5' => 0],
        ]);

        $this->assertTrue($result['success']);
        $this->assertIsArray($evaluator->captured);
        $this->assertSame($expected, $evaluator->captured['money_committed_at_position']);
    }

    // ============================================
    // SERVER-SIDE OWNERSHIP, DEMANDS AND FLAG CLAIM (backlog#2585)
    // ============================================

    public function testRefusesIneligibleOrForeignPlayerAndWritesNothing(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData()]);
        $negotiation = self::createStub(NegotiationServiceInterface::class);
        $negotiation->method('resolveExtensionDemands')->willReturn(['valid' => false, 'error' => 'not yours']);

        $result = $this->refusingService($negotiation)->processExtension($this->serverSideRequest());

        self::assertFalse($result['success']);
        self::assertSame('not yours', $result['error']);
    }

    public function testRefusesWhenNegotiationServiceIsNotWired(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData()]);
        $dbLogger = $this->createMock(LoggerInterface::class);
        $dbLogger->expects(self::once())
            ->method('error')
            ->with('ExtensionService has no NegotiationService; refusing extension', ['team' => 'Cyclones']);

        $result = $this->refusingService(null, $dbLogger)->processExtension($this->serverSideRequest());

        self::assertFalse($result['success']);
        self::assertSame(self::DEMANDS_UNAVAILABLE, $result['error']);
    }

    public function testRefusesWhenServerDemandsAreNotPositive(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData()]);

        $result = $this->refusingService($this->negotiation(6000, 0))->processExtension($this->serverSideRequest());

        self::assertFalse($result['success']);
        self::assertSame(self::DEMANDS_UNAVAILABLE, $result['error']);
    }

    /**
     * @return array<string, array{int|float}>
     */
    public static function nonPositiveTotalProvider(): array
    {
        return [
            'zero total' => [0],
            'fractional total below one' => [0.5],
        ];
    }

    #[DataProvider('nonPositiveTotalProvider')]
    public function testRefusesWhenServerDemandTotalIsBelowOne(int|float $total): void
    {
        $this->mockDb->setMockData([$this->getFullMockData()]);

        $result = $this->refusingService($this->negotiation($total, 3))->processExtension($this->serverSideRequest());

        self::assertFalse($result['success']);
        self::assertSame(self::DEMANDS_UNAVAILABLE, $result['error']);
    }

    /**
     * @return array<string, array{int, int, array{year1: int, year2: int, year3: int, year4: int, year5: int}}>
     */
    public static function serverDemandsNormalizationProvider(): array
    {
        return [
            'three years' => [6001, 3, ['year1' => 2000, 'year2' => 2000, 'year3' => 2000, 'year4' => 0, 'year5' => 0]],
            'four years' => [8001, 4, ['year1' => 2000, 'year2' => 2000, 'year3' => 2000, 'year4' => 2000, 'year5' => 0]],
            'five years' => [10002, 5, ['year1' => 2000, 'year2' => 2000, 'year3' => 2000, 'year4' => 2000, 'year5' => 2000]],
        ];
    }

    /**
     * @param array{year1: int, year2: int, year3: int, year4: int, year5: int} $expected
     */
    #[DataProvider('serverDemandsNormalizationProvider')]
    public function testServerDemandsAreSpreadEvenlyOverTheDemandedYears(int $total, int $years, array $expected): void
    {
        $this->mockDb->setMockData([$this->getFullMockData()]);
        $repository = self::createStub(ExtensionRepositoryInterface::class);
        $repository->method('markExtensionUsedThisSim')->willReturn(true);
        $repository->method('getTeamTraditionData')->willReturn([
            'currentSeasonWins' => 41,
            'currentSeasonLosses' => 41,
            'tradition_wins' => 41,
            'tradition_losses' => 41,
        ]);

        $evaluator = new class extends ExtensionOfferEvaluator {
            /** @var array<string, mixed>|null */
            public ?array $capturedDemands = null;

            public function evaluateOffer(array $offer, array $demands, array $teamFactors, array $playerPreferences): array
            {
                $this->capturedDemands = $demands;
                return parent::evaluateOffer($offer, $demands, $teamFactors, $playerPreferences);
            }
        };

        $service = new ExtensionService(
            $this->mockDb,
            'localhost',
            $repository,
            evaluator: $evaluator,
            negotiationService: $this->negotiation($total, $years),
        );
        $service->processExtension($this->serverSideRequest());

        self::assertSame($expected, $evaluator->capturedDemands);
    }

    public function testRefusesWhenTeamNameMissing(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData()]);
        $request = $this->serverSideRequest();
        unset($request['teamName']);

        $result = $this->refusingService($this->negotiation(2805, 3))->processExtension($request);

        self::assertFalse($result['success']);
        self::assertSame('Team not found in database.', $result['error']);
    }

    public function testOfferBelowServerDemandsIsRejected(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData()]);
        $repository = $this->createMock(ExtensionRepositoryInterface::class);
        $repository->expects(self::once())->method('markExtensionUsedThisSim')->willReturn(true);
        $repository->method('getTeamTraditionData')->willReturn([
            'currentSeasonWins' => 41,
            'currentSeasonLosses' => 41,
            'tradition_wins' => 41,
            'tradition_losses' => 41,
        ]);
        $repository->expects(self::never())->method('saveAcceptedExtension');

        $service = new ExtensionService(
            $this->mockDb,
            'localhost',
            $repository,
            negotiationService: $this->negotiation(6000, 3),
        );
        $result = $service->processExtension($this->serverSideRequest());

        self::assertTrue($result['success']);
        self::assertFalse($result['accepted']);
    }

    public function testSecondSubmitRefusedWhenSimFlagAlreadyClaimed(): void
    {
        // The loaded Team still reads 0; only the write-time claim sees the other submit.
        $this->mockDb->setMockData([$this->getFullMockData()]);
        $repository = $this->createMock(ExtensionRepositoryInterface::class);
        $repository->expects(self::once())->method('markExtensionUsedThisSim')->willReturn(false);
        $repository->expects(self::never())->method('saveAcceptedExtension');
        $repository->expects(self::never())->method('createRejectedExtensionStory');
        $evaluator = $this->createMock(ExtensionOfferEvaluatorInterface::class);
        $evaluator->expects(self::never())->method('evaluateOffer');

        $service = new ExtensionService(
            $this->mockDb,
            'localhost',
            $repository,
            evaluator: $evaluator,
            negotiationService: $this->negotiation(2805, 3),
        );
        $result = $service->processExtension($this->serverSideRequest());

        self::assertFalse($result['success']);
        self::assertSame(
            'Your team has already used its contract extension. No changes were made.',
            $result['error'],
        );
    }

    /**
     * @return array<string, array{int|null}>
     */
    public static function missingPlayerIdProvider(): array
    {
        return [
            'null id' => [null],
            'zero id' => [0],
        ];
    }

    #[DataProvider('missingPlayerIdProvider')]
    public function testMissingPlayerIdIsRefusedBeforeAnyClaimOrSave(?int $playerID): void
    {
        $this->mockDb->setMockData([$this->getFullMockData()]);
        $player = self::createStub(Player::class);
        $player->method('getPlayerID')->willReturn($playerID);

        $repository = $this->createMock(ExtensionRepositoryInterface::class);
        $repository->expects(self::never())->method('markExtensionUsedThisSim');
        $repository->expects(self::never())->method('markExtensionUsedThisSeason');
        $repository->expects(self::never())->method('saveAcceptedExtension');

        $service = new ExtensionService(
            $this->mockDb,
            'localhost',
            $repository,
            negotiationService: $this->negotiation(2805, 3),
        );
        $result = $service->processExtension($this->serverSideRequest() + ['player' => $player]);

        self::assertFalse($result['success']);
        self::assertSame('Player not found in database.', $result['error']);
    }

    public function testSaveReceivesTheLoadedPlayersId(): void
    {
        $this->mockDb->setMockData([$this->getFullMockData(['pid' => 7])]);
        $player = Player::withPlayerID($this->mockDb, 7);

        $repository = $this->createMock(ExtensionRepositoryInterface::class);
        $repository->method('markExtensionUsedThisSim')->willReturn(true);
        $repository->method('getTeamTraditionData')->willReturn([
            'currentSeasonWins' => 60,
            'currentSeasonLosses' => 22,
            'tradition_wins' => 2500,
            'tradition_losses' => 2000,
        ]);
        $repository->expects(self::once())
            ->method('saveAcceptedExtension')
            ->with(7, 'Test Player');

        $service = new ExtensionService(
            $this->mockDb,
            'localhost',
            $repository,
            negotiationService: $this->negotiation(2805, 3),
        );
        $result = $service->processExtension([
            'teamName' => 'Miami Cyclones',
            'player' => $player,
            'playerID' => 99,
            'offer' => ['year1' => 1000, 'year2' => 1100, 'year3' => 1200, 'year4' => 0, 'year5' => 0],
        ]);

        self::assertTrue($result['success']);
        self::assertTrue($result['accepted']);
    }

    private function negotiation(int|float $total, int $years): NegotiationServiceInterface
    {
        $negotiation = self::createStub(NegotiationServiceInterface::class);
        $negotiation->method('resolveExtensionDemands')->willReturn([
            'valid' => true,
            'demands' => [
                'year1' => 0, 'year2' => 0, 'year3' => 0, 'year4' => 0, 'year5' => 0,
                'year6' => 0, 'years' => $years, 'total' => $total, 'modifier' => 1.0,
            ],
        ]);

        return $negotiation;
    }

    /** A service whose repository fails the test on any write. */
    private function refusingService(?NegotiationServiceInterface $negotiation, ?LoggerInterface $dbLogger = null): ExtensionService
    {
        $repository = $this->createMock(ExtensionRepositoryInterface::class);
        $repository->expects(self::never())->method('markExtensionUsedThisSim');
        $repository->expects(self::never())->method('saveAcceptedExtension');
        $repository->expects(self::never())->method('createRejectedExtensionStory');

        return new ExtensionService(
            $this->mockDb,
            'localhost',
            $repository,
            dbLogger: $dbLogger ?? self::createStub(LoggerInterface::class),
            negotiationService: $negotiation,
        );
    }

    /**
     * @return array{teamName: string, playerID: int, offer: array{year1: int, year2: int, year3: int, year4: int, year5: int}}
     */
    private function serverSideRequest(): array
    {
        return [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => ['year1' => 1000, 'year2' => 1000, 'year3' => 1000, 'year4' => 0, 'year5' => 0],
        ];
    }

    /**
     * @param array<string, mixed> $overrides
     * @return array<string, mixed>
     */
    private function getFullMockData(array $overrides = []): array
    {
        return array_merge([
            'pid' => 1, 'ordinal' => 1,
            'name' => 'Test Player', 'nickname' => 'Tester',
            'age' => 25, 'teamid' => 1, 'teamname' => 'Miami Cyclones', 'pos' => 'SF',
            'r_fga' => 50, 'r_fgp' => 50, 'r_fta' => 50, 'r_ftp' => 50,
            'r_3ga' => 50, 'r_3gp' => 50, 'r_orb' => 50, 'r_drb' => 50,
            'r_ast' => 50, 'r_stl' => 50, 'r_tvr' => 50, 'r_blk' => 50,
            'r_foul' => 50,
            'oo' => 50, 'od' => 50, 'r_drive_off' => 50, 'dd' => 50,
            'po' => 50, 'pd' => 50, 'r_trans_off' => 50, 'td' => 50,
            'clutch' => 50, 'consistency' => 50,
            'talent' => 50, 'skill' => 50, 'intangibles' => 50,
            'draftyear' => 2018, 'draftround' => 1, 'draftpickno' => 15,
            'draftedby' => 'Miami Cyclones', 'draftedbycurrentname' => 'Miami Cyclones',
            'college' => 'Test University',
            'htft' => 6, 'htin' => 8, 'wt' => 210,
            'injured' => 0, 'retired' => 0, 'droptime' => 0,
            'exp' => 5, 'bird' => 2,
            'cy' => 1, 'cyt' => 1,
            'salary_yr1' => 800, 'salary_yr2' => 0, 'salary_yr3' => 0, 'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0,
            'winner' => 3, 'tradition' => 3, 'loyalty' => 3, 'playing_time' => 3, 'security' => 3,
            'team_city' => 'Miami', 'team_name' => 'Cyclones',
            'color1' => 'Blue', 'color2' => 'White',
            'arena' => 'Test Arena', 'capacity' => 20000,
            'owner_name' => 'Test Owner', 'owner_email' => 'owner@test.com',
            'discord_id' => '123456',
            'has_mle' => 0, 'has_lle' => 0, 'league_record' => '0-0',
            'used_extension_this_season' => 0, 'used_extension_this_chunk' => 0,
            'contract_wins' => 50, 'contract_losses' => 32,
            'contract_avg_w' => 2500, 'contract_avg_l' => 2000,

            'catid' => 1, 'counter' => 10, 'topicid' => 5,
        ], $overrides);
    }
}
