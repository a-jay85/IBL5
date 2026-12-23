<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\Attributes\TestWith;
use Tests\WideUnit\WideUnitTestCase;
use Trading\TradeAssetRepository;

class TradeAssetRepositoryTest extends WideUnitTestCase
{
    private TradeAssetRepository $repository;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repository = new TradeAssetRepository($this->mockDb);
    }

    public function testGetDraftPicksByIdsMapsKeyedByPickid(): void
    {
        $this->mockDb->setMockData([
            ['pickid' => 10, 'ownerofpick' => 'A'],
            ['pickid' => 20, 'ownerofpick' => 'B'],
        ]);

        $result = $this->repository->getDraftPicksByIds([10, 20]);

        $this->assertArrayHasKey(10, $result);
        $this->assertArrayHasKey(20, $result);
        $this->assertSame('A', $result[10]['ownerofpick']);
        $this->assertSame('B', $result[20]['ownerofpick']);
    }

    public function testGetDraftPicksByIdsEmptyInputShortCircuits(): void
    {
        $result = $this->repository->getDraftPicksByIds([]);

        $this->assertSame([], $result);
        $this->assertQueryNotExecuted('ibl_draft_picks');
    }

    public function testGetDraftPickByIdReturnsNullWhenNotFound(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->repository->getDraftPickById(50);

        $this->assertNull($result);
    }

    public function testUpdateDraftPickOwnerByIdIssuesUpdate(): void
    {
        $result = $this->repository->updateDraftPickOwnerById(10, 'Boston', 3, 7);

        $this->assertQueryExecuted('UPDATE ibl_draft_picks');
        $this->assertIsInt($result);
    }

    public function testPlayerIdExistsReturnsFalseWhenAbsent(): void
    {
        $result = $this->repository->playerIdExists(123);

        $this->assertFalse($result);
    }

    #[TestWith([false, 0])]
    #[TestWith([true, 1])]
    public function testUpdatePlayerTeamChecksTheContractYearTheTradeCountsIn(bool $advanced, int $expectedOffset): void
    {
        $repository = new class ($this->mockDb) extends TradeAssetRepository {
            /** @var array<mixed> */
            public array $bound = [];

            protected function execute(string $query, string $types = '', mixed ...$params): int
            {
                $this->bound = array_values($params);

                return 1;
            }
        };

        self::assertSame(1, $repository->updatePlayerTeam(5, 2, 1, $advanced));
        self::assertSame([2, 5, 1, \League\JsbConstants::WAIVERS_ORDINAL, $expectedOffset], $repository->bound);
    }
}
