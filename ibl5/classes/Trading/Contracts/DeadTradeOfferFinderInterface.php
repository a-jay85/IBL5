<?php

declare(strict_types=1);

namespace Trading\Contracts;

/**
 * Decides whether a pending trade offer is dead and writes the note that says why.
 *
 * @phpstan-import-type TradeInfoRow from \Trading\Contracts\TradeOfferRepositoryInterface
 *
 * @phpstan-type DeadOffer array{reasons: list<string>, notes: array<int, string>}
 */
interface DeadTradeOfferFinderInterface
{
    /**
     * Read-only. Completed rows are ignored.
     *
     * @param list<TradeInfoRow> $rows Rows of any number of offers
     * @return array<int, DeadOffer> Dead offers only, keyed by offer id. `notes` is keyed by team id.
     */
    public function findDead(array $rows): array;
}
