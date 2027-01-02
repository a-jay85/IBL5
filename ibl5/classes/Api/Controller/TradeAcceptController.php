<?php

declare(strict_types=1);

namespace Api\Controller;

use Api\Contracts\ControllerInterface;
use Api\Middleware\ServiceKeyGuard;
use Api\Repository\ApiKeyRepository;
use Api\Response\JsonResponder;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Discord\Discord;
use Trading\TestApproval;

class TradeAcceptController implements ControllerInterface
{
    /** The trade rolled back and nothing is wrong with the offer, so it is still pending. */
    private const TRY_AGAIN_ERRORS = [
        \Trading\Contracts\TradeExecutionServiceInterface::TRY_AGAIN_ERROR,
        \Trading\Contracts\TradeProcessorInterface::ASSET_NOT_OWNED_ERROR,
        \Trading\Contracts\TradeProcessorInterface::DRAFT_PICK_UNAVAILABLE_ERROR,
        \Trading\Contracts\TradeProcessorInterface::CASH_NOT_RECORDED_ERROR,
        \Trading\Contracts\TradeProcessorInterface::ITEM_NOT_PROCESSED_ERROR,
    ];

    private TeamIdentityRepositoryInterface $commonRepository;
    private \Trading\Contracts\TradeOfferRepositoryInterface $offerRepository;
    private \Trading\Contracts\TradeExecutionServiceInterface $executionService;

    private ServiceKeyGuard $serviceKeys;

    public function __construct(
        TeamIdentityRepositoryInterface $commonRepository,
        \Trading\Contracts\TradeOfferRepositoryInterface $offerRepository,
        \Trading\Contracts\TradeExecutionServiceInterface $executionService,
        ApiKeyRepository $apiKeys
    ) {
        $this->commonRepository = $commonRepository;
        $this->offerRepository = $offerRepository;
        $this->executionService = $executionService;
        $this->serviceKeys = new ServiceKeyGuard($apiKeys);
    }

    /**
     * @see ControllerInterface::handle()
     */
    public function handle(array $params, array $query, JsonResponder $responder, ?array $body = null): void
    {
        // Runs before any param or body field is read, so a rejected request reads and writes nothing.
        // discord_user_id is body data and Discord ids are public, so the caller must also be the bot's key.
        if (!$this->serviceKeys->callerIsServiceKey()) {
            $responder->error(403, 'forbidden', 'Only the IBLbot service key can accept trades.');
            return;
        }

        $offerId = isset($params['offerId']) ? (int) $params['offerId'] : 0;
        if ($offerId === 0) {
            $responder->error(400, 'bad_request', 'Missing or invalid offerId.');
            return;
        }

        $discordUserId = $body['discord_user_id'] ?? null;
        if (!is_string($discordUserId) || $discordUserId === '') {
            $responder->error(400, 'bad_request', 'Missing discord_user_id in request body.');
            return;
        }

        $repository = $this->offerRepository;
        // An accepted trade keeps its rows as 'completed' for the .trn export.
        $tradeRows = array_values(array_filter(
            $repository->getTradesByOfferId($offerId),
            static fn (array $row): bool => ($row['approval'] ?? '') !== 'completed'
        ));

        if ($tradeRows === []) {
            $responder->error(404, 'not_found', 'Trade offer not found or already processed.');
            return;
        }

        // The approval team is the team that needs to accept (stored in the trade rows)
        $approvalTeam = $tradeRows[0]['approval'] ?? '';

        // A stored 'test' approval skips the GM check only when the server sets E2E_TESTING=1
        $isHonoredTestTrade = TestApproval::isHonored($approvalTeam);

        if (!$isHonoredTestTrade) {
            // Verify the Discord user is the GM of the approval team
            $discord = new Discord($this->commonRepository);
            $gmDiscordId = $discord->getDiscordIDFromTeamname($approvalTeam);

            if ($gmDiscordId === '' || $gmDiscordId !== $discordUserId) {
                $responder->error(403, 'forbidden', 'You are not authorized to accept this trade.');
                return;
            }
        }

        // The checks above proved this Discord user may accept. The service re-checks cap
        // and roster limits, because a signing after the offer was sent can make it illegal.
        $result = $this->executionService->executeAuthorizedOffer($offerId);

        $refusals = $result['errors'] ?? [];
        if ($result['success'] !== true && $refusals !== []) {
            $responder->error(409, 'trade_illegal', implode("\n", $refusals));
            return;
        }

        if ($result['success'] !== true) {
            if (($result['error'] ?? null) === \Trading\Contracts\TradeExecutionServiceInterface::OFFER_AUTO_REJECTED_ERROR) {
                $responder->error(409, 'trade_auto_rejected', $result['notice'] ?? \Trading\TradeDiscordText::calledOff([]));
                return;
            }
            // Another accept or a reject committed after the pending-rows read above.
            if (($result['error'] ?? null) === \Trading\Contracts\TradeProcessorInterface::NO_TRADE_DATA_ERROR) {
                $responder->error(404, 'not_found', 'Trade offer not found or already processed.');
                return;
            }
            $error = $result['error'] ?? null;
            if (in_array($error, self::TRY_AGAIN_ERRORS, true)) {
                // The bot shows a 409 message to the GM and keeps the buttons.
                $responder->error(409, 'trade_try_again', $error);
                return;
            }
            $responder->error(500, 'processing_error', $result['error'] ?? 'Failed to process trade.');
            return;
        }

        $responder->success([
            'accepted' => true,
            'story' => $result['storytext'] ?? '',
        ]);
    }
}
