<?php

declare(strict_types=1);

namespace Tests\SimRecap;

use PHPUnit\Framework\TestCase;
use SimRecap\SimSummaryRepository;
use Tests\WideUnit\Mocks\MockDatabase;

/**
 * recordGithubRunId() and the listAll() column, without a real DB.
 */
final class SimSummaryRepositoryRunIdTest extends TestCase
{
    /** A run id above 2^32, so a 32-bit bind would truncate it. */
    private const RUN_ID = 46956379176;

    public function testRecordGithubRunIdBindsRunIdAndSim(): void
    {
        $db = new MockDatabase();
        $db->setReturnTrue();

        $result = (new SimSummaryRepository($db))->recordGithubRunId(753, self::RUN_ID);

        self::assertTrue($result);
        $prepared = $db->getPreparedQueries();
        self::assertCount(1, $prepared);
        self::assertStringContainsString('UPDATE `ibl_sim_summaries` SET `github_run_id` = ? WHERE `sim` = ?', $prepared[0]);
        self::assertStringNotContainsString((string) self::RUN_ID, $prepared[0]);
        self::assertSame('ii', $db->getLastBoundTypes());
        self::assertSame([self::RUN_ID, 753], $db->getLastBoundParams());
    }

    public function testRecordGithubRunIdReturnsFalseWhenNoRowMatched(): void
    {
        $db = new MockDatabase();
        $db->setAffectedRows(0);

        self::assertFalse((new SimSummaryRepository($db))->recordGithubRunId(999, self::RUN_ID));
    }

    public function testListAllSelectsGithubRunId(): void
    {
        $db = new MockDatabase();
        $db->onQuery('ibl_sim_summaries', []);

        (new SimSummaryRepository($db))->listAll();

        $sql = implode("\n", $db->getExecutedQueries());
        self::assertStringContainsString('created_at, github_run_id,', $sql);
    }
}
