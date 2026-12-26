<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use League\LeagueContext;
use PHPUnit\Framework\Attributes\Group;

use Waivers\WaiversRepository;
use Waivers\WaiverSignOutcome;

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

    protected function tearDown(): void
    {
        \Database\BaseMysqliRepository::clearSharedLeagueContext();
        parent::tearDown();
    }

    private function useOlympicsContext(): void
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn(true);
        \Database\BaseMysqliRepository::setSharedLeagueContext($context);
    }

    public function testDropPlayerToWaiversTargetsIblTableInOlympicsContext(): void
    {
        $twin = $this->seedOlympicsTwin(1);
        $this->useOlympicsContext();

        $result = $this->repo->dropPlayerToWaivers(1, 1, $this->seasonStub(), 1700000000);

        self::assertTrue($result);
        $row = $this->fetchGuardedRow(1);
        self::assertSame(1000, $row['ordinal']);
        self::assertSame(1700000000, $row['droptime']);
        self::assertSame($twin, $this->fetchOlympicsTwin(1));
    }

    public function testSignPlayerFromWaiversTargetsIblTableInOlympicsContext(): void
    {
        $twin = $this->seedOlympicsTwin(2);
        $this->useOlympicsContext();

        $result = $this->repo->signPlayerFromWaivers(
            2,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => false, 'salary' => 500],
            $this->seasonStub()
        );

        self::assertSame(WaiverSignOutcome::Signed, $result);
        self::assertSame(2, $this->fetchGuardedRow(2)['teamid']);
        self::assertSame($twin, $this->fetchOlympicsTwin(2));
    }

    public function testIsPlayerDroppableByTeamReadsIblTableInOlympicsContext(): void
    {
        self::assertTrue($this->repo->isPlayerDroppableByTeam(1, 1, $this->seasonStub()));
        $this->db->query("DELETE FROM ibl_olympics_plr WHERE pid = 1");
        $this->useOlympicsContext();

        self::assertTrue($this->repo->isPlayerDroppableByTeam(1, 1, $this->seasonStub()));
    }

    public function testIsPlayerSignableReadsIblTableInOlympicsContext(): void
    {
        self::assertTrue($this->repo->isPlayerSignable(2, $this->seasonStub()));
        $this->db->query("DELETE FROM ibl_olympics_plr WHERE pid = 2");
        $this->useOlympicsContext();

        self::assertTrue($this->repo->isPlayerSignable(2, $this->seasonStub()));
    }

    /**
     * Same pid as the IBL player, different name. A write that lands here
     * instead of in ibl_plr shows up as a changed snapshot.
     *
     * @return array<string, mixed>
     */
    private function seedOlympicsTwin(int $pid): array
    {
        $this->db->query("DELETE FROM ibl_olympics_plr WHERE pid = " . $pid);
        $stmt = $this->db->prepare("INSERT IGNORE INTO ibl_olympics_plr (pid, name) VALUES (?, ?)");
        self::assertNotFalse($stmt);
        $name = 'DB Test Oly Twin ' . $pid;
        $stmt->bind_param('is', $pid, $name);
        $stmt->execute();
        $stmt->close();

        return $this->fetchOlympicsTwin($pid);
    }

    /**
     * @return array<string, mixed>
     */
    private function fetchOlympicsTwin(int $pid): array
    {
        $stmt = $this->db->prepare("SELECT * FROM ibl_olympics_plr WHERE pid = ?");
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

    public function testDropPlayerToWaiversUpdatesRow(): void
    {
        $timestamp = 1700000000;
        $result = $this->repo->dropPlayerToWaivers(1, 1, $this->seasonStub(), $timestamp);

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

    public function testDropPlayerToWaiversClearsFaSigningFlag(): void
    {
        $this->db->query("UPDATE ibl_plr SET fa_signing_flag = 1 WHERE pid = 1");

        $result = $this->repo->dropPlayerToWaivers(1, 1, $this->seasonStub(), 1700000000);

        self::assertTrue($result);

        $stmt = $this->db->prepare("SELECT ordinal, fa_signing_flag FROM ibl_plr WHERE pid = ?");
        self::assertNotFalse($stmt);
        $pid = 1;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(1000, $row['ordinal']);
        self::assertSame(0, $row['fa_signing_flag']);
    }

    public function testDropPlayerToWaiversReturnsFalseForUnknownPlayer(): void
    {
        $result = $this->repo->dropPlayerToWaivers(99999, 1, $this->seasonStub(), time());

        self::assertFalse($result);
    }

    public function testSignPlayerFromWaiversUpdatesRow(): void
    {
        // Seed player 2 is already waived; sign them to Sharks (teamid=2)
        $result = $this->repo->signPlayerFromWaivers(
            2,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => false, 'salary' => 500],
            $this->seasonStub()
        );

        self::assertSame(WaiverSignOutcome::Signed, $result);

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

        $stmt = $this->db->prepare("UPDATE ibl_plr SET bird = 3 WHERE pid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $stmt->close();

        // Drop to waivers first
        $this->repo->dropPlayerToWaivers($pid, 1, $this->seasonStub(), 1700000000);

        // Sign with existing contract
        $result = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => true, 'salary' => 500],
            $this->seasonStub()
        );

        self::assertSame(WaiverSignOutcome::Signed, $result);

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
        // Bird years kept with the contract
        self::assertSame(3, $row['bird']);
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

        $result = $this->repo->dropPlayerToWaivers($pid, 3, $this->seasonStub(), 1700000000);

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
            ['hasExistingContract' => false, 'salary' => 500],
            $this->seasonStub()
        );

        self::assertSame(WaiverSignOutcome::Signed, $result);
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
            ['hasExistingContract' => true, 'salary' => 500],
            $this->seasonStub()
        );

        self::assertSame(WaiverSignOutcome::Signed, $result);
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

    public function testDropRefusesPlayerOnAnotherTeam(): void
    {
        $pid = 200000001;
        $this->insertTestPlayer($pid, 'DB Test Other Drop', [
            'teamid' => 1, 'ordinal' => 100, 'droptime' => 0, 'dc_teamid' => 1,
        ]);
        $before = $this->fetchGuardedRow($pid);

        $result = $this->repo->dropPlayerToWaivers($pid, 2, $this->seasonStub(), 1700000000);

        self::assertFalse($result);
        $after = $this->fetchGuardedRow($pid);
        self::assertSame(100, $after['ordinal']);
        self::assertSame($before['droptime'], $after['droptime']);
        self::assertSame(1, $after['dc_teamid']);
    }

    public function testDropRefusesAlreadyWaivedPlayer(): void
    {
        $pid = 200000002;
        $this->insertTestPlayer($pid, 'DB Test Waived Twice', [
            'teamid' => 1, 'ordinal' => 1000, 'droptime' => 1600000000,
        ]);

        $result = $this->repo->dropPlayerToWaivers($pid, 1, $this->seasonStub(), 1700000000);

        self::assertFalse($result);
        self::assertSame(1600000000, $this->fetchGuardedRow($pid)['droptime']);
    }

    public function testDropAcceptsOwnRosteredPlayer(): void
    {
        $pid = 200000003;
        $this->insertTestPlayer($pid, 'DB Test Own Drop', ['teamid' => 1, 'ordinal' => 100, 'droptime' => 0]);

        $result = $this->repo->dropPlayerToWaivers($pid, 1, $this->seasonStub(), 1700000000);

        self::assertTrue($result);
        $row = $this->fetchGuardedRow($pid);
        self::assertSame(1000, $row['ordinal']);
        self::assertSame(1700000000, $row['droptime']);
    }

    public function testInSeasonSignRefusesRosteredPlayer(): void
    {
        $pid = 200000004;
        $this->insertTestPlayer($pid, 'DB Test Poach', ['teamid' => 1, 'ordinal' => 100, 'salary_yr1' => 500]);

        $result = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => false, 'salary' => 35],
            $this->seasonStub()
        );

        self::assertSame(WaiverSignOutcome::NotEligible, $result);
        $row = $this->fetchGuardedRow($pid);
        self::assertSame(1, $row['teamid']);
        self::assertSame(500, $row['salary_yr1']);
    }

    public function testInSeasonSecondSignOfSamePlayerRefused(): void
    {
        $pid = 200000005;
        $this->insertTestPlayer($pid, 'DB Test Double Sign', ['teamid' => 2, 'ordinal' => 1000]);
        $contract = ['hasExistingContract' => false, 'salary' => 35];

        $first = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Metros', 'teamid' => 1],
            $contract,
            $this->seasonStub()
        );
        $second = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Sharks', 'teamid' => 2],
            $contract,
            $this->seasonStub()
        );

        self::assertSame(WaiverSignOutcome::Signed, $first);
        self::assertSame(WaiverSignOutcome::NotEligible, $second);
        self::assertSame(1, $this->fetchGuardedRow($pid)['teamid']);
    }

    public function testInSeasonExistingContractSignRefusesRosteredPlayer(): void
    {
        $pid = 200000006;
        $this->insertTestPlayer($pid, 'DB Test Keep Poach', ['teamid' => 1, 'ordinal' => 100]);

        $result = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => true, 'salary' => 1500],
            $this->seasonStub()
        );

        self::assertSame(WaiverSignOutcome::NotEligible, $result);
        $row = $this->fetchGuardedRow($pid);
        self::assertSame(1, $row['teamid']);
        self::assertSame(100, $row['ordinal']);
    }

    public function testOffseasonSignRefusesPlayerWithNextSeasonSalary(): void
    {
        $pid = 200000007;
        // Roster ordinal: a waived player (ordinal > 960) is claimable even under contract.
        $this->insertTestPlayer($pid, 'DB Test Under Contract', [
            'teamid' => 1, 'ordinal' => 100, 'cy' => 1, 'salary_yr2' => 500,
        ]);

        $result = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Sharks', 'teamid' => 2],
            ['hasExistingContract' => false, 'salary' => 35],
            $this->seasonStub(true)
        );

        self::assertSame(WaiverSignOutcome::NotEligible, $result);
        self::assertSame(1, $this->fetchGuardedRow($pid)['teamid']);
    }

    public function testOffseasonSecondSignOfFreeAgentRefused(): void
    {
        // The low ordinal makes a wrong in-season rule refuse the first sign.
        $pid = 200000008;
        $this->insertTestPlayer($pid, 'DB Test Offseason FA', [
            'teamid' => 0, 'ordinal' => 100, 'cy' => 0, 'salary_yr1' => 0, 'salary_yr2' => 0,
        ]);
        $contract = ['hasExistingContract' => false, 'salary' => 35];

        $first = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Metros', 'teamid' => 1],
            $contract,
            $this->seasonStub(true)
        );
        $second = $this->repo->signPlayerFromWaivers(
            $pid,
            ['team_name' => 'Sharks', 'teamid' => 2],
            $contract,
            $this->seasonStub(true)
        );

        self::assertSame(WaiverSignOutcome::Signed, $first);
        self::assertSame(WaiverSignOutcome::NotEligible, $second);
        self::assertSame(1, $this->fetchGuardedRow($pid)['teamid']);
    }

    /**
     * @return array<string, mixed>
     */
    private function fetchGuardedRow(int $pid): array
    {
        $stmt = $this->db->prepare(
            "SELECT teamid, ordinal, droptime, dc_teamid, salary_yr1 FROM ibl_plr WHERE pid = ?"
        );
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

    private function seasonStub(bool $offseason = false): \Season\Season
    {
        $season = self::createStub(\Season\Season::class);
        $season->method('isOffseasonPhase')->willReturn($offseason);

        return $season;
    }
}
