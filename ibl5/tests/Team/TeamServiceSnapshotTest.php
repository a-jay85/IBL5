<?php

declare(strict_types=1);

namespace Tests\Team;

use League\League;
use PHPUnit\Framework\TestCase;
use Standings\Contracts\StandingsRepositoryInterface;
use Team\TeamService;
use Team\TeamView;
use Team\Contracts\TeamRepositoryInterface;
use Team\Contracts\TeamQueryRepositoryInterface;
use Tests\Support\GoldenSnapshotTrait;
use Tests\WideUnit\Mocks\MockDatabase;
use Tests\WideUnit\Mocks\TestDataFactory;

/**
 * Golden-master snapshot tests for TeamService + TeamView.
 *
 * Each test captures the final rendered HTML output of TeamView::render($pageData)
 * BEFORE any production refactoring. The snapshots serve as the regression guard
 * that proves the refactor produces byte-identical output.
 *
 * Snapshots are committed. After an intended output change, regenerate them with UPDATE_SNAPSHOTS=1.
 */
class TeamServiceSnapshotTest extends TestCase
{
    use GoldenSnapshotTrait;

    /** @return array<string, mixed> */
    private static function bullsTeamRow(): array
    {
        return TestDataFactory::createTeam([
            'teamid' => 1,
            'team_name' => 'Bulls',
            'team_city' => 'Chicago',
            'color1' => 'CC0000',
            'color2' => '000000',
            'arena' => 'United Center',
            'capacity' => 20917,
            'owner_name' => 'JohnGM',
            'owner_email' => 'gm@bulls.ibl',
        ]);
    }

    private static function buildMockDb(): MockDatabase
    {
        $mockDb = new MockDatabase();
        $mockDb->onQuery('ibl_team_info', [self::bullsTeamRow()]);
        return $mockDb;
    }

    /** @return \PHPUnit\Framework\MockObject\Stub&TeamRepositoryInterface */
    private function buildFullRepository(): TeamRepositoryInterface
    {
        $repo = self::createStub(TeamRepositoryInterface::class);

        $repo->method('getChampionshipBanners')->willReturn([
            ['year' => 2020, 'currentname' => 'Bulls', 'bannername' => 'Bulls', 'bannertype' => 1],
            ['year' => 2019, 'currentname' => 'Bulls', 'bannername' => 'Bulls', 'bannertype' => 2],
            ['year' => 2018, 'currentname' => 'Bulls', 'bannername' => 'Chicago Bulls', 'bannertype' => 4],
        ]);

        $repo->method('getPlayoffResults')->willReturn([
            [
                'year' => 2020, 'round' => 4,
                'winner' => 'Bulls', 'loser' => 'Lakers',
                'winner_games' => 4, 'loser_games' => 2,
                'winner_name_that_year' => 'Bulls',
                'loser_name_that_year' => 'Lakers',
            ],
            [
                'year' => 2019, 'round' => 3,
                'winner' => 'Bulls', 'loser' => 'Celtics',
                'winner_games' => 4, 'loser_games' => 1,
                'winner_name_that_year' => 'Bulls',
                'loser_name_that_year' => 'Celtics',
            ],
        ]);

        $repo->method('getRegularSeasonHistory')->willReturn([
            ['year' => 2024, 'currentname' => 'Bulls', 'namethatyear' => 'Bulls', 'wins' => 50, 'losses' => 32],
            ['year' => 2023, 'currentname' => 'Bulls', 'namethatyear' => 'Bulls', 'wins' => 45, 'losses' => 37],
        ]);

        $repo->method('getHEATHistory')->willReturn([
            ['year' => 2023, 'currentname' => 'Bulls', 'namethatyear' => 'Bulls', 'wins' => 5, 'losses' => 3],
        ]);

        $repo->method('getTeamPowerData')->willReturn([
            'teamid' => 1, 'team_name' => 'Bulls',
            'league_record' => '30-20', 'wins' => 30, 'losses' => 20,
            'pct' => 0.6, 'conference' => 'Eastern', 'division' => 'Atlantic',
            'conf_record' => '18-12', 'div_record' => '8-4', 'div_gb' => 2.5,
            'home_record' => '18-8', 'away_record' => '12-12',
            'games_unplayed' => 12, 'ranking' => 1.0,
            'last_win' => 5, 'last_loss' => 3,
            'streak_type' => 'W', 'streak' => 2,
            'sos' => 0.5, 'remaining_sos' => 0.5,
        ]);

        $repo->method('getFranchiseSeasons')->willReturn([]);
        $repo->method('getGMTenures')->willReturn([
            ['id' => 1, 'franchise_id' => 1, 'gm_display_name' => 'JohnGM', 'start_season_year' => 2015, 'end_season_year' => null, 'is_mid_season_start' => 0, 'is_mid_season_end' => 0],
        ]);
        $repo->method('getGMAwards')->willReturn([
            ['year' => 2020, 'award' => 'IBL Championship', 'name' => 'JohnGM', 'table_id' => 1],
        ]);
        $repo->method('getTeamAccomplishments')->willReturn([]);

        return $repo;
    }

