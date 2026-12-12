<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use League\League;
use PHPUnit\Framework\Attributes\Group;
use Team\Team;
use Team\TeamPageDataPreparer;
use Team\TeamQueryRepository;
use Team\TeamRepository;

/**
 * The Team page's division and conference positions must match the order the
 * Standings page renders.
 */
#[Group('database')]
final class TeamPagePositionParityTest extends DatabaseTestCase
{
    public function testPositionsFollowGamesBackWhenNoTies(): void
    {
        // Distinct GB and win% for every real-division team, so no tiebreak runs.
        $this->db->query(
            "UPDATE ibl_standings
                SET div_gb = teamid * 0.5, conf_gb = teamid * 0.5, pct = 0.900 - teamid * 0.010
              WHERE division IN ('Atlantic','Central','Midwest','Pacific')"
        );

        $preparer = $this->makePreparer();

        foreach (League::DIVISION_NAMES as $division) {
            $teamIds = $this->teamIdsInRegion('division', $division);
            foreach ($teamIds as $index => $teamid) {
                self::assertSame($index + 1, $this->positions($preparer, $teamid)['division'], "$division team $teamid");
            }
        }

        foreach (League::CONFERENCE_NAMES as $conference) {
            $teamIds = $this->teamIdsInRegion('conference', $conference);
            foreach ($teamIds as $index => $teamid) {
                self::assertSame($index + 1, $this->positions($preparer, $teamid)['conference'], "$conference team $teamid");
            }
        }
    }

    private function makePreparer(): TeamPageDataPreparer
    {
        return new TeamPageDataPreparer(
            $this->db,
            new TeamRepository($this->db),
            new TeamQueryRepository($this->db),
            new League($this->db),
        );
    }

    /**
     * @param 'division'|'conference' $column
     * @return list<int>
     */
    private function teamIdsInRegion(string $column, string $region): array
    {
        $sql = $column === 'division'
            ? 'SELECT teamid FROM ibl_standings WHERE division = ? ORDER BY teamid ASC'
            : 'SELECT teamid FROM ibl_standings WHERE conference = ? ORDER BY teamid ASC';
        $stmt = $this->db->prepare($sql);
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $region);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);

        $teamIds = [];
        while (($row = $result->fetch_assoc()) !== null && $row !== false) {
            $teamIds[] = (int) $row['teamid'];
        }
        $stmt->close();

        self::assertGreaterThanOrEqual(2, count($teamIds), "$region needs at least 2 seeded teams");

        return $teamIds;
    }

    /**
     * @return array{division: int, conference: int}
     */
    private function positions(TeamPageDataPreparer $preparer, int $teamid): array
    {
        $data = $preparer->prepareCurrentSeasonData(Team::initialize($this->db, $teamid));
        self::assertNotNull($data, "team $teamid has no power data");

        return ['division' => $data['divisionPosition'], 'conference' => $data['conferencePosition']];
    }
}
