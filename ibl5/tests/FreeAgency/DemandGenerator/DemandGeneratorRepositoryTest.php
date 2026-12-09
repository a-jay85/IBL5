<?php

declare(strict_types=1);

namespace Tests\FreeAgency\DemandGenerator;

use FreeAgency\DemandGenerator\DemandGeneratorRepository;
use PHPUnit\Framework\Attributes\Group;

/**
 * Database tests for the FA demands generator repository.
 *
 * @see DemandGeneratorRepository
 */
#[Group('database')]
final class DemandGeneratorRepositoryTest extends \Tests\DatabaseIntegration\DatabaseTestCase
{
    private DemandGeneratorRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new DemandGeneratorRepository($this->db);
    }

    public function testReplaceAllDemandsReplacesEveryRow(): void
    {
        $this->insertTestPlayer(200000001, 'DG Test One');
        $this->insertTestPlayer(200000002, "O'Neal DG Test");

        $written = $this->repo->replaceAllDemands([
            ['pid' => 200000001, 'name' => 'DG Test One', 'dem1' => 101, 'dem2' => 102, 'dem3' => 103, 'dem4' => 104, 'dem5' => 105, 'dem6' => 106],
            ['pid' => 200000002, 'name' => "O'Neal DG Test", 'dem1' => 201, 'dem2' => 202, 'dem3' => 203, 'dem4' => 204, 'dem5' => 205, 'dem6' => 206],
        ]);

        self::assertSame(2, $written);
        self::assertSame(2, $this->countDemands());

        $row = $this->fetchDemandRow(200000002);
        self::assertNotNull($row);
        self::assertSame("O'Neal DG Test", $row['name']);
        self::assertSame(206, $row['dem6']);
    }

    public function testReplaceAllDemandsDeletesRowsMissingFromTheNewSet(): void
    {
        $this->insertTestPlayer(200000001, 'DG Test One');
        $this->insertTestPlayer(200000002, 'DG Stale');
        $this->insertDemandRow('DG Stale', 200000002, ['dem1' => 222]);

        $this->repo->replaceAllDemands([
            ['pid' => 200000001, 'name' => 'DG Test One', 'dem1' => 101, 'dem2' => 102, 'dem3' => 103, 'dem4' => 104, 'dem5' => 105, 'dem6' => 106],
        ]);

        // Mutation guard: dropping the DELETE leaves the stale row in place.
        self::assertNull($this->fetchDemandRow(200000002));
        self::assertSame(1, $this->countDemands());
    }

    public function testReplaceAllDemandsRollsBackOnFailure(): void
    {
        $this->insertTestPlayer(200000001, 'DG Test One');
        $this->insertDemandRow('DG Test One', 200000001, ['dem1' => 111]);

        $countBefore = $this->countDemands();

        $thrown = false;
        try {
            $this->repo->replaceAllDemands([
                ['pid' => 200000001, 'name' => 'DG Test One', 'dem1' => 999, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
                // No ibl_plr row for this pid, so fk_demands_player rejects it.
                ['pid' => 200000999, 'name' => 'DG Ghost', 'dem1' => 1, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
            ]);
        } catch (\Throwable) {
            $thrown = true;
        }

        self::assertTrue($thrown);
        // Mutation guard: calling the closure directly in place of $this->transactional(…) skips the rollback, so the surviving row count check fails.
        self::assertSame($countBefore, $this->countDemands());

        $row = $this->fetchDemandRow(200000001);
        self::assertNotNull($row);
        self::assertSame(111, $row['dem1']);
    }

    public function testGetPoolRatingsExcludesRetiredPlayers(): void
    {
        $this->insertTestPlayer(200000001, 'DG Active', ['r_trans_off' => 7, 'r_fga' => 61]);
        $this->insertTestPlayer(200000003, 'DG Retired', ['retired' => 1]);

        $pool = $this->repo->getPoolRatings();

        $byPid = [];
        foreach ($pool as $entry) {
            $byPid[$entry['pid']] = $entry;
        }

        self::assertArrayHasKey(200000001, $byPid);
        self::assertSame(7, $byPid[200000001]['ratings']['r_trans_off']);
        self::assertSame(61, $byPid[200000001]['ratings']['r_fga']);
        self::assertSame('DG Active', $byPid[200000001]['name']);
        self::assertSame($this->teamName(1), $byPid[200000001]['teamname']);
        self::assertArrayNotHasKey(200000003, $byPid);
    }

    private function teamName(int $teamid): string
    {
        $stmt = $this->db->prepare('SELECT team_name FROM ibl_team_info WHERE teamid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $teamid);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();
        self::assertIsArray($row);
        $name = $row['team_name'] ?? null;
        self::assertIsString($name);
        self::assertNotSame('Free Agent', $name);

        return $name;
    }

    private function countDemands(): int
    {
        $stmt = $this->db->prepare('SELECT COUNT(*) AS cnt FROM ibl_demands');
        self::assertNotFalse($stmt);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();
        self::assertIsArray($row);
        $count = $row['cnt'] ?? null;
        self::assertIsInt($count);

        return $count;
    }

    /**
     * @return array<string, mixed>|null
     */
    private function fetchDemandRow(int $pid): ?array
    {
        $stmt = $this->db->prepare('SELECT name, dem1, dem6 FROM ibl_demands WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();

        return $row;
    }
}
