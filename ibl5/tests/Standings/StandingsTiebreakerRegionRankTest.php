<?php

declare(strict_types=1);

namespace Tests\Standings;

use PHPUnit\Framework\TestCase;
use Standings\StandingsTiebreakerResolver;

/**
 * @phpstan-import-type BulkStandingsRow from \Standings\Contracts\StandingsRepositoryInterface
 */
class StandingsTiebreakerRegionRankTest extends TestCase
{
    private StandingsTiebreakerResolver $resolver;

    protected function setUp(): void
    {
        $this->resolver = new StandingsTiebreakerResolver();
    }

    public function testRegionRankKeepsOnlyRowsOfTheRegion(): void
    {
        $rows = [
            self::row(1, 'Group A', '', '0.0', '0.0', '0.400', 0, 4),
            self::row(2, 'Group B', '', '0.0', '0.0', '0.900', 0, 9),
            self::row(3, 'Group A', '', '0.0', '0.0', '0.600', 0, 6),
        ];

        self::assertSame([3, 1], $this->rank($rows, 'Group A', true));
    }

    public function testRegionRankOrdersByWinPctFirst(): void
    {
        $rows = [
            self::row(1, 'Group A', '', '0.0', '0.0', '0.100', 0, 1),
            self::row(2, 'Group A', '', '2.0', '2.0', '0.900', 0, 9),
        ];

        self::assertSame([2, 1], $this->rank($rows, 'Group A', true));
    }

    public function testRankRegionIgnoresGamesBackWhenGamesPlayedDiffer(): void
    {
        $rows = [
            self::row(2, 'Group A', '', '-0.5', '-0.5', '0.750', 0, 3),
            self::row(1, 'Group A', '', '0.0', '0.0', '1.000', 0, 1),
        ];

        self::assertSame([1, 2], $this->rank($rows, 'Group A', true));
    }

    public function testRegionRankFiltersByDivisionForDivisionRanks(): void
    {
        $rows = [
            self::row(1, 'Group A', 'Pool 1', '0.0', '0.0', '0.400', 0, 4),
            self::row(2, 'Group A', 'Pool 2', '0.0', '0.0', '0.600', 0, 6),
        ];

        self::assertSame([1], $this->rank($rows, 'Pool 1', false));
    }

    public function testRegionRankBreaksWinPctTieByClinchTier(): void
    {
        $rows = [
            self::row(1, 'Group A', '', '0.0', '0.0', '0.500', 0, 30),
            self::row(2, 'Group A', '', '0.0', '0.0', '0.500', 1, 20),
        ];

        self::assertSame([2, 1], $this->rank($rows, 'Group A', true));
    }

    public function testRegionRankBreaksClinchTieByWins(): void
    {
        $rows = [
            self::row(1, 'Group A', '', '0.0', '0.0', '0.500', 0, 20),
            self::row(2, 'Group A', '', '0.0', '0.0', '0.500', 0, 30),
        ];

        self::assertSame([2, 1], $this->rank($rows, 'Group A', true));
    }

    public function testRegionRankPutsUnplayedTeamAheadOfWinlessTeam(): void
    {
        $rows = [
            self::row(3, 'Group A', '', '0.0', '0.0', '0.000', 0, 0, 2),
            self::row(7, 'Group A', '', '0.0', '0.0', '0.000', 0, 0, 0),
        ];

        self::assertSame([7, 3], $this->rank($rows, 'Group A', true));
    }

    public function testRegionRankBreaksFullTieByTeamid(): void
    {
        $rows = [
            self::row(7, 'Group A', '', '0.0', '0.0', '0.500', 0, 5),
            self::row(3, 'Group A', '', '0.0', '0.0', '0.500', 0, 5),
        ];

        self::assertSame([3, 7], $this->rank($rows, 'Group A', true));
    }

    /**
     * @param list<BulkStandingsRow> $rows
     * @return list<int>
     */
    private function rank(array $rows, string $region, bool $isConference): array
    {
        return array_column($this->resolver->rankRegionWithoutHeadToHead($rows, $region, $isConference), 'teamid');
    }

    /**
     * @return BulkStandingsRow
     */
    private static function row(
        int $teamid,
        string $conference,
        string $division,
        string $confGb,
        string $divGb,
        string $pct,
        int $clinchedPlayoffs,
        int $wins,
        int $losses = 0,
    ): array {
        return [
            'teamid' => $teamid, 'team_name' => '', 'league_record' => '', 'pct' => $pct,
            'conf_gb' => $confGb, 'div_gb' => $divGb, 'conf_record' => '', 'div_record' => '',
            'home_record' => '', 'away_record' => '', 'games_unplayed' => 0,
            'conf_magic_number' => 0, 'div_magic_number' => 0,
            'clinched_conference' => 0, 'clinched_division' => 0,
            'clinched_playoffs' => $clinchedPlayoffs, 'clinched_league' => 0,
            'wins' => $wins, 'losses' => $losses, 'homeGames' => 0, 'awayGames' => 0,
            'conference' => $conference, 'division' => $division, 'color1' => '', 'color2' => '',
        ];
    }
}
