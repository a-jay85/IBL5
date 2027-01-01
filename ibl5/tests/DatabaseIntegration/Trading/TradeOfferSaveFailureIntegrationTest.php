<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use Discord\Discord;
use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\TradeCashRepository;
use Trading\TradeOffer;
use Trading\TradeValidator;
use Validation\ValidationResult;
use Validation\ValidationResultWithContext;

/**
 * Proves on a real MariaDB that a trade offer whose cash row fails to save leaves
 * no offer, item or cash row behind.
 *
 * @covers \Trading\TradeOffer
 */
#[Group('database')]
class TradeOfferSaveFailureIntegrationTest extends DatabaseTestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        $_SERVER['SERVER_NAME'] = 'localhost';
        Discord::init(false);
    }

    protected function tearDown(): void
    {
        unset($_SERVER['SERVER_NAME']);
        Discord::init(false);
        parent::tearDown();
    }

    public function testCashInsertErrorLeavesNoRows(): void
    {
        $cash = $this->cashRepository('error');
        $offer = $this->makeOffer($cash);

        $result = $offer->createTradeOffer(self::tradeData());

        $this->assertRefusedWithNothingSaved($result, $cash, $offer);
    }

    public function testMissingAssetLeavesNoTradeItemRow(): void
    {
        $noCash = array_fill(0, 7, 0);
        $unknownPid = (string) ($this->selectIds('SELECT MAX(pid) AS id FROM ibl_plr')[0] + 1);

        foreach ([['0', '0'], ['1', '0'], ['1', $unknownPid]] as [$type, $id]) {
            $offer = $this->makeOffer($this->cashRepository('ok'));
            $before = count($this->selectIds('SELECT tradeofferid AS id FROM ibl_trade_info'));

            $result = $offer->createTradeOffer(array_replace(self::tradeData(), [
                'switchCounter' => 1,
                'fieldsCounter' => 1,
                'check' => [0 => 'on'],
                'index' => [0 => $id],
                'type' => [0 => $type],
                'contract' => [0 => '0'],
                'userSendsCash' => $noCash,
                'partnerSendsCash' => $noCash,
            ]));

            $this->assertSame(['success' => false, 'error' => TradeOffer::MISSING_ASSET_ERROR], $result, "type $type id $id");
            $this->assertCount($before, $this->selectIds('SELECT tradeofferid AS id FROM ibl_trade_info'));
            $this->assertSame(0, $offer->noticeCount);
        }
    }

    /**
     * Every id the trade form can print comes from ibl_plr.pid or ibl_draft_picks.pickid,
     * so a rejected one here would block a legitimate offer.
     */
    public function testEveryRealAndSavedItemPassesTheAssetCheck(): void
    {
        $offer = $this->makeOffer($this->cashRepository('ok'));
        $isRealAsset = new \ReflectionMethod(TradeOffer::class, 'isRealAsset');
        $pids = $this->selectIds('SELECT pid AS id FROM ibl_plr');
        $pickIds = $this->selectIds('SELECT pickid AS id FROM ibl_draft_picks');
        $this->assertNotSame([], $pids);
        $this->assertNotSame([], $pickIds);

        $rejected = [];
        foreach (['1' => $pids, '0' => $pickIds] as $type => $ids) {
            foreach ($ids as $id) {
                if ($isRealAsset->invoke($offer, (string) $type, $id) !== true) {
                    $rejected[] = "type $type id $id";
                }
            }
        }
        $this->assertSame([], $rejected);

        $result = $this->db->query(
            "SELECT i.itemtype, i.itemid, (p.pid IS NOT NULL OR d.pickid IS NOT NULL) AS found
             FROM ibl_trade_info i
             LEFT JOIN ibl_plr p ON i.itemtype = '1' AND p.pid = i.itemid
             LEFT JOIN ibl_draft_picks d ON i.itemtype = '0' AND d.pickid = i.itemid
             WHERE i.itemtype IN ('0', '1')"
        );
        $this->assertInstanceOf(\mysqli_result::class, $result);
        foreach ($result->fetch_all(MYSQLI_ASSOC) as $row) {
            $this->assertSame(
                (int) $row['found'] === 1,
                $isRealAsset->invoke($offer, (string) $row['itemtype'], (int) $row['itemid']),
                "saved item type {$row['itemtype']} id {$row['itemid']}"
            );
        }

        $this->assertFalse($isRealAsset->invoke($offer, '1', max($pids) + 1));
        $this->assertFalse($isRealAsset->invoke($offer, '0', max($pickIds) + 1));
        $this->assertFalse($isRealAsset->invoke($offer, '1', 0));
        $this->assertFalse($isRealAsset->invoke($offer, '0', 0));
    }

    public function testCashInsertThatSavesNothingLeavesNoRows(): void
    {
        $cash = $this->cashRepository('none');
        $offer = $this->makeOffer($cash);

        $result = $offer->createTradeOffer(self::tradeData());

        $this->assertRefusedWithNothingSaved($result, $cash, $offer);
    }

    /**
     * The live site has no outer transaction, so this runs the real BEGIN and
     * ROLLBACK path instead of the savepoint the harness transaction causes.
     */
    #[Group('mutation-unsafe')]
    public function testFailedOfferLeavesNoRowsWithoutAnOuterTransaction(): void
    {
        $this->db->rollback();
        $cash = $this->cashRepository('error');
        $offer = $this->makeOffer($cash);

        try {
            $result = $offer->createTradeOffer(self::tradeData());

            $this->assertRefusedWithNothingSaved($result, $cash, $offer);
        } finally {
            // Nothing rolls back for us here, so remove the offer if it survived.
            $stmt = $this->db->prepare('DELETE FROM ibl_trade_offers WHERE id = ?');
            self::assertNotFalse($stmt);
            $stmt->bind_param('i', $cash->offerId);
            $stmt->execute();
            $stmt->close();
            $this->db->begin_transaction();
        }
    }

    public function testSuccessfulOfferKeepsEveryRow(): void
    {
        $cash = $this->cashRepository('ok');
        $offer = $this->makeOffer($cash);

        $result = $offer->createTradeOffer(self::tradeData());

        $this->assertTrue($result['success']);
        $this->assertSame([1, 2, 1], $this->savedRowCounts($cash->offerId));
        $this->assertSame(1, $offer->noticeCount);
    }

    public function testEmptyOfferSavesNoRows(): void
    {
        $this->assertRefusedAsEmpty([0 => 0, 1 => 0]);
    }

    public function testOfferWithCashOnlyInAnUnsavedYearSavesNoRows(): void
    {
        $this->assertRefusedAsEmpty([0 => 500, 1 => 0]);
    }

    /** @param array<int, int> $userSendsCash */
    private function assertRefusedAsEmpty(array $userSendsCash): void
    {
        $offer = $this->makeOffer($this->cashRepository('ok'));
        $lastId = $this->countRows('SELECT COALESCE(MAX(id), 0) FROM ibl_trade_offers WHERE id > ?', 0);
        $data = self::tradeData();
        $data['check'] = [0 => null];
        $data['userSendsCash'] = $userSendsCash;

        $result = $offer->createTradeOffer($data);

        $this->assertFalse($result['success']);
        $this->assertSame(['success' => false, 'error' => TradeOffer::EMPTY_OFFER_ERROR], $result);
        $this->assertSame(0, $this->countRows('SELECT COUNT(*) FROM ibl_trade_offers WHERE id > ?', $lastId));
        $this->assertSame(0, $this->countRows('SELECT COUNT(*) FROM ibl_trade_info WHERE tradeofferid > ?', $lastId));
        $this->assertSame(0, $this->countRows('SELECT COUNT(*) FROM ibl_trade_cash WHERE trade_offer_id > ?', $lastId));
        $this->assertSame(0, $offer->noticeCount);
    }

    /** @param array<string, mixed> $result */
    private function assertRefusedWithNothingSaved(
        array $result,
        FailingTradeCashRepository $cash,
        TradeOfferSaveFailureDouble $offer,
    ): void {
        // Rows existed when the cash insert ran, so the zero counts below mean they were rolled back.
        $this->assertGreaterThan(0, $cash->offerId);
        $this->assertSame(1, $cash->itemsBefore);
        $this->assertSame(['success' => false, 'error' => TradeOffer::SAVE_FAILED_ERROR], $result);
        $this->assertSame([0, 0, 0], $this->savedRowCounts($cash->offerId));
        $this->assertSame(0, $offer->noticeCount);
    }

    /** @param 'ok'|'none'|'error' $mode */
    private function cashRepository(string $mode): FailingTradeCashRepository
    {
        $repository = new FailingTradeCashRepository($this->db);
        $repository->mode = $mode;

        return $repository;
    }

    private function makeOffer(FailingTradeCashRepository $cash): TradeOfferSaveFailureDouble
    {
        $validator = self::createStub(TradeValidator::class);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $validator->method('validateSalaryCaps')->willReturn(
            ValidationResultWithContext::success(['userPostTradeCapTotal' => 0, 'partnerPostTradeCapTotal' => 0])
        );
        $validator->method('validateRosterLimits')->willReturn(ValidationResult::success());

        return new TradeOfferSaveFailureDouble(
            $this->db,
            new \Repositories\TeamIdentityRepository($this->db),
            null, // offerRepository (real)
            null, // assetRepository (real)
            $cash,
            null, // cashConsiderationRepository (real)
            null, // season
            $validator,
            salaryCapRepository: new \Repositories\SalaryCapRepository($this->db),
        );
    }

    /** @return array{int, int, int} offer, item and cash rows saved for one offer */
    private function savedRowCounts(int $offerId): array
    {
        return [
            $this->countRows('SELECT COUNT(*) FROM ibl_trade_offers WHERE id = ?', $offerId),
            $this->countRows('SELECT COUNT(*) FROM ibl_trade_info WHERE tradeofferid = ?', $offerId),
            $this->countRows('SELECT COUNT(*) FROM ibl_trade_cash WHERE trade_offer_id = ?', $offerId),
        ];
    }

    /** @return list<int> */
    private function selectIds(string $query): array
    {
        $result = $this->db->query($query);
        self::assertInstanceOf(\mysqli_result::class, $result);

        return array_map(static fn (array $row): int => (int) $row['id'], $result->fetch_all(MYSQLI_ASSOC));
    }

    private function countRows(string $query, int $offerId): int
    {
        $stmt = $this->db->prepare($query);
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $offerId);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_row();
        $stmt->close();
        self::assertIsArray($row);
        self::assertIsInt($row[0]);

        return $row[0];
    }

    /**
     * One Metros player for the Stars, plus Metros cash in the first year.
     *
     * @return array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>}
     */
    private static function tradeData(): array
    {
        return [
            'offeringTeam' => 'Metros',
            'listeningTeam' => 'Stars',
            'switchCounter' => 1,
            'fieldsCounter' => 1,
            'check' => [0 => 'on'],
            'index' => [0 => '1'],
            'type' => [0 => '1'],
            'contract' => [0 => '0'],
            'userSendsCash' => [1 => 110, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
            'partnerSendsCash' => [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
        ];
    }
}

/**
 * Counts the notices createTradeOffer() would send.
 *
 * @phpstan-import-type TradeFormData from TradeOffer
 */
class TradeOfferSaveFailureDouble extends TradeOffer
{
    public int $noticeCount = 0;

    protected function sendTradeNotification(array $tradeData, string $tradeText, int $tradeOfferId): void
    {
        $this->noticeCount++;
    }
}

/**
 * The real cash repository, with a switch that makes its insert fail.
 */
class FailingTradeCashRepository extends TradeCashRepository
{
    /** @var 'ok'|'none'|'error' */
    public string $mode = 'ok';

    /** Offer ID the insert was asked to save for. */
    public int $offerId = 0;

    /** Item rows already saved for that offer when the insert ran. */
    public int $itemsBefore = 0;

    public function insertCashTradeOffer(int $tradeOfferId, string $sendingTeam, string $receivingTeam, int $salaryYr1, int $salaryYr2, int $salaryYr3, int $salaryYr4, int $salaryYr5, int $salaryYr6): int
    {
        $this->offerId = $tradeOfferId;
        $this->itemsBefore = count($this->fetchAll('SELECT * FROM ibl_trade_info WHERE tradeofferid = ?', 'i', $tradeOfferId));

        if ($this->mode === 'none') {
            return 0;
        }

        // No offer has ID 0, so the foreign key makes MariaDB refuse the row.
        $offerIdToWrite = $this->mode === 'error' ? 0 : $tradeOfferId;

        return parent::insertCashTradeOffer($offerIdToWrite, $sendingTeam, $receivingTeam, $salaryYr1, $salaryYr2, $salaryYr3, $salaryYr4, $salaryYr5, $salaryYr6);
    }
}
