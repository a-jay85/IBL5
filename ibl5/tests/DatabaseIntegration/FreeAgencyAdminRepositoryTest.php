<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use FreeAgency\Admin\FreeAgencyAdminRepository;

/**
 * Tests FreeAgencyAdminRepository against real MariaDB — offers, demands,
 * contract updates, MLE/LLE marking, news stories, and offer clearing.
 */
#[Group('database')]
class FreeAgencyAdminRepositoryTest extends DatabaseTestCase
{
    private FreeAgencyAdminRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new FreeAgencyAdminRepository($this->db);
    }

    // ── getAllOffersWithBirdYears ────────────────────────────────

    public function testGetAllOffersWithBirdYearsReturnsJoinedData(): void
    {
        $this->insertTestPlayer(200060001, 'FA Offer Player', ['teamid' => 0, 'bird' => 5]);
        $this->insertFaOfferRow(200060001, 1, 'FA Offer Player', 'Metros');

        $results = $this->repo->getAllOffersWithBirdYears();

        self::assertNotSame([], $results);

        // Find our test row
        $found = null;
        foreach ($results as $row) {
            if ($row['pid'] === 200060001) {
                $found = $row;
                break;
            }
        }

        self::assertNotNull($found);
        self::assertSame(5, $found['bird']);
        self::assertSame(1500, $found['offer1']);
        self::assertSame('Metros', $found['team']);
    }

    public function testGetAllOffersWithBirdYearsReturnsEmptyAfterClearing(): void
    {
        // Insert an offer so clearAllOffers has something to delete
        $this->insertTestPlayer(200060008, 'FA Empty Test', ['teamid' => 0, 'bird' => 2]);
        $this->insertFaOfferRow(200060008, 1, 'FA Empty Test', 'Metros');

        $this->repo->clearAllOffers();

        $results = $this->repo->getAllOffersWithBirdYears();

        self::assertSame([], $results);
    }

    // ── getPlayerDemandsBatch ───────────────────────────────────

    public function testGetPlayerDemandsBatchReturnsMapKeyedByPid(): void
    {
        $this->insertTestPlayer(200060003, 'FA Batch P1');
        $this->insertTestPlayer(200060004, 'FA Batch P2');
        $this->insertDemandRow('FA Batch P1', 200060003, ['dem1' => 3000]);
        $this->insertDemandRow('FA Batch P2', 200060004, ['dem1' => 4000]);

        $result = $this->repo->getPlayerDemandsBatch([200060003, 200060004]);

        self::assertCount(2, $result);
        self::assertArrayHasKey(200060003, $result);
        self::assertArrayHasKey(200060004, $result);
        self::assertSame(3000, $result[200060003]['dem1']);
        self::assertSame(4000, $result[200060004]['dem1']);
    }

    public function testGetPlayerDemandsBatchReturnsEmptyForEmptyInput(): void
    {
        $result = $this->repo->getPlayerDemandsBatch([]);

        self::assertSame([], $result);
    }

    // ── updatePlayerContract ────────────────────────────────────

    public function testUpdatePlayerContractSetsFieldsCorrectly(): void
    {
        $this->insertTestPlayer(200060005, 'FA Contract Plyr', ['teamid' => 0, 'cy' => 0, 'cyt' => 0, 'salary_yr1' => 0]);

        $affected = $this->repo->updatePlayerContract(
            200060005,
            1,    // teamid (Metros)
            3,    // offerYears
            1500, // offer1
            1600, // offer2
            1700, // offer3
            0,    // offer4
            0,    // offer5
            0     // offer6
        );

        self::assertSame(1, $affected);

        $stmt = $this->db->prepare('SELECT cy, cyt, salary_yr1, salary_yr2, salary_yr3, salary_yr4, teamid, fa_signing_flag FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $pid = 200060005;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(0, $row['cy']);
        self::assertSame(3, $row['cyt']);
        self::assertSame(1500, $row['salary_yr1']);
        self::assertSame(1600, $row['salary_yr2']);
        self::assertSame(1700, $row['salary_yr3']);
        self::assertSame(0, $row['salary_yr4']);
        self::assertSame(1, $row['teamid']);
        self::assertSame(1, $row['fa_signing_flag']);
    }

    /**
     * @return array<string, array{int, int}>
     */
    public static function birdAfterSigningProvider(): array
    {
        return [
            'same team keeps Bird years' => [1, 4],
            'other team resets to 0' => [2, 0],
            'no team resets to 0' => [0, 0],
        ];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('birdAfterSigningProvider')]
    public function testUpdatePlayerContractSetsBirdYearsByTeam(int $oldTeamid, int $expectedBird): void
    {
        $this->insertTestPlayer(200060060, 'FA Bird Plyr', ['teamid' => $oldTeamid, 'bird' => 4]);

        $this->repo->updatePlayerContract(200060060, 1, 2, 1500, 1600, 0, 0, 0, 0);

        $result = $this->db->query('SELECT bird, teamid FROM ibl_plr WHERE pid = 200060060');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();

        self::assertNotNull($row);
        self::assertSame($expectedBird, (int) $row['bird']);
        self::assertSame(1, (int) $row['teamid']);
    }

    public function testUpdatePlayerContractClearsDcTeamid(): void
    {
        $this->insertTestPlayer(200060050, 'FA Resign Plyr', ['teamid' => 1, 'ordinal' => 5, 'dc_teamid' => 1]);
        $this->insertTestPlayer(200060051, 'FA Bystander Plyr', ['teamid' => 1, 'ordinal' => 5, 'dc_teamid' => 1]);

        $this->repo->updatePlayerContract(200060050, 1, 3, 1500, 1600, 1700, 0, 0, 0);

        $stmt = $this->db->prepare('SELECT teamid, dc_teamid FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $pid = 200060050;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertNull($row['dc_teamid']);
        self::assertSame(1, $row['teamid']);

        $stmt = $this->db->prepare('SELECT teamid, dc_teamid FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $pid = 200060051;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $bystander = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($bystander);
        self::assertSame(1, $bystander['dc_teamid']);
    }

    // ── markMleUsed / markLleUsed ───────────────────────────────

    public function testMarkMleUsedSetsHasMleToZero(): void
    {
        // Seed has Metros in ibl_team_info — set has_mle=1 first
        $stmt = $this->db->prepare('UPDATE ibl_team_info SET has_mle = 1 WHERE team_name = ?');
        self::assertNotFalse($stmt);
        $team = 'Metros';
        $stmt->bind_param('s', $team);
        $stmt->execute();
        $stmt->close();

        $this->repo->markMleUsed('Metros');

        $stmt = $this->db->prepare('SELECT has_mle FROM ibl_team_info WHERE team_name = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $team);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(0, $row['has_mle']);
    }

    public function testMarkLleUsedSetsHasLleToZero(): void
    {
        // Set has_lle=1 first
        $stmt = $this->db->prepare('UPDATE ibl_team_info SET has_lle = 1 WHERE team_name = ?');
        self::assertNotFalse($stmt);
        $team = 'Metros';
        $stmt->bind_param('s', $team);
        $stmt->execute();
        $stmt->close();

        $this->repo->markLleUsed('Metros');

        $stmt = $this->db->prepare('SELECT has_lle FROM ibl_team_info WHERE team_name = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $team);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(0, $row['has_lle']);
    }

    // ── insertNewsStory (nuke_stories is InnoDB — rolls back) ──

    public function testInsertNewsStoryCreatesRow(): void
    {
        $newsSid = $this->repo->insertNewsStory(
            'B10 FA Signing Test',
            'Home text content',
            'Body text content'
        );

        self::assertGreaterThan(0, $newsSid);

        // Prove the returned sid identifies the row that was just written
        $stmt = $this->db->prepare("SELECT sid, title, hometext, bodytext FROM nuke_stories WHERE sid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $newsSid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row, 'Row must exist for the returned sid');
        self::assertSame('B10 FA Signing Test', $row['title']);
        self::assertSame('Home text content', $row['hometext']);
        self::assertSame('Body text content', $row['bodytext']);
    }

    // ── clearAllOffers ──────────────────────────────────────────

    public function testClearAllOffersDeletesAllRows(): void
    {
        $this->insertTestPlayer(200060006, 'FA Clear P1', ['teamid' => 0]);
        $this->insertTestPlayer(200060007, 'FA Clear P2', ['teamid' => 0]);
        $this->insertFaOfferRow(200060006, 1, 'FA Clear P1', 'Metros');
        $this->insertFaOfferRow(200060007, 2, 'FA Clear P2', 'Stars');

        $this->repo->clearAllOffers();

        $stmt = $this->db->prepare('SELECT COUNT(*) AS total FROM ibl_fa_offers');
        self::assertNotFalse($stmt);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(0, $row['total']);
    }
}
