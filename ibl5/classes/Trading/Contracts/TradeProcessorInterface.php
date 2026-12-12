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
     * it. Nothing in the trade moves.
     */
    public const DRAFT_PICK_UNAVAILABLE_ERROR = 'A draft pick in this trade is no longer available, so the trade was not processed.';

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
     *         - 'error': string - Error message if no trade data found or a pick cannot move
     *         - 'storytext': string - Full trade description text on success
     *         - 'storytitle': string - News story title on success
     *
     * IMPORTANT BEHAVIORS:
     *  - Fetches all trade items from `ibl_trade_info` table
     *  - Processes each item: player transfers, pick transfers, cash transactions
     *  - For players: Updates teamid in ibl_plr
     *  - For picks: Updates ownerofpick in ibl_draft_picks. When a pick cannot move,
     *    rolls back every item and returns DRAFT_PICK_UNAVAILABLE_ERROR
     *  - For cash: Creates cash transaction records via CashTransactionHandler
     *  - Creates news story with category ID 2, topic ID 31
     *  - Sends email to ibldepthcharts@gmail.com (production only)
     *  - Posts to Discord #trades and #general-chat channels
     *  - Deletes trade data from `ibl_trade_info` and ibl_trade_cash
     */
    public function processTrade(int $offerId): array;
}
