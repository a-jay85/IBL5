<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use League\LeagueContext;
use PHPUnit\Framework\Attributes\Group;
use Team\Team;
use Team\TeamPageDataPreparer;
use Team\TeamRepository;
use Team\TeamService;
use Team\Views\CurrentSeasonView;
use Tests\WideUnit\Mocks\TestDataFactory;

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
