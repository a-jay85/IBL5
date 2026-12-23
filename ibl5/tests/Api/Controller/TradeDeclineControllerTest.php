<?php

declare(strict_types=1);

namespace Tests\Api\Controller;

use Api\Controller\TradeDeclineController;
use Api\Repository\ApiKeyRepository;
use Api\Response\JsonResponder;
use Discord\Discord;
use Logging\LoggerFactory;
use Monolog\Handler\TestHandler;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Tests\WideUnit\WideUnitTestCase;
use Trading\Contracts\TradeAutoRejectServiceInterface;

class TradeDeclineControllerTest extends WideUnitTestCase
{
    private string|false $savedE2eTesting = false;

    protected function setUp(): void
    {
        parent::setUp();
        $this->savedE2eTesting = getenv('E2E_TESTING');
        $_SERVER['HTTP_X_API_KEY'] = 'test-bot-key';
    }

    protected function tearDown(): void
    {
        unset($_SERVER['HTTP_X_API_KEY'], $_GET['key']);
        if ($this->savedE2eTesting === false) {
            putenv('E2E_TESTING');
        } else {
            putenv('E2E_TESTING=' . $this->savedE2eTesting);
        }
        Discord::init('');
        LoggerFactory::reset();
        parent::tearDown();
    }

    private function apiKeys(string $tier = 'unlimited'): ApiKeyRepository
    {
        $keys = self::createStub(ApiKeyRepository::class);
        $keys->method('findByHash')->willReturn([
            'key_hash'         => hash('sha256', 'test-bot-key'),
            'key_prefix'       => 'test-bot',
            'owner_name'       => 'x',
            'permission_level' => 'public',
            'rate_limit_tier'  => $tier,
        ]);
        return $keys;
    }

    /** A stub that finds every offer live. */
    private function autoReject(): TradeAutoRejectServiceInterface
    {
        return self::createStub(TradeAutoRejectServiceInterface::class);
    }

    public function testReturns400WhenOfferIdMissing(): void
    {
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub  = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $controller = new TradeDeclineController($commonStub, $offerStub, $this->apiKeys(), $this->autoReject());
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(400, 'bad_request', self::stringContains('offerId'));

        $controller->handle([], [], $responder, ['discord_user_id' => '123']);
    }

    public function testReturns400WhenDiscordUserIdMissing(): void
    {
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub  = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $controller = new TradeDeclineController($commonStub, $offerStub, $this->apiKeys(), $this->autoReject());
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(400, 'bad_request', self::stringContains('discord_user_id'));

        $controller->handle(['offerId' => '42'], [], $responder, []);
    }

    public function testReturns404WhenTradeOfferNotFound(): void
    {
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub  = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerStub->method('getTradesByOfferId')->willReturn([]);
        $controller = new TradeDeclineController($commonStub, $offerStub, $this->apiKeys(), $this->autoReject());
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(404, 'not_found', self::stringContains('not found'));

        $controller->handle(
            ['offerId' => '999'],
            [],
            $responder,
            ['discord_user_id' => '123456789']
        );
    }

