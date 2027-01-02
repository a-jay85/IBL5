<?php

declare(strict_types=1);

namespace Tests\Api\Controller;

use Api\Controller\TradeAcceptController;
use Api\Repository\ApiKeyRepository;
use Api\Response\JsonResponder;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Tests\WideUnit\WideUnitTestCase;

class TradeAcceptControllerTest extends WideUnitTestCase
{
    private const GM_DISCORD_ID = '123456789012345678';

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

    public function testReturns400WhenOfferIdMissing(): void
    {
        $commonStub    = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub     = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $executionStub = self::createStub(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $controller    = new TradeAcceptController($commonStub, $offerStub, $executionStub, $this->apiKeys());
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(400, 'bad_request', self::stringContains('offerId'));

        $controller->handle([], [], $responder, ['discord_user_id' => '123']);
    }

    public function testReturns400WhenDiscordUserIdMissing(): void
    {
        $commonStub    = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub     = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $executionStub = self::createStub(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $controller    = new TradeAcceptController($commonStub, $offerStub, $executionStub, $this->apiKeys());
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(400, 'bad_request', self::stringContains('discord_user_id'));

        $controller->handle(['offerId' => '42'], [], $responder, []);
    }

    public function testReturns400WhenBodyIsNull(): void
    {
        $commonStub    = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub     = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $executionStub = self::createStub(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $controller    = new TradeAcceptController($commonStub, $offerStub, $executionStub, $this->apiKeys());
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(400, 'bad_request', self::stringContains('discord_user_id'));

        $controller->handle(['offerId' => '42'], [], $responder, null);
    }

    public function testReturns404WhenTradeOfferNotFound(): void
    {
        $commonStub    = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub     = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $executionStub = self::createStub(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $offerStub->method('getTradesByOfferId')->willReturn([]);
        $controller    = new TradeAcceptController($commonStub, $offerStub, $executionStub, $this->apiKeys());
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
        $executionStub = self::createStub(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $offerStub->method('getTradesByOfferId')->willReturn([
            ['approval' => 'completed', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $controller = new TradeAcceptController($commonStub, $offerStub, $executionStub, $this->apiKeys());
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
        $offerRepo = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([
            ['approval' => 'completed', 'trade_from' => 'Stars', 'trade_to' => 'Metros'],
            ['approval' => 'test', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $execution = $this->createMock(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $execution->expects($this->once())
            ->method('executeAuthorizedOffer')
            ->with(7)
            ->willReturn(['success' => true, 'storytext' => 'story']);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->never())->method('error');
        $responder->expects($this->once())
            ->method('success')
            ->with(['accepted' => true, 'story' => 'story']);

        $controller = new TradeAcceptController($commonStub, $offerRepo, $execution, $this->apiKeys());
        $controller->handle(['offerId' => '7'], [], $responder, ['discord_user_id' => '123456789']);
    }

    /**
     * Runs an accept whose pending rows exist at the first read and whose executeAuthorizedOffer() then fails.
     *
     * @param array{success: bool, error?: string, notice?: string} $processorResult
     */
    private function assertProcessorFailureMapsTo(array $processorResult, int $status, string $code, string $message): void
    {
        putenv('E2E_TESTING=1');
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerRepo = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([
            ['approval' => 'test', 'trade_from' => 'Metros', 'trade_to' => 'Stars'],
        ]);
        $execution = $this->createMock(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $execution->expects($this->once())
            ->method('executeAuthorizedOffer')
            ->with(7)
            ->willReturn($processorResult);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->never())->method('success');
        $responder->expects($this->once())
            ->method('error')
            ->with($status, $code, $message);

        $controller = new TradeAcceptController($commonStub, $offerRepo, $execution, $this->apiKeys());
        $controller->handle(['offerId' => '7'], [], $responder, ['discord_user_id' => '123456789']);
    }

    public function testReturns404WhenOfferIsProcessedDuringAccept(): void
    {
        $this->assertProcessorFailureMapsTo(
            ['success' => false, 'error' => \Trading\Contracts\TradeProcessorInterface::NO_TRADE_DATA_ERROR],
            404,
            'not_found',
            'Trade offer not found or already processed.'
        );
    }

    public function testDeadOfferAnswers409WithTheReason(): void
    {
        $this->assertProcessorFailureMapsTo(
            [
                'success' => false,
                'error' => \Trading\Contracts\TradeExecutionServiceInterface::OFFER_AUTO_REJECTED_ERROR,
                'notice' => 'Called off text. The Stars put Al Ash on waivers.',
            ],
            409,
            'trade_auto_rejected',
            'Called off text. The Stars put Al Ash on waivers.'
        );
    }

    public function testReturns500WhenProcessorFailsForAnotherReason(): void
    {
        $this->assertProcessorFailureMapsTo(
            ['success' => false, 'error' => 'A traded player changed teams.'],
            500,
            'processing_error',
            'A traded player changed teams.'
        );
    }

    public function testReturns500WithDefaultMessageWhenProcessorGivesNoError(): void
    {
        $this->assertProcessorFailureMapsTo(
            ['success' => false],
            500,
            'processing_error',
            'Failed to process trade.'
        );
    }

    /** @param array{success: bool, error?: string} $processorResult */
    #[\PHPUnit\Framework\Attributes\DataProvider('processorFailureStatusTable')]
    public function testProcessorFailureStatusTable(array $processorResult, int $status, string $code, string $message): void
    {
        $this->assertProcessorFailureMapsTo($processorResult, $status, $code, $message);
    }

    /** @return array<string, array{array{success: bool, error?: string}, int, string, string}> */
    public static function processorFailureStatusTable(): array
    {
        $notOwned = \Trading\Contracts\TradeProcessorInterface::ASSET_NOT_OWNED_ERROR;
        $pickGone = \Trading\Contracts\TradeProcessorInterface::DRAFT_PICK_UNAVAILABLE_ERROR;
        $cashNotRecorded = \Trading\Contracts\TradeProcessorInterface::CASH_NOT_RECORDED_ERROR;
        $itemNotProcessed = \Trading\Contracts\TradeProcessorInterface::ITEM_NOT_PROCESSED_ERROR;

        return [
            'offer already processed' => [
                ['success' => false, 'error' => \Trading\Contracts\TradeProcessorInterface::NO_TRADE_DATA_ERROR],
                404, 'not_found', 'Trade offer not found or already processed.',
            ],
            'player or pick changed owner' => [['success' => false, 'error' => $notOwned], 409, 'trade_try_again', $notOwned],
            'draft pick unavailable' => [['success' => false, 'error' => $pickGone], 409, 'trade_try_again', $pickGone],
            'cash not recorded' => [['success' => false, 'error' => $cashNotRecorded], 409, 'trade_try_again', $cashNotRecorded],
            'item not processed' => [['success' => false, 'error' => $itemNotProcessed], 409, 'trade_try_again', $itemNotProcessed],
            'near miss of a known message' => [['success' => false, 'error' => $notOwned . ' '], 500, 'processing_error', $notOwned . ' '],
            'unknown failure' => [['success' => false, 'error' => 'DB down'], 500, 'processing_error', 'DB down'],
            'no error text' => [['success' => false], 500, 'processing_error', 'Failed to process trade.'],
        ];
    }

    public function testReturns403WhenDiscordIdDoesNotMatchGm(): void
    {
        $this->suppressErrorLog();

        $commonStub    = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerStub     = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $executionStub = self::createStub(\Trading\Contracts\TradeExecutionServiceInterface::class);
        // Mock trade rows exist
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

        $controller = new TradeAcceptController($commonStub, $offerStub, $executionStub, $this->apiKeys());
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(403, 'forbidden', self::stringContains('not authorized'));

        $controller->handle(
            ['offerId' => '42'],
            [],
            $responder,
            ['discord_user_id' => '000000000'] // Wrong ID
        );
    }

    /**
     * @param array<string, string> $params
     * @param array<string, mixed>|null $body
     */
    private function rejectedAcceptHandle(string $tier, bool $withKey, array $params, ?array $body): void
    {
        if (!$withKey) {
            unset($_SERVER['HTTP_X_API_KEY']);
        }
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerRepo = $this->createMock(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $execution = $this->createMock(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $offerRepo->expects($this->never())->method('getTradesByOfferId');
        $execution->expects($this->never())->method('executeAuthorizedOffer');
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('error')
            ->with(403, 'forbidden', 'Only the IBLbot service key can accept trades.');
        $responder->expects($this->never())->method('success');

        $controller = new TradeAcceptController($commonStub, $offerRepo, $execution, $this->apiKeys($tier));
        $controller->handle($params, [], $responder, $body);
    }

    public function testStandardTierKeyRejected403AndNoProcessorCall(): void
    {
        $this->rejectedAcceptHandle('standard', true, ['offerId' => '7'], ['discord_user_id' => '123456789012345678']);
    }

    public function testMissingKeyRejected403AndNoProcessorCall(): void
    {
        $this->rejectedAcceptHandle('unlimited', false, ['offerId' => '7'], ['discord_user_id' => '123456789012345678']);
    }

    public function testStandardTierKeyWithMissingOfferIdRejected403Not400(): void
    {
        $this->rejectedAcceptHandle('standard', true, [], null);
    }

    public function testElevatedTierKeyLocalhostTradeStillAccepts(): void
    {
        putenv('E2E_TESTING=1');
        // An elevated key on a localhost 'test' trade must reach executeAuthorizedOffer(7) exactly once.
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerRepo = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $execution = $this->createMock(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['approval' => 'test', 'trade_from' => 'Metros']]);
        $execution->expects($this->once())
            ->method('executeAuthorizedOffer')
            ->with(7)
            ->willReturn(['success' => true, 'storytext' => 'story']);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->never())->method('error');
        $responder->expects($this->once())
            ->method('success')
            ->with(['accepted' => true, 'story' => 'story']);

        $controller = new TradeAcceptController($commonStub, $offerRepo, $execution, $this->apiKeys('unlimited'));
        $controller->handle(['offerId' => '7'], [], $responder, ['discord_user_id' => '123456789012345678']);
    }

    public function testTestApprovalTradeRejectedWhenE2eTestingUnset(): void
    {
        putenv('E2E_TESTING');
        // Without the env var a stored 'test' row is checked against the GM like any team.
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerRepo = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $execution = $this->createMock(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['approval' => 'test', 'trade_from' => 'Metros']]);
        $execution->expects($this->never())->method('executeAuthorizedOffer');
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('error')
            ->with(403, 'forbidden', self::anything());
        $responder->expects($this->never())->method('success');

        $controller = new TradeAcceptController($commonStub, $offerRepo, $execution, $this->apiKeys('unlimited'));
        $controller->handle(['offerId' => '7'], [], $responder, ['discord_user_id' => '123456789012345678']);
    }

    public function testTestApprovalTradeRejectedWhenE2eTestingEmpty(): void
    {
        putenv('E2E_TESTING=');
        // An empty env var means production.
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $offerRepo = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $execution = $this->createMock(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([['approval' => 'test', 'trade_from' => 'Metros']]);
        $execution->expects($this->never())->method('executeAuthorizedOffer');
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('error')
            ->with(403, 'forbidden', self::anything());
        $responder->expects($this->never())->method('success');

        $controller = new TradeAcceptController($commonStub, $offerRepo, $execution, $this->apiKeys('unlimited'));
        $controller->handle(['offerId' => '7'], [], $responder, ['discord_user_id' => '123456789012345678']);
    }

    public function testReturns409WithEveryReasonWhenTradeBreaksLimits(): void
    {
        $execution = self::createStub(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $execution->method('executeAuthorizedOffer')
            ->willReturn(['success' => false, 'errors' => ['Cap reason', 'Roster reason']]);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('error')
            ->with(409, 'trade_illegal', "Cap reason\nRoster reason");
        $responder->expects($this->never())->method('success');

        $this->handleAsGm($execution, $responder, self::GM_DISCORD_ID);
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('failedItemErrors')]
    public function testPassingFaultTellsTheGmToTryAgain(string $error): void
    {
        $execution = self::createStub(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $execution->method('executeAuthorizedOffer')->willReturn(['success' => false, 'error' => $error]);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('error')
            ->with(409, 'trade_try_again', self::logicalAnd(
                self::stringContains('offer is still open'),
                self::stringContains('Please try again.'),
                self::logicalNot(self::stringContains('reject', true)),
                self::logicalNot(self::stringContains('decline', true)),
            ));
        $responder->expects($this->never())->method('success');

        $this->handleAsGm($execution, $responder, self::GM_DISCORD_ID);
    }

    public function testCalledOffReplyNeedsNoNotice(): void
    {
        $this->assertProcessorFailureMapsTo(
            ['success' => false, 'error' => \Trading\Contracts\TradeExecutionServiceInterface::OFFER_AUTO_REJECTED_ERROR],
            409,
            'trade_auto_rejected',
            'This trade is no longer valid.'
        );
    }

    /** @return array<string, array{string}> */
    public static function failedItemErrors(): array
    {
        return [
            'cash not recorded' => [\Trading\Contracts\TradeProcessorInterface::CASH_NOT_RECORDED_ERROR],
            'asset not owned' => [\Trading\Contracts\TradeProcessorInterface::ASSET_NOT_OWNED_ERROR],
            'draft pick unavailable' => [\Trading\Contracts\TradeProcessorInterface::DRAFT_PICK_UNAVAILABLE_ERROR],
            'database fault' => [\Trading\Contracts\TradeExecutionServiceInterface::TRY_AGAIN_ERROR],
            'item not processed' => [\Trading\Contracts\TradeProcessorInterface::ITEM_NOT_PROCESSED_ERROR],
        ];
    }

    public function testReturns500WhenProcessingFailsWithoutLimitErrors(): void
    {
        $execution = self::createStub(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $execution->method('executeAuthorizedOffer')->willReturn(['success' => false, 'error' => 'DB down']);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('error')
            ->with(500, 'processing_error', 'DB down');
        $responder->expects($this->never())->method('success');

        $this->handleAsGm($execution, $responder, self::GM_DISCORD_ID);
    }

    public function testWrongDiscordUserNeverReachesExecution(): void
    {
        $this->suppressErrorLog();

        $execution = $this->createMock(\Trading\Contracts\TradeExecutionServiceInterface::class);
        $execution->expects($this->never())->method('executeAuthorizedOffer');
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())
            ->method('error')
            ->with(403, 'forbidden', self::stringContains('not authorized'));

        $this->handleAsGm($execution, $responder, '999999999999999999');
    }

    private function handleAsGm(
        \Trading\Contracts\TradeExecutionServiceInterface $execution,
        JsonResponder $responder,
        string $discordUserId,
    ): void {
        putenv('E2E_TESTING');
        $commonStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $commonStub->method('getTeamDiscordID')->willReturn((int) self::GM_DISCORD_ID);
        $offerRepo = self::createStub(\Trading\Contracts\TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturn([
            ['approval' => 'Celtics', 'trade_from' => 'Lakers', 'trade_to' => 'Celtics'],
        ]);

        $controller = new TradeAcceptController($commonStub, $offerRepo, $execution, $this->apiKeys());
        $controller->handle(['offerId' => '42'], [], $responder, ['discord_user_id' => $discordUserId]);
    }
}
