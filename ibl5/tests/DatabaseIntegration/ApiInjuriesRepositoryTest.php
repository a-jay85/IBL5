<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use Api\Repository\ApiInjuriesRepository;
use PlrParser\PlrDepthChartSelector;

/**
 * Tests ApiInjuriesRepository against real MariaDB —
 * injured player listing with team data from ibl_plr + ibl_team_info.
 */
#[Group('database')]
class ApiInjuriesRepositoryTest extends DatabaseTestCase
{
    private ApiInjuriesRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new ApiInjuriesRepository($this->db);
    }

    public function testGetInjuredPlayersReturnsInjuredPlayersOnly(): void
    {
        // Insert an injured player
        $this->insertTestPlayer(200000070, 'DB Test Injured Player', [
            'injured' => 5,
            'dc_can_play_in_game' => 1,
            'teamid' => 1,
        ]);

        // Insert a healthy player
        $this->insertTestPlayer(200000071, 'DB Test Healthy Player', [
            'injured' => 0,
            'dc_can_play_in_game' => 1,
            'teamid' => 1,
        ]);

        $result = $this->repo->getInjuredPlayers();

        $names = array_column($result, 'name');

        self::assertContains('DB Test Injured Player', $names);
        self::assertNotContains('DB Test Healthy Player', $names);
    }

    public function testGetInjuredPlayersExcludesInactivePlayers(): void
    {
        // Insert injured but inactive player (dc_can_play_in_game = 0)
        $this->insertTestPlayer(200000072, 'DB Test Inactive Injured', [
            'injured' => 3,
            'dc_can_play_in_game' => 0,
            'teamid' => 1,
            'dc_teamid' => 1,
        ]);

        $result = $this->repo->getInjuredPlayers();

        $names = array_column($result, 'name');

        self::assertNotContains('DB Test Inactive Injured', $names);
    }

    public function testGetInjuredPlayersIncludesTeamData(): void
    {
        $this->insertTestPlayer(200000073, 'DB Test Injured With Team', [
            'injured' => 2,
            'dc_can_play_in_game' => 1,
            'teamid' => 1,
        ]);

        $result = $this->repo->getInjuredPlayers();

        $matching = array_filter(
            $result,
            static fn (array $row): bool => $row['name'] === 'DB Test Injured With Team',
        );

        self::assertNotSame([], $matching);
        $player = array_values($matching)[0];

        self::assertArrayHasKey('player_uuid', $player);
        self::assertArrayHasKey('teamid', $player);
        self::assertArrayHasKey('team_uuid', $player);
        self::assertArrayHasKey('team_city', $player);
        self::assertArrayHasKey('team_name', $player);
        self::assertSame(1, $player['teamid']);
    }

    public function testGetInjuredPlayersOrderedByInjurySeverityDesc(): void
    {
        $this->insertTestPlayer(200000074, 'DB Test Mild Injury', [
            'injured' => 1,
            'dc_can_play_in_game' => 1,
            'teamid' => 1,
        ]);

        $this->insertTestPlayer(200000075, 'DB Test Severe Injury', [
            'injured' => 10,
            'dc_can_play_in_game' => 1,
            'teamid' => 1,
        ]);

        $result = $this->repo->getInjuredPlayers();

        $injuries = array_column($result, 'injured');

        // Should be ordered DESC
        for ($i = 1; $i < count($injuries); $i++) {
            self::assertGreaterThanOrEqual($injuries[$i], $injuries[$i - 1]);
        }
    }

    // ── Stale depth chart rows ──────────────────────────────────

    public function testGetInjuredPlayersIncludesTradedInactivePlayer(): void
    {
        $this->insertTestPlayer(200002101, 'DB Test Traded Inactive', [
            'injured' => 3,
            'dc_can_play_in_game' => 0,
            'teamid' => 1,
            'dc_teamid' => 2,
            'ordinal' => 5,
        ]);

        self::assertContains(200002101, $this->listedPids());
        $this->assertListingMatchesSelector(200002101, ['teamid' => 1, 'dc_teamid' => 2, 'ordinal' => 5], 0);
    }

    public function testGetInjuredPlayersIncludesNeverChartedInactivePlayer(): void
    {
        $this->insertTestPlayer(200002102, 'DB Test Uncharted Inactive', [
            'injured' => 3,
            'dc_can_play_in_game' => 0,
            'teamid' => 1,
            'ordinal' => 5,
        ]);

        self::assertContains(200002102, $this->listedPids());
        $this->assertListingMatchesSelector(200002102, ['teamid' => 1, 'dc_teamid' => null, 'ordinal' => 5], 0);
    }

    public function testGetInjuredPlayersIncludesWaivedInactivePlayer(): void
    {
        $this->insertTestPlayer(200002103, 'DB Test Waived Inactive', [
            'injured' => 3,
            'dc_can_play_in_game' => 0,
            'teamid' => 1,
            'dc_teamid' => 1,
            'ordinal' => 961,
        ]);

        self::assertContains(200002103, $this->listedPids());
        $this->assertListingMatchesSelector(200002103, ['teamid' => 1, 'dc_teamid' => 1, 'ordinal' => 961], 0);
    }

    public function testGetInjuredPlayersExcludesRetiredInactivePlayerPastWaivers(): void
    {
        $this->insertTestPlayer(200002106, 'DB Test Retired Inactive', [
            'injured' => 3,
            'dc_can_play_in_game' => 0,
            'teamid' => 0,
            'dc_teamid' => 0,
            'ordinal' => 1000,
            'retired' => 1,
        ]);

        self::assertNotContains(200002106, $this->listedPids());
    }

    public function testGetInjuredPlayersExcludesInactivePlayerAtWaiversOrdinal(): void
    {
        $this->insertTestPlayer(200002104, 'DB Test Boundary Inactive', [
            'injured' => 3,
            'dc_can_play_in_game' => 0,
            'teamid' => 1,
            'dc_teamid' => 1,
            'ordinal' => 960,
        ]);

        self::assertNotContains(200002104, $this->listedPids());
        $this->assertListingMatchesSelector(200002104, ['teamid' => 1, 'dc_teamid' => 1, 'ordinal' => 960], 0);
    }

    public function testGetInjuredPlayersExcludesInactivePlayerWithNullOrdinal(): void
    {
        $pid = 200002105;
        $this->insertTestPlayer($pid, 'DB Test Null Ordinal Inactive', [
            'injured' => 3,
            'dc_can_play_in_game' => 0,
            'teamid' => 1,
            'dc_teamid' => 1,
        ]);

        // insertTestPlayer drops null overrides, so set the NULL ordinal directly
        $stmt = $this->db->prepare('UPDATE ibl_plr SET ordinal = NULL WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        self::assertSame(1, $stmt->affected_rows);
        $stmt->close();

        self::assertNotContains($pid, $this->listedPids());
    }

    // ── Negative path ───────────────────────────────────────────

    public function testGetInjuredPlayersReturnsEmptyWhenNoPlayersInjured(): void
    {
        // Clear all injuries within the rolled-back transaction
        $this->db->query('UPDATE ibl_plr SET injured = 0 WHERE 1=1');

        $result = $this->repo->getInjuredPlayers();

        self::assertSame([], $result);
    }

    // ── Helpers ─────────────────────────────────────────────────

    /**
     * @return list<int>
     */
    private function listedPids(): array
    {
        return array_column($this->repo->getInjuredPlayers(), 'pid');
    }

    /**
     * @param array{teamid: int, dc_teamid: int|null, ordinal: int} $row
     */
    private function selectorIsStale(array $row): bool
    {
        return (new \ReflectionMethod(PlrDepthChartSelector::class, 'isStale'))->invoke(null, $row) === true;
    }

    /**
     * The listing and PlrDepthChartSelector must agree on who the engine plays.
     *
     * @param array{teamid: int, dc_teamid: int|null, ordinal: int} $row
     */
    private function assertListingMatchesSelector(int $pid, array $row, int $canPlay): void
    {
        self::assertSame(
            $this->selectorIsStale($row) || $canPlay === 1,
            in_array($pid, $this->listedPids(), true),
        );
    }
}
