<?php

declare(strict_types=1);

namespace Tests\Unit\BulkImport;

use Boxscore\BoxscoreProcessor;
use BulkImport\FileTypeHandler;
use BulkImport\ImportEntry;
use BulkImport\JsbFileType;
use JsbParser\Contracts\JsbImportServiceInterface;
use JsbParser\JsbImportResult;
use LeagueConfig\LeagueConfigService;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use PlrParser\Contracts\PlrParserRepositoryInterface;
use PlrParser\Contracts\PlrParserServiceInterface;
use PlrParser\PlrImportMode;
use PlrParser\PlrOrdinalMap;
use PlrParser\PlrParseResult;
use PlrParser\PlrParserService;
use PlrParser\SnapshotPriorSeasonCopyGuard;
use Season\Season;
use Tests\PlrParser\SyntheticPlrCorpus;

/**
 * @covers \BulkImport\FileTypeHandler
 * @covers \BulkImport\KnownStaleSnapshotArchives
 */
class FileTypeHandlerTest extends TestCase
{
    private const HIS_LINE = 'Celtics (24-58) (%d)';
    /** @var JsbImportServiceInterface&\PHPUnit\Framework\MockObject\Stub */
    private JsbImportServiceInterface $stubJsb;

    /** @var BoxscoreProcessor&\PHPUnit\Framework\MockObject\Stub */
    private BoxscoreProcessor $stubBoxscore;

    /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\Stub */
    private PlrParserServiceInterface $stubPlr;

    /** @var LeagueConfigService&\PHPUnit\Framework\MockObject\Stub */
    private LeagueConfigService $stubLge;

    private FileTypeHandler $handler;

    protected function setUp(): void
    {
        $this->stubJsb = self::createStub(JsbImportServiceInterface::class);
        $this->stubBoxscore = self::createStub(BoxscoreProcessor::class);
        $this->stubPlr = self::createStub(PlrParserServiceInterface::class);
        $this->stubLge = self::createStub(LeagueConfigService::class);

        $this->handler = new FileTypeHandler(
            $this->stubJsb,
            $this->stubBoxscore,
            $this->stubPlr,
            $this->stubLge,
        );
    }

    private function makeEntry(
        int $year = 2007,
        string $phase = 'Regular Season/Playoffs',
        string $sourceLabel = 'test-archive',
    ): ImportEntry {
        return new ImportEntry(
            path: '/tmp/test',
            label: 'test',
            year: $year,
            phase: $phase,
            archivePath: null,
            sourceLabel: $sourceLabel,
        );
    }

    private function makeResult(int $inserted = 5): JsbImportResult
    {
        $result = new JsbImportResult();
        $result->inserted = $inserted;
        return $result;
    }

    // --- Simple dispatch tests ---

    public function testTrnDispatchesToProcessTrnFile(): void
    {
        $expected = $this->makeResult(10);
        $this->stubJsb->method('processTrnFile')->willReturn($expected);

        $result = $this->handler->process(JsbFileType::Trn, '/tmp/IBL5.trn', $this->makeEntry());

        $this->assertSame(10, $result->inserted);
    }

    public function testCarDispatchesToProcessCarFile(): void
    {
        $expected = $this->makeResult(20);
        $this->stubJsb->method('processCarFile')->willReturn($expected);

        $result = $this->handler->process(JsbFileType::Car, '/tmp/IBL5.car', $this->makeEntry());

        $this->assertSame(20, $result->inserted);
    }

    public function testHisDispatchesToProcessHisFile(): void
    {
        $expected = $this->makeResult(15);
        $this->stubJsb->method('processHisFile')->willReturn($expected);

        $result = $this->handler->process(JsbFileType::His, '/tmp/IBL5.his', $this->makeEntry());

        $this->assertSame(15, $result->inserted);
    }

    public function testAswDispatchesToProcessAswFile(): void
    {
        $expected = $this->makeResult(8);
        $this->stubJsb->method('processAswFile')->willReturn($expected);

        $result = $this->handler->process(JsbFileType::Asw, '/tmp/IBL5.asw', $this->makeEntry());

        $this->assertSame(8, $result->inserted);
    }

