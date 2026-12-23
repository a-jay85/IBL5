<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use League\LeagueContext;
use PHPUnit\Framework\Attributes\Group;
use Season\Season;
use Standings\StandingsRepository;
use Team\Team;
use Team\TeamPageDataPreparer;
use Team\TeamRepository;
use Team\TeamService;
use Team\Views\CurrentSeasonView;
use Tests\WideUnit\Mocks\TestDataFactory;
use Updater\OlympicsFlatStandingsUpdater;

/**
 * Olympics Team page group positions, on the real ibl_olympics_* tables.
 * Fixture shape follows the Olympics rows in tests/e2e/fixtures/ci-seed.sql.
 */
#[Group('database')]
class TeamPageOlympicsPositionTest extends DatabaseTestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        // The DatabaseTestCase transaction restores these on rollback.
        $this->db->query('DELETE FROM `ibl_olympics_power`');
        $this->db->query('DELETE FROM `ibl_olympics_standings`');
    }

    protected function tearDown(): void
    {
        \Database\BaseMysqliRepository::clearSharedLeagueContext();
        parent::tearDown();
    }

    public function testOlympicsGroupConferencePositionRanksByWinPct(): void
    {
        $this->seedOlympicsFixture();

        $result = $this->preparer()->prepareCurrentSeasonData($this->team(94, 'Coqs'));

        self::assertNotNull($result);
        // Group B holds Bulls (0.500) then Coqs (0.250).
        self::assertSame(2, $result['conferencePosition']);
    }

    public function testOlympicsBlankDivisionPosition(): void
    {
        $this->seedOlympicsFixture();

        $result = $this->preparer()->prepareCurrentSeasonData($this->team(94, 'Coqs'));

        self::assertNotNull($result);
        self::assertNull($result['divisionPosition']);
    }

    public function testOlympicsCurrentSeasonCardShowsGroupPositionWithoutDivisionRow(): void
    {
        $this->seedOlympicsFixture();

        $result = $this->preparer()->prepareCurrentSeasonData($this->team(94, 'Coqs'));

        self::assertNotNull($result);
        $html = (new CurrentSeasonView())->render($result);
        self::assertStringContainsString('Group B (2nd)', $html);
        self::assertStringNotContainsString('>Division</span>', $html);
    }

    public function testUpdaterGamesBackReachesTheTeamCardWithoutMovingPosition(): void
    {
        $this->seedOlympicsTeam(91, 'Eagles', 'Group A', 0.0, 0, 0);
        $this->seedOlympicsTeam(92, 'Maple', 'Group A', 0.0, 0, 0);
        $this->seedOlympicsTeam(93, 'Bulls', 'Group B', 0.0, 0, 0);
        $this->seedOlympicsTeam(94, 'Coqs', 'Group A', 0.0, 0, 0);

        // Eagles 1-0, Maple 3-1, Coqs 1-3, all against Bulls.
        $games = [
            self::win(91, 93),
            self::win(92, 93),
            self::win(92, 93),
            self::win(92, 93),
            self::win(93, 92),
            self::win(94, 93),
            self::win(93, 94),
            self::win(93, 94),
            self::win(93, 94),
        ];
        // games_unplayed is unsigned: each played game must also be on the schedule.
        $this->scheduleGames($games);
        $this->updater($games)->update();

        $cards = [];
        foreach ([91 => 'Eagles', 92 => 'Maple', 94 => 'Coqs'] as $teamid => $name) {
            $card = $this->preparer()->prepareCurrentSeasonData($this->team($teamid, $name));
            self::assertNotNull($card);
            $cards[$teamid] = [$card['divisionGB'], $card['conferencePosition']];
        }

        self::assertSame([91 => [0.0, 1], 92 => [-0.5, 2], 94 => [1.5, 3]], $cards);
    }

    /**
     * @param list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> $games
     */
    private function scheduleGames(array $games): void
    {
        $this->db->query('DELETE FROM `ibl_olympics_schedule`');
        foreach ($games as $index => $game) {
            $this->insertRow('ibl_olympics_schedule', $game + [
                'id' => $index + 1,
                'game_date' => '2003-01-15',
                'season_year' => 2003,
                'box_id' => $index + 1,
                'uuid' => sprintf('e0000000-0000-0000-0000-%012d', $index + 1),
            ]);
        }
    }

    /**
     * @return array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}
     */
    private static function win(int $winner, int $loser): array
    {
        return ['visitor_teamid' => $winner, 'visitor_score' => 90, 'home_teamid' => $loser, 'home_score' => 80];
    }

    /**
     * The Olympics updater on the test connection, fed a fixed team map and game list.
     *
     * @param list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> $games
     */
    private function updater(array $games): OlympicsFlatStandingsUpdater
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn(true);
        $season = new Season($this->db);
        $season->phase = 'Regular Season';
        $season->beginningYear = 2002;
        $season->endingYear = 2003;
        $teamMap = [
            91 => ['conference' => 'Group A', 'division' => '', 'teamName' => 'Eagles'],
            92 => ['conference' => 'Group A', 'division' => '', 'teamName' => 'Maple'],
            93 => ['conference' => 'Group B', 'division' => '', 'teamName' => 'Bulls'],
            94 => ['conference' => 'Group A', 'division' => '', 'teamName' => 'Coqs'],
        ];

        return new class (new StandingsRepository($this->db, $context), $season, $teamMap, $games) extends OlympicsFlatStandingsUpdater {
            /**
             * @param array<int, array{conference: string, division: string, teamName: string}> $teamMap
             * @param list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> $games
             */
            public function __construct(
                StandingsRepository $repository,
                Season $season,
                private readonly array $teamMap,
                private readonly array $games,
            ) {
                parent::__construct($repository, $season, true);
            }

            protected function fetchTeamMap(): array
            {
                return $this->teamMap;
            }

            protected function fetchPlayedGames(): array
            {
                return $this->games;
            }
        };
    }

    private function seedOlympicsFixture(): void
    {
        $this->seedOlympicsTeam(91, 'Eagles', 'Group A', 0.750, 3, 1);
        $this->seedOlympicsTeam(92, 'Maple', 'Group A', 0.500, 2, 2);
        $this->seedOlympicsTeam(93, 'Bulls', 'Group B', 0.500, 2, 2);
        $this->seedOlympicsTeam(94, 'Coqs', 'Group B', 0.250, 1, 3);
    }

    private function seedOlympicsTeam(int $teamid, string $name, string $conference, float $pct, int $wins, int $losses): void
    {
        $this->insertRow('ibl_olympics_team_info', [
            'teamid' => $teamid,
            'team_city' => 'Test City',
            'team_name' => $name,
            'color1' => '000000',
            'color2' => 'FFFFFF',
            'arena' => 'Test Arena',
            'capacity' => 0,
            'owner_name' => 'GM Test',
            'owner_email' => 'gm@test',
        ]);
        $this->insertRow('ibl_olympics_standings', [
            'teamid' => $teamid,
            'team_name' => $name,
            'pct' => $pct,
            'league_record' => "$wins-$losses",
            'wins' => $wins,
            'losses' => $losses,
            'conference' => $conference,
            'conf_gb' => 0.0,
            'division' => '',
            'div_gb' => 0.0,
        ]);
        $this->insertRow('ibl_olympics_power', [
            'teamid' => $teamid,
            'last_win' => 0,
            'last_loss' => 0,
            'streak' => 0,
        ]);
    }

    private function preparer(): TeamPageDataPreparer
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn(true);
        $service = new TeamService($this->db, new TeamRepository($this->db, $context), $context);
        $preparer = (new \ReflectionProperty(TeamService::class, 'preparer'))->getValue($service);
        self::assertInstanceOf(TeamPageDataPreparer::class, $preparer);

        return $preparer;
    }

    private function team(int $teamid, string $name): Team
    {
        return Team::initialize($this->db, TestDataFactory::createTeam([
            'teamid' => $teamid, 'team_name' => $name, 'team_city' => 'Test City',
            'color1' => '000000', 'color2' => 'FFFFFF',
            'arena' => 'Test Arena', 'capacity' => 0, 'owner_name' => 'GM Test',
        ]));
    }
}
