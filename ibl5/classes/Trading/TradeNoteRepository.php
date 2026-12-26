<?php

declare(strict_types=1);

namespace Trading;

use Database\BaseMysqliRepository;
use Trading\Contracts\TradeNoteRepositoryInterface;

/**
 * TradeNoteRepository - Database operations for auto-rejected trade notes
 *
 * @see TradeNoteRepositoryInterface For method contracts
 * @see BaseMysqliRepository For base class documentation and error codes
 */
class TradeNoteRepository extends BaseMysqliRepository implements TradeNoteRepositoryInterface
{
    /**
     * @param \mysqli $db Active mysqli connection
     * @throws \RuntimeException If connection is invalid (error code 1002)
     */
    public function __construct(\mysqli $db)
    {
        parent::__construct($db);
    }

    /**
     * @see TradeNoteRepositoryInterface::insertNote()
     */
    public function insertNote(int $offerId, int $teamId, string $note): int
    {
        return $this->execute(
            "INSERT INTO `ibl_trade_notes` (`tradeofferid`, `teamid`, `note`) VALUES (?, ?, ?)",
            "iis",
            $offerId,
            $teamId,
            $note
        );
    }

    /**
     * @see TradeNoteRepositoryInterface::getNotesForTeam()
     */
    public function getNotesForTeam(int $teamId): array
    {
        /** @var list<array{tradeofferid: int, note: string}> $rows */
        $rows = $this->fetchAll(
            "SELECT tradeofferid, note FROM `ibl_trade_notes` WHERE teamid = ? ORDER BY id DESC",
            "i",
            $teamId
        );

        $notes = [];
        foreach ($rows as $row) {
            $notes[$row['tradeofferid']] = $row['note'];
        }

        return $notes;
    }

    /**
     * @see TradeNoteRepositoryInterface::hasNote()
     */
    public function hasNote(int $offerId, int $teamId): bool
    {
        return $this->fetchOne(
            "SELECT id FROM `ibl_trade_notes` WHERE tradeofferid = ? AND teamid = ?",
            "ii",
            $offerId,
            $teamId
        ) !== null;
    }

    /**
     * @see TradeNoteRepositoryInterface::deleteNote()
     */
    public function deleteNote(int $offerId, int $teamId): int
    {
        return $this->execute(
            "DELETE FROM `ibl_trade_notes` WHERE tradeofferid = ? AND teamid = ?",
            "ii",
            $offerId,
            $teamId
        );
    }
}
