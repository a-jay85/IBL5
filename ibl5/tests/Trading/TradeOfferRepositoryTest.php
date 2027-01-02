<?php

declare(strict_types=1);

namespace Tests\Trading;

use Tests\WideUnit\WideUnitTestCase;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\TradeItemType;
use Trading\TradeOfferRepository;

class TradeOfferRepositoryTest extends WideUnitTestCase
{
    public function testGenerateNextTradeOfferIdReturnsNewId(): void
    {
        $repo = new TradeOfferRepository($this->mockDb);
        $this->mockDb->onQuery('LAST_INSERT_ID', [['id' => 7]]);

        $result = $repo->generateNextTradeOfferId();

        $this->assertSame(7, $result);
    }

    public function testGenerateNextTradeOfferIdThrowsWhenIdZero(): void
    {
        $repo = new TradeOfferRepository($this->mockDb);
        $this->mockDb->onQuery('LAST_INSERT_ID', [['id' => 0]]);

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIsOrContains('Failed to generate trade offer ID');

        $repo->generateNextTradeOfferId();
    }

    public function testDeleteTradeOfferIsTransactionalAndCoordinatesCash(): void
    {
        $cash = $this->createMock(TradeCashRepositoryInterface::class);
        $cash->expects($this->once())->method('deleteTradeCashByOfferId')->with(5);

        $this->mockDb->setMockTradeInfo([['tradeofferid' => 5, 'approval' => 'Stars']]);
        $repo = new TradeOfferRepository($this->mockDb, $cash);
        $this->assertTrue($repo->deleteTradeOffer(5));

        $log = $this->mockDb->getOperationLog();
        $beginIdx = array_search('BEGIN', $log, true);
        $commitIdx = array_search('COMMIT', $log, true);
        $this->assertNotFalse($beginIdx, 'Expected BEGIN in operation log');
        $this->assertNotFalse($commitIdx, 'Expected COMMIT in operation log');
        $this->assertLessThan($commitIdx, $beginIdx, 'BEGIN must precede COMMIT');

        $this->assertQueryExecuted('DELETE FROM ibl_trade_info');
        $this->assertQueryExecuted('DELETE FROM ibl_trade_offers');
    }

    public function testDeleteTradeOfferDeletesNothingWhenNoPendingRowRemains(): void
    {
        $cash = $this->createMock(TradeCashRepositoryInterface::class);
        $cash->expects($this->never())->method('deleteTradeCashByOfferId');
        $this->mockDb->setMockTradeInfo([]);

        $repo = new TradeOfferRepository($this->mockDb, $cash);

        $this->assertFalse($repo->deleteTradeOffer(5));
        $this->assertQueryNotExecuted('DELETE FROM');
    }

    public function testGetAllTradeOffersExcludesCompleted(): void
    {
        $this->mockDb->setMockTradeInfo([['tradeofferid' => 1, 'approval' => 'pending']]);
        $repo = new TradeOfferRepository($this->mockDb);

        $result = $repo->getAllTradeOffers();

        $this->assertNotSame([], $result);
        $this->assertQueryExecuted("approval != 'completed'");
    }

    public function testMarkTradeInfoCompletedIssuesUpdate(): void
    {
        $repo = new TradeOfferRepository($this->mockDb);

        $result = $repo->markTradeInfoCompleted(3);

        $this->assertIsInt($result);
        $this->assertQueryExecuted('UPDATE ibl_trade_info');
    }

    public function testMarkTradeInfoCompletedStampsTheSeasonEndingYear(): void
    {
        $repo = new TradeOfferRepository($this->mockDb);

        $repo->markTradeInfoCompleted(3);

        $this->assertQueryExecuted('season_ending_year = (SELECT setting_value');
    }

    public function testInsertTradeItemStoresCallerApprovalTeam(): void
    {
        $captured = [];
        $repo = $this->getMockBuilder(TradeOfferRepository::class)
            ->disableOriginalConstructor()
            ->onlyMethods(['execute'])
            ->getMock();
        $repo->expects(self::once())
            ->method('execute')
            ->willReturnCallback(static function () use (&$captured): int {
                $captured = func_get_args();
                return 1;
            });

        $repo->insertTradeItem(1, 99, TradeItemType::Player, 'Boston', 'Denver', 'Denver');

        self::assertSame('Denver', $captured[array_key_last($captured)]);
    }

