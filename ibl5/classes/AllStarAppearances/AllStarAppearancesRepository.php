<?php

declare(strict_types=1);

namespace AllStarAppearances;

use AllStarAppearances\Contracts\AllStarAppearancesRepositoryInterface;

/**
 * AllStarAppearancesRepository - Data access layer for all-star appearances
 *
 * Retrieves all-star appearance counts from the ibl_awards table.
 *
 * @see AllStarAppearancesRepositoryInterface For the interface contract
 * @see \Database\BaseMysqliRepository For base class documentation
 */
class AllStarAppearancesRepository extends \Database\BaseMysqliRepository implements AllStarAppearancesRepositoryInterface
{
    /**
     * @see AllStarAppearancesRepositoryInterface::getAllStarAppearances()
     */
    public function getAllStarAppearances(): array
    {
        // Two players of one name can hold one award in one year; a name counts it once.
        $query = "SELECT a.name, h.pid, COUNT(*) as appearances
            FROM (SELECT DISTINCT year, award, name FROM `ibl_awards`) a
            LEFT JOIN (SELECT DISTINCT pid, name FROM `ibl_hist`) h ON h.name = a.name
            WHERE a.award LIKE '%Conference All-Star'
            GROUP BY a.name, h.pid
            ORDER BY appearances DESC, a.name ASC, COALESCE(h.pid, 0) ASC";

        /** @var array<int, array{name: string, pid: int|null, appearances: int}> */
        return $this->fetchAll($query);
    }
}
