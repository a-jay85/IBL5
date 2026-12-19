<?php

declare(strict_types=1);

namespace Tests\UpdateAllTheThings\Steps;

use JsbParser\Contracts\JsbImportRepositoryInterface;
use PHPUnit\Framework\TestCase;
use PlrParser\Contracts\PlrParserServiceInterface;
use PlrParser\PlrImportMode;
use PlrParser\PlrParseResult;
use Updater\Contracts\JsbSourceResolverInterface;
use Updater\Steps\SnapshotPlrStep;

class SnapshotPlrStepTest extends TestCase
{
    /** @var JsbImportRepositoryInterface&\PHPUnit\Framework\MockObject\Stub */
    private JsbImportRepositoryInterface $stubJsbRepo;
    /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\Stub */
    private PlrParserServiceInterface $stubPlrService;
    /** @var JsbSourceResolverInterface&\PHPUnit\Framework\MockObject\Stub */
    private JsbSourceResolverInterface $stubResolver;

    protected function setUp(): void
    {
        $this->stubJsbRepo = self::createStub(JsbImportRepositoryInterface::class);
        $this->stubPlrService = self::createStub(PlrParserServiceInterface::class);
        $this->stubResolver = self::createStub(JsbSourceResolverInterface::class);
    }

    private function createStep(): SnapshotPlrStep
    {
        return new SnapshotPlrStep(
            $this->stubPlrService,
            $this->stubJsbRepo,
            2026,
            $this->stubResolver,
            'Regular Season',
        );
    }

    public function testGetLabelReturnsExpectedLabel(): void
    {
        $this->assertSame('Player snapshot', $this->createStep()->getLabel());
    }

    public function testSkipsWhenResolverReturnsNull(): void
    {
        $this->stubResolver->method('getContents')->willReturn(null);

        $result = $this->createStep()->execute();

        $this->assertTrue($result->success);
        $this->assertStringContainsString('not found', $result->detail);
    }

    public function testUsesEndOfSeasonPhaseWhenChampionExists(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(true);

        $plrResult = new PlrParseResult();
        $plrResult->playersUpserted = 10;

        /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\MockObject */
        $mockPlrService = $this->createMock(PlrParserServiceInterface::class);
        $mockPlrService->expects($this->once())
            ->method('processPlrDataForYear')
            ->with(
                'plr-bytes',
                2026,
                PlrImportMode::Snapshot,
                'end-of-season',
                'current-season',
            )
            ->willReturn($plrResult);

        $step = new SnapshotPlrStep($mockPlrService, $this->stubJsbRepo, 2026, $this->stubResolver, 'Regular Season');
        $result = $step->execute();

        $this->assertTrue($result->success);
        $this->assertStringContainsString('end-of-season', $result->detail);
    }

    public function testUsesMidSeasonPhaseWhenNoChampion(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(false);

        $plrResult = new PlrParseResult();
        $plrResult->playersUpserted = 5;

        /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\MockObject */
        $mockPlrService = $this->createMock(PlrParserServiceInterface::class);
        $mockPlrService->expects($this->once())
            ->method('processPlrDataForYear')
            ->with(
                'plr-bytes',
                2026,
                PlrImportMode::Snapshot,
                'mid-season',
                'current-season',
            )
            ->willReturn($plrResult);

        $step = new SnapshotPlrStep($mockPlrService, $this->stubJsbRepo, 2026, $this->stubResolver, 'Regular Season');
        $result = $step->execute();

        $this->assertTrue($result->success);
        $this->assertStringContainsString('mid-season', $result->detail);
    }

    public function testAlsoWritesPlayoffsSnapshotDuringPlayoffs(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(false);

        /** @var list<?string> $phases */
        $phases = [];
        /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\MockObject */
        $mockPlrService = $this->createMock(PlrParserServiceInterface::class);
        $mockPlrService->expects($this->exactly(2))
            ->method('processPlrDataForYear')
            ->willReturnCallback(static function (string $data, int $year, PlrImportMode $mode, ?string $phase) use (&$phases): PlrParseResult {
                $phases[] = $phase;
                return new PlrParseResult();
            });

        $step = new SnapshotPlrStep($mockPlrService, $this->stubJsbRepo, 2026, $this->stubResolver, 'Playoffs');
        $result = $step->execute();

        $this->assertTrue($result->success);
        $this->assertSame(['mid-season', 'playoffs'], $phases);
        $this->assertStringContainsString('mid-season: ', $result->detail);
        $this->assertStringContainsString('; playoffs: ', $result->detail);
    }

