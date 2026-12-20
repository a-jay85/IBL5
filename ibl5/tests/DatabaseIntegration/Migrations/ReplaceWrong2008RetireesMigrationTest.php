<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Migrations;

use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;

/**
 * Coverage for the migration that swaps the wrong 2008 retiree rows for the right ones.
 */
#[Group('database')]
class ReplaceWrong2008RetireesMigrationTest extends DatabaseTestCase
{
    private const WRONG_PIDS = [327, 1250, 2000, 2750, 3301, 3307, 5318];
    private const RIGHT_PIDS = [933, 1230, 1237, 1481, 2450, 2734, 3604];

    protected function setUp(): void
    {
        parent::setUp();

        $this->db->query('DELETE FROM ibl_jsb_retired_players WHERE retirement_year = 2008');
    }

    public function testMigrationReplacesTheSevenWrong2008Rows(): void
    {
        $this->insertRows(2007, self::WRONG_PIDS);
        $this->insertRows(2008, self::WRONG_PIDS);
        $priorYear = $this->rowsFor(2007);

        $this->runMigration();

        self::assertSame(self::RIGHT_PIDS, array_keys($this->rowsFor(2008)));
        foreach ($this->rowsFor(2008) as $jsbPid => $pid) {
            self::assertSame($jsbPid, $pid);
        }
        self::assertSame($priorYear, $this->rowsFor(2007));
    }

    public function testMigrationLeavesUnexpected2008SetUntouched(): void
    {
        $this->insertRows(2008, [327, 1250, 2000, 2750, 3301, 3307, 1230]);

        $this->runMigration();

        self::assertSame([327, 1230, 1250, 2000, 2750, 3301, 3307], array_keys($this->rowsFor(2008)));
    }

    public function testMigrationRemovesWrongRowsWhenRightRowsAlreadyPresent(): void
    {
        $this->insertRows(2008, [...self::WRONG_PIDS, 1230, 933]);

        $this->runMigration();

        self::assertSame(self::RIGHT_PIDS, array_keys($this->rowsFor(2008)));
    }

    public function testMigrationSecondRunChangesNothing(): void
    {
        $this->insertRows(2008, self::WRONG_PIDS);
        $this->runMigration();
        $afterFirst = $this->rowsFor(2008);

        $this->runMigration();

        self::assertSame($afterFirst, $this->rowsFor(2008));
    }

    public function testMigrationOnEmpty2008SetChangesNothing(): void
    {
        $this->runMigration();

        self::assertSame([], $this->rowsFor(2008));
    }

    private function runMigration(): void
    {
        $files = glob(__DIR__ . '/../../../migrations/*_replace_wrong_retiree_rows.sql');
        self::assertIsArray($files);
        self::assertCount(1, $files);
        $sql = file_get_contents($files[0]); // phpunit-hygiene-allow: the test executes the migration SQL against the database
        self::assertIsString($sql);

        self::assertTrue($this->db->multi_query($sql));
        do {
            $result = $this->db->store_result();
            if ($result !== false) {
                $result->free();
            }
        } while ($this->db->more_results() && $this->db->next_result());
        self::assertSame(0, $this->db->errno, $this->db->error);
    }

    /**
     * @param list<int> $jsbPids
     */
    private function insertRows(int $year, array $jsbPids): void
    {
        $stmt = $this->db->prepare(
            'INSERT INTO ibl_jsb_retired_players (jsb_pid, player_name, retirement_year, pid) VALUES (?, ?, ?, ?)'
        );
        self::assertNotFalse($stmt);
        foreach ($jsbPids as $jsbPid) {
            $name = 'Retiree ' . $jsbPid;
            $stmt->bind_param('isii', $jsbPid, $name, $year, $jsbPid);
            self::assertTrue($stmt->execute());
        }
        $stmt->close();
    }

    /**
     * @return array<int, int|null> pid keyed by jsb_pid, in jsb_pid order
     */
    private function rowsFor(int $year): array
    {
        $stmt = $this->db->prepare(
            'SELECT jsb_pid, pid FROM ibl_jsb_retired_players WHERE retirement_year = ? ORDER BY jsb_pid'
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $year);
        self::assertTrue($stmt->execute());
        $result = $stmt->get_result();
        self::assertNotFalse($result);

        $rows = [];
        while (is_array($row = $result->fetch_assoc())) {
            self::assertIsInt($row['jsb_pid']);
            self::assertTrue(is_int($row['pid']) || $row['pid'] === null);
            $rows[$row['jsb_pid']] = $row['pid'];
        }
        $stmt->close();

        return $rows;
    }
}
