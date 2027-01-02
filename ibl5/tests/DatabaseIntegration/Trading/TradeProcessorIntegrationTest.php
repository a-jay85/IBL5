<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\Contracts\TradeProcessorInterface;
use Trading\TradeItemType;
use Trading\TradeProcessor;

/** processTrade() commits internally — can't use DatabaseTestCase's outer-tx rollback; tearDown does manual cleanup. */
#[Group('database')]
#[Group('mutation-unsafe')]
class TradeProcessorIntegrationTest extends DatabaseTestCase
{
    private TradeProcessor $processor;

    /** @var list<int> PIDs of test-created players (for tearDown cleanup) */
    private array $createdPids = [];

    /** @var list<int> Auto-increment IDs from ibl_draft_picks (for tearDown cleanup) */
    private array $createdPickIds = [];

    /** @var list<int> Auto-increment IDs from ibl_trade_offers (for tearDown cleanup) */
    private array $createdOfferIds = [];

    protected function setUp(): void
    {
        parent::setUp();
        $this->db->commit();
        $_SERVER['SERVER_NAME'] = 'localhost';
        $commonRepository = new \Repositories\TeamIdentityRepository($this->db);
        $this->processor = new TradeProcessor($this->db, $commonRepository);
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

        foreach ($this->createdPids as $pid) {
            $this->db->query("DELETE FROM ibl_plr WHERE pid = $pid");
        }

        unset($_SERVER['SERVER_NAME']);

        try {
            $this->db->close();
        } catch (\Throwable) {
        }

        parent::tearDown();
    }

    // ── Scenario 1: Player-for-player ──────────────────────────

    public function testPlayerForPlayerTradeTransfersOwnership(): void
    {
        $pidA = 200040001;
        $pidB = 200040002;
        $this->seedPlayer($pidA, 'Trade Test A', 1, 'PG');
        $this->seedPlayer($pidB, 'Trade Test B', 2, 'SF');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);

        $result = $this->processor->processTrade($offerId);

