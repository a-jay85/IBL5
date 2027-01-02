<?php

declare(strict_types=1);

namespace Trading\Contracts;

/**
 * TradeOfferRepositoryInterface - Contract for trade offer CRUD operations
 *
 * Handles creation, retrieval, and deletion of trade offers and their items.
 * Extracted from TradingRepositoryInterface to follow single-responsibility principle.
 *
 * @phpstan-import-type TradeCashRow from TradeCashRepositoryInterface
 *
 * @phpstan-type TradeInfoRow array{tradeofferid: int, itemid: int, itemtype: string, trade_from: string, trade_to: string, approval: string, season_ending_year?: int|null, created_at: string, updated_at: string}
 * @phpstan-import-type DeadOffer from DeadTradeOfferFinderInterface
 */
interface TradeOfferRepositoryInterface
{
    /**
     * Generate the next trade offer ID using AUTO_INCREMENT
     *
     * Inserts a row into `ibl_trade_offers` and returns the generated ID.
     * This is atomic and race-condition-free.
     *
     * @return int New trade offer ID
     * @throws \RuntimeException If ID generation fails
     */
    public function generateNextTradeOfferId(): int;

    /**
     * Insert a trade item (player, pick, or cash consideration)
     *
     * @param int $tradeOfferId Trade offer ID
     * @param int $itemId Item ID (player pid, pick pickid, or composite for cash)
     * @param \Trading\TradeItemType $itemType Item type enum
     * @param string $fromTeam Offering team name
     * @param string $toTeam Receiving team name
     * @param string $approvalTeam Team that must approve (typically listening team)
     * @return int Number of rows affected
     */
    public function insertTradeItem(int $tradeOfferId, int $itemId, \Trading\TradeItemType $itemType, string $fromTeam, string $toTeam, string $approvalTeam): int;

    /**
     * Get trade items by offer ID
     *
     * @param int $offerId Trade offer ID
     * @return list<TradeInfoRow> Trade items with itemid, itemtype, from, to fields
     */
    public function getTradesByOfferId(int $offerId): array;

    /**
     * Get trade items by offer ID with exclusive row-level lock
     *
     * Like getTradesByOfferId(), but returns only rows whose approval is not
     * 'completed', and acquires an exclusive row lock (FOR UPDATE) within the
     * current transaction. Used by TradeProcessor to prevent double-processing:
     * an empty result means no pending rows remain (the offer was already
     * processed, declined, or withdrawn, or never existed), and the caller
     * must roll back.
     *
     * Must be called within an active transaction (BEGIN ... COMMIT/ROLLBACK).
     *
     * @param int $offerId Trade offer ID
     * @return list<TradeInfoRow> Trade items with itemid, itemtype, from, to fields
     */
    public function getTradesByOfferIdForUpdate(int $offerId): array;

    /**
     * Get all pending trade offers ordered by offer ID
     *
     * Returns pending (non-completed) rows from `ibl_trade_info` for the trade
     * review page. Excludes rows with approval='completed' which are preserved
     * only for TRN export.
     *
     * @return list<TradeInfoRow> Trade info rows ordered by tradeofferid ASC
     */
    public function getAllTradeOffers(): array;

    /**
     * Mark trade info rows as completed for a given offer ID.
     *
     * Sets the approval column to 'completed' so the rows are preserved
     * for TRN export while no longer appearing as pending trades. Also stamps
     * season_ending_year with the current league season, which the TRN export
     * filters on.
     *
     * @param int $offerId Trade offer ID
     * @return int Number of rows affected
     */
    public function markTradeInfoCompleted(int $offerId): int;

    /**
     * Delete trade info by offer ID
     *
     * @param int $offerId Trade offer ID
     * @return int Number of rows affected
     */
    public function deleteTradeInfoByOfferId(int $offerId): int;

    /**
     * Delete a trade offer parent row by ID
     *
     * Removes the parent record from `ibl_trade_offers`.
     * Called by deleteTradeOffer() after child rows are removed.
     *
     * @param int $offerId Trade offer ID
     * @return int Number of rows affected
     */
    public function deleteTradeOfferById(int $offerId): int;

    /**
     * Delete a pending trade offer (info rows + cash rows + parent row)
     *
     * Locks the offer's pending rows and deletes in the same transaction. When no
     * pending row remains (another request accepted or rejected the offer first),
     * deletes nothing, so an accepted trade keeps its rows for the TRN export.
     *
     * @param int $offerId Trade offer ID
     * @return bool True when the offer was deleted, false when it was already processed
     */
    public function deleteTradeOffer(int $offerId): bool;

    /**
     * Remove a dead offer and store one note per team, all in one locked transaction.
     *
     * @param int $offerId Trade offer ID
     * @param \Closure(list<TradeInfoRow>, list<TradeCashRow>): (DeadOffer|null) $findDead Gets the locked
     *        pending rows and the offer's cash rows, read before anything is deleted. Returns null when the offer is live.
     * @return bool true only for the one caller that removed the offer
     */
    public function autoRejectOffer(int $offerId, \Closure $findDead): bool;
}