    public function testRcbDispatchesToProcessRcbFileWithoutAlltime(): void
    {
        $expected = $this->makeResult(12);
        $mockJsb = $this->createMock(JsbImportServiceInterface::class);
        $mockJsb->expects($this->once())
            ->method('processRcbFile')
            ->with(
                self::anything(),
                self::anything(),
                self::anything(),
                false,
            )
            ->willReturn($expected);

        $handler = new FileTypeHandler(
            $mockJsb,
            $this->stubBoxscore,
            $this->stubPlr,
            $this->stubLge,
        );

        $result = $handler->process(JsbFileType::Rcb, '/tmp/IBL5.rcb', $this->makeEntry());

        $this->assertSame(12, $result->inserted);
    }

    public function testDraDispatchesToProcessDraFile(): void
    {
        $expected = $this->makeResult(30);
        $this->stubJsb->method('processDraFile')->willReturn($expected);

        $result = $this->handler->process(JsbFileType::Dra, '/tmp/IBL5.dra', $this->makeEntry());

        $this->assertSame(30, $result->inserted);
    }

    public function testRetDispatchesToProcessRetFile(): void
    {
        $expected = $this->makeResult(7);
        $this->stubJsb->method('processRetFile')->willReturn($expected);

        $result = $this->processRetBeside(self::hisEndingAt(2007), $this->handler, $this->makeEntry());

        $this->assertSame(7, $result->inserted);
    }

    public function testBulkRetSkippedWhenHisEndsBeforeFolderYear(): void
    {
        $service = self::createMock(JsbImportServiceInterface::class);
        $service->expects(self::never())->method('processRetFile');

        $result = $this->processRetBeside(self::hisEndingAt(2007), $this->handlerWith($service), $this->makeEntry(2008));

        $this->assertSame(1, $result->skipped);
        $this->assertSame(
            ['Skipped IBL5.ret: IBL5.his ends at season 2007, so the file does not list the 2008 retirees'],
            $result->messages,
        );
    }

    public function testBulkRetImportedWhenHisEndsAtFolderYear(): void
    {
        $service = self::createMock(JsbImportServiceInterface::class);
        $service->expects(self::once())->method('processRetFile')
            ->with(self::anything(), 2008)
            ->willReturn($this->makeResult(7));

        $result = $this->processRetBeside(self::hisEndingAt(2008), $this->handlerWith($service), $this->makeEntry(2008));

        $this->assertSame(7, $result->inserted);
    }

    public function testBulkRetSkippedWhenHisIsMissing(): void
    {
        $service = self::createMock(JsbImportServiceInterface::class);
        $service->expects(self::never())->method('processRetFile');

        $result = $this->processRetBeside(null, $this->handlerWith($service), $this->makeEntry(2008));

        $this->assertSame(1, $result->skipped);
        $this->assertSame(
            ['Skipped IBL5.ret: IBL5.his ends at season none, so the file does not list the 2008 retirees'],
            $result->messages,
        );
    }

    private function handlerWith(JsbImportServiceInterface $service): FileTypeHandler
    {
        return new FileTypeHandler(
            $service,
            self::createStub(BoxscoreProcessor::class),
            self::createStub(PlrParserServiceInterface::class),
            self::createStub(LeagueConfigService::class),
        );
    }

    /**
     * Process an IBL5.ret in a fresh temp dir, with IBL5.his beside it unless null.
     */
    private function processRetBeside(?string $his, FileTypeHandler $handler, ImportEntry $entry): JsbImportResult
    {
        $dir = sys_get_temp_dir() . '/ibl5-ret-' . bin2hex(random_bytes(6));
        self::assertTrue(mkdir($dir));
        file_put_contents($dir . '/IBL5.ret', 'ret');
        if ($his !== null) {
            file_put_contents($dir . '/IBL5.his', $his);
        }

        try {
            return $handler->process(JsbFileType::Ret, $dir . '/IBL5.ret', $entry);
        } finally {
            @unlink($dir . '/IBL5.his');
            unlink($dir . '/IBL5.ret');
            rmdir($dir);
        }
    }

    public function testHofDispatchesToProcessHofFile(): void
    {
        $expected = $this->makeResult(3);
        $this->stubJsb->method('processHofFile')->willReturn($expected);

        $result = $this->handler->process(JsbFileType::Hof, '/tmp/IBL5.hof', $this->makeEntry());

        $this->assertSame(3, $result->inserted);
    }

