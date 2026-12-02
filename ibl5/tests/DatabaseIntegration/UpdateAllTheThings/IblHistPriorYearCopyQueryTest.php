<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\UpdateAllTheThings;

use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Updater\Steps\IblHistPriorYearCopyCheck;

/**
 * Database coverage for IblHistPriorYearCopyCheck::countCopiesByYear().
 *
 * Uses years 2090 and 2091 so seed years never collide, and asserts on the 2091
 * key only, since seed rows can add other keys.
 */
#[Group('database')]
class IblHistPriorYearCopyQueryTest extends DatabaseTestCase
{
    public function testCountsExactPriorYearCopiesByYear(): void
    {
        foreach ([202099921, 202099922, 202099923] as $pid) {
            $this->seedHistRow($pid, 2090, 30, 400, 900);
            $this->seedHistRow($pid, 2091, 30, 400, 900);
        }

        $counts = (new IblHistPriorYearCopyCheck($this->db))->countCopiesByYear();

        self::assertArrayHasKey(2091, $counts);
        self::assertSame(3, $counts[2091]);
    }

    public function testRowDifferingOnPointsIsNotCounted(): void
    {
        $this->seedHistRow(202099924, 2090, 30, 400, 900);
        $this->seedHistRow(202099924, 2091, 30, 401, 900);

        $counts = (new IblHistPriorYearCopyCheck($this->db))->countCopiesByYear();

        self::assertArrayNotHasKey(2091, $counts);
    }

    public function testZeroGameRowIsNotCounted(): void
    {
        $this->seedHistRow(202099925, 2090, 0, 0, 0);
        $this->seedHistRow(202099925, 2091, 0, 0, 0);

        $counts = (new IblHistPriorYearCopyCheck($this->db))->countCopiesByYear();

        self::assertArrayNotHasKey(2091, $counts);
    }

    private function seedHistRow(int $pid, int $year, int $games, int $pts, int $minutes): void
    {
        $this->insertRow('ibl_hist', [
            'pid'     => $pid,
            'name'    => 'Test Player',
            'year'    => $year,
            'teamid'  => 1,
            'team'    => '',
            'games'   => $games,
            'minutes' => $minutes,
            'fgm'     => 0,
            'fga'     => 0,
            'ftm'     => 0,
            'fta'     => 0,
            'tgm'     => 0,
            'tga'     => 0,
            'orb'     => 0,
            'reb'     => 0,
            'ast'     => 0,
            'stl'     => 0,
            'blk'     => 0,
            'tvr'     => 0,
            'pf'      => 0,
            'pts'     => $pts,
        ]);
    }
}
