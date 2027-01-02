<?php

declare(strict_types=1);

namespace Trading\Contracts;

/**
 * Rejects dead trade offers and manages the Dismiss-only notes they leave.
 *
 * @phpstan-import-type TradeInfoRow from \Trading\Contracts\TradeOfferRepositoryInterface
 * @phpstan-import-type TradeNote from \Trading\Contracts\TradeNoteRepositoryInterface
 */
interface TradeAutoRejectServiceInterface
{
    /**
     * @return list<string>|null The reasons when this call removed the offer, else null
     */
    public function rejectIfDead(int $offerId): ?array;

    /**
     * Call off an offer whose accept just failed and rolled back. Checks the cause again with the
     * offer locked, and also counts missing cash and an unknown item type as causes.
     *
     * @return list<string>|null The reasons when this call removed the offer. Null when another
     *         request removed it first, or when nothing in the offer is wrong.
     */
    public function rejectAfterFailedAccept(int $offerId): ?array;

    /**
     * Reject every dead pending offer. One failed offer does not stop the rest.
     *
     * @return array{pending: int, rejected: int, failed: int}
     */
    public function sweep(): array;

    /**
     * Read-only: the live check merged with the stored notes of one team.
     *
     * @param list<TradeInfoRow> $rows
     * @return array{deadOfferIds: list<int>, notes: array<int, TradeNote>}
     */
    public function reviewNotes(array $rows, string $teamName): array;

    public function hasNote(int $offerId, string $teamName): bool;

    /**
     * Remove the acting team's note, rejecting the offer first when it is still pending and dead.
     */
    public function dismiss(int $offerId, string $actingTeam): bool;
}
