<?php

declare(strict_types=1);

namespace Tests\Trading;

use Monolog\Handler\TestHandler;
use Monolog\Logger;
use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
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

    private const ITEMS = [
        ['type' => 'player', 'description' => 'The Stars send Al Ash to the Metros.', 'notes' => null, 'from' => 'Stars', 'to' => 'Metros'],
        ['type' => 'cash', 'description' => 'The Metros send 150 in cash to the Stars for 2025-2026.', 'notes' => null, 'from' => 'Metros', 'to' => 'Stars'],
    ];

    private const OFFER_TEXT = "\nThe offer was:\nThe Stars send Al Ash to the Metros.\nThe Metros send 150 in cash to the Stars for 2025-2026.";

    private const CASH = [
        ['trade_offer_id' => 7, 'sending_team' => 'Stars', 'receiving_team' => 'Metros', 'salary_yr1' => 100, 'salary_yr2' => 200, 'salary_yr3' => 300, 'salary_yr4' => 400, 'salary_yr5' => 500, 'salary_yr6' => 600],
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
            7 => ['reasons' => ['gone'], 'notes' => [1 => 'note 7 metros', 2 => 'note 7 stars'], 'items' => self::ITEMS],
            8 => ['reasons' => ['gone'], 'notes' => [1 => 'note 8 metros', 2 => 'note 8 stars'], 'items' => self::ITEMS],
        ]);
        $finder->method('findUnprocessable')->willReturn([
            7 => ['reasons' => ['no cash'], 'notes' => [1 => 'cash 7 metros', 2 => 'cash 7 stars'], 'items' => self::ITEMS],
        ]);

        return $finder;
    }

    private function offers(): TradeOfferRepositoryInterface
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('getAllTradeOffers')->willReturn(self::ROWS);
        $offers->method('getTradesByOfferId')->willReturn([self::ROWS[0]]);
        $offers->method('autoRejectOffer')->willReturnCallback(
            static fn (int $offerId, \Closure $buildNotes): bool => $buildNotes(self::ROWS, self::CASH) !== null
        );

        return $offers;
    }

    private function service(
        ?TradeOfferRepositoryInterface $offers = null,
        ?TradeNoteRepositoryInterface $notes = null,
        ?\Closure $notify = null,
        ?LoggerInterface $auditLogger = null,
        ?LoggerInterface $tradeLogger = null,
    ): TradeAutoRejectService {
        return new TradeAutoRejectService(
            $offers ?? $this->offers(),
            $this->finder(),
            $notes ?? self::createStub(TradeNoteRepositoryInterface::class),
            $this->teams(),
            $notify ?? function (string $team, string $message): void {
                $this->messaged[] = $team . ': ' . $message;
            },
            $auditLogger ?? new NullLogger(),
            $tradeLogger ?? new NullLogger(),
        );
    }

    public function testEachTeamGetsOneMessage(): void
    {
        self::assertSame(['gone'], $this->service()->rejectIfDead(7));
        self::assertSame(["Metros: Trade Offer #7\nnote 7 metros" . self::OFFER_TEXT, "Stars: Trade Offer #7\nnote 7 stars" . self::OFFER_TEXT], $this->messaged);
    }

    /** Missing cash kills an offer only after an accept failed, so the two checks stay apart. */
    public function testFailedAcceptUsesTheWiderCheck(): void
    {
        self::assertSame(['no cash'], $this->service()->rejectAfterFailedAccept(7));
        self::assertSame(["Metros: Trade Offer #7\ncash 7 metros" . self::OFFER_TEXT, "Stars: Trade Offer #7\ncash 7 stars" . self::OFFER_TEXT], $this->messaged);
    }

    public function testLongNoteIsShortenedForDiscordAndStoredWhole(): void
    {
        $note = implode("\n", array_fill(0, 100, str_repeat('a', 50)));
        $finder = self::createStub(DeadTradeOfferFinderInterface::class);
        $finder->method('findDead')->willReturn([7 => ['reasons' => ['gone'], 'notes' => [1 => $note], 'items' => self::ITEMS]]);
        $stored = null;
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('autoRejectOffer')->willReturnCallback(
            static function (int $offerId, \Closure $buildNotes) use (&$stored): bool {
                $stored = $buildNotes(self::ROWS, self::CASH);

                return true;
            }
        );
        $sent = [];
        $service = new TradeAutoRejectService(
            $offers,
            $finder,
            self::createStub(TradeNoteRepositoryInterface::class),
            $this->teams(),
            static function (string $team, string $message) use (&$sent): void {
                $sent[] = $message;
            },
            new NullLogger(),
            new NullLogger(),
        );

        $service->rejectIfDead(7);

        self::assertSame(['reasons' => ['gone'], 'notes' => [1 => $note], 'items' => self::ITEMS], $stored);
        self::assertSame([\Trading\TradeDiscordText::fit(explode("\n", "Trade Offer #7\n" . $note . self::OFFER_TEXT), "\n")], $sent);
        self::assertStringStartsWith("Trade Offer #7\n", $sent[0]);
        self::assertStringEndsWith(' more', $sent[0]);
        self::assertLessThanOrEqual(\Trading\TradeDiscordText::LIMIT, strlen($sent[0]));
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

        $log = new TestHandler();

        self::assertSame(['gone'], $this->service(notify: $notify, tradeLogger: new Logger('trade', [$log]))->rejectIfDead(7));
        self::assertSame(['Stars'], $sent);
        self::assertCount(1, $log->getRecords());
        self::assertSame('Auto-reject message failed', $log->getRecords()[0]->message);
        self::assertSame('Metros', $log->getRecords()[0]->context['team'] ?? null);
        self::assertInstanceOf(\RuntimeException::class, $log->getRecords()[0]->context['exception'] ?? null);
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

                return $buildNotes(self::ROWS, self::CASH) !== null;
            }
        );

        $log = new TestHandler();

        self::assertSame(
            ['pending' => 2, 'rejected' => 1, 'failed' => 1],
            $this->service(offers: $offers, tradeLogger: new Logger('trade', [$log]))->sweep()
        );
        self::assertCount(1, $log->getRecords());
        self::assertSame('Auto-reject failed', $log->getRecords()[0]->message);
        self::assertSame(7, $log->getRecords()[0]->context['offer_id'] ?? null);
        self::assertInstanceOf(\RuntimeException::class, $log->getRecords()[0]->context['exception'] ?? null);
    }

    public function testSweepCountsOffersNotRows(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('getAllTradeOffers')->willReturn([self::ROWS[0], self::ROWS[0], self::ROWS[1]]);
        $offers->method('autoRejectOffer')->willReturn(false);

        self::assertSame(['pending' => 2, 'rejected' => 0, 'failed' => 0], $this->service(offers: $offers)->sweep());
    }

    public function testAuditEntryKeepsTheWholeOffer(): void
    {
        $audit = new TestHandler();

        $this->service(auditLogger: new Logger('audit', [$audit]))->rejectIfDead(7);

        self::assertCount(1, $audit->getRecords());
        self::assertSame('trade_offer_auto_rejected', $audit->getRecords()[0]->message);
        self::assertSame(
            ['offer_id' => 7, 'reasons' => ['gone'], 'rows' => self::ROWS, 'cash' => self::CASH],
            $audit->getRecords()[0]->context
        );
    }

    public function testReviewNotesAddsUnsavedNotesNewestFirstAndKeepsSavedText(): void
    {
        $notes = self::createStub(TradeNoteRepositoryInterface::class);
        $notes->method('getNotesForTeam')->willReturn([7 => ['note' => 'saved 7', 'items' => []], 3 => ['note' => 'saved 3', 'items' => null]]);

        self::assertSame(
            ['deadOfferIds' => [7, 8], 'notes' => [
                8 => ['note' => 'note 8 metros', 'items' => self::ITEMS],
                7 => ['note' => 'saved 7', 'items' => []],
                3 => ['note' => 'saved 3', 'items' => null],
            ]],
            $this->service(notes: $notes)->reviewNotes(self::ROWS, 'Metros')
        );
    }

    public function testReviewNotesForAnUnknownTeamAreEmpty(): void
    {
        self::assertSame(
            ['deadOfferIds' => [7, 8], 'notes' => []],
            $this->service()->reviewNotes(self::ROWS, 'Sonics')
        );
    }

    public function testDismissOfALiveCheckedNoteRejectsTheOffer(): void
    {
        $offers = self::createMock(TradeOfferRepositoryInterface::class);
        $offers->method('getTradesByOfferId')->willReturn([self::ROWS[0], self::ROWS[0]]);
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
