<?php

declare(strict_types=1);

namespace Trading;

use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\DeadTradeOfferFinderInterface;
use Trading\Contracts\TradeAutoRejectServiceInterface;
use Trading\Contracts\TradeNoteRepositoryInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;

/**
 * TradeAutoRejectService - Removes dead offers and tells every team why
 *
 * The offer removal and the notes commit together. The audit entry and the
 * Discord messages follow the commit, so a failed message never undoes a
 * rejection.
 *
 * @see TradeAutoRejectServiceInterface For method contracts
 *
 * @phpstan-import-type TradeInfoRow from \Trading\Contracts\TradeOfferRepositoryInterface
 * @phpstan-import-type TradeCashRow from \Trading\Contracts\TradeCashRepositoryInterface
 */
class TradeAutoRejectService implements TradeAutoRejectServiceInterface
{
    /**
     * @param \Closure(string, string): void $notify Sends (team name, message)
     */
    public function __construct(
        private readonly TradeOfferRepositoryInterface $offerRepository,
        private readonly DeadTradeOfferFinderInterface $finder,
        private readonly TradeNoteRepositoryInterface $noteRepository,
        private readonly TeamIdentityRepositoryInterface $teamIdentityRepository,
        private readonly \Closure $notify,
        private readonly LoggerInterface $auditLogger,
        private readonly LoggerInterface $tradeLogger,
    ) {
    }

    public static function fromDb(\mysqli $db, TeamIdentityRepositoryInterface $teamIdentityRepository): self
    {
        $tradeLogger = \Logging\LoggerFactory::getChannel('trade');
        $notify = static function (string $teamName, string $message) use ($teamIdentityRepository, $tradeLogger): void {
            $discord = new \Discord\Discord($teamIdentityRepository);
            $discordId = $discord->getDiscordIDFromTeamname($teamName);
            if ($discordId === '') {
                $tradeLogger->warning('Auto-reject message skipped: team has no Discord ID', ['team' => $teamName]);
                return;
            }
            \Discord\Discord::sendDM($discordId, $message);
        };

        return new self(
            new TradeOfferRepository($db),
            new DeadTradeOfferFinder(
                new TradeAssetRepository($db),
                $teamIdentityRepository,
                static fn (): bool => \Season\SharedSeason::get($db)->advancesContractYears(),
            ),
            new TradeNoteRepository($db),
            $teamIdentityRepository,
            $notify,
            \Logging\LoggerFactory::getChannel('audit'),
            $tradeLogger,
        );
    }

    /**
     * @see TradeAutoRejectServiceInterface::rejectIfDead()
     */
    public function rejectIfDead(int $offerId): ?array
    {
        $rows = [];
        $cash = [];
        $reasons = [];
        $notes = [];
        $removed = $this->offerRepository->autoRejectOffer(
            $offerId,
            function (array $lockedRows, array $lockedCash) use ($offerId, &$rows, &$cash, &$reasons, &$notes): ?array {
                $dead = $this->finder->findDead($lockedRows)[$offerId] ?? null;
                if ($dead === null) {
                    return null;
                }
                $rows = $lockedRows;
                $cash = $lockedCash;
                $reasons = $dead['reasons'];
                $notes = $dead['notes'];

                return $notes;
            }
        );

        if (!$removed) {
            return null;
        }

        // The full rows and cash amounts let an admin re-enter the offer by hand.
        $this->auditLogger->info('trade_offer_auto_rejected', [
            'offer_id' => $offerId,
            'reasons' => $reasons,
            'rows' => $rows,
            'cash' => $cash,
        ]);
        $this->sendMessages($notes);

        return $reasons;
    }

    /**
     * @see TradeAutoRejectServiceInterface::sweep()
     */
    public function sweep(): array
    {
        $rows = $this->offerRepository->getAllTradeOffers();
        $pending = count(array_unique(array_column($rows, 'tradeofferid')));
        $rejected = 0;
        $failed = 0;

        foreach (array_keys($this->finder->findDead($rows)) as $offerId) {
            try {
                if ($this->rejectIfDead($offerId) !== null) {
                    $rejected++;
                }
            } catch (\Throwable $e) {
                $failed++;
                $this->tradeLogger->error('Auto-reject failed', ['offer_id' => $offerId, 'exception' => $e]);
            }
        }

        return ['pending' => $pending, 'rejected' => $rejected, 'failed' => $failed];
    }

    /**
     * @see TradeAutoRejectServiceInterface::reviewNotes()
     */
    public function reviewNotes(array $rows, string $teamName): array
    {
        $dead = $this->finder->findDead($rows);
        $deadOfferIds = array_keys($dead);

        $teamId = $this->teamId($teamName);
        if ($teamId === null) {
            return ['deadOfferIds' => $deadOfferIds, 'notes' => []];
        }

        $notes = $this->noteRepository->getNotesForTeam($teamId);
        foreach ($dead as $offerId => $offer) {
            if (isset($offer['notes'][$teamId])) {
                $notes[$offerId] ??= $offer['notes'][$teamId];
            }
        }
        krsort($notes);

        return ['deadOfferIds' => $deadOfferIds, 'notes' => $notes];
    }

    /**
     * @see TradeAutoRejectServiceInterface::hasNote()
     */
    public function hasNote(int $offerId, string $teamName): bool
    {
        $teamId = $this->teamId($teamName);

        return $teamId !== null && $this->noteRepository->hasNote($offerId, $teamId);
    }

    /**
     * @see TradeAutoRejectServiceInterface::dismiss()
     */
    public function dismiss(int $offerId, string $actingTeam): bool
    {
        $teamId = $this->teamId($actingTeam);
        if ($teamId === null) {
            return false;
        }

        // A note drawn by the live check has no stored row yet. Only a party may trigger the rejection.
        foreach ($this->offerRepository->getTradesByOfferId($offerId) as $row) {
            if ($row['approval'] !== 'completed'
                && ($row['trade_from'] === $actingTeam || $row['trade_to'] === $actingTeam)
            ) {
                $this->rejectIfDead($offerId);
                break;
            }
        }

        return $this->noteRepository->deleteNote($offerId, $teamId) > 0;
    }

    private function teamId(string $teamName): ?int
    {
        return $teamName === '' ? null : $this->teamIdentityRepository->getTidFromTeamname($teamName);
    }

    /**
     * @param array<int, string> $notes Note text keyed by team id
     */
    private function sendMessages(array $notes): void
    {
        foreach ($notes as $teamId => $note) {
            $teamName = '';
            try {
                $teamName = $this->teamIdentityRepository->getTeamnameFromTeamID($teamId) ?? '';
                ($this->notify)($teamName, TradeDiscordText::fit(explode("\n", $note), "\n"));
            } catch (\Throwable $e) {
                $this->tradeLogger->error('Auto-reject message failed', ['team' => $teamName, 'exception' => $e]);
            }
        }
    }
}
