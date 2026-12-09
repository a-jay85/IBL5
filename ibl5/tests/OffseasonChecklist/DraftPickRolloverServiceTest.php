<?php

declare(strict_types=1);

namespace Tests\OffseasonChecklist;

use Draft\Contracts\DraftRepositoryInterface;
use OffseasonChecklist\DraftPickRolloverService;
use OffseasonChecklist\OffseasonRepository;
use PHPUnit\Framework\TestCase;

class DraftPickRolloverServiceTest extends TestCase
{
    public function testRefusesOutsideDraftAndFreeAgencyPhases(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->expects($this->never())->method('rolloverDraftPicks');

        $result = $this->buildService($repository)->run(2026, 'Regular Season');

        self::assertFalse($result['success']);
        self::assertSame('Pick rollover runs only in the Draft or Free Agency phase.', $result['message']);
    }

    public function testRefusesWhenNoDraftRowsForYear(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->expects($this->once())->method('countDraftSlots')->with(2026)->willReturn(0);
        $repository->expects($this->never())->method('rolloverDraftPicks');

        $result = $this->buildService($repository)->run(2026, 'Draft');

        self::assertFalse($result['success']);
        self::assertSame('No 2026 draft rows exist, so the draft has not run.', $result['message']);
    }

    public function testRefusesWhenDraftHasOpenSlot(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('countDraftSlots')->willReturn(64);
        $repository->expects($this->never())->method('rolloverDraftPicks');

        $draftRepository = self::createStub(DraftRepositoryInterface::class);
        $draftRepository->method('getCurrentDraftPick')->willReturn([
            'team' => 'Metros',
            'teamid' => 1,
            'round' => 2,
            'pick' => 7,
        ]);

        $result = $this->buildService($repository, $draftRepository)->run(2026, 'Free Agency');

        self::assertFalse($result['success']);
        self::assertSame('The 2026 draft is not complete: round 2 pick 7 is still open.', $result['message']);
    }

    public function testRunsRolloverForSixYearsOutWhenDraftComplete(): void
    {
        $teams = [['teamid' => 1, 'name' => 'Metros']];
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('countDraftSlots')->willReturn(64);
        $repository->method('realTeams')->willReturn($teams);
        $repository->expects($this->once())
            ->method('rolloverDraftPicks')
            ->with(2026, $teams)
            ->willReturn(['moved' => 56, 'inserted' => 56]);

        $result = $this->buildService($repository)->run(2026, 'Draft');

        self::assertTrue($result['success']);
        self::assertSame('Moved 56 2026 picks to history and added 56 2032 picks.', $result['message']);
    }

    private function buildService(
        OffseasonRepository $repository,
        ?DraftRepositoryInterface $draftRepository = null,
    ): DraftPickRolloverService {
        if ($draftRepository === null) {
            $draftRepository = self::createStub(DraftRepositoryInterface::class);
            $draftRepository->method('getCurrentDraftPick')->willReturn(null);
        }

        return new DraftPickRolloverService($repository, $draftRepository);
    }
}
