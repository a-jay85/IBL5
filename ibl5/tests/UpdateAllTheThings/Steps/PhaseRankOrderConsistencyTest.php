<?php

declare(strict_types=1);

namespace Tests\UpdateAllTheThings\Steps;

use ComparePlayers\ComparePlayersRepository;
use PHPUnit\Framework\TestCase;
use TrainingCampRatingsDiff\TrainingCampRatingsDiffRepository;
use Updater\Steps\RefreshIblHistStep;

/**
 * Guards the phase-rank order shared by the two live snapshot_phase lists.
 *
 * TrainingCampRatingsDiffRepository::getBaselinePhase() uses a FIELD() list to pick the
 * ratings baseline for a season. RefreshIblHistStep::SELECT_SQL uses a CASE to break
 * `stats_gm DESC` ties when it collapses snapshots into ibl_hist. The two have different
 * jobs and are deliberately not merged. The shared invariant is that the archive-named
 * playoff rounds rank latest-in-season first, matching the header intent of
 * ibl5/migrations/103_ibl_hist_canonical_snapshot.sql (backlog#782).
 *
 * Intentional differences, not guarded: `playoffs` (ibl_hist rank 0, TC second),
 * `end-of-season` (ibl_hist rank 1, TC near-last because it can hold offseason ratings),
 * `mid-season` (TC last, ibl_hist ELSE 99), and `post-heat` / `heat-*` (ibl_hist only).
 * Applied migrations 103 through 109 keep the old CASE and are excluded on purpose
 * (immutable history).
 */
final class PhaseRankOrderConsistencyTest extends TestCase
{
    private const array GUARDED = [
        'finals', 'conf-finals-gm4-7', 'conf-finals-gm1-3',
        'playoffs-rd2-gm4-7', 'playoffs-rd2-gm1-3',
        'playoffs-rd1-gm4-7', 'playoffs-rd1-gm1-3',
    ];

    /** The preseason/camp demotion key, which must sit directly before the HEAT key. */
    private const string PRESEASON_KEY_PATTERN = "/\(s\.snapshot_phase IN \(([^)]*)\) OR s\.snapshot_phase LIKE '([^']*)'\) ASC,\s*\(s\.snapshot_phase IN \('heat'/s";

    public function testLiveCaseRanksAreStrictlyIncreasingInTextOrder(): void
    {
        $ranks = self::extractCaseRanks(self::liveSelectSql());

        self::assertCount(14, $ranks, 'The live phase-rank CASE must list 14 phases.');

        $previous = null;
        foreach ($ranks as $phase => $rank) {
            if ($previous !== null) {
                self::assertGreaterThan($previous, $rank, "Rank of '{$phase}' must exceed the arm above it.");
            }
            $previous = $rank;
        }
    }

    public function testBothListsContainEveryGuardedPhase(): void
    {
        $expected = self::GUARDED;
        sort($expected);

        $live = array_keys(self::extractCaseRanks(self::liveSelectSql()));
        $tc = self::extractTcFieldOrder(self::tcRepositorySource());

        self::assertSame($expected, self::sortedGuarded($live), 'Live CASE is missing a guarded phase.');
        self::assertSame($expected, self::sortedGuarded($tc), 'TC FIELD() list is missing a guarded phase.');
    }

    public function testGuardedPhasesShareRelativeOrderAcrossLiveLists(): void
    {
        $live = self::guardedOrder(array_keys(self::extractCaseRanks(self::liveSelectSql())));
        $tc = self::guardedOrder(self::extractTcFieldOrder(self::tcRepositorySource()));

        self::assertSame(
            $tc,
            $live,
            'backlog#782: the playoff-round order in RefreshIblHistStep::SELECT_SQL diverged from '
            . 'TrainingCampRatingsDiffRepository::getBaselinePhase(). '
            . 'Fix the order in one file to match the other (PhaseRankOrderConsistencyTest).',
        );
        self::assertSame(self::GUARDED, $live);
    }

