<?php

declare(strict_types=1);

namespace Trading;

use Database\BaseMysqliRepository;
use Trading\Contracts\TradeAssetRepositoryInterface;

/**
 * TradeAssetRepository - Player and draft pick asset database operations
 *
 * Handles lookups and updates for players and draft picks involved in trades.
 * Extracted from TradingRepository to follow single-responsibility principle.
 *
 * @see TradeAssetRepositoryInterface For method contracts
 * @see BaseMysqliRepository For base class documentation and error codes
 *
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 * @phpstan-import-type TradeValidationRow from \Trading\Contracts\TradeAssetRepositoryInterface
 * @phpstan-import-type DraftPickRow from \Trading\Contracts\TradeAssetRepositoryInterface
 */
class TradeAssetRepository extends BaseMysqliRepository implements TradeAssetRepositoryInterface
{
    /**
     * Constructor
     *
     * @param \mysqli $db Active mysqli connection
     * @throws \RuntimeException If connection is invalid (error code 1002)
     */
    public function __construct(\mysqli $db)
    {
        parent::__construct($db);
    }

    protected function rewriteTableNames(string $query): string
    {
        // Trades exist only in the IBL. An Olympics page or cookie must not send
        // these reads and writes to the Olympics tables.
        return $query;
    }

    /**
     * @see TradeAssetRepositoryInterface::getPlayerById()
     */
    public function getPlayerById(int $playerId): ?array
    {
        /** @var PlayerRow|null */
        return $this->fetchOne(
            "SELECT * FROM `ibl_plr` WHERE pid = ?",
            "i",
            $playerId
        );
    }

    /**
     * @see TradeAssetRepositoryInterface::getPlayersByIds()
     *
     * @return array<int, PlayerRow>
     */
    public function getPlayersByIds(array $playerIds): array
    {
        /** @var list<PlayerRow> $rows */
        $rows = $this->fetchAllInList(
            "SELECT * FROM `ibl_plr` WHERE pid IN ({IN})",
            'i',
            $playerIds
        );

        $result = [];
        foreach ($rows as $row) {
            $result[$row['pid']] = $row;
        }

        return $result;
    }

    /**
     * @see TradeAssetRepositoryInterface::getDraftPickById()
     */
    public function getDraftPickById(int $pickId): ?array
    {
        /** @var DraftPickRow|null */
        return $this->fetchOne(
            "SELECT * FROM `ibl_draft_picks` WHERE pickid = ?",
            "i",
            $pickId
        );
    }

    /**
     * @see TradeAssetRepositoryInterface::getDraftPicksByIds()
     *
     * @return array<int, DraftPickRow>
     */
    public function getDraftPicksByIds(array $pickIds): array
    {
        /** @var list<DraftPickRow> $rows */
        $rows = $this->fetchAllInList(
            "SELECT * FROM `ibl_draft_picks` WHERE pickid IN ({IN})",
            'i',
            $pickIds
        );

        $result = [];
        foreach ($rows as $row) {
            $result[$row['pickid']] = $row;
        }

        return $result;
    }

    /**
     * @see TradeAssetRepositoryInterface::updatePlayerTeam()
     */
    public function updatePlayerTeam(int $playerId, int $newTeamId, int $fromTeamId, bool $contractYearsAdvanced): int
    {
        // The ELT() is TradePlayerContract::amount() in SQL.
        return $this->execute(
            "UPDATE `ibl_plr` SET teamid = ?, dc_teamid = NULL WHERE pid = ? AND teamid = ? AND (ordinal IS NULL OR ordinal <= ?)
                AND retired = 0
                AND COALESCE(ELT(GREATEST(COALESCE(cy, 0) + ?, 1), salary_yr1, salary_yr2, salary_yr3, salary_yr4, salary_yr5, salary_yr6), 0) <> 0",
            "iiiii",
            $newTeamId,
            $playerId,
            $fromTeamId,
            \League\JsbConstants::WAIVERS_ORDINAL,
            $contractYearsAdvanced ? 1 : 0
        );
    }

    /**
     * @see TradeAssetRepositoryInterface::updateDraftPickOwnerById()
     */
    public function updateDraftPickOwnerById(int $pickId, string $newOwner, int $newOwnerId, int $fromTeamId): int
    {
        return $this->execute(
            "UPDATE `ibl_draft_picks` SET ownerofpick = ?, owner_teamid = ? WHERE pickid = ? AND owner_teamid = ?",
            "siii",
            $newOwner,
            $newOwnerId,
            $pickId,
            $fromTeamId
        );
    }

    /**
     * @see TradeAssetRepositoryInterface::playerIdExists()
     */
    public function playerIdExists(int $playerId): bool
    {
        $result = $this->fetchOne(
            "SELECT 1 FROM `ibl_plr` WHERE pid = ? LIMIT 1",
            "i",
            $playerId
        );
        return $result !== null;
    }

    /**
     * @see TradeAssetRepositoryInterface::getPlayerForTradeValidation()
     */
    public function getPlayerForTradeValidation(int $playerId): ?array
    {
        /** @var TradeValidationRow|null */
        return $this->fetchOne(
            "SELECT ordinal, cy, retired FROM `ibl_plr` WHERE pid = ?",
            "i",
            $playerId
        );
    }
}
