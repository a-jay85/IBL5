<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Psr\Log\NullLogger;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\UnsendableTradeOfferFinder;
use Trading\UnsendableTradeOfferSweeper;

class UnsendableTradeOfferSweeperTest extends TestCase
{
    /** @var list<string> */
    private array $notified = [];

    /** @var list<string> */
    private array $lines = [];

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

    public function testNoMessageWhenDeleteReportsOfferGone(): void
    {
        $offers = $this->createMock(TradeOfferRepositoryInterface::class);
        $offers->expects(self::once())->method('deleteTradeOffer')->with(7)->willReturn(false);

        $result = $this->sweeper([$this->offer(7)], $offers)->sweep(false, $this->out());

        self::assertSame([], $this->notified);
        self::assertSame(['pending' => 1, 'dead' => 1, 'declined' => 0, 'failed' => 0], $result);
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
        self::assertSame(['Metros', 'Stars'], $this->notified);
    }

    public function testDryRunDeletesAndSendsNothing(): void
    {
        $offers = $this->createMock(TradeOfferRepositoryInterface::class);
        $offers->expects(self::never())->method('deleteTradeOffer');

        $result = $this->sweeper([$this->offer(7)], $offers)->sweep(true, $this->out());

        self::assertSame([], $this->notified);
        self::assertSame(['pending' => 1, 'dead' => 1, 'declined' => 0, 'failed' => 0], $result);
        self::assertSame(['offer 7: reason 7', 'pending=1 dead=1 declined=0 failed=0'], $this->lines);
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

        return new UnsendableTradeOfferSweeper($finder, $offers, $notify, new NullLogger());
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
