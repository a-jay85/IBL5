<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use Api\Controller\TradeDeclineController;
use Api\Repository\ApiKeyRepository;
use Api\Response\JsonResponder;
use Database\BaseMysqliRepository;
use JsbParser\Repositories\RetRepository;
use League\JsbConstants;
use League\LeagueContext;
use Monolog\Handler\TestHandler;
use Monolog\Logger;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use Psr\Log\LoggerInterface;
use Psr\Log\NullLogger;
use Repositories\PlayerLookupRepository;
use Repositories\SalaryCapRepository;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Repositories\TeamIdentityRepository;
use Season\Season;
use Tests\DatabaseIntegration\DatabaseNameResolver;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\Contracts\DeadTradeOfferFinderInterface;
use Trading\DeadTradeOfferFinder;
use Trading\TradeAssetRepository;
use Trading\TradeAutoRejectService;
use Trading\TradeCashRepository;
use Trading\TradeDecisionService;
use Trading\TradeExecutionService;
use Trading\TradeFormRepository;
use Trading\TradeItemType;
use Trading\TradeNoteRepository;
use Trading\TradeOfferFormView;
use Trading\TradeOfferGrouper;
use Trading\TradeOfferRepository;
use Trading\TradeProcessor;
use Trading\TradeValidator;
use Validation\ValidationResult;
use Waivers\Contracts\WaiversValidatorInterface;
use Waivers\WaiversProcessor;
use Waivers\WaiversRepository;

/**
 * Auto-rejection against the real schema. Several cases need committed rows
 * (a second connection, processTrade), so tearDown() deletes the fixtures.
 */
#[Group('database')]
#[Group('mutation-unsafe')]
class TradeAutoRejectServiceIntegrationTest extends DatabaseTestCase
{
    private const PID_A = 200040070;
    private const PID_B = 200040071;

    /** @var list<int> */
    private array $offerIds = [];
    /** @var list<int> */
    private array $pickIds = [];
    /** @var list<string> Team names that got a message */
    private array $messaged = [];
    /** @var list<string> */
    private array $messageTexts = [];

    protected function setUp(): void
    {
        parent::setUp();
        $this->db->commit();
        $_SERVER['SERVER_NAME'] = 'localhost';
        $this->seedPlayer(self::PID_A, 'Auto A', 1);
        $this->seedPlayer(self::PID_B, 'Auto B', 2);
    }

    protected function tearDown(): void
    {
        BaseMysqliRepository::clearSharedLeagueContext();
        if (!isset($this->db)) {
            parent::tearDown();
            return;
        }

        foreach ($this->offerIds as $offerId) {
            $this->db->query("DELETE FROM ibl_trade_notes WHERE tradeofferid = $offerId");
            $this->db->query("DELETE FROM ibl_trade_info WHERE tradeofferid = $offerId");
            $this->db->query("DELETE FROM ibl_trade_cash WHERE trade_offer_id = $offerId");
            $this->db->query("DELETE FROM ibl_trade_offers WHERE id = $offerId");
        }
        foreach ($this->pickIds as $pickId) {
            $this->db->query("DELETE FROM ibl_draft_picks WHERE pickid = $pickId");
        }
        $this->db->query('DELETE FROM ibl_plr WHERE pid IN (' . self::PID_A . ', ' . self::PID_B . ')');
        $this->db->query('DELETE FROM nuke_stories WHERE sid > 2');
        unset($_SERVER['SERVER_NAME']);
        try {
            $this->db->close();
        } catch (\Throwable) {
        }

        parent::tearDown();
    }

    /** @return array<string, array{string}> */
    public static function deadAssetProvider(): array
    {
        return [
            'waived player' => ['waived'],
            'moved player' => ['moved'],
            'moved pick' => ['movedPick'],
            'missing pick' => ['missingPick'],
        ];
    }

