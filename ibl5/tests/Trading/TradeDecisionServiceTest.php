<?php

declare(strict_types=1);

namespace Tests\Trading;

use Discord\Discord;
use EventLog\EventLogger;
use EventLog\EventLogRepository;
use Logging\LoggerFactory;
use Monolog\Handler\TestHandler;
use Tests\EventLog\PendingEventFactory;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\TradeAutoRejectServiceInterface;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\TradeDecisionService;
use Trading\TradeExecutionService;

class TradeDecisionServiceTest extends TestCase
{
    protected function setUp(): void
    {
        EventLogger::reset();
    }

    protected function tearDown(): void
    {
        EventLogger::reset();
        Discord::init('');
        LoggerFactory::reset();
    }

    private function flushedAction(?string $expected): void
    {
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->once())
             ->method('insert')
             ->with(self::anything(), self::anything(), $expected);

        EventLogger::flush($repo);
    }

    private function buildService(
        ?TradeOfferRepositoryInterface $offerRepo = null,
        ?TradeExecutionServiceInterface $executionService = null,
        ?LoggerInterface $auditLogger = null,
        ?LoggerInterface $tradeLogger = null,
        ?TeamIdentityRepositoryInterface $teamIdentityRepo = null,
        ?TradeAutoRejectServiceInterface $autoReject = null,
    ): TradeDecisionService {
        return new TradeDecisionService(
            $offerRepo ?? self::createStub(TradeOfferRepositoryInterface::class),
            $executionService ?? self::createStub(TradeExecutionServiceInterface::class),
            $teamIdentityRepo ?? self::createStub(TeamIdentityRepositoryInterface::class),
            $auditLogger ?? self::createStub(LoggerInterface::class),
            $tradeLogger ?? self::createStub(LoggerInterface::class),
            $autoReject ?? self::createStub(TradeAutoRejectServiceInterface::class),
        );
    }

    public function testRejectRefusesNonPartyAndDeletesNothing(): void
    {
        $offerRepo = self::createMock(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 1]]);
        $offerRepo->expects(self::never())->method('deleteTradeOffer');

        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(false);

        $service = $this->buildService(offerRepo: $offerRepo, executionService: $executionService);
        $verdict = $service->reject(1, 'Non Party Team');

        self::assertFalse($verdict['success']);
        self::assertSame('/ibl5/modules.php?name=Trading&op=reviewtrade&result=reject_error', $verdict['redirect']);
    }

    public function testRejectRefusesEmptyActingTeam(): void
    {
        $offerRepo = self::createMock(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 1, 'trade_from' => 'Metros', 'trade_to' => 'Stars']]);
        $offerRepo->expects(self::never())->method('deleteTradeOffer');

        // Use a real TradeExecutionService backed by a stub offer repo so the test
        // asserts the composed empty-string refusal, not a hand-stubbed false.
        $executionOfferRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $executionOfferRepo->method('getTradesByOfferId')->willReturn([['trade_from' => 'Metros', 'trade_to' => 'Stars']]);
        $teamIdentity = self::createStub(TeamIdentityRepositoryInterface::class);
        $executionService = new TradeExecutionService(
            $executionOfferRepo,
            self::createStub(\Trading\Contracts\TradeProcessorInterface::class),
            self::createStub(\Trading\Contracts\TradeValidatorInterface::class),
            self::createStub(\Repositories\Contracts\SalaryCapRepositoryInterface::class),
            $teamIdentity,
            self::createStub(\Trading\Contracts\TradeCashRepositoryInterface::class),
            self::createStub(\Season\Season::class),
            self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class),
        );

        $service = $this->buildService(offerRepo: $offerRepo, executionService: $executionService);
        $verdict = $service->reject(1, '');

        self::assertFalse($verdict['success']);
        self::assertSame('/ibl5/modules.php?name=Trading&op=reviewtrade&result=reject_error', $verdict['redirect']);
    }

    public function testRejectPassesTheActingTeamToThePartyGate(): void
    {
        $offerRepo = self::createMock(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 1]]);
        $offerRepo->expects(self::never())->method('deleteTradeOffer');

        $executionService = self::createMock(TradeExecutionServiceInterface::class);
        $executionService->expects(self::once())
            ->method('assertActingTeamIsParty')
            ->with(1, 'Outsider Team')
            ->willReturn(false);

        $service = $this->buildService(offerRepo: $offerRepo, executionService: $executionService);
        $verdict = $service->reject(1, 'Outsider Team');

        self::assertFalse($verdict['success']);
    }

    public function testRejectLeavesAcceptedTradeRowsAlone(): void
    {
        $offerRepo = self::createMock(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 1, 'approval' => 'completed']]);
        $offerRepo->expects(self::never())->method('deleteTradeOffer');

        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);

        $service = $this->buildService(offerRepo: $offerRepo, executionService: $executionService);
        $verdict = $service->reject(1, 'Metros');

        self::assertFalse($verdict['success']);
        self::assertStringContainsString('already_processed', $verdict['redirect']);
    }

    public function testRejectReportsAlreadyProcessedWhenTheOfferIsAcceptedBeforeTheDelete(): void
    {
        $offerRepo = self::createMock(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 1, 'approval' => 'Stars']]);
        $offerRepo->expects(self::once())->method('deleteTradeOffer')->with(1)->willReturn(false);

        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);

        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::never())->method('info');
        // The reject notice looks up both GMs, so no lookup means no notice.
        $teamIdentityRepo = self::createMock(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->expects(self::never())->method('getTeamDiscordID');

        EventLogger::arm(PendingEventFactory::make(), self::createStub(\mysqli::class));
        $verdict = $this->buildService(
            offerRepo: $offerRepo,
            executionService: $executionService,
            auditLogger: $auditLogger,
            teamIdentityRepo: $teamIdentityRepo,
        )->reject(1, 'Metros');

        self::assertSame(
            ['success' => false, 'redirect' => '/ibl5/modules.php?name=Trading&op=reviewtrade&result=already_processed'],
            $verdict
        );
        $this->flushedAction(null);
    }

    public function testRejectShortCircuitsOnAlreadyProcessedOffer(): void
    {
        $offerRepo = self::createMock(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([]);
        $offerRepo->expects(self::never())->method('deleteTradeOffer');

        $executionService = self::createMock(TradeExecutionServiceInterface::class);
        $executionService->expects(self::never())->method('assertActingTeamIsParty');

        $service = $this->buildService(offerRepo: $offerRepo, executionService: $executionService);
        $verdict = $service->reject(99, 'Metros');

        self::assertFalse($verdict['success']);
        self::assertStringContainsString('already_processed', $verdict['redirect']);
    }

    public function testRejectDeletesAndReturnsSuccessForParty(): void
    {
        $offerRepo = self::createMock(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 42, 'trade_from' => 'Metros', 'trade_to' => 'Stars']]);
        $offerRepo->expects(self::once())->method('deleteTradeOffer')->with(42)->willReturn(true);

        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);

        $service = $this->buildService(offerRepo: $offerRepo, executionService: $executionService);
        $verdict = $service->reject(42, 'Metros');

        self::assertTrue($verdict['success']);
        self::assertSame('/ibl5/modules.php?name=Trading&op=reviewtrade&result=trade_rejected', $verdict['redirect']);
    }

    public function testRejectLogsRefusalAndAuditsSuccessOnTheRightChannels(): void
    {
        // Refusal case: warning on trade channel, nothing on audit channel
        $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 7]]);

        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(false);

        $tradeLogger = self::createMock(LoggerInterface::class);
        $tradeLogger->expects(self::once())->method('warning')
            ->with('Rejected non-party trade reject attempt', ['offer_id' => 7]);
        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::never())->method('info');

        $service = $this->buildService(
            offerRepo: $offerRepo,
            executionService: $executionService,
            auditLogger: $auditLogger,
            tradeLogger: $tradeLogger,
        );
        $service->reject(7, 'Outsider');

        // Success case: audit entry, no warning
        $offerRepo2 = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo2->method('getTradesByOfferId')->willReturn([['tradeofferid' => 7, 'trade_from' => 'Metros', 'trade_to' => 'Stars']]);
        $offerRepo2->method('deleteTradeOffer')->willReturn(true);

        $executionService2 = self::createStub(TradeExecutionServiceInterface::class);
        $executionService2->method('assertActingTeamIsParty')->willReturn(true);

        $tradeLogger2 = self::createMock(LoggerInterface::class);
        $tradeLogger2->expects(self::never())->method('warning');
        $auditLogger2 = self::createMock(LoggerInterface::class);
        $auditLogger2->expects(self::once())->method('info')
            ->with('trade_offer_rejected', ['offer_id' => 7]);

        $service2 = $this->buildService(
            offerRepo: $offerRepo2,
            executionService: $executionService2,
            auditLogger: $auditLogger2,
            tradeLogger: $tradeLogger2,
        );
        $service2->reject(7, 'Metros');
    }

    public function testRejectSuccessRecordsTradeOfferRejectedEvent(): void
    {
        $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 42, 'trade_from' => 'Metros', 'trade_to' => 'Stars']]);
        $offerRepo->method('deleteTradeOffer')->willReturn(true);
        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);

        EventLogger::arm(PendingEventFactory::make(), self::createStub(\mysqli::class));
        $this->buildService(offerRepo: $offerRepo, executionService: $executionService)
            ->reject(42, 'Metros');

        $this->flushedAction('trade_offer_rejected');
    }

    public function testRejectNonPartyDoesNotRecordEvent(): void
    {
        $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 1]]);
        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(false);

        EventLogger::arm(PendingEventFactory::make(), self::createStub(\mysqli::class));
        $this->buildService(offerRepo: $offerRepo, executionService: $executionService)
            ->reject(1, 'Non Party Team');

        $this->flushedAction(null);
    }

    public function testRejectOfADeadOfferAutoRejectsInsteadOfDeclining(): void
    {
        $offerRepo = self::createMock(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 1, 'trade_from' => 'Metros', 'trade_to' => 'Stars']]);
        $offerRepo->expects(self::never())->method('deleteTradeOffer');
        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);
        $autoReject = self::createMock(TradeAutoRejectServiceInterface::class);
        $autoReject->expects(self::once())->method('rejectIfDead')->with(1)->willReturn(['gone']);
        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::never())->method('info');
        $teamIdentityRepo = self::createMock(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->expects(self::never())->method('getTeamDiscordID');

        EventLogger::arm(PendingEventFactory::make(), self::createStub(\mysqli::class));
        $verdict = $this->buildService(
            offerRepo: $offerRepo,
            executionService: $executionService,
            auditLogger: $auditLogger,
            teamIdentityRepo: $teamIdentityRepo,
            autoReject: $autoReject,
        )->reject(1, 'Metros');

        self::assertSame(
            ['success' => false, 'redirect' => '/ibl5/modules.php?name=Trading&op=reviewtrade&result=auto_rejected'],
            $verdict
        );
        $this->flushedAction(null);
    }

    public function testRejectByANonPartyNeverChecksForADeadOffer(): void
    {
        $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['tradeofferid' => 1]]);
        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(false);
        $autoReject = self::createMock(TradeAutoRejectServiceInterface::class);
        $autoReject->expects(self::never())->method('rejectIfDead');

        $this->buildService(offerRepo: $offerRepo, executionService: $executionService, autoReject: $autoReject)
            ->reject(1, 'Outsider');
    }

    /** @return array<string, array{list<array{tradeofferid: int, trade_from: string, trade_to: string}>}> */
    public static function goneOfferProvider(): array
    {
        return [
            'no rows' => [[]],
            'removed before the delete' => [[['tradeofferid' => 1, 'trade_from' => 'Metros', 'trade_to' => 'Stars']]],
        ];
    }

    /**
     * @param list<array{tradeofferid: int, trade_from: string, trade_to: string}> $rows
     */
    #[DataProvider('goneOfferProvider')]
    public function testRejectOfARemovedOfferLandsOnTheActingTeamsNote(array $rows): void
    {
        $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn($rows);
        $offerRepo->method('deleteTradeOffer')->willReturn(false);
        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);
        $autoReject = self::createMock(TradeAutoRejectServiceInterface::class);
        $autoReject->expects(self::once())->method('hasNote')->with(1, 'Metros')->willReturn(true);

        $verdict = $this->buildService(offerRepo: $offerRepo, executionService: $executionService, autoReject: $autoReject)
            ->reject(1, 'Metros');

        self::assertSame(
            ['success' => false, 'redirect' => '/ibl5/modules.php?name=Trading&op=reviewtrade&result=auto_rejected'],
            $verdict
        );
    }

    /**
     * @param array<int, array{trade_from: string, trade_to: string, approval?: string}> $rows
     * @param list<string> $lookups Team names looked up for the notice, decliner first
     * @return array{success: bool, redirect: string}
     */
    private function rejectRecordingLookups(array $rows, array &$lookups): array
    {
        $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn($rows);
        $offerRepo->method('deleteTradeOffer')->willReturn(true);
        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);
        $teamIdentityRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->method('getTeamDiscordID')->willReturnCallback(
            static function (string $teamName) use (&$lookups): ?int {
                $lookups[] = $teamName;

                return null;
            }
        );

        return $this->buildService(
            offerRepo: $offerRepo,
            executionService: $executionService,
            teamIdentityRepo: $teamIdentityRepo,
        )->reject(1, 'Metros');
    }

    public function testRejectAddressesTheNoticeToTheOtherPartyFromEitherSide(): void
    {
        foreach ([['Metros', 'Stars'], ['Stars', 'Metros']] as [$from, $to]) {
            $lookups = [];
            $this->rejectRecordingLookups([['trade_from' => $from, 'trade_to' => $to]], $lookups);

            self::assertSame(['Metros', 'Stars'], $lookups);
        }
    }

    public function testRejectSendsTheNoticeToTheOtherPartyOnProduction(): void
    {
        // Only the other GM lacks a Discord ID, so sendDM() logs a skip and returns before any network call.
        $handler = new TestHandler();
        LoggerFactory::forTesting($handler);
        Discord::init('iblhoops.net');
        $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['trade_from' => 'Stars', 'trade_to' => 'Metros']]);
        $offerRepo->method('deleteTradeOffer')->willReturn(true);
        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);
        $teamIdentityRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->method('getTeamDiscordID')->willReturnCallback(
            static fn (string $teamName): ?int => $teamName === 'Stars' ? null : 123456789
        );

        $verdict = $this->buildService(
            offerRepo: $offerRepo,
            executionService: $executionService,
            teamIdentityRepo: $teamIdentityRepo,
        )->reject(1, 'Metros');

        self::assertTrue($verdict['success']);
        self::assertTrue($handler->hasWarningThatContains('sendDM skipped: recipient has no Discord ID'));
    }

    public function testRejectStillSucceedsAndLogsWhenTheNoticeFails(): void
    {
        $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['trade_from' => 'Stars', 'trade_to' => 'Metros']]);
        $offerRepo->method('deleteTradeOffer')->willReturn(true);
        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);
        $teamIdentityRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->method('getTeamDiscordID')->willThrowException(new \Exception('Discord DM failed with HTTP 500'));
        $tradeLogger = self::createMock(LoggerInterface::class);
        $tradeLogger->expects(self::once())->method('error')
            ->with('Discord rejection notification failed', ['offer_id' => 42, 'error' => 'Discord DM failed with HTTP 500']);

        $verdict = $this->buildService(
            offerRepo: $offerRepo,
            executionService: $executionService,
            tradeLogger: $tradeLogger,
            teamIdentityRepo: $teamIdentityRepo,
        )->reject(42, 'Metros');

        self::assertTrue($verdict['success']);
    }

    public function testRejectReadsTheOtherPartyFromPendingRowsOnly(): void
    {
        $lookups = [];
        $this->rejectRecordingLookups([
            ['trade_from' => 'Metros', 'trade_to' => 'Cougars', 'approval' => 'completed'],
            ['trade_from' => 'Phoenixes', 'trade_to' => 'Stars'],
            ['trade_from' => 'Stars', 'trade_to' => 'Metros'],
        ], $lookups);

        self::assertSame(['Metros', 'Stars'], $lookups);
    }

    public function testRejectSkipsTheNoticeWhenNoPendingRowNamesTheActingTeam(): void
    {
        $lookups = [];
        $verdict = $this->rejectRecordingLookups([
            ['trade_from' => 'Metros', 'trade_to' => 'Stars', 'approval' => 'completed'],
            ['trade_from' => 'Stars', 'trade_to' => 'Cougars'],
        ], $lookups);

        self::assertSame([], $lookups);
        self::assertTrue($verdict['success']);
    }

    public function testRejectAcceptsOnlyTheOfferIdAndTheSessionTeam(): void
    {
        foreach ([\Trading\Contracts\TradeDecisionServiceInterface::class, TradeDecisionService::class] as $class) {
            $names = array_map(
                static fn (\ReflectionParameter $parameter): string => $parameter->getName(),
                (new \ReflectionMethod($class, 'reject'))->getParameters()
            );

            self::assertSame(['offerId', 'actingTeam'], $names);
        }
    }
}
