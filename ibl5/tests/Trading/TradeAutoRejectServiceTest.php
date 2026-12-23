<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Psr\Log\NullLogger;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\DeadTradeOfferFinderInterface;
use Trading\Contracts\TradeNoteRepositoryInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\TradeAutoRejectService;

/**
 * @covers \Trading\TradeAutoRejectService
 */
class TradeAutoRejectServiceTest extends TestCase
{
    private const TEAMS = [1 => 'Metros', 2 => 'Stars'];

    /** @var list<string> */
    private array $messaged = [];

    private const ROWS = [
        ['tradeofferid' => 7, 'itemid' => 10, 'itemtype' => '1', 'trade_from' => 'Stars', 'trade_to' => 'Metros', 'approval' => 'Metros', 'created_at' => '', 'updated_at' => ''],
        ['tradeofferid' => 8, 'itemid' => 11, 'itemtype' => '1', 'trade_from' => 'Stars', 'trade_to' => 'Metros', 'approval' => 'Metros', 'created_at' => '', 'updated_at' => ''],
    ];

    private function teams(): TeamIdentityRepositoryInterface
    {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTeamnameFromTeamID')->willReturnCallback(
            static fn (int $id): ?string => self::TEAMS[$id] ?? null
        );
        $teams->method('getTidFromTeamname')->willReturnCallback(
            static function (string $name): ?int {
                $id = array_search($name, self::TEAMS, true);

                return $id === false ? null : $id;
            }
        );

        return $teams;
    }

    private function finder(): DeadTradeOfferFinderInterface
    {
        $finder = self::createStub(DeadTradeOfferFinderInterface::class);
        $finder->method('findDead')->willReturn([
            7 => ['reasons' => ['gone'], 'notes' => [1 => 'note 7 metros', 2 => 'note 7 stars']],
            8 => ['reasons' => ['gone'], 'notes' => [1 => 'note 8 metros', 2 => 'note 8 stars']],
        ]);

        return $finder;
    }

    private function offers(): TradeOfferRepositoryInterface
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('getAllTradeOffers')->willReturn(self::ROWS);
        $offers->method('getTradesByOfferId')->willReturn([self::ROWS[0]]);
        $offers->method('autoRejectOffer')->willReturnCallback(
            static fn (int $offerId, \Closure $buildNotes): bool => $buildNotes(self::ROWS) !== null
        );

        return $offers;
    }

    private function service(
        ?TradeOfferRepositoryInterface $offers = null,
        ?TradeNoteRepositoryInterface $notes = null,
        ?\Closure $notify = null,
    ): TradeAutoRejectService {
        return new TradeAutoRejectService(
            $offers ?? $this->offers(),
            $this->finder(),
            $notes ?? self::createStub(TradeNoteRepositoryInterface::class),
            $this->teams(),
            $notify ?? function (string $team, string $message): void {
                $this->messaged[] = $team . ': ' . $message;
            },
            new NullLogger(),
            new NullLogger(),
        );
    }

    public function testEachTeamGetsOneMessage(): void
    {
        self::assertSame(['gone'], $this->service()->rejectIfDead(7));
        self::assertSame(['Metros: note 7 metros', 'Stars: note 7 stars'], $this->messaged);
    }

    public function testNoMessageWhenAnotherCallerRemovedTheOffer(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('autoRejectOffer')->willReturn(false);

        self::assertNull($this->service(offers: $offers)->rejectIfDead(7));
        self::assertSame([], $this->messaged);
    }

    public function testFailedMessageDoesNotStopTheOtherTeam(): void
    {
        $sent = [];
        $notify = static function (string $team, string $message) use (&$sent): void {
            if ($team === 'Metros') {
                throw new \RuntimeException('Discord down');
            }
            $sent[] = $team;
        };

        self::assertSame(['gone'], $this->service(notify: $notify)->rejectIfDead(7));
        self::assertSame(['Stars'], $sent);
    }

    public function testSweepContinuesAfterOneOfferFails(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('getAllTradeOffers')->willReturn(self::ROWS);
        $offers->method('autoRejectOffer')->willReturnCallback(
            static function (int $offerId, \Closure $buildNotes): bool {
                if ($offerId === 7) {
                    throw new \RuntimeException('lock timeout');
                }

                return $buildNotes(self::ROWS) !== null;
            }
        );

        self::assertSame(['pending' => 2, 'rejected' => 1, 'failed' => 1], $this->service(offers: $offers)->sweep());
    }

    public function testDismissOfALiveCheckedNoteRejectsTheOffer(): void
    {
        $offers = self::createMock(TradeOfferRepositoryInterface::class);
        $offers->method('getTradesByOfferId')->willReturn([self::ROWS[0]]);
        $offers->expects(self::once())->method('autoRejectOffer')->willReturn(true);
        $notes = self::createMock(TradeNoteRepositoryInterface::class);
        $notes->expects(self::once())->method('deleteNote')->with(7, 1)->willReturn(1);

        self::assertTrue($this->service(offers: $offers, notes: $notes)->dismiss(7, 'Metros'));
    }

    public function testDismissLeavesALiveOfferAlone(): void
    {
        $offers = self::createMock(TradeOfferRepositoryInterface::class);
        $offers->method('getTradesByOfferId')->willReturn([self::ROWS[0]]);
        // The offer is live: the locked check inside autoRejectOffer finds nothing dead and removes nothing.
        $offers->expects(self::once())->method('autoRejectOffer')->willReturn(false);
        $notes = self::createStub(TradeNoteRepositoryInterface::class);
        $notes->method('deleteNote')->willReturn(0);

        self::assertFalse($this->service(offers: $offers, notes: $notes)->dismiss(7, 'Metros'));
        self::assertSame([], $this->messaged);
    }

    public function testEmptyTeamNameCannotDismiss(): void
    {
        $offers = self::createMock(TradeOfferRepositoryInterface::class);
        $offers->expects(self::never())->method('autoRejectOffer');
        $notes = self::createMock(TradeNoteRepositoryInterface::class);
        $notes->expects(self::never())->method('deleteNote');

        self::assertFalse($this->service(offers: $offers, notes: $notes)->dismiss(7, ''));
    }

    public function testTeamOutsideTheOfferCannotDismissOrReject(): void
    {
        $offers = self::createMock(TradeOfferRepositoryInterface::class);
        $offers->method('getTradesByOfferId')->willReturn([
            ['tradeofferid' => 7, 'itemid' => 10, 'itemtype' => '1', 'trade_from' => 'Bulls', 'trade_to' => 'Stars', 'approval' => 'Stars', 'created_at' => '', 'updated_at' => ''],
        ]);
        $offers->expects(self::never())->method('autoRejectOffer');
        $notes = self::createStub(TradeNoteRepositoryInterface::class);
        $notes->method('deleteNote')->willReturn(0);

        self::assertFalse($this->service(offers: $offers, notes: $notes)->dismiss(7, 'Metros'));
    }
}
