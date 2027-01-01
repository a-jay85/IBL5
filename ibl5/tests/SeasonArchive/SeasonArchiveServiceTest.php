<?php

declare(strict_types=1);

namespace Tests\SeasonArchive;

use PHPUnit\Framework\Attributes\AllowMockObjectsWithoutExpectations;
use PHPUnit\Framework\TestCase;
use SeasonArchive\SeasonArchiveService;
use SeasonArchive\Contracts\SeasonArchiveRepositoryInterface;

/**
 * SeasonArchiveServiceTest - Tests for SeasonArchiveService business logic
 *
 * @covers \SeasonArchive\SeasonArchiveService
 */
#[AllowMockObjectsWithoutExpectations]
class SeasonArchiveServiceTest extends TestCase
{
    /** @var SeasonArchiveRepositoryInterface&\PHPUnit\Framework\MockObject\MockObject */
    private SeasonArchiveRepositoryInterface $mockRepository;
    private SeasonArchiveService $service;

    protected function setUp(): void
    {
        $this->mockRepository = $this->createMock(SeasonArchiveRepositoryInterface::class);
        $this->mockRepository->method('getTeamConferences')->willReturn([]);
        $this->service = new SeasonArchiveService($this->mockRepository);
    }

    public function testBuildSeasonLabelForSeasonOne(): void
    {
        $label = $this->service->buildSeasonLabel(1989);
        $this->assertSame('Season I (1988-89)', $label);
    }

    public function testBuildSeasonLabelForSeasonEighteen(): void
    {
        $label = $this->service->buildSeasonLabel(2006);
        $this->assertSame('Season XVIII (2005-06)', $label);
    }

    public function testBuildSeasonLabelForSeasonTen(): void
    {
        $label = $this->service->buildSeasonLabel(1998);
        $this->assertSame('Season X (1997-98)', $label);
    }

    public function testBuildSeasonLabelForSeasonNineteen(): void
    {
        $label = $this->service->buildSeasonLabel(2007);
        $this->assertSame('Season XIX (2006-07)', $label);
    }

    public function testGetSeasonDetailReturnsNullForInvalidYear(): void
    {
        $result = $this->service->getSeasonDetail(1980);
        $this->assertNull($result);
    }

    public function testGetSeasonDetailReturnsNullForYearWithNoAwardsData(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([]);

        $result = $this->service->getSeasonDetail(2010);
        $this->assertNull($result);
    }

    public function testGetSeasonDetailReturnsNullWhenNoAwards(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNull($result);
    }

