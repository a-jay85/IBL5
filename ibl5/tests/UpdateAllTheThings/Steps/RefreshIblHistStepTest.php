<?php

declare(strict_types=1);

namespace Tests\UpdateAllTheThings\Steps;

use PHPUnit\Framework\TestCase;
use Tests\WideUnit\Mocks\MockDatabase;
use Tests\WideUnit\Mocks\MockPreparedStatement;
use Updater\Steps\RefreshIblHistStep;

class RefreshIblHistStepTest extends TestCase
{
    /**
     * The copy check runs after the commit, so its failure is reported as a message
     * and the refresh still succeeds. Mutation: remove the catch and execute() throws.
     */
    public function testCopyCheckFailureIsReportedWithoutFailingRefresh(): void
    {
        $mockDb = new class () extends MockDatabase {
            #[\ReturnTypeWillChange]
            public function prepare(string $query): MockPreparedStatement
            {
                if (str_contains($query, 'JOIN `ibl_hist` b')) {
                    throw new \RuntimeException('boom');
                }

                return parent::prepare($query);
            }
        };

        $result = (new RefreshIblHistStep($mockDb))->execute();

        $this->assertTrue($result->success);
        $this->assertSame(1, $result->messageErrorCount);
        $this->assertSame(['ibl_hist prior-season copy check did not run: boom'], $result->messages);
    }

    public function testGetLabelReturnsExpectedLabel(): void
    {
        $stub = self::createStub(\mysqli::class);
        $this->assertSame('ibl_hist refreshed', (new RefreshIblHistStep($stub))->getLabel());
    }

    public function testExecuteReturnsSuccess(): void
    {
        $mockDb = new MockDatabase();
        $result = (new RefreshIblHistStep($mockDb))->execute();

        $this->assertTrue($result->success);
        $this->assertSame('ibl_hist refreshed', $result->label);
    }

    public function testExecuteDetailNamesInsertedRowCount(): void
    {
        $mockDb = new MockDatabase();
        $mockDb->setAffectedRows(7);
        $result = (new RefreshIblHistStep($mockDb))->execute();

        $this->assertSame('7 rows', $result->detail);
    }

    public function testExecuteWrapsInTransaction(): void
    {
        $mockDb = new MockDatabase();
        (new RefreshIblHistStep($mockDb))->execute();

        $log = $mockDb->getOperationLog();
        $beginIdx = array_search('BEGIN', $log, true);
        $commitIdx = array_search('COMMIT', $log, true);

        $this->assertNotFalse($beginIdx, 'Expected BEGIN in operation log');
        $this->assertNotFalse($commitIdx, 'Expected COMMIT in operation log');
        $this->assertLessThan($commitIdx, $beginIdx, 'BEGIN must precede COMMIT');
    }

    /**
     * Pins the phase-rank CASE in the ORDER BY. Mutation: delete the CASE expression
     * and only `id DESC` remains — this assertion then fails.
     * Order of the playoff-round arms is pinned by testConfFinalsRanksAboveEarlierPlayoffRoundsInRefreshQuery.
     */
    public function testPhaseRankCaseExpressionPresentInRefreshQuery(): void
    {
        $mockDb = new MockDatabase();
        (new RefreshIblHistStep($mockDb))->execute();

        $queries = implode("\n", $mockDb->getExecutedQueries());

        $this->assertStringContainsString(
            "WHEN 'end-of-season'",
            $queries,
            'Phase-rank CASE must be present in the dedup ORDER BY',
        );
        $this->assertStringContainsString(
            'ELSE 99',
            $queries,
            'Phase-rank fallback (ELSE 99) must be present',
        );
    }

    /**
     * Pins the preseason exclusion in the inner WHERE. Mutation: remove it and
     * preseason-only players get a fake ibl_hist row again.
     */
    public function testPreseasonSnapshotsAreExcludedInRefreshQuery(): void
    {
        $mockDb = new MockDatabase();
        (new RefreshIblHistStep($mockDb))->execute();

        $queries = implode("\n", $mockDb->getExecutedQueries());

        $this->assertStringContainsString(
            "WHERE s.stats_gm > 0 AND s.snapshot_phase <> 'preseason' AND s.snapshot_phase NOT LIKE 'offseason%'",
            $queries,
            'Preseason snapshots must be excluded from the ibl_hist refresh query',
        );
    }

    /**
     * Pins the offseason exclusion in the inner WHERE. Offseason snapshots carry the
     * prior season's stat line. Mutation: flip NOT LIKE to LIKE and this fails.
     */
    public function testOffseasonSnapshotsAreExcludedInRefreshQuery(): void
    {
        $mockDb = new MockDatabase();
        (new RefreshIblHistStep($mockDb))->execute();

        $queries = implode("\n", $mockDb->getExecutedQueries());

        $this->assertStringContainsString(
            "s.snapshot_phase NOT LIKE 'offseason%'",
            $queries,
            'Offseason snapshots must be excluded from the ibl_hist refresh query',
        );
    }

    /**
     * Pins stats_gm DESC as the first ORDER BY key. Mutation: move or remove
     * stats_gm DESC and this positional assertion fails.
     */
    public function testStatsGmDescPrecedesPhaseRankInRefreshQuery(): void
    {
        $mockDb = new MockDatabase();
        (new RefreshIblHistStep($mockDb))->execute();

        $queries = implode("\n", $mockDb->getExecutedQueries());

        $statsGmPos  = strpos($queries, 'stats_gm DESC');
        $phaseRankPos = strpos($queries, "WHEN 'end-of-season'");

        $this->assertNotFalse($statsGmPos, 'stats_gm DESC must be in the refresh query');
        $this->assertNotFalse($phaseRankPos, 'Phase-rank CASE must be in the refresh query');
        $this->assertLessThan(
            $phaseRankPos,
            $statsGmPos,
            'stats_gm DESC must appear before the phase-rank CASE in the ORDER BY',
        );
    }

    /**
     * Pins the playoff-round arm order: later rounds first, matching the Training
     * Camp baseline list. Mutation: restore the pre-#782 order (conf-finals after
     * rd1) and the conf-finals < rd2 assertion fails.
     */
    public function testConfFinalsRanksAboveEarlierPlayoffRoundsInRefreshQuery(): void
    {
        $mockDb = new MockDatabase();
        (new RefreshIblHistStep($mockDb))->execute();

        $queries = implode("\n", $mockDb->getExecutedQueries());

        $chain = [
            'finals',
            'heat-end',
            'conf-finals-gm4-7',
            'conf-finals-gm1-3',
            'playoffs-rd2-gm4-7',
            'playoffs-rd2-gm1-3',
            'playoffs-rd1-gm4-7',
            'playoffs-rd1-gm1-3',
            'heat-wb',
        ];

        $previousPhase = null;
        $previousPos = null;
        foreach ($chain as $phase) {
            $pos = strpos($queries, "WHEN '" . $phase . "'");
            $this->assertNotFalse($pos, "WHEN '{$phase}' must be in the refresh query");
            if ($previousPos !== null) {
                $this->assertLessThan(
                    $pos,
                    $previousPos,
                    "'{$previousPhase}' must rank above '{$phase}'",
                );
            }
            $previousPhase = $phase;
            $previousPos = $pos;
        }
    }
}
