<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use Api\Controller\TradeDeclineController;
use Api\Repository\ApiKeyRepository;
use Api\Response\JsonResponder;
use PHPUnit\Framework\Attributes\Group;
use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Tests\DatabaseIntegration\DatabaseNameResolver;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\Contracts\TradeAutoRejectServiceInterface;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\TradeDecisionService;
use Trading\TradeItemType;
use Trading\TradeOfferRepository;

/**
 * A reject or API decline that overlaps an accept on a second connection.
 *
 * The accept connection marks the rows completed and holds its row locks. The server
 * then commits it after a delay, while the reject runs on `$this->db`. The reject's
 * first read therefore sees pending rows, and its delete has to wait for the accept.
 *
 * Both connections need committed rows, so tearDown() deletes the fixtures itself.
 */
#[Group('database')]
#[Group('mutation-unsafe')]
class TradeRejectDuringAcceptIntegrationTest extends DatabaseTestCase
{
    private const COMMIT_DELAY_SECONDS = 1;
    private const STARS_DISCORD_ID = 123456789;

    private int $offerId = 0;

    private ?\mysqli $acceptConnection = null;

    protected function setUp(): void
    {
        parent::setUp();

        $_SERVER['HTTP_X_API_KEY'] = 'test-bot-key';
        $this->offerId = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($this->offerId, 1, TradeItemType::Player->value, 'Metros', 'Stars', 'Stars');
        $this->insertTradeInfoRow($this->offerId, 2, TradeItemType::Player->value, 'Stars', 'Metros', 'Stars');
        $this->db->commit();
    }

    protected function tearDown(): void
    {
        unset($_SERVER['HTTP_X_API_KEY']);
        $this->acceptConnection?->close();
        $this->acceptConnection = null;

        if ($this->offerId !== 0) {
            $this->db->rollback();
            $this->db->query("DELETE FROM ibl_trade_info WHERE tradeofferid = {$this->offerId}");
            $this->db->query("DELETE FROM ibl_trade_offers WHERE id = {$this->offerId}");
        }

        parent::tearDown();
    }

    public function testRejectKeepsRowsCompletedByAnOverlappingAccept(): void
    {
        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::never())->method('info');
        $service = $this->decisionService($auditLogger);

        $accept = $this->startAccept();
        $startedAt = hrtime(true);
        $verdict = $service->reject($this->offerId, 'Metros');
        $this->assertWaitedForAccept($startedAt);
        $this->finishAccept($accept);

        self::assertSame(
            ['success' => false, 'redirect' => '/ibl5/modules.php?name=Trading&op=reviewtrade&result=already_processed'],
            $verdict
        );
        self::assertSame(['completed', 'completed'], $this->approvals());
        self::assertSame(1, $this->offerCount());
    }

    public function testApiDeclineKeepsRowsCompletedByAnOverlappingAccept(): void
    {
        $responder = self::createMock(JsonResponder::class);
        $responder->expects(self::never())->method('success');
        $responder->expects(self::once())
            ->method('error')
            ->with(404, 'not_found', 'Trade offer not found or already processed.');

        $accept = $this->startAccept();
        $startedAt = hrtime(true);
        $this->decline($responder);
        $this->assertWaitedForAccept($startedAt);
        $this->finishAccept($accept);

        self::assertSame(['completed', 'completed'], $this->approvals());
        self::assertSame(1, $this->offerCount());
    }

    public function testRejectDeletesAPendingOffer(): void
    {
        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::once())->method('info')
            ->with('trade_offer_rejected', ['offer_id' => $this->offerId]);

        $verdict = $this->decisionService($auditLogger)->reject($this->offerId, 'Metros');

        self::assertTrue($verdict['success']);
        self::assertSame([], $this->approvals());
        self::assertSame(0, $this->offerCount());
    }

    public function testApiDeclineDeletesAPendingOffer(): void
    {
        $responder = self::createMock(JsonResponder::class);
        $responder->expects(self::never())->method('error');
        $responder->expects(self::once())->method('success');

        $this->decline($responder);

        self::assertSame([], $this->approvals());
        self::assertSame(0, $this->offerCount());
    }

    /**
     * Mark the offer completed on a second connection and leave the commit to the server.
     */
    private function startAccept(): \mysqli
    {
        $conn = new \mysqli(
            (string) getenv('DB_HOST'),
            (string) getenv('DB_USER'),
            (string) getenv('DB_PASS'),
            DatabaseNameResolver::fromEnvironment((string) getenv('DB_NAME'))
        );
        $this->acceptConnection = $conn;

        $conn->begin_transaction();
        $marked = (new TradeOfferRepository($conn))->markTradeInfoCompleted($this->offerId);
        self::assertSame(2, $marked);
        $conn->query(
            'BEGIN NOT ATOMIC DO SLEEP(' . self::COMMIT_DELAY_SECONDS . '); COMMIT; END',
            MYSQLI_ASYNC
        );

        return $conn;
    }

    private function finishAccept(\mysqli $conn): void
    {
        self::assertNotFalse($conn->reap_async_query(), 'The accept connection failed to commit');
    }

    /** Without a wait, the accept committed too early and the test proved nothing. */
    private function assertWaitedForAccept(int|float $startedAt): void
    {
        self::assertGreaterThan(
            self::COMMIT_DELAY_SECONDS * 500_000_000,
            hrtime(true) - $startedAt,
            'The delete did not wait on the accept row locks'
        );
    }

    private function decisionService(LoggerInterface $auditLogger): TradeDecisionService
    {
        $executionService = self::createStub(TradeExecutionServiceInterface::class);
        $executionService->method('assertActingTeamIsParty')->willReturn(true);

        return new TradeDecisionService(
            new TradeOfferRepository($this->db),
            $executionService,
            self::createStub(TeamIdentityRepositoryInterface::class),
            $auditLogger,
            self::createStub(LoggerInterface::class),
            self::createStub(TradeAutoRejectServiceInterface::class),
        );
    }

    private function decline(JsonResponder $responder): void
    {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTeamDiscordID')->willReturn(self::STARS_DISCORD_ID);
        $keys = self::createStub(ApiKeyRepository::class);
        $keys->method('findByHash')->willReturn([
            'key_hash'         => hash('sha256', 'test-bot-key'),
            'key_prefix'       => 'test-bot',
            'owner_name'       => 'x',
            'permission_level' => 'public',
            'rate_limit_tier'  => 'unlimited',
        ]);

        $controller = new TradeDeclineController(
            $teams,
            new TradeOfferRepository($this->db),
            $keys,
            self::createStub(TradeAutoRejectServiceInterface::class),
            self::createStub(LoggerInterface::class)
        );
        $controller->handle(
            ['offerId' => (string) $this->offerId],
            [],
            $responder,
            ['discord_user_id' => (string) self::STARS_DISCORD_ID]
        );
    }

    /** @return list<string> */
    private function approvals(): array
    {
        return array_column(
            (new TradeOfferRepository($this->db))->getTradesByOfferId($this->offerId),
            'approval'
        );
    }

    private function offerCount(): int
    {
        $result = $this->db->query("SELECT id FROM ibl_trade_offers WHERE id = {$this->offerId}");
        self::assertInstanceOf(\mysqli_result::class, $result);

        return (int) $result->num_rows;
    }
}
