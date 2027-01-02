<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use Api\Controller\TradeAcceptController;
use Api\Repository\ApiKeyRepository;
use Api\Response\JsonResponder;
use League\League;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\Contracts\TradeProcessorInterface;
use Trading\TradeCashRepository;
use Trading\TradeExecutionService;
use Trading\TradeItemType;
use Trading\TradeOfferRepository;
use Trading\TradeProcessor;
use Trading\TradeValidator;
use Repositories\SalaryCapRepository;
use Repositories\TeamIdentityRepository;
use Season\Season;

/**
 * End-to-end (real-wiring) proof of the accept path's NEW behavior: cap/roster
 * validation now runs before execution. Guards the highest-risk regression —
 * a legitimate 2-team trade that executed fine before must still pass the new
 * validation — and proves the IDOR gate rejects a non-party GM against the real
 * schema/view (vw_current_salary). processTrade commits internally, so this
 * uses manual tearDown cleanup like TradeProcessorIntegrationTest.
 */
#[Group('database')]
#[Group('mutation-unsafe')]
class TradeExecutionServiceIntegrationTest extends DatabaseTestCase
{
    private const GM_DISCORD_ID = '123456789012345678';

    private TradeExecutionService $service;

    /** @var list<int> */
    private array $createdPids = [];
    /** @var list<int> */
    private array $createdOfferIds = [];
    /** @var list<int> */
    private array $createdPickIds = [];

    protected function setUp(): void
    {
        parent::setUp();
        $this->db->commit();
        $_SERVER['SERVER_NAME'] = 'localhost';

        $teamIdentity = new TeamIdentityRepository($this->db);
        $offerRepo = new TradeOfferRepository($this->db);
        $processor = new TradeProcessor($this->db, $teamIdentity);
        $validator = new TradeValidator($this->db);
        $salaryCap = new SalaryCapRepository($this->db);
        $cashRepo = new TradeCashRepository($this->db);
        $season = new Season($this->db);

        $this->service = new TradeExecutionService(
            $offerRepo,
            $processor,
            $validator,
            $salaryCap,
            $teamIdentity,
            $cashRepo,
            $season,
            \Trading\TradeAutoRejectService::fromDb($this->db, $teamIdentity),
        );
    }

    protected function tearDown(): void
    {
        if (!isset($this->db)) {
            parent::tearDown();
            return;
        }

        $this->db->query("DELETE FROM nuke_stories WHERE sid > 2");

        foreach ($this->createdOfferIds as $offerId) {
            $this->db->query("DELETE FROM ibl_trade_notes WHERE tradeofferid = $offerId");
            $this->db->query("DELETE FROM ibl_cash_considerations WHERE trade_offer_id = $offerId");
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

        unset($_SERVER['SERVER_NAME'], $_SERVER['HTTP_X_API_KEY']);

        try {
            $this->db->close();
        } catch (\Throwable) {
        }

        parent::tearDown();
    }

    /**
     * Matrix #15 — a legitimate party GM's 1-on-1 accept still succeeds end to
     * end through the new validate-then-execute path. The swap is cap- and
     * roster-neutral (equal-salary players, one-for-one), so it passes for any
     * cap-legal seed roster.
     */
    public function testValidTwoTeamAcceptExecutesThroughValidation(): void
    {
        $pidA = 200040050;
        $pidB = 200040051;
        $this->seedEqualSalaryPlayer($pidA, 'Exec A', 1, 'PG');
        $this->seedEqualSalaryPlayer($pidB, 'Exec B', 2, 'SG');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);

        $result = $this->service->validateAndExecute($offerId, 'Metros');

        self::assertTrue($result['success'], 'cap/roster-neutral 1-for-1 swap must pass accept-time validation');
        self::assertSame(2, $this->getPlayerTeamId($pidA));
        self::assertSame(1, $this->getPlayerTeamId($pidB));
    }