    /**
     * Negative path: the pre-#782 CASE must compare unequal to the TC order, so the
     * comparison in testGuardedPhasesShareRelativeOrderAcrossLiveLists can actually fail.
     * Mutation: make guardedOrder() sort or return self::GUARDED and this fails.
     */
    public function testPreFixOrderIsDetectedAsDrift(): void
    {
        $preFixSql = <<<'SQL'
CASE s.snapshot_phase
  WHEN 'playoffs'            THEN  0
  WHEN 'end-of-season'       THEN  1
  WHEN 'finals'              THEN  2
  WHEN 'post-heat'           THEN  3
  WHEN 'heat-finals'         THEN  4
  WHEN 'heat-end'            THEN  5
  WHEN 'playoffs-rd2-gm4-7'  THEN  6
  WHEN 'playoffs-rd2-gm1-3'  THEN  7
  WHEN 'playoffs-rd1-gm4-7'  THEN  8
  WHEN 'playoffs-rd1-gm1-3'  THEN  9
  WHEN 'conf-finals-gm4-7'   THEN 10
  WHEN 'conf-finals-gm1-3'   THEN 11
  WHEN 'heat-wb'             THEN 12
  WHEN 'heat-lb'             THEN 13
  ELSE 99
SQL;

        $preFix = self::guardedOrder(array_keys(self::extractCaseRanks($preFixSql)));
        $tc = self::guardedOrder(self::extractTcFieldOrder(self::tcRepositorySource()));

        self::assertNotSame($tc, $preFix, 'The pre-#782 CASE order must register as drift.');
    }

    public function testCiSeedCaseMatchesLiveCase(): void
    {
        $seed = file_get_contents(dirname(__DIR__, 2) . '/e2e/fixtures/ci-seed.sql');
        self::assertNotFalse($seed, 'ci-seed.sql must be readable');

        self::assertSame(
            self::extractCaseRanks(self::liveSelectSql()),
            self::extractCaseRanks($seed),
            'ci-seed.sql phase-rank CASE drifted from RefreshIblHistStep::SELECT_SQL.',
        );
    }

    /**
     * ci-seed.sql and PromotePriorSeasonSnapshotTest carry their own copies of the
     * refresh query, so their row filters must match SELECT_SQL. Mutation: drop the
     * offseason predicate from either copy.
     */
    public function testRefreshFilterCopiesMatchStep(): void
    {
        $seed = file_get_contents(dirname(__DIR__, 2) . '/e2e/fixtures/ci-seed.sql');
        self::assertNotFalse($seed, 'ci-seed.sql must be readable');
        $promote = file_get_contents(
            dirname(__DIR__, 2) . '/DatabaseIntegration/UpdateAllTheThings/PromotePriorSeasonSnapshotTest.php',
        );
        self::assertNotFalse($promote, 'PromotePriorSeasonSnapshotTest.php must be readable');

        $selectSql = self::liveSelectSql();
        $start = strpos($selectSql, 'WHERE s.stats_gm > 0');
        self::assertNotFalse($start);
        $end = strpos($selectSql, "\n", $start);
        self::assertNotFalse($end);
        $predicate = substr($selectSql, $start, $end - $start);

        self::assertStringContainsString("NOT LIKE 'offseason%'", $predicate);
        foreach (['ci-seed.sql' => $seed, 'PromotePriorSeasonSnapshotTest.php' => $promote] as $name => $source) {
            self::assertStringContainsString(
                $predicate,
                $source,
                "{$name} refresh filter drifted from RefreshIblHistStep::SELECT_SQL.",
            );
        }
    }

    public function testPromotePriorSeasonTestLocalCaseMatchesLiveCase(): void
    {
        $source = file_get_contents(
            dirname(__DIR__, 2) . '/DatabaseIntegration/UpdateAllTheThings/PromotePriorSeasonSnapshotTest.php',
        );
        self::assertNotFalse($source, 'PromotePriorSeasonSnapshotTest.php must be readable');

        self::assertSame(
            self::extractCaseRanks(self::liveSelectSql()),
            self::extractCaseRanks($source),
            'The test-local CASE in PromotePriorSeasonSnapshotTest drifted from RefreshIblHistStep::SELECT_SQL.',
        );
    }

