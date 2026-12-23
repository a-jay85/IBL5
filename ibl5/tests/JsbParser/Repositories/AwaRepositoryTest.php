<?php

declare(strict_types=1);

namespace Tests\JsbParser\Repositories;

use JsbParser\Repositories\AwaRepository;
use PHPUnit\Framework\TestCase;

/**
 * @covers \JsbParser\Repositories\AwaRepository
 */
class AwaRepositoryTest extends TestCase
{
    /** @var list<string> */
    private array $queries = [];

    public function testUnknownPlayerWithAStoredNoPidRowReturnsZeroAndWritesNothing(): void
    {
        $result = $this->repository(true)->upsertAward(2091, 'MVP', "Zeb O'Quarter", AwaRepository::UNKNOWN_PLAYER);

        $this->assertSame(0, $result);
        $this->assertCount(1, $this->queries);
        $this->assertStringContainsString('pid IS NULL', $this->queries[0]);
    }

    public function testUnknownPlayerWithNoStoredRowIsInserted(): void
    {
        $result = $this->repository(false)->upsertAward(2091, 'MVP', "Zeb O'Quarter", AwaRepository::UNKNOWN_PLAYER);

        $this->assertSame(1, $result);
        $this->assertCount(2, $this->queries);
        $this->assertStringStartsWith('INSERT INTO `ibl_awards`', $this->queries[1]);
    }

    private function repository(bool $hasNoPidRow): AwaRepository
    {
        $result = self::createStub(\mysqli_result::class);
        $rows = $hasNoPidRow ? [['1' => 1]] : [];
        // Hand each row out once, so code that reads every row stops.
        $result->method('fetch_assoc')->willReturnCallback(static function () use (&$rows): ?array {
            return array_shift($rows);
        });

        $stmt = self::createStub(\mysqli_stmt::class);
        $stmt->method('bind_param')->willReturn(true);
        $stmt->method('execute')->willReturn(true);
        $stmt->method('get_result')->willReturn($result);

        $db = self::createStub(\mysqli::class);
        $db->method('prepare')->willReturnCallback(function (string $query) use ($stmt): \mysqli_stmt {
            $this->queries[] = $query;
            return $stmt;
        });

        // mysqli_stmt::$affected_rows is virtual and cannot be mocked; override the seam.
        return new class ($db) extends AwaRepository {
            // @phpstan-ignore ibl.bareObjectType (override must accept the parent's object parameter; narrowing a parameter is a PHP fatal)
            protected function getAffectedRows(object $stmt): int
            {
                return 1;
            }
        };
    }
}
