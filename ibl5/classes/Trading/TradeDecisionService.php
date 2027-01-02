<?php

declare(strict_types=1);

namespace Trading;

use EventLog\EventLogger;
use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\TradeAutoRejectServiceInterface;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;

/**
 * @phpstan-import-type TradeInfoRow from \Trading\Contracts\TradeOfferRepositoryInterface
 */
class TradeDecisionService implements Contracts\TradeDecisionServiceInterface
{
    public function __construct(
        private TradeOfferRepositoryInterface $offerRepository,
        private TradeExecutionServiceInterface $executionService,
        private TeamIdentityRepositoryInterface $teamIdentityRepo,
        private LoggerInterface $auditLogger,
        private LoggerInterface $tradeLogger,
        private TradeAutoRejectServiceInterface $autoReject,
    ) {}

    /**
     * @see Contracts\TradeDecisionServiceInterface::reject()
     */
    public function reject(int $offerId, string $actingTeam): array
    {
        // An accepted trade keeps its rows as 'completed' for the .trn export.
        $pendingRows = array_filter(
            $this->offerRepository->getTradesByOfferId($offerId),
            static fn (array $row): bool => ($row['approval'] ?? '') !== 'completed'
        );
        if ($pendingRows === []) {
            return $this->goneVerdict($offerId, $actingTeam);
        }

        // Authz/IDOR gate: only a GM whose team is a party to the offer may reject
        // it. $actingTeam comes from the authenticated session.
        if (!$this->executionService->assertActingTeamIsParty($offerId, $actingTeam)) {
            $this->tradeLogger->warning('Rejected non-party trade reject attempt', [
                'offer_id' => $offerId,
            ]);

            return ['success' => false, 'redirect' => '/ibl5/modules.php?name=Trading&op=reviewtrade&result=reject_error'];
        }

        // No GM may reject a dead offer. The note replaces the decline message.
        if ($this->autoReject->rejectIfDead($offerId) !== null) {
            return ['success' => false, 'redirect' => '/ibl5/modules.php?name=Trading&op=reviewtrade&result=auto_rejected'];
        }

        // Another team may have accepted since the read above.
        if (!$this->offerRepository->deleteTradeOffer($offerId)) {
            return $this->goneVerdict($offerId, $actingTeam);
        }

        $this->auditLogger->info('trade_offer_rejected', [
            'offer_id' => $offerId,
        ]);

        $receivingTeam = $this->otherParty($pendingRows, $actingTeam);
        if ($receivingTeam !== '') {
            try {
                $discord = new \Discord\Discord($this->teamIdentityRepo);
                $rejectingUserDiscordID = $discord->getDiscordIDFromTeamname($actingTeam);
                $receivingUserDiscordID = $discord->getDiscordIDFromTeamname($receivingTeam);
                $message = $this->isWithdrawal($pendingRows, $actingTeam)
                    ? TradingService::buildWithdrawalMessage($rejectingUserDiscordID, $actingTeam)
                    : TradingService::buildDeclineMessage($rejectingUserDiscordID, $actingTeam);
                \Discord\Discord::sendDM($receivingUserDiscordID, $message);
            } catch (\Exception $e) {
                // The rejection has already succeeded, so a failed notice is logged, not rethrown.
                $this->tradeLogger->error('Discord rejection notification failed', [
                    'offer_id' => $offerId,
                    'error' => $e->getMessage(),
                ]);
            }
        }

        EventLogger::setAction('trade_offer_rejected');

        return ['success' => true, 'redirect' => '/ibl5/modules.php?name=Trading&op=reviewtrade&result=trade_rejected'];
    }

    /**
     * The offer no longer has pending rows. A note means a sweep removed it.
     *
     * @return array{success: false, redirect: string}
     */
    private function goneVerdict(int $offerId, string $actingTeam): array
    {
        $result = $this->autoReject->hasNote($offerId, $actingTeam) ? 'auto_rejected' : 'already_processed';

        return ['success' => false, 'redirect' => '/ibl5/modules.php?name=Trading&op=reviewtrade&result=' . $result];
    }

    /**
     * The team on the other side of the offer, or '' when no pending row names $actingTeam.
     *
     * @param array<int, TradeInfoRow> $pendingRows
     */
    private function otherParty(array $pendingRows, string $actingTeam): string
    {
        foreach ($pendingRows as $row) {
            if ($row['trade_from'] === $actingTeam || $row['trade_to'] === $actingTeam) {
                return TradeOfferGrouper::oppositeTeam($row['trade_from'], $row['trade_to'], $actingTeam);
            }
        }

        return '';
    }

    /**
     * Whether $actingTeam is taking back its own offer. `approval` names the team that
     * must answer, so the other party is the one that proposed it. An offer that names
     * no real approver counts as a decline.
     *
     * @param array<int, TradeInfoRow> $pendingRows
     */
    private function isWithdrawal(array $pendingRows, string $actingTeam): bool
    {
        $approvers = array_diff(array_column($pendingRows, 'approval'), ['', TestApproval::VALUE]);

        return $approvers !== [] && !in_array($actingTeam, $approvers, true);
    }
}
