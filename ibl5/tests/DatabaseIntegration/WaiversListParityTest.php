<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use League\JsbConstants;
use League\League;
use PHPUnit\Framework\Attributes\Group;
use Season\Season;
use Team\TeamQueryRepository;
use Waivers\WaiversRepository;
use Waivers\WaiverSignOutcome;

/**
 * Corpus differential: for every ibl_plr row, the verdict the waiver POST enforces
 * must equal membership in the list the waiver form shows. Fails when either side drifts.
 */
#[Group('database')]
class WaiversListParityTest extends DatabaseTestCase
{
    private WaiversRepository $repo;
    private TeamQueryRepository $teamQueries;
    private League $league;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new WaiversRepository($this->db);
        $this->teamQueries = new TeamQueryRepository($this->db);
        $this->league = new League($this->db);
        $this->insertBoundaryFixtures();
    }

    public function testInSeasonVerdictMatchesListMembershipForEveryPlayer(): void
    {
        $this->assertParity(false);
    }

    public function testOffseasonVerdictMatchesListMembershipForEveryPlayer(): void
    {
        $this->assertParity(true);
    }

    public function testNonOwningTeamCannotDropAnySeededPlayer(): void
    {
        $players = $this->allPlayers();
        self::assertNotSame([], $players);

        foreach ([false, true] as $offseason) {
            $season = $this->seasonStub($offseason);
            foreach ($players as $player) {
                $otherTeam = $player['teamid'] === 1 ? 2 : 1;
                self::assertFalse(
                    $this->repo->isPlayerDroppableByTeam($player['pid'], $otherTeam, $season),
                    sprintf('pid %d droppable by non-owner %d (offseason: %d)', $player['pid'], $otherTeam, (int) $offseason)
                );
            }
        }
    }

    public function testOffseasonSignRuleRefusesRosteredContractedPlayers(): void
    {
        $season = $this->seasonStub(true);

        self::assertFalse($this->repo->isPlayerSignable(200000101, $season));
        self::assertFalse($this->repo->isPlayerSignable(200000102, $season));

        [$team, $contract] = $this->claimArgs(4, 500);
        self::assertSame(WaiverSignOutcome::NotEligible, $this->repo->signPlayerFromWaivers(200000101, $team, $contract, $season));

        $row = $this->fetchPlayerRow(200000101);
        self::assertSame(1, $row['teamid']);
        self::assertSame(100, $row['ordinal']);
    }

    public function testOffseasonAddListAndSignRuleIncludeWaivedContractedPlayer(): void
    {
        $season = $this->seasonStub(true);

        self::assertContains(200000108, array_column($this->league->getFreeAgentsResult($season), 'pid'));
        self::assertTrue($this->repo->isPlayerSignable(200000108, $season));
    }

    public function testOffseasonClaimOfWaivedContractedPlayerKeepsContract(): void
    {
        $season = $this->seasonStub(true);

        [$team, $contract] = $this->claimArgs(4, 450);
        self::assertSame(WaiverSignOutcome::Signed, $this->repo->signPlayerFromWaivers(200000108, $team, $contract, $season));

        self::assertSame(
            ['teamid' => 4, 'ordinal' => 800, 'cy' => 1, 'salary_yr1' => 400, 'salary_yr2' => 450],
            $this->fetchPlayerRow(200000108)
        );
    }

    private function assertParity(bool $offseason): void
    {
        $season = $this->seasonStub($offseason);
        $phase = $offseason ? 'offseason' : 'in-season';
        $players = $this->allPlayers();

        $addList = $offseason
            ? $this->league->getFreeAgentsResult($season)
            : $this->league->getWaivedPlayersResult();
        $addPids = array_flip(array_column($addList, 'pid'));

        /** @var array<int, array<int|string, int>> $dropPidsByTeam */
        $dropPidsByTeam = [];
        $verdicts = ['drop-true' => 0, 'drop-false' => 0, 'sign-true' => 0, 'sign-false' => 0];

        foreach ($players as $player) {
            $pid = $player['pid'];
            $teamId = $player['teamid'];
            $dropPidsByTeam[$teamId] ??= array_flip(array_column(
                $this->teamQueries->getHealthyAndInjuredPlayersOrderedByName($teamId, $season),
                'pid'
            ));

            $signable = $this->repo->isPlayerSignable($pid, $season);
            $droppable = $this->repo->isPlayerDroppableByTeam($pid, $teamId, $season);

            self::assertSame(isset($addPids[$pid]), $signable, "sign verdict differs from add list: pid {$pid}, {$phase}");
            self::assertSame(
                isset($dropPidsByTeam[$teamId][$pid]),
                $droppable,
                "drop verdict differs from waive list: pid {$pid}, {$phase}"
            );

            $verdicts[$signable ? 'sign-true' : 'sign-false']++;
            $verdicts[$droppable ? 'drop-true' : 'drop-false']++;
        }

        foreach ($verdicts as $verdict => $count) {
            self::assertGreaterThan(0, $count, "no {$verdict} verdict in {$phase}; the comparison would be vacuous");
        }
    }

    private function insertBoundaryFixtures(): void
    {
        $zeroSalary = ['cy' => 0, 'salary_yr1' => 0, 'salary_yr2' => 0];

        // rostered
        $this->insertTestPlayer(200000101, 'Parity Rostered', [
            'teamid' => 1, 'ordinal' => 100, 'cy' => 1, 'salary_yr1' => 500, 'salary_yr2' => 500,
        ]);
        // waiver ordinal boundary
        $this->insertTestPlayer(200000102, 'Parity Boundary', [
            'teamid' => 1, 'ordinal' => JsbConstants::WAIVERS_ORDINAL, 'cy' => 1, 'salary_yr2' => 500,
        ]);
        // waived
        $this->insertTestPlayer(200000103, 'Parity Waived', ['teamid' => 1, 'ordinal' => 1000] + $zeroSalary);
        // expiring contract
        $this->insertTestPlayer(200000104, 'Parity Expiring', [
            'teamid' => 2, 'ordinal' => 100, 'cy' => 1, 'salary_yr1' => 500, 'salary_yr2' => 0,
        ]);
        // cy 0 with salary only next year: on both offseason lists
        $this->insertTestPlayer(200000105, 'Parity Cy Zero', [
            'teamid' => 2, 'ordinal' => 100, 'cy' => 0, 'salary_yr1' => 0, 'salary_yr2' => 300,
        ]);
        // retired
        $this->insertTestPlayer(200000106, 'Parity Retired', ['retired' => 1, 'ordinal' => 1000]);
        // roster placeholder
        $this->insertTestPlayer(200000107, '(no starter)', ['ordinal' => 1000] + $zeroSalary);
        // waived with next-season salary: offseason-claimable, keeps his contract
        $this->insertTestPlayer(200000108, 'Parity Waived Contracted', [
            'teamid' => 3, 'ordinal' => 1000, 'cy' => 1, 'salary_yr1' => 400, 'salary_yr2' => 450,
        ]);
    }

    /**
     * @return list<array{pid: int, teamid: int}>
     */
    private function allPlayers(): array
    {
        $result = $this->db->query('SELECT pid, teamid FROM ibl_plr ORDER BY pid');
        self::assertInstanceOf(\mysqli_result::class, $result);

        $players = [];
        while ($row = $result->fetch_assoc()) {
            self::assertIsInt($row['pid']);
            self::assertIsInt($row['teamid']);
            $players[] = ['pid' => $row['pid'], 'teamid' => $row['teamid']];
        }

        return $players;
    }

    /**
     * @return array{teamid: int, ordinal: int, cy: int, salary_yr1: int, salary_yr2: int}
     */
    private function fetchPlayerRow(int $pid): array
    {
        $stmt = $this->db->prepare('SELECT teamid, ordinal, cy, salary_yr1, salary_yr2 FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        self::assertNotNull($row);

        return [
            'teamid' => (int) $row['teamid'],
            'ordinal' => (int) $row['ordinal'],
            'cy' => (int) $row['cy'],
            'salary_yr1' => (int) $row['salary_yr1'],
            'salary_yr2' => (int) $row['salary_yr2'],
        ];
    }

    /**
     * @return array{array{team_name: string, teamid: int}, array{hasExistingContract: bool, salary: int}}
     */
    private function claimArgs(int $teamId, int $salary): array
    {
        return [
            ['team_name' => '', 'teamid' => $teamId],
            ['hasExistingContract' => true, 'salary' => $salary],
        ];
    }

    private function seasonStub(bool $offseason): Season
    {
        $season = self::createStub(Season::class);
        $season->method('isOffseasonPhase')->willReturn($offseason);

        return $season;
    }
}
