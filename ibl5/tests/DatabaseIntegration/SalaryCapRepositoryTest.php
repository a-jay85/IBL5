<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;

use Repositories\SalaryCapRepository;

/**
 * Tests SalaryCapRepository against real MariaDB via vw_current_salary.
 */
#[Group('database')]
class SalaryCapRepositoryTest extends DatabaseTestCase
{
    private SalaryCapRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new SalaryCapRepository($this->db);
    }

    public function testGetPositionSalaryCommitmentNextYearExcludesByPid(): void
    {
        $baseline = $this->repo->getPositionSalaryCommitmentNextYear('Metros', 'PG', 999999999);
        $this->insertTestPlayer(200140001, 'SCR Commit PG1', [
            'teamid' => 1, 'pos' => 'PG', 'cy' => 1, 'cyt' => 3, 'salary_yr1' => 1500, 'salary_yr2' => 1600,
        ]);
        $this->insertTestPlayer(200140002, 'SCR Commit PG2', [
            'teamid' => 1, 'pos' => 'PG', 'cy' => 1, 'cyt' => 3, 'salary_yr1' => 2000, 'salary_yr2' => 2100,
        ]);

        self::assertSame($baseline + 2100, $this->repo->getPositionSalaryCommitmentNextYear('Metros', 'PG', 200140001));
    }

    public function testGetPositionSalaryCommitmentNextYearReturnsZeroForUnknownTeam(): void
    {
        self::assertSame(0, $this->repo->getPositionSalaryCommitmentNextYear('NoSuchTeam9999', 'PG', 200140001));
    }

    public function testGetPositionSalaryCommitmentNextYearKeepsSameNamedTeammate(): void
    {
        $baseline = $this->repo->getPositionSalaryCommitmentNextYear('Metros', 'PG', 999999999);
        $this->insertTestPlayer(200140003, 'SCR Dup Name', [
            'teamid' => 1, 'pos' => 'PG', 'cy' => 1, 'cyt' => 3, 'salary_yr1' => 1650, 'salary_yr2' => 1700,
        ]);
        $this->insertTestPlayer(200140004, 'SCR Dup Name', [
            'teamid' => 1, 'pos' => 'PG', 'cy' => 1, 'cyt' => 3, 'salary_yr1' => 1750, 'salary_yr2' => 1800,
        ]);

        self::assertSame($baseline + 1800, $this->repo->getPositionSalaryCommitmentNextYear('Metros', 'PG', 200140003));
    }

    #[DataProvider('contractYearProvider')]
    public function testSalariesByContractYear(int $contractYear, int $currentSalary, int $nextYearSalary): void
    {
        $currentBaseline = $this->repo->getTeamTotalSalary('Metros');
        $nextYearBaseline = $this->repo->getTeamNextYearSalary('Metros');
        $this->insertTestPlayer(200140005, 'SCR Contract Year', [
            'teamid' => 1, 'cy' => $contractYear, 'cyt' => 6,
            'salary_yr1' => 101, 'salary_yr2' => 102, 'salary_yr3' => 103,
            'salary_yr4' => 104, 'salary_yr5' => 105, 'salary_yr6' => 106,
        ]);

        self::assertSame($currentSalary, $this->repo->getPlayerCurrentSalary(200140005));
        self::assertSame($currentBaseline + $currentSalary, $this->repo->getTeamTotalSalary('Metros'));
        self::assertSame($nextYearSalary, $this->repo->getPlayerNextYearSalary(200140005));
        self::assertSame($nextYearBaseline + $nextYearSalary, $this->repo->getTeamNextYearSalary('Metros'));
    }

    /** @return array<string, array{int, int, int}> contract year, current salary, next-year salary */
    public static function contractYearProvider(): array
    {
        return [
            'year 0 reads year 1 on both bases' => [0, 101, 101],
            'year 1' => [1, 101, 102],
            'year 2' => [2, 102, 103],
            'year 3' => [3, 103, 104],
            'year 4' => [4, 104, 105],
            'year 5' => [5, 105, 106],
            'year 6' => [6, 106, 0],
        ];
    }

    public function testCashRowAtContractYearZeroCountsItsFirstYear(): void
    {
        $currentBaseline = $this->repo->getTeamTotalSalary('Metros');
        $nextYearBaseline = $this->repo->getTeamNextYearSalary('Metros');
        $this->insertRow('ibl_cash_considerations', [
            'teamid' => 1, 'type' => 'cash', 'label' => 'SCR Cash', 'cy' => 0, 'cyt' => 1,
            'salary_yr1' => 250, 'salary_yr2' => 0, 'salary_yr3' => 0,
            'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0,
        ]);

        self::assertSame($currentBaseline + 250, $this->repo->getTeamTotalSalary('Metros'));
        self::assertSame($nextYearBaseline + 250, $this->repo->getTeamNextYearSalary('Metros'));
    }
}
