<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Waivers;

use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Waivers\WaiversSubmissionService;

/**
 * The cap total a waiver submission checks, read through the real SalaryCapRepository.
 */
#[Group('database')]
class WaiversCapTotalIntegrationTest extends DatabaseTestCase
{
    /** A player signed off waivers sits at contract year 0 until the next contract-year change. */
    public function testInSeasonAddCountsAnEarlierSigningAtContractYearZero(): void
    {
        $salaryRepo = new \Repositories\SalaryCapRepository($this->db);
        $baseline = $salaryRepo->getTeamTotalSalary('Metros');
        $this->insertTestPlayer(200070201, 'Earlier Signing', [
            'teamid' => 1, 'cy' => 0, 'cyt' => 1, 'salary_yr1' => 640, 'salary_yr2' => 0, 'ordinal' => 800,
        ]);

        $checkedTotal = null;
        $processor = $this->createMock(\Waivers\Contracts\WaiversProcessorInterface::class);
        $processor->expects($this->once())->method('processAdd')->willReturnCallback(
            static function (?int $pid, string $team, int $open, int $healthy, int $totalSalary) use (&$checkedTotal): array {
                $checkedTotal = $totalSalary;

                return ['success' => false, 'error' => 'stop'];
            }
        );
        $season = self::createStub(\Season\Season::class);
        $season->method('advancesContractYears')->willReturn(false);

        $service = new WaiversSubmissionService(
            $processor,
            $salaryRepo,
            $season,
            new \Waivers\WaiversRosterSlotCounter(new \Team\TeamQueryRepository($this->db)),
            new \Repositories\TeamIdentityRepository($this->db),
            new \Waivers\WaiversTeamLockRepository($this->db),
            self::createStub(\League\LeagueContext::class)
        );
        $service->submit(['Action' => 'add', 'Player_ID' => '42'], 'Metros');

        self::assertSame($baseline + 640, $checkedTotal);
    }
}
