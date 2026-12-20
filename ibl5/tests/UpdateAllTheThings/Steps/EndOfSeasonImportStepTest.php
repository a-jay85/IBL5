<?php

declare(strict_types=1);

namespace Tests\UpdateAllTheThings\Steps;

use JsbParser\Contracts\JsbImportRepositoryInterface;
use JsbParser\JsbImportResult;
use JsbParser\JsbImportService;
use PHPUnit\Framework\TestCase;
use Security\CsrfGuard;
use Updater\Contracts\JsbSourceResolverInterface;
use Updater\Contracts\PipelineStepInterface;
use Updater\SourceProvenance;
use Updater\Steps\EndOfSeasonImportStep;

class EndOfSeasonImportStepTest extends TestCase
{
    private const HIS_LINE = 'Celtics (24-58) (%d)';
    /** @var JsbImportRepositoryInterface&\PHPUnit\Framework\MockObject\Stub */
    private JsbImportRepositoryInterface $stubRepo;
    /** @var JsbImportService&\PHPUnit\Framework\MockObject\Stub */
    private JsbImportService $stubService;
    /** @var JsbSourceResolverInterface&\PHPUnit\Framework\MockObject\Stub */
    private JsbSourceResolverInterface $stubResolver;

    protected function setUp(): void
    {
        $_SESSION = [];
        $this->stubRepo = self::createStub(JsbImportRepositoryInterface::class);
        $this->stubService = self::createStub(JsbImportService::class);
        $this->stubResolver = self::createStub(JsbSourceResolverInterface::class);
    }

    protected function tearDown(): void
    {
        $_SESSION = [];
    }

    private function createStep(): EndOfSeasonImportStep
    {
        return new EndOfSeasonImportStep(
            $this->stubRepo,
            $this->stubService,
            2026,
            $this->stubResolver,
        );
    }

    public function testImplementsPipelineStepInterface(): void
    {
        self::assertContains(
            PipelineStepInterface::class,
            (array) class_implements(EndOfSeasonImportStep::class)
        );
    }

    public function testGetLabelReturnsExpectedLabel(): void
    {
        $this->assertSame('End-of-season imports', $this->createStep()->getLabel());
    }

    public function testSkipsWhenNoChampionDetermined(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(false);

        $result = $this->createStep()->execute();

        $this->assertTrue($result->success);
        $this->assertStringContainsString('No champion', $result->detail);
    }

    public function testEndOfSeasonImportSkipsEvenWhenPriorYearHasChampion(): void
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturnMap([[2008, true], [2009, false]]);

        $step = new EndOfSeasonImportStep($repo, $this->stubService, 2009, $this->stubResolver);

        $result = $step->execute();

