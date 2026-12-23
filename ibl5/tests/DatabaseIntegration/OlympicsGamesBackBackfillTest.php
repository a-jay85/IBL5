<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

/**
 * The migration that recomputes games back on stored ibl_olympics_standings rows.
 * Record pairs match OlympicsFlatStandingsUpdaterTest.
 */
#[Group('database')]
class OlympicsGamesBackBackfillTest extends DatabaseTestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        // The DatabaseTestCase transaction restores these on rollback.
        $this->db->query('DELETE FROM `ibl_olympics_standings`');
        $this->db->query(
            "INSERT IGNORE INTO `ibl_olympics_team_info` (teamid, team_city, team_name, color1, color2, uuid) VALUES
                (1, 'USA', 'Eagles', '002868', 'BF0A30', 'd0000000-0000-0000-0000-000000000001'),
                (2, 'Canada', 'Maple', 'FF0000', 'FFFFFF', 'd0000000-0000-0000-0000-000000000002'),
                (3, 'Spain', 'Bulls', 'AA151B', 'F1BF00', 'd0000000-0000-0000-0000-000000000003'),
                (4, 'France', 'Coqs', '002395', 'ED2939', 'd0000000-0000-0000-0000-000000000004')",
        );
    }

    public function testBackfillComputesGamesBackFromTheGroupLeader(): void
    {
        $this->seedBlankDivisionRows();

        $this->runMigration();

        self::assertSame($this->expectedBlankDivisionValues(), $this->storedGamesBack());
    }

    public function testBackfillUsesTheDivisionLeaderWhenDivisionIsSet(): void
    {
        $this->seedStanding(1, 'Group A', 'A1', 2, 2, 0.0);
        $this->seedStanding(2, 'Group A', 'A2', 1, 3, 0.0);

        $this->runMigration();

        self::assertSame(['conf_gb' => 1.0, 'div_gb' => 0.0], $this->storedGamesBack()[2]);
    }

    public function testBackfillIsIdempotentAndAcceptsAnEmptyTable(): void
    {
        $this->runMigration();
        self::assertSame([], $this->storedGamesBack());

        $this->seedBlankDivisionRows();
        $this->runMigration();
        $this->runMigration();

        self::assertSame($this->expectedBlankDivisionValues(), $this->storedGamesBack());
    }

    private function seedBlankDivisionRows(): void
    {
        $this->seedStanding(1, 'Group A', '', 2, 2, 0.0);
        $this->seedStanding(2, 'Group A', '', 1, 3, 0.0);
        // insertRow() cannot bind NULL, so clear the pair afterwards.
        $this->db->query('UPDATE `ibl_olympics_standings` SET conf_gb = NULL, div_gb = NULL WHERE teamid = 2');
        $this->seedStanding(3, 'Group B', '', 1, 0, 0.0);
        $this->seedStanding(4, 'Group B', '', 2, 0, 0.0);
    }

    /**
     * @return array<int, array{conf_gb: float, div_gb: float}>
     */
    private function expectedBlankDivisionValues(): array
    {
        return [
            1 => ['conf_gb' => 0.0, 'div_gb' => 0.0],
            2 => ['conf_gb' => 1.0, 'div_gb' => 1.0],
            3 => ['conf_gb' => 0.5, 'div_gb' => 0.5],
            4 => ['conf_gb' => 0.0, 'div_gb' => 0.0],
        ];
    }

    private function seedStanding(int $teamid, string $conference, string $division, int $wins, int $losses, float $storedGb): void
    {
        $this->insertRow('ibl_olympics_standings', [
            'teamid' => $teamid,
            'team_name' => "Team $teamid",
            'wins' => $wins,
            'losses' => $losses,
            'conference' => $conference,
            'conf_gb' => $storedGb,
            'division' => $division,
            'div_gb' => $storedGb,
        ]);
    }

    private function runMigration(): void
    {
        $files = glob(__DIR__ . '/../../migrations/*_backfill_olympics_games_back.sql');
        self::assertIsArray($files);
        self::assertCount(1, $files);
        $sql = file_get_contents($files[0]);
        self::assertIsString($sql);
        $this->db->query($sql);
    }

    /**
     * A NULL games back reads as -99 so an untouched row never passes for 0.0.
     *
     * @return array<int, array{conf_gb: float, div_gb: float}>
     */
    private function storedGamesBack(): array
    {
        $result = $this->db->query('SELECT teamid, conf_gb, div_gb FROM `ibl_olympics_standings` ORDER BY teamid');
        self::assertInstanceOf(\mysqli_result::class, $result);

        $values = [];
        while ($row = $result->fetch_assoc()) {
            $values[(int) $row['teamid']] = [
                'conf_gb' => (float) ($row['conf_gb'] ?? -99),
                'div_gb' => (float) ($row['div_gb'] ?? -99),
            ];
        }

        return $values;
    }
}