    /** @return array<string, mixed> the StandingsRow keys the preparer and tiebreaker read */
    private static function standingRow(string $teamName, int $teamid, string $gamesBack, string $pct, int $wins): array
    {
        return [
            'teamid' => $teamid, 'team_name' => $teamName,
            'gamesBack' => $gamesBack, 'pct' => $pct, 'wins' => $wins,
            'clinched_conference' => 0, 'clinched_division' => 0,
            'clinched_playoffs' => 0, 'clinched_league' => 0,
        ];
    }

    /** @return \PHPUnit\Framework\MockObject\Stub&StandingsRepositoryInterface */
    private function buildStandingsRepository(): StandingsRepositoryInterface
    {
        $standingsRepo = self::createStub(StandingsRepositoryInterface::class);
        $standingsRepo->method('getStandingsByRegion')->willReturnMap([
            ['Atlantic', [
                self::standingRow('Bulls', 1, '0.0', '0.600', 30),
                self::standingRow('Nets', 2, '5.0', '0.500', 25),
            ]],
            ['Eastern', [
                self::standingRow('Celtics', 3, '0.0', '0.700', 35),
                self::standingRow('Bulls', 1, '5.0', '0.600', 30),
            ]],
        ]);
        $standingsRepo->method('getSeriesRecords')->willReturn([]);

        return $standingsRepo;
    }

    public function testFullTeamPageMatchesSnapshot(): void
    {
        $mockDb = self::buildMockDb();
        $repo = $this->buildFullRepository();

        $queryRepo = self::createStub(TeamQueryRepositoryInterface::class);
        $queryRepo->method('getDraftPicks')->willReturn([
            ['pickid' => 1, 'ownerofpick' => 'Bulls', 'teampick' => 'Bulls', 'year' => 2025, 'round' => 1, 'notes' => null],
        ]);

        $league = self::createStub(League::class);
        $league->method('getAllTeamsResult')->willReturn([self::bullsTeamRow()]);

        $leagueContext = self::createStub(\League\LeagueContext::class);
        $leagueContext->method('getConfig')->willReturn(['images_path' => '/images']);

        $standingsRepo = $this->buildStandingsRepository();

        $service = new TeamService($mockDb, $repo, $leagueContext, $queryRepo, $league, standingsRepository: $standingsRepo);
        $pageData = $service->getTeamPageData(1, null, 'ratings');

        $html = (new TeamView())->render($pageData);
        $this->assertSnapshotMatches($html, 'TeamService_full.html');

        $sidebar = $pageData['rafters']
            . $pageData['currentSeasonCard']
            . $pageData['awardsCard']
            . $pageData['franchiseHistoryCard']
            . ($pageData['draftPicksTable'] ?? '');
        $this->assertSnapshotMatches($sidebar, 'TeamService_sidebar.html');
    }

