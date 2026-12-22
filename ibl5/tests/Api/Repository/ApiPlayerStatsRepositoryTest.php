<?php

declare(strict_types=1);

namespace Tests\Api\Repository;

use Api\Repository\ApiPlayerStatsRepository;
use League\LeagueContext;
use Tests\WideUnit\WideUnitTestCase;

class ApiPlayerStatsRepositoryTest extends WideUnitTestCase
{
    private const HISTORY_TOTALS = [
        'car_gm' => 80, 'car_min' => 2800, 'car_fgm' => 600, 'car_fga' => 1300, 'car_ftm' => 0,
        'car_fta' => 0, 'car_3gm' => 100, 'car_3ga' => 270, 'car_orb' => 75, 'car_drb' => 290,
        'car_reb' => 365, 'car_ast' => 480, 'car_stl' => 125, 'car_tvr' => 175, 'car_blk' => 45,
        'car_pf' => 190, 'car_pts' => 1300,
    ];

    private ApiPlayerStatsRepository $repository;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repository = new ApiPlayerStatsRepository($this->mockDb);
    }

    public function testGetCareerStatsReturnsRowForKnownUuid(): void
    {
        $this->mockDb->setMockData([
            ['player_uuid' => 'uuid-abc', 'pid' => 42, 'name' => 'Jane Smith', 'career_games' => 120],
        ]);
        $this->mockDb->onQuery('ibl_hist', [self::HISTORY_TOTALS]);

        $result = $this->repository->getCareerStats('uuid-abc');

        self::assertIsArray($result);
        self::assertSame('Jane Smith', $result['name']);
        self::assertSame(80, $result['career_games']);
        self::assertSame('16.3', $result['ppg_career']);
        self::assertNull($result['ft_pct_career']);
        self::assertSame('is', $this->mockDb->getLastBoundTypes());
        self::assertSame([42, 'Current Season Ending Year'], $this->mockDb->getLastBoundParams());
    }

    public function testGetCareerStatsKeepsStoredValuesInOlympics(): void
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn(true);
        $this->mockDb->setMockData([['player_uuid' => 'uuid-abc', 'pid' => 42, 'career_games' => 120]]);

        $result = (new ApiPlayerStatsRepository($this->mockDb, $context))->getCareerStats('uuid-abc');

        self::assertIsArray($result);
        self::assertSame(120, $result['career_games']);
        self::assertStringNotContainsString('_hist', implode("\n", $this->mockDb->getExecutedQueries()));
    }

    public function testGetCareerStatsReturnsNullWhenPlayerNotFound(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->repository->getCareerStats('uuid-unknown');

        self::assertNull($result);
        self::assertStringNotContainsString('ibl_hist', implode("\n", $this->mockDb->getExecutedQueries()));
    }

    public function testGetCareerStatsQueriesCareerStatsView(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getCareerStats('uuid-test');

        $this->assertQueryExecuted('vw_player_career_stats');
    }

    public function testGetSeasonHistoryReturnsRows(): void
    {
        $this->mockDb->setMockData([
            ['player_uuid' => 'uuid-abc', 'pid' => 42, 'year' => 2025, 'games' => 82, 'pts' => 2050],
            ['player_uuid' => 'uuid-abc', 'pid' => 42, 'year' => 2024, 'games' => 75, 'pts' => 1800],
        ]);

        $result = $this->repository->getSeasonHistory('uuid-abc');

        self::assertCount(2, $result);
        self::assertSame(2025, $result[0]['year']);
    }

    public function testGetSeasonHistoryReturnsEmptyWhenNone(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->repository->getSeasonHistory('uuid-no-history');

        self::assertSame([], $result);
    }

    public function testGetSeasonHistoryQueriesHistTable(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getSeasonHistory('uuid-test');

        $this->assertQueryExecuted('ibl_hist');
    }

    public function testGetSeasonHistoryOrdersByYearThenPid(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getSeasonHistory('uuid-test');

        $this->assertQueryExecuted('ORDER BY h.year DESC, h.pid ASC');
    }
}
