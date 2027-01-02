<?php

declare(strict_types=1);

namespace Trading\Contracts;

/**
 * TradeAssetRepositoryInterface - Contract for player and draft pick asset operations
 *
 * Handles lookups and updates for players and draft picks involved in trades.
 * Extracted from TradingRepositoryInterface to follow single-responsibility principle.
 *
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 *
 * @phpstan-type TradeValidationRow array{ordinal: ?int, cy: ?int, retired: int}
 * @phpstan-type DraftPickRow array{pickid: int, ownerofpick: string, owner_teamid: int, teampick: string, year: string, round: string, notes: ?string, created_at: string, updated_at: string}
 */
interface TradeAssetRepositoryInterface
{
    /**
     * Get player by player ID
     *
     * @param int $playerId Player ID
     * @return PlayerRow|null Full player data, or null if not found
     */
    public function getPlayerById(int $playerId): ?array;

    /**
     * Get multiple players by their IDs in a single query
     *
     * @param list<int> $playerIds Player IDs to look up
     * @return array<int, PlayerRow> Player rows keyed by pid
     */
    public function getPlayersByIds(array $playerIds): array;

    /**
     * Get draft pick by pick ID
     *
     * @param int $pickId Pick ID
     * @return DraftPickRow|null Pick data with year, teampick, round, notes fields, or null if not found
     */
    public function getDraftPickById(int $pickId): ?array;

    /**
     * Get multiple draft picks by their IDs in a single query
     *
     * @param list<int> $pickIds Pick IDs to look up
     * @return array<int, DraftPickRow> Pick rows keyed by pickid
     */
    public function getDraftPicksByIds(array $pickIds): array;

    /**
     * Update player's team after trade
     *
     * Moves the player only while the sending team owns him, he is not on waivers
     * (ordinal NULL, or at or below JsbConstants::WAIVERS_ORDINAL), he is not retired and
     * TradePlayerContract::amount() is not zero. A waiver drop or a retirement keeps
     * teamid, so the team check alone still matches those players.
     *
     * @param int $playerId Player ID
     * @param int $newTeamId New team ID
     * @param int $fromTeamId Team that must own the asset now; no row changes when it does not
     * @param bool $contractYearsAdvanced True when the trade counts in next season
     * @return int Number of rows affected (0 when the sender can no longer send the player)
     */
    public function updatePlayerTeam(int $playerId, int $newTeamId, int $fromTeamId, bool $contractYearsAdvanced): int;

    /**
     * Update draft pick owner
     *
     * @param int $pickId Pick ID
     * @param string $newOwner New owner team name
     * @param int $newOwnerId New owner team ID
     * @param int $fromTeamId Team that must own the asset now; no row changes when it does not
     * @return int Number of rows affected (0 when the sender no longer owns the asset)
     */
    public function updateDraftPickOwnerById(int $pickId, string $newOwner, int $newOwnerId, int $fromTeamId): int;

    /**
     * Check if a player ID exists in the database
     *
     * @param int $playerId Player ID to check
     * @return bool True if player exists, false otherwise
     */
    public function playerIdExists(int $playerId): bool;

    /**
     * Get player data for trade validation
     *
     * @param int $playerId Player ID
     * @return TradeValidationRow|null Player data with 'ordinal', 'cy' and 'retired' fields, or null if not found
     */
    public function getPlayerForTradeValidation(int $playerId): ?array;
}
