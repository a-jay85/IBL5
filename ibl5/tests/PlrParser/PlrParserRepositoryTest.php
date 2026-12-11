<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\TestCase;
use PlrParser\Contracts\PlrParserRepositoryInterface;
use PlrParser\PlrParserRepository;
use PlrParser\SnapshotPriorSeasonCopyGuard;
use Tests\WideUnit\Mocks\MockDatabase;

class PlrParserRepositoryTest extends TestCase
{
    public function testImplementsInterface(): void
    {
        $interfaces = class_implements(PlrParserRepository::class);
        $this->assertIsArray($interfaces);
        $this->assertArrayHasKey(PlrParserRepositoryInterface::class, $interfaces);
    }

    public function testPromotePriorSeasonSnapshotsBindsPriorYearAsInteger(): void
    {
        $stmt = $this->getMockBuilder(\mysqli_stmt::class)
            ->disableOriginalConstructor()
            ->onlyMethods(['bind_param', 'execute', 'close'])
            ->getMock();
        $stmt->expects($this->once())
            ->method('bind_param')
            ->with('i', 2008)
            ->willReturn(true);
        $stmt->method('execute')->willReturn(true);
        $stmt->method('close')->willReturn(true);

        $db = self::createStub(\mysqli::class);
        $db->method('prepare')->willReturn($stmt);

        $repository = new class ($db) extends PlrParserRepository {
            // @phpstan-ignore ibl.bareObjectType (override must accept the parent's object parameter; narrowing a parameter is a PHP fatal)
            protected function getAffectedRows(object $stmt): int
            {
                return 7;
            }
        };

        $this->assertSame(7, $repository->promotePriorSeasonSnapshots(2008));
    }

    public function testGetPriorSeasonStatLinesBindsPriorYearAsInteger(): void
    {
        $repository = $this->recordingRepository([]);

        $repository->getPriorSeasonStatLines(1997);

        $this->assertCount(1, $repository->calls);
        [$sql, $types, $params] = $repository->calls[0];
        $this->assertSame('i', $types);
        $this->assertSame([1997], $params);
        $this->assertStringEndsWith('WHERE `season_year` = ?', $sql);
    }

    public function testPriorSeasonSqlSelectsTheComparedColumns(): void
    {
        $constant = new \ReflectionClassConstant(PlrParserRepository::class, 'PRIOR_SEASON_STAT_LINES_SQL');
        $sql = $constant->getValue();
        $this->assertIsString($sql);

        $this->assertStringContainsString('`pid`', $sql);
        foreach (SnapshotPriorSeasonCopyGuard::COMPARED_COLUMNS as $column) {
            $this->assertStringContainsString('`' . $column . '`', $sql);
        }
        $this->assertSame(1, substr_count($sql, '?'));
        $this->assertStringNotContainsString('$', $sql);
        $this->assertStringNotContainsString('{', $sql);
        $this->assertStringNotContainsString("'", $sql);
    }

    public function testGetPriorSeasonStatLinesGroupsLinesByPid(): void
    {
        $rowA = ['pid' => '7', 'stats_gm' => '10', 'stats_min' => '300', 'stats_pts' => '150', 'stats_fgm' => '60', 'stats_fga' => '120', 'stats_reb' => '40', 'stats_ast' => '20'];
        $rowB = ['pid' => '7', 'stats_gm' => '11', 'stats_min' => '310', 'stats_pts' => '160', 'stats_fgm' => '61', 'stats_fga' => '121', 'stats_reb' => '41', 'stats_ast' => '21'];
        $rowC = ['pid' => '9', 'stats_gm' => '5', 'stats_min' => '100', 'stats_pts' => '50', 'stats_fgm' => '20', 'stats_fga' => '40', 'stats_reb' => '10', 'stats_ast' => '5'];
        $repository = $this->recordingRepository([$rowA, $rowB, $rowC]);

        $lines = $repository->getPriorSeasonStatLines(1997);

        $this->assertSame([7, 9], array_keys($lines));
        $this->assertCount(2, $lines[7]);
        $this->assertCount(1, $lines[9]);
        $this->assertSame(
            ['stats_gm' => 10, 'stats_min' => 300, 'stats_pts' => 150, 'stats_fgm' => 60, 'stats_fga' => 120, 'stats_reb' => 40, 'stats_ast' => 20],
            $lines[7][0],
        );
        $this->assertSame(11, $lines[7][1]['stats_gm']);
        $this->assertCount(7, $lines[9][0]);
    }

    public function testGetPriorSeasonStatLinesReadsNullColumnAsZeroAndCastsPidKey(): void
    {
        $row = ['pid' => '9.0', 'stats_gm' => '5', 'stats_min' => '100', 'stats_pts' => '50', 'stats_fgm' => '20', 'stats_fga' => '40', 'stats_reb' => '10', 'stats_ast' => null];
        $repository = $this->recordingRepository([$row]);

        $lines = $repository->getPriorSeasonStatLines(1997);

        $this->assertSame([9], array_keys($lines));
        $this->assertSame(0, $lines[9][0]['stats_ast']);
    }

    /**
     * @param list<array<string, mixed>> $rows
     * @return PlrParserRepository&object{calls: list<array{string, string, list<mixed>}>}
     */
    private function recordingRepository(array $rows): PlrParserRepository
    {
        return new class (self::createStub(\mysqli::class), $rows) extends PlrParserRepository {
            /** @var list<array{string, string, list<mixed>}> */
            public array $calls = [];

            /**
             * @param list<array<string, mixed>> $rows
             */
            public function __construct(\mysqli $db, private readonly array $rows)
            {
                parent::__construct($db);
            }

            /**
             * @return array<int, array<string, mixed>>
             */
            protected function fetchAll(string $query, string $types = '', mixed ...$params): array
            {
                $this->calls[] = [$query, $types, array_values($params)];

                return $this->rows;
            }
        };
    }

    public function testUpsertSnapshotBindsOneValuePerSnapshotColumn(): void
    {
        $mockDb = new MockDatabase();
        $repository = new PlrParserRepository($mockDb);

        $data = [];
        foreach (PlrParserRepository::SNAPSHOT_COLUMNS as $column) {
            $data[$column] = 1;
        }

        $repository->upsertSnapshot($data);

        $this->assertCount(count(PlrParserRepository::SNAPSHOT_COLUMNS), $mockDb->getLastBoundParams());
        $preparedQueries = $mockDb->getPreparedQueries();
        $this->assertCount(1, $preparedQueries);
        $this->assertSame(count(PlrParserRepository::SNAPSHOT_COLUMNS), substr_count($preparedQueries[0], '?'));
    }
}
