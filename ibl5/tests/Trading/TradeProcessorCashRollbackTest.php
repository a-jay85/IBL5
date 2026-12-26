<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Psr\Log\NullLogger;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Tests\WideUnit\Mocks\MockDatabase;
use Trading\Contracts\BuyoutLedgerRepositoryInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\TradeItemType;
use Trading\TradeProcessor;

/**
 * A cash leg that cannot be booked must undo the whole trade.
 */
class TradeProcessorCashRollbackTest extends TestCase
{
    public function testUnknownTeamInCashLegRollsBackTheTrade(): void
    {
        $db = new MockDatabase();
        $rows = [];
        $processor = $this->createProcessor($db, 'Seattle SuperSonics', 'Boston Celtics', $rows, 1);
        $message = null;

        try {
            $processor->processTrade(999);
        } catch (\RuntimeException $e) {
            $message = $e->getMessage();
        }

        $this->assertSame("Cash trade stopped: no team named 'Seattle SuperSonics'.", $message);
        $this->assertSame([], $rows);
        $this->assertSame(['BEGIN', 'ROLLBACK'], $db->getOperationLog());
    }

    public function testEmptyLedgerInsertInCashLegRollsBackTheTrade(): void
    {
        $db = new MockDatabase();
        $rows = [];
        $processor = $this->createProcessor($db, 'Miami Heat', 'Boston Celtics', $rows, 0);
        $message = null;

        try {
            $processor->processTrade(999);
        } catch (\RuntimeException $e) {
            $message = $e->getMessage();
        }

        $this->assertSame('Cash trade stopped: no ledger row was written for Miami Heat.', $message);
        $this->assertCount(1, $rows);
        $this->assertSame(['BEGIN', 'ROLLBACK'], $db->getOperationLog());
    }

    /**
     * Processor for an offer whose only item is a 101 cash leg.
     *
     * @param list<array<mixed>> $rows receives each insertCashConsideration payload, in call order
     * @param int $affectedRows affected-row count returned by every ledger insert
     */
    private function createProcessor(MockDatabase $db, string $from, string $to, array &$rows, int $affectedRows): TradeProcessor
    {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturnMap([
            ['Miami Heat', 7],
            ['Boston Celtics', 12],
            ['Seattle SuperSonics', null],
        ]);

        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('getTradesByOfferIdForUpdate')->willReturn([[
            'tradeofferid' => 999,
            'itemid' => 0,
            'itemtype' => TradeItemType::Cash->value,
            'trade_from' => $from,
            'trade_to' => $to,
            'approval' => $to,
            'created_at' => '2007-01-01 00:00:00',
            'updated_at' => '2007-01-01 00:00:00',
        ]]);

        $cash = self::createStub(TradeCashRepositoryInterface::class);
        $cash->method('getCashTransactionByOffer')->willReturn([
            'trade_offer_id' => 999,
            'sending_team' => $from,
            'receiving_team' => $to,
            'salary_yr1' => 101,
            'salary_yr2' => 0,
            'salary_yr3' => 0,
            'salary_yr4' => 0,
            'salary_yr5' => 0,
            'salary_yr6' => 0,
        ]);

        $ledger = self::createStub(BuyoutLedgerRepositoryInterface::class);
        $ledger->method('insertCashConsideration')->willReturnCallback(
            static function (array $data) use (&$rows, $affectedRows): int {
                $rows[] = $data;

                return $affectedRows;
            }
        );

        $season = new Season($db);
        $season->endingYear = 2007;

        $db->clearQueries();

        return new TradeProcessor(
            db: $db,
            commonRepository: $teams,
            offerRepository: $offers,
            assetRepository: self::createStub(TradeAssetRepositoryInterface::class),
            cashRepository: $cash,
            cashConsiderationRepository: $ledger,
            season: $season,
            auditLogger: new NullLogger(),
            tradeLogger: new NullLogger(),
        );
    }
}
