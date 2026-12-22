<?php

declare(strict_types=1);

namespace JsbParser\Contracts;

use PlrParser\Contracts\PlrExportRepositoryInterface;

/**
 * Interface for database queries needed for JSB file export.
 *
 * Inherits the .plr read (getAllPlayerChangeableFields) from PlrExportRepositoryInterface
 * and adds the .trn read (getCompletedTradeItems).
 */
interface JsbExportRepositoryInterface extends PlrExportRepositoryInterface
{
    /**
     * Get completed trade transactions for TRN export, filtered by league season.
     *
     * @param int $seasonEndingYear League season ending year (e.g., 2009) — only trades
     *                              accepted in that season are included
     * @return list<array{
     *     tradeofferid: int,
     *     itemid: int,
     *     itemtype: string,
     *     trade_from: string,
     *     trade_to: string,
     *     created_at: string,
     *     pick_year: int|null,
     *     pick_round: int|null,
     *     pick_teamid: int|null
     * }> The pick_* fields come from `ibl_draft_picks` for a draft pick item (a pick the offseason rollover moved falls back to `ibl_draft_picks_history` by pickid) and are null otherwise
     */
    public function getCompletedTradeItems(int $seasonEndingYear): array;
}
