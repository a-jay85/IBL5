<?php

declare(strict_types=1);

namespace Tests\OffseasonChecklist;

use Draft\Contracts\DraftRepositoryInterface;
use OffseasonChecklist\ChampionAwardService;
use OffseasonChecklist\DraftPickRolloverService;
use OffseasonChecklist\OffseasonChecklistService;
use OffseasonChecklist\OffseasonRepository;
use OffseasonChecklist\OffseasonStepRegistry;
use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;

class OffseasonChecklistServiceTest extends TestCase
{
    public function testRunActionRejectsUnknownAction(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->expects($this->never())->method('recordStepRun');

        $result = $this->buildService($repository)->runAction('nope', 2026, 'Draft', 'admin');

        self::assertFalse($result['success']);
        self::assertSame('Unknown offseason action.', $result['message']);
    }

    public function testRunActionRecordsLogOnlyOnSuccess(): void
    {
        $refusing = $this->createMock(OffseasonRepository::class);
        $refusing->method('findFinalsWinner')->willReturn(null);
        $refusing->expects($this->never())->method('recordStepRun');

        $refused = $this->buildService($refusing)->runAction('champion_award', 2026, 'Playoffs', 'admin');
        self::assertFalse($refused['success']);

        $succeeding = $this->createMock(OffseasonRepository::class);
        $succeeding->method('findFinalsWinner')->willReturn(7);
        $succeeding->method('hasCompletedIblHistRefresh')->willReturn(true);
        $succeeding->method('countHistRows')->willReturn(3);
        $succeeding->method('insertChampionAwards')->willReturn(['inserted' => 3, 'skipped' => []]);
        $succeeding->expects($this->once())
            ->method('recordStepRun')
            ->with('champion_award', 2026, 'admin', 'Added 3 IBL Champion rows for 2026.');

        $done = $this->buildService($succeeding)->runAction('champion_award', 2026, 'Playoffs', 'admin');
        self::assertTrue($done['success']);
    }

    public function testRunActionRoutesDraftPickRolloverToRolloverService(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->expects($this->never())->method('recordStepRun');

        $result = $this->buildService($repository)->runAction('draft_pick_rollover', 2026, 'Playoffs', 'admin');

        self::assertFalse($result['success']);
        self::assertSame('Pick rollover runs only in the Draft or Free Agency phase.', $result['message']);
    }

    public function testRunActionLogsEveryCallToAdminChannel(): void
    {
        $repository = self::createStub(OffseasonRepository::class);
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->once())
            ->method('info')
            ->with('admin_action', [
                'action' => 'nope',
                'success' => false,
                'message' => 'Unknown offseason action.',
            ]);

        (new OffseasonChecklistService(
            $repository,
            new DraftPickRolloverService($repository, self::createStub(DraftRepositoryInterface::class)),
            new ChampionAwardService($repository),
            $logger
        ))->runAction('nope', 2026, 'Draft', null);
    }

    public function testRowsCarryStatusAndLastRunPerStep(): void
    {
        $lastRun = ['ran_at' => '2026-12-01 10:00:00', 'season_year' => 2026, 'actor' => 'admin', 'summary' => 'done'];

        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('lastStepRuns')->willReturn(['champion_award' => $lastRun]);
        $repository->expects($this->once())->method('hasFinalsResult')->with(2026)->willReturn(true);
        $repository->expects($this->exactly(2))->method('hasCompletedIblHistRefresh')->with(2026)->willReturn(true);
        $repository->expects($this->once())->method('hasDivisionChampions')->with(2026)->willReturn(false);
        $repository->expects($this->once())->method('hasRetirements')->with(2026)->willReturn(true);
        $repository->expects($this->once())->method('hasSeasonAwards')->with(2026)->willReturn(false);
        $repository->expects($this->once())->method('hasFinalsMvp')->with(2026)->willReturn(false);
        $repository->expects($this->once())->method('hasDraftClass')->with(2026)->willReturn(true);
        $repository->expects($this->once())->method('isFreeAgencyPhase')->with(2026)->willReturn(false);
        $repository->expects($this->once())->method('hasChampionAwards')->with(2026)->willReturn(false);
        $repository->expects($this->once())->method('isPickRolloverDone')->with(2026)->willReturn(false);
        $repository->expects($this->once())->method('hasDemands')->with(2026)->willReturn(true);

        $rows = $this->buildService($repository)->rows(2026);

        self::assertCount(count(OffseasonStepRegistry::steps()), $rows);

        $byKey = [];
        foreach ($rows as $row) {
            $byKey[$row['step']->key] = $row;
        }

        self::assertTrue($byKey['end_of_season_save']['status']);
        self::assertFalse($byKey['division_champions']['status']);
        self::assertTrue($byKey['end_of_season_import']['status']);
        self::assertFalse($byKey['season_awards']['status']);
        self::assertFalse($byKey['finals_mvp']['status']);
        self::assertTrue($byKey['draft_class_upload']['status']);
        self::assertFalse($byKey['season_phase']['status']);
        self::assertNull($byKey['update_tradition']['status']);
        self::assertNull($byKey['jsb_export']['status']);
        self::assertTrue($byKey['playoff_series_results']['status']);
        self::assertTrue($byKey['ibl_hist_refresh']['status']);
        self::assertFalse($byKey['champion_award']['status']);
        self::assertFalse($byKey['draft_pick_rollover']['status']);
        self::assertTrue($byKey['fa_demands']['status']);
        self::assertSame($lastRun, $byKey['champion_award']['lastRun']);
        self::assertNull($byKey['draft_pick_rollover']['lastRun']);
    }

    private function buildService(OffseasonRepository $repository): OffseasonChecklistService
    {
        return new OffseasonChecklistService(
            $repository,
            new DraftPickRolloverService($repository, self::createStub(DraftRepositoryInterface::class)),
            new ChampionAwardService($repository),
            self::createStub(LoggerInterface::class)
        );
    }
}