    public function testConstructorHasNoHostParameter(): void
    {
        $ctor = new \ReflectionMethod(TradeOfferRepository::class, '__construct');
        $names = array_map(static fn (\ReflectionParameter $p): string => $p->getName(), $ctor->getParameters());
        self::assertSame(['db', 'cashRepository', 'noteRepository'], $names);
        self::assertFalse((new \ReflectionClass(TradeOfferRepository::class))->hasProperty('serverName'));
    }

    public function testAutoRejectOfferSavesEveryNoteThroughTheGivenRepository(): void
    {
        /** @var \ArrayObject<int, array{int, int, string, list<array<string, string|null>>}> $saved */
        $saved = new \ArrayObject();
        $notes = self::createStub(\Trading\Contracts\TradeNoteRepositoryInterface::class);
        $notes->method('insertNote')->willReturnCallback(
            static function (int $offerId, int $teamId, string $note, array $items) use ($saved): int {
                $saved->append([$offerId, $teamId, $note, $items]);

                return 1;
            }
        );
        $this->mockDb->setMockTradeInfo([['tradeofferid' => 5, 'approval' => 'Stars']]);
        $repo = new TradeOfferRepository($this->mockDb, self::createStub(TradeCashRepositoryInterface::class), $notes);

        $items = [['type' => 'pick', 'description' => 'The Stars send a pick.', 'notes' => null, 'from' => 'Stars', 'to' => 'Metros']];
        $dead = ['reasons' => ['gone'], 'notes' => [1 => 'metros', 2 => 'stars'], 'items' => $items];
        $this->assertTrue($repo->autoRejectOffer(5, static fn (array $rows): array => $dead));
        $this->assertSame([[5, 1, 'metros', $items], [5, 2, 'stars', $items]], $saved->getArrayCopy());
    }

    public function testAutoRejectOfferReadsEveryCashRowBeforeDeletingIt(): void
    {
        $cashRows = [
            ['trade_offer_id' => 5, 'sending_team' => 'Metros', 'receiving_team' => 'Stars', 'salary_yr1' => 100, 'salary_yr2' => null, 'salary_yr3' => null, 'salary_yr4' => null, 'salary_yr5' => null, 'salary_yr6' => null],
        ];
        /** @var \ArrayObject<int, string> $calls */
        $calls = new \ArrayObject();
        $cash = self::createStub(TradeCashRepositoryInterface::class);
        $cash->method('getCashRowsByOfferId')->willReturnCallback(static function () use ($calls, $cashRows): array {
            $calls->append('read');

            return $cashRows;
        });
        $cash->method('deleteTradeCashByOfferId')->willReturnCallback(static function () use ($calls): int {
            $calls->append('delete');

            return 1;
        });
        $this->mockDb->setMockTradeInfo([['tradeofferid' => 5, 'approval' => 'Stars']]);
        $repo = new TradeOfferRepository($this->mockDb, $cash);
        $seen = null;

        $repo->autoRejectOffer(5, static function (array $rows, array $cashSeen) use (&$seen): array {
            $seen = $cashSeen;

            return ['reasons' => [], 'notes' => [], 'items' => []];
        });

        self::assertSame($cashRows, $seen);
        self::assertSame(['read', 'delete'], $calls->getArrayCopy());
    }

    public function testAutoRejectOfferDeletesTheOfferItsItemsAndItsCash(): void
    {
        $cash = $this->createMock(TradeCashRepositoryInterface::class);
        $cash->expects($this->once())->method('deleteTradeCashByOfferId')->with(5);
        $this->mockDb->setMockTradeInfo([['tradeofferid' => 5, 'approval' => 'Stars']]);
        $repo = new TradeOfferRepository($this->mockDb, $cash);

        $this->assertTrue($repo->autoRejectOffer(5, static fn (array $rows): array => ['reasons' => ['gone'], 'notes' => [], 'items' => []]));

        $this->assertQueryExecuted('DELETE FROM ibl_trade_info');
        $this->assertQueryExecuted('DELETE FROM ibl_trade_offers');
    }
}
