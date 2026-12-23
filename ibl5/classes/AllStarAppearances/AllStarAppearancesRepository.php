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
        $query = "SELECT MAX(a.name) AS name, a.pid, COUNT(*) AS appearances
            FROM `ibl_awards` a
            WHERE a.award LIKE '%Conference All-Star'
            GROUP BY a.pid, CASE WHEN a.pid IS NULL THEN a.name END
            ORDER BY appearances DESC, name ASC, COALESCE(a.pid, 0) ASC";

        /** @var array<int, array{name: string, pid: int|null, appearances: int}> */
        return $this->fetchAll($query);
    }
}
