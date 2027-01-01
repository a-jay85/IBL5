<?php

declare(strict_types=1);

namespace RookieOption;

use RookieOption\Contracts\RookieOptionRepositoryInterface;

/**
 * @see RookieOptionRepositoryInterface
 */
class RookieOptionRepository extends \Database\BaseMysqliRepository implements RookieOptionRepositoryInterface
{
    protected function rewriteTableNames(string $query): string
    {
        // backlog#2688: Rookie options are IBL-only.
        // Never rewrite these queries to Olympics tables.
        return $query;
    }

    /**
     * @see RookieOptionRepositoryInterface::updatePlayerRookieOption()
     */
    public function updatePlayerRookieOption(int $playerID, int $draftRound, int $extensionAmount): bool
    {
        // IDENTIFIER: $contractYear is one of two fixed column literals (no user
        // input); concatenate it backticked instead of interpolating.
        $contractYear = ($draftRound === 1) ? 'salary_yr4' : 'salary_yr3';

        // Use prepared statement via BaseMysqliRepository
        $query = "UPDATE `ibl_plr` SET `" . $contractYear . "` = ? WHERE pid = ? AND COALESCE(ordinal, 0) <= ?";
        $affectedRows = $this->execute($query, 'iii', $extensionAmount, $playerID, \League\JsbConstants::WAIVERS_ORDINAL);
        
        return $affectedRows > 0;
    }
}
