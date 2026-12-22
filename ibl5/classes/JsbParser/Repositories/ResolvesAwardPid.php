<?php

declare(strict_types=1);

namespace JsbParser\Repositories;

/** @phpstan-require-extends \Database\BaseMysqliRepository */
trait ResolvesAwardPid
{
    /** The winner's pid for an award season, or null when the name is unknown or ambiguous. */
    private function resolveAwardPid(int $year, string $name): ?int
    {
        $rows = $this->fetchAll('SELECT DISTINCT pid FROM `ibl_hist` WHERE name = ? AND year = ?', 'si', $name, $year);
        if ($rows === []) {
            $rows = $this->fetchAll('SELECT DISTINCT pid FROM `ibl_plr_snapshots` WHERE name = ? AND season_year = ?', 'si', $name, $year);
        }
        if ($rows === []) {
            $rows = $this->fetchAll('SELECT pid FROM `ibl_plr` WHERE name = ?', 's', $name);
        }

        return count($rows) === 1 ? self::scalarToInt($rows[0]['pid']) : null;
    }
}
