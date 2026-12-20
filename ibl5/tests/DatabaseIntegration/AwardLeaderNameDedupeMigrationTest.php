<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

/**
 * Runs the shipped *_award_leader_name_dedupe.sql migration against real MariaDB.
 */
#[Group('database')]
class AwardLeaderNameDedupeMigrationTest extends DatabaseTestCase
{
    private const SPOT = 'Scoring Leader (1st)';
    private const OTHER_SPOT = 'Steals Leader (3rd)';
    private const NON_LEADER = 'Most Valuable Player';

    protected function setUp(): void
    {
        parent::setUp();

        $players = [
            990001 => 'Zebulon Quartermaine',
            990002 => "Ozzie O'Quinlan",
            990003 => 'Wendell Brisco',
            990004 => 'Wendell Brisco (I)',
            990005 => 'Maximilian Abcdefgh',
            990006 => 'Maximilian Abcdefgz',
            990007 => 'Rodrigo Fontaine',
            990008 => 'Rodrigo Fontaineau',
        ];
        foreach ($players as $pid => $name) {
            $this->insertTestPlayer($pid, $name);
        }
    }

    public function testCutOffCopyDeletedWhenFullNameTwinExists(): void
    {
        $this->insertAwardRow('Zebulon Quarterm', self::SPOT, 2091);
        $this->insertAwardRow('Zebulon Quartermaine', self::SPOT, 2091);

        $this->runMigration();

        self::assertSame(['Zebulon Quartermaine'], $this->namesAt(2091, self::SPOT));
    }

    public function testApostropheLessCopyDeletedWhenApostropheTwinExists(): void
    {
        $this->insertAwardRow('Ozzie OQuinlan', self::SPOT, 2091);
        $this->insertAwardRow("Ozzie O'Quinlan", self::SPOT, 2091);

        $this->runMigration();

        self::assertSame(["Ozzie O'Quinlan"], $this->namesAt(2091, self::SPOT));
    }

    public function testSuffixlessCopyDeletedWhenBareNamePlayerInactiveThatYear(): void
    {
        $this->insertHistRow(990003, 'Wendell Brisco', 2096);
        $this->insertHistRow(990004, 'Wendell Brisco (I)', 2091);
        $this->insertAwardRow('Wendell Brisco', self::SPOT, 2091);
        $this->insertAwardRow('Wendell Brisco (I)', self::SPOT, 2091);

        $this->runMigration();

        self::assertSame(['Wendell Brisco (I)'], $this->namesAt(2091, self::SPOT));
    }

    public function testSuffixlessRowKeptWhenBareNamePlayerActiveThatYear(): void
    {
        $this->insertHistRow(990003, 'Wendell Brisco', 2092);
        $this->insertHistRow(990004, 'Wendell Brisco (I)', 2092);
        $this->insertAwardRow('Wendell Brisco', self::SPOT, 2092);
        $this->insertAwardRow('Wendell Brisco (I)', self::SPOT, 2092);

        $this->runMigration();

        self::assertSame(['Wendell Brisco', 'Wendell Brisco (I)'], $this->namesAt(2092, self::SPOT));
    }

    public function testCutOffRowWithoutTwinRenamedToUniquePrefixMatch(): void
    {
        $this->insertAwardRow('Zebulon Quarterm', self::OTHER_SPOT, 2093);

        $this->runMigration();

        self::assertSame(['Zebulon Quartermaine'], $this->namesAt(2093, self::OTHER_SPOT));
    }

    public function testApostropheLessRowWithoutTwinRenamed(): void
    {
        $this->insertAwardRow('Ozzie OQuinlan', self::SPOT, 2091);

        $this->runMigration();

        self::assertSame(["Ozzie O'Quinlan"], $this->namesAt(2091, self::SPOT));
    }

