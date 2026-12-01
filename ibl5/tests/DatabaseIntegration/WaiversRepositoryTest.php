<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use Waivers\WaiversRepository;

/**
 * Tests WaiversRepository write methods against real MariaDB.
 * These are impossible to test with mocked mysqli because $stmt->affected_rows is readonly.
 */
#[Group('database')]
class WaiversRepositoryTest extends DatabaseTestCase
{
    private WaiversRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new WaiversRepository($this->db);
    }

    public function testDropPlayerToWaiversUpdatesRow(): void
    {
        $timestamp = 1700000000;
        $result = $this->repo->dropPlayerToWaivers(1, $timestamp);

        self::assertTrue($result);

        // Verify actual DB state via follow-up SELECT
        $stmt = $this->db->prepare("SELECT ordinal, droptime FROM ibl_plr WHERE pid = ?");
        self::assertNotFalse($stmt);
        $pid = 1;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(1000, $row['ordinal']);
        self::assertSame($timestamp, $row['droptime']);
    }

    public function testDropPlayerToWaiversReturnsFalseForUnknownPlayer(): void
    {
        $result = $this->repo->dropPlayerToWaivers(99999, time());

        self::assertFalse($result);
    }

    public function testSignPlayerFromWaiversUpdatesRow(): void
    {
        // First drop player 2 (free agent) to waivers
        $this->repo->dropPlayerToWaivers(2, 1700000000);

        // Now sign player 2 to Sharks (teamid=2)
        $result = $this->repo->signPlayerFromWaivers(
            2,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => false, 'salary' => 500]
        );

        self::assertTrue($result);

        // Verify DB state
        $stmt = $this->db->prepare("SELECT teamid, ordinal, droptime, salary_yr1, cyt FROM ibl_plr WHERE pid = ?");
        self::assertNotFalse($stmt);
        $pid = 2;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(2, $row['teamid']);
        self::assertSame(800, $row['ordinal']);
        self::assertSame(0, $row['droptime']);
        self::assertSame(500, $row['salary_yr1']);
        self::assertSame(1, $row['cyt']);
    }

    public function testSignPlayerFromWaiversWithExistingContractPreservesContractFields(): void
    {
        $pid = 1;

        // Set known contract fields on the player
        $stmt = $this->db->prepare(
            "UPDATE ibl_plr SET cy = 1, cyt = 3, salary_yr1 = 500, salary_yr2 = 550, salary_yr3 = 600, salary_yr4 = 0, salary_yr5 = 0, salary_yr6 = 0 WHERE pid = ?"
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $stmt->close();

        // Drop to waivers first
        $this->repo->dropPlayerToWaivers($pid, 1700000000);

        // Sign with existing contract
        $result = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => true, 'salary' => 500]
        );

        self::assertTrue($result);

        // Verify DB state: contract fields preserved, roster fields updated
        $stmt = $this->db->prepare(
            "SELECT teamid, ordinal, droptime, bird, cy, cyt, salary_yr1, salary_yr2, salary_yr3 FROM ibl_plr WHERE pid = ?"
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        // Roster fields updated
        self::assertSame(2, $row['teamid']);
        self::assertSame(800, $row['ordinal']);
        self::assertSame(0, $row['droptime']);
        self::assertSame(0, $row['bird']);
        // Contract fields preserved
        self::assertSame(1, $row['cy']);
        self::assertSame(3, $row['cyt']);
        self::assertSame(500, $row['salary_yr1']);
        self::assertSame(550, $row['salary_yr2']);
        self::assertSame(600, $row['salary_yr3']);
    }

    public function testDropPlayerToWaiversClearsDcTeamid(): void
    {
        $pid = 200020810;
        $this->insertTestPlayer($pid, 'DB Test Waive Stamp', ['teamid' => 3, 'ordinal' => 5, 'dc_teamid' => 3]);

        $result = $this->repo->dropPlayerToWaivers($pid, 1700000000);

        self::assertTrue($result);
        $row = $this->fetchRosterStamp($pid);
        self::assertSame(1000, $row['ordinal']);
        self::assertNull($row['dc_teamid']);
    }

    public function testSignPlayerFromWaiversClearsDcTeamid(): void
    {
        // A row that went onto waivers while its old stamp was still set.
        $pid = 200020811;
        $this->insertTestPlayer($pid, 'DB Test Sign Stamp', ['teamid' => 2, 'ordinal' => 1000, 'dc_teamid' => 2]);

        $result = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => false, 'salary' => 500]
        );

        self::assertTrue($result);
        $row = $this->fetchRosterStamp($pid);
        self::assertSame(2, $row['teamid']);
        self::assertSame(800, $row['ordinal']);
        self::assertNull($row['dc_teamid']);
    }

    public function testSignPlayerFromWaiversWithExistingContractClearsDcTeamid(): void
    {
        $pid = 200020812;
        $this->insertTestPlayer($pid, 'DB Test Keep Stamp', ['teamid' => 2, 'ordinal' => 1000, 'dc_teamid' => 2]);

        $result = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => true, 'salary' => 500]
        );

        self::assertTrue($result);
        $row = $this->fetchRosterStamp($pid);
        self::assertSame(2, $row['teamid']);
        self::assertSame(800, $row['ordinal']);
        self::assertNull($row['dc_teamid']);
    }

    /**
     * @return array<string, mixed>
     */
    private function fetchRosterStamp(int $pid): array
    {
        $stmt = $this->db->prepare("SELECT teamid, ordinal, dc_teamid FROM ibl_plr WHERE pid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();
        self::assertIsArray($row);

        return $row;
    }
}
