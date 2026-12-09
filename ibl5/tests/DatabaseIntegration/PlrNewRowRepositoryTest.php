<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;
use PlrParser\PlrNewRowRepository;

/**
 * Tests PlrNewRowRepository against real MariaDB: the ibl_plr to ibl_draft_class join
 * the offseason export uses to build new rookie rows.
 */
#[Group('database')]
class PlrNewRowRepositoryTest extends DatabaseTestCase
{
    private const ROOKIE_PID = 200000501;
    private const VETERAN_PID = 200000502;

    private PlrNewRowRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new PlrNewRowRepository($this->db);
    }

    /**
     * @return array<string, mixed>|null
     */
    private function candidateByPid(int $pid): ?array
    {
        foreach ($this->repo->getRookieCandidates() as $candidate) {
            if ($candidate['pid'] === $pid) {
                return $candidate;
            }
        }

        return null;
    }

    public function testGetRookieCandidatesJoinsDraftClassRow(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Alpha', ['exp' => 0, 'teamid' => 2, 'age' => 21]);
        $this->insertDraftClassRow('Integration Rookie Alpha', 'SG', [
            'fgp' => 45, 'height_in' => 79, 'weight_lb' => 215, 'peak_age' => 26, 'clutch' => 4,
            'consistency' => 3, 'games' => 70, 'avg_min' => 30, 'pf' => 150,
        ]);

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        self::assertSame('Integration Rookie Alpha', $candidate['dc_name']);
        self::assertSame(2, $candidate['teamid']);
        self::assertSame(50, $candidate['fga']);
        self::assertSame(45, $candidate['fgp']);
        self::assertSame(79, $candidate['height_in']);
        self::assertSame(215, $candidate['weight_lb']);
        self::assertSame(26, $candidate['peak_age']);
        self::assertSame(4, $candidate['clutch']);
        self::assertSame(3, $candidate['consistency']);
        self::assertSame(70, $candidate['games']);
        self::assertSame(30, $candidate['avg_min']);
        self::assertSame(150, $candidate['pf']);
    }

    public function testRookieCandidatesCarryDraftRoundAndPick(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Kappa', ['exp' => 0, 'draftround' => 1, 'draftpickno' => 20]);
        $this->insertDraftClassRow('Integration Rookie Kappa', 'SG');

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        self::assertSame(1, $candidate['draftround']);
        self::assertSame(20, $candidate['draftpickno']);
    }

    public function testNullOptionalColumnsRoundTripAsNull(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Beta', ['exp' => 0]);
        $this->insertDraftClassRow('Integration Rookie Beta', 'SG');

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        foreach (['height_in', 'weight_lb', 'peak_age', 'clutch', 'consistency', 'games', 'avg_min', 'pf'] as $column) {
            self::assertNull($candidate[$column], $column);
        }
    }

    public function testRookieWithoutDraftClassRowHasNullDraftClassName(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Gamma', ['exp' => 0]);

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        self::assertNull($candidate['dc_name']);
        self::assertNull($candidate['fga']);
    }

    public function testGetRookieCandidatesSkipsVeterans(): void
    {
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Veteran Delta', ['exp' => 1]);
        $this->insertDraftClassRow('Integration Veteran Delta', 'SG');

        self::assertNull($this->candidateByPid(self::VETERAN_PID));
    }

    public function testGetRookieCandidatesSkipsRetiredPlayers(): void
    {
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Retired Epsilon', ['exp' => 0, 'retired' => 1]);

        self::assertNull($this->candidateByPid(self::VETERAN_PID));
    }

    public function testGetRookieCandidatesReturnsEveryRookie(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Eta', ['exp' => 0]);
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Rookie Theta', ['exp' => 0]);

        self::assertNotNull($this->candidateByPid(self::ROOKIE_PID));
        self::assertNotNull($this->candidateByPid(self::VETERAN_PID));
    }

    public function testGetPositionBodyAveragesHasPerPositionRows(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Body Iota', ['pos' => 'PG', 'htft' => 6, 'htin' => 2, 'wt' => 185]);

        $averages = $this->repo->getPositionBodyAverages();

        self::assertArrayHasKey('PG', $averages);
        self::assertGreaterThan(0, $averages['PG']['height_in']);
        self::assertGreaterThan(0, $averages['PG']['weight_lb']);
    }

    public function testGetPositionBodyAveragesIncludesOverallRow(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Body Zeta', ['htft' => 6, 'htin' => 8, 'wt' => 220]);

        $averages = $this->repo->getPositionBodyAverages();

        self::assertArrayHasKey('ALL', $averages);
        self::assertGreaterThan(0, $averages['ALL']['height_in']);
        self::assertGreaterThan(0, $averages['ALL']['weight_lb']);
    }
}