    public function testGetSeasonDetailReturnsDataForValidYear(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Arvydas Sabonis', 'pid' => 100, 'table_id' => 76],
            ['year' => 1989, 'award' => 'Defensive Player of the Year (1st)', 'name' => 'Hakeem Olajuwon', 'pid' => null, 'table_id' => 77],
            ['year' => 1989, 'award' => 'Rookie of the Year (1st)', 'name' => 'Test Rookie', 'pid' => null, 'table_id' => 78],
            ['year' => 1989, 'award' => '6th Man Award (1st)', 'name' => 'Test SixthMan', 'pid' => null, 'table_id' => 79],
            ['year' => 1989, 'award' => 'IBL Finals MVP', 'name' => 'Test FinalsMVP', 'pid' => null, 'table_id' => 80],
            ['year' => 1989, 'award' => 'Scoring Leader (1st)', 'name' => 'Test Scorer', 'pid' => null, 'table_id' => 81],
            ['year' => 1989, 'award' => 'Rebounding Leader (1st)', 'name' => 'Test Rebounder', 'pid' => null, 'table_id' => 82],
            ['year' => 1989, 'award' => 'Assists Leader (1st)', 'name' => 'Test Assister', 'pid' => null, 'table_id' => 83],
            ['year' => 1989, 'award' => 'Steals Leader (1st)', 'name' => 'Test Stealer', 'pid' => null, 'table_id' => 84],
            ['year' => 1989, 'award' => 'Blocks Leader (1st)', 'name' => 'Test Blocker', 'pid' => null, 'table_id' => 85],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([
            ['year' => 1989, 'round' => 4, 'winner' => 'Clippers', 'loser' => 'Raptors', 'winner_games' => 4, 'loser_games' => 3],
        ]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([
            ['year' => '<B>1989</B>', 'name' => 'Rockets', 'award' => '<B>IBL HEAT Champions</b>', 'id' => 11],
        ]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([
            ['year' => 1988, 'currentname' => 'Clippers', 'namethatyear' => 'Clippers', 'wins' => 10, 'losses' => 2, 'table_id' => 13],
        ]);
        $this->mockRepository->method('getTeamColors')->willReturn([
            'Clippers' => ['color1' => 'C8102E', 'color2' => 'FFFFFF', 'teamid' => 5],
        ]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame(1989, $result['year']);
        $this->assertSame('Season I (1988-89)', $result['label']);
        $this->assertSame('Arvydas Sabonis', $result['majorAwards']['mvp']);
        $this->assertSame('Hakeem Olajuwon', $result['majorAwards']['dpoy']);
        $this->assertSame('Test Scorer', $result['statisticalLeaders']['scoring']);
        $this->assertSame('Clippers', $result['tournaments']['iblFinalsWinner']);
        $this->assertSame('Raptors', $result['tournaments']['iblFinalsLoser']);
        $this->assertSame(3, $result['tournaments']['iblFinalsLoserGames']);

        // Verify new fields exist
        $this->assertArrayHasKey('playerIds', $result);
        $this->assertArrayHasKey('teamIds', $result);
        $this->assertArrayHasKey('allStarCoaches', $result);
        $this->assertSame(100, $result['playerIds']['Arvydas Sabonis']);
        $this->assertSame(5, $result['teamIds']['Clippers']);
    }

    public function testGetSeasonDetailPrefersEraTeamColorsForThatSeason(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1995, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([
            'Nets' => ['color1' => 'AAAAAA', 'color2' => 'BBBBBB', 'teamid' => 4],
            'Clippers' => ['color1' => 'C8102E', 'color2' => 'FFFFFF', 'teamid' => 5],
        ]);
        $this->mockRepository->method('getTeamColorsByYear')->willReturn([
            1995 => [
                'Nets' => ['color1' => '000000', 'color2' => 'FFFFFF', 'teamid' => 4],
                'Supersonics' => ['color1' => '00653A', 'color2' => 'FFC200', 'teamid' => 22],
            ],
        ]);

        $result = $this->service->getSeasonDetail(1995);

        $this->assertNotNull($result);
        $this->assertSame('000000', $result['teamColors']['Nets']['color1']);
        $this->assertSame(22, $result['teamIds']['Supersonics']);
        $this->assertSame('C8102E', $result['teamColors']['Clippers']['color1']);
    }

    public function testGetSeasonDetailUsesHeatYearMinusOne(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        // Verify that getHeatWinLossByYear is called with year - 1
        $this->mockRepository->expects($this->once())
            ->method('getHeatWinLossByYear')
            ->with(1988)
            ->willReturn([]);

        $this->service->getSeasonDetail(1989);
    }

    public function testGetTeamAwardsByYearReceivesHeatYear(): void
    {
        $mockRepo = $this->createMock(SeasonArchiveRepositoryInterface::class);
        $mockRepo->method('getTeamConferences')->willReturn([]);
        $mockRepo->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $mockRepo->method('getPlayoffResultsByYear')->willReturn([]);
        $mockRepo->method('getAllGmAwardsWithTeams')->willReturn([]);
        $mockRepo->method('getAllGmTenuresWithTeams')->willReturn([]);
        $mockRepo->method('getHeatWinLossByYear')->willReturn([]);
        $mockRepo->method('getTeamColors')->willReturn([]);

        $mockRepo->expects($this->once())
            ->method('getTeamAwardsByYear')
            ->with(1989, 1988)
            ->willReturn([]);

        $service = new SeasonArchiveService($mockRepo);
        $service->getSeasonDetail(1989);
    }

    public function testExtractAwardHandlesTrailingWhitespace(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => "One-on-One Tournament Champion\n", 'name' => 'Test Player', 'pid' => null, 'table_id' => 1],
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 2],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame('Test Player', $result['tournaments']['oneOnOneChampion']);
    }

    public function testGmOfYearFromNormalizedData(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1990, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([
            ['year' => 1990, 'award' => 'GM of the Year', 'gm_display_name' => 'Ross Gates', 'team_name' => 'Bulls', 'table_id' => 8],
            ['year' => 1993, 'award' => 'GM of the Year', 'gm_display_name' => 'Ross Gates', 'team_name' => 'Bulls', 'table_id' => 9],
        ]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        $result = $this->service->getSeasonDetail(1990);
        $this->assertNotNull($result);
        $this->assertSame(['name' => 'Ross Gates', 'team' => 'Bulls'], $result['majorAwards']['gmOfYear']);
    }

    public function testGmOfYearReturnsEmptyWhenNotFound(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([
            ['year' => 1990, 'award' => 'GM of the Year', 'gm_display_name' => 'Ross Gates', 'team_name' => 'Bulls', 'table_id' => 8],
        ]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame(['name' => '', 'team' => ''], $result['majorAwards']['gmOfYear']);
    }

    public function testTeamAwardsHtmlStrippedAndCategorized(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([
            ['year' => '<B>1989</B>', 'name' => 'Clippers', 'award' => '<B>Pacific Division Champions</b>', 'id' => 5],
            ['year' => '<B>1989</B>', 'name' => 'Clippers', 'award' => '<B>IBL Champions</b>', 'id' => 8],
        ]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertArrayHasKey('Pacific Division Champions', $result['teamAwards']);
        $this->assertSame('Clippers', $result['teamAwards']['Pacific Division Champions']);
        $this->assertArrayHasKey('IBL Champions', $result['teamAwards']);
        $this->assertSame('Clippers', $result['teamAwards']['IBL Champions']);
    }

    public function testChallongeHeatUrlGeneration(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        // Season I (1989): HEAT year = 1988
        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame('https://challonge.com/IBLheat88', $result['tournaments']['heatUrl']);
        $this->assertSame('https://challonge.com/iblplayoffs1989', $result['tournaments']['playoffsUrl']);
    }

    public function testChallongeHeatUrl1994Exception(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1995, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        // Season VII (1995): HEAT year = 1994, uses lowercase
        $result = $this->service->getSeasonDetail(1995);
        $this->assertNotNull($result);
        $this->assertSame('https://challonge.com/iblheat94', $result['tournaments']['heatUrl']);
    }

    public function testGetAllSeasonsReturnsSeasonsSortedDescending(): void
    {
        $this->mockRepository->method('getAllSeasonYears')->willReturn([1989, 1990, 1991]);
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);

        $seasons = $this->service->getAllSeasons();

        $this->assertCount(3, $seasons);
        $this->assertSame(1991, $seasons[0]['year']);
        $this->assertSame(1990, $seasons[1]['year']);
        $this->assertSame(1989, $seasons[2]['year']);
    }

    public function testGetAllSeasonsTakesMvpPidFromThatSeasonsAwardRow(): void
    {
        $this->mockRepository->method('getAllSeasonYears')->willReturn([1989, 1990]);
        $this->mockRepository->method('getAwardsByYear')->willReturnCallback(static fn (int $year): array => [
            ['year' => $year, 'award' => 'Most Valuable Player (1st)', 'name' => 'Shared Name', 'pid' => $year === 1989 ? 51 : 52, 'table_id' => $year],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);

        $seasons = $this->service->getAllSeasons();

        $this->assertSame([52, 51], array_column($seasons, 'mvpPid'));
    }

    public function testGetAllSeasonsSkipsYear1988(): void
    {
        $this->mockRepository->method('getAllSeasonYears')->willReturn([1988, 1989]);
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);

        $seasons = $this->service->getAllSeasons();

        $this->assertCount(1, $seasons);
        $this->assertSame(1989, $seasons[0]['year']);
    }

    public function testPlayoffBracketGroupedByRound(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([
            ['year' => 1989, 'round' => 1, 'winner' => 'Raptors', 'loser' => 'Pelicans', 'winner_games' => 3, 'loser_games' => 0],
            ['year' => 1989, 'round' => 1, 'winner' => 'Heat', 'loser' => 'Sting', 'winner_games' => 3, 'loser_games' => 0],
            ['year' => 1989, 'round' => 2, 'winner' => 'Raptors', 'loser' => 'Nets', 'winner_games' => 4, 'loser_games' => 3],
            ['year' => 1989, 'round' => 4, 'winner' => 'Clippers', 'loser' => 'Raptors', 'winner_games' => 4, 'loser_games' => 3],
        ]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);

        $bracket = $result['playoffBracket'];
        $this->assertArrayHasKey(1, $bracket);
        $this->assertArrayHasKey(2, $bracket);
        $this->assertArrayHasKey(4, $bracket);
        $this->assertCount(2, $bracket[1]);
        $this->assertCount(1, $bracket[2]);
        $this->assertCount(1, $bracket[4]);
        $this->assertSame('Raptors', $bracket[1][0]['winner']);
        $this->assertSame('Clippers', $bracket[4][0]['winner']);
    }

    public function testAllStarRostersExtracted(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
            ['year' => 1989, 'award' => 'Eastern Conference All-Star', 'name' => 'Player East 1', 'pid' => null, 'table_id' => 2],
            ['year' => 1989, 'award' => 'Eastern Conference All-Star', 'name' => 'Player East 2', 'pid' => null, 'table_id' => 3],
            ['year' => 1989, 'award' => 'Western Conference All-Star', 'name' => 'Player West 1', 'pid' => null, 'table_id' => 4],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertCount(2, $result['allStarRosters']['east']);
        $this->assertCount(1, $result['allStarRosters']['west']);
        $this->assertSame('Player East 1', $result['allStarRosters']['east'][0]);
    }

    public function testPlayerIdsCollectedFromAllSources(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'MVP Player', 'pid' => 1, 'table_id' => 1],
            ['year' => 1989, 'award' => 'All-League First Team', 'name' => 'Team Player', 'pid' => 2, 'table_id' => 2],
            ['year' => 1989, 'award' => 'IBL Champion', 'name' => 'Roster Player', 'pid' => 3, 'table_id' => 3],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame(['MVP Player' => 1, 'Team Player' => 2, 'Roster Player' => 3], $result['playerIds']);
    }

    public function testPaddedAwardNameStillLinksAndCountsAsAWinner(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Slam Dunk Competition - Winner', 'name' => 'Padded Dunker ', 'pid' => 10, 'table_id' => 1],
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Shared Name', 'pid' => 51, 'table_id' => 2],
            ['year' => 1989, 'award' => 'All-League First Team', 'name' => 'Shared Name ', 'pid' => 52, 'table_id' => 3],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame(['Padded Dunker' => 10], $result['playerIds']);
    }

    public function testPlayerNamesAutoCollectedFromAllExtractAwardCalls(): void
    {
        $this->mockRepository->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'MVP Player', 'pid' => 1, 'table_id' => 1],
            ['year' => 1989, 'award' => 'Scoring Leader (1st)', 'name' => 'Scorer', 'pid' => 2, 'table_id' => 2],
            ['year' => 1989, 'award' => 'All-Star Game MVP', 'name' => 'ASG MVP', 'pid' => 3, 'table_id' => 3],
            ['year' => 1989, 'award' => 'One-on-One Tournament Champion', 'name' => '1v1 Champ', 'pid' => 4, 'table_id' => 4],
            ['year' => 1989, 'award' => 'All-League First Team', 'name' => 'First Teamer', 'pid' => 5, 'table_id' => 5],
            ['year' => 1989, 'award' => 'All-Defensive Team (1st)', 'name' => 'Defender', 'pid' => 6, 'table_id' => 6],
            ['year' => 1989, 'award' => 'All-Rookie Team (1st)', 'name' => 'Rookie', 'pid' => 7, 'table_id' => 7],
            ['year' => 1989, 'award' => 'IBL Champion', 'name' => 'Champ Player', 'pid' => 8, 'table_id' => 8],
            ['year' => 1989, 'award' => 'Eastern Conference All-Star', 'name' => 'East Star', 'pid' => 9, 'table_id' => 9],
            ['year' => 1989, 'award' => 'Slam Dunk Competition - Winner', 'name' => 'Dunker', 'pid' => 10, 'table_id' => 10],
            ['year' => 1989, 'award' => 'Three-Point Contest', 'name' => 'Shooter', 'pid' => 11, 'table_id' => 11],
        ]);
        $this->mockRepository->method('getPlayoffResultsByYear')->willReturn([]);
        $this->mockRepository->method('getTeamAwardsByYear')->willReturn([]);
        $this->mockRepository->method('getAllGmAwardsWithTeams')->willReturn([]);
        $this->mockRepository->method('getAllGmTenuresWithTeams')->willReturn([]);
        $this->mockRepository->method('getHeatWinLossByYear')->willReturn([]);
        $this->mockRepository->method('getTeamColors')->willReturn([]);

