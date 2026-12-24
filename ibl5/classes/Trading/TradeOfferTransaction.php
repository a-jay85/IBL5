<?php

declare(strict_types=1);

namespace Trading;

use Database\BaseMysqliRepository;

/**
 * Runs the writes of one new trade offer as a single unit.
 *
 * TradeOffer writes through several repositories that share one connection.
 * This class opens the transaction around all of them, so a failed write
 * leaves no part of the offer behind.
 *
 * @see BaseMysqliRepository::transactional()
 */
class TradeOfferTransaction extends BaseMysqliRepository
{
    /**
     * Commit what $writes saved, or roll all of it back and rethrow.
     *
     * @template T
     * @param callable(): T $writes
     * @return T
     */
    public function run(callable $writes): mixed
    {
        return $this->transactional($writes);
    }
}
