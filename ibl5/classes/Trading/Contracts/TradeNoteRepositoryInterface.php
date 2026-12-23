<?php

declare(strict_types=1);

namespace Trading\Contracts;

/**
 * Storage for the Dismiss-only notes left behind by auto-rejected trade offers.
 */
interface TradeNoteRepositoryInterface
{
    /**
     * A second note for the same offer and team raises a duplicate-key error.
     *
     * @return int Affected rows
     */
    public function insertNote(int $offerId, int $teamId, string $note): int;

    /**
     * @return array<int, string> Note text keyed by offer id, newest note first
     */
    public function getNotesForTeam(int $teamId): array;

    public function hasNote(int $offerId, int $teamId): bool;

    /**
     * @return int Affected rows
     */
    public function deleteNote(int $offerId, int $teamId): int;
}
