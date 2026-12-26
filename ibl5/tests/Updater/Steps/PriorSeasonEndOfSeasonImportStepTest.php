<?php

declare(strict_types=1);

namespace Tests\Updater\Steps;

use JsbParser\Contracts\JsbImportRepositoryInterface;
use JsbParser\DraFileParser;
use JsbParser\HofFileParser;
use JsbParser\JsbImportResult;
use JsbParser\JsbImportService;
use JsbParser\PlayerIdResolver;
use JsbParser\RetFileParser;
use PHPUnit\Framework\MockObject\MockObject;
use PHPUnit\Framework\TestCase;
use Updater\Contracts\JsbSourceResolverInterface;
use Updater\SourceProvenance;
use Updater\Steps\PriorSeasonEndOfSeasonImportStep;

/**
 * @covers \Updater\Steps\PriorSeasonEndOfSeasonImportStep
 */
final class PriorSeasonEndOfSeasonImportStepTest extends TestCase
{
    private const HIS_LINE = 'Celtics (24-58) (%d)';
    private const PRIOR_YEAR = 2008;
    private const RET_DATA = "Prior Ret 200000301\n";
    private const EMPTY_RET_DATA = "0\r\n\r\n0\r\n";
    private const EMPTY_DRA_DATA = "\r\n";

    private JsbImportRepositoryInterface $stubRepo;
    private JsbImportService $stubService;
    private JsbSourceResolverInterface $stubResolver;

    protected function setUp(): void
    {
        $this->stubRepo = self::createStub(JsbImportRepositoryInterface::class);
        $this->stubService = self::createStub(JsbImportService::class);
        $this->stubResolver = self::createStub(JsbSourceResolverInterface::class);
    }

    public function testSkipsWhenPriorSeasonHasNoChampion(): void
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturnMap([[2008, false]]);

        $result = $this->buildStep(repo: $repo)->execute();

