<?php

declare(strict_types=1);

namespace DraftClassImport;

/**
 * Database reads behind the draft-class import.
 */
class DraftClassImportRepository extends \Database\BaseMysqliRepository
{
    /**
     * True once the given season's draft has named at least one player.
     *
     * Reads every ibl_draft row of the season with FOR UPDATE. Inside a transaction, that
     * makes a pick wait until the import commits or rolls back, so no pick can land between
     * this check and the import's DELETE. The WHERE clause names only the year on purpose:
     * open slots must be locked too.
     *
     * ibl_draft_class.drafted cannot answer this. The table has no year, so last season's
     * drafted rows stay in it until the next upload.
     */
    public function hasDraftStarted(int $year): bool
    {
        /** @var array{picks_made: int}|null $row */
        $row = $this->fetchOne(
            "SELECT COUNT(CASE WHEN `player` <> '' THEN 1 END) AS `picks_made`
             FROM `ibl_draft` WHERE `year` = ? FOR UPDATE",
            "i",
            $year
        );

        return $row !== null && $row['picks_made'] > 0;
    }
}