        self::assertTrue($result['success']);
        self::assertSame(2, $this->getPlayerTeamId($pidA));
        self::assertSame(1, $this->getPlayerTeamId($pidB));
    }

    // ── Scenario 2: Player-for-pick ────────────────────────────

    public function testPlayerForPickTradeTransfersPickOwnership(): void
    {
        $pid = 200040003;
        $this->seedPlayer($pid, 'Trade Test C', 1, 'SG');
        $pickId = $this->seedPick(2, 'Stars', 2, 'Stars', 2028, 1);

        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pickId, 'type' => TradeItemType::DraftPick->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);

        $result = $this->processor->processTrade($offerId);

        self::assertTrue($result['success']);
        self::assertSame(2, $this->getPlayerTeamId($pid));
        self::assertSame(1, $this->getPickOwnerTeamId($pickId));
    }

    public function testPlayerLegToUnknownTeamLeavesPlayerWithSender(): void
    {
        $pid = 200040003;
        $this->seedPlayer($pid, 'Trade Test C', 1, 'SG');
        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Renamed Away'],
        ]);

        $result = $this->processor->processTrade($offerId);

        self::assertSame(['success' => false, 'error' => TradeProcessorInterface::ASSET_NOT_OWNED_ERROR], $result);
        self::assertSame(1, $this->getPlayerTeamId($pid));
    }

    public function testPickLegToUnknownTeamLeavesPickWithOwner(): void
    {
        $pickId = $this->seedPick(2, 'Stars', 2, 'Stars', 2028, 1);
        $offerId = $this->seedPendingTrade([
            ['id' => $pickId, 'type' => TradeItemType::DraftPick->value, 'from' => 'Stars', 'to' => 'Renamed Away'],
        ]);

        $result = $this->processor->processTrade($offerId);

        self::assertSame(['success' => false, 'error' => TradeProcessorInterface::ASSET_NOT_OWNED_ERROR], $result);
        self::assertSame(2, $this->getPickOwnerTeamId($pickId));
    }

    // ── Scenario 2b: Offseason phases write immediately (no deferred replay) ──

    public function testPlayerTradeDuringFreeAgencyPhaseWritesTeamIdImmediately(): void
    {
        $processor = $this->processorInPhase('Free Agency');
        $pidA = 200040011;
        $pidB = 200040012;
        $this->seedPlayer($pidA, 'Trade Test FA-A', 1, 'PG');
        $this->seedPlayer($pidB, 'Trade Test FA-B', 2, 'SF');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);

        $result = $processor->processTrade($offerId);

        self::assertTrue($result['success']);
        self::assertSame(2, $this->getPlayerTeamId($pidA));
        self::assertSame(1, $this->getPlayerTeamId($pidB));
    }

    public function testPickTradeDuringPlayoffsPhaseWritesPickOwnerImmediately(): void
    {
        $processor = $this->processorInPhase('Playoffs');
        $pid = 200040013;
        $this->seedPlayer($pid, 'Trade Test PO-C', 1, 'SG');
        $pickId = $this->seedPick(2, 'Stars', 2, 'Stars', 2029, 2);

        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pickId, 'type' => TradeItemType::DraftPick->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);

        $result = $processor->processTrade($offerId);

        self::assertTrue($result['success']);
        self::assertSame(2, $this->getPlayerTeamId($pid));
        self::assertSame(1, $this->getPickOwnerTeamId($pickId));
    }

    /** Build a processor whose Season reports the given phase; asserts the phase advances contract years. */
    private function processorInPhase(string $phase): TradeProcessor
    {
        $season = new \Season\Season($this->db);
        $season->phase = $phase;
        self::assertTrue($season->advancesContractYears(), "Phase '$phase' must advance contract years");
        $commonRepository = new \Repositories\TeamIdentityRepository($this->db);
        return new TradeProcessor($this->db, $commonRepository, season: $season);
    }

    // ── Scenario 3: Cash consideration ─────────────────────────

    public function testCashConsiderationCreatesPairedRecords(): void
    {
        $pidA = 200040004;
        $pidB = 200040005;
        $this->seedPlayer($pidA, 'Trade Test D', 1, 'C');
        $this->seedPlayer($pidB, 'Trade Test E', 2, 'PF');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
            ['id' => 0, 'type' => TradeItemType::Cash->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);

        $this->insertTradeCashRow($offerId, 'Metros', 'Stars', [
            'salary_yr1' => 200,
            'salary_yr2' => 200,
        ]);

        $result = $this->processor->processTrade($offerId);

        self::assertTrue($result['success']);

        $stmt = $this->db->prepare(
            "SELECT teamid, label, salary_yr1 FROM ibl_cash_considerations WHERE label LIKE 'Cash to Stars' OR label LIKE 'Cash from Metros'"
        );
        $stmt->execute();
        $rows = $stmt->get_result()->fetch_all(MYSQLI_ASSOC);
        $stmt->close();

        self::assertCount(2, $rows);

        $positive = array_values(array_filter($rows, static fn (array $r): bool => $r['salary_yr1'] > 0));
        $negative = array_values(array_filter($rows, static fn (array $r): bool => $r['salary_yr1'] < 0));

        self::assertCount(1, $positive);
        self::assertCount(1, $negative);
        self::assertSame(200, $positive[0]['salary_yr1']);
        self::assertSame(-200, $negative[0]['salary_yr1']);
    }

    // ── Scenario 4: Invalid offer ID ───────────────────────────

    public function testInvalidOfferIdReturnsError(): void
    {
        $result = $this->processor->processTrade(999999);

        self::assertFalse($result['success']);
        self::assertArrayHasKey('error', $result);
    }

    public function testReprocessingCompletedTradeIsRejectedWithoutSecondNewsStory(): void
    {
        $pidA = 200040091;
        $pidB = 200040092;
        $this->seedPlayer($pidA, 'Reaccept Test A', 1, 'PG');
        $this->seedPlayer($pidB, 'Reaccept Test B', 2, 'SF');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);

        $storiesBefore = $this->countNewsStories();
        $first = $this->processor->processTrade($offerId);

        self::assertTrue($first['success']);
        self::assertSame($storiesBefore + 1, $this->countNewsStories());

        $storiesAfterFirst = $this->countNewsStories();
        $second = $this->processor->processTrade($offerId);

        self::assertFalse($second['success']);
        self::assertSame(TradeProcessorInterface::NO_TRADE_DATA_ERROR, $second['error'] ?? null);
        self::assertSame($storiesAfterFirst, $this->countNewsStories());
        self::assertSame(2, $this->getPlayerTeamId($pidA));
        self::assertSame(1, $this->getPlayerTeamId($pidB));
    }

    public function testAcceptedTradeKeepsItsRowsMarkedCompleted(): void
    {
        $pidA = 200040093;
        $pidB = 200040094;
        $this->seedPlayer($pidA, 'Keep Rows Test A', 1, 'PG');
        $this->seedPlayer($pidB, 'Keep Rows Test B', 2, 'SF');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);

        self::assertTrue($this->processor->processTrade($offerId)['success']);

        // The .trn export reads these rows. Deleting the parent offer cascades to them.
        $setting = $this->db->query("SELECT setting_value FROM ibl_settings WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'");
        self::assertInstanceOf(\mysqli_result::class, $setting);
        $settingRow = $setting->fetch_assoc();
        self::assertIsArray($settingRow);
        $year = (int) $settingRow['setting_value'];
        self::assertGreaterThan(0, $year);

        $result = $this->db->query("SELECT approval, season_ending_year FROM ibl_trade_info WHERE tradeofferid = $offerId");
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = ['approval' => 'completed', 'season_ending_year' => $year];
        self::assertSame([$row, $row], $result->fetch_all(MYSQLI_ASSOC));
    }

    // ── Scenario 5: Multi-asset trade ──────────────────────────

    public function testMultiAssetTradeTransfersAllAssets(): void
    {
        $pidA = 200040006;
        $pidB = 200040007;
        $pidC = 200040008;
        $this->seedPlayer($pidA, 'Multi Test A', 1, 'PG');
        $this->seedPlayer($pidB, 'Multi Test B', 2, 'SG');
        $this->seedPlayer($pidC, 'Multi Test C', 2, 'C');
        $pickId = $this->seedPick(1, 'Metros', 1, 'Metros', 2029, 1);

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pickId, 'type' => TradeItemType::DraftPick->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
            ['id' => $pidC, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);

        $result = $this->processor->processTrade($offerId);

        self::assertTrue($result['success']);
        self::assertSame(2, $this->getPlayerTeamId($pidA));
        self::assertSame(2, $this->getPickOwnerTeamId($pickId));
        self::assertSame(1, $this->getPlayerTeamId($pidB));
        self::assertSame(1, $this->getPlayerTeamId($pidC));
        self::assertStringContainsString('Multi Test A', $result['storytext']);
        self::assertStringContainsString('Multi Test B', $result['storytext']);
    }

    // ── Scenario 6: 3-team trade (happy path) ──────────────────

    public function testThreeTeamTradeTransfersAllPlayersAroundTheCycle(): void
    {
        // Metros(1) -> Stars(2) -> Cougars(3) -> Metros(1): a three-team cycle.
        $pidA = 200040020;
        $pidB = 200040021;
        $pidC = 200040022;
        $this->seedPlayer($pidA, 'ThreeTeam A', 1, 'PG');
        $this->seedPlayer($pidB, 'ThreeTeam B', 2, 'SF');
        $this->seedPlayer($pidC, 'ThreeTeam C', 3, 'C');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Cougars'],
            ['id' => $pidC, 'type' => TradeItemType::Player->value, 'from' => 'Cougars', 'to' => 'Metros'],
        ]);

        $result = $this->processor->processTrade($offerId);

        self::assertTrue($result['success']);
        self::assertSame(2, $this->getPlayerTeamId($pidA));
        self::assertSame(3, $this->getPlayerTeamId($pidB));
        self::assertSame(1, $this->getPlayerTeamId($pidC));
        // 3-party trades use the joinPartyNames "A, B and C" story title.
        self::assertStringContainsString('Metros, Stars and Cougars make a trade.', $result['storytitle']);
    }

    // ── Scenario 7: 3-team atomic rollback ─────────────────────

    public function testThreeTeamTradeRollsBackAllTransfersOnMidExecutionFailure(): void
    {
        $pidA = 200040030;
        $pidB = 200040031;
        $pidC = 200040032;
        $this->seedPlayer($pidA, 'Rollback A', 1, 'PG');
        $this->seedPlayer($pidB, 'Rollback B', 2, 'SF');
        $this->seedPlayer($pidC, 'Rollback C', 3, 'C');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Cougars'],
            ['id' => $pidC, 'type' => TradeItemType::Player->value, 'from' => 'Cougars', 'to' => 'Metros'],
        ]);

        // Asset repository that performs the FIRST real player transfer (committed
        // to the open transaction) then throws on the SECOND — a genuine
        // mid-execution failure. ibl_plr.teamid carries no FK, so a bad-team UPDATE
        // would not throw on its own; this injected double is the deterministic,
        // schema-independent trigger. Anonymous class kept inline (typed helper
        // returns would erase the subclass type for PHPStan).
        $throwingAsset = new class ($this->db) extends \Trading\TradeAssetRepository {
            public int $playerUpdateCalls = 0;

            public function updatePlayerTeam(int $playerId, int $teamId, int $fromTeamId, bool $contractYearsAdvanced): int
            {
                $this->playerUpdateCalls++;
                if ($this->playerUpdateCalls >= 2) {
                    throw new \RuntimeException('forced mid-trade failure');
                }
                return parent::updatePlayerTeam($playerId, $teamId, $fromTeamId, $contractYearsAdvanced);
            }
        };

        $commonRepository = new \Repositories\TeamIdentityRepository($this->db);
        $processor = new TradeProcessor($this->db, $commonRepository, null, $throwingAsset);

        $threw = false;
        try {
            $processor->processTrade($offerId);
        } catch (\RuntimeException $e) {
            $threw = true;
            self::assertStringContainsString('forced mid-trade failure', $e->getMessage());
        }

        self::assertTrue($threw, 'processTrade should rethrow the mid-execution failure');

        // Every player must remain on its ORIGINAL team — the first (real) transfer
        // was rolled back along with everything else.
        self::assertSame(1, $this->getPlayerTeamId($pidA));
        self::assertSame(2, $this->getPlayerTeamId($pidB));
        self::assertSame(3, $this->getPlayerTeamId($pidC));

        // The offer itself must survive (not marked completed / deleted).
        self::assertNotSame([], $this->offerRowsFor($offerId));
    }

    // ── Scenario 8: stale offers cannot take an asset from a third team ──

    public function testStalePickOfferCannotTakePickFromThirdTeam(): void
    {
        $pickId = $this->seedPick(1, 'Metros', 1, 'Metros', 2030, 1);
        $offerB = $this->seedPendingTrade([
            ['id' => $pickId, 'type' => TradeItemType::DraftPick->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);
        $offerC = $this->seedPendingTrade([
            ['id' => $pickId, 'type' => TradeItemType::DraftPick->value, 'from' => 'Metros', 'to' => 'Cougars'],
        ]);

        self::assertTrue($this->processor->processTrade($offerC)['success']);
        self::assertSame(3, $this->getPickOwnerTeamId($pickId));
        $storiesAfterC = $this->countNewsStories();

        $result = $this->processor->processTrade($offerB);

        self::assertSame(3, $this->getPickOwnerTeamId($pickId));
        self::assertFalse($result['success']);
        self::assertSame(TradeProcessorInterface::ASSET_NOT_OWNED_ERROR, $result['error'] ?? null);
        self::assertNotSame([], $this->offerRowsFor($offerB));
        self::assertSame($storiesAfterC, $this->countNewsStories());
    }

    public function testStalePlayerOfferCannotTakePlayerFromThirdTeam(): void
    {
        $pid = 200043501;
        $this->seedPlayer($pid, 'Stale Test A', 1, 'PG');
        $offerB = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);
        $offerC = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Cougars'],
        ]);

        self::assertTrue($this->processor->processTrade($offerC)['success']);
        self::assertSame(3, $this->getPlayerTeamId($pid));
        $storiesAfterC = $this->countNewsStories();

        $result = $this->processor->processTrade($offerB);

        self::assertSame(3, $this->getPlayerTeamId($pid));
        self::assertFalse($result['success']);
        self::assertSame(TradeProcessorInterface::ASSET_NOT_OWNED_ERROR, $result['error'] ?? null);
        self::assertNotSame([], $this->offerRowsFor($offerB));
        self::assertSame($storiesAfterC, $this->countNewsStories());
    }

    public function testStaleLegRollsBackEarlierLegsOfSameOffer(): void
    {
        $pidA = 200043501;
        $pidB = 200043502;
        $this->seedPlayer($pidA, 'Stale Test A', 1, 'PG');
        $this->seedPlayer($pidB, 'Stale Test B', 2, 'SG');
        $offerC = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Cougars'],
        ]);
        $offerB = $this->seedPendingTrade([
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);

        self::assertTrue($this->processor->processTrade($offerC)['success']);

        $result = $this->processor->processTrade($offerB);

        self::assertSame(2, $this->getPlayerTeamId($pidB));
        self::assertSame(3, $this->getPlayerTeamId($pidA));
        self::assertFalse($result['success']);
        self::assertSame(TradeProcessorInterface::ASSET_NOT_OWNED_ERROR, $result['error'] ?? null);
    }

    // ── Scenario 9: players waived after the offer was made ──

    public function testPlayerWaivedAfterOfferCannotBeTraded(): void
    {
        $pidX = 200043501;
        $pidY = 200043502;
        $this->seedPlayer($pidX, 'Waived Test X', 1, 'PG');
        $this->seedPlayer($pidY, 'Waived Test Y', 2, 'SG');
        $offerId = $this->seedPendingTrade([
            ['id' => $pidY, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
            ['id' => $pidX, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);
        $this->setPlayerOrdinal($pidX, 1000);
        $storiesBefore = $this->countNewsStories();

        $result = $this->processor->processTrade($offerId);

        self::assertSame(1, $this->getPlayerTeamId($pidX));
        self::assertSame(2, $this->getPlayerTeamId($pidY));
        self::assertFalse($result['success']);
        self::assertSame(TradeProcessorInterface::ASSET_NOT_OWNED_ERROR, $result['error'] ?? null);
        self::assertCount(2, $this->offerRowsFor($offerId));
        self::assertSame($storiesBefore, $this->countNewsStories());
    }

    public function testPlayerJustPastWaiversOrdinalCannotBeTraded(): void
    {
        $pid = 200043501;
        $this->seedPlayer($pid, 'Waived Test X', 1, 'PG');
        $this->setPlayerOrdinal($pid, 961);
        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);

        $result = $this->processor->processTrade($offerId);

        self::assertFalse($result['success']);
        self::assertSame(1, $this->getPlayerTeamId($pid));
    }

    public function testPlayerAtWaiversOrdinalBoundaryStillTrades(): void
    {
        $pid = 200043501;
        $this->seedPlayer($pid, 'Boundary Test', 1, 'PG');
        $this->setPlayerOrdinal($pid, 960);
        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);

        self::assertTrue($this->processor->processTrade($offerId)['success']);
        self::assertSame(2, $this->getPlayerTeamId($pid));
    }

    public function testRosteredPlayerWithZeroContractYearStillTrades(): void
    {
        $pid = 200043501;
        $this->insertTestPlayer($pid, 'Zero Cy Test', [
            'teamid' => 1,
            'pos' => 'PG',
            'cy' => 0,
            'cyt' => 3,
            'salary_yr1' => 1500,
        ]);
        $this->createdPids[] = $pid;
        $this->setPlayerOrdinal($pid, 1);
        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);

        self::assertTrue($this->processor->processTrade($offerId)['success']);
        self::assertSame(2, $this->getPlayerTeamId($pid));
    }

    public function testWaivedPlayerCannotChangeTeams(): void
    {
        $pidA = 200043501;
        $pidB = 200043502;
        $this->seedPlayer($pidA, 'Waived Test A', 1, 'PG');
        $this->seedPlayer($pidB, 'Waived Test B', 2, 'SG');
        $offer = $this->seedPendingTrade([
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);
        $this->setOrdinal($pidA, \League\JsbConstants::WAIVERS_ORDINAL + 1);

        $result = $this->processor->processTrade($offer);

        self::assertFalse($result['success']);
        self::assertSame(TradeProcessorInterface::ASSET_NOT_OWNED_ERROR, $result['error'] ?? null);
        self::assertSame(1, $this->getPlayerTeamId($pidA));
        self::assertSame(2, $this->getPlayerTeamId($pidB));
    }

    public function testPlayerAtTheWaiverLineStillMoves(): void
    {
        $pid = 200043501;
        $this->seedPlayer($pid, 'Waived Test A', 1, 'PG');
        $offer = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);
        $this->setOrdinal($pid, \League\JsbConstants::WAIVERS_ORDINAL);

        self::assertTrue($this->processor->processTrade($offer)['success']);
        self::assertSame(2, $this->getPlayerTeamId($pid));
    }

    public function testPlayerWithNoOrdinalCountsAsActiveAndMoves(): void
    {
        $pid = 200043501;
        $this->seedPlayer($pid, 'Waived Test A', 1, 'PG');
        $offer = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);
        $this->db->query("UPDATE ibl_plr SET ordinal = NULL WHERE pid = {$pid}");

        self::assertTrue($this->processor->processTrade($offer)['success']);
        self::assertSame(2, $this->getPlayerTeamId($pid));
    }

    public function testMissingCashRowRollsBackThePlayerLegAndKeepsTheOffer(): void
    {
        $pid = 200040071;
        $this->seedPlayer($pid, 'Trade Test Cash', 1, 'C');
        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => 0, 'type' => TradeItemType::Cash->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);
        $rowsBefore = $this->offerRowsFor($offerId);
        $storiesBefore = $this->countNewsStories();

        $result = $this->processor->processTrade($offerId);

        self::assertFalse($result['success']);
        self::assertSame(TradeProcessorInterface::CASH_NOT_RECORDED_ERROR, $result['error'] ?? null);
        self::assertSame(1, $this->getPlayerTeamId($pid));
        self::assertSame($rowsBefore, $this->offerRowsFor($offerId));
        self::assertSame($storiesBefore, $this->countNewsStories());
    }

    // ── Scenario 10: players the offer form would no longer list ──

    public function testRetiredPlayerCannotBeTraded(): void
    {
        $pidX = 200043501;
        $pidY = 200043502;
        $this->seedPlayer($pidX, 'Retired Test X', 1, 'PG');
        $this->seedPlayer($pidY, 'Retired Test Y', 2, 'SG');
        $offerId = $this->seedPendingTrade([
            ['id' => $pidY, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
            ['id' => $pidX, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);
        (new \JsbParser\Repositories\RetRepository($this->db))->markPlayerRetired($pidX);

        $result = $this->processor->processTrade($offerId);

        self::assertFalse($result['success']);
        self::assertSame(TradeProcessorInterface::ASSET_NOT_OWNED_ERROR, $result['error'] ?? null);
        self::assertSame(1, $this->getPlayerTeamId($pidX));
        self::assertSame(2, $this->getPlayerTeamId($pidY));
    }

    public function testPlayerWithAnExpiredContractCannotBeTradedInTheOffseason(): void
    {
        $processor = $this->processorInPhase('Free Agency');
        $pidX = 200043501;
        $pidY = 200043502;
        $this->seedPlayer($pidY, 'Expiring Test Y', 2, 'SG');
        $this->insertTestPlayer($pidX, 'Expiring Test X', ['teamid' => 1, 'cy' => 1, 'salary_yr1' => 1500, 'salary_yr2' => 0]);
        $this->createdPids[] = $pidX;
        $offerId = $this->seedPendingTrade([
            ['id' => $pidY, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
            ['id' => $pidX, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);

        $result = $processor->processTrade($offerId);

        self::assertSame(TradeProcessorInterface::ASSET_NOT_OWNED_ERROR, $result['error'] ?? null);
        self::assertSame(1, $this->getPlayerTeamId($pidX));
        self::assertSame(2, $this->getPlayerTeamId($pidY));
    }

    // ── Scenario 11: the accept UPDATE itself refuses a waived player ──

    public function testAcceptUpdateMatchesNoRowForAWaivedPlayer(): void
    {
        $pid = 200043501;
        $this->seedPlayer($pid, 'Waived Update Test', 1, 'PG');
        $this->setOrdinal($pid, \League\JsbConstants::WAIVERS_ORDINAL + 1);
        $repository = new \Trading\TradeAssetRepository($this->db);

        self::assertSame(0, $repository->updatePlayerTeam($pid, 2, 1, false));
        self::assertSame(1, $this->getPlayerTeamId($pid));

        // Same call succeeds once only the ordinal changes, so the ordinal is what refused it.
        $this->setOrdinal($pid, \League\JsbConstants::WAIVERS_ORDINAL);

        self::assertSame(1, $repository->updatePlayerTeam($pid, 2, 1, false));
        self::assertSame(2, $this->getPlayerTeamId($pid));
    }

    // ── Helpers ─────────────────────────────────────────────────

    /** @return list<array<string, mixed>> */
    private function offerRowsFor(int $offerId): array
    {
        $stmt = $this->db->prepare("SELECT itemid FROM ibl_trade_info WHERE tradeofferid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $offerId);
        $stmt->execute();
        $rows = $stmt->get_result()->fetch_all(MYSQLI_ASSOC);
        $stmt->close();
        return $rows;
    }

    private function seedPlayer(int $pid, string $name, int $teamId, string $pos): void
    {
        $this->insertTestPlayer($pid, $name, [
            'teamid' => $teamId,
            'pos' => $pos,
            'cy' => 1,
            'cyt' => 3,
            'salary_yr1' => 1500,
            'salary_yr2' => 1600,
        ]);
        $this->createdPids[] = $pid;
    }

    private function seedPick(int $ownerTid, string $ownerName, int $teampickTid, string $teampickName, int $year, int $round): int
    {
        $id = $this->insertDraftPickRow($ownerTid, $teampickTid, $year, $round, [
            'ownerofpick' => $ownerName,
            'teampick' => $teampickName,
        ]);
        $this->createdPickIds[] = $id;
        return $id;
    }

    /** @param list<array{id: int, type: string, from: string, to: string}> $items */
    private function seedPendingTrade(array $items): int
    {
        $offerId = $this->insertTradeOfferRow();
        $this->createdOfferIds[] = $offerId;

        foreach ($items as $item) {
            $this->insertTradeInfoRow($offerId, $item['id'], $item['type'], $item['from'], $item['to']);
        }

        return $offerId;
    }

    private function setPlayerOrdinal(int $pid, int $ordinal): void
    {
        $stmt = $this->db->prepare("UPDATE ibl_plr SET ordinal = ? WHERE pid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('ii', $ordinal, $pid);
        $stmt->execute();
        $stmt->close();
    }

    private function setOrdinal(int $pid, int $ordinal): void
    {
        $stmt = $this->db->prepare("UPDATE ibl_plr SET ordinal = ? WHERE pid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('ii', $ordinal, $pid);
        $stmt->execute();
        $stmt->close();
    }

    private function countNewsStories(): int
    {
        $result = $this->db->query('SELECT COUNT(*) FROM nuke_stories');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_row();
        return (int) ($row[0] ?? 0);
    }

    private function getPlayerTeamId(int $pid): int
    {
        $stmt = $this->db->prepare("SELECT teamid FROM ibl_plr WHERE pid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        return $row !== null ? (int) $row['teamid'] : -1;
    }

    private function getPickOwnerTeamId(int $pickId): int
    {
        $stmt = $this->db->prepare("SELECT owner_teamid FROM ibl_draft_picks WHERE pickid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pickId);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        return $row !== null ? (int) $row['owner_teamid'] : -1;
    }
}
