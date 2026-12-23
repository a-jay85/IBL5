<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

/**
 * Runs the shipped *_awards_pid_backfill.sql migration against real MariaDB.
 */
#[Group('database')]
class AwardsPidBackfillMigrationTest extends DatabaseTestCase
{
    private const AWARD = 'Backfill Test Award';

    public function testBackfillPicksSeasonMatchingPidForSharedName(): void
    {
        $this->insertTestPlayer(990101, 'Backfill Twin');
        $this->insertTestPlayer(990102, 'Backfill Twin');
        $this->insertHistRow(990101, 'Backfill Twin', 2091);
        $this->insertHistRow(990102, 'Backfill Twin', 2095);
        $this->insertAwardRow('Backfill Twin', self::AWARD, 2091);
        $this->insertAwardRow('Backfill Twin', self::AWARD, 2095);

        $this->runMigration();

        self::assertSame(990101, $this->pidAt(2091, 'Backfill Twin'));
        self::assertSame(990102, $this->pidAt(2095, 'Backfill Twin'));
    }

    public function testBackfillUsesSnapshotWhenHistHasNoSeasonRow(): void
    {
        $this->insertTestPlayer(990103, 'Backfill Snapshot');
        $this->insertTestPlayer(990104, 'Backfill Snapshot');
        $this->insertRow('ibl_plr_snapshots', [
            'pid' => 990104,
            'name' => 'Backfill Snapshot',
            'season_year' => 2092,
            'snapshot_phase' => 'end-of-season',
            'source_archive' => 'test',
        ]);
        $this->insertAwardRow('Backfill Snapshot', self::AWARD, 2092);

        $this->runMigration();

        self::assertSame(990104, $this->pidAt(2092, 'Backfill Snapshot'));
    }

    public function testBackfillFallsBackToUniquePlrName(): void
    {
        $this->insertTestPlayer(990105, 'Backfill Unique');
        $this->insertAwardRow('Backfill Unique', self::AWARD, 2091);

        $this->runMigration();

        self::assertSame(990105, $this->pidAt(2091, 'Backfill Unique'));
    }

    public function testBackfillLeavesAmbiguousAndUnknownNamesNull(): void
    {
        $this->insertTestPlayer(990106, 'Backfill No Season');
        $this->insertTestPlayer(990107, 'Backfill No Season');
        $this->insertAwardRow('Backfill No Season', self::AWARD, 2091);

        // Two pids played 2091 under this name, but only one ibl_plr row still holds it.
        $this->insertTestPlayer(990108, 'Backfill Clash');
        $this->insertTestPlayer(990109, 'Backfill Renamed');
        $this->insertHistRow(990108, 'Backfill Clash', 2091);
        $this->insertHistRow(990109, 'Backfill Clash', 2091);
        $this->insertAwardRow('Backfill Clash', self::AWARD, 2091);

        $this->insertAwardRow('Backfill Nobody', self::AWARD, 2091);

        $this->runMigration();

        self::assertNull($this->pidAt(2091, 'Backfill No Season'));
        self::assertNull($this->pidAt(2091, 'Backfill Clash'));
        self::assertNull($this->pidAt(2091, 'Backfill Nobody'));
    }

    public function testBackfillRerunKeepsExistingPid(): void
    {
        $this->insertTestPlayer(990110, 'Backfill Rerun');
        $this->insertTestPlayer(990111, 'Backfill Rerun');
        $this->insertHistRow(990110, 'Backfill Rerun', 2091);
        $this->insertHistRow(990110, 'Backfill Rerun', 2092);
        // The stored pid disagrees with ibl_hist, so an overwrite would show.
        $this->insertAwardRow('Backfill Rerun', self::AWARD, 2091, 990111);
        $this->insertAwardRow('Backfill Rerun', self::AWARD, 2092);

        $this->runMigration();
        self::assertSame(0, $this->runMigration());

        self::assertSame(990111, $this->pidAt(2091, 'Backfill Rerun'));
        self::assertSame(990110, $this->pidAt(2092, 'Backfill Rerun'));
    }

    private function runMigration(): int
    {
        $files = glob(__DIR__ . '/../../migrations/*_awards_pid_backfill.sql');
        self::assertIsArray($files);
        self::assertCount(1, $files);
        // phpunit-hygiene-allow: runs the shipped migration and asserts on the rows it leaves
        $sql = file_get_contents($files[0]);
        self::assertIsString($sql);

        self::assertTrue($this->db->multi_query($sql), $this->db->error);
        $affected = 0;
        do {
            $affected += (int) $this->db->affected_rows;
        } while ($this->db->more_results() && $this->db->next_result());
        self::assertSame(0, $this->db->errno, $this->db->error);

        return $affected;
    }

    private function pidAt(int $year, string $name): ?int
    {
        $award = self::AWARD;
        $stmt = $this->db->prepare('SELECT pid FROM ibl_awards WHERE year = ? AND award = ? AND name = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('iss', $year, $award, $name);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $rows = $result->fetch_all(MYSQLI_ASSOC);
        $stmt->close();
        self::assertCount(1, $rows);
        $pid = $rows[0]['pid'];
        self::assertTrue($pid === null || is_int($pid));

        return $pid;
    }
}