    /**
     * Pins the HEAT demotion key (the first ORDER BY key inside ROW_NUMBER()) across the
     * three copies: live SELECT_SQL, ci-seed.sql, and the test-local SQL in
     * PromotePriorSeasonSnapshotTest. Mutation: delete the key from ci-seed.sql and this fails.
     */
    public function testHeatDemotionKeyMatchesAcrossCopies(): void
    {
        $live = self::extractHeatDemotionKey(self::liveSelectSql(), 'live SELECT_SQL');

        self::assertSame('heat-%', $live['like'], 'The live HEAT demotion key must LIKE-match heat-%.');

        $seed = file_get_contents(dirname(__DIR__, 2) . '/e2e/fixtures/ci-seed.sql');
        self::assertNotFalse($seed, 'ci-seed.sql must be readable');
        $promote = file_get_contents(
            dirname(__DIR__, 2) . '/DatabaseIntegration/UpdateAllTheThings/PromotePriorSeasonSnapshotTest.php',
        );
        self::assertNotFalse($promote, 'PromotePriorSeasonSnapshotTest.php must be readable');

        $copies = [
            'ci-seed.sql' => $seed,
            'PromotePriorSeasonSnapshotTest.php' => $promote,
        ];
        foreach ($copies as $name => $source) {
            $copy = self::extractHeatDemotionKey($source, $name);
            self::assertSame($live['in'], $copy['in'], "{$name} HEAT demotion IN-list drifted from SELECT_SQL.");
            self::assertSame($live['like'], $copy['like'], "{$name} HEAT demotion LIKE pattern drifted from SELECT_SQL.");
        }
    }

    /**
     * Pins the preseason/camp demotion key across the same three copies.
     * Mutation: delete 'pre-preseason' from the ci-seed.sql copy and this fails.
     */
    public function testPreseasonDemotionKeyMatchesAcrossCopies(): void
    {
        $live = self::extractPreseasonDemotionKey(self::liveSelectSql(), 'live SELECT_SQL');

        self::assertSame(
            "'post-preseason', 'pre-preseason', 'training-camp', 'pre-training-camp', 'post-training-camp'",
            $live['in'],
            'The live preseason demotion IN-list changed.',
        );
        self::assertSame('preseason-%', $live['like'], 'The live preseason demotion key must LIKE-match preseason-%.');

        $seed = file_get_contents(dirname(__DIR__, 2) . '/e2e/fixtures/ci-seed.sql');
        self::assertNotFalse($seed, 'ci-seed.sql must be readable');
        $promote = file_get_contents(
            dirname(__DIR__, 2) . '/DatabaseIntegration/UpdateAllTheThings/PromotePriorSeasonSnapshotTest.php',
        );
        self::assertNotFalse($promote, 'PromotePriorSeasonSnapshotTest.php must be readable');

        $copies = [
            'ci-seed.sql' => $seed,
            'PromotePriorSeasonSnapshotTest.php' => $promote,
        ];
        foreach ($copies as $name => $source) {
            $copy = self::extractPreseasonDemotionKey($source, $name);
            self::assertSame($live['in'], $copy['in'], "{$name} preseason demotion IN-list drifted from SELECT_SQL.");
            self::assertSame($live['like'], $copy['like'], "{$name} preseason demotion LIKE pattern drifted from SELECT_SQL.");
        }
    }

    /**
     * ComparePlayersRepository drops exhibition-only seasons with the same phase lists.
     * Mutation: delete 'post-heat' from its query and this fails.
     */
    public function testComparePlayersExhibitionFilterMatchesDemotionKeys(): void
    {
        $file = (new \ReflectionClass(ComparePlayersRepository::class))->getFileName();
        self::assertIsString($file);
        $source = file_get_contents($file);
        self::assertNotFalse($source);

        $live = self::liveSelectSql();
        $keys = [
            'preseason' => self::extractPreseasonDemotionKey($live, 'live SELECT_SQL'),
            'HEAT' => self::extractHeatDemotionKey($live, 'live SELECT_SQL'),
        ];
        foreach ($keys as $name => $key) {
            self::assertStringContainsString(
                "AND NOT (snap.snapshot_phase IN ({$key['in']}) OR snap.snapshot_phase LIKE '{$key['like']}')",
                $source,
                "ComparePlayersRepository {$name} phase list drifted from RefreshIblHistStep::SELECT_SQL.",
            );
        }

        self::assertSame(1, preg_match('/WHERE (s\.stats_gm > 0 [^\n]*)/', $live, $m));
        self::assertStringContainsString(
            str_replace('s.s', 'snap.s', $m[1]),
            $source,
            'ComparePlayersRepository snapshot filter drifted from RefreshIblHistStep::SELECT_SQL.',
        );
    }