    public function testFreeAgentPageMatchesSnapshot(): void
    {
        $mockDb = new MockDatabase();
        $mockDb->onQuery('ibl_team_info', [
            TestDataFactory::createTeam(['teamid' => 0, 'team_name' => 'Free Agents', 'team_city' => '', 'owner_name' => '']),
        ]);

        $repo = self::createStub(TeamRepositoryInterface::class);
        $queryRepo = self::createStub(TeamQueryRepositoryInterface::class);
        $queryRepo->method('getDraftPicks')->willReturn([]);

        $league = self::createStub(League::class);
        $league->method('getAllTeamsResult')->willReturn([]);

        $leagueContext = self::createStub(\League\LeagueContext::class);
        $leagueContext->method('getConfig')->willReturn(['images_path' => '/images']);

        $standingsRepo = $this->buildStandingsRepository();

        $service = new TeamService($mockDb, $repo, $leagueContext, $queryRepo, $league, standingsRepository: $standingsRepo);
        $pageData = $service->getTeamPageData(0, null, 'ratings');

        $html = (new TeamView())->render($pageData);
        $this->assertSnapshotMatches($html, 'TeamService_free_agent.html');
    }

    public function testNoBannersMatchesSnapshot(): void
    {
        $mockDb = self::buildMockDb();

        $repo = self::createStub(TeamRepositoryInterface::class);
        $repo->method('getChampionshipBanners')->willReturn([]);
        $repo->method('getPlayoffResults')->willReturn([]);
        $repo->method('getRegularSeasonHistory')->willReturn([]);
        $repo->method('getHEATHistory')->willReturn([]);
        $repo->method('getTeamPowerData')->willReturn(null);
        $repo->method('getFranchiseSeasons')->willReturn([]);
        $repo->method('getGMTenures')->willReturn([]);
        $repo->method('getGMAwards')->willReturn([]);
        $repo->method('getTeamAccomplishments')->willReturn([]);

        $queryRepo = self::createStub(TeamQueryRepositoryInterface::class);
        $queryRepo->method('getDraftPicks')->willReturn([]);

        $league = self::createStub(League::class);
        $league->method('getAllTeamsResult')->willReturn([]);

        $leagueContext = self::createStub(\League\LeagueContext::class);
        $leagueContext->method('getConfig')->willReturn(['images_path' => '/images']);

        $standingsRepo = $this->buildStandingsRepository();

        $service = new TeamService($mockDb, $repo, $leagueContext, $queryRepo, $league, standingsRepository: $standingsRepo);
        $pageData = $service->getTeamPageData(1, null, 'ratings');

        $html = (new TeamView())->render($pageData);
        $this->assertSnapshotMatches($html, 'TeamService_no_banners.html');
    }

    public function testNullPowerDataMatchesSnapshot(): void
    {
        $mockDb = self::buildMockDb();

        $repo = self::createStub(TeamRepositoryInterface::class);
        $repo->method('getChampionshipBanners')->willReturn([
            ['year' => 2020, 'currentname' => 'Bulls', 'bannername' => 'Bulls', 'bannertype' => 1],
        ]);
        $repo->method('getPlayoffResults')->willReturn([]);
        $repo->method('getRegularSeasonHistory')->willReturn([
            ['year' => 2024, 'currentname' => 'Bulls', 'namethatyear' => 'Bulls', 'wins' => 50, 'losses' => 32],
        ]);
        $repo->method('getHEATHistory')->willReturn([]);
        $repo->method('getTeamPowerData')->willReturn(null);
        $repo->method('getFranchiseSeasons')->willReturn([]);
        $repo->method('getGMTenures')->willReturn([]);
        $repo->method('getGMAwards')->willReturn([]);
        $repo->method('getTeamAccomplishments')->willReturn([]);

        $queryRepo = self::createStub(TeamQueryRepositoryInterface::class);
        $queryRepo->method('getDraftPicks')->willReturn([]);

        $league = self::createStub(League::class);
        $league->method('getAllTeamsResult')->willReturn([]);

        $leagueContext = self::createStub(\League\LeagueContext::class);
        $leagueContext->method('getConfig')->willReturn(['images_path' => '/images']);

        $standingsRepo = $this->buildStandingsRepository();

        $service = new TeamService($mockDb, $repo, $leagueContext, $queryRepo, $league, standingsRepository: $standingsRepo);
        $pageData = $service->getTeamPageData(1, null, 'ratings');

        $html = (new TeamView())->render($pageData);
        $this->assertSnapshotMatches($html, 'TeamService_null_power.html');
    }
}
