<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use League\LeagueContext;
use PHPUnit\Framework\Attributes\Group;
use Season\Season;
use Standings\StandingsRepository;
use Updater\OlympicsFlatStandingsUpdater;
use Updater\PowerRankingsUpdater;

/**
 * Olympics standings and power rankings from real schedule rows, through the
 * real date window. Every Olympics game is dated in August of the ending year.
 * literal-check: '2026-07-31'..'2026-09-01' -> ibl_olympics_schedule.game_date date
 */
#[Group('database')]
final class OlympicsStandingsPressTest extends DatabaseTestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        // The DatabaseTestCase transaction restores these on rollback.
        $this->db->query('DELETE FROM `ibl_olympics_schedule`');
        $this->db->query('DELETE FROM `ibl_olympics_standings`');
        $this->db->query('DELETE FROM `ibl_olympics_power`');
        $this->db->query(
            "INSERT INTO `ibl_olympics_team_info` (teamid, team_name) VALUES (1, 'Eagles'), (2, 'Maple')
             ON DUPLICATE KEY UPDATE team_name = VALUES(team_name)"
        );
    }

    protected function tearDown(): void
    {
        \Database\BaseMysqliRepository::clearSharedLeagueContext();
        parent::tearDown();
    }

    public function testPressCountsAugustGames(): void
    {
        $this->insertGame('2026-08-01', 1, 90, 2, 80);
        $this->insertGame('2026-08-31', 2, 70, 1, 95);

        $this->press();

        $this->assertRecord(1, 2, 0);
        $this->assertRecord(2, 0, 2);
        self::assertSame(0, (int) $this->standingsRow(1)['games_unplayed']);
        self::assertSame(0, (int) $this->standingsRow(2)['games_unplayed']);
    }

    public function testPressIgnoresGamesOutsideAugust(): void
    {
        $this->insertGame('2026-07-31', 2, 90, 1, 80);
        $this->insertGame('2026-08-15', 1, 90, 2, 80);
        $this->insertGame('2026-09-01', 2, 90, 1, 80);

        $this->press();

        $this->assertRecord(1, 1, 0);
    }

    public function testPressKeepsBackfilledRecordThatMatchesTheSchedule(): void
    {
        $this->insertRow('ibl_olympics_standings', [
            'teamid' => 1,
            'team_name' => 'Eagles',
            'league_record' => '2-0',
            'wins' => 2,
            'losses' => 0,
        ]);
        $this->insertGame('2026-08-01', 1, 90, 2, 80);
        $this->insertGame('2026-08-31', 2, 70, 1, 95);

        $this->press();

        $this->assertRecord(1, 2, 0);
    }

    public function testOlympicsPowerRankingsCountAugustGames(): void
    {
        foreach ([1, 2] as $teamid) {
            $this->insertRow('ibl_olympics_power', [
                'teamid' => $teamid,
                'last_win' => 0,
                'last_loss' => 0,
                'streak' => 0,
            ]);
        }
        $this->insertGame('2026-08-01', 1, 90, 2, 80);
        $this->insertGame('2026-08-31', 2, 70, 1, 95);

        $updater = new PowerRankingsUpdater($this->db, $this->season(), null, $this->olympicsContext());
        ob_start();
        try {
            $updater->update();
        } finally {
            ob_end_clean();
        }

        self::assertSame(2, (int) $this->powerRow(1)['last_win']);
        self::assertSame(2, (int) $this->powerRow(2)['last_loss']);
    }

    private function press(): void
    {
        $repository = new StandingsRepository($this->db, $this->olympicsContext());
        $updater = new class ($repository, $this->season(), true) extends OlympicsFlatStandingsUpdater {
            protected function fetchTeamMap(): array
            {
                return [
                    1 => ['teamName' => 'Eagles', 'conference' => 'Group A', 'division' => ''],
                    2 => ['teamName' => 'Maple', 'conference' => 'Group A', 'division' => ''],
                ];
            }
        };

        $updater->update();
    }

    private function olympicsContext(): LeagueContext
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn(true);

        return $context;
    }

    private function season(): Season
    {
        // Season\Season is class-aliased to the mock in PHPUnit runs; set the fields explicitly.
        $season = new Season($this->db);
        $season->phase = 'Preseason';
        $season->beginningYear = 2025;
        $season->endingYear = 2026;

        return $season;
    }

    private function insertGame(string $date, int $visitor, int $visitorScore, int $home, int $homeScore): void
    {
        $this->insertRow('ibl_olympics_schedule', [
            'season_year' => 2026,
            'game_date' => $date,
            'visitor_teamid' => $visitor,
            'visitor_score' => $visitorScore,
            'home_teamid' => $home,
            'home_score' => $homeScore,
        ]);
    }

    private function assertRecord(int $teamid, int $wins, int $losses): void
    {
        $row = $this->standingsRow($teamid);
        self::assertSame($wins, (int) $row['wins'], "team {$teamid} wins");
        self::assertSame($losses, (int) $row['losses'], "team {$teamid} losses");
    }

    /**
     * @return array<string, mixed>
     */
    private function standingsRow(int $teamid): array
    {
        return $this->fetchTeamRow('ibl_olympics_standings', $teamid);
    }

    /**
     * @return array<string, mixed>
     */
    private function powerRow(int $teamid): array
    {
        return $this->fetchTeamRow('ibl_olympics_power', $teamid);
    }

    /**
     * @return array<string, mixed>
     */
    private function fetchTeamRow(string $table, int $teamid): array
    {
        $result = $this->db->query("SELECT * FROM `{$table}` WHERE teamid = {$teamid}");
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row, "{$table} row for team {$teamid}");

        return $row;
    }
}
