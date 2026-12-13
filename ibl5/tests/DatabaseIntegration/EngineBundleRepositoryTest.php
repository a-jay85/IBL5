<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use EngineBundle\Dto\Player;
use EngineBundle\EngineBundleRepository;
use PlrParser\PlrDepthChartSelector;
use Tests\PlrParser\JsbExportFixtures;

/**
 * Tests EngineBundleRepository against real MariaDB — player, team, and
 * unplayed-game reads for the engine input bundle. Self-inserts fixtures
 * (transaction-rolled-back per test) so assertions don't depend on seed data.
 */
#[Group('database')]
class EngineBundleRepositoryTest extends DatabaseTestCase
{
    /** Non-default dc_* values, so a masked field always differs from the stored one. */
    private const STORED_CHART = [
        'dc_minutes' => 31,
        'dc_pg_depth' => 1,
        'dc_sg_depth' => 2,
        'dc_sf_depth' => 3,
        'dc_pf_depth' => 4,
        'dc_c_depth' => 5,
        'dc_can_play_in_game' => 0,
        'dc_of' => 1,
        'dc_df' => 2,
        'dc_oi' => 1,
        'dc_di' => 2,
        'dc_bh' => 1,
    ];

    private EngineBundleRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new EngineBundleRepository($this->db);
    }

    /** @return Player|null */
    private function findPlayer(int $pid): ?Player
    {
        foreach ($this->repo->getPlayers() as $player) {
            if ($player->fields['pid'] === $pid) {
                return $player;
            }
        }
        return null;
    }

    // ── getPlayers ───────────────────────────────────────────────────

    public function testGetPlayersReturnsAll45ContractFieldsWithIntTeamid(): void
    {
        $this->insertTestPlayer(200000100, 'Bundle Test Player', [
            'teamid' => 4,
            'dc_teamid' => 4,
            'ordinal' => 50,
            'pos' => 'SF',
            'oo' => 7,
            'r_drive_off' => 6,
            'r_3ga' => 40,
            'dc_minutes' => 34,
            'dc_can_play_in_game' => 1,
            'stamina' => 88,
        ]);

        $player = $this->findPlayer(200000100);
        self::assertNotNull($player, 'inserted player should be returned by getPlayers()');

        // Every contract field present (structural invariant), no extras.
        self::assertSame(Player::FIELDS, array_keys($player->fields));

        // teamid is a native int (column is `teamid`, not `tid`).
        self::assertIsInt($player->fields['teamid']);
        self::assertSame(4, $player->fields['teamid']);
        self::assertSame('Bundle Test Player', $player->fields['name']);
        self::assertSame('SF', $player->fields['pos']);
        self::assertSame(7, $player->fields['oo']);
        self::assertSame(6, $player->fields['r_drive_off']);
        self::assertSame(34, $player->fields['dc_minutes']);
    }

    public function testGetPlayersKeepsFreshDepthChartValues(): void
    {
        $this->insertTestPlayer(200000110, 'Fresh Chart Player', [
            'teamid' => 6,
            'dc_teamid' => 6,
            ...self::STORED_CHART,
        ]);

        $player = $this->findPlayer(200000110);
        self::assertNotNull($player);

        foreach (self::STORED_CHART as $field => $value) {
            self::assertSame($value, $player->fields[$field], $field);
        }
    }

    public function testGetPlayersMasksStaleDepthChartValues(): void
    {
        $this->insertTestPlayer(200000111, 'Stale Chart Player', [
            'teamid' => 4,
            'dc_teamid' => 9,
            ...self::STORED_CHART,
        ]);

        $player = $this->findPlayer(200000111);
        self::assertNotNull($player);

        $stale = [
            'dc_minutes' => 0,
            'dc_pg_depth' => 0,
            'dc_sg_depth' => 0,
            'dc_sf_depth' => 0,
            'dc_pf_depth' => 0,
            'dc_c_depth' => 0,
            'dc_can_play_in_game' => 1,
            'dc_of' => 0,
            'dc_df' => 0,
            'dc_oi' => 0,
            'dc_di' => 0,
            'dc_bh' => 0,
        ];
        foreach ($stale as $field => $value) {
            self::assertSame($value, $player->fields[$field], $field);
        }
    }

    public function testGetPlayersMasksNullDcTeamid(): void
    {
        // No dc_teamid key, so the column keeps its NULL default
        $this->insertTestPlayer(200000112, 'Unstamped Chart Player', [
            'teamid' => 4,
            'dc_minutes' => 30,
            'dc_c_depth' => 1,
        ]);

        $player = $this->findPlayer(200000112);
        self::assertNotNull($player);

        self::assertSame(0, $player->fields['dc_minutes']);
        self::assertSame(0, $player->fields['dc_c_depth']);
    }

    public function testGetPlayersKeepsStalePlayerWithContractFieldsOnly(): void
    {
        $this->insertTestPlayer(200000113, 'Traded Player', [
            'teamid' => 4,
            'dc_teamid' => 9,
            'oo' => 7,
        ]);

        $player = $this->findPlayer(200000113);
        self::assertNotNull($player, 'a stale chart must not drop the player from the bundle');

        self::assertSame(Player::FIELDS, array_keys($player->fields));
        self::assertSame(7, $player->fields['oo']);
    }

    public function testStaleMaskMatchesPlrDepthChartSelectorUnsubmitted(): void
    {
        $this->insertTestPlayer(200000114, 'Selector Parity Player', [
            'teamid' => 4,
            'dc_teamid' => 9,
            ...self::STORED_CHART,
        ]);

        // The fresh pid 1 row makes team 4 charted, so the selector treats the stale row as unsubmitted
        $rows = [
            1 => JsbExportFixtures::chartRow(1, 4, ['dc_teamid' => 4, 'dc_c_depth' => 1]),
            200000114 => JsbExportFixtures::chartRow(200000114, 4, ['dc_teamid' => 9, ...self::STORED_CHART]),
        ];
        $charted = PlrDepthChartSelector::chartedByPid($rows);

        $player = $this->findPlayer(200000114);
        self::assertNotNull($player);

        $dcFields = array_filter(Player::FIELDS, static fn (string $field): bool => str_starts_with($field, 'dc_'));
        self::assertNotSame([], $dcFields);
        foreach ($dcFields as $field) {
            self::assertSame($charted[200000114][$field], $player->fields[$field], $field);
        }
    }

    public function testGetPlayersMasksWaivedRowOnOwnTeam(): void
    {
        $this->insertTestPlayer(200000130, 'Waived Own Team', [
            'teamid' => 4,
            'dc_teamid' => 4,
            'ordinal' => 1000,
            ...self::STORED_CHART,
        ]);

        $player = $this->findPlayer(200000130);
        self::assertNotNull($player);

        $stale = [
            'dc_minutes' => 0,
            'dc_pg_depth' => 0,
            'dc_sg_depth' => 0,
            'dc_sf_depth' => 0,
            'dc_pf_depth' => 0,
            'dc_c_depth' => 0,
            'dc_can_play_in_game' => 1,
            'dc_of' => 0,
            'dc_df' => 0,
            'dc_oi' => 0,
            'dc_di' => 0,
            'dc_bh' => 0,
        ];
        foreach ($stale as $field => $value) {
            self::assertSame($value, $player->fields[$field], $field);
        }
    }

    public function testGetPlayersKeepsFreshChartAtWaiversOrdinalBoundary(): void
    {
        $this->insertTestPlayer(200000131, 'Boundary Ordinal Player', [
            'teamid' => 4,
            'dc_teamid' => 4,
            'ordinal' => 960,
            ...self::STORED_CHART,
        ]);

        $player = $this->findPlayer(200000131);
        self::assertNotNull($player);

        foreach (self::STORED_CHART as $field => $value) {
            self::assertSame($value, $player->fields[$field], $field);
        }
    }

    public function testStaleMaskMatchesSelectorForWaivedRowOnOwnTeam(): void
    {
        $this->insertTestPlayer(200000132, 'Waived Parity Player', [
            'teamid' => 4,
            'dc_teamid' => 4,
            'ordinal' => 1000,
            ...self::STORED_CHART,
        ]);

        // The fresh pid 1 row makes team 4 charted, so the selector treats the waived row as unsubmitted
        $rows = [
            1 => JsbExportFixtures::chartRow(1, 4, ['dc_teamid' => 4, 'dc_c_depth' => 1]),
            200000132 => JsbExportFixtures::chartRow(200000132, 4, ['dc_teamid' => 4, 'ordinal' => 1000, ...self::STORED_CHART]),
        ];
        $charted = PlrDepthChartSelector::chartedByPid($rows);

        $player = $this->findPlayer(200000132);
        self::assertNotNull($player);

        $dcFields = array_filter(Player::FIELDS, static fn (string $field): bool => str_starts_with($field, 'dc_'));
        self::assertNotSame([], $dcFields);
        foreach ($dcFields as $field) {
            self::assertSame($charted[200000132][$field], $player->fields[$field], $field);
        }
    }

    public function testRetiredRowInsideBundleRangeReadsStaleValues(): void
    {
        // Own team, so the ordinal term alone makes the row stale. The bundle has no
        // retired guard, unlike StaleDepthChartSql::MASKED_CAN_PLAY.
        $this->insertTestPlayer(200000001, 'Retired Bundle Player', [
            'teamid' => 4,
            'dc_teamid' => 4,
            'retired' => 1,
            'ordinal' => \League\JsbConstants::WAIVERS_ORDINAL + 41,
            'dc_can_play_in_game' => 0,
            'dc_minutes' => 30,
            'dc_pg_depth' => 1,
        ]);

        $player = $this->findPlayer(200000001);
        self::assertNotNull($player);

        self::assertSame(1, $player->fields['dc_can_play_in_game']);
        self::assertSame(0, $player->fields['dc_minutes']);
        self::assertSame(0, $player->fields['dc_pg_depth']);
    }

    public function testGetPlayersExcludesHighOrdinals(): void
    {
        $this->insertTestPlayer(200000101, 'High Ordinal', ['ordinal' => 1500]);
        self::assertNull($this->findPlayer(200000101), 'ordinal > 1440 must be excluded');
    }

    public function testGetPlayersNeverIncludesPidZero(): void
    {
        foreach ($this->repo->getPlayers() as $player) {
            self::assertNotSame(0, $player->fields['pid']);
        }
    }

    // ── getUnplayedGames ─────────────────────────────────────────────

    public function testGetUnplayedGamesReturnsOnlyUnplayedForYear(): void
    {
        // Two unplayed (scores 0/0) + one played (scores > 0) in an isolated year.
        $this->insertScheduleRow(2099, '2099-01-10', 2, 0, 1, 0);
        $this->insertScheduleRow(2099, '2099-02-20', 4, 0, 3, 0);
        $this->insertScheduleRow(2099, '2099-03-30', 6, 110, 5, 99); // played → excluded

        $games = $this->repo->getUnplayedGames(2099);

        self::assertCount(2, $games);
        // Ordered by game_date; verify the home/visitor/date mapping.
        self::assertSame('2099-01-10', $games[0]->date);
        self::assertSame(1, $games[0]->homeTeamId);
        self::assertSame(2, $games[0]->visitorTeamId);
        self::assertSame(3, $games[1]->homeTeamId);
    }

    public function testGetUnplayedGamesEmptyWhenNoneUnplayed(): void
    {
        $this->insertScheduleRow(2098, '2098-01-10', 2, 101, 1, 95); // played only
        self::assertSame([], $this->repo->getUnplayedGames(2098));
    }

    public function testGetUnplayedGamesAppliesDateRange(): void
    {
        $this->insertScheduleRow(2097, '2097-01-10', 2, 0, 1, 0);
        $this->insertScheduleRow(2097, '2097-12-10', 4, 0, 3, 0);

        // Range covering only the January game.
        $games = $this->repo->getUnplayedGames(2097, '2097-01-01', '2097-06-30');
        self::assertCount(1, $games);
        self::assertSame('2097-01-10', $games[0]->date);
    }

    /**
     * Security: the date bound is a bound parameter, not interpolated SQL. An
     * injection-style endDate must NOT leak rows (an interpolated `OR '1'='1'`
     * would return both inserted games; a bound literal returns none).
     */
    public function testGetUnplayedGamesDateParamIsBoundNotInterpolated(): void
    {
        $this->insertScheduleRow(2096, '2096-01-10', 2, 0, 1, 0);
        $this->insertScheduleRow(2096, '2096-12-10', 4, 0, 3, 0);

        $games = $this->repo->getUnplayedGames(2096, null, "2096-06-01' OR '1'='1");

        // If the param were interpolated, the always-true OR would return both
        // rows. Binding treats the value as a (non-)date literal → no leak.
        self::assertLessThan(2, count($games));
    }

    // ── getUnplayedGames LIMIT cap ───────────────────────────────────

    public function testGetUnplayedGamesLimitReturnsEarliestN(): void
    {
        // 5 unplayed games across distinct dates in an isolated future year.
        $this->insertScheduleRow(2095, '2095-01-05', 2, 0, 1, 0);
        $this->insertScheduleRow(2095, '2095-01-10', 4, 0, 3, 0);
        $this->insertScheduleRow(2095, '2095-01-15', 6, 0, 5, 0);
        $this->insertScheduleRow(2095, '2095-01-20', 8, 0, 7, 0);
        $this->insertScheduleRow(2095, '2095-01-25', 10, 0, 9, 0);

        $games = $this->repo->getUnplayedGames(2095, null, null, 2, 3);

        // Exactly N, and the earliest 3 by game_date, id (ordering preserved under LIMIT).
        self::assertCount(3, $games);
        self::assertSame('2095-01-05', $games[0]->date);
        self::assertSame('2095-01-10', $games[1]->date);
        self::assertSame('2095-01-15', $games[2]->date);
    }

    public function testGetUnplayedGamesLimitLargerThanAvailableReturnsAll(): void
    {
        $this->insertScheduleRow(2094, '2094-01-05', 2, 0, 1, 0);
        $this->insertScheduleRow(2094, '2094-01-10', 4, 0, 3, 0);
        $this->insertScheduleRow(2094, '2094-01-15', 6, 0, 5, 0);
        $this->insertScheduleRow(2094, '2094-01-20', 8, 0, 7, 0);
        $this->insertScheduleRow(2094, '2094-01-25', 10, 0, 9, 0);

        self::assertCount(5, $this->repo->getUnplayedGames(2094, null, null, 2, 50));
    }

    public function testGetUnplayedGamesNullLimitReturnsAll(): void
    {
        // Negative: limit omitted/null ⇒ unlimited behavior preserved.
        $this->insertScheduleRow(2093, '2093-01-05', 2, 0, 1, 0);
        $this->insertScheduleRow(2093, '2093-01-10', 4, 0, 3, 0);
        $this->insertScheduleRow(2093, '2093-01-15', 6, 0, 5, 0);
        $this->insertScheduleRow(2093, '2093-01-20', 8, 0, 7, 0);
        $this->insertScheduleRow(2093, '2093-01-25', 10, 0, 9, 0);

        self::assertCount(5, $this->repo->getUnplayedGames(2093));
        self::assertCount(5, $this->repo->getUnplayedGames(2093, null, null, 2, null));
    }

    // ── getTeams ─────────────────────────────────────────────────────

    public function testGetTeamsConcatenatesCityAndName(): void
    {
        $teams = $this->repo->getTeams();
        self::assertNotSame([], $teams, 'seed provides real teams 1..28');

        // Cross-check the CONCAT against a direct column read (seed-independent).
        $first = $teams[0];
        $stmt = $this->db->prepare('SELECT team_city, team_name FROM `ibl_team_info` WHERE teamid = ?');
        self::assertNotFalse($stmt);
        $teamid = $first->teamid; // bind_param binds by reference; readonly props can't be bound directly
        $stmt->bind_param('i', $teamid);
        $stmt->execute();
        /** @var array{team_city: string, team_name: string}|null $row */
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        self::assertNotNull($row);

        self::assertSame($row['team_city'] . ' ' . $row['team_name'], $first->name);

        // Real-team range only (Free Agents teamid 0 excluded).
        foreach ($teams as $team) {
            self::assertGreaterThanOrEqual(1, $team->teamid);
            self::assertLessThanOrEqual(28, $team->teamid);
        }
    }
}