    // --- .awa special case ---

    public function testAwaReturnsErrorWhenCompanionCarMissing(): void
    {
        // /tmp/nonexistent/IBL5.car won't exist
        $result = $this->handler->process(
            JsbFileType::Awa,
            '/tmp/nonexistent/IBL5.awa',
            $this->makeEntry(),
        );

        $this->assertSame(1, $result->errors);
        $this->assertStringContainsString('Companion IBL5.car not found', $result->messages[0]);
    }

    // --- .sco special case ---

    public function testScoCallsProcessScoFile(): void
    {
        $this->stubBoxscore->method('processScoFile')->willReturn([
            'success' => true,
            'gamesInserted' => 14,
            'gamesUpdated' => 0,
            'gamesSkipped' => 0,
            'linesProcessed' => 100,
            'messages' => [],
        ]);
        $this->stubBoxscore->method('processAllStarGames')->willReturn([
            'success' => true,
            'messages' => [],
        ]);

        $result = $this->handler->process(
            JsbFileType::Sco,
            '/tmp/IBL5.sco',
            $this->makeEntry(),
        );

        $this->assertSame(14, $result->inserted);
    }

    public function testScoProcessesAllStarGamesForSeasonEnd(): void
    {
        $this->stubBoxscore->method('processScoFile')->willReturn([
            'success' => true,
            'gamesInserted' => 0,
            'gamesUpdated' => 0,
            'gamesSkipped' => 0,
            'linesProcessed' => 0,
            'messages' => [],
        ]);
        $this->stubBoxscore->method('processAllStarGames')->willReturn([
            'success' => true,
            'messages' => ['Rising Stars: inserted (20 lines).'],
        ]);

        $result = $this->handler->process(
            JsbFileType::Sco,
            '/tmp/IBL5.sco',
            $this->makeEntry(phase: 'Regular Season/Playoffs'),
        );

        $this->assertCount(1, $result->messages);
        $this->assertStringContainsString('All-Star:', $result->messages[0]);
    }

    public function testScoSkipsAllStarGamesForHeatPhase(): void
    {
        $this->stubBoxscore->method('processScoFile')->willReturn([
            'success' => true,
            'gamesInserted' => 5,
            'gamesUpdated' => 0,
            'gamesSkipped' => 0,
            'linesProcessed' => 50,
            'messages' => [],
        ]);

        $result = $this->handler->process(
            JsbFileType::Sco,
            '/tmp/IBL5.sco',
            $this->makeEntry(phase: 'HEAT'),
        );

        $this->assertSame(5, $result->inserted);
        // No All-Star messages since HEAT phase
        $this->assertSame([], $result->messages);
    }

    // --- .lge special case ---

    public function testLgeBridgesSuccessResult(): void
    {
        $this->stubLge->method('processLgeFile')->willReturn([
            'success' => true,
            'season_ending_year' => 2007,
            'teams_stored' => 28,
            'messages' => [],
        ]);

        $result = $this->handler->process(JsbFileType::Lge, '/tmp/IBL5.lge', $this->makeEntry());

        $this->assertSame(28, $result->inserted);
    }

    public function testLgeBridgesFailureResult(): void
    {
        $this->stubLge->method('processLgeFile')->willReturn([
            'success' => false,
            'season_ending_year' => 0,
            'teams_stored' => 0,
            'messages' => [],
            'error' => 'Parse failed',
        ]);

        $result = $this->handler->process(JsbFileType::Lge, '/tmp/IBL5.lge', $this->makeEntry());

        $this->assertSame(1, $result->errors);
        $this->assertStringContainsString('Parse failed', $result->messages[0]);
    }

    // --- .plr special case ---

    public function testPlrDispatchesToPlrServiceInSnapshotMode(): void
    {
        $plrResult = new PlrParseResult();
        $plrResult->playersUpserted = 450;
        $this->stubPlr->method('processPlrFileForYear')->willReturn($plrResult);

        $result = $this->handler->process(JsbFileType::Plr, '/tmp/IBL5.plr', $this->makeEntry());

        $this->assertSame(450, $result->inserted);
    }