        $this->assertTrue($result->success);
        $this->assertStringContainsString('No champion determined yet', $result->detail);
    }

    public function testEndOfSeasonImportNeverCallsImportServiceWhenSkipped(): void
    {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('hasChampionForSeason')->willReturnMap([[2008, true], [2009, false]]);

        $this->stubResolver->method('getContents')->willReturn('x');

        $service = self::createMock(JsbImportService::class);
        $service->expects(self::never())->method('processRetData');
        $service->expects(self::never())->method('processAwaData');

        $step = new EndOfSeasonImportStep($repo, $service, 2009, $this->stubResolver);

        $step->execute();
    }

    public function testRunsImportsWhenChampionExists(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(true);

        $jsbResult = new JsbImportResult();
        $jsbResult->addInserted();

        $this->stubResolver->method('getContents')->willReturnMap([
            ['dra', 'dra-data'],
            ['ret', 'ret-data'],
            ['hof', 'hof-data'],
            ['awa', 'awa-data'],
            ['car', 'car-data'],
            ['his', self::hisEndingAt(2026)],
        ]);
        $this->stubResolver->method('describeLastSource')->willReturn($this->archiveSource());

        $this->stubService->method('processDraData')->willReturn($jsbResult);
        $this->stubService->method('processRetData')->willReturn($jsbResult);
        $this->stubService->method('processHofData')->willReturn($jsbResult);
        $this->stubService->method('processAwaData')->willReturn($jsbResult);

        $result = $this->createStep()->execute();

        $this->assertTrue($result->success);
        $this->assertNotSame([], $result->messages);
    }

    public function testEndOfSeasonWaitsOnPreCloseSave(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(true);
        $this->serveRetAndHis(self::hisEndingAt(2025));

        $service = self::createMock(JsbImportService::class);
        $service->expects(self::never())->method('processRetData');

        $result = (new EndOfSeasonImportStep($this->stubRepo, $service, 2026, $this->stubResolver))->execute();

        $waiting = array_filter(
            $result->messages,
            static fn (string $m): bool => str_starts_with($m, 'RET: waiting for a save made after the 2026 season closed'),
        );
        $this->assertCount(1, $waiting);
    }

    public function testEndOfSeasonImportsRetFromClosedSaveUnderSeasonYear(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(true);
        $this->serveRetAndHis(self::hisEndingAt(2026));

        $service = self::createMock(JsbImportService::class);
        $service->expects(self::once())->method('processRetData')
            ->with('ret-data', 2026)
            ->willReturn(new JsbImportResult());

        (new EndOfSeasonImportStep($this->stubRepo, $service, 2026, $this->stubResolver))->execute();
    }

    public function testSkipsIndividualImportWhenResolverReturnsNull(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(true);

        $this->stubResolver->method('getContents')->willReturn(null);

        $result = $this->createStep()->execute();

        $this->assertTrue($result->success);
        $this->assertSame(0, $result->messageErrorCount);
        $this->assertSame([], $result->messages);
    }

    public function testErrorsFromIndividualImportAreCollected(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(true);

        $errorResult = new JsbImportResult();
        $errorResult->addError('Parse failed');
        $errorResult->addError('Another error');

        $this->stubResolver->method('getContents')->willReturnMap([
            ['dra', 'dra-data'],
            ['ret', null],
            ['hof', null],
            ['awa', null],
            ['car', null],
        ]);
        $this->stubService->method('processDraData')->willReturn($errorResult);

        $result = $this->createStep()->execute();

        $this->assertTrue($result->success);
        $this->assertSame(2, $result->messageErrorCount);
        $this->assertSame(
            ['DRA: 2 errors', 'ERROR: Parse failed', 'ERROR: Another error'],
            $result->messages,
        );
    }

    public function testAwaSkippedWhenCarDataNull(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(true);


        $this->stubResolver->method('getContents')->willReturnMap([
            ['dra', null],
            ['ret', null],
            ['hof', null],
            ['awa', 'awa-data'],
            ['car', null],
        ]);

        $result = $this->createStep()->execute();

        $this->assertTrue($result->success);
        $this->assertSame([], $result->messages);
    }

    public function testRendersFinalsMvpFormWhenChampionExistsAndNoMvp(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(true);
        $this->stubResolver->method('getContents')->willReturn(null);

        $step = new EndOfSeasonImportStep(
            $this->stubRepo,
            $this->stubService,
            2026,
            $this->stubResolver,
            false,
        );

        $result = $step->execute();

        $this->assertTrue($result->success);
        $this->assertStringContainsString('set_finals_mvp', $result->inlineHtml);
        $this->assertStringContainsString('Finals MVP name', $result->inlineHtml);
        $this->assertStringContainsString('ibl-btn--primary', $result->inlineHtml);
    }

    public function testFormTokenPassesTheLeagueControlPanelCheck(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(true);
        $this->stubResolver->method('getContents')->willReturn(null);

        $step = new EndOfSeasonImportStep(
            $this->stubRepo,
            $this->stubService,
            2026,
            $this->stubResolver,
            false,
        );

        $result = $step->execute();

        $this->assertSame(
            1,
            preg_match('/<form[^>]*>(?:(?!<\/form>).)*name="_csrf_token" value="([0-9a-f]{64})"/s', $result->inlineHtml, $matches),
        );
        $this->assertTrue(CsrfGuard::validateToken($matches[1], 'lcp_update_all'));
    }

    public function testShowsFinalsMvpCheckmarkWhenAlreadyRecorded(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(true);
        $this->stubResolver->method('getContents')->willReturn(null);

        $step = new EndOfSeasonImportStep(
            $this->stubRepo,
            $this->stubService,
            2026,
            $this->stubResolver,
            true,
        );

        $result = $step->execute();

        $this->assertTrue($result->success);
        $this->assertStringContainsString('Finals MVP already recorded', $result->inlineHtml);
    }

    public function testNoFinalsMvpPromptWhenNoChampion(): void
    {
        $this->stubRepo->method('hasChampionForSeason')->willReturn(false);

        $step = new EndOfSeasonImportStep(
            $this->stubRepo,
            $this->stubService,
            2026,
            $this->stubResolver,
            false,
        );

        $result = $step->execute();

        $this->assertStringContainsString('No champion', $result->detail);
        $this->assertSame('', $result->inlineHtml);
    }

    private function serveRetAndHis(string $his): void
    {
        $this->stubResolver->method('getContents')->willReturnMap([
            ['dra', null],
            ['ret', 'ret-data'],
            ['hof', null],
            ['awa', null],
            ['car', null],
            ['his', $his],
        ]);
        $this->stubResolver->method('describeLastSource')->willReturn($this->archiveSource());
    }

    private function archiveSource(): SourceProvenance
    {
        return new SourceProvenance(kind: SourceProvenance::KIND_ARCHIVE, name: 'x.zip', selectionWarnings: []);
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
