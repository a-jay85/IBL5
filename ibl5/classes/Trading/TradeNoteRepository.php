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
 *
 * @phpstan-import-type TradeItemLine from \Trading\Contracts\TradeOfferGrouperInterface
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
    public function insertNote(int $offerId, int $teamId, string $note, array $items): int
    {
        return $this->execute(
            "INSERT INTO `ibl_trade_notes` (`tradeofferid`, `teamid`, `note`, `items`) VALUES (?, ?, ?, ?)",
            "iiss",
            $offerId,
            $teamId,
            $note,
            json_encode($items, JSON_THROW_ON_ERROR | JSON_INVALID_UTF8_SUBSTITUTE | JSON_UNESCAPED_UNICODE)
        );
    }

    /**
     * @see TradeNoteRepositoryInterface::getNotesForTeam()
     */
    public function getNotesForTeam(int $teamId): array
    {
        /** @var list<array{tradeofferid: int, note: string, items: string|null}> $rows */
        $rows = $this->fetchAll(
            "SELECT tradeofferid, note, items FROM `ibl_trade_notes` WHERE teamid = ? ORDER BY id DESC",
            "i",
            $teamId
        );

        $notes = [];
        foreach ($rows as $row) {
            $notes[$row['tradeofferid']] = ['note' => $row['note'], 'items' => self::decodeItems($row['items'])];
        }

        return $notes;
    }

    /**
     * @return list<TradeItemLine>|null
     */
    private static function decodeItems(?string $json): ?array
    {
        try {
            $decoded = $json === null ? null : json_decode($json, true, 512, JSON_THROW_ON_ERROR);
        } catch (\JsonException) {
            return null;
        }
        if (!is_array($decoded)) {
            return null;
        }

        $items = [];
        foreach ($decoded as $item) {
            if (!is_array($item)) {
                continue;
            }
            $text = static fn (string $key): string => is_string($item[$key] ?? null) ? $item[$key] : '';
            $items[] = [
                'type' => $text('type'),
                'description' => $text('description'),
                'notes' => is_string($item['notes'] ?? null) ? $item['notes'] : null,
                'from' => $text('from'),
                'to' => $text('to'),
            ];
        }

        return $items;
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