        $result = $this->service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame([
            'MVP Player' => 1,
            'Scorer' => 2,
            'ASG MVP' => 3,
            '1v1 Champ' => 4,
            'First Teamer' => 5,
            'Defender' => 6,
            'Rookie' => 7,
            'Champ Player' => 8,
            'East Star' => 9,
            'Dunker' => 10,
            'Shooter' => 11,
        ], $result['playerIds']);
    }

    public function testAccumulatorResetsBetweenCalls(): void
    {
        $stubRepo = self::createStub(SeasonArchiveRepositoryInterface::class);
        $stubRepo->method('getTeamConferences')->willReturn([]);
        $stubRepo->method('getPlayoffResultsByYear')->willReturn([]);
        $stubRepo->method('getTeamAwardsByYear')->willReturn([]);
        $stubRepo->method('getAllGmAwardsWithTeams')->willReturn([]);
        $stubRepo->method('getAllGmTenuresWithTeams')->willReturn([]);
        $stubRepo->method('getHeatWinLossByYear')->willReturn([]);
        $stubRepo->method('getTeamColors')->willReturn([]);

        $callCount = 0;
        $stubRepo->method('getAwardsByYear')->willReturnCallback(
            static function (int $year) use (&$callCount): array {
                $callCount++;
                if ($callCount === 1) {
                    return [
                        ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Season1 MVP', 'pid' => 1, 'table_id' => 1],
                    ];
                }

                return [
                    ['year' => 1990, 'award' => 'Most Valuable Player (1st)', 'name' => 'Season2 MVP', 'pid' => 2, 'table_id' => 2],
                ];
            },
        );

        $service = new SeasonArchiveService($stubRepo);
        $first = $service->getSeasonDetail(1989);
        $second = $service->getSeasonDetail(1990);

        $this->assertNotNull($first);
        $this->assertNotNull($second);
        $this->assertSame(['Season1 MVP' => 1], $first['playerIds']);
        $this->assertSame(['Season2 MVP' => 2], $second['playerIds']);
    }

    public function testReusedInstanceCollectsSameNamesAsFreshInstance(): void
    {
        $awards1989 = [
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Season1 MVP', 'pid' => 1, 'table_id' => 1],
        ];
        $awards1990 = [
            ['year' => 1990, 'award' => 'Most Valuable Player (1st)', 'name' => 'Season2 MVP', 'pid' => 2, 'table_id' => 2],
        ];

        $buildRepo = static function (array $awards) {
            $repo = self::createStub(SeasonArchiveRepositoryInterface::class);
            $repo->method('getTeamConferences')->willReturn([]);
            $repo->method('getAwardsByYear')->willReturn($awards);
            $repo->method('getPlayoffResultsByYear')->willReturn([]);
            $repo->method('getTeamAwardsByYear')->willReturn([]);
            $repo->method('getAllGmAwardsWithTeams')->willReturn([]);
            $repo->method('getAllGmTenuresWithTeams')->willReturn([]);
            $repo->method('getHeatWinLossByYear')->willReturn([]);
            $repo->method('getTeamColors')->willReturn([]);

            return $repo;
        };

        // Fresh single-call instance for 1990: the reference links.
        $fresh = (new SeasonArchiveService($buildRepo($awards1990)))->getSeasonDetail(1990);

        // Reused instance: 1989 first (potential contaminant), then 1990 on the SAME instance.
        $callCount = 0;
        $reusedRepo = self::createStub(SeasonArchiveRepositoryInterface::class);
        $reusedRepo->method('getTeamConferences')->willReturn([]);
        $reusedRepo->method('getPlayoffResultsByYear')->willReturn([]);
        $reusedRepo->method('getTeamAwardsByYear')->willReturn([]);
        $reusedRepo->method('getAllGmAwardsWithTeams')->willReturn([]);
        $reusedRepo->method('getAllGmTenuresWithTeams')->willReturn([]);
        $reusedRepo->method('getHeatWinLossByYear')->willReturn([]);
        $reusedRepo->method('getTeamColors')->willReturn([]);
        $reusedRepo->method('getAwardsByYear')->willReturnCallback(
            static function (int $year) use ($awards1989, $awards1990, &$callCount): array {
                $callCount++;

                return $callCount === 1 ? $awards1989 : $awards1990;
            },
        );

        $service = new SeasonArchiveService($reusedRepo);
        $service->getSeasonDetail(1989);
        $reused = $service->getSeasonDetail(1990);

        // No 'Season1 MVP' may carry over from the first call.
        $this->assertNotNull($fresh);
        $this->assertNotNull($reused);
        $this->assertSame(['Season2 MVP' => 2], $fresh['playerIds']);
        $this->assertSame($fresh['playerIds'], $reused['playerIds']);
    }

    public function testAllStarCoachesIncludedInSeasonDetail(): void
    {
        $mockRepo = $this->createMock(SeasonArchiveRepositoryInterface::class);
        $mockRepo->method('getTeamConferences')->willReturn([
            'Bulls' => 'Eastern',
            'Clippers' => 'Western',
        ]);
        $mockRepo->method('getAwardsByYear')->willReturn([
            ['year' => 1990, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $mockRepo->method('getPlayoffResultsByYear')->willReturn([]);
        $mockRepo->method('getTeamAwardsByYear')->willReturn([]);
        $mockRepo->method('getAllGmAwardsWithTeams')->willReturn([
            ['year' => 1990, 'award' => 'ASG Head Coach', 'gm_display_name' => 'Ross Gates', 'team_name' => 'Bulls', 'table_id' => 1],
            ['year' => 1990, 'award' => 'ASG Head Coach', 'gm_display_name' => 'Brandon Tomyoy', 'team_name' => 'Clippers', 'table_id' => 2],
        ]);
        $mockRepo->method('getAllGmTenuresWithTeams')->willReturn([]);
        $mockRepo->method('getHeatWinLossByYear')->willReturn([]);
        $mockRepo->method('getTeamColors')->willReturn([]);

        $service = new SeasonArchiveService($mockRepo);
        $result = $service->getSeasonDetail(1990);
        $this->assertNotNull($result);
        $this->assertArrayHasKey('allStarCoaches', $result);
        $this->assertSame(['Ross Gates'], $result['allStarCoaches']['east']);
        $this->assertSame(['Brandon Tomyoy'], $result['allStarCoaches']['west']);
    }

    public function testAllStarCoachesHandlesCoHeadCoach(): void
    {
        $mockRepo = $this->createMock(SeasonArchiveRepositoryInterface::class);
        $mockRepo->method('getTeamConferences')->willReturn([
            'Grizzlies' => 'Western',
            'Sting' => 'Eastern',
        ]);
        $mockRepo->method('getAwardsByYear')->willReturn([
            ['year' => 2003, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $mockRepo->method('getPlayoffResultsByYear')->willReturn([]);
        $mockRepo->method('getTeamAwardsByYear')->willReturn([]);
        $mockRepo->method('getAllGmAwardsWithTeams')->willReturn([
            ['year' => 2003, 'award' => 'ASG Co-Head Coach', 'gm_display_name' => 'RJ Lilley', 'team_name' => 'Grizzlies', 'table_id' => 1],
            ['year' => 2003, 'award' => 'ASG Head Coach', 'gm_display_name' => 'Mel Baltazar', 'team_name' => 'Sting', 'table_id' => 2],
        ]);
        $mockRepo->method('getAllGmTenuresWithTeams')->willReturn([]);
        $mockRepo->method('getHeatWinLossByYear')->willReturn([]);
        $mockRepo->method('getTeamColors')->willReturn([]);

        $service = new SeasonArchiveService($mockRepo);
        $result = $service->getSeasonDetail(2003);
        $this->assertNotNull($result);
        // Mel Baltazar is head coach of Sting (Eastern), RJ Lilley is co-head coach of Grizzlies (Western)
        $this->assertSame(['Mel Baltazar'], $result['allStarCoaches']['east']);
        $this->assertSame(['RJ Lilley'], $result['allStarCoaches']['west']);
    }

    public function testAllStarCoachesEmptyWhenNoCoachesForYear(): void
    {
        $mockRepo = $this->createMock(SeasonArchiveRepositoryInterface::class);
        $mockRepo->method('getTeamConferences')->willReturn([]);
        $mockRepo->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $mockRepo->method('getPlayoffResultsByYear')->willReturn([]);
        $mockRepo->method('getTeamAwardsByYear')->willReturn([]);
        $mockRepo->method('getAllGmAwardsWithTeams')->willReturn([]);
        $mockRepo->method('getAllGmTenuresWithTeams')->willReturn([]);
        $mockRepo->method('getHeatWinLossByYear')->willReturn([]);
        $mockRepo->method('getTeamColors')->willReturn([]);

        $service = new SeasonArchiveService($mockRepo);
        $result = $service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame([], $result['allStarCoaches']['east']);
        $this->assertSame([], $result['allStarCoaches']['west']);
    }

    public function testIblChampionCoachFoundByTeamAndTenure(): void
    {
        $mockRepo = $this->createMock(SeasonArchiveRepositoryInterface::class);
        $mockRepo->method('getTeamConferences')->willReturn([]);
        $mockRepo->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $mockRepo->method('getPlayoffResultsByYear')->willReturn([
            ['year' => 1989, 'round' => 4, 'winner' => 'Clippers', 'loser' => 'Raptors', 'winner_games' => 4, 'loser_games' => 3],
        ]);
        $mockRepo->method('getTeamAwardsByYear')->willReturn([]);
        $mockRepo->method('getAllGmAwardsWithTeams')->willReturn([]);
        $mockRepo->method('getAllGmTenuresWithTeams')->willReturn([
            ['gm_display_name' => 'Brandon Tomyoy', 'start_season_year' => 1988, 'end_season_year' => null, 'team_name' => 'Clippers'],
            ['gm_display_name' => 'Ross Gates', 'start_season_year' => 1988, 'end_season_year' => null, 'team_name' => 'Bulls'],
        ]);
        $mockRepo->method('getHeatWinLossByYear')->willReturn([]);
        $mockRepo->method('getTeamColors')->willReturn([]);

        $service = new SeasonArchiveService($mockRepo);
        $result = $service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame('Brandon Tomyoy', $result['iblChampionCoach']);
    }

    public function testIblChampionCoachRespectsYearTenure(): void
    {
        $mockRepo = $this->createMock(SeasonArchiveRepositoryInterface::class);
        $mockRepo->method('getTeamConferences')->willReturn([]);
        $mockRepo->method('getAwardsByYear')->willReturn([
            ['year' => 2000, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $mockRepo->method('getPlayoffResultsByYear')->willReturn([
            ['year' => 2000, 'round' => 4, 'winner' => 'Lakers', 'loser' => 'Raptors', 'winner_games' => 4, 'loser_games' => 2],
        ]);
        $mockRepo->method('getTeamAwardsByYear')->willReturn([]);
        $mockRepo->method('getAllGmAwardsWithTeams')->willReturn([]);
        $mockRepo->method('getAllGmTenuresWithTeams')->willReturn([
            ['gm_display_name' => 'Tony (Tek)', 'start_season_year' => 1988, 'end_season_year' => 1999, 'team_name' => 'Lakers'],
            ['gm_display_name' => 'Andre Ivarsson', 'start_season_year' => 1999, 'end_season_year' => null, 'team_name' => 'Lakers'],
        ]);
        $mockRepo->method('getHeatWinLossByYear')->willReturn([]);
        $mockRepo->method('getTeamColors')->willReturn([]);

        $service = new SeasonArchiveService($mockRepo);
        $result = $service->getSeasonDetail(2000);
        $this->assertNotNull($result);
        // Year 2000 falls in "1999-Present" tenure, so Andre Ivarsson is the coach
        $this->assertSame('Andre Ivarsson', $result['iblChampionCoach']);
    }

    public function testIblChampionCoachEmptyWhenNoChampion(): void
    {
        $mockRepo = $this->createMock(SeasonArchiveRepositoryInterface::class);
        $mockRepo->method('getTeamConferences')->willReturn([]);
        $mockRepo->method('getAwardsByYear')->willReturn([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Test MVP', 'pid' => null, 'table_id' => 1],
        ]);
        $mockRepo->method('getPlayoffResultsByYear')->willReturn([]);
        $mockRepo->method('getTeamAwardsByYear')->willReturn([]);
        $mockRepo->method('getAllGmAwardsWithTeams')->willReturn([]);
        $mockRepo->method('getAllGmTenuresWithTeams')->willReturn([]);
        $mockRepo->method('getHeatWinLossByYear')->willReturn([]);
        $mockRepo->method('getTeamColors')->willReturn([]);

        $service = new SeasonArchiveService($mockRepo);
        $result = $service->getSeasonDetail(1989);
        $this->assertNotNull($result);
        $this->assertSame('', $result['iblChampionCoach']);
    }

    public function testPlayerIdsComeFromAwardRows(): void
    {
        $result = $this->detailForAwards([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Linked Winner', 'pid' => 41, 'table_id' => 1],
            ['year' => 1989, 'award' => 'Scoring Leader (1st)', 'name' => 'Linked Winner', 'pid' => 41, 'table_id' => 2],
            ['year' => 1989, 'award' => 'Assists Leader (1st)', 'name' => 'Unknown Winner', 'pid' => null, 'table_id' => 3],
        ]);

        $this->assertSame('Unknown Winner', $result['statisticalLeaders']['assists']);
        $this->assertSame(['Linked Winner' => 41], $result['playerIds']);
    }

    public function testPlayerIdsOmitNameHeldByTwoPids(): void
    {
        $result = $this->detailForAwards([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Shared Name', 'pid' => 51, 'table_id' => 1],
            ['year' => 1989, 'award' => 'Scoring Leader (1st)', 'name' => 'Shared Name', 'pid' => 52, 'table_id' => 2],
            ['year' => 1989, 'award' => 'Assists Leader (1st)', 'name' => 'Only One', 'pid' => 53, 'table_id' => 3],
        ]);

        $this->assertSame('Shared Name', $result['majorAwards']['mvp']);
        $this->assertSame(['Only One' => 53], $result['playerIds']);
    }

    /**
     * @param list<array{year: int, award: string, name: string, pid: int|null, table_id: int}> $awards
     * @return array<string, mixed>
     */
    private function detailForAwards(array $awards): array
    {
        $repo = self::createStub(SeasonArchiveRepositoryInterface::class);
        $repo->method('getAwardsByYear')->willReturn($awards);

        $result = (new SeasonArchiveService($repo))->getSeasonDetail(1989);
        $this->assertNotNull($result);

        return $result;
    }

    /**
     * @return array<string, array{list<int|null>}>
     */
    public static function mixedPidProvider(): array
    {
        return [
            'row without pid comes first' => [[null, 61]],
            'row without pid comes last' => [[61, null]],
        ];
    }

    /**
     * @param list<int|null> $pids
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('mixedPidProvider')]
    public function testPlayerIdsOmitNameWithAnyRowLackingAPid(array $pids): void
    {
        $result = $this->detailForAwards([
            ['year' => 1989, 'award' => 'Most Valuable Player (1st)', 'name' => 'Half Linked', 'pid' => $pids[0], 'table_id' => 1],
            ['year' => 1989, 'award' => 'Scoring Leader (1st)', 'name' => 'Half Linked', 'pid' => $pids[1], 'table_id' => 2],
            ['year' => 1989, 'award' => 'Assists Leader (1st)', 'name' => 'Only One', 'pid' => 62, 'table_id' => 3],
        ]);

        $this->assertSame(['Only One' => 62], $result['playerIds']);
    }
}