    public function testPlrPassesYearSnapshotModePhaseAndSourceLabelToService(): void
    {
        $plrResult = new PlrParseResult();
        $plrResult->playersUpserted = 12;
        $mockPlr = $this->createMock(PlrParserServiceInterface::class);
        $mockPlr->expects($this->once())
            ->method('processPlrFileForYear')
            ->with('/tmp/IBL5.plr', 1998, PlrImportMode::Snapshot, 'playoffs-rd1-gm1-3', '97-98_29_playoffs-rd1-gm1-3')
            ->willReturn($plrResult);
        $handler = new FileTypeHandler($this->stubJsb, $this->stubBoxscore, $mockPlr, $this->stubLge);

        $result = $handler->process(
            JsbFileType::Plr,
            '/tmp/IBL5.plr',
            $this->makeEntry(1998, 'playoffs-rd1-gm1-3', '97-98_29_playoffs-rd1-gm1-3'),
        );

        $this->assertSame(12, $result->inserted);
    }

    /**
     * @return array<string, array{int, string, string, string}>
     */
    public static function knownStaleArchiveProvider(): array
    {
        return [
            '1997-98' => [1998, 'playoffs-rd1-gm4-7', '97-98_30_playoffs-rd1-gm4-7', '1996-97 player lines'],
            '2007-08' => [2008, 'playoffs', '07-08_36_playoffs', '2006-07 player lines'],
        ];
    }

    #[DataProvider('knownStaleArchiveProvider')]
    public function testPlrSkipsKnownStaleArchiveWithoutCallingService(
        int $year,
        string $phase,
        string $sourceLabel,
        string $reason,
    ): void {
        $mockPlr = $this->createMock(PlrParserServiceInterface::class);
        $mockPlr->expects($this->never())->method('processPlrFileForYear');
        $handler = new FileTypeHandler($this->stubJsb, $this->stubBoxscore, $mockPlr, $this->stubLge);

        $result = $handler->process(
            JsbFileType::Plr,
            '/tmp/IBL5.plr',
            $this->makeEntry($year, $phase, $sourceLabel),
        );

        $this->assertSame(0, $result->inserted);
        $this->assertSame(0, $result->errors);
        $this->assertCount(1, $result->messages);
        $this->assertStringContainsString($sourceLabel, $result->messages[0]);
        $this->assertStringContainsString($reason, $result->messages[0]);
    }

    /**
     * @return array<string, array{int, string, string}>
     */
    public static function nearMissStaleLabelProvider(): array
    {
        return [
            'other game range' => [1998, 'playoffs-rd1-gm1-3', '97-98_29_playoffs-rd1-gm1-3'],
            'other round' => [1998, 'playoffs-rd2-gm1-3', '97-98_31_playoffs-rd2-gm1-3'],
            'other season' => [1999, 'playoffs-rd1-gm4-7', '98-99_30_playoffs-rd1-gm4-7'],
            'same season, archive before' => [2008, 'playoffs', '07-08_35_playoffs'],
            'same season, archive after' => [2008, 'playoffs', '07-08_37_playoffs'],
            'suffix' => [1998, 'playoffs-rd1-gm4-7', '97-98_30_playoffs-rd1-gm4-7.zip'],
            'upper case' => [1998, 'playoffs-rd1-gm4-7', '97-98_30_PLAYOFFS-RD1-GM4-7'],
        ];
    }

    #[DataProvider('nearMissStaleLabelProvider')]
    public function testPlrDoesNotSkipNearMissLabels(int $year, string $phase, string $sourceLabel): void
    {
        $plrResult = new PlrParseResult();
        $plrResult->playersUpserted = 450;
        $mockPlr = $this->createMock(PlrParserServiceInterface::class);
        $mockPlr->expects($this->once())->method('processPlrFileForYear')->willReturn($plrResult);
        $handler = new FileTypeHandler($this->stubJsb, $this->stubBoxscore, $mockPlr, $this->stubLge);

        $result = $handler->process(JsbFileType::Plr, '/tmp/IBL5.plr', $this->makeEntry($year, $phase, $sourceLabel));

        $this->assertSame(450, $result->inserted);
    }

