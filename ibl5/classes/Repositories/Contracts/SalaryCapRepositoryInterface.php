<?php

declare(strict_types=1);

namespace Repositories\Contracts;

interface SalaryCapRepositoryInterface
{
    /**
     * Current-season salary total for a team's players and cash-consideration rows.
     *
     * A row at contract year 0 counts its year 1 salary.
     */
    public function getTeamTotalSalary(string $teamName): int;

    /**
     * Current-season salary for a single player (or cash-consideration row).
     *
     * Reads the same in-season basis as {@see self::getTeamTotalSalary()}, including
     * year 1 for contract year 0, from vw_current_salary, keyed by pid, so post-trade cap math
     * (post = current - sent + received) stays internally consistent.
     */
    public function getPlayerCurrentSalary(int $playerId): int;

    /**
     * Next-season salary for a single player (or cash-consideration row).
     *
     * Reads the `next_year_salary` basis from vw_current_salary, the SAME basis
     * {@see self::getTeamNextYearSalary()} sums. Used by the accept-time cap check
     * during phases where {@see \Season\Season::advancesContractYears()} is true,
     * so it agrees with the offer-time/preview basis.
     */
    public function getPlayerNextYearSalary(int $playerId): int;

    public function getTeamNextYearSalary(string $teamName): int;

    public function getPositionSalaryCommitmentNextYear(string $teamName, string $position, int $excludePlayerID): int;

    public function getTeamCapSpaceNextSeason(string $teamName): int;
}