    public function testReturns404WhenTradeAlreadyCompleted(): void
    {
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerStub->method('getTradesByOfferId')->willReturn([
            ['approval' => 'completed', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $controller = new TradeDeclineController($commonStub, $offerStub, $this->apiKeys(), $this->autoReject());
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(404, 'not_found', self::stringContains('already processed'));

        $controller->handle(
            ['offerId' => '999'],
            [],
            $responder,
            ['discord_user_id' => '123456789']
        );
    }

    public function testReadsApprovalFromFirstPendingRowWhenACompletedRowComesFirst(): void
    {
        putenv('E2E_TESTING=1');
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerRepo = $this->createMock(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([
            ['approval' => 'completed', 'trade_from' => 'Stars', 'trade_to' => 'Metros'],
            ['approval' => 'test', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $offerRepo->expects($this->once())->method('deleteTradeOffer')->with(8)->willReturn(true);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->never())->method('error');
        $responder->expects($this->once())
            ->method('success')
            ->with(['declined' => true, 'offering_team' => 'Metros', 'offering_gm_discord_id' => '']);

        $controller = new TradeDeclineController($commonStub, $offerRepo, $this->apiKeys(), $this->autoReject());
        $controller->handle(['offerId' => '8'], [], $responder, ['discord_user_id' => '123456789']);
    }

    public function testReturns404AndSendsNoNoticeWhenTheOfferIsAcceptedBeforeTheDelete(): void
    {
        $commonRepo = $this->createMock(TeamIdentityRepositoryInterface::class);
        // Only the authorization lookup runs. The notice would look up the Metros GM.
        $commonRepo->expects($this->once())->method('getTeamDiscordID')->with('Stars')->willReturn(123456789);
        $offerRepo = $this->createMock(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([
            ['approval' => 'Stars', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $offerRepo->expects($this->once())->method('deleteTradeOffer')->with(8)->willReturn(false);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->never())->method('success');
        $responder->expects($this->once())
            ->method('error')
            ->with(404, 'not_found', 'Trade offer not found or already processed.');

        $controller = new TradeDeclineController($commonRepo, $offerRepo, $this->apiKeys(), $this->autoReject());
        $controller->handle(['offerId' => '8'], [], $responder, ['discord_user_id' => '123456789']);
    }

    public function testNotifiesTheOfferingGmAfterTheDelete(): void
    {
        $events = [];
        $commonRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $commonRepo->method('getTeamDiscordID')->willReturnCallback(
            static function (string $team) use (&$events): int {
                $events[] = 'lookup ' . $team;
                return $team === 'Stars' ? 123456789 : 987654321;
            }
        );
        $offerRepo = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([
            ['approval' => 'Stars', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $offerRepo->method('deleteTradeOffer')->willReturnCallback(
            static function (int $offerId) use (&$events): bool {
                $events[] = 'delete ' . $offerId;
                return true;
            }
        );
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->never())->method('error');
        $responder->expects($this->once())
            ->method('success')
            ->with(['declined' => true, 'offering_team' => 'Metros', 'offering_gm_discord_id' => '987654321']);

        $controller = new TradeDeclineController($commonRepo, $offerRepo, $this->apiKeys(), $this->autoReject());
        $controller->handle(['offerId' => '8'], [], $responder, ['discord_user_id' => '123456789']);

        // Stars: authorization. First Metros: the notice. Second Metros: the response body.
        self::assertSame(['lookup Stars', 'delete 8', 'lookup Metros', 'lookup Metros'], $events);
    }

    public function testDeclineSendsTheNoticeOnProduction(): void
    {
        // The offering GM has no Discord ID, so sendDM() logs a skip and returns before any network call.
        $handler = new TestHandler();
        LoggerFactory::forTesting($handler);
        Discord::init('iblhoops.net');
        $commonRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $commonRepo->method('getTeamDiscordID')->willReturnCallback(
            static fn (string $team): ?int => $team === 'Stars' ? 123456789 : null
        );
        $offerRepo = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([
            ['approval' => 'Stars', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $offerRepo->method('deleteTradeOffer')->willReturn(true);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('success')
            ->with(['declined' => true, 'offering_team' => 'Metros', 'offering_gm_discord_id' => '']);

        $controller = new TradeDeclineController($commonRepo, $offerRepo, $this->apiKeys(), $this->autoReject());
        $controller->handle(['offerId' => '8'], [], $responder, ['discord_user_id' => '123456789']);

        self::assertTrue($handler->hasWarningThatContains('sendDM skipped: recipient has no Discord ID'));
    }

    public function testReturns403WhenDiscordIdDoesNotMatchGm(): void
    {
        $this->suppressErrorLog();

        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub  = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerStub->method('getTradesByOfferId')->willReturn([
            [
                'tradeofferid' => 42,
                'itemid' => 100,
                'itemtype' => '1',
                'trade_from' => 'Lakers',
                'trade_to' => 'Celtics',
                'approval' => 'Celtics',
                'created_at' => '2024-01-01 00:00:00',
                'updated_at' => '2024-01-01 00:00:00',
            ],
        ]);
        $controller = new TradeDeclineController($commonStub, $offerStub, $this->apiKeys(), $this->autoReject());
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(403, 'forbidden', self::stringContains('not authorized'));

        $controller->handle(
            ['offerId' => '42'],
            [],
            $responder,
            ['discord_user_id' => '000000000']
        );
    }

    /**
     * @param array<string, string> $params
     * @param array<string, mixed>|null $body
     */
    private function rejectedDeclineHandle(string $tier, bool $withKey, array $params, ?array $body): void
    {
        if (!$withKey) {
            unset($_SERVER['HTTP_X_API_KEY']);
        }
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerRepo = $this->createMock(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->expects($this->never())->method('getTradesByOfferId');
        $offerRepo->expects($this->never())->method('deleteTradeOffer');
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('error')
            ->with(403, 'forbidden', 'Only the IBLbot service key can decline trades.');
        $responder->expects($this->never())->method('success');

        $controller = new TradeDeclineController($commonStub, $offerRepo, $this->apiKeys($tier), $this->autoReject());
        $controller->handle($params, [], $responder, $body);
    }

    public function testStandardTierKeyRejected403AndNoOfferRead(): void
    {
        $this->rejectedDeclineHandle('standard', true, ['offerId' => '8'], ['discord_user_id' => '123456789012345678']);
    }

    public function testMissingKeyRejected403AndNoOfferRead(): void
    {
        $this->rejectedDeclineHandle('unlimited', false, ['offerId' => '8'], ['discord_user_id' => '123456789012345678']);
    }

    public function testStandardTierKeyWithMissingOfferIdRejected403Not400(): void
    {
        $this->rejectedDeclineHandle('standard', true, [], null);
    }

    public function testElevatedTierKeyLocalhostTradeStillDeclines(): void
    {
        putenv('E2E_TESTING=1');
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerRepo = $this->createMock(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['approval' => 'test', 'trade_from' => 'Metros']]);
        $offerRepo->expects($this->once())->method('deleteTradeOffer')->with(8)->willReturn(true);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->never())->method('error');
        $responder->expects($this->once())->method('success');

        $controller = new TradeDeclineController($commonStub, $offerRepo, $this->apiKeys('unlimited'), $this->autoReject());
        $controller->handle(['offerId' => '8'], [], $responder, ['discord_user_id' => '123456789012345678']);
    }

    public function testTestApprovalDeclineRejectedWhenE2eTestingUnset(): void
    {
        putenv('E2E_TESTING');
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerRepo = $this->createMock(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['approval' => 'test', 'trade_from' => 'Metros']]);
        $offerRepo->expects($this->never())->method('deleteTradeOffer');
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('error')
            ->with(403, 'forbidden', self::anything());
        $responder->expects($this->never())->method('success');

        $controller = new TradeDeclineController($commonStub, $offerRepo, $this->apiKeys('unlimited'), $this->autoReject());
        $controller->handle(['offerId' => '8'], [], $responder, ['discord_user_id' => '123456789012345678']);
    }

    public function testDeadOfferAnswers409AndIsNotDeclined(): void
    {
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $commonStub->method('getTeamDiscordID')->willReturn(123456789);
        $offerRepo = $this->createMock(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([
            ['approval' => 'Stars', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $offerRepo->expects($this->never())->method('deleteTradeOffer');
        $autoReject = $this->createMock(TradeAutoRejectServiceInterface::class);
        $autoReject->expects($this->once())->method('rejectIfDead')->with(8)->willReturn(['First.', 'Second.']);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->never())->method('success');
        $responder->expects($this->once())
            ->method('error')
            ->with(409, 'trade_auto_rejected', 'This trade offer was called off. First. Second.');

        $controller = new TradeDeclineController($commonStub, $offerRepo, $this->apiKeys(), $autoReject);
        $controller->handle(['offerId' => '8'], [], $responder, ['discord_user_id' => '123456789']);
    }

    public function testNonGmNeverTriggersTheDeadOfferCheck(): void
    {
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $commonStub->method('getTeamDiscordID')->willReturn(123456789);
        $offerRepo = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([
            ['approval' => 'Stars', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $autoReject = $this->createMock(TradeAutoRejectServiceInterface::class);
        $autoReject->expects($this->never())->method('rejectIfDead');
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())->method('error')->with(403, 'forbidden', self::anything());

        $controller = new TradeDeclineController($commonStub, $offerRepo, $this->apiKeys(), $autoReject);
        $controller->handle(['offerId' => '8'], [], $responder, ['discord_user_id' => '000000000']);
    }
}
