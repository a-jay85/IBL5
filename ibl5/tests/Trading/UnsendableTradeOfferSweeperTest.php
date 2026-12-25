<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Psr\Log\AbstractLogger;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\UnsendableTradeOfferFinder;
use Trading\UnsendableTradeOfferSweeper;

class UnsendableTradeOfferSweeperTest extends TestCase
{
    /** @var list<string> */
    private array $notified = [];

    /** @var list<string> */
    private array $lines = [];

    /** @var list<array{0: mixed, 1: string, 2: array<mixed>}> level, message and context per log call */
    private array $logged = [];

    public function testEveryPartyOfThreeTeamOfferGetsOneMessage(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('deleteTradeOffer')->willReturn(true);
        $messages = [];

        $this->sweeper([$this->offer(7, [['Metros', 'Stars'], ['Stars', 'Cougars'], ['Cougars', 'Metros']])], $offers, function (string $team, string $message) use (&$messages): void {
            $this->notified[] = $team;
            $messages[] = $message;
        })->sweep(false, $this->out());

        self::assertSame(['Metros', 'Stars', 'Cougars'], $this->notified);
        self::assertSame(
            "Trade offer #7 was declined automatically.\nreason 7\nThe offer was:\nitem 7",
            $messages[0]
        );
    }

    public function testMessageListsEveryReasonAndItem(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('deleteTradeOffer')->willReturn(true);
        $offer = $this->offer(7);
        $offer['reasons'] = ['reason a', 'reason b'];
        $offer['items'] = ['item a', 'item b'];
        $messages = [];

        $this->sweeper([$offer], $offers, static function (string $team, string $message) use (&$messages): void {
            $messages[] = $message;
        })->sweep(false, $this->out());

        self::assertSame(
            "Trade offer #7 was declined automatically.\nreason a\nreason b\nThe offer was:\nitem a\nitem b",
            $messages[0]
        );
    }

    public function testOfferAlreadyGoneDoesNotStopTheNextOne(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('deleteTradeOffer')->willReturnCallback(static fn (int $offerId): bool => $offerId !== 7);

        $result = $this->sweeper([$this->offer(7), $this->offer(8)], $offers)->sweep(false, $this->out());

        self::assertSame(['pending' => 2, 'dead' => 2, 'declined' => 1, 'failed' => 0], $result);
        self::assertSame(['Metros', 'Stars'], $this->notified);
    }

    public function testNoMessageWhenDeleteReportsOfferGone(): void
    {
        $offers = $this->createMock(TradeOfferRepositoryInterface::class);
        $offers->expects(self::once())->method('deleteTradeOffer')->with(7)->willReturn(false);

        $result = $this->sweeper([$this->offer(7)], $offers)->sweep(false, $this->out());

        self::assertSame([], $this->notified);
        self::assertSame(['pending' => 1, 'dead' => 1, 'declined' => 0, 'failed' => 0], $result);
        self::assertSame('offer 7: not declined, it is no longer pending.', $this->lines[1]);
    }

    public function testLongMessageIsSplitToFitDiscord(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('deleteTradeOffer')->willReturn(true);
        $offer = $this->offer(7);
        $offer['items'] = array_fill(0, 60, str_repeat('x', 50));
        $sent = [];

        $this->sweeper([$offer], $offers, static function (string $team, string $message) use (&$sent): void {
            $sent[$team][] = $message;
        })->sweep(false, $this->out());

        self::assertCount(2, $sent['Metros']);
        self::assertSame($sent['Metros'], $sent['Stars']);
        foreach ($sent['Metros'] as $message) {
            self::assertLessThanOrEqual(2000, mb_strlen($message));
        }
        self::assertSame(60, substr_count(implode("\n", $sent['Metros']), str_repeat('x', 50)));
    }

    public function testFailedSendDoesNotStopOtherParties(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('deleteTradeOffer')->willReturn(true);

        $result = $this->sweeper([$this->offer(7, [['Metros', 'Stars'], ['Stars', 'Cougars']])], $offers, function (string $team): void {
            $this->notified[] = $team;
            if ($team === 'Metros') {
                throw new \RuntimeException('bot down');
            }
        })->sweep(false, $this->out());

        self::assertSame(['Metros', 'Stars', 'Cougars'], $this->notified);
        self::assertSame(1, $result['declined']);
        self::assertSame(0, $result['failed']);
        self::assertSame(
            ['warning', 'unsendable_trade_offer_notify_failed', ['offer_id' => 7, 'team' => 'Metros', 'error' => 'bot down']],
            $this->logged[1]
        );
    }

