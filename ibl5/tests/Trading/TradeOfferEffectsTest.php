<?php

declare(strict_types=1);

namespace Tests\Trading;

use Repositories\Contracts\SalaryCapRepositoryInterface;
use Discord\Discord;
use Logging\LoggerFactory;
use Monolog\Handler\TestHandler;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Tests\WideUnit\Mocks\MockDatabase;
use Trading\Contracts\BuyoutLedgerRepositoryInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeCapCalculatorInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\TradeItemType;
use Trading\TradeOffer;
use Trading\TradeValidator;
use Validation\ValidationResult;
use Validation\ValidationResultWithContext;

/**
 * Pins what a new trade offer saves and says: the stored items, the cash row and its
 * item ID, the roster counts, the trade text and the Discord notice.
 *
 * Every case runs the real TradeOffer constructor with injected collaborators.
 *
 * @covers \Trading\TradeOffer
 * @covers \Trading\TradeOfferTransaction
 */
class TradeOfferEffectsTest extends TestCase
{
    private const OFFER_ID = 77;

    private const TEAM_IDS = ['Metros' => 14, 'Stars' => 3];

    /** @var list<array{int, int, TradeItemType, string, string, string}> */
    private array $items = [];

    /** @var list<list<int|string>> */
    private array $cashRows = [];

    /** @var list<list<int>> */
    private array $rosterChecks = [];

    private MockDatabase $mockDb;

    /** 1-based cash insert that saves nothing or throws. 0 means every insert works. */
    private int $failCashInsertOnCall = 0;

    /** Thrown by the failing cash insert. Null makes it report 0 saved rows instead. */
    private ?\Exception $cashInsertError = null;

    private int $offerIdsMade = 0;

    protected function setUp(): void
    {
        $this->items = [];
        $this->cashRows = [];
        $this->rosterChecks = [];
        $this->mockDb = new MockDatabase();
        $this->failCashInsertOnCall = 0;
        $this->cashInsertError = null;
        $this->offerIdsMade = 0;
        Discord::init(false);
    }

    protected function tearDown(): void
    {
        Discord::init(false);
        LoggerFactory::reset();
    }

    // ── Whole offer ──────────────────────────────────────────────

    public function testOfferSavesEveryItemAndDescribesItInOrder(): void
    {
        $offer = $this->makeOffer();

        $result = $offer->createTradeOffer(self::fullTradeData());

        $this->assertSame([
            [self::OFFER_ID, 501, TradeItemType::Player, 'Metros', 'Stars', 'Stars'],
            [self::OFFER_ID, 61, TradeItemType::DraftPick, 'Metros', 'Stars', 'Stars'],
            [self::OFFER_ID, 14030, TradeItemType::Cash, 'Metros', 'Stars', 'Stars'],
            [self::OFFER_ID, 62, TradeItemType::DraftPick, 'Stars', 'Metros', 'Stars'],
            [self::OFFER_ID, 502, TradeItemType::Player, 'Stars', 'Metros', 'Stars'],
            [self::OFFER_ID, 30140, TradeItemType::Cash, 'Stars', 'Metros', 'Stars'],
        ], $this->items);
        $this->assertSame([
            [self::OFFER_ID, 'Metros', 'Stars', 110, 220, 330, 440, 550, 660],
            [self::OFFER_ID, 'Stars', 'Metros', 115, 0, 0, 0, 0, 0],
        ], $this->cashRows);

        $text = 'The Metros send PG Player 501 to the Stars.<br>'
            . 'The Metros send the Kings 2032 Round 1 draft pick to the Stars.<br>'
            . \Trading\CashTransactionHandler::formatCashTradeText(self::fullTradeData()['userSendsCash'], 'Metros', 'Stars', 2031)
            . 'The Stars send the Kings 2032 Round 1 draft pick to the Metros.<br>'
            . 'The Stars send PG Player 502 to the Metros.<br>'
            . \Trading\CashTransactionHandler::formatCashTradeText(self::fullTradeData()['partnerSendsCash'], 'Stars', 'Metros', 2031);
        $this->assertSame(['success' => true, 'tradeText' => $text, 'tradeOfferId' => self::OFFER_ID], $result);
        $this->assertSame([['Metros', 'Stars', $text, self::OFFER_ID]], $offer->notices);
    }

    // ── Failed save ──────────────────────────────────────────────