    public function testWritesOnlyPreseasonSnapshotDuringPreseason(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(false);

        /** @var list<?string> $phases */
        $phases = [];
        /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\MockObject */
        $mockPlrService = $this->createMock(PlrParserServiceInterface::class);
        $mockPlrService->expects($this->once())
            ->method('processPlrDataForYear')
            ->willReturnCallback(static function (string $data, int $year, PlrImportMode $mode, ?string $phase) use (&$phases): PlrParseResult {
                $phases[] = $phase;
                return new PlrParseResult();
            });

        $step = new SnapshotPlrStep($mockPlrService, $this->stubJsbRepo, 2026, $this->stubResolver, 'Preseason');
        $result = $step->execute();

        $this->assertTrue($result->success);
        $this->assertSame(['preseason'], $phases);
        $this->assertStringContainsString('preseason: ', $result->detail);
        $this->assertStringNotContainsString('mid-season', $result->detail);
    }

    public function testDoesNotWritePreseasonSnapshotOutsidePreseason(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(false);

        /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\MockObject */
        $mockPlrService = $this->createMock(PlrParserServiceInterface::class);
        $mockPlrService->expects($this->once())
            ->method('processPlrDataForYear')
            ->with(
                'plr-bytes',
                2026,
                PlrImportMode::Snapshot,
                'mid-season',
                'current-season',
            )
            ->willReturn(new PlrParseResult());

        $step = new SnapshotPlrStep($mockPlrService, $this->stubJsbRepo, 2026, $this->stubResolver, 'Regular Season');
        $result = $step->execute();

        $this->assertTrue($result->success);
    }

    public function testSkipsSnapshotDuringHeat(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(true);

        /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\MockObject */
        $mockPlrService = $this->createMock(PlrParserServiceInterface::class);
        $mockPlrService->expects($this->never())
            ->method('processPlrDataForYear');

        $step = new SnapshotPlrStep($mockPlrService, $this->stubJsbRepo, 2026, $this->stubResolver, 'HEAT');
        $result = $step->execute();

        $this->assertTrue($result->success);
        $this->assertStringContainsString('HEAT games are not season stats', $result->detail);
    }

    public function testPreseasonIgnoresChampionFlag(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(true);

        /** @var list<?string> $phases */
        $phases = [];
        /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\MockObject */
        $mockPlrService = $this->createMock(PlrParserServiceInterface::class);
        $mockPlrService->expects($this->once())
            ->method('processPlrDataForYear')
            ->willReturnCallback(static function (string $data, int $year, PlrImportMode $mode, ?string $phase) use (&$phases): PlrParseResult {
                $phases[] = $phase;
                return new PlrParseResult();
            });

        $step = new SnapshotPlrStep($mockPlrService, $this->stubJsbRepo, 2026, $this->stubResolver, 'Preseason');
        $result = $step->execute();

        $this->assertTrue($result->success);
        $this->assertSame(['preseason'], $phases);
    }

    public function testGuardRefusalFailsStep(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(false);

        $refused = new PlrParseResult();
        $refused->addError('stale archive');
        $this->stubPlrService->method('processPlrDataForYear')->willReturn($refused);

        $result = $this->createStep()->execute();

        $this->assertFalse($result->success);
        $this->assertSame('stale archive', $result->errorMessage);
    }

    public function testGuardRefusalStopsBeforeLaterPhases(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(false);

        $refused = new PlrParseResult();
        $refused->addError('stale archive');

        /** @var PlrParserServiceInterface&\PHPUnit\Framework\MockObject\MockObject */
        $mockPlrService = $this->createMock(PlrParserServiceInterface::class);
        $mockPlrService->expects($this->once())
            ->method('processPlrDataForYear')
            ->willReturn($refused);

        $step = new SnapshotPlrStep($mockPlrService, $this->stubJsbRepo, 2026, $this->stubResolver, 'Playoffs');
        $result = $step->execute();

        $this->assertFalse($result->success);
    }

    public function testReturnsSuccessWithResultSummary(): void
    {
        $this->stubResolver->method('getContents')->willReturn('plr-bytes');
        $this->stubJsbRepo->method('hasChampionForSeason')->willReturn(false);

        $plrResult = new PlrParseResult();
        $plrResult->playersUpserted = 42;
        $this->stubPlrService->method('processPlrDataForYear')->willReturn($plrResult);

        $result = $this->createStep()->execute();

        $this->assertTrue($result->success);
        $this->assertStringContainsString('42 players upserted', $result->detail);
    }
}
