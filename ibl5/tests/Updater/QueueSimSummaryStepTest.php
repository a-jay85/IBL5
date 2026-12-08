<?php

declare(strict_types=1);

namespace Tests\Updater;

use PHPUnit\Framework\TestCase;
use Tests\WideUnit\Mocks\MockDatabase;
use Updater\Steps\QueueSimSummaryStep;

class QueueSimSummaryStepTest extends TestCase
{
    private MockDatabase $mockDb;

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();
    }

    public function testQueuesTheLatestSim(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 412, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(1);

        $step = $this->buildStep();
        $result = $step->execute();

        self::assertTrue($result->success);
        self::assertStringContainsString('412', $result->detail);

        $queries = $this->mockDb->getExecutedQueries();
        $found = false;
        foreach ($queries as $q) {
            if (stripos($q, 'INSERT IGNORE') !== false && stripos($q, 'ibl_sim_summaries') !== false) {
                $found = true;
                break;
            }
        }
        self::assertTrue($found, 'Expected an INSERT IGNORE into ibl_sim_summaries');
    }

    public function testSkipsWhenARowAlreadyExists(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 412, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(0);

        $step = $this->buildStep();
        $result = $step->execute();

        self::assertTrue($result->success);
        self::assertStringContainsString('already', $result->detail);
    }

    public function testSkipsWhenNoSimDatesExist(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', []);

        $step = $this->buildStep();
        $result = $step->execute();

        self::assertTrue($result->success);
        self::assertStringContainsString('No sim dates', $result->detail);

        $queries = $this->mockDb->getExecutedQueries();
        foreach ($queries as $q) {
            self::assertStringNotContainsStringIgnoringCase('ibl_sim_summaries', $q, 'Must not touch ibl_sim_summaries when no sim dates exist');
        }
    }

    public function testGetLabelIsStable(): void
    {
        $step = $this->buildStep();
        self::assertSame('Sim recap queued', $step->getLabel());
    }

    public function testStepIsRegisteredInTheUpdaterPipeline(): void
    {
        $src = (string) file_get_contents(__DIR__ . '/../../scripts/updateAllTheThings.php');

        self::assertStringContainsString('QueueSimSummaryStep', $src);
        self::assertSame(1, substr_count($src, 'QueueSimSummaryStep'));

        $posRefresh = strpos($src, 'RefreshIblHistStep');
        $posQueue = strpos($src, 'QueueSimSummaryStep');
        $posController = strpos($src, 'UpdaterController');
        self::assertIsInt($posRefresh, 'RefreshIblHistStep must be present in the pipeline');
        self::assertIsInt($posQueue, 'QueueSimSummaryStep must be present in the pipeline');
        self::assertIsInt($posController, 'UpdaterController must be present in the pipeline');
        self::assertGreaterThan($posRefresh, $posQueue, 'QueueSimSummaryStep must appear after RefreshIblHistStep');
        self::assertLessThan($posController, $posQueue, 'QueueSimSummaryStep must appear before UpdaterController');
    }

    public function testQueuedInlineHtmlContainsSimAndLink(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 412, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(1);

        $result = $this->buildStep()->execute();

        self::assertStringContainsString('has been queued for recap generation', $result->inlineHtml);
        self::assertStringContainsString(\SimRecap\SimSummaryLink::path(412), $result->inlineHtml);
    }

    public function testStateBLinksLastDoneSimNotCurrentSim(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 412, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(0);
        $this->mockDb->onQuery('ibl_sim_summaries', [
            ['sim' => 400, 'status' => 'done', 'attempts' => 3, 'generated_at' => '2026-01-01', 'created_at' => '2025-12-01', 'recap_length' => 500],
            ['sim' => 412, 'status' => 'pending', 'attempts' => 0, 'generated_at' => null, 'created_at' => '2026-01-07', 'recap_length' => null],
        ]);

        $result = $this->buildStep()->execute();

        self::assertStringContainsString('No new sim to recap this run', $result->inlineHtml);
        self::assertStringContainsString(\SimRecap\SimSummaryLink::path(400), $result->inlineHtml);
        self::assertStringNotContainsString(\SimRecap\SimSummaryLink::path(412), $result->inlineHtml);
    }

    public function testStateBRendersTextOnlyWhenNoDoneRecapExists(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 412, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(0);
        $this->mockDb->onQuery('ibl_sim_summaries', []);

        $result = $this->buildStep()->execute();

        self::assertSame(
            'No new sim to recap this run, and no recap has been generated yet.',
            $result->inlineHtml,
        );
    }

    public function testSentinelSimZeroProducesEmptyInlineHtml(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', []);

        $result = $this->buildStep()->execute();

        self::assertSame('', $result->inlineHtml);
    }

    public function testSkippedWhenPhaseIsPlayoffs(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Playoffs']]);

        $result = $this->buildStep()->execute();

        // skipped() sets success=true; detail contains the reason.
        self::assertTrue($result->success);
        self::assertStringContainsString('Playoffs', $result->detail);
    }

    public function testSkippedWhenNoPhaseIsSet(): void
    {
        // getSeasonPhase() returns '' when the setting row is absent.
        $this->mockDb->onQuery('ibl_settings', []);

        $result = $this->buildStep()->execute();

        self::assertTrue($result->success);
        self::assertStringContainsString('no season phase', $result->detail);
    }

    public function testPhaseGateSkipDoesNotTouchSimDatesOrSummaries(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Draft']]);

        $this->buildStep()->execute();

        $queries = $this->mockDb->getExecutedQueries();
        foreach ($queries as $q) {
            self::assertStringNotContainsStringIgnoringCase(
                'ibl_sim_dates',
                $q,
                'Phase-gated skip must not read ibl_sim_dates',
            );
            self::assertStringNotContainsStringIgnoringCase(
                'ibl_sim_summaries',
                $q,
                'Phase-gated skip must not touch ibl_sim_summaries',
            );
        }
    }

    public function testEscapingPrimitiveNeutralizesHtmlPayload(): void
    {
        // $sim is typed int through the call chain, so injection via execute() is
        // type-blocked under declare(strict_types=1). This test proves the escape
        // primitive itself neutralizes a payload — a regression guard if the type
        // constraint ever changes.
        $dangerous = '1"><script>alert(1)</script>';
        $escaped = \Security\HtmlSanitizer::e($dangerous);

        self::assertStringNotContainsString('<', $escaped);
        self::assertStringNotContainsString('"', $escaped);
    }

    public function testQueuedSimDispatchesOnce(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 731, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(1);

        $bodies = [];
        $dispatcher = $this->buildDispatcher(static function (string $url, array $headers, string $body) use (&$bodies): array {
            $bodies[] = $body;
            return ['status' => 204, 'body' => ''];
        });

        $result = $this->buildStep($dispatcher)->execute();

        self::assertCount(1, $bodies);
        $decoded = json_decode($bodies[0], true);
        self::assertIsArray($decoded);
        self::assertSame('master', $decoded['ref']);
        self::assertStringEndsWith('GitHub Actions run dispatched.', $result->detail);
    }

    public function testDispatchFailureDoesNotChangeStepResult(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 731, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(1);

        $dispatcher = $this->buildDispatcher(static function (string $url, array $headers, string $body): array {
            throw new \RuntimeException('network down');
        });

        $result = $this->buildStep($dispatcher)->execute();

        self::assertTrue($result->success);
        self::assertStringEndsWith('Dispatch failed; the next scheduled check will pick it up.', $result->detail);
    }

    public function testExistingRowDoesNotDispatch(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 731, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(0);

        $calls = 0;
        $dispatcher = $this->buildDispatcher(static function (string $url, array $headers, string $body) use (&$calls): array {
            $calls++;
            return ['status' => 204, 'body' => ''];
        });

        $result = $this->buildStep($dispatcher)->execute();

        self::assertSame(0, $calls);
        self::assertSame('Sim 731 already has a summary row.', $result->detail);
    }

    public function testNoDispatcherKeepsLegacyMessage(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 731, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(1);

        $result = $this->buildStep()->execute();

        self::assertSame('Queued sim 731 for recap generation.', $result->detail);
    }

    /** @param callable(string, list<string>, string): array{status: int, body: string} $transport */
    private function buildDispatcher(callable $transport): \SimRecap\GitHubDispatchClient
    {
        return new \SimRecap\GitHubDispatchClient('t0k', 'a-jay85/IBL5', 'sim-recap', $transport);
    }

    private function buildStep(
        ?\SimRecap\GitHubDispatchClient $dispatcher = null,
        ?\Closure $poster = null,
        ?\SimRecap\SimSummaryRepository $summaries = null,
    ): QueueSimSummaryStep {
        $summaries ??= new \SimRecap\SimSummaryRepository($this->mockDb);
        $seasonQuery = new \Season\SeasonQueryRepository($this->mockDb);
        return new QueueSimSummaryStep($summaries, $seasonQuery, $dispatcher, $poster);
    }

    private function seedQueuedSim(): void
    {
        $this->mockDb->onQuery('ibl_settings', [['setting_value' => 'Regular Season']]);
        $this->mockDb->onQuery('ibl_sim_dates', [['sim' => 731, 'start_date' => '2026-01-01', 'end_date' => '2026-01-07']]);
        $this->mockDb->setAffectedRows(1);
    }

    /** @return \SimRecap\GitHubDispatchClient a client whose workflow_dispatch returns run 46956379176 */
    private function runIdDispatcher(): \SimRecap\GitHubDispatchClient
    {
        return $this->buildDispatcher(static fn (string $url, array $headers, string $body): array => [
            'status' => 200,
            'body' => '{"workflow_run_id":46956379176}',
        ]);
    }

    /** @return \SimRecap\GitHubDispatchClient a client whose workflow_dispatch fails and whose fallback succeeds */
    private function fallbackDispatcher(): \SimRecap\GitHubDispatchClient
    {
        $calls = 0;
        return $this->buildDispatcher(static function (string $url, array $headers, string $body) use (&$calls): array {
            $calls++;
            return $calls === 1 ? ['status' => 403, 'body' => ''] : ['status' => 204, 'body' => ''];
        });
    }

    /** @return \SimRecap\GitHubDispatchClient a client whose two calls both fail */
    private function failingDispatcher(): \SimRecap\GitHubDispatchClient
    {
        return $this->buildDispatcher(static fn (string $url, array $headers, string $body): array => ['status' => 500, 'body' => '']);
    }

    public function testSavesRunIdWhenDispatchReturnsOne(): void
    {
        $this->seedQueuedSim();
        $summaries = $this->createMock(\SimRecap\SimSummaryRepository::class);
        $summaries->method('queuePendingIfAbsent')->willReturn(true);
        $summaries->expects(self::once())->method('recordGithubRunId')->with(731, 46956379176)->willReturn(true);

        $this->buildStep($this->runIdDispatcher(), null, $summaries)->execute();
    }

    public function testPostsRunLinkLineToAdminChat(): void
    {
        $this->seedQueuedSim();
        $lines = [];
        $poster = static function (string $line) use (&$lines): void {
            $lines[] = $line;
        };

        $this->buildStep($this->runIdDispatcher(), $poster)->execute();

        self::assertSame(
            ['Sim 731 recap is queued on GitHub Actions. It usually starts within a few minutes. Watch it: https://github.com/a-jay85/IBL5/actions/runs/46956379176'],
            $lines,
        );
    }

    public function testThrowingPosterLeavesStepResultUnchanged(): void
    {
        $this->seedQueuedSim();
        $poster = static function (string $line): void {
            throw new \RuntimeException('discord down');
        };

        $result = $this->buildStep($this->runIdDispatcher(), $poster)->execute();

        self::assertTrue($result->success);
        self::assertSame('Queued sim 731 for recap generation. GitHub Actions run dispatched.', $result->detail);
    }

    public function testRecordFailureStillPostsAndSucceeds(): void
    {
        $this->seedQueuedSim();
        $summaries = self::createStub(\SimRecap\SimSummaryRepository::class);
        $summaries->method('queuePendingIfAbsent')->willReturn(true);
        $summaries->method('recordGithubRunId')->willThrowException(new \RuntimeException('Unknown column'));
        $lines = [];
        $poster = static function (string $line) use (&$lines): void {
            $lines[] = $line;
        };

        $result = $this->buildStep($this->runIdDispatcher(), $poster, $summaries)->execute();

        self::assertTrue($result->success);
        self::assertSame('Queued sim 731 for recap generation. GitHub Actions run dispatched.', $result->detail);
        self::assertCount(1, $lines);
    }

    public function testFallbackPostsLineWithoutLinkAndSavesNothing(): void
    {
        $this->seedQueuedSim();
        $summaries = $this->createMock(\SimRecap\SimSummaryRepository::class);
        $summaries->method('queuePendingIfAbsent')->willReturn(true);
        $summaries->expects(self::never())->method('recordGithubRunId');
        $lines = [];
        $poster = static function (string $line) use (&$lines): void {
            $lines[] = $line;
        };

        $this->buildStep($this->fallbackDispatcher(), $poster, $summaries)->execute();

        self::assertSame(['Sim 731 recap is queued on GitHub Actions. It usually starts within a few minutes.'], $lines);
    }

    public function testDispatchFailurePostsScheduledCheckLine(): void
    {
        $this->seedQueuedSim();
        $lines = [];
        $poster = static function (string $line) use (&$lines): void {
            $lines[] = $line;
        };

        $result = $this->buildStep($this->failingDispatcher(), $poster)->execute();

        self::assertSame(["Sim 731 recap is queued. GitHub didn't start a run, so the next scheduled check will pick it up."], $lines);
        self::assertStringEndsWith('Dispatch failed; the next scheduled check will pick it up.', $result->detail);
    }

    public function testNullDispatcherPostsNothing(): void
    {
        $this->seedQueuedSim();
        $lines = [];
        $poster = static function (string $line) use (&$lines): void {
            $lines[] = $line;
        };

        $this->buildStep(null, $poster)->execute();

        self::assertSame([], $lines);
    }

    public function testFactorySiteWiresAdminChatPoster(): void
    {
        $src = (string) file_get_contents(__DIR__ . '/../../scripts/updateAllTheThings.php');

        self::assertSame(1, substr_count($src, 'QueueSimSummaryStep'));
        $posQueue = strpos($src, 'QueueSimSummaryStep');
        $posPoster = strpos($src, "postToChannel('admin-chat'");
        $posController = strpos($src, 'UpdaterController');
        self::assertIsInt($posQueue);
        self::assertIsInt($posPoster, 'the factory site must pass an admin-chat poster');
        self::assertIsInt($posController);
        self::assertGreaterThan($posQueue, $posPoster);
        self::assertLessThan($posController, $posPoster);
    }
}
