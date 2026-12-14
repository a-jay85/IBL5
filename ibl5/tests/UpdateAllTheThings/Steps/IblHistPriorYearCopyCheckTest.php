<?php

declare(strict_types=1);

namespace Tests\UpdateAllTheThings\Steps;

use PHPUnit\Framework\TestCase;
use Tests\WideUnit\Mocks\MockDatabase;
use Tests\WideUnit\Mocks\MockPreparedStatement;
use Updater\Steps\IblHistPriorYearCopyCheck;

class IblHistPriorYearCopyCheckTest extends TestCase
{
    public function testYearAboveLimitCountsAsError(): void
    {
        $summary = IblHistPriorYearCopyCheck::summarize([1990 => 182]);

        $this->assertSame(1, $summary['errorCount']);
        $this->assertSame(
            ["ERROR: ibl_hist 1990: 182 rows repeat the prior season's games, points and minutes (limit 5)."
                . ' A stale ibl_plr_snapshots phase is feeding this season.'],
            $summary['messages'],
        );
    }

    public function testYearAtLimitIsReportedWithoutError(): void
    {
        $summary = IblHistPriorYearCopyCheck::summarize([2008 => 5]);

        $this->assertSame(0, $summary['errorCount']);
        $this->assertSame(
            ["ibl_hist 2008: 5 rows repeat the prior season's games, points and minutes (within the limit of 5)."],
            $summary['messages'],
        );
    }

    /**
     * Keeps every row whose year and count are both ints, drops the rest, and
     * closes the statement.
     */
    public function testCountCopiesByYearKeepsIntRowsAndClosesStatement(): void
    {
        $mockDb = new class () extends MockDatabase {
            public bool $closed = false;

            #[\ReturnTypeWillChange]
            public function prepare(string $query): MockPreparedStatement
            {
                return new class ($this, $query, function (): void {
                    $this->closed = true;
                }) extends MockPreparedStatement {
                    public function __construct(MockDatabase $db, string $query, private readonly \Closure $onClose)
                    {
                        parent::__construct($db, $query);
                    }

                    public function close(): bool
                    {
                        ($this->onClose)();
                        return true;
                    }
                };
            }
        };
        $mockDb->onQuery('JOIN ibl_hist b', [
            ['year' => 1990, 'copies' => 182],
            ['year' => 1998, 'copies' => 40],
            ['year' => 2000, 'copies' => null],
            ['year' => null, 'copies' => 3],
        ]);

        $counts = (new IblHistPriorYearCopyCheck($mockDb))->countCopiesByYear();

        $this->assertSame([1990 => 182, 1998 => 40], $counts);
        $this->assertTrue($mockDb->closed);
    }

    public function testNoCopiesYieldsNoMessages(): void
    {
        $summary = IblHistPriorYearCopyCheck::summarize([]);

        $this->assertSame([], $summary['messages']);
        $this->assertSame(0, $summary['errorCount']);
    }
}