    public function testOfferIsRefusedWhenItsCashRowIsNotSaved(): void
    {
        $this->failCashInsertOnCall = 1;
        $offer = $this->makeOffer();

        $result = $offer->createTradeOffer(self::fullTradeData());

        $this->assertSame(['success' => false, 'error' => TradeOffer::SAVE_FAILED_ERROR], $result);
        $this->assertSame([], $offer->notices);
        $this->assertSame([
            [self::OFFER_ID, 501, TradeItemType::Player, 'Metros', 'Stars', 'Stars'],
            [self::OFFER_ID, 61, TradeItemType::DraftPick, 'Metros', 'Stars', 'Stars'],
        ], $this->items);
    }

    public function testFailedSaveRollsBackTheWholeOffer(): void
    {
        $this->failCashInsertOnCall = 1;

        $this->makeOffer()->createTradeOffer(self::fullTradeData());

        $this->assertSame(['BEGIN', 'ROLLBACK'], $this->transactionMarkers());
        $this->assertSame(1, $this->offerIdsMade);
    }

    public function testCashInsertErrorIsHiddenFromTheSenderAndLogged(): void
    {
        $this->failCashInsertOnCall = 1;
        $this->cashInsertError = new \RuntimeException('Failed to execute query: secret detail', 1003);
        $tradeLog = new TestHandler();
        LoggerFactory::forTesting($tradeLog);

        $result = $this->makeOffer(logger: LoggerFactory::getChannel('trade'))
            ->createTradeOffer(self::fullTradeData());

        $this->assertSame(['success' => false, 'error' => TradeOffer::SAVE_FAILED_ERROR], $result);
        $errors = array_values(array_filter(
            $tradeLog->getRecords(),
            static fn (\Monolog\LogRecord $record): bool => $record->level === \Monolog\Level::Error,
        ));
        $this->assertCount(1, $errors);
        $this->assertSame([
            'offering_team' => 'Metros',
            'listening_team' => 'Stars',
            'error' => 'Failed to execute query: secret detail',
        ], $errors[0]->context);
    }

    public function testOfferIsRefusedWhenOnlyTheSecondCashLegFails(): void
    {
        $this->failCashInsertOnCall = 2;
        $offer = $this->makeOffer();

        $result = $offer->createTradeOffer(self::fullTradeData());

        $this->assertSame(['success' => false, 'error' => TradeOffer::SAVE_FAILED_ERROR], $result);
        $this->assertSame([], $offer->notices);
        $this->assertSame(['BEGIN', 'ROLLBACK'], $this->transactionMarkers());
        $this->assertSame([
            [self::OFFER_ID, 501, TradeItemType::Player, 'Metros', 'Stars', 'Stars'],
            [self::OFFER_ID, 61, TradeItemType::DraftPick, 'Metros', 'Stars', 'Stars'],
            [self::OFFER_ID, 14030, TradeItemType::Cash, 'Metros', 'Stars', 'Stars'],
            [self::OFFER_ID, 62, TradeItemType::DraftPick, 'Stars', 'Metros', 'Stars'],
            [self::OFFER_ID, 502, TradeItemType::Player, 'Stars', 'Metros', 'Stars'],
        ], $this->items);
    }

    public function testSavedOfferIsCommittedBeforeTheNoticeGoesOut(): void
    {
        $offer = $this->makeOffer();
        $markersAtNotice = null;
        $offer->onNotice = function () use (&$markersAtNotice): void {
            $markersAtNotice = $this->transactionMarkers();
        };

        $offer->createTradeOffer(self::fullTradeData());

        $this->assertSame(['BEGIN', 'COMMIT'], $markersAtNotice);
        $this->assertCount(1, $offer->notices);
    }

    public function testOfferRefusedByValidationMakesNoOfferId(): void
    {
        $validator = self::createStub(TradeValidator::class);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::failure('too little cash'));

        $result = $this->makeOffer(validator: $validator)->createTradeOffer(self::fullTradeData());

