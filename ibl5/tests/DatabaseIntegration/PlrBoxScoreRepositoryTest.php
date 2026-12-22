<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;
use PlrParser\PlrBoxScoreRepository;

#[Group('database')]
class PlrBoxScoreRepositoryTest extends DatabaseTestCase
{
    private PlrBoxScoreRepository $repo;

    private const AGG_A = 200000001;
    private const AGG_B = 200000002;
    private const AGG_NULL = 200000003;
    private const SUM_KEYS = ['gp', 'min', 'two_gm', 'two_ga', 'ftm', 'fta', 'three_gm', 'three_ga', 'orb', 'drb', 'ast', 'stl', 'tov', 'blk', 'pf'];
    private const MAX_KEYS = ['high_pts', 'high_reb', 'high_ast', 'high_stl', 'high_blk', 'doubles', 'triples'];
    private const TEAM_KEYS = ['gp', 'gpAlt', 'twoGM', 'twoGA', 'ftm', 'fta', 'threeGM', 'threeGA', 'orb', 'drb', 'ast', 'stl', 'tov', 'blk', 'pf'];
    private const STAT_COLUMNS = ['game_2gm', 'game_2ga', 'game_ftm', 'game_fta', 'game_3gm', 'game_3ga', 'game_orb', 'game_drb', 'game_ast', 'game_stl', 'game_tov', 'game_blk', 'game_pf'];

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new PlrBoxScoreRepository($this->db);
    }

    public function testSumStatsByGameTypeThroughDateReturnsAggregatesPerPid(): void
    {
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1, minutes: 30, points2m: 5, points2a: 10, ftm: 3, fta: 4, points3m: 2, points3a: 5, orb: 2, drb: 4, ast: 6, stl: 1, tov: 2, blk: 1, pf: 2);
        $this->insertPlayerBoxscoreRow('2025-01-20', 1, 'P1', 'PG', 1, 3, 1, minutes: 28, points2m: 4, points2a: 8, ftm: 2, fta: 3, points3m: 1, points3a: 4, orb: 1, drb: 3, ast: 4, stl: 2, tov: 1, blk: 0, pf: 3);

        $result = $this->repo->sumStatsByGameTypeThroughDate(2025, 1, '2025-01-31');

        self::assertArrayHasKey(1, $result);
        self::assertSame(2, $result[1]['gp']);
        self::assertSame(58, $result[1]['min']);
        self::assertSame(9, $result[1]['two_gm']);
        self::assertSame(18, $result[1]['two_ga']);
        self::assertSame(5, $result[1]['ftm']);
        self::assertSame(7, $result[1]['fta']);
        self::assertSame(3, $result[1]['three_gm']);
        self::assertSame(9, $result[1]['three_ga']);
        self::assertSame(3, $result[1]['orb']);
        self::assertSame(7, $result[1]['drb']);
        self::assertSame(10, $result[1]['ast']);
        self::assertSame(3, $result[1]['stl']);
        self::assertSame(3, $result[1]['tov']);
        self::assertSame(1, $result[1]['blk']);
        self::assertSame(5, $result[1]['pf']);
    }

    public function testSumStatsByGameTypeThroughDateExcludesRowsAfterEndDate(): void
    {
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1);
        $this->insertPlayerBoxscoreRow('2025-02-15', 1, 'P1', 'PG', 2, 1, 1);

        $result = $this->repo->sumStatsByGameTypeThroughDate(2025, 1, '2025-01-31');

        self::assertArrayHasKey(1, $result);
        self::assertSame(1, $result[1]['gp']);
    }

    public function testSumStatsByGameTypeThroughDateCountsGpOnlyForNonZeroMinutes(): void
    {
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1, minutes: 30);
        $this->insertPlayerBoxscoreRow('2025-01-20', 1, 'P1', 'PG', 1, 3, 1, minutes: 0, points2m: 0, points2a: 0, ftm: 0, fta: 0, points3m: 0, points3a: 0, orb: 0, drb: 0, ast: 0, stl: 0, tov: 0, blk: 0, pf: 0);

        $result = $this->repo->sumStatsByGameTypeThroughDate(2025, 1, '2025-01-31');

        self::assertArrayHasKey(1, $result);
        self::assertSame(1, $result[1]['gp']);
    }

    public function testSumStatsByGameTypeThroughDateReturnsExactMapForTwoPlayers(): void
    {
        $this->insertAggregatePlayerFixture();

        $result = $this->repo->sumStatsByGameTypeThroughDate(2099, 1, '2099-01-31');
        ksort($result);
        self::assertSame([
            self::AGG_A => array_combine(self::SUM_KEYS, [2, 53, 9, 20, 9, 12, 3, 12, 5, 13, 14, 10, 7, 11, 7]),
            self::AGG_B => array_combine(self::SUM_KEYS, [1, 18, 7, 13, 1, 2, 3, 8, 4, 5, 6, 2, 1, 3, 5]),
        ], $result);

        // Boundary: the end date is inclusive and A2 (01-12) is past it.
        $throughSeventh = $this->repo->sumStatsByGameTypeThroughDate(2099, 1, '2099-01-07');
        ksort($throughSeventh);
        self::assertSame([
            self::AGG_A => array_combine(self::SUM_KEYS, [1, 31, 5, 11, 3, 4, 2, 7, 1, 6, 10, 9, 2, 1, 3]),
            self::AGG_B => array_combine(self::SUM_KEYS, [1, 18, 7, 13, 1, 2, 3, 8, 4, 5, 6, 2, 1, 3, 5]),
        ], $throughSeventh);

        self::assertSame([], $this->repo->sumStatsByGameTypeThroughDate(2099, 1, '2099-01-04'));
    }

    public function testGetSingleGameMaximumsThroughDateReturnsExactMapForTwoPlayers(): void
    {
        $this->insertAggregatePlayerFixture();

        $result = $this->repo->getSingleGameMaximumsThroughDate(2099, 1, '2099-01-31');
        ksort($result);
        self::assertSame([
            self::AGG_A => array_combine(self::MAX_KEYS, [19, 11, 10, 9, 10, 1, 1]),
            self::AGG_B => array_combine(self::MAX_KEYS, [24, 9, 6, 2, 3, 0, 0]),
        ], $result);

        self::assertSame([], $this->repo->getSingleGameMaximumsThroughDate(2099, 1, '2099-01-04'));
    }

    public function testCumulativeRegularSeasonStatsByDateReturnsExactRows(): void
    {
        $this->insertAggregatePlayerFixture();

        self::assertSame([
            ['date' => '2099-01-05'] + array_combine(self::SUM_KEYS, [1, 31, 5, 11, 3, 4, 2, 7, 1, 6, 10, 9, 2, 1, 3]),
            ['date' => '2099-01-12'] + array_combine(self::SUM_KEYS, [2, 53, 9, 20, 9, 12, 3, 12, 5, 13, 14, 10, 7, 11, 7]),
        ], $this->repo->cumulativeRegularSeasonStatsByDate(self::AGG_A, 2099));

        self::assertSame([], $this->repo->cumulativeRegularSeasonStatsByDate(self::AGG_A, 2098));
    }

    public function testSumTeamRegularSeasonStatsThroughDateReturnsExactMap(): void
    {
        $this->insertAggregateTeamFixture();

        $result = $this->repo->sumTeamRegularSeasonStatsThroughDate(2099, '2099-01-31');
        ksort($result);
        self::assertSame([
            1 => array_combine(self::TEAM_KEYS, [2, 2, 43, 89, 22, 31, 14, 38, 19, 55, 38, 15, 26, 9, 37]),
            2 => array_combine(self::TEAM_KEYS, [2, 2, 44, 91, 21, 28, 13, 37, 17, 56, 39, 13, 22, 6, 30]),
        ], $result);

        // Boundary: through game 1 only.
        $gameOne = $this->repo->sumTeamRegularSeasonStatsThroughDate(2099, '2099-01-05');
        ksort($gameOne);
        self::assertSame([
            1 => array_combine(self::TEAM_KEYS, [1, 1, 25, 51, 14, 19, 9, 23, 12, 31, 22, 10, 15, 6, 20]),
            2 => array_combine(self::TEAM_KEYS, [1, 1, 21, 44, 11, 15, 6, 17, 9, 27, 18, 7, 13, 4, 16]),
        ], $gameOne);

        self::assertSame([], $this->repo->sumTeamRegularSeasonStatsThroughDate(2099, '2099-01-04'));
    }

    public function testSumTeamPlayoffStatsThroughDateReturnsExactMap(): void
    {
        // Regular-season rows are present and must be left out of the playoff sums.
        $this->insertAggregateTeamFixture();
        $this->insertTeamStatRow('2099-06-10', 'Stars', 2, 1, [12, 30, 9, 10, 4, 11, 3, 20, 14, 2, 8, 1, 12]);
        $this->insertTeamStatRow('2099-06-10', 'Metros', 2, 1, [16, 33, 7, 11, 6, 18, 5, 22, 17, 4, 6, 3, 15]);

        $result = $this->repo->sumTeamPlayoffStatsThroughDate(2099, '2099-06-30');
        ksort($result);
        self::assertSame([
            1 => array_combine(self::TEAM_KEYS, [1, 1, 16, 33, 7, 11, 6, 18, 5, 22, 17, 4, 6, 3, 15]),
            2 => array_combine(self::TEAM_KEYS, [1, 1, 12, 30, 9, 10, 4, 11, 3, 20, 14, 2, 8, 1, 12]),
        ], $result);
    }

    public function testSumStatsByGameTypeThroughDateReturnsZerosForAllNullRow(): void
    {
        $this->insertTestPlayer(self::AGG_NULL, 'Agg Null');
        $this->insertPlayerBoxscoreRow('2099-01-08', self::AGG_NULL, 'Agg Null', 'C', 2, 1, 1);
        $this->nullPlayerColumns(self::AGG_NULL, '2099-01-08', ['game_min', ...self::STAT_COLUMNS]);

        // Today's behavior: a row with no stats still lists the player, with zeros.
        self::assertSame(
            [self::AGG_NULL => array_combine(self::SUM_KEYS, array_fill(0, 15, 0))],
            $this->repo->sumStatsByGameTypeThroughDate(2099, 1, '2099-01-31'),
        );
    }

    public function testCumulativeRegularSeasonStatsByDateCarriesTotalsAcrossAllNullDate(): void
    {
        $this->insertAggregatePlayerFixture();
        $this->insertPlayerBoxscoreRow('2099-01-08', self::AGG_A, 'Agg One', 'PG', 2, 1, 1);
        $this->nullPlayerColumns(self::AGG_A, '2099-01-08', ['game_min', ...self::STAT_COLUMNS]);

        $first = array_combine(self::SUM_KEYS, [1, 31, 5, 11, 3, 4, 2, 7, 1, 6, 10, 9, 2, 1, 3]);
        self::assertSame([
            ['date' => '2099-01-05'] + $first,
            ['date' => '2099-01-08'] + $first,
            ['date' => '2099-01-12'] + array_combine(self::SUM_KEYS, [2, 53, 9, 20, 9, 12, 3, 12, 5, 13, 14, 10, 7, 11, 7]),
        ], $this->repo->cumulativeRegularSeasonStatsByDate(self::AGG_A, 2099));
    }

    public function testGetSingleGameMaximumsThroughDateReturnsZerosForPlayedRowWithNullStats(): void
    {
        // game_min stays set, because the query drops rows without minutes.
        $this->insertTestPlayer(self::AGG_NULL, 'Agg Null');
        $this->insertPlayerBoxscoreRow('2099-01-08', self::AGG_NULL, 'Agg Null', 'C', 2, 1, 1, minutes: 12);
        $this->nullPlayerColumns(self::AGG_NULL, '2099-01-08', self::STAT_COLUMNS);

        self::assertSame(
            [self::AGG_NULL => array_combine(self::MAX_KEYS, array_fill(0, 7, 0))],
            $this->repo->getSingleGameMaximumsThroughDate(2099, 1, '2099-01-31'),
        );
    }

    public function testSumTeamRegularSeasonStatsThroughDateReturnsZerosForAllNullRow(): void
    {
        $this->insertTeamStatRow('2099-01-05', 'Stars', 2, 1, array_fill(0, 13, null));
        $this->insertTeamStatRow('2099-01-05', 'Metros', 2, 1, [25, 51, 14, 19, 9, 23, 12, 31, 22, 10, 15, 6, 20]);

        $result = $this->repo->sumTeamRegularSeasonStatsThroughDate(2099, '2099-01-31');
        ksort($result);
        // Today's behavior: the all-NULL row still counts as one game played.
        self::assertSame([
            1 => array_combine(self::TEAM_KEYS, [1, 1, 25, 51, 14, 19, 9, 23, 12, 31, 22, 10, 15, 6, 20]),
            2 => array_combine(self::TEAM_KEYS, [1, 1, ...array_fill(0, 13, 0)]),
        ], $result);
    }

    public function testSumStatsByGameTypeThroughDateReturnsEmptyForNoData(): void
    {
        $result = $this->repo->sumStatsByGameTypeThroughDate(2025, 1, '2025-01-31');
        self::assertSame([], $result);
    }

    public function testGetSingleGameMaximumsThroughDateReturnsMaxima(): void
    {
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1, minutes: 30, points2m: 8, points2a: 12, ftm: 5, fta: 6, points3m: 3, points3a: 7, orb: 3, drb: 7, ast: 8, stl: 3, tov: 2, blk: 2, pf: 2);
        $this->insertPlayerBoxscoreRow('2025-01-20', 1, 'P1', 'PG', 1, 3, 1, minutes: 35, points2m: 10, points2a: 15, ftm: 8, fta: 10, points3m: 5, points3a: 10, orb: 5, drb: 9, ast: 12, stl: 5, tov: 3, blk: 4, pf: 4);

        $result = $this->repo->getSingleGameMaximumsThroughDate(2025, 1, '2025-01-31');

        self::assertArrayHasKey(1, $result);
        // Game 2: 10*2 + 8 + 5*3 = 43 points
        self::assertSame(43, $result[1]['high_pts']);
        // Game 2: orb 5 + drb 9 = 14 rebounds
        self::assertSame(14, $result[1]['high_reb']);
        self::assertSame(12, $result[1]['high_ast']);
        self::assertSame(5, $result[1]['high_stl']);
        self::assertSame(4, $result[1]['high_blk']);
    }

    public function testGetSingleGameMaximumsThroughDateCountsDoubleDoubles(): void
    {
        // 10pts (5*2=10), 10reb (3orb+7drb), 5ast — that's a double-double
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1, minutes: 30, points2m: 5, points2a: 10, ftm: 0, fta: 0, points3m: 0, points3a: 0, orb: 3, drb: 7, ast: 5, stl: 1, tov: 2, blk: 0, pf: 2);

        $result = $this->repo->getSingleGameMaximumsThroughDate(2025, 1, '2025-01-31');

        self::assertSame(1, $result[1]['doubles']);
        self::assertSame(0, $result[1]['triples']);
    }

    public function testGetSingleGameMaximumsThroughDateCountsTripleDoubles(): void
    {
        // 10pts (5*2=10), 10reb (3orb+7drb), 10ast — triple-double
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1, minutes: 35, points2m: 5, points2a: 12, ftm: 0, fta: 0, points3m: 0, points3a: 0, orb: 3, drb: 7, ast: 10, stl: 1, tov: 2, blk: 0, pf: 2);

        $result = $this->repo->getSingleGameMaximumsThroughDate(2025, 1, '2025-01-31');

        self::assertSame(0, $result[1]['doubles']);
        self::assertSame(1, $result[1]['triples']);
    }

    public function testLatestGameDateReturnsMaxDate(): void
    {
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1);
        $this->insertPlayerBoxscoreRow('2025-01-20', 1, 'P1', 'PG', 1, 3, 1);

        $result = $this->repo->latestGameDate(2025, 1);
        self::assertSame('2025-01-20', $result);
    }

    public function testLatestGameDateReturnsNullWhenEmpty(): void
    {
        $result = $this->repo->latestGameDate(2025, 1);
        self::assertNull($result);
    }

    public function testCumulativeRegularSeasonStatsByDateReturnsCumulativeRunningTotals(): void
    {
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1, minutes: 30, points2m: 5, points2a: 10, ftm: 3, fta: 4, points3m: 2, points3a: 5, orb: 2, drb: 4, ast: 6, stl: 1, tov: 2, blk: 1, pf: 2);
        $this->insertPlayerBoxscoreRow('2025-01-20', 1, 'P1', 'PG', 1, 3, 1, minutes: 28, points2m: 4, points2a: 8, ftm: 2, fta: 3, points3m: 1, points3a: 4, orb: 1, drb: 3, ast: 4, stl: 2, tov: 1, blk: 0, pf: 3);

        $result = $this->repo->cumulativeRegularSeasonStatsByDate(1, 2025);

        self::assertCount(2, $result);

        self::assertSame('2025-01-15', $result[0]['date']);
        self::assertSame(1, $result[0]['gp']);
        self::assertSame(30, $result[0]['min']);
        self::assertSame(5, $result[0]['two_gm']);

        self::assertSame('2025-01-20', $result[1]['date']);
        self::assertSame(2, $result[1]['gp']);
        self::assertSame(58, $result[1]['min']);
        self::assertSame(9, $result[1]['two_gm']);
    }

    public function testSumTeamRegularSeasonStatsThroughDateAggregatesTeamStats(): void
    {
        // Insert two team boxscore rows per game (visitor row 1, home row 2)
        $this->insertTeamBoxscoreRow('2025-01-15', 'Stars', 1, 2, 1);
        $this->insertTeamBoxscoreRow('2025-01-15', 'Metros', 1, 2, 1);

        $result = $this->repo->sumTeamRegularSeasonStatsThroughDate(2025, '2025-01-31');

        // visitor_teamid=2 (Stars) gets rn=1, home_teamid=1 (Metros) gets rn=2
        self::assertArrayHasKey(2, $result);
        self::assertArrayHasKey(1, $result);
        self::assertSame(1, $result[2]['gp']);
        self::assertSame(1, $result[1]['gp']);
    }

    public function testSumTeamPlayoffStatsThroughDateUsesGameType2(): void
    {
        // June dates = game_type 2 (playoffs)
        $this->insertTeamBoxscoreRow('2025-06-10', 'Stars', 1, 2, 1);
        $this->insertTeamBoxscoreRow('2025-06-10', 'Metros', 1, 2, 1);

        $result = $this->repo->sumTeamPlayoffStatsThroughDate(2025, '2025-06-30');

        self::assertArrayHasKey(2, $result);
        self::assertArrayHasKey(1, $result);
        self::assertSame(1, $result[2]['gp']);

        $regularSeason = $this->repo->sumTeamRegularSeasonStatsThroughDate(2025, '2025-06-30');
        self::assertSame([], $regularSeason);
    }

    public function testSimEndDatesForSeasonReturnsOrderedDates(): void
    {
        // Seed has sim 1: start=2025-01-10, end=2025-01-20
        // Add another sim within the 2025 season window
        $this->insertRow('ibl_sim_dates', [
            'start_date' => '2025-02-01',
            'end_date' => '2025-02-10',
        ]);

        $result = $this->repo->simEndDatesForSeason(2025);

        self::assertCount(2, $result);
        self::assertSame('2025-01-20', $result[0]);
        self::assertSame('2025-02-10', $result[1]);
    }

    public function testSimEndDatesForSeasonExcludesOutOfWindowDates(): void
    {
        // Insert a sim outside the 2025 season window (before Oct 2024)
        $this->insertRow('ibl_sim_dates', [
            'start_date' => '2024-08-01',
            'end_date' => '2024-08-10',
        ]);

        $result = $this->repo->simEndDatesForSeason(2025);

        // Only the seed sim (2025-01-20) should be returned
        self::assertCount(1, $result);
        self::assertSame('2025-01-20', $result[0]);
    }

    public function testGetSingleGameMaximumsThroughDateExcludesDnpRows(): void
    {
        // DNP row (game_min=0) — should be excluded by WHERE game_min > 0
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1, minutes: 0);

        $result = $this->repo->getSingleGameMaximumsThroughDate(2025, 1, '2025-01-31');

        self::assertArrayNotHasKey(1, $result, 'DNP row must not appear in single-game maximums');
    }

    public function testRegularSeasonQueriesExcludeExhibitionRows(): void
    {
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1, minutes: 30, points2m: 5, points2a: 10, ast: 4);
        // Rookies/Sophomores and All-Star games: February dates, so game_type = 1.
        $this->insertPlayerBoxscoreRow('2025-02-02', 1, 'P1', 'PG', 40, 41, 41, minutes: 25, points2m: 15, points2a: 20, ast: 12);
        $this->insertPlayerBoxscoreRow('2025-02-03', 1, 'P1', 'PG', 50, 51, 51, minutes: 25, points2m: 15, points2a: 20, ast: 12);

        $sums = $this->repo->sumStatsByGameTypeThroughDate(2025, 1, '2025-02-28');
        self::assertSame(1, $sums[1]['gp']);
        self::assertSame(30, $sums[1]['min']);
        self::assertSame(5, $sums[1]['two_gm']);

        $highs = $this->repo->getSingleGameMaximumsThroughDate(2025, 1, '2025-02-28');
        self::assertSame(4, $highs[1]['high_ast']);

        $cumulative = $this->repo->cumulativeRegularSeasonStatsByDate(1, 2025);
        self::assertCount(1, $cumulative);
        self::assertSame('2025-01-15', $cumulative[0]['date']);
    }

    public function testCumulativeRegularSeasonStatsByDateExcludesDnpFromGp(): void
    {
        // Played row (game_min > 0) — counts as 1 GP
        $this->insertPlayerBoxscoreRow('2025-01-15', 1, 'P1', 'PG', 2, 1, 1, minutes: 30);
        // DNP row (game_min = 0) — must not increment GP
        $this->insertPlayerBoxscoreRow('2025-01-20', 1, 'P1', 'PG', 1, 3, 1, minutes: 0,
            points2m: 0, points2a: 0, ftm: 0, fta: 0, points3m: 0, points3a: 0,
            orb: 0, drb: 0, ast: 0, stl: 0, tov: 0, blk: 0, pf: 0);

        $result = $this->repo->cumulativeRegularSeasonStatsByDate(1, 2025);

        self::assertCount(2, $result);
        // GP on the first date: 1 (played)
        self::assertSame(1, $result[0]['gp']);
        // GP on the second date: still 1 (DNP row must not count)
        self::assertSame(1, $result[1]['gp']);
    }

    private function insertAggregatePlayerFixture(): void
    {
        $this->insertTestPlayer(self::AGG_A, 'Agg One');
        $this->insertTestPlayer(self::AGG_B, 'Agg Two');
        // A1: 19 pts, 7 reb, 10 ast. One double-double.
        $this->insertPlayerBoxscoreRow('2099-01-05', self::AGG_A, 'Agg One', 'PG', 2, 1, 1, minutes: 31, points2m: 5, points2a: 11, ftm: 3, fta: 4, points3m: 2, points3a: 7, orb: 1, drb: 6, ast: 10, stl: 9, tov: 2, blk: 1, pf: 3);
        // A2: 17 pts, 11 reb, 10 blk. One triple-double.
        $this->insertPlayerBoxscoreRow('2099-01-12', self::AGG_A, 'Agg One', 'PG', 1, 3, 1, minutes: 22, points2m: 4, points2a: 9, ftm: 6, fta: 8, points3m: 1, points3a: 5, orb: 4, drb: 7, ast: 4, stl: 1, tov: 5, blk: 10, pf: 4);
        // B1: 24 pts, 9 reb. Neither.
        $this->insertPlayerBoxscoreRow('2099-01-07', self::AGG_B, 'Agg Two', 'SG', 2, 1, 1, minutes: 18, points2m: 7, points2a: 13, ftm: 1, fta: 2, points3m: 3, points3a: 8, orb: 4, drb: 5, ast: 6, stl: 2, tov: 1, blk: 3, pf: 5);
    }

    /** @param list<int|null> $stats 2gm, 2ga, ftm, fta, 3gm, 3ga, orb, drb, ast, stl, tov, blk, pf */
    private function insertTeamStatRow(string $date, string $name, int $visitorTid, int $homeTid, array $stats): void
    {
        $id = $this->insertTeamBoxscoreRow($date, $name, 1, $visitorTid, $homeTid);
        $stmt = $this->db->prepare(
            'UPDATE `ibl_box_scores_teams` SET game_2gm = ?, game_2ga = ?, game_ftm = ?, game_fta = ?,
             game_3gm = ?, game_3ga = ?, game_orb = ?, game_drb = ?, game_ast = ?, game_stl = ?,
             game_tov = ?, game_blk = ?, game_pf = ? WHERE id = ?'
        );
        self::assertNotFalse($stmt);
        $values = [...$stats, $id];
        $stmt->bind_param(str_repeat('i', 14), ...$values);
        $stmt->execute();
        self::assertSame(1, $stmt->affected_rows);
        $stmt->close();
    }

    private function insertAggregateTeamFixture(): void
    {
        // Game 1: team 2 visits team 1. The visitor row is inserted first (lower id).
        $this->insertTeamStatRow('2099-01-05', 'Stars', 2, 1, [21, 44, 11, 15, 6, 17, 9, 27, 18, 7, 13, 4, 16]);
        $this->insertTeamStatRow('2099-01-05', 'Metros', 2, 1, [25, 51, 14, 19, 9, 23, 12, 31, 22, 10, 15, 6, 20]);
        // Game 2: sides swap.
        $this->insertTeamStatRow('2099-01-12', 'Metros', 1, 2, [18, 38, 8, 12, 5, 15, 7, 24, 16, 5, 11, 3, 17]);
        $this->insertTeamStatRow('2099-01-12', 'Stars', 1, 2, [23, 47, 10, 13, 7, 20, 8, 29, 21, 6, 9, 2, 14]);
    }

    /** @param list<string> $columns */
    private function nullPlayerColumns(int $pid, string $date, array $columns): void
    {
        $set = implode(', ', array_map(static fn (string $column): string => "`{$column}` = NULL", $columns));
        $stmt = $this->db->prepare("UPDATE `ibl_box_scores` SET {$set} WHERE pid = ? AND game_date = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('is', $pid, $date);
        $stmt->execute();
        self::assertSame(1, $stmt->affected_rows);
        $stmt->close();
    }
}
