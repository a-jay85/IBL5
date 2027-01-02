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

class TradeDeclineController implements ControllerInterface
{
    private TeamIdentityRepositoryInterface $commonRepository;
    private \Trading\Contracts\TradeOfferRepositoryInterface $offerRepository;

    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('discord').
     */
    private \Psr\Log\LoggerInterface $logger;

    private ServiceKeyGuard $serviceKeys;

    private \Trading\Contracts\TradeAutoRejectServiceInterface $autoReject;

    public function __construct(
        TeamIdentityRepositoryInterface $commonRepository,
        \Trading\Contracts\TradeOfferRepositoryInterface $offerRepository,
        ApiKeyRepository $apiKeys,
        \Trading\Contracts\TradeAutoRejectServiceInterface $autoReject,
        ?\Psr\Log\LoggerInterface $logger = null
    ) {
        $this->commonRepository = $commonRepository;
        $this->offerRepository = $offerRepository;
        $this->serviceKeys = new ServiceKeyGuard($apiKeys);
        $this->autoReject = $autoReject;
        $this->logger = $logger ?? \Logging\LoggerFactory::getChannel('discord');
    }

    /**
     * @see ControllerInterface::handle()
     */
    public function handle(array $params, array $query, JsonResponder $responder, ?array $body = null): void
    {
        // Runs before any param or body field is read, so a rejected request reads and writes nothing.
        // discord_user_id is body data and Discord ids are public, so the caller must also be the bot's key.
        if (!$this->serviceKeys->callerIsServiceKey()) {
            $responder->error(403, 'forbidden', 'Only the IBLbot service key can decline trades.');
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

        // The approval team is the team that needs to accept/decline
        $approvalTeam = $tradeRows[0]['approval'] ?? '';

        // Determine the offering team from trade rows
        $offeringTeam = '';
        foreach ($tradeRows as $row) {
            $from = $row['trade_from'] ?? '';
            if ($from !== '' && $from !== $approvalTeam) {
                $offeringTeam = $from;
                break;
            }
        }
        // For self-trades (or an approval='test' row), fall back to first row's 'trade_from'
        if ($offeringTeam === '') {
            $offeringTeam = $tradeRows[0]['trade_from'] ?? '';
        }

        // A stored 'test' approval skips the GM check and the decline notification only when
        // the server sets E2E_TESTING=1 (no real GM to notify)
        $discord = null;
        $gmDiscordId = '';
        if (!TestApproval::isHonored($approvalTeam)) {
            // Verify the Discord user is the GM of the approval team
            $discord = new Discord($this->commonRepository);
            $gmDiscordId = $discord->getDiscordIDFromTeamname($approvalTeam);

            if ($gmDiscordId === '' || $gmDiscordId !== $discordUserId) {
                $responder->error(403, 'forbidden', 'You are not authorized to decline this trade.');
                return;
            }
        }

        // No GM may decline a dead offer. The note replaces the decline message.
        $reasons = $this->autoReject->rejectIfDead($offerId);
        if ($reasons !== null) {
            $responder->error(409, 'trade_auto_rejected', 'This trade offer was called off. ' . \Trading\TradeDiscordText::fit($reasons, ' '));
            return;
        }

        // Another request may have accepted the offer since the read above.
        if (!$repository->deleteTradeOffer($offerId)) {
            $responder->error(404, 'not_found', 'Trade offer not found or already processed.');
            return;
        }

        // Send decline notification to the offering team's GM
        if ($discord !== null && $offeringTeam !== '') {
            try {
                $offeringGmDiscordId = $discord->getDiscordIDFromTeamname($offeringTeam);
                $declineMessage = \Trading\TradingService::buildDeclineMessage($gmDiscordId, $approvalTeam);
                Discord::sendDM($offeringGmDiscordId, $declineMessage);
            } catch (\Exception $e) {
                // Log but don't fail the decline
                $this->logger->error('Discord decline notification failed', ['error' => $e->getMessage()]);
            }
        }

        // Look up offering team's GM Discord ID from `ibl_team_info`
        $offeringTeamDiscordId = '';
        if ($offeringTeam !== '') {
            $offeringTeamDiscordId = (string) ($this->commonRepository->getTeamDiscordID($offeringTeam) ?? '');
        }

        $responder->success([
            'declined' => true,
            'offering_team' => $offeringTeam,
            'offering_gm_discord_id' => $offeringTeamDiscordId,
        ]);
    }
}