        $this->assertFalse($result['success']);
        $this->assertSame(0, $this->offerIdsMade);
        $this->assertSame([], $this->transactionMarkers());
    }

    // ── Empty offer ──────────────────────────────────────────────

    /** @param array<string, mixed> $overrides */
    #[DataProvider('offerContents')]
    public function testOfferIsRefusedOnlyWhenItWouldSaveNothing(array $overrides, bool $accepted): void
    {
        $offer = $this->makeOffer();
        $data = self::tradeData();
        $data['switchCounter'] = 1;
        $data['fieldsCounter'] = 2;
        $data['type'] = [0 => '1', 1 => '1', 2 => '1'];
        $data['index'] = [0 => '501', 1 => '502', 2 => '503'];
        /** @var array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>} $data */
        $data = array_replace($data, $overrides);

        $result = $offer->createTradeOffer($data);

        $this->assertSame($accepted, $result['success']);
        if ($accepted) {
            $this->assertCount(1, $this->items);
            $this->assertCount(1, $offer->notices);
            return;
        }
        $this->assertSame(['success' => false, 'error' => TradeOffer::EMPTY_OFFER_ERROR], $result);
        $this->assertSame(0, $this->offerIdsMade);
        $this->assertSame([], $this->items);
        $this->assertSame([], $this->cashRows);
        $this->assertSame([], $offer->notices);
    }

    /** @return array<string, array{array<string, mixed>, bool}> */
    public static function offerContents(): array
    {
        $cash = static fn (int $year, int $amount): array => array_replace(array_fill(0, 7, 0), [$year => $amount]);

        return [
            'nothing selected' => [[], false],
            'rows present but unchecked' => [['check' => [0 => null, 1 => null]], false],
            'check value other than on' => [['check' => [0 => 'yes', 1 => 'ON']], false],
            'only a row past the form range checked' => [['check' => [2 => 'on']], false],
            'offering cash only in unsaved year 0' => [['userSendsCash' => $cash(0, 500)], false],
            'listening cash only in unsaved year 0' => [['partnerSendsCash' => $cash(0, 500)], false],
            'one offering item' => [['check' => [0 => 'on']], true],
            'one listening item' => [['check' => [1 => 'on']], true],
            'checked row counted by switchCounter alone' => [['switchCounter' => 2, 'fieldsCounter' => 1, 'check' => [1 => 'on'], 'index' => [0 => '501', 1 => '511']], true],
            'offering cash in year 1' => [['userSendsCash' => $cash(1, 100)], true],
            'offering cash in year 6' => [['userSendsCash' => $cash(6, 100)], true],
            'listening cash in year 1' => [['partnerSendsCash' => $cash(1, 100)], true],
        ];
    }

    public function testCashInAnUnsavedYearAddsNoCashItemToARealOffer(): void
    {
        $data = self::tradeData();
        $data['switchCounter'] = 1;
        $data['fieldsCounter'] = 1;
        $data['check'] = [0 => 'on'];
        $data['type'] = [0 => '1'];
        $data['index'] = [0 => '501'];
        $data['userSendsCash'] = [0 => 500, 1 => 0];

        $result = $this->makeOffer()->createTradeOffer($data);

        $this->assertTrue($result['success']);
        $this->assertSame([501], array_column($this->items, 1));
        $this->assertSame([], $this->cashRows);
    }

    // ── Roster count ─────────────────────────────────────────────

    public function testRosterCheckCountsOnlyCheckedPlayersOnEachSide(): void
    {
        $data = self::tradeData();
        // Rows 0-2 are the offering side. Rows 3-6 are the listening side.
        $data['switchCounter'] = 3;
        $data['fieldsCounter'] = 7;
        $data['check'] = [0 => 'on', 1 => 'on', 2 => null, 3 => 'on', 4 => 'on', 5 => 'on', 6 => null];
        $data['type'] = [0 => '1', 1 => '0', 2 => '1', 3 => '1', 4 => '1', 5 => '0', 6 => '1'];
        $data['index'] = [0 => '501', 1 => '61', 2 => '502', 3 => '503', 4 => '504', 5 => '62', 6 => '505'];

        $this->makeOffer()->createTradeOffer($data);

        $this->assertSame([[14, 3, 1, 2]], $this->rosterChecks);
    }

    public function testRowsOutsideTheFormRangeAreIgnored(): void
    {
        $data = self::tradeData();
        $data['switchCounter'] = 1;
        $data['fieldsCounter'] = 2;
        $data['check'] = [-1 => 'on', 0 => 'on', 1 => 'on', 2 => 'on'];
        $data['type'] = [-1 => '1', 0 => '1', 1 => '1', 2 => '1'];
        $data['index'] = [-1 => '900', 0 => '501', 1 => '502', 2 => '901'];

        $this->makeOffer()->createTradeOffer($data);

        $this->assertSame([[14, 3, 1, 1]], $this->rosterChecks);
        $this->assertSame([501, 502], array_column($this->items, 1));
    }

    public function testUnknownTeamsAreCheckedAsTeamZero(): void
    {
        $data = self::tradeData();
        $data['offeringTeam'] = 'Nobody';
        $data['listeningTeam'] = 'No One';

        $this->makeOffer()->createTradeOffer($data);

        $this->assertSame([[0, 0, 0, 0]], $this->rosterChecks);
    }

    // ── Cash item ID ─────────────────────────────────────────────

    public function testCashItemIdUsesZeroForAnUnknownTeam(): void
    {
        $offer = $this->makeOffer();

        $offer->exposeInsertCashTradeOffer(self::OFFER_ID, 'Nobody', 'Stars', [1 => 110], 'Stars');
        $offer->exposeInsertCashTradeOffer(self::OFFER_ID, 'Metros', 'Nobody', [1 => 110], 'Nobody');

        $this->assertSame([30, 14000], array_column($this->items, 1));
    }

    // ── Single steps ─────────────────────────────────────────────

    public function testEachStepRunsOnItsOwn(): void
    {
        $offer = $this->makeOffer();

        $this->assertSame(self::OFFER_ID, $offer->exposeGenerateTradeOfferId());
        $this->assertSame(
            ['success' => true, 'tradeText' => '', 'tradeOfferId' => 5],
            $offer->exposeInsertTradeOfferData(5, self::tradeData())
        );
        $this->assertSame(
            ['tradeText' => 'The Metros send PG Player 501 to the Stars.<br>'],
            $offer->exposeInsertTradeItem(5, 501, 1, 'Metros', 'Stars', 'Stars')
        );
    }

    public function testPickTextAddsTheNotesInItalics(): void
    {
        $offer = $this->makeOffer(pickNotes: 'Top 3 protected');

        $this->assertSame(
            'The Metros send the Kings 2032 Round 1 draft pick to the Stars.<br>'
                . '<em>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Top 3 protected</em><br>',
            $offer->exposeGetPickTradeText(61, 'Metros', 'Stars')
        );
    }

    public function testMissingPickOrPlayerHasNoText(): void
    {
        $offer = $this->makeOffer(assetsExist: false);

        $this->assertSame('', $offer->exposeGetPickTradeText(61, 'Metros', 'Stars'));
        $this->assertSame('', $offer->exposeGetPlayerTradeText(501, 'Metros', 'Stars'));
    }

    // ── Salary cap calculator ────────────────────────────────────

    public function testInjectedCapCalculatorFeedsTheCapCheck(): void
    {
        $capData = [
            'userCurrentSeasonCapTotal' => 1001,
            'partnerCurrentSeasonCapTotal' => 1002,
            'userCapSentToPartner' => 1003,
            'partnerCapSentToUser' => 1004,
        ];
        $calculator = $this->createMock(TradeCapCalculatorInterface::class);
        $calculator->expects($this->once())->method('calculateSalaryCapData')->willReturn($capData);
        $validator = $this->createMock(TradeValidator::class);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateRosterLimits')->willReturn(ValidationResult::success());
        $validator->expects($this->once())->method('validateSalaryCaps')->with($capData)->willReturn(self::capOk());

        $this->makeOffer(calculator: $calculator, validator: $validator)->createTradeOffer(self::tradeData());
    }

    public function testDefaultCapCalculatorReadsTheInjectedSalaryRepository(): void
    {
        $salaryCap = $this->createMock(SalaryCapRepositoryInterface::class);
        $salaryCap->expects($this->atLeastOnce())->method('getTeamTotalSalary')->willReturn(0);

        $this->makeOffer(salaryCap: $salaryCap)->createTradeOffer(self::tradeData());
    }

    // ── Discord notice ───────────────────────────────────────────

    public function testNoticeIsSkippedWithAWarningWhenDiscordIsOff(): void
    {
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->once())->method('warning')->with(
            'Discord notification skipped: Discord class not initialized',
            ['trade_id' => self::OFFER_ID]
        );
        $offer = $this->makeOffer(logger: $logger);
        $offer->turnDiscordOff();

        $offer->exposeSendTradeNotification(self::tradeData(), 'text', self::OFFER_ID);
    }

    /** @return array<string, array{?int}> */
    public static function missingDiscordIds(): array
    {
        return ['no ID saved' => [null], 'ID saved as zero' => [0]];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('missingDiscordIds')]
    public function testNoticeIsSkippedWithAWarningWhenTheTeamHasNoDiscordId(?int $discordId): void
    {
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->once())->method('warning')->with(
            'Discord notification skipped: no Discord ID for team',
            ['trade_id' => self::OFFER_ID, 'team' => 'Stars']
        );

        $this->makeOffer(logger: $logger, discordId: $discordId)
            ->exposeSendTradeNotification(self::tradeData(), 'text', self::OFFER_ID);
    }

    public function testNoticeToATeamWithADiscordIdLogsNoWarning(): void
    {
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->never())->method('warning');
        $logger->expects($this->never())->method('error');

        $this->makeOffer(logger: $logger, discordId: 123456789)
            ->exposeSendTradeNotification(self::tradeData(), 'text', self::OFFER_ID);
    }

    /**
     * On production a missing ID must stop before the DM call. Discord::sendTradeDM()
     * would log its own skip and return before any network call, so its silence proves
     * TradeOffer stopped first.
     */
    public function testNoticeWithoutADiscordIdNeverReachesTheDmCallOnProduction(): void
    {
        $discordLog = new TestHandler();
        LoggerFactory::forTesting($discordLog);
        $offer = $this->makeOffer(discordId: null);
        Discord::init(true);

        $offer->exposeSendTradeNotification(self::tradeData(), 'text', self::OFFER_ID);

        $this->assertFalse($discordLog->hasWarningThatContains('sendTradeDM skipped'));
    }

    // ── Helpers ──────────────────────────────────────────────────

    /** @return list<string> */
    private function transactionMarkers(): array
    {
        return array_values(array_intersect($this->mockDb->getOperationLog(), ['BEGIN', 'COMMIT', 'ROLLBACK']));
    }

    private function makeOffer(
        ?TradeCapCalculatorInterface $calculator = null,
        ?TradeValidator $validator = null,
        ?BuyoutLedgerRepositoryInterface $ledger = null,
        ?LoggerInterface $logger = null,
        ?int $discordId = null,
        ?string $pickNotes = null,
        bool $assetsExist = true,
        ?SalaryCapRepositoryInterface $salaryCap = null,
    ): TradeOfferEffectsDouble {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturnCallback(
            static fn (string $name): ?int => self::TEAM_IDS[$name] ?? null
        );
        $teams->method('getTeamDiscordID')->willReturn($discordId);

        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('generateNextTradeOfferId')->willReturnCallback(function (): int {
            $this->offerIdsMade++;
            return self::OFFER_ID;
        });
        $offers->method('insertTradeItem')->willReturnCallback(
            function (int $offerId, int $itemId, TradeItemType $type, string $from, string $to, string $approval): int {
                $this->items[] = [$offerId, $itemId, $type, $from, $to, $approval];
                return 1;
            }
        );

        $assets = self::createStub(TradeAssetRepositoryInterface::class);
        // The Metros own players 501 and 511 and pick 61. The Stars own every other id.
        $assets->method('getPlayerById')->willReturnCallback(
            static fn (int $pid): ?array => $assetsExist ? [
                'pid' => $pid,
                'pos' => 'PG',
                'name' => 'Player ' . $pid,
                'teamid' => self::TEAM_IDS[in_array($pid, [501, 511], true) ? 'Metros' : 'Stars'],
                'ordinal' => 1,
                'retired' => 0,
            ] : null
        );
        $assets->method('getDraftPickById')->willReturnCallback(
            static fn (int $pickId): ?array => $assetsExist ? [
                'teampick' => 'Kings',
                'year' => '2032',
                'round' => '1',
                'notes' => $pickNotes,
                'owner_teamid' => self::TEAM_IDS[$pickId === 61 ? 'Metros' : 'Stars'],
            ] : null
        );

        $cash = self::createStub(TradeCashRepositoryInterface::class);
        $cash->method('insertCashTradeOffer')->willReturnCallback(function (int|string ...$row): int {
            $this->cashRows[] = array_values($row);
            if (count($this->cashRows) === $this->failCashInsertOnCall) {
                if ($this->cashInsertError !== null) {
                    throw $this->cashInsertError;
                }
                return 0;
            }
            return 1;
        });

        if ($validator === null) {
            $validator = self::createStub(TradeValidator::class);
            $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
            $validator->method('validateSalaryCaps')->willReturn(self::capOk());
            $validator->method('getCurrentSeasonCashConsiderations')->willReturn(['cashSentToThem' => 0, 'cashSentToMe' => 0]);
            $validator->method('validateRosterLimits')->willReturnCallback(function (int ...$args): ValidationResult {
                $this->rosterChecks[] = array_values($args);
                return ValidationResult::success();
            });
        }

        $season = self::createStub(Season::class);
        $season->endingYear = 2031;

        return new TradeOfferEffectsDouble(
            $this->mockDb,
            $teams,
            $offers,
            $assets,
            $cash,
            $ledger ?? self::createStub(BuyoutLedgerRepositoryInterface::class),
            $season,
            $validator,
            $logger ?? self::createStub(LoggerInterface::class),
            $calculator,
            $salaryCap ?? self::createStub(SalaryCapRepositoryInterface::class),
        );
    }

    /** @return ValidationResultWithContext<array{userPostTradeCapTotal: int, partnerPostTradeCapTotal: int}> */
    private static function capOk(): ValidationResultWithContext
    {
        return ValidationResultWithContext::success(['userPostTradeCapTotal' => 0, 'partnerPostTradeCapTotal' => 0]);
    }

    /**
     * @return array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>}
     */
    private static function tradeData(): array
    {
        return [
            'offeringTeam' => 'Metros',
            'listeningTeam' => 'Stars',
            'switchCounter' => 0,
            'fieldsCounter' => 0,
            'check' => [],
            'index' => [],
            'type' => [],
            'contract' => [],
            'userSendsCash' => [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
            'partnerSendsCash' => [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
        ];
    }

    /**
     * Two items and cash from each side.
     *
     * @return array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>}
     */
    private static function fullTradeData(): array
    {
        $data = self::tradeData();
        $data['switchCounter'] = 2;
        $data['fieldsCounter'] = 4;
        $data['check'] = [0 => 'on', 1 => 'on', 2 => 'on', 3 => 'on'];
        $data['type'] = [0 => '1', 1 => '0', 2 => '0', 3 => '1'];
        $data['index'] = [0 => '501', 1 => '61', 2 => '62', 3 => '502'];
        $data['userSendsCash'] = [1 => 110, 2 => 220, 3 => 330, 4 => 440, 5 => 550, 6 => 660];
        $data['partnerSendsCash'] = [1 => 115, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        return $data;
    }
}

/**
 * Records the notice createTradeOffer() sends, and opens the protected steps so a
 * test can run the real code of each one alone.
 *
 * @phpstan-import-type TradeFormData from TradeOffer
 */
class TradeOfferEffectsDouble extends TradeOffer
{
    /** @var list<array{string, string, string, int}> */
    public array $notices = [];

    /** Runs when the notice goes out, so a test can see what was already committed. */
    public ?\Closure $onNotice = null;

    public function turnDiscordOff(): void
    {
        $this->discord = null;
    }

    protected function sendTradeNotification(array $tradeData, string $tradeText, int $tradeOfferId): void
    {
        $this->notices[] = [$tradeData['offeringTeam'], $tradeData['listeningTeam'], $tradeText, $tradeOfferId];
        if ($this->onNotice !== null) {
            ($this->onNotice)();
        }
    }

    /** @param TradeFormData $tradeData */
    public function exposeSendTradeNotification(array $tradeData, string $tradeText, int $tradeOfferId): void
    {
        parent::sendTradeNotification($tradeData, $tradeText, $tradeOfferId);
    }

    public function exposeGenerateTradeOfferId(): int
    {
        return $this->generateTradeOfferId();
    }

    /**
     * @param TradeFormData $tradeData
     * @return array{success: bool, tradeText: string, tradeOfferId: int}
     */
    public function exposeInsertTradeOfferData(int $tradeOfferId, array $tradeData): array
    {
        return $this->insertTradeOfferData($tradeOfferId, $tradeData);
    }

    /** @return array{tradeText: string} */
    public function exposeInsertTradeItem(int $tradeOfferId, int $itemId, int $assetType, string $from, string $to, string $approval): array
    {
        return $this->insertTradeItem($tradeOfferId, $itemId, $assetType, $from, $to, $approval);
    }

    /**
     * @param array<int, int> $cashAmounts
     * @return array{tradeText: string}
     */
    public function exposeInsertCashTradeOffer(int $tradeOfferId, string $from, string $to, array $cashAmounts, string $approval): array
    {
        return $this->insertCashTradeOffer($tradeOfferId, $from, $to, $cashAmounts, $approval);
    }

    public function exposeGetPickTradeText(int $pickId, string $from, string $to): string
    {
        return $this->getPickTradeText($pickId, $from, $to);
    }

    public function exposeGetPlayerTradeText(int $playerId, string $from, string $to): string
    {
        return $this->getPlayerTradeText($playerId, $from, $to);
    }
}
