<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use League\League;
use PHPUnit\Framework\Attributes\Group;
use Standings\StandingsRepository;
use Standings\StandingsView;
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

    public function testHeadToHeadWinnerLeadsDivisionAndConference(): void
    {
        [$lowId, $highId] = $this->seedEasternHeadToHeadTie(2, 1);
        $preparer = $this->makePreparer();

        self::assertSame(['division' => 1, 'conference' => 1], $this->positions($preparer, $highId));
        self::assertSame(['division' => 2, 'conference' => 2], $this->positions($preparer, $lowId));
    }

    public function testEvenSeriesKeepsTeamidOrder(): void
    {
        [$lowId, $highId] = $this->seedEasternHeadToHeadTie(1, 1);
        $preparer = $this->makePreparer();

        self::assertSame(['division' => 1, 'conference' => 1], $this->positions($preparer, $lowId));
        self::assertSame(['division' => 2, 'conference' => 2], $this->positions($preparer, $highId));
    }

    /**
     * Drift guard. Renders through StandingsView::renderRegion(), so it also fails when
     * StandingsView::renderStandingsTable() stops applying the head-to-head tiebreaker.
     */
    public function testTeamPagePositionMatchesStandingsRenderOrderForEveryRegion(): void
    {
        [$lowId, $highId] = $this->seedEasternHeadToHeadTie(2, 1);
        $preparer = $this->makePreparer();
        $view = new StandingsView(new StandingsRepository($this->db), 2099);

        $regions = ['division' => League::DIVISION_NAMES, 'conference' => League::CONFERENCE_NAMES];
        foreach ($regions as $key => $names) {
            foreach ($names as $region) {
                $renderedIds = $this->renderedTeamIds($view->renderRegion($region));
                self::assertGreaterThanOrEqual(2, count($renderedIds), "$region rendered fewer than 2 teams");

                if ($region === 'Atlantic' || $region === 'Eastern') {
                    self::assertSame([$highId, $lowId], array_slice($renderedIds, 0, 2), "$region lost the H2H tie");
                }

                foreach ($renderedIds as $index => $teamid) {
                    self::assertSame($index + 1, $this->positions($preparer, $teamid)[$key], "$region team $teamid");
                }
            }
        }
    }

    /**
     * Tie the two lowest-id Atlantic teams at the top of the East and set their season series.
     *
     * @return array{int, int} [lower teamid, higher teamid]
     */
    private function seedEasternHeadToHeadTie(int $higherWins, int $lowerWins): array
    {
        [$lowId, $highId] = $this->teamIdsInRegion('division', 'Atlantic');

        $this->db->query(
            "UPDATE ibl_standings
                SET div_gb = 20.0, conf_gb = 20.0, pct = 0.300, wins = 20, losses = 50,
                    clinched_league = 0, clinched_conference = 0, clinched_division = 0, clinched_playoffs = 0
              WHERE conference = 'Eastern'"
        );
        $this->runForPair(
            'UPDATE ibl_standings SET div_gb = 0.0, conf_gb = 0.0, pct = 0.700, wins = 49, losses = 21
              WHERE teamid IN (?, ?)',
            'ii',
            [$lowId, $highId],
        );
        $this->runForPair(
            'DELETE FROM ibl_schedule
              WHERE (home_teamid = ? AND visitor_teamid = ?) OR (home_teamid = ? AND visitor_teamid = ?)',
            'iiii',
            [$lowId, $highId, $highId, $lowId],
        );

        $winners = array_merge(array_fill(0, $higherWins, $highId), array_fill(0, $lowerWins, $lowId));
        foreach ($winners as $game => $winnerId) {
            $loserId = $winnerId === $highId ? $lowId : $highId;
            $winnerIsHome = $game % 2 === 0;
            $this->insertRow('ibl_schedule', [
                'season_year' => 2099,
                'box_id' => 0,
                'game_date' => sprintf('2099-01-%02d', $game + 1),
                'home_teamid' => $winnerIsHome ? $winnerId : $loserId,
                'home_score' => $winnerIsHome ? 100 : 90,
                'visitor_teamid' => $winnerIsHome ? $loserId : $winnerId,
                'visitor_score' => $winnerIsHome ? 90 : 100,
            ]);
        }

        return [$lowId, $highId];
    }

    /**
     * @param list<int> $params
     */
    private function runForPair(string $sql, string $types, array $params): void
    {
        $stmt = $this->db->prepare($sql);
        self::assertNotFalse($stmt, $this->db->error);
        $stmt->bind_param($types, ...$params);
        $stmt->execute();
        $stmt->close();
    }

    /**
     * Team ids in the order their rows appear in a rendered standings table.
     *
     * @return list<int>
     */
    private function renderedTeamIds(string $html): array
    {
        preg_match_all('/op=team&amp;teamid=(\d+)/', $html, $matches);

        return array_values(array_unique(array_map('intval', $matches[1])));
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
