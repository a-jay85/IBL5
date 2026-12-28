<?php

declare(strict_types=1);

namespace Repositories;

use League\League;
use Repositories\Contracts\SalaryCapRepositoryInterface;

class SalaryCapRepository extends \Database\BaseMysqliRepository implements SalaryCapRepositoryInterface
{
    /**
     * In-season salary of one vw_current_salary row. A waiver or free agent signing writes
     * contract year 0 with its pay in year 1, and the view's current_salary is 0 for year 0.
     * Year 0 reads year 1 here, as in the trade form and PlayerContractCalculator.
     */
    private const IN_SEASON_SALARY = 'CASE WHEN COALESCE(cy, 0) = 0 THEN COALESCE(cy1, 0) ELSE current_salary END';

    public function getTeamTotalSalary(string $teamName): int
    {
        /** @var array{total_salary: int|null}|null $result */
        $result = $this->fetchOne(
            "SELECT SUM(" . self::IN_SEASON_SALARY . ") AS total_salary
            FROM vw_current_salary
            WHERE teamname = ?",
            "s",
            $teamName
        );

        return (int) ($result['total_salary'] ?? 0);
    }

    public function getPlayerCurrentSalary(int $playerId): int
    {
        /** @var array{current_salary: int|null}|null $result */
        $result = $this->fetchOne(
            "SELECT " . self::IN_SEASON_SALARY . " AS current_salary
            FROM vw_current_salary
            WHERE pid = ?",
            "i",
            $playerId
        );

        return (int) ($result['current_salary'] ?? 0);
    }

    public function getPlayerNextYearSalary(int $playerId): int
    {
        /** @var array{next_year_salary: int|null}|null $result */
        $result = $this->fetchOne(
            "SELECT next_year_salary
            FROM vw_current_salary
            WHERE pid = ?",
            "i",
            $playerId
        );

        return (int) ($result['next_year_salary'] ?? 0);
    }

    public function getTeamNextYearSalary(string $teamName): int
    {
        /** @var array{total_salary: int|null}|null $result */
        $result = $this->fetchOne(
            "SELECT SUM(next_year_salary) AS total_salary
            FROM vw_current_salary
            WHERE teamname = ?",
            "s",
            $teamName
        );

        return (int) ($result['total_salary'] ?? 0);
    }

    public function getPositionSalaryCommitmentNextYear(string $teamName, string $position, int $excludePlayerID): int
    {
        /** @var array{total_salary: int|null}|null $result */
        $result = $this->fetchOne(
            "SELECT SUM(next_year_salary) AS total_salary
            FROM vw_current_salary
            WHERE teamname = ?
              AND pos = ?
              AND pid != ?",
            "ssi",
            $teamName,
            $position,
            $excludePlayerID
        );

        return (int) ($result['total_salary'] ?? 0);
    }

    public function getTeamCapSpaceNextSeason(string $teamName): int
    {
        return League::HARD_CAP_MAX - $this->getTeamNextYearSalary($teamName);
    }
}
