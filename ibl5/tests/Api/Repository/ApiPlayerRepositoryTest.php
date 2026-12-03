<?php

declare(strict_types=1);

namespace Tests\Api\Repository;

use Api\Pagination\Paginator;
use Api\Repository\ApiPlayerRepository;
use PHPUnit\Framework\Attributes\DataProvider;
use Tests\WideUnit\WideUnitTestCase;

class ApiPlayerRepositoryTest extends WideUnitTestCase
{
    private ApiPlayerRepository $repository;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repository = new ApiPlayerRepository($this->mockDb);
    }

    // --- getPlayers ---

    public function testGetPlayersReturnsRows(): void
    {
        $this->mockDb->setMockData([
            ['player_uuid' => 'uuid-1', 'pid' => 10, 'name' => 'Alice', 'position' => 'PG'],
        ]);

        $result = $this->repository->getPlayers($this->buildPaginator());

        self::assertCount(1, $result);
        self::assertSame('Alice', $result[0]['name']);
    }

    public function testGetPlayersQueriesPlayerCurrentView(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getPlayers($this->buildPaginator());

        $this->assertQueryExecuted('vw_player_current');
    }

    public function testGetPlayersWithPositionFilterAppliesWhereClause(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getPlayers($this->buildPaginator(), ['position' => 'PG']);

        $this->assertQueryExecuted('position =');
    }

    public function testGetPlayersWithTeamFilterAppliesWhereClause(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getPlayers($this->buildPaginator(), ['team' => 'team-uuid-1']);

        $this->assertQueryExecuted('team_uuid =');
    }

    public function testGetPlayersWithSearchFilterAppliesLike(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getPlayers($this->buildPaginator(), ['search' => 'james']);

        $this->assertQueryExecuted('name LIKE');
    }

    public function testGetPlayersReturnsEmptyWhenNone(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->repository->getPlayers($this->buildPaginator());

        self::assertSame([], $result);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function allowedSortColumnProvider(): array
    {
        return [
            'name' => ['name'],
            'age' => ['age'],
            'position' => ['position'],
            'points_per_game' => ['points_per_game'],
            'experience' => ['experience'],
        ];
    }

    /**
     * Characterization pin: every allowed sort column reaches the executed SQL
     * as the ORDER BY identifier. Literal oracle — independent of production consts.
     */
    #[DataProvider('allowedSortColumnProvider')]
    public function testGetPlayersOrdersByEachAllowedSortColumn(string $col): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getPlayers($this->buildAllowlistPaginator(['sort' => $col]));

        $this->assertPreparedSqlContains(' ORDER BY ' . $col . ' ASC, pid ASC LIMIT ? OFFSET ?');
    }

    public function testGetPlayersFallsBackToDefaultSortForRejectedColumn(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getPlayers($this->buildAllowlistPaginator(['sort' => 'name; DROP TABLE ibl_plr']));

        $this->assertPreparedSqlContains(' ORDER BY name ASC, pid ASC LIMIT ? OFFSET ?');
        foreach ($this->mockDb->getPreparedQueries() as $query) {
            self::assertStringNotContainsString('DROP', $query);
            self::assertStringNotContainsString('SELECT 1', $query);
        }
    }

    public function testGetPlayersOrdersDescendingWhenRequested(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getPlayers($this->buildAllowlistPaginator(['sort' => 'age', 'order' => 'DESC']));
        $this->assertPreparedSqlContains(' ORDER BY age DESC, pid ASC LIMIT ? OFFSET ?');

        $this->mockDb->clearQueries();

        $this->repository->getPlayers($this->buildAllowlistPaginator(['sort' => 'age', 'order' => 'sideways']));
        $this->assertPreparedSqlContains(' ORDER BY age ASC, pid ASC LIMIT ? OFFSET ?');
        $this->assertPreparedSqlNotContains(' DESC ');
    }

    // --- countPlayers ---

    public function testCountPlayersReturnsTotal(): void
    {
        $this->mockDb->setMockData([['total' => 320]]);

        $count = $this->repository->countPlayers();

        self::assertSame(320, $count);
    }

    public function testCountPlayersReturnsZeroWhenNoResult(): void
    {
        $this->mockDb->setMockData([]);

        $count = $this->repository->countPlayers();

        self::assertSame(0, $count);
    }

    public function testCountPlayersWithPositionFilterAppliesWhere(): void
    {
        $this->mockDb->setMockData([['total' => 80]]);

        $this->repository->countPlayers(['position' => 'SG']);

        $this->assertQueryExecuted('position =');
    }

    // --- getAllPlayersForExport ---

    public function testGetAllPlayersForExportReturnsRows(): void
    {
        $this->mockDb->setMockData([
            ['player_uuid' => 'uuid-1', 'name' => 'Alice', 'dc_can_play_in_game_masked' => 1],
            ['player_uuid' => 'uuid-2', 'name' => 'Bob', 'dc_can_play_in_game_masked' => 1],
        ]);

        $result = $this->repository->getAllPlayersForExport();

        self::assertCount(2, $result);
    }

    public function testGetAllPlayersForExportQueriesViewOrderedByName(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getAllPlayersForExport();

        $this->assertQueryExecuted('ORDER BY v.name ASC, v.pid ASC');
    }

    // --- getPlayerByUuid ---

    public function testGetPlayerByUuidReturnsPlayer(): void
    {
        $this->mockDb->setMockData([
            ['player_uuid' => 'uuid-abc', 'name' => 'Charlie', 'position' => 'SF'],
        ]);

        $result = $this->repository->getPlayerByUuid('uuid-abc');

        self::assertIsArray($result);
        self::assertSame('Charlie', $result['name']);
    }

    public function testGetPlayerByUuidReturnsNullWhenNotFound(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->repository->getPlayerByUuid('no-such-uuid');

        self::assertNull($result);
    }

    public function testGetPlayerByUuidQueriesPlayerUuidColumn(): void
    {
        $this->mockDb->setMockData([]);

        $this->repository->getPlayerByUuid('test-uuid');

        $this->assertQueryExecuted('player_uuid');
    }

    public function testGetPlayersThrowsForSortOutsideRepositoryMap(): void
    {
        $paginator = new Paginator(['sort' => 'secret_col'], 'secret_col', ['secret_col']);

        try {
            $this->repository->getPlayers($paginator);
            self::fail('expected InvalidArgumentException');
        } catch (\InvalidArgumentException $e) {
            self::assertStringContainsString('Invalid sort column: secret_col', $e->getMessage());
        } finally {
            self::assertSame([], $this->mockDb->getExecutedQueries());
        }
    }

    /**
     * Contract pin: SORT_COLUMNS publishes exactly the master API sort vocabulary,
     * each key mapping to the identically named SQL column.
     */
    public function testPlayerSortColumnsMatchPublishedApiSortList(): void
    {
        $expected = ['name', 'age', 'position', 'points_per_game', 'experience'];

        self::assertSame($expected, array_keys(ApiPlayerRepository::SORT_COLUMNS));
        self::assertSame($expected, array_values(ApiPlayerRepository::SORT_COLUMNS));
    }

    private function buildPaginator(): Paginator
    {
        return new Paginator([], 'name', ['name', 'position', 'points_per_game']);
    }

    /**
     * Paginator built directly with literal allowlist/default (independent oracle).
     *
     * @param array<string, string> $query
     */
    private function buildAllowlistPaginator(array $query): Paginator
    {
        return new Paginator($query, 'name', ['name', 'age', 'position', 'points_per_game', 'experience']);
    }

    private function assertPreparedSqlContains(string $needle): void
    {
        $found = false;
        foreach ($this->mockDb->getPreparedQueries() as $query) {
            if (str_contains($query, $needle)) {
                $found = true;
                break;
            }
        }
        self::assertTrue(
            $found,
            "No prepared query contained '" . $needle . "'. Prepared: " . implode(' | ', $this->mockDb->getPreparedQueries())
        );
    }

    private function assertPreparedSqlNotContains(string $needle): void
    {
        foreach ($this->mockDb->getPreparedQueries() as $query) {
            self::assertStringNotContainsString($needle, $query);
        }
    }
}
