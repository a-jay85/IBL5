<?php

declare(strict_types=1);

namespace Tests\OffseasonChecklist;

use OffseasonChecklist\ChampionAwardService;
use OffseasonChecklist\OffseasonRepository;
use PHPUnit\Framework\TestCase;

class ChampionAwardServiceTest extends TestCase
{
    public function testRefusesWhenFinalsNotComplete(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->expects($this->once())->method('findFinalsWinner')->with(2008)->willReturn(null);
        $repository->expects($this->never())->method('countHistRows');
        $repository->expects($this->never())->method('insertChampionAwards');

        $result = (new ChampionAwardService($repository))->run(2008);

        self::assertFalse($result['success']);
        self::assertSame('The 2008 Finals (round 4) are not complete.', $result['message']);
    }

    public function testRefusesWhenIblHistHoldsOnlyMidSeasonRows(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('findFinalsWinner')->willReturn(19);
        $repository->method('countHistRows')->willReturn(14);
        $repository->expects($this->once())->method('hasCompletedIblHistRefresh')->with(2008)->willReturn(false);
        $repository->expects($this->never())->method('insertChampionAwards');

        $result = (new ChampionAwardService($repository))->run(2008);

        self::assertFalse($result['success']);
        self::assertSame(
            'The 2008 end-of-season ibl_hist refresh has not run. Run the sim updater first.',
            $result['message']
        );
    }

    public function testRefusesWhenIblHistHasNoChampionRows(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('findFinalsWinner')->willReturn(19);
        $repository->method('hasCompletedIblHistRefresh')->willReturn(true);
        $repository->expects($this->once())->method('countHistRows')->with(2008, 19)->willReturn(0);
        $repository->expects($this->never())->method('insertChampionAwards');

        $result = (new ChampionAwardService($repository))->run(2008);

        self::assertFalse($result['success']);
        self::assertSame(
            "ibl_hist has no 2008 rows for team 19. Run the updater's ibl_hist refresh first.",
            $result['message']
        );
    }

    public function testReportsSkippedLongNames(): void
    {
        $longName = 'Bartholomew Maximilian Featherstonehaugh';
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('findFinalsWinner')->willReturn(19);
        $repository->method('hasCompletedIblHistRefresh')->willReturn(true);
        $repository->method('countHistRows')->willReturn(14);
        $repository->expects($this->once())
            ->method('insertChampionAwards')
            ->with(2008, 19, 'IBL Champion')
            ->willReturn(['inserted' => 13, 'skipped' => [$longName]]);

        $result = (new ChampionAwardService($repository))->run(2008);

        self::assertTrue($result['success']);
        self::assertSame(
            "Added 13 IBL Champion rows for 2008. Skipped names longer than 32 characters: {$longName}.",
            $result['message']
        );
    }
}
