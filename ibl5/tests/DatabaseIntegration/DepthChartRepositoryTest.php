<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use DepthChart\DepthChartRepository;
use JsbParser\JsbExportRepository;

/**
 * Tests DepthChartRepository against real MariaDB — player roster queries,
 * depth chart column updates, and team history timestamp updates.
 */
#[Group('database')]
class DepthChartRepositoryTest extends DatabaseTestCase
{
    private DepthChartRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new DepthChartRepository($this->db);
    }

    // ── getPlayersOnTeam ────────────────────────────────────────

    public function testGetPlayersOnTeamReturnsActivePlayers(): void
    {
        $this->insertTestPlayer(200080001, 'DC Active P1', ['teamid' => 1, 'retired' => 0, 'ordinal' => 1]);
        $this->insertTestPlayer(200080002, 'DC Active P2', ['teamid' => 1, 'retired' => 0, 'ordinal' => 2]);

        $players = $this->repo->getPlayersOnTeam(1);

        $pids = array_column($players, 'pid');
        self::assertContains(200080001, $pids);
        self::assertContains(200080002, $pids);
    }

    public function testGetPlayersOnTeamExcludesRetiredAndWaiverOrdinal(): void
    {
        // Retired player (retired=1)
        $this->insertTestPlayer(200080003, 'DC Retired', ['teamid' => 1, 'retired' => 1, 'ordinal' => 1]);
        // Waiver-ordinal player (ordinal=999, above WAIVERS_ORDINAL=960)
        $this->insertTestPlayer(200080004, 'DC Waiver Ord', ['teamid' => 1, 'retired' => 0, 'ordinal' => 999]);

        $players = $this->repo->getPlayersOnTeam(1);

        $pids = array_column($players, 'pid');
        self::assertNotContains(200080003, $pids);
        self::assertNotContains(200080004, $pids);
    }

    public function testGetPlayersOnTeamKeepsStoredChartForTradedPlayer(): void
    {
        // The edit page shows stored values so the GM reviews them before saving (backlog#2124).
        $this->insertTestPlayer(200080020, 'DC Traded Stored', [
            'teamid' => 1,
            'dc_teamid' => 2,
            'ordinal' => 100,
            'dc_pg_depth' => 1,
            'dc_can_play_in_game' => 0,
            'dc_minutes' => 30,
        ]);

        $players = $this->repo->getPlayersOnTeam(1);

        $matching = array_values(array_filter(
            $players,
            static fn (array $row): bool => $row['pid'] === 200080020,
        ));
        self::assertCount(1, $matching);
        self::assertSame(1, $matching[0]['dc_pg_depth']);
        self::assertSame(0, $matching[0]['dc_can_play_in_game']);
        self::assertSame(30, $matching[0]['dc_minutes']);
    }

    // ── updatePlayerDepthChart ──────────────────────────────────

    public function testUpdatePlayerDepthChartSetsAllColumns(): void
    {
        $this->insertTestPlayer(200080005, 'DC Update Plyr', ['teamid' => 1]);

        $depthChartValues = [
            'pg' => 3,
            'sg' => 2,
            'sf' => 1,
            'pf' => 0,
            'c' => 0,
            'canPlayInGame' => 1,
            'min' => 32,
            'of' => 0,
            'df' => 0,
            'oi' => 0,
            'di' => 0,
            'bh' => 0,
        ];

        $result = $this->repo->updatePlayerDepthChart(200080005, 1, $depthChartValues);

        self::assertTrue($result);

        $stmt = $this->db->prepare(
            'SELECT dc_pg_depth, dc_sg_depth, dc_sf_depth, dc_pf_depth, dc_c_depth,
                    dc_can_play_in_game, dc_minutes, dc_of, dc_df, dc_oi, dc_di, dc_bh
             FROM ibl_plr WHERE pid = ?'
        );
        self::assertNotFalse($stmt);
        $pid = 200080005;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(3, $row['dc_pg_depth']);
        self::assertSame(2, $row['dc_sg_depth']);
        self::assertSame(1, $row['dc_sf_depth']);
        self::assertSame(0, $row['dc_pf_depth']);
        self::assertSame(0, $row['dc_c_depth']);
        self::assertSame(1, $row['dc_can_play_in_game']);
        self::assertSame(32, $row['dc_minutes']);
        // Role columns are hardcoded to 0 in the SQL
        self::assertSame(0, $row['dc_of']);
        self::assertSame(0, $row['dc_df']);
        self::assertSame(0, $row['dc_oi']);
        self::assertSame(0, $row['dc_di']);
        self::assertSame(0, $row['dc_bh']);
    }

    public function testUpdatePlayerDepthChartReturnsTrueOnSuccess(): void
    {
        $this->insertTestPlayer(200080006, 'DC Success Plyr', ['teamid' => 1]);

        $result = $this->repo->updatePlayerDepthChart(200080006, 1, [
            'pg' => 1, 'sg' => 0, 'sf' => 0, 'pf' => 0, 'c' => 0,
            'canPlayInGame' => 1, 'min' => 20,
            'of' => 0, 'df' => 0, 'oi' => 0, 'di' => 0, 'bh' => 0,
        ]);

        self::assertTrue($result);
    }

    public function testUpdatePlayerDepthChartWithMismatchedTeamidLeavesRowUntouched(): void
    {
        $this->insertTestPlayer(200080007, 'DC Victim', ['teamid' => 1, 'dc_pg_depth' => 4, 'dc_minutes' => 33]);
        $values = [
            'pg' => 1, 'sg' => 0, 'sf' => 0, 'pf' => 0, 'c' => 0,
            'canPlayInGame' => 1, 'min' => 5,
            'of' => 0, 'df' => 0, 'oi' => 0, 'di' => 0, 'bh' => 0,
        ];
        $result = $this->repo->updatePlayerDepthChart(200080007, 2, $values);
        $this->assertTrue($result);
        $row = $this->db->query("SELECT dc_pg_depth, dc_minutes FROM ibl_plr WHERE pid = 200080007")->fetch_assoc();
        $this->assertNotNull($row);
        $this->assertEquals(4, $row['dc_pg_depth']);
        $this->assertEquals(33, $row['dc_minutes']);
    }

    // ── updateTeamHistory ───────────────────────────────────────

    public function testUpdateTeamHistoryUpdatesTimestamps(): void
    {
        $result = $this->repo->updateTeamHistory('Metros');

        self::assertTrue($result);

        $stmt = $this->db->prepare('SELECT depth, sim_depth FROM ibl_team_info WHERE team_name = ?');
        self::assertNotFalse($stmt);
        $tn = 'Metros';
        $stmt->bind_param('s', $tn);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        // Timestamps should be within the last 5 seconds
        $now = time();
        $depth = strtotime($row['depth']);
        $simDepth = strtotime($row['sim_depth']);
        self::assertNotFalse($depth);
        self::assertNotFalse($simDepth);
        self::assertLessThanOrEqual(5, $now - $depth);
        self::assertLessThanOrEqual(5, $now - $simDepth);
    }

    public function testGetPlayersOnTeamBreaksOrdinalTiesByPidAscending(): void
    {
        $this->insertTestPlayer(200139302, 'Aaa Tie Two', ['teamid' => 1, 'retired' => 0, 'ordinal' => 7]);
        $this->insertTestPlayer(200139301, 'Aaa Tie One', ['teamid' => 1, 'retired' => 0, 'ordinal' => 7]);
        $this->insertTestPlayer(200139303, 'Aaa Tie Lead', ['teamid' => 1, 'retired' => 0, 'ordinal' => 6]);
        $this->insertTestPlayer(200139304, 'Aaa Tie Gone', ['teamid' => 1, 'retired' => 1, 'ordinal' => 7]);

        $testPids = [200139301, 200139302, 200139303, 200139304];
        $pids = array_values(array_filter(
            array_map('intval', array_column($this->repo->getPlayersOnTeam(1), 'pid')),
            static fn (int $pid): bool => in_array($pid, $testPids, true)
        ));

        self::assertSame([200139303, 200139301, 200139302], $pids);
    }

    // ── dc_teamid provenance ────────────────────────────────────

    public function testPlrTablesCarryDcTeamidColumn(): void
    {
        foreach (['ibl_plr', 'ibl_olympics_plr'] as $table) {
            $stmt = $this->db->prepare(
                "SELECT COUNT(*) AS c FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? AND COLUMN_NAME = 'dc_teamid'"
            );
            self::assertNotFalse($stmt);
            $stmt->bind_param('s', $table);
            $stmt->execute();
            $row = $stmt->get_result()->fetch_assoc();
            $stmt->close();

            self::assertNotNull($row);
            self::assertSame(1, $row['c'], $table . ' must carry dc_teamid');
        }
    }

    public function testUpdatePlayerDepthChartStampsDcTeamid(): void
    {
        $this->insertTestPlayer(200080008, 'DC Stamp Plyr', ['teamid' => 3, 'ordinal' => 1, 'dc_teamid' => null]);

        $result = $this->repo->updatePlayerDepthChart(200080008, 3, [
            'pg' => 1, 'sg' => 0, 'sf' => 0, 'pf' => 0, 'c' => 0,
            'canPlayInGame' => 1, 'min' => 20,
            'of' => 0, 'df' => 0, 'oi' => 0, 'di' => 0, 'bh' => 0,
        ]);

        self::assertTrue($result);
        $row = $this->db->query('SELECT dc_teamid FROM ibl_plr WHERE pid = 200080008')->fetch_assoc();
        self::assertNotNull($row);
        self::assertSame(3, $row['dc_teamid']);

        $charts = (new JsbExportRepository($this->db))->getAllPlayerDepthCharts();
        self::assertSame(3, $charts[200080008]['dc_teamid']);
    }

    public function testUpdatePlayerDepthChartForOtherTeamLeavesDcTeamidUnchanged(): void
    {
        $this->insertTestPlayer(
            200080009,
            'DC Other Team',
            ['teamid' => 3, 'ordinal' => 1, 'dc_minutes' => 33, 'dc_teamid' => null]
        );

        $this->repo->updatePlayerDepthChart(200080009, 5, [
            'pg' => 1, 'sg' => 0, 'sf' => 0, 'pf' => 0, 'c' => 0,
            'canPlayInGame' => 1, 'min' => 5,
            'of' => 0, 'df' => 0, 'oi' => 0, 'di' => 0, 'bh' => 0,
        ]);

        $row = $this->db->query('SELECT dc_teamid, dc_minutes FROM ibl_plr WHERE pid = 200080009')->fetch_assoc();
        self::assertNotNull($row);
        self::assertNull($row['dc_teamid']);
        self::assertSame(33, $row['dc_minutes']);
    }
}