    public function testBrokenDiscordConfigStillDeclinesAndLogsEachUnsentMessage(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('deleteTradeOffer')->willReturn(true);

        $notify = UnsendableTradeOfferSweeper::discordNotifier(
            static function (): never {
                throw new \RuntimeException('missing webhooks array');
            },
            $this->logger(),
        );
        $result = $this->sweeper([$this->offer(7)], $offers, $notify)->sweep(false, $this->out());

        self::assertSame(['pending' => 1, 'dead' => 1, 'declined' => 1, 'failed' => 0], $result);
        $failed = 'unsendable_trade_offer_notify_failed';
        self::assertSame([
            ['warning', 'unsendable_trade_offer_discord_unavailable', ['error' => 'missing webhooks array']],
            ['info', 'unsendable_trade_offer_declining', $this->decliningContext(7)],
            ['warning', $failed, ['offer_id' => 7, 'team' => 'Metros', 'error' => 'Discord unavailable']],
            ['warning', $failed, ['offer_id' => 7, 'team' => 'Stars', 'error' => 'Discord unavailable']],
        ], $this->logged);
    }

    public function testFailedDeleteCountsAndNextOfferIsStillDeclined(): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('deleteTradeOffer')->willReturnCallback(static function (int $offerId): bool {
            if ($offerId === 7) {
                throw new \RuntimeException('lock wait timeout');
            }

            return true;
        });

        $result = $this->sweeper([$this->offer(7), $this->offer(8)], $offers)->sweep(false, $this->out());

        self::assertSame(['pending' => 2, 'dead' => 2, 'declined' => 1, 'failed' => 1], $result);
        self::assertSame([
            'offer 7: reason 7',
            'ERROR: offer 7 could not be declined.',
            'offer 8: reason 8',
            'pending=2 dead=2 declined=1 failed=1',
        ], $this->lines);
        self::assertSame(['Metros', 'Stars'], $this->notified);
        self::assertSame([
            ['info', 'unsendable_trade_offer_declining', $this->decliningContext(7)],
            ['error', 'unsendable_trade_offer_decline_failed', ['offer_id' => 7, 'error' => 'lock wait timeout']],
            ['info', 'unsendable_trade_offer_declining', $this->decliningContext(8)],
        ], $this->logged);
    }

    public function testDryRunDeletesAndSendsNothing(): void
    {
        $offers = $this->createMock(TradeOfferRepositoryInterface::class);
        $offers->expects(self::never())->method('deleteTradeOffer');

        $result = $this->sweeper([$this->offer(7), $this->offer(8)], $offers)->sweep(true, $this->out());

        self::assertSame([], $this->notified);
        self::assertSame(['pending' => 2, 'dead' => 2, 'declined' => 0, 'failed' => 0], $result);
        self::assertSame(
            ['offer 7: reason 7', 'offer 8: reason 8', 'pending=2 dead=2 declined=0 failed=0'],
            $this->lines
        );
    }

    /**
     * @return array{offer_id: int, reasons: list<string>, rows: list<array<string, int|string>>}
     */
    private function decliningContext(int $offerId): array
    {
        $offer = $this->offer($offerId);

        return ['offer_id' => $offerId, 'reasons' => $offer['reasons'], 'rows' => $offer['rows']];
    }

    /**
     * @param list<array{0: string, 1: string}> $legs sender and receiver per row
     * @return array{offerId: int, rows: list<array<string, int|string>>, reasons: list<string>, items: list<string>}
     */
    private function offer(int $offerId, array $legs = [['Metros', 'Stars']]): array
    {
        $rows = [];
        foreach ($legs as [$from, $to]) {
            $rows[] = ['tradeofferid' => $offerId, 'trade_from' => $from, 'trade_to' => $to];
        }

        return ['offerId' => $offerId, 'rows' => $rows, 'reasons' => ["reason {$offerId}"], 'items' => ["item {$offerId}"]];
    }

    /**
     * @param list<array{offerId: int, rows: list<array<string, int|string>>, reasons: list<string>, items: list<string>}> $dead
     * @param (\Closure(string, string): void)|null $notify
     */
    private function sweeper(array $dead, TradeOfferRepositoryInterface $offers, ?\Closure $notify = null): UnsendableTradeOfferSweeper
    {
        $finder = self::createStub(UnsendableTradeOfferFinder::class);
        $finder->method('find')->willReturn(['pending' => count($dead), 'dead' => $dead]);

        $notify ??= function (string $team, string $message): void {
            $this->notified[] = $team;
        };

        return new UnsendableTradeOfferSweeper($finder, $offers, $notify, $this->logger());
    }

    private function logger(): AbstractLogger
    {
        $record = function (mixed $level, string $message, array $context): void {
            $this->logged[] = [$level, $message, $context];
        };

        return new class ($record) extends AbstractLogger {
            public function __construct(private readonly \Closure $record)
            {
            }

            /**
             * @param array<mixed> $context
             */
            public function log(mixed $level, string|\Stringable $message, array $context = []): void
            {
                ($this->record)($level, (string) $message, $context);
            }
        };
    }

    /**
     * @return \Closure(string): void
     */
    private function out(): \Closure
    {
        return function (string $line): void {
            $this->lines[] = $line;
        };
    }
}
