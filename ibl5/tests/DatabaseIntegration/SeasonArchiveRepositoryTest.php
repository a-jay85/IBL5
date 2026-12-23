<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use SeasonArchive\SeasonArchiveRepository;

#[Group('database')]
class SeasonArchiveRepositoryTest extends DatabaseTestCase
{
    private SeasonArchiveRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new SeasonArchiveRepository($this->db);
    }

    public function testGetAllSeasonYearsReturnsDistinctYears(): void
    {
        $result = $this->repo->getAllSeasonYears();

        self::assertNotSame([], $result);
        // Should be sorted ascending
        $sorted = $result;
        sort($sorted);
        self::assertSame($sorted, $result);
    }

    public function testGetAwardsByYearReturnsAwardPid(): void
    {
        $this->insertTestPlayer(200090002, 'SA Pid Winner');
        $this->insertAwardRow('SA Pid Winner', 'Test Award A', 2097, 200090002);
        $this->insertAwardRow('SA No Pid Winner', 'Test Award B', 2097);

        $pids = array_column($this->repo->getAwardsByYear(2097), 'pid', 'name');

        self::assertSame(200090002, $pids['SA Pid Winner']);
        self::assertNull($pids['SA No Pid Winner']);
    }

    public function testGetAwardsByYearReturnsRowsForKnownYear(): void
    {
        // Insert a test award to ensure we have data for a specific year
        $this->insertRow('ibl_awards', [
            'year' => 2098,
            'award' => 'Test Integration Award',
            'name' => 'Test Winner',
        ]);

        $result = $this->repo->getAwardsByYear(2098);

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('award', $first);
        self::assertArrayHasKey('name', $first);
        self::assertSame('Test Integration Award', $first['award']);
    }

    public function testGetAwardsByYearReturnsEmptyForUnknownYear(): void
    {
        $result = $this->repo->getAwardsByYear(9999);

        self::assertSame([], $result);
    }

    public function testGetPlayoffResultsByYearReturnsRows(): void
    {
        // vw_playoff_series_results is a thin pass-through over the
        // materialized ibl_playoff_series_results table — insert directly.
        $this->insertPlayoffSeriesResultRow(9098, 1, 1, 2, 'Metros', 'Sharks', 4, 0);

        $result = $this->repo->getPlayoffResultsByYear(9098);

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('winner', $first);
        self::assertArrayHasKey('loser', $first);
        self::assertArrayHasKey('winner_games', $first);
    }

    public function testGetTeamAwardsByYearReturnsRows(): void
    {
        // Insert a team award for a unique year
        $this->insertRow('ibl_team_awards', [
            'year' => 2098,
            'name' => 'Test Team',
            'award' => 'Test Award 2098',
        ]);

        $result = $this->repo->getTeamAwardsByYear(2098, 2097);

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('name', $first);
        self::assertArrayHasKey('award', $first);
    }

    public function testGetTeamAwardsByYearSortsHierarchically(): void
    {
        // Insert out of hierarchy order to prove the query sorts, not insertion order.
        $this->insertRow('ibl_team_awards', [
            'year' => 2097,
            'name' => 'Team A',
            'award' => 'IBL Draft Lottery Winners',
        ]);
        $this->insertRow('ibl_team_awards', [
            'year' => 2097,
            'name' => 'Team B',
            'award' => 'Pacific Division Champions',
        ]);
        $this->insertRow('ibl_team_awards', [
            'year' => 2097,
            'name' => 'Team C',
            'award' => 'Atlantic Division Champions',
        ]);
        $this->insertRow('ibl_team_awards', [
            'year' => 2097,
            'name' => 'Team D',
            'award' => 'Western Conference Champions',
        ]);
        $this->insertRow('ibl_team_awards', [
            'year' => 2097,
            'name' => 'Team E',
            'award' => 'Eastern Conference Champions',
        ]);

        $result = $this->repo->getTeamAwardsByYear(2097, 2096);

        $awards = [];
        foreach ($result as $row) {
            $awards[] = $row['award'];
        }

        self::assertSame([
            'Eastern Conference Champions',
            'Western Conference Champions',
            'Atlantic Division Champions',
            'Pacific Division Champions',
            'IBL Draft Lottery Winners',
        ], $awards);
    }

    public function testGetAllGmAwardsWithTeamsReturnsJoinedRows(): void
    {
        $result = $this->repo->getAllGmAwardsWithTeams();

        // Production DB has GM awards data
        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('gm_display_name', $first);
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('year', $first);
        self::assertArrayHasKey('award', $first);
    }

    public function testGetAllGmTenuresWithTeamsReturnsRows(): void
    {
        $result = $this->repo->getAllGmTenuresWithTeams();

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('gm_display_name', $first);
        self::assertArrayHasKey('team_name', $first);
        self::assertArrayHasKey('start_season_year', $first);
    }

    public function testGetAllGmTenuresWithTeamsBreaksStartYearTiesByTenureId(): void
    {
        $this->insertRow('ibl_gm_tenures', [
            'franchise_id' => 1,
            'gm_display_name' => 'SA Tie GM Zed',
            'start_season_year' => 2098,
        ]);
        $this->insertRow('ibl_gm_tenures', [
            'franchise_id' => 2,
            'gm_display_name' => 'SA Tie GM Abe',
            'start_season_year' => 2098,
        ]);
        $this->insertRow('ibl_gm_tenures', [
            'franchise_id' => 1,
            'gm_display_name' => 'SA Tie GM Early',
            'start_season_year' => 2097,
        ]);

        $names = [];
        foreach ($this->repo->getAllGmTenuresWithTeams() as $row) {
            if (str_starts_with($row['gm_display_name'], 'SA Tie GM ')) {
                $names[] = $row['gm_display_name'];
            }
        }

        self::assertSame(['SA Tie GM Early', 'SA Tie GM Zed', 'SA Tie GM Abe'], $names);
    }

    public function testGetAllGmAwardsWithTeamsOrdersOverlappingTenureRowsByTenureId(): void
    {
        $this->insertRow('ibl_gm_tenures', [
            'franchise_id' => 2,
            'gm_display_name' => 'SA Overlap GM',
            'start_season_year' => 2097,
            'end_season_year' => 2099,
        ]);
        $this->insertRow('ibl_gm_tenures', [
            'franchise_id' => 1,
            'gm_display_name' => 'SA Overlap GM',
            'start_season_year' => 2098,
        ]);
        $this->insertRow('ibl_gm_awards', [
            'year' => 2098,
            'award' => 'SA Overlap Award',
            'name' => 'SA Overlap GM',
        ]);

        $teamNames = [];
        foreach ($this->repo->getAllGmAwardsWithTeams() as $row) {
            if ($row['gm_display_name'] === 'SA Overlap GM') {
                $teamNames[] = $row['team_name'];
            }
        }

        self::assertCount(2, $teamNames);
        self::assertSame([$this->teamNameForId(2), $this->teamNameForId(1)], $teamNames);
    }

    private function teamNameForId(int $teamId): string
    {
        $stmt = $this->db->prepare('SELECT team_name FROM ibl_team_info WHERE teamid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $teamId);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertIsString($row['team_name']);

        return $row['team_name'];
    }

    public function testGetHeatWinLossByYearReturnsRows(): void
    {
        // Insert HEAT games (month=10 → game_type=3) for ibl_heat_win_loss view
        // Year=2098 to avoid conflicts with production data
        for ($day = 1; $day <= 3; $day++) {
            $date = sprintf('2098-10-%02d', $day);
            $this->insertRow('ibl_box_scores_teams', [
                'game_date' => $date,
                'name' => 'Metros',
                'game_of_that_day' => 1,
                'visitor_teamid' => 2,
                'home_teamid' => 1,
                'attendance' => 10000,
                'capacity' => 15000,
                'visitor_wins' => 0,
                'visitor_losses' => 0,
                'home_wins' => 0,
                'home_losses' => 0,
                'visitor_q1_points' => 20,
                'visitor_q2_points' => 18,
                'visitor_q3_points' => 15,
                'visitor_q4_points' => 20,
                'visitor_ot_points' => 0,
                'home_q1_points' => 25,
                'home_q2_points' => 22,
                'home_q3_points' => 20,
                'home_q4_points' => 28,
                'home_ot_points' => 0,
                'game_2gm' => 30,
                'game_2ga' => 60,
                'game_ftm' => 15,
                'game_fta' => 20,
                'game_3gm' => 8,
                'game_3ga' => 22,
                'game_orb' => 10,
                'game_drb' => 30,
                'game_ast' => 20,
                'game_stl' => 8,
                'game_tov' => 12,
                'game_blk' => 5,
                'game_pf' => 18,
            ]);
            $this->insertRow('ibl_box_scores_teams', [
                'game_date' => $date,
                'name' => 'Sharks',
                'game_of_that_day' => 1,
                'visitor_teamid' => 2,
                'home_teamid' => 1,
                'attendance' => 10000,
                'capacity' => 15000,
                'visitor_wins' => 0,
                'visitor_losses' => 0,
                'home_wins' => 0,
                'home_losses' => 0,
                'visitor_q1_points' => 20,
                'visitor_q2_points' => 18,
                'visitor_q3_points' => 15,
                'visitor_q4_points' => 20,
                'visitor_ot_points' => 0,
                'home_q1_points' => 25,
                'home_q2_points' => 22,
                'home_q3_points' => 20,
                'home_q4_points' => 28,
                'home_ot_points' => 0,
                'game_2gm' => 30,
                'game_2ga' => 60,
                'game_ftm' => 15,
                'game_fta' => 20,
                'game_3gm' => 8,
                'game_3ga' => 22,
                'game_orb' => 10,
                'game_drb' => 30,
                'game_ast' => 20,
                'game_stl' => 8,
                'game_tov' => 12,
                'game_blk' => 5,
                'game_pf' => 18,
            ]);
        }

        $result = $this->repo->getHeatWinLossByYear(2098);

        self::assertNotSame([], $result);
        $first = $result[0];
        self::assertArrayHasKey('currentname', $first);
        self::assertArrayHasKey('wins', $first);
        self::assertArrayHasKey('losses', $first);
    }

    public function testGetTeamColorsReturnsMapForRealTeams(): void
    {
        $result = $this->repo->getTeamColors();

        // Should contain all real teams (1-28)
        self::assertNotSame([], $result);
        // Verify structure of first entry
        $firstTeam = array_values($result)[0];
        self::assertArrayHasKey('color1', $firstTeam);
        self::assertArrayHasKey('color2', $firstTeam);
        self::assertArrayHasKey('teamid', $firstTeam);
    }

    public function testGetPlayerIdsByNamesReturnsMappedPids(): void
    {
        $this->insertTestPlayer(200090001, 'SA Test Player', ['teamid' => 0, 'ordinal' => 1000]);

        $result = $this->repo->getPlayerIdsByNames(['SA Test Player']);

        self::assertArrayHasKey('SA Test Player', $result);
        self::assertSame(200090001, $result['SA Test Player']);
    }

    public function testGetPlayerIdsByNamesReturnsEmptyForEmptyInput(): void
    {
        $result = $this->repo->getPlayerIdsByNames([]);

        self::assertSame([], $result);
    }

    public function testGetTeamConferencesReturnsMap(): void
    {
        $result = $this->repo->getTeamConferences();

        // Should have entries from standings table
        self::assertNotSame([], $result);
        // All values should be conference names
        foreach ($result as $conference) {
            self::assertContains($conference, ['Eastern', 'Western']);
        }
    }

    public function testGetTeamColorsByYearGivesRetiredEraItsEraColors(): void
    {
        $this->insertRow('ibl_franchise_seasons', [
            'franchise_id' => 1, 'season_year' => 2095, 'season_ending_year' => 2096,
            'team_city' => 'Era City', 'team_name' => 'EraArchiveTeam',
        ]);
        $this->insertRow('ibl_franchise_era_branding', [
            'franchise_id' => 1, 'team_city' => 'Era City', 'team_name' => 'EraArchiveTeam',
            'color1' => '112233', 'color2' => '445566',
        ]);
        $this->insertRow('ibl_franchise_seasons', [
            'franchise_id' => 1, 'season_year' => 2096, 'season_ending_year' => 2097,
            'team_city' => 'Current City', 'team_name' => 'CurrentArchiveTeam',
        ]);

        $byYear = $this->repo->getTeamColorsByYear();

        self::assertSame(
            ['color1' => '112233', 'color2' => '445566', 'teamid' => 1],
            $byYear[2096]['EraArchiveTeam'],
        );
        $res = $this->db->query('SELECT color1 FROM ibl_team_info WHERE teamid = 1');
        self::assertInstanceOf(\mysqli_result::class, $res);
        $current = $res->fetch_assoc();
        self::assertIsArray($current);
        self::assertSame($current['color1'], $byYear[2097]['CurrentArchiveTeam']['color1']);
        self::assertSame(1, $byYear[2097]['CurrentArchiveTeam']['teamid']);
    }
}
