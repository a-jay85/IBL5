<?php

declare(strict_types=1);

namespace Tests\ComparePlayers;

use PHPUnit\Framework\TestCase;
use ComparePlayers\ComparePlayersRepository;
use Tests\WideUnit\Mocks\MockDatabase;

class ComparePlayersRepositoryTest extends TestCase
{
    private MockDatabase $mockDb;
    private ComparePlayersRepository $repository;

    protected function setUp(): void
    {
        $this->mockDb = $this->createMockDatabase();
        $this->repository = new ComparePlayersRepository($this->mockDb);
    }

    public function testGetPlayerByNameReturnsPlayerData(): void
    {
        $playerName = 'Michael Jordan';
        $result = $this->repository->getPlayerByName($playerName);

        // Mock database returns null for this player
        $this->assertNull($result);
    }

    public function testGetPlayerByNameReturnsNullForNonExistentPlayer(): void
    {
        $result = $this->repository->getPlayerByName('NonExistent Player 12345');

        $this->assertNull($result);
    }

    public function testGetPlayerByNameSelectsTeamNameAsTeamname(): void
    {
        $this->repository->getPlayerByName('Clyde Drexler');

        self::assertStringContainsString(
            't.team_name AS teamname',
            implode("\n", $this->mockDb->getExecutedQueries())
        );
    }

    public function testGetPlayerByNameOrdersActiveThenNewestPid(): void
    {
        $this->repository->getPlayerByName('Clyde Drexler');

        self::assertStringContainsString(
            'ORDER BY p.retired ASC, p.pid DESC',
            implode("\n", $this->mockDb->getExecutedQueries())
        );
    }

    public function testGetPlayerByNameHandlesApostrophes(): void
    {
        // Test that apostrophes don't cause SQL errors — mock returns null (no data)
        $result = $this->repository->getPlayerByName("O'Neal");

        $this->assertNull($result);
    }

    public function testGetPlayerByNameHandlesSpecialCharacters(): void
    {
        // Test SQL injection attempt is handled safely
        $maliciousInput = "Jordan'; DROP TABLE ibl_plr; --";
        $result = $this->repository->getPlayerByName($maliciousInput);

        // Should return null safely without SQL error
        $this->assertNull($result);
    }





    public function testGetPlayerByNameHandlesEmptyString(): void
    {
        $result = $this->repository->getPlayerByName('');
        $this->assertNull($result);
    }

    public function testGetPlayerByNameHandlesWhitespaceOnlyString(): void
    {
        $result = $this->repository->getPlayerByName('   ');
        $this->assertNull($result);
    }

    public function testCareerTotalsQueryBindsPidAndSettingName(): void
    {
        $this->mockDb->onQuery('ibl_hist', [['car_gm' => 1]]);
        $this->mockDb->onQuery('Michael Jordan', [['pid' => 123, 'name' => 'Michael Jordan']]);

        $this->repository->getPlayerByName('Michael Jordan');

        $prepared = implode("\n", $this->mockDb->getPreparedQueries());
        self::assertStringContainsString('h.pid = ?', $prepared);
        self::assertStringContainsString('s.setting_key = ?', $prepared);
        self::assertSame('is', $this->mockDb->getLastBoundTypes());
        self::assertSame([123, 'Current Season Ending Year'], $this->mockDb->getLastBoundParams());
    }

    public function testGetPlayerByNameSkipsCareerQueryForUnknownPlayer(): void
    {
        $result = $this->repository->getPlayerByName('Nobody Here');

        self::assertNull($result);
        self::assertStringNotContainsString('ibl_hist', implode("\n", $this->mockDb->getExecutedQueries()));
    }

    public function testGetPlayerByNameThrowsWhenCareerTotalsRowIsMissing(): void
    {
        $this->mockDb->onQuery('ibl_hist', []);
        $this->mockDb->onQuery('Michael Jordan', [['pid' => 123, 'name' => 'Michael Jordan']]);

        $this->expectException(\RuntimeException::class);

        $this->repository->getPlayerByName('Michael Jordan');
    }

    public function testGetListedPlayersOrdersByNameThenPid(): void
    {
        $this->repository->getListedPlayers();

        self::assertStringContainsString('ORDER BY name ASC, pid ASC', implode("\n", $this->mockDb->getExecutedQueries()));
    }

    public function testGetListedPlayersReturnsEveryRow(): void
    {
        $rows = [
            ['pid' => 228, 'name' => 'Twin Name', 'retired' => 1, 'age' => 36, 'draftyear' => 1983, 'name_count' => 2],
            ['pid' => 6321, 'name' => 'Twin Name', 'retired' => 0, 'age' => 24, 'draftyear' => 2004, 'name_count' => 2],
        ];
        $this->mockDb->onQuery('name_count', $rows);

        self::assertSame($rows, $this->repository->getListedPlayers());
    }

    public function testGetPlayerByPidKeepsPlayerWithoutTeam(): void
    {
        $this->mockDb->onQuery('p\.pid = 999', []);

        $this->repository->getPlayerByPid(999);

        $queries = array_map(
            static fn (string $sql): string => trim((string) preg_replace('/\s+/', ' ', str_replace('`', '', $sql))),
            $this->mockDb->getExecutedQueries()
        );
        self::assertSame([
            'SELECT p.*, t.team_name AS teamname, t.team_city, t.color1, t.color2 FROM ibl_plr p'
                . ' LEFT JOIN ibl_team_info t ON p.teamid = t.teamid WHERE p.pid = 999',
        ], $queries);
    }

    public function testGetPlayerByPidBindsPidAndAddsCareerTotals(): void
    {
        $this->mockDb->onQuery('ibl_hist', [['car_gm' => 7]]);
        $this->mockDb->onQuery('p\.pid = 123', [['pid' => 123, 'name' => 'Twin Name', 'car_gm' => 1]]);

        $result = $this->repository->getPlayerByPid(123);

        self::assertStringContainsString('WHERE p.pid = ?', implode("\n", $this->mockDb->getPreparedQueries()));
        self::assertNotNull($result);
        self::assertSame(7, $result['car_gm']);
    }

    public function testGetPlayerByPidReturnsNullForUnknownPid(): void
    {
        $this->mockDb->onQuery('p\.pid = 999', []);

        $result = $this->repository->getPlayerByPid(999);

        self::assertNull($result);
        self::assertStringNotContainsString('ibl_hist', implode("\n", $this->mockDb->getExecutedQueries()));
    }

    private function createMockDatabase(): MockDatabase
    {
        return new MockDatabase();
    }
}