    /**
     * The right key text in the wrong order must not match.
     * Mutation: drop the trailing HEAT-key anchor from PRESEASON_KEY_PATTERN and the swapped order matches.
     */
    public function testPreseasonKeyAfterHeatKeyIsDetectedAsDrift(): void
    {
        $swapped = <<<'SQL'
(s.snapshot_phase IN ('heat', 'pre-heat', 'post-heat') OR s.snapshot_phase LIKE 'heat-%') ASC,
(s.snapshot_phase IN ('post-preseason', 'pre-preseason', 'training-camp', 'pre-training-camp', 'post-training-camp') OR s.snapshot_phase LIKE 'preseason-%') ASC,
s.stats_gm DESC
SQL;

        self::assertSame(0, preg_match(self::PRESEASON_KEY_PATTERN, $swapped));
    }

    /**
     * @return array{in: string, like: string} whitespace-collapsed IN-list and LIKE pattern
     */
    private static function extractHeatDemotionKey(string $source, string $name): array
    {
        self::assertSame(
            1,
            preg_match(
                "/\(s\.snapshot_phase IN \(([^)]*)\) OR s\.snapshot_phase LIKE '([^']*)'\) ASC,\s*s\.stats_gm DESC/s",
                $source,
                $m,
            ),
            "HEAT demotion key not found in {$name}",
        );

        return [
            'in' => preg_replace('/\s+/', ' ', $m[1]) ?? '',
            'like' => preg_replace('/\s+/', ' ', $m[2]) ?? '',
        ];
    }

    /**
     * @return array{in: string, like: string} whitespace-collapsed IN-list and LIKE pattern
     */
    private static function extractPreseasonDemotionKey(string $source, string $name): array
    {
        self::assertSame(
            1,
            preg_match(self::PRESEASON_KEY_PATTERN, $source, $m),
            "Preseason demotion key not found directly before the HEAT key in {$name}",
        );

        return [
            'in' => preg_replace('/\s+/', ' ', $m[1]) ?? '',
            'like' => preg_replace('/\s+/', ' ', $m[2]) ?? '',
        ];
    }

    private static function liveSelectSql(): string
    {
        $value = (new \ReflectionClassConstant(RefreshIblHistStep::class, 'SELECT_SQL'))->getValue();
        self::assertIsString($value);

        return $value;
    }

    private static function tcRepositorySource(): string
    {
        $file = (new \ReflectionClass(TrainingCampRatingsDiffRepository::class))->getFileName();
        self::assertIsString($file);
        $source = file_get_contents($file);
        self::assertNotFalse($source);

        return $source;
    }

    /**
     * @return array<string, int> phase => rank, in textual order
     */
    private static function extractCaseRanks(string $sql): array
    {
        self::assertSame(
            1,
            preg_match('/CASE s\.snapshot_phase(.*?)ELSE 99/s', $sql, $m),
            'phase-rank CASE not found',
        );
        preg_match_all("/WHEN '([a-z0-9-]+)'\s+THEN\s+(\d+)/", $m[1], $arms, PREG_SET_ORDER);

        $ranks = [];
        foreach ($arms as $arm) {
            $ranks[$arm[1]] = (int) $arm[2];
        }

        return $ranks;
    }

    /**
     * @return list<string> phases in FIELD() order
     */
    private static function extractTcFieldOrder(string $source): array
    {
        self::assertSame(
            1,
            preg_match('/FIELD\(snapshot_phase,(.*?)\)\s+AS phase_rank/s', $source, $m),
            'getBaselinePhase FIELD() list not found',
        );
        preg_match_all("/'([a-z0-9-]+)'/", $m[1], $names);

        return $names[1];
    }

    /**
     * @param list<string> $phases
     * @return list<string>
     */
    private static function guardedOrder(array $phases): array
    {
        return array_values(array_filter(
            $phases,
            static fn (string $p): bool => in_array($p, self::GUARDED, true),
        ));
    }

    /**
     * @param list<string> $phases
     * @return list<string>
     */
    private static function sortedGuarded(array $phases): array
    {
        $guarded = self::guardedOrder($phases);
        sort($guarded);

        return $guarded;
    }
}