    public function testPlrRefusalBecomesImportError(): void
    {
        $plrResult = new PlrParseResult();
        $plrResult->addError('stale');
        $plrResult->addMessage('ordinary');
        $this->stubPlr->method('processPlrFileForYear')->willReturn($plrResult);

        $result = $this->handler->process(JsbFileType::Plr, '/tmp/IBL5.plr', $this->makeEntry());

        $this->assertSame(1, $result->errors);
        $this->assertSame(0, $result->inserted);
        $this->assertContains('ordinary', $result->messages);
    }

    public function testUnlistedStaleCopyFailsThroughRealService(): void
    {
        $data = '';
        for ($pid = 201; $pid <= 206; $pid++) {
            $line = SyntheticPlrCorpus::line($pid, 5, 3, 2, 0, 0, 500, 5);
            $line = substr_replace($line, sprintf('%4d', 10), 148, 4);
            $line = substr_replace($line, sprintf('%4d', 300), 152, 4);
            $line = substr_replace($line, sprintf('%4d', 20), 188, 4);
            $data .= rtrim($line, "\r\n") . "\r\n";
        }

        $capturedRows = [];
        $captureRepo = self::createStub(PlrParserRepositoryInterface::class);
        $captureRepo->method('upsertSnapshot')->willReturnCallback(
            static function (array $row) use (&$capturedRows): int {
                $capturedRows[] = $row;

                return 1;
            },
        );
        $stubSeason = self::createStub(Season::class);
        $stubSeason->endingYear = 1998;
        (new PlrParserService($captureRepo, $stubSeason))
            ->processPlrDataForYear($data, 1998, PlrImportMode::Snapshot, 'playoffs-rd1-gm4-7', '97-98_29_playoffs-rd1-gm1-3');
        $this->assertCount(6, $capturedRows);

        $prior = [];
        foreach ($capturedRows as $row) {
            $line = [];
            foreach (SnapshotPriorSeasonCopyGuard::COMPARED_COLUMNS as $column) {
                $value = $row[$column] ?? 0;
                $line[$column] = is_numeric($value) ? (int) $value : 0;
            }
            $pid = $row['pid'];
            $this->assertIsInt($pid);
            $prior[$pid] = [$line];
        }

        $mockRepo = $this->createMock(PlrParserRepositoryInterface::class);
        $mockRepo->method('getPriorSeasonStatLines')->willReturn($prior);
        $mockRepo->expects($this->never())->method('upsertSnapshot');
        $handler = new FileTypeHandler(
            $this->stubJsb,
            $this->stubBoxscore,
            new PlrParserService($mockRepo, $stubSeason),
            $this->stubLge,
        );

        $file = tempnam(sys_get_temp_dir(), 'plr_stale_');
        $this->assertIsString($file);
        try {
            file_put_contents($file, $data);
            $result = $handler->process(
                JsbFileType::Plr,
                $file,
                $this->makeEntry(1998, 'playoffs-rd1-gm4-7', '97-98_29_playoffs-rd1-gm1-3'),
            );
        } finally {
            unlink($file);
        }

        $this->assertSame(1, $result->errors);
        $this->assertSame(0, $result->inserted);
    }

    // --- .plb special case ---

    public function testPlbUsesPlrOrdinalMapFromEntry(): void
    {
        $map = PlrOrdinalMap::empty();
        $entry = new ImportEntry(
            path: '/tmp',
            label: 'test',
            year: 2007,
            phase: 'Regular Season/Playoffs',
            archivePath: null,
            sourceLabel: 'test-archive',
            plrMap: $map,
            simNumber: 5,
        );

        $expected = $this->makeResult(100);
        $this->stubJsb->method('processPlbFile')->willReturn($expected);

        $result = $this->handler->process(JsbFileType::Plb, '/tmp/IBL5.plb', $entry);

        $this->assertSame(100, $result->inserted);
    }

    public function testPlbUsesEmptyMapWhenEntryHasNone(): void
    {
        $expected = $this->makeResult(50);
        $this->stubJsb->method('processPlbFile')->willReturn($expected);

        $result = $this->handler->process(JsbFileType::Plb, '/tmp/IBL5.plb', $this->makeEntry());

        $this->assertSame(50, $result->inserted);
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
