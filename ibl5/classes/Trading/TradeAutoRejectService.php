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
 * @phpstan-import-type TradeItemLine from \Trading\Contracts\TradeOfferGrouperInterface
 * @phpstan-import-type DeadOffer from DeadTradeOfferFinderInterface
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

        $assetRepository = new TradeAssetRepository($db);
        $cashRepository = new TradeCashRepository($db);

        return new self(
            new TradeOfferRepository($db),
            new DeadTradeOfferFinder(
                $assetRepository,
                $teamIdentityRepository,
                $cashRepository,
                new TradeOfferGrouper($assetRepository, $cashRepository),
                static fn (): int => \Season\SharedSeason::get($db)->endingYear,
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
        return $this->reject($offerId, $this->finder->findDead(...));
    }

    /**
     * @see TradeAutoRejectServiceInterface::rejectAfterFailedAccept()
     */
    public function rejectAfterFailedAccept(int $offerId): ?array
    {
        return $this->reject($offerId, $this->finder->findUnprocessable(...));
    }

    /**
     * @param \Closure(list<TradeInfoRow>): array<int, DeadOffer> $find
     * @return list<string>|null
     */
    private function reject(int $offerId, \Closure $find): ?array
    {
        $rows = [];
        $cash = [];
        $dead = null;
        $removed = $this->offerRepository->autoRejectOffer(
            $offerId,
            function (array $lockedRows, array $lockedCash) use ($offerId, $find, &$rows, &$cash, &$dead): ?array {
                $rows = $lockedRows;
                $cash = $lockedCash;
                $dead = $find($lockedRows)[$offerId] ?? null;

                return $dead;
            }
        );

        if (!$removed || $dead === null) {
            return null;
        }

        // The full rows and cash amounts let an admin re-enter the offer by hand.
        $this->auditLogger->info('trade_offer_auto_rejected', [
            'offer_id' => $offerId,
            'reasons' => $dead['reasons'],
            'rows' => $rows,
            'cash' => $cash,
        ]);
        $this->sendMessages($offerId, $dead['notes'], $dead['items']);

        return $dead['reasons'];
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
                $notes[$offerId] ??= ['note' => $offer['notes'][$teamId], 'items' => $offer['items']];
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
     * @param list<TradeItemLine> $items
     */
    private function sendMessages(int $offerId, array $notes, array $items): void
    {
        // A message has no card heading, so it names the offer here. The saved note leaves
        // the line out, because the card would show it twice.
        $heading = "Trade Offer #{$offerId}";
        $offerLines = ['The offer was:', ...array_column($items, 'description')];
        foreach ($notes as $teamId => $note) {
            $teamName = '';
            try {
                $teamName = $this->teamIdentityRepository->getTeamnameFromTeamID($teamId) ?? '';
                ($this->notify)($teamName, TradeDiscordText::fit([$heading, ...explode("\n", $note), ...$offerLines], "\n"));
            } catch (\Throwable $e) {
                $this->tradeLogger->error('Auto-reject message failed', ['team' => $teamName, 'exception' => $e]);
            }
        }
    }
}