    #[DataProvider('deadAssetProvider')]
    public function testDeadOfferIsRemovedWithItsCashAndNotesEveryTeam(string $case): void
    {
        $offerId = $this->seedDeadOffer($case);

        $reasons = $this->service()->rejectIfDead($offerId);

        self::assertNotNull($reasons);
        self::assertSame(0, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
        self::assertSame(0, $this->countRows("ibl_trade_cash WHERE trade_offer_id = $offerId"));
        self::assertSame(0, $this->countRows("ibl_trade_offers WHERE id = $offerId"));
        self::assertSame(1, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId AND teamid = 1"));
        self::assertSame(1, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId AND teamid = 2"));
        self::assertSame(['Metros', 'Stars'], $this->sortedMessaged());
    }

    /** @return array<string, array{string}> */
    public static function retiredEntryPointProvider(): array
    {
        return ['rejectIfDead' => ['rejectIfDead'], 'sweep' => ['sweep']];
    }

    #[DataProvider('retiredEntryPointProvider')]
    public function testOfferForARetiredPlayerIsRemovedAndNoted(string $entryPoint): void
    {
        $offerId = $this->seedPlayerOffer();
        // The .ret import's own write: the player keeps his team.
        self::assertSame(1, (new RetRepository($this->db))->markPlayerRetired(self::PID_A));

        $entryPoint === 'sweep' ? $this->service()->sweep() : $this->service()->rejectIfDead($offerId);

        self::assertSame(0, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
        self::assertSame(0, $this->countRows("ibl_trade_offers WHERE id = $offerId"));
        $reason = 'The Metros can no longer send Auto A, who has retired.';
        self::assertSame(2, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId AND note LIKE '%$reason%'"));
    }

    public function testAuditEntryKeepsTheCashOfBothTeams(): void
    {
        $offerId = $this->seedOffer([
            [self::PID_A, TradeItemType::Player->value, 'Metros', 'Stars'],
            [0, TradeItemType::Cash->value, 'Metros', 'Stars'],
            [0, TradeItemType::Cash->value, 'Stars', 'Metros'],
        ]);
        $metros = ['salary_yr1' => 110, 'salary_yr2' => 120, 'salary_yr3' => 130, 'salary_yr4' => 140, 'salary_yr5' => 150, 'salary_yr6' => 160];
        $stars = ['salary_yr1' => 210, 'salary_yr2' => 220, 'salary_yr3' => 230, 'salary_yr4' => 240, 'salary_yr5' => 250, 'salary_yr6' => 260];
        $this->insertTradeCashRow($offerId, 'Stars', 'Metros', $stars);
        $this->insertTradeCashRow($offerId, 'Metros', 'Stars', $metros);
        $this->db->query('UPDATE ibl_plr SET ordinal = 1000 WHERE pid = ' . self::PID_A);
        $audit = new TestHandler();

        self::assertNotNull($this->service(auditLogger: new Logger('audit', [$audit]))->rejectIfDead($offerId));

        $cash = $audit->getRecords()[0]->context['cash'] ?? [];
        self::assertIsArray($cash);
        self::assertSame(
            [
                ['trade_offer_id' => $offerId, 'sending_team' => 'Metros', 'receiving_team' => 'Stars'] + $metros,
                ['trade_offer_id' => $offerId, 'sending_team' => 'Stars', 'receiving_team' => 'Metros'] + $stars,
            ],
            array_map(static fn (array $row): array => array_diff_key($row, ['id' => true]), $cash)
        );
        self::assertSame(0, $this->countRows("ibl_trade_cash WHERE trade_offer_id = $offerId"));
    }

    /** @return iterable<string, array{array<string, int|null>, bool, bool}> columns, contract years advanced, tradeable */
    public static function tradeabilityProvider(): iterable
    {
        $rostered = ['retired' => 0, 'ordinal' => 1, 'cy' => 1, 'salary_yr1' => 100, 'salary_yr2' => 100, 'salary_yr6' => 0];
        // name => [changed columns, tradeable in season, tradeable with contract years advanced]
        $matrix = [
            'live' => [[], true, true],
            'retired' => [['retired' => 1], false, false],
            'waiver line' => [['ordinal' => JsbConstants::WAIVERS_ORDINAL], true, true],
            'waived' => [['ordinal' => JsbConstants::WAIVERS_ORDINAL + 1], false, false],
            'no ordinal' => [['ordinal' => null], true, true],
            'cy 0 with a first-year salary' => [['cy' => 0, 'salary_yr2' => 0], true, true],
            'cy 0 without one' => [['cy' => 0, 'salary_yr1' => 0, 'salary_yr2' => 0], false, false],
            'last contract year' => [['salary_yr2' => 0], true, false],
            'cy 6' => [['cy' => 6, 'salary_yr6' => 100], true, false],
        ];

        foreach ($matrix as $name => [$changes, $inSeason, $advanced]) {
            yield "$name, in season" => [array_merge($rostered, $changes), false, $inSeason];
            yield "$name, advanced" => [array_merge($rostered, $changes), true, $advanced];
        }
    }

    /**
     * The offer form, the dead-offer check and the Accept guard must agree.
     *
     * @param array<string, int|null> $columns
     */
    #[DataProvider('tradeabilityProvider')]
    public function testFormFinderAndAcceptGuardAgree(array $columns, bool $advanced, bool $tradeable): void
    {
        $set = [];
        foreach ($columns as $column => $value) {
            $set[] = "$column = " . ($value ?? 'NULL');
        }
        $this->db->query('UPDATE ibl_plr SET ' . implode(', ', $set) . ' WHERE pid = ' . self::PID_A);
        $offerId = $this->seedPlayerOffer();

        $finder = new DeadTradeOfferFinder(
            new TradeAssetRepository($this->db),
            new TeamIdentityRepository($this->db),
            new TradeCashRepository($this->db),
            new TradeOfferGrouper(new TradeAssetRepository($this->db), new TradeCashRepository($this->db)),
            static fn (): int => 2026,
            static fn (): bool => $advanced,
        );
        $dead = $finder->findDead((new TradeOfferRepository($this->db))->getTradesByOfferId($offerId));

        self::assertSame($tradeable, $this->formOffersPlayer(self::PID_A, $advanced), 'offer form');
        self::assertSame($tradeable, !isset($dead[$offerId]), 'finder');
        self::assertSame(
            $tradeable ? 1 : 0,
            (new TradeAssetRepository($this->db))->updatePlayerTeam(self::PID_A, 2, 1, $advanced),
            'accept guard'
        );
    }

    /** Whether the rendered offer form has a checkbox for this Metros player. */
    private function formOffersPlayer(int $pid, bool $advanced): bool
    {
        $html = (new TradeOfferFormView())->renderTradeOfferForm([
            'userTeam' => 'Metros',
            'userTeamId' => 1,
            'partnerTeam' => 'Stars',
            'partnerTeamId' => 2,
            'userPlayers' => (new TradeFormRepository($this->db))->getTeamPlayersForTrading(1),
            'userPicks' => [],
            'userFutureSalary' => ['player' => [0, 0, 0, 0, 0, 0], 'hold' => [0, 0, 0, 0, 0, 0]],
            'partnerPlayers' => [],
            'partnerPicks' => [],
            'partnerFutureSalary' => ['player' => [0, 0, 0, 0, 0, 0], 'hold' => [0, 0, 0, 0, 0, 0]],
            'seasonEndingYear' => 2025,
            'seasonPhase' => $advanced ? 'Free Agency' : 'Regular Season',
            'cashStartYear' => 1,
            'cashEndYear' => 6,
            'userTeamColor1' => '000000',
            'userTeamColor2' => 'FFFFFF',
            'partnerTeamColor1' => '000000',
            'partnerTeamColor2' => 'FFFFFF',
        ]);

        // A player who cannot be traded gets a hidden "check" field, or no row at all.
        if (preg_match('/name="index(\d+)" value="' . $pid . '"/', $html, $match) !== 1) {
            return false;
        }

        return str_contains($html, 'type="checkbox" name="check' . $match[1] . '"');
    }

    public function testThreeTeamOfferWritesThreeNotes(): void
    {
        $offerId = $this->seedOffer([
            [self::PID_A, TradeItemType::Player->value, 'Metros', 'Stars'],
            [self::PID_B, TradeItemType::Player->value, 'Stars', 'Cougars'],
        ]);
        $this->db->query('UPDATE ibl_plr SET ordinal = 1000 WHERE pid = ' . self::PID_A);

        self::assertNotNull($this->service()->rejectIfDead($offerId));
        self::assertSame(3, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId"));
    }

    public function testLiveOfferIsUntouched(): void
    {
        $offerId = $this->seedPlayerOffer();

        self::assertNull($this->service()->rejectIfDead($offerId));
        self::assertSame(1, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
        self::assertSame(0, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId"));
        self::assertSame([], $this->messaged);
    }

    public function testCompletedTradeIsUntouched(): void
    {
        $offerId = $this->seedPlayerOffer();
        $this->db->query("UPDATE ibl_trade_info SET approval = 'completed' WHERE tradeofferid = $offerId");
        $this->db->query('UPDATE ibl_plr SET teamid = 2 WHERE pid = ' . self::PID_A);

        self::assertNull($this->service()->rejectIfDead($offerId));
        self::assertSame(1, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
        self::assertSame(1, $this->countRows("ibl_trade_offers WHERE id = $offerId"));
    }

    public function testOfferStaysRejectedWhenThePlayerComesBack(): void
    {
        $offerId = $this->seedDeadOffer('waived');
        $this->service()->rejectIfDead($offerId);
        $this->db->query('UPDATE ibl_plr SET ordinal = 1 WHERE pid = ' . self::PID_A);

        self::assertNull($this->service()->rejectIfDead($offerId));
        self::assertSame(0, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
    }

    public function testDismissClearsOnlyTheActingTeamsNote(): void
    {
        $offerId = $this->seedDeadOffer('waived');
        $service = $this->service();
        $service->rejectIfDead($offerId);

        self::assertFalse($service->dismiss($offerId, 'Cougars'));
        self::assertSame(2, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId"));

        self::assertTrue($service->dismiss($offerId, 'Metros'));
        self::assertSame(0, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId AND teamid = 1"));
        self::assertSame(1, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId AND teamid = 2"));
    }

    public function testFailedNoteInsertKeepsTheOffer(): void
    {
        $offerId = $this->seedDeadOffer('waived');
        $notes = new class ($this->db) extends TradeNoteRepository {
            private int $inserts = 0;

            public function insertNote(int $offerId, int $teamId, string $note, array $items): int
            {
                if (++$this->inserts === 2) {
                    throw new \RuntimeException('note insert failed');
                }

                return parent::insertNote($offerId, $teamId, $note, $items);
            }
        };

        try {
            $this->service(offers: new TradeOfferRepository($this->db, null, $notes))->rejectIfDead($offerId);
            self::fail('The failed insert must surface');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('note insert failed', $e->getMessage());
        }

        self::assertSame(1, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
        self::assertSame(1, $this->countRows("ibl_trade_offers WHERE id = $offerId"));
        self::assertSame(1, $this->countRows("ibl_trade_cash WHERE trade_offer_id = $offerId"));
        self::assertSame(0, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId"));
        self::assertSame([], $this->messaged);
    }

    public function testTwoRejectionsAtOnceWriteOneNoteAndOneMessagePerTeam(): void
    {
        $offerId = $this->seedDeadOffer('waived');
        $second = new \mysqli(
            (string) getenv('DB_HOST'),
            (string) getenv('DB_USER'),
            (string) getenv('DB_PASS'),
            DatabaseNameResolver::fromEnvironment((string) getenv('DB_NAME'))
        );
        $second->query('SET SESSION innodb_lock_wait_timeout = 1');
        $other = $this->service(db: $second);

        // Runs the second rejection while the first one holds its row locks.
        $finder = new class ($this->finder($this->db), $other, $offerId) implements DeadTradeOfferFinderInterface {
            public bool $secondWasBlocked = false;

            public function __construct(
                private readonly DeadTradeOfferFinderInterface $real,
                private readonly TradeAutoRejectService $other,
                private readonly int $offerId,
            ) {
            }

            public function findDead(array $rows): array
            {
                try {
                    $this->other->rejectIfDead($this->offerId);
                } catch (\RuntimeException) {
                    $this->secondWasBlocked = true;
                }

                return $this->real->findDead($rows);
            }

            public function findUnprocessable(array $rows): array
            {
                return $this->real->findUnprocessable($rows);
            }
        };

        try {
            self::assertNotNull($this->service(finder: $finder)->rejectIfDead($offerId));
            self::assertTrue($finder->secondWasBlocked, 'The second rejection did not wait on the row locks');
            self::assertNull($other->rejectIfDead($offerId));
        } finally {
            $second->close();
        }

        self::assertSame(1, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId AND teamid = 1"));
        self::assertSame(1, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId AND teamid = 2"));
        self::assertSame(['Metros', 'Stars'], $this->sortedMessaged());
    }

    public function testAcceptedTradeRejectsOtherOffersForTheSamePlayer(): void
    {
        $accepted = $this->seedPlayerOffer();
        $other = $this->seedOffer([[self::PID_A, TradeItemType::Player->value, 'Metros', 'Cougars']]);

        $result = $this->execution()->executeAuthorizedOffer($accepted);

        self::assertTrue($result['success']);
        self::assertSame(0, $this->countRows("ibl_trade_info WHERE tradeofferid = $other"));
        self::assertSame(2, $this->countRows("ibl_trade_notes WHERE tradeofferid = $other"));
    }

    public function testWaiverDropRejectsTheOfferHoldingThatPlayer(): void
    {
        $offerId = $this->seedPlayerOffer();
        $validator = self::createStub(WaiversValidatorInterface::class);
        $validator->method('validateDrop')->willReturn(ValidationResult::success());
        $processor = new WaiversProcessor(
            new WaiversRepository($this->db),
            new TeamIdentityRepository($this->db),
            new PlayerLookupRepository($this->db),
            $validator,
            self::createStub(\Topics\News\NewsRepository::class),
            $this->db,
            $this->service(),
            season: new Season($this->db),
            discordPoster: function (string $channel, string $message): void {
            },
        );

        $result = $processor->processDrop(self::PID_A, 'Metros', 15, 1000);

        self::assertTrue($result['success']);
        self::assertArrayHasKey('notification', $result);
        $processor->finishCommittedMove($result['notification']);
        self::assertSame(0, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
        self::assertSame(2, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId"));
    }

    /** @return array<string, array{string}> */
    public static function entryPointProvider(): array
    {
        return [
            'rejectIfDead' => ['rejectIfDead'],
            'sweep' => ['sweep'],
            'dismiss' => ['dismiss'],
            'reviewNotes' => ['reviewNotes'],
        ];
    }

    #[DataProvider('entryPointProvider')]
    public function testOlympicsContextLeavesALiveOfferAlone(string $entryPoint): void
    {
        $offerId = $this->seedPlayerOffer();
        $this->insertTradeCashRow($offerId, 'Metros', 'Stars');
        $this->useOlympicsContext();
        $service = $this->service();

        match ($entryPoint) {
            'rejectIfDead' => self::assertNull($service->rejectIfDead($offerId)),
            'sweep' => $service->sweep(),
            'dismiss' => self::assertFalse($service->dismiss($offerId, 'Metros')),
            'reviewNotes' => $this->assertNoDeadOfferReported($service, $offerId),
            default => self::fail("unknown entry point $entryPoint"),
        };

        self::assertSame(1, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
        self::assertSame(1, $this->countRows("ibl_trade_cash WHERE trade_offer_id = $offerId"));
        self::assertSame(0, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId"));
        // A sweep may message about other offers in the database.
        self::assertSame([], array_values(array_filter(
            $this->messageTexts,
            static fn (string $text): bool => str_contains($text, "#{$offerId} ")
        )));
    }

    public function testOlympicsContextStillRejectsAWaivedPlayersOffer(): void
    {
        $offerId = $this->seedDeadOffer('waived');
        $this->useOlympicsContext();

        self::assertSame(['The Metros put Auto A on waivers.'], $this->service()->rejectIfDead($offerId));
        self::assertSame(0, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
    }

    public function testOlympicsContextAcceptMovesThePlayer(): void
    {
        $offerId = $this->seedPlayerOffer();
        $this->useOlympicsContext();

        $result = $this->execution()->executeAuthorizedOffer($offerId);

        self::assertTrue($result['success']);
        self::assertSame(1, $this->countRows('ibl_plr WHERE teamid = 2 AND pid = ' . self::PID_A));
    }

    public function testRejectOfADeadOfferByTheReceivingGmLeavesTwoNotes(): void
    {
        $this->assertRejectAutoRejects('Stars');
    }

    public function testWithdrawOfADeadOfferByTheOfferingGmLeavesTwoNotes(): void
    {
        $this->assertRejectAutoRejects('Metros');
    }

    public function testApiDeclineOfADeadOfferLeavesTwoNotes(): void
    {
        $offerId = $this->seedDeadOffer('waived');
        $_SERVER['HTTP_X_API_KEY'] = 'test-bot-key';
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTeamDiscordID')->willReturn(123456789);
        $keys = self::createStub(ApiKeyRepository::class);
        $keys->method('findByHash')->willReturn([
            'key_hash'         => hash('sha256', 'test-bot-key'),
            'key_prefix'       => 'test-bot',
            'owner_name'       => 'x',
            'permission_level' => 'public',
            'rate_limit_tier'  => 'unlimited',
        ]);
        $responder = self::createMock(JsonResponder::class);
        $responder->expects(self::never())->method('success');
        $responder->expects(self::once())->method('error')->with(409, 'trade_auto_rejected', self::anything());
        $controller = new TradeDeclineController(
            $teams,
            new TradeOfferRepository($this->db),
            $keys,
            $this->service(),
            new NullLogger()
        );

        try {
            $controller->handle(['offerId' => (string) $offerId], [], $responder, ['discord_user_id' => '123456789']);
        } finally {
            unset($_SERVER['HTTP_X_API_KEY']);
        }

        self::assertSame(0, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
        self::assertSame(2, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId"));
    }

    private function assertRejectAutoRejects(string $actingTeam): void
    {
        $offerId = $this->seedDeadOffer('waived');
        $decision = new TradeDecisionService(
            new TradeOfferRepository($this->db),
            $this->execution(),
            new TeamIdentityRepository($this->db),
            new NullLogger(),
            new NullLogger(),
            $this->service(),
        );

        $verdict = $decision->reject($offerId, $actingTeam);

        self::assertSame('/ibl5/modules.php?name=Trading&op=reviewtrade&result=auto_rejected', $verdict['redirect']);
        self::assertSame(0, $this->countRows("ibl_trade_info WHERE tradeofferid = $offerId"));
        self::assertSame(2, $this->countRows("ibl_trade_notes WHERE tradeofferid = $offerId"));
    }

    private function assertNoDeadOfferReported(TradeAutoRejectService $service, int $offerId): void
    {
        $review = $service->reviewNotes((new TradeOfferRepository($this->db))->getTradesByOfferId($offerId), 'Metros');

        self::assertSame([], $review['deadOfferIds']);
        self::assertArrayNotHasKey($offerId, $review['notes']);
    }

    private function useOlympicsContext(): void
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn(true);
        BaseMysqliRepository::setSharedLeagueContext($context);
    }

    private function execution(): TradeExecutionService
    {
        $teams = new TeamIdentityRepository($this->db);

        return new TradeExecutionService(
            new TradeOfferRepository($this->db),
            new TradeProcessor($this->db, $teams),
            new TradeValidator($this->db),
            new SalaryCapRepository($this->db),
            $teams,
            new TradeCashRepository($this->db),
            new Season($this->db),
            $this->service(),
        );
    }

    private function finder(\mysqli $db): DeadTradeOfferFinder
    {
        $assets = new TradeAssetRepository($db);
        $cash = new TradeCashRepository($db);

        return new DeadTradeOfferFinder(
            $assets,
            new TeamIdentityRepository($db),
            $cash,
            new TradeOfferGrouper($assets, $cash),
            static fn (): int => 2026,
            static fn (): bool => (new Season($db))->advancesContractYears(),
        );
    }

    private function service(
        ?\mysqli $db = null,
        ?TradeOfferRepository $offers = null,
        ?DeadTradeOfferFinderInterface $finder = null,
        ?LoggerInterface $auditLogger = null,
    ): TradeAutoRejectService {
        $db ??= $this->db;

        return new TradeAutoRejectService(
            $offers ?? new TradeOfferRepository($db),
            $finder ?? $this->finder($db),
            new TradeNoteRepository($db),
            new TeamIdentityRepository($db),
            function (string $team, string $message): void {
                $this->messaged[] = $team;
                $this->messageTexts[] = $message;
            },
            $auditLogger ?? new NullLogger(),
            new NullLogger(),
        );
    }

    private function seedPlayer(int $pid, string $name, int $teamId): void
    {
        $this->insertTestPlayer($pid, $name, [
            'teamid' => $teamId,
            'cy' => 1,
            'cyt' => 3,
            'salary_yr1' => 100,
            'salary_yr2' => 100,
            'ordinal' => 1,
        ]);
    }

    /** A live offer: the Metros send player A to the Stars. */
    private function seedPlayerOffer(): int
    {
        return $this->seedOffer([[self::PID_A, TradeItemType::Player->value, 'Metros', 'Stars']]);
    }

    private function seedDeadOffer(string $case): int
    {
        if ($case === 'waived' || $case === 'moved') {
            $offerId = $this->seedPlayerOffer();
            $change = $case === 'waived' ? 'ordinal = 1000' : 'teamid = 3';
            $this->db->query("UPDATE ibl_plr SET $change WHERE pid = " . self::PID_A);
        } else {
            $pickId = $this->insertDraftPickRow(1, 1, 2030, 1);
            $this->pickIds[] = $pickId;
            $offerId = $this->seedOffer([[$pickId, TradeItemType::DraftPick->value, 'Metros', 'Stars']]);
            $this->db->query($case === 'movedPick'
                ? "UPDATE ibl_draft_picks SET owner_teamid = 3, ownerofpick = 'Cougars' WHERE pickid = $pickId"
                : "DELETE FROM ibl_draft_picks WHERE pickid = $pickId");
        }
        $this->insertTradeCashRow($offerId, 'Metros', 'Stars');

        return $offerId;
    }

    /** @param list<array{int, string, string, string}> $items item id, type, from, to */
    private function seedOffer(array $items): int
    {
        $offerId = $this->insertTradeOfferRow();
        $this->offerIds[] = $offerId;
        foreach ($items as [$itemId, $type, $from, $to]) {
            $this->insertTradeInfoRow($offerId, $itemId, $type, $from, $to, $to);
        }

        return $offerId;
    }

    private function countRows(string $fromWhere): int
    {
        $result = $this->db->query("SELECT COUNT(*) FROM $fromWhere");
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_row();

        return (int) ($row[0] ?? 0);
    }

    /** @return list<string> */
    private function sortedMessaged(): array
    {
        $teams = $this->messaged;
        sort($teams);

        return $teams;
    }
}
