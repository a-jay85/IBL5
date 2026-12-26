<?php

declare(strict_types=1);

namespace Tests\FreeAgency;

use FreeAgency\Admin\Contracts\FreeAgencyAdminRepositoryInterface;
use FreeAgency\Admin\FreeAgencyAdminProcessor;
use FreeAgency\Contracts\FreeAgencyDiscordDispatcherInterface;
use League\LeagueContext;
use PHPUnit\Framework\TestCase;
use Tests\WideUnit\Mocks\MockDatabase;

class FreeAgencyAdminProcessorTest extends TestCase
{
    private const FIXTURES = __DIR__ . '/fixtures';

    /** Discord's hard per-message ceiling, mirrored from FreeAgencyAdminProcessor. */
    private const DISCORD_MESSAGE_LIMIT = 2000;

    /** The news sid the fa-day12-hometext.txt fixture was captured from. */
    private const DAY12_NEWS_SID = 4401;

    private MockDatabase $mockDb;

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();
    }

    // ============================================
    // executeSignings() — delegates to repository
    // ============================================

    public function testExecuteSigningsAllSucceed(): void
    {
        $signings = [
            $this->makeSigning(1, 10, 'Miami', 500, 600, 0, 0, 0, 0, 2, false, false),
        ];

        $mock = $this->createMock(FreeAgencyAdminRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('executeSigningsTransactionally')
            ->with(1, $signings, 'FA Day 1', 'Home text', 'Body text')
            ->willReturn(['successCount' => 3, 'errorCount' => 0, 'newsSid' => 0]);

        $processor = new FreeAgencyAdminProcessor($mock, $this->mockDb);
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', 'Home text', 'Body text');

        $this->assertTrue($result['success']);
        $this->assertSame(3, $result['successCount']);
        $this->assertSame(0, $result['errorCount']);
    }

    public function testExecuteSigningsPartialFailure(): void
    {
        $signings = [
            $this->makeSigning(1, 10, 'Miami', 500, 600, 0, 0, 0, 0, 2, false, false),
        ];

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 1, 'newsSid' => 0]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', 'Home text', 'Body text');

        $this->assertFalse($result['success']);
        $this->assertSame(1, $result['errorCount']);
    }

    public function testExecuteSigningsDelegatesEmptyNewsText(): void
    {
        $signings = [
            $this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false),
        ];

        $mock = $this->createMock(FreeAgencyAdminRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('executeSigningsTransactionally')
            ->with(1, $signings, 'FA Day 1', '', '')
            ->willReturn(['successCount' => 1, 'errorCount' => 0, 'newsSid' => 0]);

        $processor = new FreeAgencyAdminProcessor($mock, $this->mockDb);
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', '', '');

        $this->assertTrue($result['success']);
        $this->assertSame(1, $result['successCount']);
    }

    public function testExecuteSigningsNoOperations(): void
    {
        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);

        $result = $processor->executeSignings(1, [], 'FA Day 1', '', '');

        $this->assertFalse($result['success']);
        $this->assertSame(0, $result['successCount']);
        $this->assertStringContainsString('No operations', $result['message']);
    }

    public function testExecuteSigningsReturnsBlockedResultWhenDayAlreadyProcessed(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willThrowException(new \FreeAgency\DayAlreadyProcessedException('Day already processed'));

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', 'Home text', 'Body text');

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('already been processed', $result['message']);
        $this->assertSame(0, $result['successCount']);
        $this->assertSame(0, $result['errorCount']);
    }

    public function testExecuteSigningsDoesNotDispatchDiscordWhenDayAlreadyProcessed(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willThrowException(new \FreeAgency\DayAlreadyProcessedException('Day already processed'));

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $processor->executeSignings(1, $signings, 'FA Day 1', 'Home text', 'Body text');

        $this->assertCount(0, $dispatcher->messages, 'Discord must not be called when day is already processed');
    }

    public function testExecuteSigningsLogsBlockedAttemptWhenDayAlreadyProcessed(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];

        $logger = new class extends \Psr\Log\AbstractLogger {
            /** @var list<string> */
            public array $messages = [];

            public function log(mixed $level, string|\Stringable $message, array $context = []): void
            {
                $this->messages[] = (string) $message;
            }
        };

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willThrowException(new \FreeAgency\DayAlreadyProcessedException('Day already processed'));

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, $logger);
        $processor->executeSignings(1, $signings, 'FA Day 1', 'Home text', 'Body text');

        $this->assertContains('fa_signings_blocked_already_processed', $logger->messages);
        $this->assertNotContains('fa_signings_executed', $logger->messages);
    }

    public function testExecuteSigningsWithEmptySigningsDoesNotTouchRepository(): void
    {
        $mock = $this->createMock(FreeAgencyAdminRepositoryInterface::class);
        $mock->expects($this->never())->method('executeSigningsTransactionally');

        $processor = new FreeAgencyAdminProcessor($mock, $this->mockDb);
        $result = $processor->executeSignings(1, [], 'FA Day 1', '', '');

        $this->assertSame('No operations were executed.', $result['message']);
    }

    // ============================================
    // clearOffers()
    // ============================================

    public function testClearOffersReturnsSuccess(): void
    {
        $mock = $this->createMock(FreeAgencyAdminRepositoryInterface::class);
        $mock->expects($this->once())->method('clearAllOffers');

        $processor = new FreeAgencyAdminProcessor($mock, $this->mockDb);
        $result = $processor->clearOffers();

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('cleared', $result['message']);
    }

    // ============================================
    // Olympics refusal (backlog#2688)
    // ============================================

    public function testExecuteSigningsRefusedInOlympicsContext(): void
    {
        $signings = [
            $this->makeSigning(1, 10, 'Miami', 500, 600, 0, 0, 0, 0, 2, false, false),
        ];

        $mock = $this->createMock(FreeAgencyAdminRepositoryInterface::class);
        $mock->expects($this->never())->method('executeSigningsTransactionally');
        $mock->expects($this->never())->method('updatePlayerContract');

        $processor = new FreeAgencyAdminProcessor($mock, $this->mockDb, leagueContext: $this->leagueContextStub(true));
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', 'Home text', 'Body text');

        $this->assertFalse($result['success']);
        $this->assertSame(0, $result['successCount']);
        $this->assertSame(0, $result['errorCount']);
        $this->assertSame('Free agency signings are not available in the Olympics.', $result['message']);
    }

    public function testClearOffersRefusedInOlympicsContext(): void
    {
        $mock = $this->createMock(FreeAgencyAdminRepositoryInterface::class);
        $mock->expects($this->never())->method('clearAllOffers');

        $processor = new FreeAgencyAdminProcessor($mock, $this->mockDb, leagueContext: $this->leagueContextStub(true));
        $result = $processor->clearOffers();

        $this->assertFalse($result['success']);
        $this->assertSame('Free agency offers cannot be cleared in the Olympics.', $result['message']);
    }

    // ============================================
    // processDay() — empty offers
    // ============================================

    public function testProcessDayEmptyOffersReturnsEmptyResults(): void
    {
        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([]);
        $stub->method('getPlayerDemandsBatch')->willReturn([]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $this->assertSame([], $result['signings']);
        $this->assertSame([], $result['rejections']);
        $this->assertSame([], $result['autoRejections']);
        $this->assertSame([], $result['allOffers']);
        $this->assertSame('', $result['newsHomeText']);
        $this->assertSame('', $result['newsBodyText']);
        $this->assertSame('', $result['discordText']);
    }

    // ============================================
    // processDay() — auto-rejection (perceived value <= demands/2)
    // ============================================

    public function testProcessDayAutoRejectsLowOffers(): void
    {
        $offer = $this->makeOfferRow('Player A', 100, 'Miami', 1, 200, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1.0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([$offer]);
        // Demands: dem1=1000, rest 0 → total=1000, years=1
        // day 1: demands = (1000/1)*((11-1)/10) = 1000
        // perceived value 1.0 <= 1000/2 = 500 → auto-reject
        $stub->method('getPlayerDemandsBatch')->willReturn([
            100 => ['dem1' => 1000, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
        ]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $this->assertCount(1, $result['autoRejections']);
        $this->assertSame('Player A', $result['autoRejections'][0]['playerName']);
        $this->assertCount(0, $result['signings']);
        $this->assertCount(0, $result['rejections']);
    }


    // ============================================
    // processDay() — successful signing (perceived value > demands)
    // ============================================

    public function testProcessDaySuccessfulSigning(): void
    {
        // Offer: 3yr deal, offer avg = (500+550+600)/3 = 550
        // Demands: dem1=200, dem2=200, dem3=200 → total=600, years=3
        // Day 1: demandValue = (600/3) * ((11-1)/10) = 200 * 1.0 = 200.0
        // perceivedValue 800.0 > 200.0 → signing
        $offer = $this->makeOfferRow('Star Player', 100, 'Miami', 1, 500, 550, 600, 0, 0, 0, 0, 0, 0, 0, 800.0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([$offer]);
        $stub->method('getPlayerDemandsBatch')->willReturn([
            100 => ['dem1' => 200, 'dem2' => 200, 'dem3' => 200, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
        ]);

        $this->configureMockDbForProcessDay();

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $this->assertCount(1, $result['signings']);
        $this->assertSame('Star Player', $result['signings'][0]['playerName']);
        $this->assertSame(100, $result['signings'][0]['playerId']);
        $this->assertSame('Miami', $result['signings'][0]['teamName']);
        $this->assertSame(3, $result['signings'][0]['offerYears']);
        $this->assertSame(16.5, $result['signings'][0]['offerTotal']);
        $this->assertFalse($result['signings'][0]['usedMle']);
        $this->assertFalse($result['signings'][0]['usedLle']);
        $this->assertCount(0, $result['rejections']);
        $this->assertCount(0, $result['autoRejections']);
        $this->assertStringContainsString('accepts', $result['newsHomeText']);
    }

    // ============================================
    // processDay() — rejection (demands/2 < perceived value <= demands)
    // ============================================

    public function testProcessDayRejectedOffer(): void
    {
        // Demands: dem1=200 → total=200, years=1
        // Day 1: demandValue = (200/1) * 1.0 = 200.0
        // perceivedValue 150.0: auto-reject threshold = 200/2 = 100
        // 150 > 100 → not auto-rejected; 150 <= 200 → rejected
        $offer = $this->makeOfferRow('Player B', 200, 'Chicago', 2, 400, 0, 0, 0, 0, 0, 0, 0, 0, 0, 150.0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([$offer]);
        $stub->method('getPlayerDemandsBatch')->willReturn([
            200 => ['dem1' => 200, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
        ]);

        $this->configureMockDbForProcessDay();

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $this->assertCount(1, $result['rejections']);
        $this->assertSame('Player B', $result['rejections'][0]['playerName']);
        $this->assertSame('Best offer did not meet player demands', $result['rejections'][0]['reason']);
        $this->assertCount(0, $result['signings']);
        $this->assertCount(0, $result['autoRejections']);
    }

    // ============================================
    // processDay() — multiple offers for same player
    // ============================================

    public function testProcessDayMultipleOffersSamePlayer(): void
    {
        // Two offers for same player (highest perceived value first, per ORDER BY)
        // Only first should trigger signing decision
        $offer1 = $this->makeOfferRow('Star Player', 100, 'Miami', 1, 500, 550, 600, 0, 0, 0, 0, 0, 0, 0, 800.0);
        $offer2 = $this->makeOfferRow('Star Player', 100, 'Chicago', 2, 400, 450, 500, 0, 0, 0, 0, 0, 0, 0, 600.0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([$offer1, $offer2]);
        $stub->method('getPlayerDemandsBatch')->willReturn([
            100 => ['dem1' => 200, 'dem2' => 200, 'dem3' => 200, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
        ]);

        $this->configureMockDbForProcessDay();

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $this->assertCount(1, $result['signings']);
        $this->assertSame('Miami', $result['signings'][0]['teamName']);
        $this->assertCount(2, $result['allOffers']);
        $this->assertCount(0, $result['rejections']);
    }

    // ============================================
    // processDay() — Discord text: offer sorting and acceptance/rejection placement
    // ============================================

    public function testProcessDayDiscordOffersAlphabeticalWithAcceptanceAtEnd(): void
    {
        // Three offers for same player, ordered by perceived value descending (repo ORDER BY).
        // Miami wins (highest). Alphabetical order: Boston < Chicago < Miami.
        $offerMiami = $this->makeOfferRow('Star Player', 100, 'Miami', 1, 500, 550, 600, 0, 0, 0, 0, 0, 0, 0, 800.0);
        $offerChicago = $this->makeOfferRow('Star Player', 100, 'Chicago', 2, 400, 450, 500, 0, 0, 0, 0, 0, 0, 0, 600.0);
        $offerBoston = $this->makeOfferRow('Star Player', 100, 'Boston', 3, 300, 350, 400, 0, 0, 0, 0, 0, 0, 0, 500.0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([$offerMiami, $offerChicago, $offerBoston]);
        $stub->method('getPlayerDemandsBatch')->willReturn([
            100 => ['dem1' => 200, 'dem2' => 200, 'dem3' => 200, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
        ]);

        $this->configureMockDbForProcessDay();

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $discord = $result['discordText'];

        // Offers sorted alphabetically by team name
        $bostonPos = strpos($discord, 'Boston - ');
        $chicagoPos = strpos($discord, 'Chicago - ');
        $miamiPos = strpos($discord, 'Miami - ');
        $this->assertNotFalse($bostonPos);
        $this->assertNotFalse($chicagoPos);
        $this->assertNotFalse($miamiPos);
        $this->assertLessThan($chicagoPos, $bostonPos, 'Boston should appear before Chicago');
        $this->assertLessThan($miamiPos, $chicagoPos, 'Chicago should appear before Miami');

        // Acceptance line appears after all offer lines
        $acceptsPos = strpos($discord, 'Star Player accepts');
        $this->assertNotFalse($acceptsPos);
        $this->assertGreaterThan($miamiPos, $acceptsPos, 'Acceptance line should appear after all offers');
    }

    public function testProcessDayDiscordOffersAlphabeticalWithRejectionAtEnd(): void
    {
        // Two offers for same player, both below demands → first is rejected (not auto-rejected).
        // Demands: dem1=800 → day 1 demandValue = 800. perceivedValue 600 > 400 threshold, ≤ 800 → rejected.
        // Alphabetical order: Chicago < Miami.
        $offerMiami = $this->makeOfferRow('Player B', 200, 'Miami', 1, 400, 0, 0, 0, 0, 0, 0, 0, 0, 0, 600.0);
        $offerChicago = $this->makeOfferRow('Player B', 200, 'Chicago', 2, 300, 0, 0, 0, 0, 0, 0, 0, 0, 0, 500.0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([$offerMiami, $offerChicago]);
        $stub->method('getPlayerDemandsBatch')->willReturn([
            200 => ['dem1' => 800, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
        ]);

        $this->configureMockDbForProcessDay();

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $discord = $result['discordText'];

        // Offers sorted alphabetically
        $chicagoPos = strpos($discord, 'Chicago - ');
        $miamiPos = strpos($discord, 'Miami - ');
        $this->assertNotFalse($chicagoPos);
        $this->assertNotFalse($miamiPos);
        $this->assertLessThan($miamiPos, $chicagoPos, 'Chicago should appear before Miami');

        // REJECTED appears after all offer lines
        $rejectedPos = strpos($discord, '**REJECTED**');
        $this->assertNotFalse($rejectedPos);
        $this->assertGreaterThan($miamiPos, $rejectedPos, 'REJECTED should appear after all offers');
    }

    // ============================================
    // processDay() — day adjustment affects demand threshold
    // ============================================

    public function testProcessDayDemandsDayAdjustment(): void
    {
        // Demands: dem1=2000 → total=2000, years=1
        // perceivedValue = 500.0
        //
        // Day 1:  demandValue = (2000/1) * ((11-1)/10) = 2000
        //         autoReject threshold = 2000/2 = 1000
        //         500.0 <= 1000 → auto-reject
        //
        // Day 10: demandValue = (2000/1) * ((11-10)/10) = 200
        //         autoReject threshold = 200/2 = 100
        //         500.0 > 100 → not auto-reject; 500 > 200 → signing
        $offer = $this->makeOfferRow('Player C', 300, 'Miami', 1, 400, 0, 0, 0, 0, 0, 0, 0, 0, 0, 500.0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([$offer]);
        $stub->method('getPlayerDemandsBatch')->willReturn([
            300 => ['dem1' => 2000, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
        ]);

        $this->configureMockDbForProcessDay();

        // Day 1: auto-reject
        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $resultDay1 = $processor->processDay(1);
        $this->assertCount(1, $resultDay1['autoRejections']);
        $this->assertCount(0, $resultDay1['signings']);

        // Day 10: signing (demands shrink to 10%)
        $processor2 = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $resultDay10 = $processor2->processDay(10);
        $this->assertCount(1, $resultDay10['signings']);
        $this->assertCount(0, $resultDay10['autoRejections']);
    }

    // ============================================
    // processDay() — player with no demands
    // ============================================

    public function testProcessDayPlayerWithNoDemands(): void
    {
        // Player has no demands entry → calculateDemandValue(null, day) returns 0.0
        // Any perceivedValue > 0 → signing
        $offer = $this->makeOfferRow('No Demand Player', 400, 'Miami', 1, 100, 0, 0, 0, 0, 0, 0, 0, 0, 0, 50.0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([$offer]);
        $stub->method('getPlayerDemandsBatch')->willReturn([]); // empty — no demands for pid 400

        $this->configureMockDbForProcessDay();

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $this->assertCount(1, $result['signings']);
        $this->assertSame('No Demand Player', $result['signings'][0]['playerName']);
        $this->assertCount(0, $result['autoRejections']);
    }

    // ============================================
    // processDay() — mixed outcomes (signing + rejection + auto-reject)
    // ============================================

    public function testProcessDayMixedOutcomes(): void
    {
        // Player A: perceivedValue=800 vs demands=200 → signing
        // Player B: perceivedValue=150 vs demands=200 → rejection (150 > 100 threshold, but <= 200)
        // Player C: perceivedValue=1 vs demands=2000 → auto-reject (1 <= 1000 threshold)
        $offerA = $this->makeOfferRow('Player A', 100, 'Miami', 1, 500, 550, 600, 0, 0, 0, 0, 0, 0, 0, 800.0);
        $offerB = $this->makeOfferRow('Player B', 200, 'Chicago', 2, 400, 0, 0, 0, 0, 0, 0, 0, 0, 0, 150.0);
        $offerC = $this->makeOfferRow('Player C', 300, 'Boston', 3, 100, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1.0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([$offerA, $offerB, $offerC]);
        $stub->method('getPlayerDemandsBatch')->willReturn([
            100 => ['dem1' => 200, 'dem2' => 200, 'dem3' => 200, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
            200 => ['dem1' => 200, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
            300 => ['dem1' => 2000, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
        ]);

        $this->configureMockDbForProcessDay();

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $this->assertCount(1, $result['signings']);
        $this->assertSame('Player A', $result['signings'][0]['playerName']);
        $this->assertCount(1, $result['rejections']);
        $this->assertSame('Player B', $result['rejections'][0]['playerName']);
        $this->assertCount(1, $result['autoRejections']);
        $this->assertSame('Player C', $result['autoRejections'][0]['playerName']);
        $this->assertCount(3, $result['allOffers']);
    }

    // ============================================
    // buildDiscordChunks() — via executeSignings()
    // ============================================

    public function testBuildDiscordChunksShortTextProducesOneChunk(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 0, 'newsSid' => 42]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $homeText = "Player A signs with Miami.\nPlayer B signs with Chicago.\nPlayer C signs with Boston.";
        $processor->executeSignings(1, $signings, 'FA Day 1', $homeText, 'Body text');

        $this->assertGreaterThan(0, count($dispatcher->messages), 'Dispatcher must be called');
        $this->assertCount(1, $dispatcher->messages, 'Short text should produce exactly one chunk');
        $this->assertStringEndsWith(
            'https://iblhoops.net/ibl5/modules.php?name=News&file=article&sid=42',
            $dispatcher->messages[0]
        );
    }

    public function testBuildDiscordChunksLongTextSplitsOnLineBoundaries(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 0, 'newsSid' => 7]);

        // Build text that is well over 2000 characters with explicit line boundaries
        $lines = [];
        for ($i = 0; $i < 30; $i++) {
            $lines[] = str_repeat('A', 80) . " signing line $i";
        }
        $homeText = implode("\n", $lines);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $processor->executeSignings(1, $signings, 'FA Day 1', $homeText, 'Body text');

        $this->assertGreaterThan(0, count($dispatcher->messages), 'Dispatcher must be called');
        $this->assertGreaterThanOrEqual(2, count($dispatcher->messages), 'Long text should split into multiple chunks');

        foreach ($dispatcher->messages as $chunk) {
            $this->assertLessThanOrEqual(2000, mb_strlen($chunk), 'No chunk may exceed 2000 characters');
        }

        // Concatenating all messages (minus the final link) should recover all input lines
        $allText = implode("\n", $dispatcher->messages);
        foreach ($lines as $line) {
            $this->assertStringContainsString($line, $allText);
        }
    }

    public function testBuildDiscordChunksNormalizesBrNewline(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 0, 'newsSid' => 5]);

        $homeText = "Player A signs.<br>Player B signs.\r\nPlayer C signs.\r\n\r\nPlayer D signs.";
        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $processor->executeSignings(1, $signings, 'FA Day 1', $homeText, 'Body text');

        $this->assertGreaterThan(0, count($dispatcher->messages), 'Dispatcher must be called');
        $allText = implode('', $dispatcher->messages);
        $this->assertStringNotContainsString('<br>', $allText);
        $this->assertStringNotContainsString("\r", $allText);
        $this->assertStringNotContainsString("\n\n", $allText);
    }

    public function testBuildDiscordChunksArticleLinkOnLastChunkOnly(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 0, 'newsSid' => 99]);

        // Build multi-chunk text
        $lines = [];
        for ($i = 0; $i < 30; $i++) {
            $lines[] = str_repeat('B', 80) . " line $i";
        }
        $homeText = implode("\n", $lines);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $processor->executeSignings(1, $signings, 'FA Day 1', $homeText, 'Body text');

        $this->assertGreaterThan(0, count($dispatcher->messages), 'Dispatcher must be called');
        $link = 'https://iblhoops.net/ibl5/modules.php?name=News&file=article&sid=99';
        $linkCount = 0;
        foreach ($dispatcher->messages as $chunk) {
            if (str_contains($chunk, $link)) {
                $linkCount++;
            }
        }
        $this->assertSame(1, $linkCount, 'Link must appear exactly once');
        $this->assertStringContainsString($link, $dispatcher->messages[array_key_last($dispatcher->messages)], 'Link must be on the last chunk');
    }

    public function testBuildDiscordChunksArticleLinkForcedToOwnChunkAtBoundary(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 0, 'newsSid' => 99]);

        // Final chunk is 1933 chars; link for sid=99 is 67 chars; 1933 + 1("\n") + 67 = 2001 > 2000,
        // forcing the link into its own final message (the else branch of the link-budget check).
        $homeText = str_repeat('B', 2000) . "\n" . str_repeat('A', 1933);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $processor->executeSignings(1, $signings, 'FA Day 1', $homeText, 'Body text');

        $this->assertGreaterThan(0, count($dispatcher->messages), 'Dispatcher must be called');
        $link = 'https://iblhoops.net/ibl5/modules.php?name=News&file=article&sid=99';
        $lastChunk = $dispatcher->messages[array_key_last($dispatcher->messages)];
        $this->assertSame($link, $lastChunk, 'Link must be the sole content of the last chunk when the previous chunk is too full');
        foreach ($dispatcher->messages as $chunk) {
            $this->assertLessThanOrEqual(2000, mb_strlen($chunk), 'No chunk may exceed 2000 characters');
        }
    }

    public function testBuildDiscordChunksOversizedSingleLine(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 0, 'newsSid' => 3]);

        // Single line of 5000 characters with no newline
        $homeText = str_repeat('X', 5000);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $processor->executeSignings(1, $signings, 'FA Day 1', $homeText, 'Body text');

        $this->assertGreaterThan(0, count($dispatcher->messages), 'Dispatcher must be called');
        foreach ($dispatcher->messages as $chunk) {
            $this->assertLessThanOrEqual(2000, mb_strlen($chunk), 'No chunk may exceed 2000 characters');
        }

        // All the X characters plus the link must be present somewhere
        $allText = implode('', $dispatcher->messages);
        $this->assertStringContainsString(str_repeat('X', 100), $allText, 'Content must be preserved');
    }

    public function testExecuteSigningsDiscordFailureDoesNotPropagateAndAddsNotice(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeThrowingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 0, 'newsSid' => 42]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', 'Home text', 'Body text');

        $this->assertTrue($result['success'], 'success must stay true when Discord fails');
        $this->assertSame(1, $result['successCount']);
        $this->assertStringContainsString('post manually', $result['message']);
    }

    public function testExecuteSigningsDispatcherNotCalledWhenErrorCountPositive(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 1, 'newsSid' => 7]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', 'Home text', 'Body text');

        $this->assertFalse($result['success']);
        $this->assertCount(0, $dispatcher->messages, 'Dispatcher must not be called when errorCount > 0');
    }

    public function testExecuteSigningsDispatcherNotCalledWhenNewsSidZero(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 3, 'errorCount' => 0, 'newsSid' => 0]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', 'Home text', 'Body text');

        $this->assertTrue($result['success']);
        $this->assertCount(0, $dispatcher->messages, 'Dispatcher must not be called when newsSid is 0');
    }

    public function testExecuteSigningsDispatchesSigningsTextNotBodyText(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 1, 'errorCount' => 0, 'newsSid' => 10]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $processor->executeSignings(1, $signings, 'FA Day 1', 'HOMETEXT_MARKER', 'BODYTEXT_MARKER');

        $this->assertGreaterThan(0, count($dispatcher->messages), 'Dispatcher must be called');
        $allText = implode('', $dispatcher->messages);
        $this->assertStringContainsString('HOMETEXT_MARKER', $allText);
        $this->assertStringNotContainsString('BODYTEXT_MARKER', $allText);
    }

    // ============================================
    // buildDiscordChunks() — real production story regression
    //
    // fixtures/fa-day12-hometext.txt is the verbatim nuke_stories.hometext
    // captured from a Day 12 free agency run (sid 4401) in which 80 players
    // signed. That run was posted to Discord end-to-end and produced exactly
    // four messages; these tests pin that observed behaviour.
    // ============================================

    public function testBuildDiscordChunksRealDay12StoryProducesFourMessagesOfExactLength(): void
    {
        $dispatcher = $this->dispatchDay12Story();

        // Observed byte-for-byte in the end-to-end run that posted this story.
        // Exact lengths (not just the count) catch an off-by-one in the greedy
        // packer that a bare "4 chunks" assertion would sail past — chunk 3 sits
        // three characters under the limit.
        $lengths = array_map(
            static fn (string $m): int => mb_strlen($m),
            $dispatcher->messages
        );
        $this->assertSame([1946, 1899, 1997, 1929], $lengths);
    }

    public function testBuildDiscordChunksRealDay12StoryKeepsEveryMessageUnderTheLimit(): void
    {
        $dispatcher = $this->dispatchDay12Story();

        foreach ($dispatcher->messages as $index => $message) {
            $this->assertLessThanOrEqual(
                self::DISCORD_MESSAGE_LIMIT,
                mb_strlen($message),
                "Message {$index} exceeds Discord's " . self::DISCORD_MESSAGE_LIMIT . '-character limit'
            );
        }
    }

    public function testBuildDiscordChunksRealDay12StoryAppendsLinkToLastMessageOnly(): void
    {
        $dispatcher = $this->dispatchDay12Story();
        $link = 'https://iblhoops.net/ibl5/modules.php?name=News&file=article&sid=' . self::DAY12_NEWS_SID;

        $last = array_key_last($dispatcher->messages);
        foreach ($dispatcher->messages as $index => $message) {
            if ($index === $last) {
                $this->assertStringEndsWith("\n" . $link, $message, 'Last message must carry the article link');
                continue;
            }
            $this->assertStringNotContainsString($link, $message, "Message {$index} must not carry the article link");
        }

        // The link fits inside message 4 (1929 chars), so it must NOT become a
        // fifth, near-empty message.
        $this->assertCount(4, $dispatcher->messages);
    }

    public function testBuildDiscordChunksRealDay12StoryRoundTripsWithNoLossOrReordering(): void
    {
        $dispatcher = $this->dispatchDay12Story();
        $link = 'https://iblhoops.net/ibl5/modules.php?name=News&file=article&sid=' . self::DAY12_NEWS_SID;

        // Precondition: this invariant holds only when no single input line
        // exceeds the limit. Over-limit lines take the mb_str_split() path,
        // which inserts no separator and so cannot be rejoined with "\n".
        $normalized = $this->normalizeLikeProcessor($this->loadDay12HomeText());
        foreach (explode("\n", $normalized) as $line) {
            self::assertLessThanOrEqual(
                self::DISCORD_MESSAGE_LIMIT,
                mb_strlen($line),
                'Fixture must contain no over-limit line, or the round-trip invariant does not apply'
            );
        }

        $rejoined = implode("\n", $dispatcher->messages);
        $rejoined = mb_substr($rejoined, 0, mb_strlen($rejoined) - mb_strlen("\n" . $link));

        // Exact equality proves three things at once: no line was dropped, no
        // line was duplicated, and the original line order survived splitting.
        $this->assertSame($normalized, $rejoined);
    }

    public function testBuildDiscordChunksRealDay12StoryPacksGreedily(): void
    {
        $dispatcher = $this->dispatchDay12Story();
        $link = 'https://iblhoops.net/ibl5/modules.php?name=News&file=article&sid=' . self::DAY12_NEWS_SID;

        $chunks = $dispatcher->messages;
        $lastIndex = array_key_last($chunks);
        $chunks[$lastIndex] = mb_substr(
            $chunks[$lastIndex],
            0,
            mb_strlen($chunks[$lastIndex]) - mb_strlen("\n" . $link)
        );

        // A split is only legitimate when the very next line could not have fit.
        // Without this, an over-eager splitter that emitted 8 half-full messages
        // would still pass every other assertion here.
        for ($i = 0; $i < $lastIndex; $i++) {
            $nextLine = explode("\n", $chunks[$i + 1], 2)[0];
            $this->assertGreaterThan(
                self::DISCORD_MESSAGE_LIMIT,
                mb_strlen($chunks[$i]) + 1 + mb_strlen($nextLine),
                "Message {$i} was split early — the first line of message " . ($i + 1) . ' would have fit'
            );
        }
    }

    public function testExecuteSigningsDiscordFailureMidLoopReportsResumePoint(): void
    {
        // The dispatch loop aborts into its catch on the first throw, so parts after
        // the failure are never sent. Parts already delivered are visible to the whole
        // league, so the operator notice must name how many landed and where to resume
        // — otherwise reposting the full story duplicates everything up to the failure.
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeDispatcherFailingAfter(1);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 80, 'errorCount' => 0, 'newsSid' => self::DAY12_NEWS_SID]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $result = $processor->executeSignings(
            12,
            $signings,
            'FA Day 12',
            $this->loadDay12HomeText(),
            'Body text'
        );

        // Anchor the claim: this story really does produce 4 chunks, so the
        // single delivered message below means 3 were dropped — not that the
        // story happened to fit in one message all along.
        $this->assertCount(4, $this->dispatchDay12Story()->messages, 'Precondition: this story splits into 4 chunks');
        $this->assertCount(1, $dispatcher->messages, 'Chunks after the failing one are dropped, not retried');
        $this->assertTrue($result['success'], 'A Discord outage must not fail the signings themselves');
        $this->assertSame(80, $result['successCount']);
        $this->assertStringContainsString('post manually', $result['message']);

        // The whole point of the notice: it must distinguish "1 of 4 landed" from
        // "nothing landed", and name the part to resume from.
        $this->assertStringContainsString(
            '1 of 4 parts',
            $result['message'],
            'Notice must name how many parts were delivered out of the total'
        );
        $this->assertStringContainsString(
            'parts 1-1 are already in the channel',
            $result['message'],
            'Notice must say which parts the league can already see'
        );
        $this->assertStringContainsString(
            'from part 2',
            $result['message'],
            'Notice must name the part to resume manual posting from'
        );
    }

    public function testExecuteSigningsDiscordFailureOnFirstChunkReportsNothingPosted(): void
    {
        // The complementary case: when the very first dispatch throws, nothing reached
        // the channel, so the operator must be told to post the whole story — not
        // handed a resume point that would silently skip the opening part.
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeDispatcherFailingAfter(0);

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 80, 'errorCount' => 0, 'newsSid' => self::DAY12_NEWS_SID]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $result = $processor->executeSignings(
            12,
            $signings,
            'FA Day 12',
            $this->loadDay12HomeText(),
            'Body text'
        );

        $this->assertCount(0, $dispatcher->messages, 'Nothing may reach the channel when the first dispatch throws');
        $this->assertTrue($result['success'], 'A Discord outage must not fail the signings themselves');
        $this->assertStringContainsString('nothing was posted', $result['message']);
        $this->assertStringContainsString('post manually', $result['message']);
        $this->assertStringNotContainsString(
            'from part',
            $result['message'],
            'A total failure must not offer a resume point'
        );
    }

    // ============================================
    // executeSignings() — characterization pins (exact results and log contexts)
    // ============================================

    public function testExecuteSigningsPinsEmptySigningsResult(): void
    {
        $processor = new FreeAgencyAdminProcessor(
            $this->makeRepositoryReturningCounts(9, 9, 9),
            $this->mockDb,
            null,
            $this->makeRecordingDispatcher()
        );

        $result = $processor->executeSignings(1, [], 'FA Day 1', '', '');

        $this->assertSame(
            ['success' => false, 'successCount' => 0, 'errorCount' => 0, 'message' => 'No operations were executed.'],
            $result
        );
    }

    public function testExecuteSigningsPinsDayAlreadyProcessedResultAndWarningContext(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willThrowException(new \FreeAgency\DayAlreadyProcessedException('Day already processed'));
        $logger = $this->makeContextRecordingLogger();
        $dispatcher = $this->makeRecordingDispatcher();

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, $logger, $dispatcher);
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', '', '');

        $this->assertSame(
            [
                'success' => false,
                'successCount' => 0,
                'errorCount' => 0,
                'message' => 'Day 1 has already been processed. Re-running it is blocked.',
            ],
            $result
        );
        $this->assertSame(
            [[
                'level' => \Psr\Log\LogLevel::WARNING,
                'message' => 'fa_signings_blocked_already_processed',
                'context' => [
                    'action' => 'fa_signings_blocked_already_processed',
                    'day' => 1,
                    'signings_submitted' => 1,
                ],
            ]],
            $logger->records
        );
        $this->assertSame([], $dispatcher->messages);
    }

    public function testExecuteSigningsPinsSuccessResultWithoutNewsStory(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();
        $discordLogger = $this->makeContextRecordingLogger();

        $processor = new FreeAgencyAdminProcessor(
            $this->makeRepositoryReturningCounts(3, 0, 0),
            $this->mockDb,
            null,
            $dispatcher
        );
        $this->swapDiscordLogger($processor, $discordLogger);
        $result = $processor->executeSignings(1, $signings, 'FA Day 1', '', '');

        $this->assertSame(
            [
                'success' => true,
                'successCount' => 3,
                'errorCount' => 0,
                'message' => 'Successfully executed 3 operations. Free agents have been assigned to teams.',
            ],
            $result
        );
        $this->assertSame([], $dispatcher->messages);
        $this->assertSame([], $discordLogger->records);
    }

    public function testExecuteSigningsPinsSuccessResultWhenDiscordFullyDelivered(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();
        $discordLogger = $this->makeContextRecordingLogger();

        $processor = new FreeAgencyAdminProcessor(
            $this->makeRepositoryReturningCounts(80, 0, self::DAY12_NEWS_SID),
            $this->mockDb,
            null,
            $dispatcher
        );
        $this->swapDiscordLogger($processor, $discordLogger);
        $result = $processor->executeSignings(12, $signings, 'FA Day 12', $this->loadDay12HomeText(), 'Body text');

        $this->assertSame(
            [
                'success' => true,
                'successCount' => 80,
                'errorCount' => 0,
                'message' => 'Successfully executed 80 operations. Free agents have been assigned to teams.',
            ],
            $result
        );
        $this->assertCount(4, $dispatcher->messages);
        $this->assertSame([], $discordLogger->records);
    }

    public function testExecuteSigningsPinsPartialDiscordFailureResultAndDiscordLogContext(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeDispatcherFailingAfter(1);
        $logger = $this->makeContextRecordingLogger();
        $discordLogger = $this->makeContextRecordingLogger();

        $processor = new FreeAgencyAdminProcessor(
            $this->makeRepositoryReturningCounts(80, 0, self::DAY12_NEWS_SID),
            $this->mockDb,
            $logger,
            $dispatcher
        );
        $this->swapDiscordLogger($processor, $discordLogger);
        $result = $processor->executeSignings(12, $signings, 'FA Day 12', $this->loadDay12HomeText(), 'Body text');

        $this->assertSame(
            [
                'success' => true,
                'successCount' => 80,
                'errorCount' => 0,
                'message' => 'Successfully executed 80 operations. Free agents have been assigned to teams.'
                    . ' (Discord post to #free-agency failed after 1 of 4 parts'
                    . ' — parts 1-1 are already in the channel; post manually from part 2.)',
            ],
            $result
        );
        $this->assertSame(
            [[
                'level' => \Psr\Log\LogLevel::ERROR,
                'message' => 'fa_signings_discord_post_failed',
                'context' => [
                    'action' => 'fa_signings_discord_post_failed',
                    'day' => 12,
                    'news_sid' => self::DAY12_NEWS_SID,
                    'delivered_chunks' => 1,
                    'total_chunks' => 4,
                    'error' => 'Discord unavailable',
                ],
            ]],
            $discordLogger->records
        );
        $this->assertSame(['fa_signings_executed'], array_column($logger->records, 'message'));
    }

    public function testExecuteSigningsPinsFirstChunkDiscordFailureResultAndDiscordLogContext(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeDispatcherFailingAfter(0);
        $discordLogger = $this->makeContextRecordingLogger();

        $processor = new FreeAgencyAdminProcessor(
            $this->makeRepositoryReturningCounts(80, 0, self::DAY12_NEWS_SID),
            $this->mockDb,
            null,
            $dispatcher
        );
        $this->swapDiscordLogger($processor, $discordLogger);
        $result = $processor->executeSignings(12, $signings, 'FA Day 12', $this->loadDay12HomeText(), 'Body text');

        $this->assertSame(
            [
                'success' => true,
                'successCount' => 80,
                'errorCount' => 0,
                'message' => 'Successfully executed 80 operations. Free agents have been assigned to teams.'
                    . ' (Discord post to #free-agency failed — nothing was posted; post manually.)',
            ],
            $result
        );
        $this->assertSame(
            [[
                'level' => \Psr\Log\LogLevel::ERROR,
                'message' => 'fa_signings_discord_post_failed',
                'context' => [
                    'action' => 'fa_signings_discord_post_failed',
                    'day' => 12,
                    'news_sid' => self::DAY12_NEWS_SID,
                    'delivered_chunks' => 0,
                    'total_chunks' => 4,
                    'error' => 'Discord unavailable',
                ],
            ]],
            $discordLogger->records
        );
    }

    public function testExecuteSigningsPinsCompletedWithErrorsResult(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $processor = new FreeAgencyAdminProcessor(
            $this->makeRepositoryReturningCounts(2, 1, self::DAY12_NEWS_SID),
            $this->mockDb,
            null,
            $dispatcher
        );
        $result = $processor->executeSignings(12, $signings, 'FA Day 12', $this->loadDay12HomeText(), 'Body text');

        $this->assertSame(
            [
                'success' => false,
                'successCount' => 2,
                'errorCount' => 1,
                'message' => 'Completed with errors: 2 operations succeeded, 1 operations failed.',
            ],
            $result
        );
        $this->assertSame([], $dispatcher->messages);
    }

    public function testExecuteSigningsPinsZeroSuccessZeroErrorAsCompletedWithErrors(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $processor = new FreeAgencyAdminProcessor(
            $this->makeRepositoryReturningCounts(0, 0, self::DAY12_NEWS_SID),
            $this->mockDb,
            null,
            $dispatcher
        );
        $result = $processor->executeSignings(12, $signings, 'FA Day 12', $this->loadDay12HomeText(), 'Body text');

        $this->assertSame(
            [
                'success' => false,
                'successCount' => 0,
                'errorCount' => 0,
                'message' => 'Completed with errors: 0 operations succeeded, 0 operations failed.',
            ],
            $result
        );
        $this->assertSame([], $dispatcher->messages);
    }

    public function testExecuteSigningsLogsExecutedContextBeforeFirstDiscordDispatch(): void
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $logger = $this->makeContextRecordingLogger();
        $dispatcher = new class ($logger) implements FreeAgencyDiscordDispatcherInterface {
            /** @var list<int> */
            public array $recordCountsAtDispatch = [];

            /** @param \Psr\Log\AbstractLogger&object{records: list<array{level: mixed, message: string, context: array<mixed>}>} $logger */
            public function __construct(private \Psr\Log\AbstractLogger $logger)
            {
            }

            public function dispatch(string $message): void
            {
                $records = $this->logger->records ?? null;
                assert(is_array($records));
                $this->recordCountsAtDispatch[] = count($records);
            }
        };

        $processor = new FreeAgencyAdminProcessor(
            $this->makeRepositoryReturningCounts(80, 0, self::DAY12_NEWS_SID),
            $this->mockDb,
            $logger,
            $dispatcher
        );
        $processor->executeSignings(12, $signings, 'FA Day 12', $this->loadDay12HomeText(), 'Body text');

        $this->assertSame([1, 1, 1, 1], $dispatcher->recordCountsAtDispatch);
        $this->assertSame(
            [[
                'level' => \Psr\Log\LogLevel::INFO,
                'message' => 'fa_signings_executed',
                'context' => [
                    'action' => 'fa_signings_executed',
                    'day' => 12,
                    'success_count' => 80,
                    'error_count' => 0,
                ],
            ]],
            $logger->records
        );
    }

    // ============================================
    // processDay() — processed_at field from repository
    // ============================================

    public function testProcessDayExposesProcessedAtFromRepository(): void
    {
        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([]);
        $stub->method('getPlayerDemandsBatch')->willReturn([]);
        $stub->method('getDayProcessedMarker')->willReturn('2026-09-14 12:00:00');

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $this->assertSame('2026-09-14 12:00:00', $result['processed_at']);
    }

    public function testProcessDayExposesNullProcessedAtWhenDayNotRun(): void
    {
        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('getAllOffersWithBirdYears')->willReturn([]);
        $stub->method('getPlayerDemandsBatch')->willReturn([]);
        $stub->method('getDayProcessedMarker')->willReturn(null);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb);
        $result = $processor->processDay(1);

        $this->assertNull($result['processed_at']);
    }

    // ============================================
    // HELPERS
    // ============================================

    /**
     * Run the real Day 12 story through executeSignings() and capture what was dispatched.
     *
     * @return FreeAgencyDiscordDispatcherInterface&object{messages: list<string>}
     */
    private function dispatchDay12Story(): FreeAgencyDiscordDispatcherInterface
    {
        $signings = [$this->makeSigning(1, 10, 'Miami', 500, 0, 0, 0, 0, 0, 1, false, false)];
        $dispatcher = $this->makeRecordingDispatcher();

        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => 80, 'errorCount' => 0, 'newsSid' => self::DAY12_NEWS_SID]);

        $processor = new FreeAgencyAdminProcessor($stub, $this->mockDb, null, $dispatcher);
        $processor->executeSignings(12, $signings, 'FA Day 12', $this->loadDay12HomeText(), 'Body text');

        return $dispatcher;
    }

    /**
     * Configure MockDatabase with team and player rows for processDay() tests.
     * Team::initialize() and Player::withPlayerID() query the DB directly.
     */
    private function configureMockDbForProcessDay(): void
    {
        // Minimal team row for Team::initialize() — matched by ibl_team_info handler
        $teamRow = [
            'teamid' => 1,
            'team_city' => 'Test City',
            'team_name' => 'Test Team',
            'color1' => '#000000',
            'color2' => '#FFFFFF',
            'arena' => 'Test Arena',
            'capacity' => 20000,
            'owner_name' => 'Owner',
            'owner_email' => 'owner@test.com',
            'discord_id' => null,
            'used_extension_this_chunk' => 0,
            'used_extension_this_season' => 0,
            'has_mle' => 0,
            'has_lle' => 0,
            'contract_wins' => 40,
            'contract_losses' => 42,
            'contract_avg_w' => 40,
            'contract_avg_l' => 42,
            'league_record' => '40-42',
        ];
        $this->mockDb->setMockTeamData([$teamRow]);

        // Minimal player row for Player::withPlayerID() — matched by pid filter
        $playerRow = [
            'pid' => 100,
            'ordinal' => 1,
            'name' => 'Test Player',
            'nickname' => null,
            'age' => 25,
            'peak' => 28,
            'teamid' => 0,
            'pos' => 'PF',
            'stamina' => 5,
            'oo' => 50, 'od' => 50, 'r_drive_off' => 50, 'dd' => 50,
            'po' => 50, 'pd' => 50, 'r_trans_off' => 50, 'td' => 50,
            'clutch' => 3, 'consistency' => 3,
            'pg_depth' => 0, 'sg_depth' => 0, 'sf_depth' => 0, 'pf_depth' => 5, 'c_depth' => 0,
            'dc_pg_depth' => 0, 'dc_sg_depth' => 0, 'dc_sf_depth' => 0, 'dc_pf_depth' => 5, 'dc_c_depth' => 0,
            'dc_can_play_in_game' => 1, 'dc_minutes' => 30,
            'dc_of' => 0, 'dc_df' => 0, 'dc_oi' => 0, 'dc_di' => 0, 'dc_bh' => 0,
            'active' => 1,
            'talent' => 50, 'skill' => 50, 'intangibles' => 50, 'coach' => 0,
            'loyalty' => 3, 'playing_time' => 3, 'winner' => 3, 'tradition' => 3, 'security' => 3,
            'exp' => 5, 'bird' => 1,
            'cy' => 0, 'cyt' => 0, 'salary_yr1' => 0, 'salary_yr2' => 0, 'salary_yr3' => 0, 'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0,
            'fa_signing_flag' => 0,
            'stats_gs' => 0, 'stats_gm' => 0, 'stats_min' => 0,
            'stats_fgm' => 0, 'stats_fga' => 0, 'stats_ftm' => 0, 'stats_fta' => 0,
            'stats_3gm' => 0, 'stats_3ga' => 0,
            'stats_orb' => 0, 'stats_drb' => 0, 'stats_ast' => 0,
            'stats_stl' => 0, 'stats_tvr' => 0, 'stats_blk' => 0, 'stats_pf' => 0,
            'r_fga' => 50, 'r_fgp' => 50, 'r_fta' => 50, 'r_ftp' => 50,
            'r_3ga' => 50, 'r_3gp' => 50, 'r_orb' => 50, 'r_drb' => 50,
            'r_ast' => 50, 'r_stl' => 50, 'r_tvr' => 50, 'r_blk' => 50, 'r_foul' => 50,
            'draftround' => 1, 'draftedby' => 'MIA', 'draftedbycurrentname' => 'Miami',
            'draftyear' => 2020, 'draftpickno' => 1,
            'injured' => 0, 'htft' => 6, 'htin' => 8, 'wt' => 220,
            'retired' => 0, 'college' => 'Test University',
            'sh_pts' => 0, 'sh_reb' => 0, 'sh_ast' => 0, 'sh_stl' => 0, 'sh_blk' => 0,
            's_dd' => 0, 's_td' => 0,
            'sp_pts' => 0, 'sp_reb' => 0, 'sp_ast' => 0, 'sp_stl' => 0, 'sp_blk' => 0,
            'ch_pts' => 0, 'ch_reb' => 0, 'ch_ast' => 0, 'ch_stl' => 0, 'ch_blk' => 0,
            'c_dd' => 0, 'c_td' => 0,
            'cp_pts' => 0, 'cp_reb' => 0, 'cp_ast' => 0, 'cp_stl' => 0, 'cp_blk' => 0,
            'car_gm' => 0, 'car_min' => 0,
            'car_fgm' => 0, 'car_fga' => 0, 'car_ftm' => 0, 'car_fta' => 0,
            'car_3gm' => 0, 'car_3ga' => 0,
            'car_orb' => 0, 'car_drb' => 0, 'car_reb' => 0,
            'car_ast' => 0, 'car_stl' => 0, 'car_tvr' => 0, 'car_blk' => 0,
            'car_pf' => 0, 'car_pts' => 0,
            'car_playoff_min' => 0, 'car_preseason_min' => 0,
            'droptime' => 0,
        ];
        // Route player queries via onQuery (highest priority) — needed because
        // PlayerRepository::loadByID() JOINs ibl_team_info, which would otherwise
        // trigger MockDatabase's built-in team handler and return team data
        $this->mockDb->onQuery('FROM ibl_plr', [$playerRow]);
    }

    /**
     * @return FreeAgencyDiscordDispatcherInterface&object{messages: list<string>}
     */
    private function makeRecordingDispatcher(): FreeAgencyDiscordDispatcherInterface
    {
        return new class implements FreeAgencyDiscordDispatcherInterface {
            /** @var list<string> */
            public array $messages = [];

            public function dispatch(string $message): void
            {
                $this->messages[] = $message;
            }
        };
    }

    /**
     * PSR-3 logger that records level, message and context for exact-context pins.
     *
     * @return \Psr\Log\AbstractLogger&object{records: list<array{level: mixed, message: string, context: array<mixed>}>}
     */
    private function makeContextRecordingLogger(): \Psr\Log\AbstractLogger
    {
        return new class extends \Psr\Log\AbstractLogger {
            /** @var list<array{level: mixed, message: string, context: array<mixed>}> */
            public array $records = [];

            public function log(mixed $level, string|\Stringable $message, array $context = []): void
            {
                $this->records[] = ['level' => $level, 'message' => (string) $message, 'context' => $context];
            }
        };
    }

    /**
     * Test-only: replace the private, non-injectable discordLogger so its calls are observable.
     * Production construction is unchanged; the constructor still always uses
     * LoggerFactory::getChannel('discord').
     */
    private function swapDiscordLogger(FreeAgencyAdminProcessor $processor, \Psr\Log\LoggerInterface $logger): void
    {
        $property = new \ReflectionProperty(FreeAgencyAdminProcessor::class, 'discordLogger');
        $property->setValue($processor, $logger);
    }

    private function makeRepositoryReturningCounts(int $successCount, int $errorCount, int $newsSid): FreeAgencyAdminRepositoryInterface
    {
        $stub = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $stub->method('executeSigningsTransactionally')
            ->willReturn(['successCount' => $successCount, 'errorCount' => $errorCount, 'newsSid' => $newsSid]);

        return $stub;
    }

    private function makeThrowingDispatcher(): FreeAgencyDiscordDispatcherInterface
    {
        return new class implements FreeAgencyDiscordDispatcherInterface {
            public function dispatch(string $message): void
            {
                throw new \RuntimeException('Discord unavailable');
            }
        };
    }

    /**
     * A dispatcher that succeeds for the first $succeedFor calls and then throws.
     *
     * Models a partial Discord outage part-way through a multi-chunk post.
     *
     * @return FreeAgencyDiscordDispatcherInterface&object{messages: list<string>}
     */
    private function makeDispatcherFailingAfter(int $succeedFor): FreeAgencyDiscordDispatcherInterface
    {
        return new class ($succeedFor) implements FreeAgencyDiscordDispatcherInterface {
            /** @var list<string> */
            public array $messages = [];

            public function __construct(private int $succeedFor)
            {
            }

            public function dispatch(string $message): void
            {
                if (count($this->messages) >= $this->succeedFor) {
                    throw new \RuntimeException('Discord unavailable');
                }
                $this->messages[] = $message;
            }
        };
    }

    /** Load the real production Day 12 signings story captured from nuke_stories sid 4401. */
    private function loadDay12HomeText(): string
    {
        $path = self::FIXTURES . '/fa-day12-hometext.txt';
        $text = file_get_contents($path);
        self::assertIsString($text, "Fixture must be readable: {$path}");

        return $text;
    }

    /**
     * Re-apply buildDiscordChunks()'s normalization so tests can compare against its input.
     *
     * Mirrors FreeAgencyAdminProcessor::buildDiscordChunks() lines 350-353.
     */
    private function normalizeLikeProcessor(string $text): string
    {
        $normalized = str_replace(["\r\n", "\r"], "\n", $text);
        $normalized = str_replace('<br>', "\n", $normalized);
        $normalized = (string) preg_replace('/\n{2,}/', "\n", $normalized);

        return trim($normalized);
    }

    /**
     * @return array{playerId: int, teamId: int, teamName: string, offers: array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int}, offerYears: int, offerTotal: float, usedMle: bool, usedLle: bool}
     */
    private function makeSigning(
        int $playerId,
        int $teamId,
        string $teamName,
        int $offer1,
        int $offer2,
        int $offer3,
        int $offer4,
        int $offer5,
        int $offer6,
        int $offerYears,
        bool $usedMle,
        bool $usedLle
    ): array {
        return [
            'playerId' => $playerId,
            'teamId' => $teamId,
            'teamName' => $teamName,
            'offers' => [
                'offer1' => $offer1,
                'offer2' => $offer2,
                'offer3' => $offer3,
                'offer4' => $offer4,
                'offer5' => $offer5,
                'offer6' => $offer6,
            ],
            'offerYears' => $offerYears,
            'offerTotal' => ($offer1 + $offer2 + $offer3 + $offer4 + $offer5 + $offer6) / 100,
            'usedMle' => $usedMle,
            'usedLle' => $usedLle,
        ];
    }

    /**
     * @return array{name: string, pid: int, team: string, teamid: int, offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int, bird: int, mle: int, lle: int, random: int, perceivedvalue: float}
     */
    private function makeOfferRow(
        string $name,
        int $pid,
        string $team,
        int $teamid,
        int $offer1,
        int $offer2,
        int $offer3,
        int $offer4,
        int $offer5,
        int $offer6,
        int $bird,
        int $mle,
        int $lle,
        int $random,
        float $perceivedvalue
    ): array {
        return [
            'name' => $name,
            'pid' => $pid,
            'team' => $team,
            'teamid' => $teamid,
            'offer1' => $offer1,
            'offer2' => $offer2,
            'offer3' => $offer3,
            'offer4' => $offer4,
            'offer5' => $offer5,
            'offer6' => $offer6,
            'bird' => $bird,
            'mle' => $mle,
            'lle' => $lle,
            'random' => $random,
            'perceivedvalue' => $perceivedvalue,
        ];
    }

    private function leagueContextStub(bool $isOlympics): LeagueContext
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn($isOlympics);

        return $context;
    }
}
