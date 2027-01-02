<?php

declare(strict_types=1);

namespace Trading\Contracts;

/**
 * TradeProcessorInterface - Trade acceptance and processing
 *
 * Handles the execution of accepted trades including player transfers,
 * draft pick transfers, cash transactions, news stories, and notifications.
 * 
 * @package Trading\Contracts
 */
interface TradeProcessorInterface
{
    /**
     * Error returned by processTrade() (and TradeExecutionService::validateAndExecute())
     * when no pending ibl_trade_info rows exist for the offer: the offer is unknown,
     * already completed, declined, or withdrawn.
     */
    public const NO_TRADE_DATA_ERROR = 'No trade data found for this offer ID';

    /**
     * Error returned by processTrade() when a draft pick in the offer cannot change
     * owner, most often because the offseason rollover already drafted and archived
     * it. Nothing in the trade moves. The caller then auto-rejects the offer. A GM
     * sees this message only when the dead-offer check finds nothing wrong, and
     * then the offer is still pending.
     */
    public const DRAFT_PICK_UNAVAILABLE_ERROR = 'A draft pick in this trade could not be moved, so nothing in this offer moved between the teams. The offer is still open. Please try again.';

    /**
     * Error returned by processTrade() when a player or draft pick in the offer no
     * longer belongs to the team sending it (another accepted offer took it), the
     * player was waived, retired or ran out of contract after the offer was made,
     * or the sending team name is unknown. Nothing in the trade moves. The caller
     * then auto-rejects the offer. A GM sees this message only when the dead-offer
     * check finds nothing wrong, and then the offer is still pending.
     */
    public const ASSET_NOT_OWNED_ERROR = 'A player or draft pick in this trade could not be moved, so nothing in this offer moved between the teams. The offer is still open. Please try again.';

    /**
     * Error returned by processTrade() when the ibl_trade_cash row of a cash leg
     * is missing. Nothing in the trade moves, and the caller then auto-rejects the
     * offer. A GM sees this message only when the recheck finds nothing wrong, and then
     * the offer is still pending. A ledger insert that writes no row throws instead.
     */
    public const CASH_NOT_RECORDED_ERROR = 'The cash in this trade could not be recorded, so nothing in this offer moved between the teams. The offer is still open. Please try again.';

    /**
     * Error returned by processTrade() when a leg fails and gives no reason of its
     * own, such as an item type the site does not know. Nothing in the trade moves. The
     * caller then auto-rejects the offer, as for CASH_NOT_RECORDED_ERROR.
     */
    public const ITEM_NOT_PROCESSED_ERROR = 'An item in this trade could not be moved, so nothing in this offer moved between the teams. The offer is still open. Please try again.';

    /**
     * Process a complete trade acceptance
     *
     * Executes all trade items (players, picks, cash), creates a news story,
     * sends notifications, and cleans up trade data.
     *
     * @param int $offerId Trade offer ID to process
     * @return array{success: bool, error?: string, storytext?: string, storytitle?: string}
     *         Result:
     *         - 'success': bool - Whether trade was processed successfully
     *         - 'error': string - Error message if no trade data found or any item cannot be processed
     *         - 'storytext': string - Full trade description text on success
     *         - 'storytitle': string - News story title on success
     *
     * IMPORTANT BEHAVIORS:
     *  - Fetches all trade items from `ibl_trade_info` table
     *  - Processes each item: player transfers, pick transfers, cash transactions
     *  - For players: Updates teamid in ibl_plr
     *  - For players and picks: moves the asset only while the sending team still owns
     *    it. A pick row that no longer exists returns DRAFT_PICK_UNAVAILABLE_ERROR; a
     *    player or pick the sender no longer owns, a player who is on waivers, retired
     *    or out of contract, or an unknown sender name returns ASSET_NOT_OWNED_ERROR.
     *    Either way every item rolls back.
     *  - For cash: Creates cash transaction records via CashTransactionHandler
     *  - A cash leg with no ibl_trade_cash row returns CASH_NOT_RECORDED_ERROR, and any
     *    other failed leg with no reason returns ITEM_NOT_PROCESSED_ERROR. Every item
     *    rolls back. A cash ledger insert that writes no row rolls back and throws.
     *  - Creates news story with category ID 2, topic ID 31
     *  - Sends email to ibldepthcharts@gmail.com (production only)
     *  - Posts to Discord #trades and #general-chat channels
     *  - Marks the offer's `ibl_trade_info` rows 'completed' (the .trn export reads them)
     *    and deletes its `ibl_trade_cash` rows
     */
    public function processTrade(int $offerId): array;
}
