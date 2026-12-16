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
        $repository->expects($this->never())->method('countTitleRoster');
        $repository->expects($this->never())->method('insertChampionAwards');

        $result = (new ChampionAwardService($repository))->run(2008);

        self::assertFalse($result['success']);
        self::assertSame('The 2008 Finals (round 4) are not complete.', $result['message']);
    }

    public function testRefusesWhenLastPlayoffSaveNotLoaded(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('findFinalsWinner')->willReturn(19);
        $repository->method('countTitleRoster')->willReturn(14);
        $repository->expects($this->once())->method('hasCompletedIblHistRefresh')->with(2008)->willReturn(false);
        $repository->expects($this->never())->method('insertChampionAwards');

        $result = (new ChampionAwardService($repository))->run(2008);

        self::assertFalse($result['success']);
        self::assertSame(
            'The 2008 save from after the last playoff game has not been loaded. Upload it and run the sim updater while the phase is Playoffs.',
            $result['message']
        );
    }

    public function testRefusesWhenWinnerHasNoPlayersInLastPlayoffSave(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('findFinalsWinner')->willReturn(19);
        $repository->method('hasCompletedIblHistRefresh')->willReturn(true);
        $repository->expects($this->once())->method('countTitleRoster')->with(2008, 19)->willReturn(0);
        $repository->expects($this->never())->method('insertChampionAwards');

        $result = (new ChampionAwardService($repository))->run(2008);

        self::assertFalse($result['success']);
        self::assertSame(
            'The 2008 save from after the last playoff game has no players for team 19. Upload it again and run the sim updater while the phase is Playoffs.',
            $result['message']
        );
    }

    public function testRefusesWhenAfterSeasonSaveNotLoaded(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('findFinalsWinner')->willReturn(7);
        $repository->expects($this->once())->method('hasCompletedIblHistRefresh')->with(2009)->willReturn(false);
        $repository->expects($this->never())->method('countTitleRoster');
        $repository->expects($this->never())->method('insertChampionAwards');

        $result = (new ChampionAwardService($repository))->run(2009);

        self::assertFalse($result['success']);
        self::assertSame(
            'The 2009 save from after the last playoff game has not been loaded. Upload it and run the sim updater while the phase is Playoffs.',
            $result['message']
        );
    }

    public function testRefusesWhenWinnerHasNoPlayersInAfterSeasonSave(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('findFinalsWinner')->willReturn(7);
        $repository->method('hasCompletedIblHistRefresh')->willReturn(true);
        $repository->expects($this->once())->method('countTitleRoster')->with(2009, 7)->willReturn(0);
        $repository->expects($this->never())->method('insertChampionAwards');

        $result = (new ChampionAwardService($repository))->run(2009);

        self::assertFalse($result['success']);
        self::assertSame(
            'The 2009 save from after the last playoff game has no players for team 7. Upload it again and run the sim updater while the phase is Playoffs.',
            $result['message']
        );
    }

    public function testReportsInsertedCountOnSuccess(): void
    {
        $repository = $this->createMock(OffseasonRepository::class);
        $repository->method('findFinalsWinner')->willReturn(19);
        $repository->method('hasCompletedIblHistRefresh')->willReturn(true);
        $repository->method('countTitleRoster')->willReturn(14);
        $repository->expects($this->once())
            ->method('insertChampionAwards')
            ->with(2008, 19, 'IBL Champion')
            ->willReturn(14);

        $result = (new ChampionAwardService($repository))->run(2008);

        self::assertTrue($result['success']);
        self::assertSame('Added 14 IBL Champion rows for 2008.', $result['message']);
    }
}
