<?php

declare(strict_types=1);

namespace Tests\Draft;

use Draft\Contracts\DraftProcessorInterface;
use Draft\Contracts\DraftRepositoryInterface;
use Draft\Contracts\DraftServiceInterface;
use Draft\Contracts\DraftViewInterface;
use Draft\DraftController;
use Draft\DraftProcessor;
use Draft\DraftValidator;
use PHPUnit\Framework\MockObject\Stub;
use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
use Psr\Log\NullLogger;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Tests\WideUnit\Mocks\MockDatabase;

/**
 * Which #draft-picks message the controller asks for after a saved pick.
 */
final class DraftNextPickAnnouncementTest extends TestCase
{
    private const SEASON_YEAR = 2026;
    private const BASE = 'BASE ANNOUNCEMENT';
    private const NEXT_PICK = ['team' => 'Stars', 'teamid' => 7, 'round' => 1, 'pick' => 6];

    /** @var list<list<int|string|null>> */
    private array $nextPickCalls = [];

    public function testAnnouncesDraftConcludedWhenNoPickRemains(): void
    {
        $repository = $this->pickSavingRepository();
        $repository->method('getCurrentDraftPick')->willReturn(null);

        self::assertSame('SUCCESS', $this->submitPick($repository, null));
        self::assertSame(
            [['createNextTeamMessage', self::BASE, null, self::SEASON_YEAR]],
            $this->nextPickCalls
        );
    }

    public function testMentionsNextGmWhenDiscordIdIsKnown(): void
    {
        $repository = $this->pickSavingRepository();
        $repository->method('getCurrentDraftPick')->willReturn(self::NEXT_PICK);
        $repository->method('getCurrentOwnerOfDraftPick')->willReturn('Metros');

        self::assertSame('SUCCESS', $this->submitPick($repository, 123456789));
        self::assertSame(
            [['createNextTeamMessage', self::BASE, 123456789, self::SEASON_YEAR]],
            $this->nextPickCalls
        );
    }

    public function testNamesTeamWithoutMentionOrConclusion(): void
    {
        self::assertSame(
            self::BASE . "\n    The **Metros** are on the clock!\n"
                . 'https://www.iblhoops.net/ibl5/modules.php?name=Draft',
            (new DraftProcessor())->createTeamOnTheClockMessage(self::BASE, 'Metros')
        );
    }

    public function testNamesNextTeamWhenGmHasNoDiscordId(): void
    {
        $repository = $this->pickSavingRepository();
        $repository->method('getCurrentDraftPick')->willReturn(self::NEXT_PICK);
        $repository->method('getCurrentOwnerOfDraftPick')->willReturn('Metros');

        self::assertSame('SUCCESS', $this->submitPick($repository, null));
        self::assertSame(
            [['createTeamOnTheClockMessage', self::BASE, 'Metros']],
            $this->nextPickCalls
        );
    }

    public function testMakesNoNextPickClaimWhenOwnerIsUnknown(): void
    {
        $repository = $this->pickSavingRepository();
        $repository->method('getCurrentDraftPick')->willReturn(self::NEXT_PICK);
        $repository->method('getCurrentOwnerOfDraftPick')->willReturn(null);
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects(self::once())->method('warning')
            ->with('Draft next-pick owner not found', ['round' => 1, 'teamid' => 7]);

        self::assertSame('SUCCESS', $this->submitPick($repository, null, $logger));
        self::assertSame([], $this->nextPickCalls);
    }

    public function testMakesNoNextPickClaimWhenLookupThrows(): void
    {
        $repository = $this->pickSavingRepository();
        $repository->method('getCurrentDraftPick')
            ->willThrowException(new \RuntimeException('lookup failed'));
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects(self::once())->method('warning')
            ->with('Draft next-pick lookup error', ['error' => 'lookup failed']);

        self::assertSame('SUCCESS', $this->submitPick($repository, null, $logger));
        self::assertSame([], $this->nextPickCalls);
    }

    private function pickSavingRepository(): DraftRepositoryInterface&Stub
    {
        $repository = self::createStub(DraftRepositoryInterface::class);
        $repository->method('getCurrentDraftSelection')->willReturn(null);
        $repository->method('getDraftClassPlayerById')
            ->willReturn(['id' => 42, 'name' => 'John Smith', 'drafted' => false]);
        $repository->method('updateDraftTable')->willReturn(true);
        $repository->method('updateRookieTable')->willReturn(true);
        $repository->method('createPlayerFromDraftClass')->willReturn(true);

        return $repository;
    }

    private function submitPick(
        DraftRepositoryInterface $repository,
        ?int $discordId,
        ?LoggerInterface $draftLogger = null
    ): string {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTeamDiscordID')->willReturn($discordId);

        $season = self::createStub(Season::class);
        $season->endingYear = self::SEASON_YEAR;

        $processor = self::createStub(DraftProcessorInterface::class);
        $processor->method('createDraftAnnouncement')->willReturn(self::BASE);
        $processor->method('getSuccessMessage')->willReturn('SUCCESS');
        $processor->method('createNextTeamMessage')->willReturnCallback(
            function (string $base, ?int $id, ?int $year): string {
                $this->nextPickCalls[] = ['createNextTeamMessage', $base, $id, $year];
                return 'NEXT TEAM MESSAGE';
            }
        );
        $processor->method('createTeamOnTheClockMessage')->willReturnCallback(
            function (string $base, string $teamName): string {
                $this->nextPickCalls[] = ['createTeamOnTheClockMessage', $base, $teamName];
                return 'TEAM ON THE CLOCK MESSAGE';
            }
        );

        $controller = new DraftController(
            new MockDatabase(),
            $teams,
            $season,
            new DraftValidator(),
            $repository,
            $processor,
            self::createStub(DraftViewInterface::class),
            self::createStub(DraftServiceInterface::class),
            new NullLogger(),
            $draftLogger ?? new NullLogger()
        );

        return $controller->handleDraftSelection('Stars', 42, 1, 5);
    }
}