    public function testSuffixlessRowWithoutTwinRenamedWhenOnlySuffixPlayerActive(): void
    {
        $this->insertHistRow(990003, 'Wendell Brisco', 2096);
        $this->insertHistRow(990004, 'Wendell Brisco (I)', 2091);
        $this->insertAwardRow('Wendell Brisco', self::SPOT, 2091);
        $this->insertAwardRow('Wendell Brisco', self::SPOT, 2096);

        $this->runMigration();

        self::assertSame(['Wendell Brisco (I)'], $this->namesAt(2091, self::SPOT));
        self::assertSame(['Wendell Brisco'], $this->namesAt(2096, self::SPOT));
    }

    public function testCutOffRowWithAmbiguousPrefixLeftUnchanged(): void
    {
        $this->insertAwardRow('Maximilian Abcde', self::SPOT, 2091);

        $this->runMigration();

        self::assertSame(['Maximilian Abcde'], $this->namesAt(2091, self::SPOT));
    }

    public function testExactPlayerNameRowsAtSameSpotBothKept(): void
    {
        $this->insertAwardRow('Rodrigo Fontaine', self::SPOT, 2091);
        $this->insertAwardRow('Rodrigo Fontaineau', self::SPOT, 2091);
        $this->insertAwardRow('Rodrigo Fontaine', self::OTHER_SPOT, 2093);

        $this->runMigration();

        self::assertSame(['Rodrigo Fontaine', 'Rodrigo Fontaineau'], $this->namesAt(2091, self::SPOT));
        self::assertSame(['Rodrigo Fontaine'], $this->namesAt(2093, self::OTHER_SPOT));
    }

    public function testNonLeaderAwardRowsUntouched(): void
    {
        $this->insertAwardRow('Zebulon Quarterm', self::NON_LEADER, 2091);
        $this->insertAwardRow('Zebulon Quartermaine', self::NON_LEADER, 2091);
        $this->insertAwardRow('Zebulon Quarterm', self::NON_LEADER, 2092);

        $this->runMigration();

        self::assertSame(['Zebulon Quarterm', 'Zebulon Quartermaine'], $this->namesAt(2091, self::NON_LEADER));
        self::assertSame(['Zebulon Quarterm'], $this->namesAt(2092, self::NON_LEADER));
    }

    public function testMigrationIsIdempotent(): void
    {
        $this->insertHistRow(990003, 'Wendell Brisco', 2096);
        $this->insertHistRow(990004, 'Wendell Brisco (I)', 2094);
        $this->insertAwardRow('Zebulon Quarterm', self::SPOT, 2091);
        $this->insertAwardRow('Zebulon Quartermaine', self::SPOT, 2091);
        $this->insertAwardRow('Zebulon Quarterm', self::OTHER_SPOT, 2093);
        $this->insertAwardRow('Wendell Brisco', self::SPOT, 2094);
        $this->insertAwardRow('Wendell Brisco (I)', self::SPOT, 2094);

        $this->runMigration();
        $first = $this->fixtureSpots();

        self::assertSame(0, $this->runMigration());
        self::assertSame($first, $this->fixtureSpots());
        self::assertSame(
            [['Zebulon Quartermaine'], ['Zebulon Quartermaine'], ['Wendell Brisco (I)']],
            $first
        );
    }

    /** @return list<list<string>> */
    private function fixtureSpots(): array
    {
        return [
            $this->namesAt(2091, self::SPOT),
            $this->namesAt(2093, self::OTHER_SPOT),
            $this->namesAt(2094, self::SPOT),
        ];
    }

    private function runMigration(): int
    {
        $files = glob(__DIR__ . '/../../migrations/*_award_leader_name_dedupe.sql');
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

    /** @return list<string> */
    private function namesAt(int $year, string $award): array
    {
        $stmt = $this->db->prepare('SELECT name FROM ibl_awards WHERE year = ? AND award = ? ORDER BY name');
        self::assertNotFalse($stmt);
        $stmt->bind_param('is', $year, $award);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);

        $names = [];
        foreach ($result->fetch_all(MYSQLI_ASSOC) as $row) {
            self::assertIsString($row['name']);
            $names[] = $row['name'];
        }
        $stmt->close();

        return $names;
    }
}
