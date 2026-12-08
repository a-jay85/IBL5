<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use Api\Pagination\Paginator;
use Api\Repository\ApiPlayerRepository;

/**
 * Tests ApiPlayerRepository against real MariaDB —
 * player listing, counting, and UUID lookup via vw_player_current view.
 */
#[Group('database')]
class ApiPlayerRepositoryTest extends DatabaseTestCase
{
    private ApiPlayerRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new ApiPlayerRepository($this->db);
    }

    // ── getPlayers ──────────────────────────────────────────────

    public function testGetPlayersReturnsResults(): void
    {
        $paginator = new Paginator(
            ['page' => '1', 'per_page' => '10'],
            'name',
            ['name', 'pid'],
        );

        $players = $this->repo->getPlayers($paginator);

        self::assertNotSame([], $players);
        self::assertLessThanOrEqual(10, count($players));
    }

    public function testGetPlayersRowHasExpectedStructure(): void
    {
        $paginator = new Paginator(
            ['page' => '1', 'per_page' => '1'],
            'name',
            ['name'],
        );

        $players = $this->repo->getPlayers($paginator);

        self::assertNotSame([], $players);
        $player = $players[0];

        self::assertArrayHasKey('player_uuid', $player);
        self::assertArrayHasKey('pid', $player);
        self::assertArrayHasKey('name', $player);
        self::assertArrayHasKey('position', $player);
        self::assertArrayHasKey('age', $player);
        self::assertArrayHasKey('current_salary', $player);
    }

    public function testGetPlayersFilterByPosition(): void
    {
        $this->insertTestPlayer(200000080, 'DB Test PG Player', [
            'pos' => 'PG',
            'stats_gm' => 10,
        ]);

        $paginator = new Paginator(
            ['page' => '1', 'per_page' => '100'],
            'name',
            ['name'],
        );

        $players = $this->repo->getPlayers($paginator, ['position' => 'PG']);

        self::assertNotSame([], $players);
        foreach ($players as $player) {
            self::assertSame('PG', $player['position']);
        }
    }

    public function testGetPlayersFilterBySearch(): void
    {
        $this->insertTestPlayer(200000081, 'DB UniqueSearchName Batch7', [
            'stats_gm' => 5,
        ]);

        $paginator = new Paginator(
            ['page' => '1', 'per_page' => '100'],
            'name',
            ['name'],
        );

        $players = $this->repo->getPlayers($paginator, ['search' => 'UniqueSearchName']);

        self::assertNotSame([], $players);
        $names = array_column($players, 'name');
        self::assertContains('DB UniqueSearchName Batch7', $names);
    }

    public function testGetPlayersBreaksNameTiesByPidAcrossPages(): void
    {
        // Higher pid inserted first so insertion order disagrees with pid order.
        $this->insertTestPlayer(200000391, 'DB TieTwin1390', ['stats_gm' => 5]);
        $this->insertTestPlayer(200000390, 'DB TieTwin1390', ['stats_gm' => 5]);

        $pageOne = $this->repo->getPlayers(
            new Paginator(['page' => '1', 'per_page' => '1'], 'name', ['name']),
            ['search' => 'TieTwin1390'],
        );
        $pageTwo = $this->repo->getPlayers(
            new Paginator(['page' => '2', 'per_page' => '1'], 'name', ['name']),
            ['search' => 'TieTwin1390'],
        );

        self::assertCount(1, $pageOne);
        self::assertCount(1, $pageTwo);
        // @phpstan-ignore cast.useless (production type is int; the test DB path can return a string)
        self::assertSame(200000390, (int) $pageOne[0]['pid']);
        // @phpstan-ignore cast.useless (production type is int; the test DB path can return a string)
        self::assertSame(200000391, (int) $pageTwo[0]['pid']);
    }

    // ── countPlayers ────────────────────────────────────────────

    public function testCountPlayersReturnsPositiveCount(): void
    {
        $count = $this->repo->countPlayers();

        self::assertGreaterThan(0, $count);
    }

    public function testCountPlayersWithPositionFilter(): void
    {
        $allCount = $this->repo->countPlayers();
        $pgCount = $this->repo->countPlayers(['position' => 'PG']);

        self::assertGreaterThan(0, $pgCount);
        self::assertLessThanOrEqual($allCount, $pgCount);
    }

    // ── getAllPlayersForExport ──────────────────────────────────

    public function testGetAllPlayersForExportMasksActiveForTradedPlayer(): void
    {
        $this->insertTestPlayer(200002111, 'DB Test Export Traded', [
            'teamid' => 1,
            'dc_teamid' => 2,
            'dc_can_play_in_game' => 0,
        ]);

        $row = $this->findExportRow(200002111);

        self::assertSame(1, $row['dc_can_play_in_game']);
    }

    public function testGetAllPlayersForExportKeepsActiveForFreshPlayer(): void
    {
        $this->insertTestPlayer(200002112, 'DB Test Export Fresh', [
            'teamid' => 1,
            'dc_teamid' => 1,
            'dc_can_play_in_game' => 0,
        ]);

        $row = $this->findExportRow(200002112);

        self::assertSame(0, $row['dc_can_play_in_game']);
        self::assertArrayNotHasKey('dc_can_play_in_game_masked', $row);
    }

    public function testGetAllPlayersForExportKeepsActiveForRetiredPlayerPastWaivers(): void
    {
        // A retired row past the waivers ordinal keeps its stored flag, as the engine reads it.
        $this->insertTestPlayer(200002113, 'DB Test Export Retired', [
            'teamid' => 0,
            'dc_teamid' => 0,
            'ordinal' => 1000,
            'retired' => 1,
            'dc_can_play_in_game' => 0,
        ]);

        $row = $this->findExportRow(200002113);

        self::assertSame(0, $row['dc_can_play_in_game']);
    }

    /**
     * @return array<string, mixed>
     */
    private function findExportRow(int $pid): array
    {
        foreach ($this->repo->getAllPlayersForExport() as $row) {
            if ($row['pid'] === $pid) {
                return $row;
            }
        }

        self::fail('No export row for pid ' . $pid);
    }

    // ── getPlayerByUuid ─────────────────────────────────────────

    public function testGetPlayerByUuidReturnsPlayer(): void
    {
        $this->insertTestPlayer(200000082, 'DB Test UUID Player', [
            'uuid' => 'batch7-test-uuid-00000082',
        ]);

        $player = $this->repo->getPlayerByUuid('batch7-test-uuid-00000082');

        self::assertNotNull($player);
        self::assertSame('DB Test UUID Player', $player['name']);
        self::assertSame('batch7-test-uuid-00000082', $player['player_uuid']);
    }

    public function testGetPlayerByUuidReturnsNullForUnknownUuid(): void
    {
        $result = $this->repo->getPlayerByUuid('nonexistent-uuid-value');

        self::assertNull($result);
    }
}
