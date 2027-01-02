<?php

declare(strict_types=1);

namespace Trading\Contracts;

/**
 * Storage for the Dismiss-only notes left behind by auto-rejected trade offers.
 *
 * @phpstan-import-type TradeItemLine from TradeOfferGrouperInterface
 *
 * @phpstan-type TradeNote array{note: string, items: list<TradeItemLine>|null}
 */
interface TradeNoteRepositoryInterface
{
    /**
     * A second note for the same offer and team raises a duplicate-key error.
     *
     * @param list<TradeItemLine> $items What the offer held, as plain text
     * @return int Affected rows
     */
    public function insertNote(int $offerId, int $teamId, string $note, array $items): int;

    /**
     * @return array<int, TradeNote> Keyed by offer id, newest note first. `items` is null for a note that has text only.
     */
    public function getNotesForTeam(int $teamId): array;

    public function hasNote(int $offerId, int $teamId): bool;

    /**
     * @return int Affected rows
     */
    public function deleteNote(int $offerId, int $teamId): int;
}