        self::assertTrue($result->success);
        self::assertTrue($result->skipped);
        self::assertSame('No champion recorded for 2008', $result->detail);
    }

    public function testRunsImportsWhenPriorYearChampionExists(): void
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturnMap([[2008, true], [2009, false]]);
        $repo->method('hasRetiredPlayersForYear')->willReturn(false);

        $service = $this->serviceMock();
        $service->expects(self::once())->method('processDraData');

        $result = $this->buildStep(repo: $repo, service: $service, resolver: $this->fileResolver($this->realFiles()))->execute();

        self::assertTrue($result->success);
        self::assertFalse($result->skipped);
    }

    public function testSkipsWhenEveryPriorSeasonImportAlreadyRan(): void
    {
        $service = self::createMock(JsbImportService::class);
        $service->expects(self::never())->method('processDraData');
        $service->expects(self::never())->method('processRetData');
        $service->expects(self::never())->method('processHofData');
        $service->expects(self::never())->method('processAwaData');

        $result = $this->buildStep(
            repo: $this->allImportedRepo(),
            service: $service,
            resolver: $this->fileResolver($this->realFiles()),
        )->execute();

        self::assertTrue($result->skipped);
        self::assertSame('Prior-season imports already ran for 2008', $result->detail);
    }

    /**
     * The draft check keys on the newest draft in the file (2007 here), not on
     * the prior season's year.
     */
    public function testImportsDraftWhenNewestArchivedDraftYearIsMissing(): void
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturn(true);
        $repo->method('hasDraftResultsForYear')->willReturnMap([[2006, true], [2007, false]]);
        $repo->method('hasRetiredPlayersForYear')->willReturn(true);
        $repo->method('hasHofInducteesForYear')->willReturnMap([[2007, true]]);
        $repo->method('hasStatLeaderAwardsForYear')->willReturn(true);

        $service = $this->serviceMock();
        $service->expects(self::once())->method('processDraData');
        $service->expects(self::never())->method('processHofData');

        $this->buildStep(repo: $repo, service: $service, resolver: $this->fileResolver($this->realFiles()))->execute();
    }

    /**
     * The Hall of Fame check keys on the newest induction in the file (2007
     * here), so a year with no inductees does not force a nightly re-import.
     */
    public function testImportsHofWhenNewestArchivedInductionYearIsMissing(): void
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturn(true);
        $repo->method('hasDraftResultsForYear')->willReturnMap([[2007, true]]);
        $repo->method('hasRetiredPlayersForYear')->willReturn(true);
        $repo->method('hasHofInducteesForYear')->willReturnMap([[2005, true], [2007, false]]);
        $repo->method('hasStatLeaderAwardsForYear')->willReturn(true);

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processDraData');
        $service->expects(self::once())->method('processHofData');

        $this->buildStep(repo: $repo, service: $service, resolver: $this->fileResolver($this->realFiles()))->execute();
    }

    /**
     * A file missing from the archive is skipped without failing the step, and
     * the next run imports it once it is there.
     */
    public function testMissingArchiveFileIsSkippedThenRetriedNextRun(): void
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturn(true);
        $repo->method('hasRetiredPlayersForYear')->willReturn(true);
        $repo->method('hasStatLeaderAwardsForYear')->willReturn(false);

        $files = $this->realFiles();
        $withoutAwa = $files;
        $withoutAwa['awa'] = null;

        $firstNight = $this->serviceMock();
        $firstNight->expects(self::never())->method('processAwaData');
        $first = $this->buildStep(repo: $repo, service: $firstNight, resolver: $this->fileResolver($withoutAwa))->execute();

        self::assertTrue($first->success);
        self::assertFalse($first->skipped);
        self::assertContains('AWA: not found in the 2008 archive, will retry next run', $first->messages);

        $secondNight = $this->serviceMock();
        $secondNight->expects(self::once())->method('processAwaData')->with($files['awa'], $files['car'], 2008);
        $second = $this->buildStep(repo: $repo, service: $secondNight, resolver: $this->fileResolver($files))->execute();

        self::assertTrue($second->success);
    }

    /**
     * Retirees landed on an earlier night but the awards file was missing then.
     * The awards import must still run.
     */
    public function testImportsAwardsWhenRetireesPresentButAwardsAbsent(): void
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturn(true);
        $repo->method('hasRetiredPlayersForYear')->willReturnMap([[2008, true]]);

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processRetData');
        $service->expects(self::once())->method('processAwaData')->with('data', 'data', 2008);

        $result = $this->buildStep(repo: $repo, service: $service, resolver: $this->archiveResolver(2008))->execute();

        self::assertFalse($result->skipped);
    }

    public function testForwardsPriorYearToRetAndAwaImports(): void
    {
        $service = $this->serviceMock();
        $service->expects(self::once())->method('processRetData')->with(self::RET_DATA, 2008);
        $service->expects(self::once())->method('processAwaData')->with('data', 'data', 2008);

        $this->buildStep(
            repo: $this->championRepo(),
            service: $service,
            resolver: $this->archiveResolver(2008),
        )->execute();
    }

    public function testRejectsDiskFallbackSource(): void
    {
        $service = self::createMock(JsbImportService::class);
        $service->expects(self::never())->method('processDraData');
        $service->expects(self::never())->method('processRetData');
        $service->expects(self::never())->method('processHofData');
        $service->expects(self::never())->method('processAwaData');

        $this->buildStep(
            repo: $this->championRepo(),
            service: $service,
            resolver: $this->diskResolver(),
        )->execute();
    }

    public function testRejectsWhenProvenanceIsNull(): void
    {
        $resolver = self::createStub(JsbSourceResolverInterface::class);
        $resolver->method('getContents')->willReturn('data');
        $resolver->method('describeLastSource')->willReturn(null);

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processRetData');

        $this->buildStep(repo: $this->championRepo(), service: $service, resolver: $resolver)->execute();
    }

    public function testRejectsArchiveDeclaringDifferentSeasonYear(): void
    {
        $service = $this->serviceMock();
        $service->expects(self::never())->method('processRetData');

        $this->buildStep(
            repo: $this->championRepo(),
            service: $service,
            resolver: $this->archiveResolver(2009),
        )->execute();
    }

    public function testImportsArchiveWithUnparsedSeasonYear(): void
    {
        $service = $this->serviceMock();
        $service->expects(self::once())->method('processRetData')->with(self::RET_DATA, 2008);

        $this->buildStep(
            repo: $this->championRepo(),
            service: $service,
            resolver: $this->archiveResolver(null),
        )->execute();
    }

    /**
     * A rejected source surfaces its reason in StepResult::$messages.
     */
    public function testReportsRejectedSourceInMessages(): void
    {
        $result = $this->buildStep(
            repo: $this->championRepo(),
            resolver: $this->diskResolver(),
        )->execute();

        self::assertContains('RET: skipped, source is not the 2008 archive', $result->messages);
    }

    /**
     * An import error keeps its text, so the updater page shows it under the
     * file's summary line instead of a bare count.
     */
    public function testSurfacesImportErrorTextInMessages(): void
    {
        $hofResult = new JsbImportResult();
        $hofResult->addError('HOF parse failed: bad data');

        $service = self::createStub(JsbImportService::class);
        $service->method('processDraData')->willReturn(new JsbImportResult());
        $service->method('processRetData')->willReturn(new JsbImportResult());
        $service->method('processHofData')->willReturn($hofResult);
        $service->method('processAwaData')->willReturn(new JsbImportResult());

        $result = $this->buildStep(
            repo: $this->championRepo(),
            service: $service,
            resolver: $this->archiveResolver(2008),
        )->execute();

        $hofLine = array_search('HOF: 1 errors', $result->messages, true);
        self::assertIsInt($hofLine);
        self::assertSame('ERROR: HOF parse failed: bad data', $result->messages[$hofLine + 1]);
        self::assertSame(1, $result->messageErrorCount);
    }

    /**
     * A .ret missing from the archive is retried every night, even when the
     * other three files are done.
     */
    public function testMissingRetFileKeepsRetryingWhileOtherFilesAreDone(): void
    {
        $files = $this->realFiles();
        $files['ret'] = null;

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processRetData');

        $result = $this->buildStep(
            repo: $this->allImportedExceptRetRepo(),
            service: $service,
            resolver: $this->fileResolver($files),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertContains(
            'RET: waiting for a save made after the 2008 season closed '
                . '(.ret not found in IBL5-2007-08-finals.zip), will retry next run',
            $result->messages,
        );
    }

    /**
     * A .ret that comes from the live disk file is rejected and retried every
     * night, even when the other three files are done.
     */
    public function testRejectedRetSourceKeepsRetryingWhileOtherFilesAreDone(): void
    {
        $service = $this->serviceMock();
        $service->expects(self::never())->method('processRetData');

        $result = $this->buildStep(
            repo: $this->allImportedExceptRetRepo(),
            service: $service,
            resolver: $this->retRejectingResolver($this->realFiles()),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertContains(
            'RET: waiting for a save made after the 2008 season closed '
                . '(.ret came from IBL5.ret but .his came from IBL5-2007-08-finals.zip), will retry next run',
            $result->messages,
        );
    }

    /**
     * An unparseable .hof still reaches processHofData, so its parse error is
     * reported.
     */
    public function testUnparseableHofFileStillRunsHofImport(): void
    {
        $threw = false;
        try {
            HofFileParser::parse('data');
        } catch (\RuntimeException) {
            $threw = true;
        }
        self::assertTrue($threw, 'fixture must make HofFileParser::parse throw');

        $files = $this->realFiles();
        $files['hof'] = 'data';

        $service = $this->serviceMock();
        $service->expects(self::once())->method('processHofData');

        $result = $this->buildStep(
            repo: $this->allImportedRepo(),
            service: $service,
            resolver: $this->fileResolver($files),
        )->execute();

        self::assertFalse($result->skipped);
    }

    /**
     * A season with no retirees writes no rows, so the retiree table check can
     * never pass. A fetched .ret that lists nobody must count as done.
     *
     * Corpus scan of the real season archives (2026-11-16): 90-91 and 92-93 are
     * the only seasons with zero retirees, so they were the only ones that
     * were rerun-nightly before this gate.
     */
    public function testZeroRetireeRetFileCountsAsDone(): void
    {
        self::assertSame([], RetFileParser::parse(self::EMPTY_RET_DATA));

        $files = $this->realFiles();
        $files['ret'] = self::EMPTY_RET_DATA;

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processRetData');

        $result = $this->buildStep(
            repo: $this->championRepo(),
            service: $service,
            resolver: $this->fileResolver($files),
        )->execute();

        $retLines = array_filter(
            $result->messages,
            static fn (string $message): bool => str_starts_with($message, 'RET:'),
        );
        self::assertSame([], array_values($retLines));
    }

    public function testStepSkipsWhenOnlyRemainingFileIsEmptyRet(): void
    {
        $files = $this->realFiles();
        $files['ret'] = self::EMPTY_RET_DATA;

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processRetData');

        $result = $this->buildStep(
            repo: $this->allImportedExceptRetRepo(),
            service: $service,
            resolver: $this->fileResolver($files),
        )->execute();

        self::assertTrue($result->skipped);
        self::assertSame('Prior-season imports already ran for 2008', $result->detail);
    }

    public function testEmptyDraFileCountsAsDone(): void
    {
        self::assertSame([], DraFileParser::parse(self::EMPTY_DRA_DATA));

        $files = $this->realFiles();
        $files['dra'] = self::EMPTY_DRA_DATA;

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processDraData');

        $result = $this->buildStep(
            repo: $this->allImportedRepo(),
            service: $service,
            resolver: $this->fileResolver($files),
        )->execute();

        self::assertTrue($result->skipped);
    }

    public function testEmptyHofFileCountsAsDone(): void
    {
        $emptyHof = str_repeat(' ', 8000);
        self::assertSame([], HofFileParser::parse($emptyHof));

        $files = $this->realFiles();
        $files['hof'] = $emptyHof;

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processHofData');

        $result = $this->buildStep(
            repo: $this->allImportedRepo(),
            service: $service,
            resolver: $this->fileResolver($files),
        )->execute();

        self::assertTrue($result->skipped);
    }

    public function testWaitsForClosedSaveBeforeImportingRetirees(): void
    {
        $files = $this->realFiles();
        $files['his'] = self::hisEndingAt(self::PRIOR_YEAR - 1);

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processRetData');

        $result = $this->buildStep(
            repo: $this->championRepo(),
            service: $service,
            resolver: $this->fileResolver($files),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertContains(
            'RET: waiting for a save made after the 2008 season closed '
                . '(IBL5-2007-08-finals.zip .his ends at season 2007), will retry next run',
            $result->messages,
        );
    }

    /**
     * A save made after the close can still predate the draft. The older draft
     * being stored does not make the step done.
     */
    public function testDraftWaitsUntilPriorSeasonDraftIsInSave(): void
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturn(true);
        $repo->method('hasDraftResultsForYear')->willReturn(true);
        $repo->method('hasRetiredPlayersForYear')->willReturn(true);
        $repo->method('hasHofInducteesForYear')->willReturn(true);
        $repo->method('hasStatLeaderAwardsForYear')->willReturn(true);

        $files = $this->realFiles();
        $files['dra'] = "***** 2006 rookie draft *****\nRound 1 Pick 1\nLakers: SF John Doe\n";

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processDraData');

        $result = $this->buildStep(repo: $repo, service: $service, resolver: $this->fileResolver($files))->execute();

        self::assertFalse($result->skipped);
        self::assertContains(
            'DRA: newest draft in the save is 2006, waiting for the 2007 draft, will retry next run',
            $result->messages,
        );
    }

    public function testHofWaitsOnPreCloseSave(): void
    {
        $files = $this->realFiles();
        $files['his'] = self::hisEndingAt(self::PRIOR_YEAR - 1);

        $service = $this->serviceMock();
        $service->expects(self::never())->method('processHofData');

        $result = $this->buildStep(
            repo: $this->championRepo(),
            service: $service,
            resolver: $this->fileResolver($files),
        )->execute();

        $waiting = array_filter(
            $result->messages,
            static fn (string $m): bool => str_starts_with($m, 'HOF: waiting for a save made after the 2008 season closed'),
        );
        self::assertCount(1, $waiting);
    }

    public function testStoredAwardsWithPidsAreNotReadAgain(): void
    {
        $service = $this->serviceMock();
        $service->expects(self::never())->method('processAwaData');

        $result = $this->buildStep(
            repo: $this->allImportedRepo(),
            service: $service,
            resolver: $this->fileResolver($this->realFiles()),
        )->execute();

        self::assertTrue($result->skipped);
    }

    public function testAwardsWithoutPidAreReadAgainToClaimOnly(): void
    {
        $claimed = new JsbImportResult();
        $claimed->addUpdated();
        $service = self::createMock(JsbImportService::class);
        $service->expects(self::once())->method('processAwaData')
            ->with('awa-data', 'car-data', 2008, true)
            ->willReturn($claimed);

        $result = $this->buildStep(
            repo: $this->unlinkedAwardsRepo(),
            service: $service,
            resolver: $this->fileResolver($this->realFiles()),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertContains('AWA: ' . $claimed->summary(), $result->messages);
    }

    public function testClaimPassWithNothingToClaimLeavesTheStepSkipped(): void
    {
        $service = $this->serviceMock();
        $service->expects(self::once())->method('processAwaData');

        $result = $this->buildStep(
            repo: $this->unlinkedAwardsRepo(),
            service: $service,
            resolver: $this->fileResolver($this->realFiles()),
        )->execute();

        self::assertTrue($result->skipped);
        self::assertSame('Prior-season imports already ran for 2008', $result->detail);
    }

    public function testClaimPassErrorIsReported(): void
    {
        $failed = new JsbImportResult();
        $failed->addError('claim broke');
        $service = self::createStub(JsbImportService::class);
        $service->method('processAwaData')->willReturn($failed);

        $result = $this->buildStep(
            repo: $this->unlinkedAwardsRepo(),
            service: $service,
            resolver: $this->fileResolver($this->realFiles()),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertContains('ERROR: claim broke', $result->messages);
        self::assertSame(1, $result->messageErrorCount);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function claimSourceProvider(): array
    {
        return ['no .awa' => ['awa'], 'no .car' => ['car']];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('claimSourceProvider')]
    public function testClaimPassWithAMissingFileStaysQuiet(string $missing): void
    {
        $files = $this->realFiles();
        $files[$missing] = null;
        $service = $this->serviceMock();
        $service->expects(self::never())->method('processAwaData');

        $result = $this->buildStep(
            repo: $this->unlinkedAwardsRepo(),
            service: $service,
            resolver: $this->fileResolver($files),
        )->execute();

        self::assertTrue($result->skipped);
        self::assertSame([], array_values(array_filter(
            $result->messages,
            static fn (string $message): bool => str_starts_with($message, 'AWA:'),
        )));
    }

    private function unlinkedAwardsRepo(): JsbImportRepositoryInterface
    {
        $repo = $this->allImportedRepo();
        self::assertInstanceOf(\PHPUnit\Framework\MockObject\Stub::class, $repo);
        $repo->method('hasStatLeaderAwardsWithoutPid')->willReturnMap([[2008, true]]);

        return $repo;
    }

    public function testDropInCurrentSaveRemovesRetireeWhenPriorSeasonAlreadyImported(): void
    {
        $repo = $this->storedRetireesRepo();
        $repo->expects(self::once())->method('removeRetiredPlayer')->with(200000302, 2008)->willReturn(1);

        $result = $this->buildStep(
            repo: $repo,
            service: $this->realService($repo),
            resolver: $this->fileResolver($this->realFiles()),
            currentResolver: $this->fileResolver(['ret' => self::RET_DATA]),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertContains('RET: 1 removed', $result->messages);
        self::assertContains(
            'Removed retiree Dropped Ret (200000302) at 2008: this save no longer lists him',
            $result->messages,
        );
    }

    public function testCurrentSaveClosedAtLaterSeasonIsNotReadForPriorRetirees(): void
    {
        $repo = $this->storedRetireesRepo();
        $repo->expects(self::never())->method('upsertRetiredPlayer');
        $repo->expects(self::never())->method('removeRetiredPlayer');

        $result = $this->buildStep(
            repo: $repo,
            service: $this->realService($repo),
            resolver: $this->fileResolver($this->realFiles()),
            currentResolver: $this->fileResolver([
                'ret' => "Next Ret 200000401\nOther Ret 200000402\n",
                'his' => self::hisEndingAt(self::PRIOR_YEAR + 1),
            ]),
        )->execute();

        self::assertTrue($result->skipped);
    }

    public function testUnchangedCurrentSaveKeepsStepSkipped(): void
    {
        $repo = $this->storedRetireesRepo();
        $repo->expects(self::exactly(2))->method('upsertRetiredPlayer')->willReturn(0);
        $repo->expects(self::never())->method('removeRetiredPlayer');

        $result = $this->buildStep(
            repo: $repo,
            service: $this->realService($repo),
            resolver: $this->fileResolver($this->realFiles()),
            currentResolver: $this->fileResolver(['ret' => self::RET_DATA . "Dropped Ret 200000302\n"]),
        )->execute();

        self::assertTrue($result->skipped);
        self::assertSame('Prior-season imports already ran for 2008', $result->detail);
    }

    public function testChangedRetireeRowInCurrentSaveIsReported(): void
    {
        $repo = $this->storedRetireesRepo();
        $repo->expects(self::exactly(2))->method('upsertRetiredPlayer')->willReturnCallback(
            static fn (array $record): int => $record['jsb_pid'] === 200000301 ? 2 : 0,
        );

        $this->assertCurrentSaveReportsOneUpdate($repo);
    }

    public function testRetiredFlagWriteAloneIsReported(): void
    {
        $repo = $this->storedRetireesRepo();
        $repo->method('getPlayerName')->willReturn('Known Player');
        $repo->method('upsertRetiredPlayer')->willReturn(0);
        $repo->expects(self::exactly(2))->method('markPlayerRetired')->willReturnCallback(
            static fn (int $pid): int => $pid === 200000301 ? 1 : 0,
        );

        $this->assertCurrentSaveReportsOneUpdate($repo);
    }

    private function assertCurrentSaveReportsOneUpdate(JsbImportRepositoryInterface $repo): void
    {
        $result = $this->buildStep(
            repo: $repo,
            service: $this->realService($repo),
            resolver: $this->fileResolver($this->realFiles()),
            currentResolver: $this->fileResolver(['ret' => self::RET_DATA . "Dropped Ret 200000302\n"]),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertContains('RET: 1 updated', $result->messages);
    }

    public function testEqualInsertAndRemovalCountsStillReportTheRun(): void
    {
        $repo = $this->storedRetireesRepo();
        $repo->method('upsertRetiredPlayer')->willReturnCallback(
            static fn (array $record): int => $record['jsb_pid'] === 200000303 ? 1 : 0,
        );
        $repo->expects(self::once())->method('removeRetiredPlayer')->with(200000302, 2008)->willReturn(1);

        $result = $this->buildStep(
            repo: $repo,
            service: $this->realService($repo),
            resolver: $this->fileResolver($this->realFiles()),
            currentResolver: $this->fileResolver(['ret' => self::RET_DATA . "New Ret 200000303\n"]),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertContains('RET: 1 inserted, 1 removed', $result->messages);
    }

    public function testEqualInsertAndUpdateCountsStillReportTheRun(): void
    {
        $repo = $this->storedRetireesRepo();
        $repo->method('upsertRetiredPlayer')->willReturnCallback(
            static fn (array $record): int => match ($record['jsb_pid']) {
                200000301 => 2,
                200000303 => 1,
                default => 0,
            },
        );
        $repo->expects(self::never())->method('removeRetiredPlayer');

        $result = $this->buildStep(
            repo: $repo,
            service: $this->realService($repo),
            resolver: $this->fileResolver($this->realFiles()),
            currentResolver: $this->fileResolver([
                'ret' => self::RET_DATA . "Dropped Ret 200000302\nNew Ret 200000303\n",
            ]),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertContains('RET: 1 inserted, 1 updated', $result->messages);
    }

    public function testEqualInsertAndErrorCountsStillReportTheRun(): void
    {
        $repo = $this->storedRetireesRepo();
        $repo->method('upsertRetiredPlayer')->willReturnCallback(
            static fn (array $record): int => $record['jsb_pid'] === 200000303 ? 1 : 0,
        );
        $repo->expects(self::once())->method('removeRetiredPlayer')->willThrowException(new \RuntimeException('delete boom'));

        $result = $this->buildStep(
            repo: $repo,
            service: $this->realService($repo),
            resolver: $this->fileResolver($this->realFiles()),
            currentResolver: $this->fileResolver(['ret' => self::RET_DATA . "New Ret 200000303\n"]),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertSame(1, $result->messageErrorCount);
        self::assertContains('ERROR: Retired player removal failed for Dropped Ret: delete boom', $result->messages);
    }

    public function testRefusedCurrentSaveListReportsError(): void
    {
        $repo = $this->storedRetireesRepo();
        $repo->expects(self::never())->method('removeRetiredPlayer');

        $result = $this->buildStep(
            repo: $repo,
            service: $this->realService($repo),
            resolver: $this->fileResolver($this->realFiles()),
            currentResolver: $this->fileResolver(['ret' => self::EMPTY_RET_DATA]),
        )->execute();

        self::assertFalse($result->skipped);
        self::assertSame(1, $result->messageErrorCount);
    }

    /**
     * Every prior-season part is done and two retirees are stored for the prior year.
     *
     * @return JsbImportRepositoryInterface&MockObject
     */
    private function storedRetireesRepo(): JsbImportRepositoryInterface&MockObject
    {
        $repo = self::createMock(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturn(true);
        $repo->method('hasDraftResultsForYear')->willReturn(true);
        $repo->method('hasRetiredPlayersForYear')->willReturn(true);
        $repo->method('hasHofInducteesForYear')->willReturn(true);
        $repo->method('hasStatLeaderAwardsForYear')->willReturn(true);
        $repo->method('getRetiredPlayersForYear')->willReturn([
            200000301 => 'Prior Ret',
            200000302 => 'Dropped Ret',
        ]);

        return $repo;
    }

    private function realService(JsbImportRepositoryInterface $repo): JsbImportService
    {
        return new JsbImportService($repo, self::createStub(PlayerIdResolver::class));
    }

    private function buildStep(
        ?JsbImportRepositoryInterface $repo = null,
        ?JsbImportService $service = null,
        ?JsbSourceResolverInterface $resolver = null,
        ?JsbSourceResolverInterface $currentResolver = null,
    ): PriorSeasonEndOfSeasonImportStep {
        return new PriorSeasonEndOfSeasonImportStep(
            $repo ?? $this->stubRepo,
            $service ?? $this->stubService,
            self::PRIOR_YEAR,
            $resolver ?? $this->stubResolver,
            $currentResolver ?? self::createStub(JsbSourceResolverInterface::class),
        );
    }

    private function championRepo(): JsbImportRepositoryInterface
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturn(true);
        $repo->method('hasRetiredPlayersForYear')->willReturn(false);

        return $repo;
    }

    /**
     * Mock whose four import methods each return an empty result, so a test
     * adds expects() only for the call it cares about.
     *
     * @return JsbImportService&MockObject
     */
    private function serviceMock(): JsbImportService&MockObject
    {
        $service = self::createMock(JsbImportService::class);
        $service->method('processDraData')->willReturn(new JsbImportResult());
        $service->method('processRetData')->willReturn(new JsbImportResult());
        $service->method('processHofData')->willReturn(new JsbImportResult());
        $service->method('processAwaData')->willReturn(new JsbImportResult());

        return $service;
    }

    private function archiveResolver(?int $declaredYear): JsbSourceResolverInterface
    {
        $resolver = self::createStub(JsbSourceResolverInterface::class);
        $his = self::hisEndingAt(self::PRIOR_YEAR);
        $resolver->method('getContents')->willReturnCallback(
            static fn (string $extension): string => match ($extension) {
                'ret' => self::RET_DATA,
                'his' => $his,
                default => 'data',
            },
        );
        $resolver->method('describeLastSource')->willReturn(new SourceProvenance(
            kind: SourceProvenance::KIND_ARCHIVE,
            name: 'IBL5-2007-08-finals.zip',
            declaredSeasonEndingYear: $declaredYear,
        ));

        return $resolver;
    }

    private function allImportedRepo(): JsbImportRepositoryInterface
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturn(true);
        $repo->method('hasDraftResultsForYear')->willReturnMap([[2007, true]]);
        $repo->method('hasRetiredPlayersForYear')->willReturnMap([[2008, true]]);
        $repo->method('hasHofInducteesForYear')->willReturnMap([[2007, true]]);
        $repo->method('hasStatLeaderAwardsForYear')->willReturnMap([[2008, true]]);

        return $repo;
    }

    private function allImportedExceptRetRepo(): JsbImportRepositoryInterface
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturn(true);
        $repo->method('hasDraftResultsForYear')->willReturnMap([[2007, true]]);
        $repo->method('hasRetiredPlayersForYear')->willReturn(false);
        $repo->method('hasHofInducteesForYear')->willReturnMap([[2007, true]]);
        $repo->method('hasStatLeaderAwardsForYear')->willReturn(true);

        return $repo;
    }

    /**
     * Resolver that serves every file from the archive except the .ret, which
     * comes from the live disk file.
     *
     * @param array<string, ?string> $files
     */
    private function retRejectingResolver(array $files): JsbSourceResolverInterface
    {
        $files += ['his' => self::hisEndingAt(self::PRIOR_YEAR)];
        $last = '';
        $resolver = self::createStub(JsbSourceResolverInterface::class);
        $resolver->method('getContents')->willReturnCallback(
            static function (string $extension) use (&$last, $files): ?string {
                $last = $extension;

                return $files[$extension] ?? null;
            },
        );
        $resolver->method('describeLastSource')->willReturnCallback(
            static function () use (&$last): SourceProvenance {
                if ($last === 'ret') {
                    return new SourceProvenance(kind: SourceProvenance::KIND_DISK, name: 'IBL5.ret');
                }

                return new SourceProvenance(
                    kind: SourceProvenance::KIND_ARCHIVE,
                    name: 'IBL5-2007-08-finals.zip',
                    declaredSeasonEndingYear: 2008,
                );
            },
        );

        return $resolver;
    }

    /**
     * Archive contents shaped like a real 2007-08 archive saved after the draft:
     * the newest draft is 2007 and the newest Hall of Fame induction is 2007.
     *
     * @return array<string, ?string>
     */
    private function realFiles(): array
    {
        $dra = "***** 2006 rookie draft *****\nRound 1 Pick 1\nLakers: SF John Doe\n"
            . "***** 2007 rookie draft *****\nRound 1 Pick 1\nCeltics: PG Jim Roe\n";
        $hof = str_pad("SF Grant Hill 614 2005 \r\n C Arvydas Sabonis 327 2007 \r\n", 8000);

        return ['dra' => $dra, 'ret' => self::RET_DATA, 'hof' => $hof, 'awa' => 'awa-data', 'car' => 'car-data'];
    }

    /**
     * Archive resolver that serves each extension's contents; null means the
     * file is missing from the archive.
     *
     * @param array<string, ?string> $files
     */
    private function fileResolver(array $files): JsbSourceResolverInterface
    {
        $files += ['his' => self::hisEndingAt(self::PRIOR_YEAR)];
        $resolver = self::createStub(JsbSourceResolverInterface::class);
        $resolver->method('getContents')->willReturnCallback(
            static fn (string $extension): ?string => $files[$extension] ?? null,
        );
        $resolver->method('describeLastSource')->willReturn(new SourceProvenance(
            kind: SourceProvenance::KIND_ARCHIVE,
            name: 'IBL5-2007-08-finals.zip',
            declaredSeasonEndingYear: 2008,
        ));

        return $resolver;
    }

    private function diskResolver(): JsbSourceResolverInterface
    {
        $resolver = self::createStub(JsbSourceResolverInterface::class);
        $his = self::hisEndingAt(self::PRIOR_YEAR);
        $resolver->method('getContents')->willReturnCallback(
            static fn (string $extension): string => $extension === 'his' ? $his : 'data',
        );
        $resolver->method('describeLastSource')->willReturn(new SourceProvenance(
            kind: SourceProvenance::KIND_DISK,
            name: 'IBL5.ret',
        ));

        return $resolver;
    }

    /**
     * One .his team line per ending year. JSB stores the beginning year.
     */
    private static function hisEndingAt(int ...$endingYears): string
    {
        return implode("\r\n", array_map(
            static fn (int $year): string => sprintf(self::HIS_LINE, $year - 1),
            $endingYears,
        ));
    }
}
