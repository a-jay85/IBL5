<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use League\JsbConstants;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\TradeAssetRepository;
use Trading\TradeItemType;
use Trading\TradeOfferRepository;
use Trading\TradeProcessor;
use Trading\UnsendableTradeOfferFinder;

/**
 * One case list, two readers: TradeProcessor (Accept) and UnsendableTradeOfferFinder
 * must agree on which offers can still be carried out.
 *
 * processTrade() commits internally, so tearDown does manual cleanup.
 */
#[Group('database')]
#[Group('mutation-unsafe')]
class UnsendableTradeOfferAgreementTest extends DatabaseTestCase
{
    private const PID = 200040701;

    /** @var list<int> */
    private array $createdPickIds = [];

    /** @var list<int> */
    private array $createdOfferIds = [];

    protected function setUp(): void
    {
        parent::setUp();
        $this->db->commit();
        $_SERVER['SERVER_NAME'] = 'localhost';
    }

    protected function tearDown(): void
    {
        if (!isset($this->db)) {
            parent::tearDown();
            return;
        }

        $this->db->query("DELETE FROM ibl_cash_considerations WHERE label LIKE 'Cash to%' OR label LIKE 'Cash from%'");
        $this->db->query("DELETE FROM nuke_stories WHERE sid > 2");

        foreach ($this->createdOfferIds as $offerId) {
            $this->db->query("DELETE FROM ibl_trade_info WHERE tradeofferid = $offerId");
            $this->db->query("DELETE FROM ibl_trade_cash WHERE trade_offer_id = $offerId");
            $this->db->query("DELETE FROM ibl_trade_offers WHERE id = $offerId");
        }
        foreach ($this->createdPickIds as $pickId) {
            $this->db->query("DELETE FROM ibl_draft_picks WHERE pickid = $pickId");
        }
        $this->db->query('DELETE FROM ibl_plr WHERE pid = ' . self::PID);

        unset($_SERVER['SERVER_NAME']);

        try {
            $this->db->close();
        } catch (\Throwable) {
        }

        parent::tearDown();
    }

    /**
     * @return array<string, array{0: \Closure(self): int, 1: bool}> setup closure returning the offer id, and whether Accept succeeds
     */
    public static function ownershipCases(): array
    {
        return [
            'player still on the sender' => [static fn (self $t): int => $t->playerOffer(1), true],
            'player moved to a third team' => [static fn (self $t): int => $t->playerOffer(3), false],
            'player released to free agency' => [static fn (self $t): int => $t->playerOffer(0), false],
            'player row missing' => [static fn (self $t): int => $t->offer(self::PID, TradeItemType::Player->value), false],
            'waived player still on the sender' => [static fn (self $t): int => $t->playerOffer(1, JsbConstants::WAIVERS_ORDINAL + 1), false],
            'pick still owned by the sender' => [static fn (self $t): int => $t->pickOffer(1, 'Metros'), true],
            'pick owned by a third team' => [static fn (self $t): int => $t->pickOffer(3, 'Cougars'), false],
            'pick row missing' => [static fn (self $t): int => $t->offer(999999999, TradeItemType::DraftPick->value), false],
            'sender name matches no team' => [static fn (self $t): int => $t->playerOffer(1, 1, 'Renamed Away'), false],
            'offer holding cash only' => [static fn (self $t): int => $t->cashOffer(), true],
        ];
    }

    /**
     * @param \Closure(self): int $arrange
     */
    #[DataProvider('ownershipCases')]
    public function testAcceptVerdictPerOwnershipCase(\Closure $arrange, bool $acceptSucceeds): void
    {
        $offerId = $arrange($this);
        $processor = new TradeProcessor($this->db, new \Repositories\TeamIdentityRepository($this->db));

        self::assertSame($acceptSucceeds, $processor->processTrade($offerId)['success']);
    }

    /**
     * @param \Closure(self): int $arrange
     */
    #[DataProvider('ownershipCases')]
    public function testDetectorMatchesAcceptVerdict(\Closure $arrange, bool $acceptSucceeds): void
    {
        $offerId = $arrange($this);
        $finder = new UnsendableTradeOfferFinder(
            new TradeOfferRepository($this->db),
            new TradeAssetRepository($this->db),
            new \Repositories\TeamIdentityRepository($this->db),
        );

        $deadIds = array_column($finder->find()['dead'], 'offerId');

        self::assertSame(!$acceptSucceeds, in_array($offerId, $deadIds, true));
    }

    private function playerOffer(int $teamId, int $ordinal = 1, string $from = 'Metros'): int
    {
        $this->insertTestPlayer(self::PID, 'Agreement Player', ['teamid' => $teamId, 'ordinal' => $ordinal]);

        return $this->offer(self::PID, TradeItemType::Player->value, $from);
    }

    private function pickOffer(int $ownerTeamId, string $ownerName): int
    {
        $pickId = $this->insertDraftPickRow($ownerTeamId, 1, 2031, 1, [
            'ownerofpick' => $ownerName,
            'teampick' => 'Metros',
        ]);
        $this->createdPickIds[] = $pickId;

        return $this->offer($pickId, TradeItemType::DraftPick->value);
    }

    private function cashOffer(): int
    {
        $offerId = $this->offer(0, TradeItemType::Cash->value);
        $this->insertTradeCashRow($offerId, 'Metros', 'Stars', ['salary_yr1' => 200, 'salary_yr2' => 200]);

        return $offerId;
    }

    private function offer(int $itemId, string $itemType, string $from = 'Metros'): int
    {
        $offerId = $this->insertTradeOfferRow();
        $this->createdOfferIds[] = $offerId;
        $this->insertTradeInfoRow($offerId, $itemId, $itemType, $from, 'Stars');

        return $offerId;
    }
}