    /** Metros sends a signing at contract year 0. His year 1 salary puts Stars over the cap. */
    public function testAcceptCountsASentContractYearZeroPlayerInSeason(): void
    {
        $pid = 200040064;
        $room = League::HARD_CAP_MAX - (new SalaryCapRepository($this->db))->getTeamTotalSalary('Stars');
        $this->seedEqualSalaryPlayer($pid, 'Year Zero', 1, 'PG');
        $this->setSalaryInEveryYear($pid, $room + 1);
        $this->setContractYearZero($pid);
        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ], 'Stars');

        $result = $this->buildServiceWithPhase('Regular Season')->validateAndExecute($offerId, 'Stars');

        self::assertFalse($result['success']);
        self::assertStringContainsString('Stars over the hard cap', implode("\n", $result['errors'] ?? []));
        self::assertSame(1, $this->getPlayerTeamId($pid));
    }

    /** Stars already holds a signing at contract year 0 that fills its cap. */
    public function testAcceptCountsARosteredContractYearZeroPlayerInSeason(): void
    {
        $sentPid = 200040065;
        $rosteredPid = 200040066;
        $room = League::HARD_CAP_MAX - (new SalaryCapRepository($this->db))->getTeamTotalSalary('Stars');
        $this->seedEqualSalaryPlayer($rosteredPid, 'Year Zero', 2, 'PG');
        $this->setSalaryInEveryYear($rosteredPid, $room);
        $this->setContractYearZero($rosteredPid);
        $this->seedEqualSalaryPlayer($sentPid, 'Sent', 1, 'SG');
        $offerId = $this->seedPendingTrade([
            ['id' => $sentPid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
        ], 'Stars');

        $result = $this->buildServiceWithPhase('Regular Season')->validateAndExecute($offerId, 'Stars');

        self::assertFalse($result['success']);
        self::assertStringContainsString('Stars over the hard cap', implode("\n", $result['errors'] ?? []));
        self::assertSame(1, $this->getPlayerTeamId($sentPid));
    }

    /** The offering team was renamed after it made the offer, so its old name matches no team. */
    public function testAcceptNamingARenamedTeamMovesNothingAndCallsTheOfferOff(): void
    {
        $pid = 200040050;
        $this->seedEqualSalaryPlayer($pid, 'Exec A', 1, 'PG');
        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Renamed Away'],
        ]);

        $result = $this->service->validateAndExecute($offerId, 'Metros');

        self::assertSame(TradeExecutionService::OFFER_AUTO_REJECTED_ERROR, $result['error'] ?? null);
        self::assertStringContainsString('no team named Renamed Away', $result['notice'] ?? '');
        self::assertSame(1, $this->getPlayerTeamId($pid));
        self::assertSame([], (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId));
        self::assertStringContainsString('no team named Renamed Away', $this->noteFor($offerId, 1)['note']);
    }

    /**
     * The offer is legal when sent. A later signing fills the receiving team's cap,
     * so the Discord accept must refuse it on the salary basis of the season phase.
     */
    #[DataProvider('salaryBasisProvider')]
    public function testDiscordAcceptRefusesTradeThatALaterSigningPutsOverCap(bool $offseason): void
    {
        $pidA = 200040061;
        $pidB = 200040062;
        $pidC = 200040063;
        $salaryCap = new SalaryCapRepository($this->db);
        $this->seedEqualSalaryPlayer($pidA, 'Cap A', 1, 'PG');
        $this->seedEqualSalaryPlayer($pidB, 'Cap B', 2, 'SG');

        $playerSalary = static fn (int $pid): int => $offseason
            ? $salaryCap->getPlayerNextYearSalary($pid)
            : $salaryCap->getPlayerCurrentSalary($pid);
        $salaryB = $playerSalary($pidB);
        $this->setSalaryInEveryYear($pidA, 2 * $salaryB);
        self::assertSame(2 * $salaryB, $playerSalary($pidA), 'seeding A failed');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ], 'Stars');

        $starsTotal = $offseason
            ? $salaryCap->getTeamNextYearSalary('Stars')
            : $salaryCap->getTeamTotalSalary('Stars');
        $room = League::HARD_CAP_MAX - $starsTotal;
        self::assertGreaterThanOrEqual($salaryB, $room, 'the offer must be legal when sent');

        $this->seedEqualSalaryPlayer($pidC, 'Cap C', 2, 'C');
        $this->setSalaryInEveryYear($pidC, $room);

        $responder = $this->createMock(JsonResponder::class);
        $responder->expects(self::once())
            ->method('error')
            ->with(409, 'trade_illegal', self::stringContains('over the hard cap'));
        $responder->expects(self::never())->method('success');

        $this->discordAcceptController($offseason)
            ->handle(['offerId' => (string) $offerId], [], $responder, ['discord_user_id' => self::GM_DISCORD_ID]);

        self::assertSame(1, $this->getPlayerTeamId($pidA), 'no player may move on a refused accept');
        self::assertSame(2, $this->getPlayerTeamId($pidB));
        $rows = (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId);
        self::assertSame(['Stars', 'Stars'], array_column($rows, 'approval'), 'the offer must stay pending');
    }

    /** @return array<string, array{string, string}> SQL that ends the offer, and part of the reason */
    public static function lostAssetProvider(): array
    {
        return [
            'moved player' => ['UPDATE ibl_plr SET teamid = 3 WHERE pid = 200040066', 'who is now on the Cougars'],
            'waived player' => ['UPDATE ibl_plr SET ordinal = 1000 WHERE pid = 200040066', 'on waivers'],
            'moved pick' => ["UPDATE ibl_draft_picks SET owner_teamid = 3, ownerofpick = 'Cougars' WHERE pickid = %d", 'which the Cougars now own'],
        ];
    }

    /** The asset leaves after the offer was sent, so a Discord Accept calls the offer off. */
    #[DataProvider('lostAssetProvider')]
    public function testDiscordAcceptOfALostAssetCallsTheOfferOffAndNotesEachTeam(string $loseAsset, string $reason): void
    {
        $offerId = $this->seedOfferWithPlayersAndPick();
        $this->db->query(sprintf($loseAsset, $this->createdPickIds[0]));

        $responder = $this->createMock(JsonResponder::class);
        $responder->expects(self::once())
            ->method('error')
            ->with(409, 'trade_auto_rejected', self::stringContains($reason));
        $responder->expects(self::never())->method('success');

        $this->discordAcceptController(false)
            ->handle(['offerId' => (string) $offerId], [], $responder, ['discord_user_id' => self::GM_DISCORD_ID]);

        self::assertSame(2, $this->getPlayerTeamId(200040067), 'no player may move on a called-off offer');
        self::assertSame([], (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId));
        $notes = new \Trading\TradeNoteRepository($this->db);
        self::assertTrue($notes->hasNote($offerId, 1));
        self::assertTrue($notes->hasNote($offerId, 2));
    }

    /** The trade fails on an asset, but the dead-offer check finds every asset in place. */
    public function testAssetFailureOnALiveOfferReturns409AndLeavesOfferPending(): void
    {
        $offerId = $this->seedOfferWithPlayersAndPick();
        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturn(['success' => false, 'error' => TradeProcessorInterface::ASSET_NOT_OWNED_ERROR]);

        $responder = $this->createMock(JsonResponder::class);
        $responder->expects(self::once())
            ->method('error')
            ->with(409, 'trade_try_again', TradeProcessorInterface::ASSET_NOT_OWNED_ERROR);
        $responder->expects(self::never())->method('success');

        $this->discordAcceptController(false, $processor)
            ->handle(['offerId' => (string) $offerId], [], $responder, ['discord_user_id' => self::GM_DISCORD_ID]);

        $rows = (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId);
        self::assertSame(['Stars', 'Stars', 'Stars'], array_column($rows, 'approval'), 'the offer must stay pending');
        self::assertFalse((new \Trading\TradeNoteRepository($this->db))->hasNote($offerId, 1));
    }

    /** @return array<string, array{string, int, string, string}> Broken item type, its id, the reason, its line on the card */
    public static function unmovableItemProvider(): array
    {
        return [
            'cash with no saved amount' => [
                TradeItemType::Cash->value, 0,
                'The cash from the Stars to the Metros could not be paid, because the site has no saved amount for it.',
                'The Stars send cash to the Metros, but the site has no record of the amount.',
            ],
            'unknown item type' => [
                'zz', 5,
                'An item from the Stars to the Metros could not be moved, because the site does not recognize its type.',
                'The Stars send an item the site does not recognize to the Metros.',
            ],
        ];
    }

    #[DataProvider('unmovableItemProvider')]
    public function testUnmovableItemMovesNothingCallsTheOfferOffAndSavesTheWholeTrade(string $type, int $itemId, string $reason, string $line): void
    {
        $offerId = $this->seedOfferWithPlayersAndPick();
        $this->db->query("UPDATE ibl_plr SET name = 'D''Angelo <b>A' WHERE pid = 200040066");
        $this->insertTradeInfoRow($offerId, 0, TradeItemType::Cash->value, 'Metros', 'Stars', 'Stars');
        $this->insertTradeCashRow($offerId, 'Metros', 'Stars', ['salary_yr1' => 150]);
        $this->insertTradeInfoRow($offerId, $itemId, $type, 'Stars', 'Metros', 'Stars');
        $before = $this->assetState();

        $result = $this->service->validateAndExecute($offerId, 'Stars');

        self::assertSame(TradeExecutionService::OFFER_AUTO_REJECTED_ERROR, $result['error'] ?? null);
        self::assertStringContainsString($reason, $result['notice'] ?? '');
        self::assertSame($before, $this->assetState(), 'no player, pick or cash row may change');
        self::assertSame([], (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId));
        foreach ([1, 2] as $teamId) {
            $note = $this->noteFor($offerId, $teamId);
            self::assertStringContainsString($reason, $note['note']);
            $lines = implode("\n", array_column($note['items'] ?? [], 'description'));
            self::assertCount(5, $note['items'] ?? []);
            foreach (["D'Angelo <b>A", 'Moved B', '2030', '150', $line] as $expected) {
                self::assertStringContainsString($expected, $lines);
            }
        }

        $again = $this->service->validateAndExecute($offerId, 'Stars');

        self::assertSame(TradeExecutionService::OFFER_AUTO_REJECTED_ERROR, $again['error'] ?? null);
        self::assertSame(2, $this->countNotes($offerId), 'a second accept writes no second note');
    }

    public function testDatabaseFaultKeepsTheOfferAndWritesNoNote(): void
    {
        $offerId = $this->seedOfferWithPlayersAndPick();
        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willThrowException(new \mysqli_sql_exception('Deadlock found', 1213));

        $responder = $this->createMock(JsonResponder::class);
        $responder->expects(self::once())
            ->method('error')
            ->with(409, 'trade_try_again', TradeExecutionService::TRY_AGAIN_ERROR);

        $this->discordAcceptController(false, $processor)
            ->handle(['offerId' => (string) $offerId], [], $responder, ['discord_user_id' => self::GM_DISCORD_ID]);

        $rows = (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId);
        self::assertSame(['Stars', 'Stars', 'Stars'], array_column($rows, 'approval'));
        self::assertSame(0, $this->countNotes($offerId));
    }

    /** @return array{note: string, items: list<array{type: string, description: string, notes: string|null, from: string, to: string}>|null} */
    private function noteFor(int $offerId, int $teamId): array
    {
        $note = (new \Trading\TradeNoteRepository($this->db))->getNotesForTeam($teamId)[$offerId] ?? null;
        self::assertNotNull($note, "team $teamId has no note");

        return $note;
    }

    private function countNotes(int $offerId): int
    {
        $result = $this->db->query("SELECT 1 FROM ibl_trade_notes WHERE tradeofferid = $offerId");
        self::assertInstanceOf(\mysqli_result::class, $result);

        return (int) $result->num_rows;
    }

    /** @return list<array<string, mixed>> Every seeded player and pick, and every cash ledger row */
    private function assetState(): array
    {
        $state = [];
        foreach ([
            'SELECT * FROM ibl_plr WHERE pid IN (200040066, 200040067) ORDER BY pid',
            "SELECT * FROM ibl_draft_picks WHERE pickid = {$this->createdPickIds[0]}",
            'SELECT * FROM ibl_cash_considerations ORDER BY id',
        ] as $sql) {
            $result = $this->db->query($sql);
            self::assertInstanceOf(\mysqli_result::class, $result);
            $state = [...$state, ...$result->fetch_all(MYSQLI_ASSOC)];
        }

        return $state;
    }

    private function seedOfferWithPlayersAndPick(): int
    {
        $this->seedEqualSalaryPlayer(200040066, 'Moved A', 1, 'PG');
        $this->seedEqualSalaryPlayer(200040067, 'Moved B', 2, 'SG');
        $pickId = $this->insertDraftPickRow(1, 1, 2030, 1);
        $this->createdPickIds[] = $pickId;

        return $this->seedPendingTrade([
            ['id' => 200040066, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => 200040067, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
            ['id' => $pickId, 'type' => TradeItemType::DraftPick->value, 'from' => 'Metros', 'to' => 'Stars'],
        ], 'Stars');
    }

    #[DataProvider('salaryBasisProvider')]
    public function testDiscordAcceptExecutesLegalTrade(bool $offseason): void
    {
        $pidA = 200040064;
        $pidB = 200040065;
        $this->seedEqualSalaryPlayer($pidA, 'Legal A', 1, 'PG');
        $this->seedEqualSalaryPlayer($pidB, 'Legal B', 2, 'SG');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ], 'Stars');

        $responder = $this->createMock(JsonResponder::class);
        $responder->expects(self::never())->method('error');
        $responder->expects(self::once())
            ->method('success')
            ->with(self::callback(static fn (array $data): bool => $data['accepted'] === true));

        $this->discordAcceptController($offseason)
            ->handle(['offerId' => (string) $offerId], [], $responder, ['discord_user_id' => self::GM_DISCORD_ID]);

        self::assertSame(2, $this->getPlayerTeamId($pidA));
        self::assertSame(1, $this->getPlayerTeamId($pidB));
    }

    /** @return array<string, array{bool}> */
    public static function salaryBasisProvider(): array
    {
        return ['in season' => [false], 'offseason' => [true]];
    }

    /**
     * Matrix #12 (IDOR), real wiring — a GM whose team is NOT a party cannot
     * execute: validateAndExecute returns failure and no player moves.
     */
    public function testNonPartyGmCannotExecuteAndNothingMoves(): void
    {
        $pidA = 200040052;
        $pidB = 200040053;
        $this->seedEqualSalaryPlayer($pidA, 'Idor A', 1, 'PG');
        $this->seedEqualSalaryPlayer($pidB, 'Idor B', 2, 'SG');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);

        // Cougars (teamid 3) is not a party to this Metros<->Stars offer.
        $result = $this->service->validateAndExecute($offerId, 'Cougars');

        self::assertFalse($result['success']);
        self::assertSame(1, $this->getPlayerTeamId($pidA), 'no player may move on an unauthorized accept');
        self::assertSame(2, $this->getPlayerTeamId($pidB));
        // The offer itself survives (was never processed).
        self::assertNotSame([], (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId));
    }

    /**
     * The offering GM (Metros) is a party but not the approval team (Stars), so
     * their accept is refused. The same offer then executes for Stars, which
     * shows the refusal keys on identity alone.
     */
    public function testOfferingGmCannotAcceptOwnOfferAndNothingMoves(): void
    {
        $pidA = 200040059;
        $pidB = 200040060;
        $this->seedEqualSalaryPlayer($pidA, 'Self A', 1, 'PG');
        $this->seedEqualSalaryPlayer($pidB, 'Self B', 2, 'SG');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ], 'Stars');

        $refused = $this->service->validateAndExecute($offerId, 'Metros');

        self::assertFalse($refused['success']);
        self::assertSame('You are not authorized to act on this trade.', $refused['error'] ?? null);
        self::assertSame(1, $this->getPlayerTeamId($pidA), 'no player may move on a self-accept');
        self::assertSame(2, $this->getPlayerTeamId($pidB));

        $rows = (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId);
        self::assertSame(['Stars', 'Stars'], array_column($rows, 'approval'));

        $accepted = $this->service->validateAndExecute($offerId, 'Stars');

        self::assertTrue($accepted['success'], 'the approval team must be able to accept the same offer');
        self::assertSame(2, $this->getPlayerTeamId($pidA));
        self::assertSame(1, $this->getPlayerTeamId($pidB));
    }

    public function testDerivePartiesReadsRealRows(): void
    {
        $pidA = 200040054;
        $pidB = 200040055;
        $pidC = 200040056;
        $this->seedEqualSalaryPlayer($pidA, 'Party A', 1, 'PG');
        $this->seedEqualSalaryPlayer($pidB, 'Party B', 2, 'SG');
        $this->seedEqualSalaryPlayer($pidC, 'Party C', 3, 'C');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Cougars'],
            ['id' => $pidC, 'type' => TradeItemType::Player->value, 'from' => 'Cougars', 'to' => 'Metros'],
        ]);

        self::assertSame(['Metros', 'Stars', 'Cougars'], $this->service->deriveParties($offerId));
    }

    /**
     * Regression (offseason cash cap basis), real schema — a cash leg accepted
     * during a phase that advances contract years (here 'Playoffs') must be
     * validated on salary_yr2, matching the offer-time validator. The cash here is
     * 0 in yr1 but well over the hard cap in yr2, so the offseason path MUST see
     * Metros (the sender — sending cash raises your cap) go over the cap and
     * reject. The pre-fix accept path read salary_yr1 (0) and would have executed
     * the trade. Proves the real TradeCashRepository returns salary_yr2 and the
     * accept-time Season branch reads it.
     */
    public function testOffseasonCashLegValidatedOnSalaryYr2(): void
    {
        $pidA = 200040057;
        $pidB = 200040058;
        $this->seedEqualSalaryPlayer($pidA, 'Cash A', 1, 'PG');
        $this->seedEqualSalaryPlayer($pidB, 'Cash B', 2, 'SG');

        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
            ['id' => 0, 'type' => TradeItemType::Cash->value, 'from' => 'Metros', 'to' => 'Stars'],
        ]);

        // Metros sends cash to Stars: yr1 = 0 (legal), yr2 = 50000 (far over the
        // 7000 hard cap). Only the salary_yr2 basis trips the cap.
        (new TradeCashRepository($this->db))->insertCashTradeOffer(
            $offerId,
            'Metros',
            'Stars',
            0,
            50000,
            0,
            0,
            0,
            0,
        );

        $offseasonService = $this->buildServiceWithPhase('Playoffs');

        $result = $offseasonService->validateAndExecute($offerId, 'Metros');

        self::assertFalse(
            $result['success'],
            'offseason cash leg must be validated on salary_yr2 (over the hard cap), not salary_yr1'
        );
        self::assertStringContainsString(
            'puts the Metros over the hard cap',
            implode("\n", $result['errors'] ?? []),
            'must fail on the cap check as well as the cash maximum'
        );
        self::assertSame(1, $this->getPlayerTeamId($pidA), 'no player may move when validation fails');
        self::assertSame(2, $this->getPlayerTeamId($pidB));
    }

    /** The offer was saved before the maximum existed, so only the accept can stop it. */
    #[DataProvider('cashSenderProvider')]
    public function testDiscordAcceptRefusesSavedCashAboveTheMaximumAndChangesNothing(string $sender, string $receiver, string $side): void
    {
        $pid = 200040068;
        $this->seedEqualSalaryPlayer($pid, 'Cash Max', 1, 'PG');
        $offerId = $this->seedPendingTrade([
            ['id' => $pid, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => 0, 'type' => TradeItemType::Cash->value, 'from' => $sender, 'to' => $receiver],
        ], 'Stars');
        $cashRepo = new TradeCashRepository($this->db);
        $cashRepo->insertCashTradeOffer($offerId, $sender, $receiver, 0, 0, 0, 0, 0, 2001);
        $cashBefore = $cashRepo->getCashTransactionByOffer($offerId, $sender);

        $responder = $this->createMock(JsonResponder::class);
        $responder->expects(self::once())
            ->method('error')
            ->with(409, 'trade_illegal', "This trade is illegal: the maximum amount of cash that $side can send in any one season is 2000.");
        $responder->expects(self::never())->method('success');

        $this->discordAcceptController(false)
            ->handle(['offerId' => (string) $offerId], [], $responder, ['discord_user_id' => self::GM_DISCORD_ID]);

        self::assertSame(1, $this->getPlayerTeamId($pid), 'no player may move on a refused accept');
        self::assertSame(0, $this->countLedgerRows($offerId), 'no cash may be booked on a refused accept');
        self::assertNotNull($cashBefore);
        self::assertSame($cashBefore, $cashRepo->getCashTransactionByOffer($offerId, $sender));
        $rows = (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId);
        self::assertSame(['Stars', 'Stars'], array_column($rows, 'approval'), 'the offer must stay pending');
    }

    /** @return array<string, array{string, string, string}> */
    public static function cashSenderProvider(): array
    {
        return [
            'accepting team pays' => ['Stars', 'Metros', 'your team'],
            'offering team pays' => ['Metros', 'Stars', 'the other team'],
        ];
    }

    public function testAcceptBooksSavedCashAtTheMaximum(): void
    {
        $offerId = $this->seedPendingTrade([
            ['id' => 0, 'type' => TradeItemType::Cash->value, 'from' => 'Metros', 'to' => 'Stars'],
        ], 'Stars');
        (new TradeCashRepository($this->db))->insertCashTradeOffer($offerId, 'Metros', 'Stars', 0, 0, 0, 0, 0, 2000);

        $result = $this->service->validateAndExecute($offerId, 'Stars');

        self::assertTrue($result['success']);
        self::assertSame(2, $this->countLedgerRows($offerId), 'one ledger row for each team');
    }

    // ── Helpers ─────────────────────────────────────────────────

    /**
     * Real-wiring service whose Season is forced to a specific phase, so a test can
     * exercise the offseason ({@see Season::advancesContractYears()}) cap branch
     * without depending on the seed's live phase.
     */
    private function buildServiceWithPhase(string $phase): TradeExecutionService
    {
        $teamIdentity = new TeamIdentityRepository($this->db);
        $offerRepo = new TradeOfferRepository($this->db);
        $processor = new TradeProcessor($this->db, $teamIdentity);
        $validator = new TradeValidator($this->db);
        $salaryCap = new SalaryCapRepository($this->db);
        $cashRepo = new TradeCashRepository($this->db);
        $season = new Season($this->db);
        $season->phase = $phase;

        return new TradeExecutionService(
            $offerRepo,
            $processor,
            $validator,
            $salaryCap,
            $teamIdentity,
            $cashRepo,
            $season,
            \Trading\TradeAutoRejectService::fromDb($this->db, $teamIdentity),
        );
    }

    /** The Discord accept controller over the real service, with the season phase forced. */
    private function discordAcceptController(bool $offseason, ?TradeProcessorInterface $processor = null): TradeAcceptController
    {
        $teamIdentity = new TeamIdentityRepository($this->db);
        $offerRepo = new TradeOfferRepository($this->db);
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn($offseason);

        $service = new TradeExecutionService(
            $offerRepo,
            $processor ?? new TradeProcessor($this->db, $teamIdentity),
            new TradeValidator($this->db),
            new SalaryCapRepository($this->db),
            $teamIdentity,
            new TradeCashRepository($this->db),
            $season,
            \Trading\TradeAutoRejectService::fromDb($this->db, $teamIdentity),
        );

        $gmLookup = self::createStub(TeamIdentityRepositoryInterface::class);
        $gmLookup->method('getTeamDiscordID')->willReturn((int) self::GM_DISCORD_ID);

        $apiKeys = self::createStub(ApiKeyRepository::class);
        $apiKeys->method('findByHash')->willReturn([
            'key_hash'         => hash('sha256', 'test-bot-key'),
            'key_prefix'       => 'test-bot',
            'owner_name'       => 'x',
            'permission_level' => 'public',
            'rate_limit_tier'  => 'unlimited',
        ]);
        $_SERVER['HTTP_X_API_KEY'] = 'test-bot-key';

        return new TradeAcceptController($gmLookup, $offerRepo, $service, $apiKeys);
    }

    /** A waived player on one side ends the offer, even when the trade would also break the cap. */
    public function testAcceptingADeadOfferMovesNobodyAndWritesNotes(): void
    {
        $pidA = 200040072;
        $pidB = 200040073;
        $this->seedEqualSalaryPlayer($pidA, 'Dead A', 1, 'PG');
        $this->seedEqualSalaryPlayer($pidB, 'Dead B', 2, 'SG');
        $this->setSalaryInEveryYear($pidA, League::HARD_CAP_MAX);
        $offerId = $this->seedPendingTrade([
            ['id' => $pidA, 'type' => TradeItemType::Player->value, 'from' => 'Metros', 'to' => 'Stars'],
            ['id' => $pidB, 'type' => TradeItemType::Player->value, 'from' => 'Stars', 'to' => 'Metros'],
        ]);
        $this->db->query("UPDATE ibl_plr SET ordinal = 1000 WHERE pid = $pidB");

        $result = $this->service->validateAndExecute($offerId, 'Metros');

        self::assertSame(TradeExecutionService::OFFER_AUTO_REJECTED_ERROR, $result['error'] ?? null);
        self::assertSame(1, $this->getPlayerTeamId($pidA));
        self::assertSame(2, $this->getPlayerTeamId($pidB));
        self::assertSame([], (new TradeOfferRepository($this->db))->getTradesByOfferId($offerId));
        $notes = new \Trading\TradeNoteRepository($this->db);
        self::assertTrue($notes->hasNote($offerId, 1));
        self::assertTrue($notes->hasNote($offerId, 2));
    }

    private function setSalaryInEveryYear(int $pid, int $salary): void
    {
        $stmt = $this->db->prepare("UPDATE ibl_plr SET salary_yr1 = ?, salary_yr2 = ? WHERE pid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('iii', $salary, $salary, $pid);
        $stmt->execute();
        $stmt->close();
    }

    private function setContractYearZero(int $pid): void
    {
        $stmt = $this->db->prepare("UPDATE ibl_plr SET cy = 0 WHERE pid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $stmt->close();
    }

    private function seedEqualSalaryPlayer(int $pid, string $name, int $teamId, string $pos): void
    {
        // cy=1 -> vw_current_salary.current_salary = salary_yr1. Equal salaries on
        // both sides make a 1-for-1 swap cap-neutral.
        $this->insertTestPlayer($pid, $name, [
            'teamid' => $teamId,
            'pos' => $pos,
            'cy' => 1,
            'cyt' => 3,
            'salary_yr1' => 100,
            'salary_yr2' => 100,
            'ordinal' => 1,
        ]);
        $this->createdPids[] = $pid;
    }

    /** @param list<array{id: int, type: string, from: string, to: string}> $items */
    private function seedPendingTrade(array $items, string $approval = 'Metros'): int
    {
        $offerId = $this->insertTradeOfferRow();
        $this->createdOfferIds[] = $offerId;

        foreach ($items as $item) {
            $this->insertTradeInfoRow($offerId, $item['id'], $item['type'], $item['from'], $item['to']);
        }

        $stmt = $this->db->prepare("UPDATE ibl_trade_info SET approval = ? WHERE tradeofferid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('si', $approval, $offerId);
        $stmt->execute();
        $stmt->close();

        return $offerId;
    }

    private function countLedgerRows(int $offerId): int
    {
        $stmt = $this->db->prepare("SELECT COUNT(*) AS n FROM ibl_cash_considerations WHERE trade_offer_id = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $offerId);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        return $row !== null ? (int) $row['n'] : -1;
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
}
