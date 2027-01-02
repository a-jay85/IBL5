<?php

declare(strict_types=1);

namespace Trading\Contracts;

/**
 * Decides whether a pending trade offer is dead and writes the note that says why.
 *
 * @phpstan-import-type TradeInfoRow from \Trading\Contracts\TradeOfferRepositoryInterface
 * @phpstan-import-type TradeItemLine from \Trading\Contracts\TradeOfferGrouperInterface
 *
 * @phpstan-type DeadOffer array{reasons: list<string>, notes: array<int, string>, items: list<TradeItemLine>}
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

    /**
     * findDead() plus the causes only an accept can meet: a cash leg with no saved amount and
     * an item type the site does not know. Run it only after an accept failed, so the review
     * page and the sweep never end an offer over them.
     *
     * @param list<TradeInfoRow> $rows
     * @return array<int, DeadOffer>
     */
    public function findUnprocessable(array $rows): array;
}
