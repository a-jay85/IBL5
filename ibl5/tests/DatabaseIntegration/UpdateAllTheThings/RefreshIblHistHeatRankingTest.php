<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\UpdateAllTheThings;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Updater\Steps\RefreshIblHistStep;

/**
 * Database coverage for the HEAT-family and preseason/camp demotion keys in RefreshIblHistStep::SELECT_SQL.
 *
 * Each test seeds ibl_plr_snapshots rows and runs the production ranking SELECT
 * through reflection inside a wrapping SELECT. It never calls execute(), which
 * would DELETE the shared test ibl_hist and open its own transaction.
 */
#[Group('database')]
class RefreshIblHistHeatRankingTest extends DatabaseTestCase
{
    private const int YEAR = 2008;

    /**
     * A HEAT row never replaces the season's regular-season line, even with more games.
     */
    public function testRegularSeasonSnapshotOutranksHeatSnapshotWithMoreGames(): void
    {
        $pid = 202171001;
        $this->seedSnapshot($pid, self::YEAR, 'heat-finals', ['stats_gm' => 8, 'stats_pts' => 229]);
        $this->seedSnapshot($pid, self::YEAR, 'reg-sim01', ['stats_gm' => 2, 'stats_pts' => 38]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(2, $line['games']);
        self::assertSame(38, $line['pts']);
    }

    /**
     * A player-season with only a HEAT row keeps that row.
     */
    public function testHeatOnlyPlayerSeasonKeepsHeatRow(): void
    {
        $pid = 202171002;
        $this->seedSnapshot($pid, self::YEAR, 'heat-end', ['stats_gm' => 5]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(5, $line['games']);
    }

    /**
     * Among non-HEAT rows, the row with more games still wins.
     */
    public function testNonHeatPhaseWithMoreGamesStillWins(): void
    {
        $pid = 202171003;
        $this->seedSnapshot($pid, self::YEAR, 'reg-sim01', ['stats_gm' => 3]);
        $this->seedSnapshot($pid, self::YEAR, 'playoffs', ['stats_gm' => 7]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(7, $line['games']);
    }

    /**
     * Every HEAT-family phase ranks below a regular-season row, whatever its games.
     */
    #[DataProvider('heatFamilyPhaseProvider')]
    public function testEveryHeatFamilyPhaseRanksBelowRegularSeason(string $heatPhase, int $pid): void
    {
        $this->seedSnapshot($pid, self::YEAR, $heatPhase, ['stats_gm' => 9]);
        $this->seedSnapshot($pid, self::YEAR, 'reg-sim01', ['stats_gm' => 4]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(4, $line['games'], $heatPhase . ' must rank below reg-sim01');
    }

    /**
     * @return array<string, array{string, int}>
     */
    public static function heatFamilyPhaseProvider(): array
    {
        return [
            'heat'        => ['heat', 202171004],
            'pre-heat'    => ['pre-heat', 202171005],
            'post-heat'   => ['post-heat', 202171006],
            'heat-finals' => ['heat-finals', 202171007],
            'heat-rr1'    => ['heat-rr1', 202171008],
            'heat-wb'     => ['heat-wb', 202171009],
        ];
    }

    /**
     * Equal games: the regular-season row wins, though heat-wb has a lower CASE rank.
     */
    public function testRegularSeasonSnapshotWinsGamesTieAgainstHeatWb(): void
    {
        $pid = 202171010;
        $this->seedSnapshot($pid, self::YEAR, 'heat-wb', ['stats_gm' => 6, 'stats_pts' => 50]);
        $this->seedSnapshot($pid, self::YEAR, 'reg-sim01', ['stats_gm' => 6, 'stats_pts' => 40]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(40, $line['pts']);
    }

    /**
     * A phase name that merely contains "heat" is not HEAT family.
     */
    public function testNearMissHeatPhaseNameIsNotDemoted(): void
    {
        $pid = 202171011;
        $this->seedSnapshot($pid, self::YEAR, 'heatwave', ['stats_gm' => 9]);
        $this->seedSnapshot($pid, self::YEAR, 'reg-sim01', ['stats_gm' => 4]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(9, $line['games']);
    }

    /**
     * With only HEAT rows, the one with the most games still wins.
     */
    public function testHeatOnlyPlayerSeasonPicksHeatRowWithMostGames(): void
    {
        $pid = 202171012;
        $this->seedSnapshot($pid, self::YEAR, 'heat-rr1', ['stats_gm' => 3]);
        $this->seedSnapshot($pid, self::YEAR, 'heat-end', ['stats_gm' => 8]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(8, $line['games']);
    }

    /**
     * A finals row beats a post-preseason row with more games. Mutation: delete the preseason key.
     */
    public function testFinalsOutranksPostPreseasonWithMoreGames(): void
    {
        $pid = 202172001;
        $this->seedSnapshot($pid, self::YEAR, 'post-preseason', ['stats_gm' => 14, 'stats_pts' => 266]);
        $this->seedSnapshot($pid, self::YEAR, 'finals', ['stats_gm' => 11, 'stats_pts' => 189]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(11, $line['games']);
        self::assertSame(189, $line['pts']);
    }

    /**
     * A player-season with only a post-preseason row keeps it. Mutation: exclude the phase in WHERE.
     */
    public function testPreseasonOnlyPlayerSeasonKeepsPreseasonRow(): void
    {
        $pid = 202172002;
        $this->seedSnapshot($pid, self::YEAR, 'post-preseason', ['stats_gm' => 6]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(6, $line['games']);
    }

    /**
     * HEAT beats post-preseason. Mutation: move the preseason key below the HEAT key.
     */
    public function testHeatOutranksPostPreseasonWithMoreGames(): void
    {
        $pid = 202172003;
        $this->seedSnapshot($pid, self::YEAR, 'post-preseason', ['stats_gm' => 5, 'stats_pts' => 5]);
        $this->seedSnapshot($pid, self::YEAR, 'post-heat', ['stats_gm' => 2, 'stats_pts' => 8]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(2, $line['games']);
        self::assertSame(8, $line['pts']);
    }

    /**
     * Every preseason/camp phase ranks below a regular-season row. Mutation: drop one from the IN-list.
     */
    #[DataProvider('preseasonFamilyPhaseProvider')]
    public function testEveryPreseasonFamilyPhaseRanksBelowRegularSeason(string $phase, int $pid): void
    {
        $this->seedSnapshot($pid, self::YEAR, $phase, ['stats_gm' => 9]);
        $this->seedSnapshot($pid, self::YEAR, 'reg-sim01', ['stats_gm' => 4]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(4, $line['games'], $phase . ' must rank below reg-sim01');
    }

    /**
     * @return array<string, array{string, int}>
     */
    public static function preseasonFamilyPhaseProvider(): array
    {
        return [
            'post-preseason'     => ['post-preseason', 202172011],
            'pre-preseason'      => ['pre-preseason', 202172012],
            'training-camp'      => ['training-camp', 202172013],
            'pre-training-camp'  => ['pre-training-camp', 202172014],
            'post-training-camp' => ['post-training-camp', 202172015],
            'preseason-1'        => ['preseason-1', 202172016],
            'preseason-2'        => ['preseason-2', 202172017],
        ];
    }

    /**
     * Regular-season phases keep their rank. Mutation: add 'mid-season' to the preseason IN-list.
     */
    #[DataProvider('regularSeasonPhaseProvider')]
    public function testRegularSeasonPhaseIsNotDemoted(string $phase, int $pid): void
    {
        $this->seedSnapshot($pid, self::YEAR, $phase, ['stats_gm' => 30]);
        $this->seedSnapshot($pid, self::YEAR, 'reg-sim01', ['stats_gm' => 20]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(30, $line['games'], $phase . ' must keep its normal rank');
    }

    /**
     * These are regular-season rows (SnapshotPlrStep writes `mid-season` on
     * non-champion runs outside Preseason and HEAT) and must keep their normal rank.
     *
     * @return array<string, array{string, int}>
     */
    public static function regularSeasonPhaseProvider(): array
    {
        return [
            'mid-season' => ['mid-season', 202172021],
            'all-star'   => ['all-star', 202172022],
        ];
    }

    /**
     * Look-alike names keep their rank. Mutation: widen the LIKE pattern to 'preseason%'.
     */
    #[DataProvider('nearMissPreseasonPhaseProvider')]
    public function testNearMissPreseasonPhaseNameIsNotDemoted(string $phase, int $pid): void
    {
        $this->seedSnapshot($pid, self::YEAR, $phase, ['stats_gm' => 9]);
        $this->seedSnapshot($pid, self::YEAR, 'reg-sim01', ['stats_gm' => 4]);

        $line = $this->rankedLine($pid, self::YEAR);

        self::assertNotNull($line);
        self::assertSame(9, $line['games'], $phase . ' must not be demoted');
    }

    /**
     * Names that resemble the family but match neither the IN-list nor `LIKE 'preseason-%'`.
     *
     * @return array<string, array{string, int}>
     */
    public static function nearMissPreseasonPhaseProvider(): array
    {
        return [
            'preseasonx'      => ['preseasonx', 202172031],
            'training-camp2'  => ['training-camp2', 202172032],
            'post-preseasonx' => ['post-preseasonx', 202172033],
        ];
    }

    // ── Helpers ───────────────────────────────────────────────────────────

    /**
     * Run the production ranking without touching ibl_hist.
     *
     * @return array{games: int, pts: int}|null
     */
    private function rankedLine(int $pid, int $year): ?array
    {
        $sql = (new \ReflectionClassConstant(RefreshIblHistStep::class, 'SELECT_SQL'))->getValue();
        self::assertIsString($sql);
        $stmt = $this->db->prepare('SELECT h.games, h.pts FROM (' . $sql . ') h WHERE h.pid = ? AND h.`year` = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('ii', $pid, $year);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        return $row === null ? null : ['games' => (int) $row['games'], 'pts' => (int) $row['pts']];
    }

    /**
     * @param array<string, mixed> $overrides
     */
    private function seedSnapshot(int $pid, int $year, string $phase, array $overrides = []): void
    {
        $this->insertRow('ibl_plr_snapshots', array_merge([
            'pid'            => $pid,
            'name'           => 'Test Player',
            'season_year'    => $year,
            'snapshot_phase' => $phase,
            'source_archive' => 'test',
            'pos'            => 'PG',
            'stats_gm'       => 1,
            'ordinal'        => 1,
        ], $overrides));
    }
}
