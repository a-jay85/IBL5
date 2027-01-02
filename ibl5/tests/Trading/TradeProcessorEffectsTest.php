<?php

declare(strict_types=1);

namespace Tests\Trading;

use Logging\LoggerFactory;
use Monolog\Handler\TestHandler;
use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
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
 * Pins what an accepted trade writes and announces: the cash salary rows, the new
 * owner of each asset, the transaction order, the news story, the email and the
 * teams looked up for the Discord post.
 *
 * @covers \Trading\TradeProcessor
 */
class TradeProcessorEffectsTest extends TestCase
{
    private const OFFER_ID = 42;

    private const TEAM_IDS = ['Metros' => 14, 'Stars' => 3, 'Kings' => 8];

    private MockDatabase $db;

    /** @var list<array<string, mixed>> */
    private array $cashRows = [];

    /** @var list<list<int|string>> */
    private array $assetMoves = [];

    /** @var list<string> */
    private array $discordLookups = [];

    protected function setUp(): void
    {
        $this->db = new MockDatabase();
        $this->cashRows = [];
        $this->assetMoves = [];
        $this->discordLookups = [];
    }

    // ── Cash rows ────────────────────────────────────────────────

    public function testCashLegWritesEachYearToItsOwnSalaryColumn(): void
    {
        $processor = $this->makeProcessor([], ['cash' => self::cashRow(110, 220, 330, 440, 550, 660)]);

        $result = $processor->exposeProcessCashTransaction(140030, 'Metros', 'Stars', self::OFFER_ID);

        $this->assertTrue($result['success']);
        $this->assertSame([
            self::ledgerRow(14, 'Cash to Stars', 3, 6, [110, 220, 330, 440, 550, 660]),
            self::ledgerRow(3, 'Cash from Metros', 14, 6, [-110, -220, -330, -440, -550, -660]),
        ], $this->cashRows);
        // The injected season's ending year (2031) dates the text.
        $this->assertStringContainsString('2030-2031', $result['tradeLine']);
    }

    public function testCashLegTreatsMissingYearsAsZero(): void
    {
        $processor = $this->makeProcessor([], ['cash' => self::cashRow(null, null, null, null, null, null)]);

        $processor->exposeProcessCashTransaction(140030, 'Metros', 'Stars', self::OFFER_ID);

        $this->assertCount(2, $this->cashRows);
        foreach ($this->cashRows as $row) {
            for ($year = 1; $year <= 6; $year++) {
                $this->assertSame(0, $row['salary_yr' . $year], 'salary_yr' . $year);
            }
        }
    }

    // ── New owner of a moved asset ───────────────────────────────

    public function testPlayerAndPickMoveToTheListeningTeamsId(): void
    {
        $processor = $this->makeProcessor([
            self::leg(501, TradeItemType::Player->value, 'Metros', 'Stars'),
            self::leg(77, TradeItemType::DraftPick->value, 'Stars', 'Metros'),
        ]);

        $this->assertTrue($processor->processTrade(self::OFFER_ID)['success']);

        $this->assertSame([
            ['player', 501, 3, 14],
            ['pick', 77, 'Metros', 14, 3],
        ], $this->assetMoves);
    }

    public function testUnknownListeningTeamRefusesPlayerLegWithoutMove(): void
    {
        $processor = $this->makeProcessor([self::leg(501, TradeItemType::Player->value, 'Metros', 'Nobody')]);

        $this->assertSame(
            ['success' => false, 'error' => TradeProcessor::ASSET_NOT_OWNED_ERROR],
            $processor->processTrade(self::OFFER_ID)
        );
        $this->assertSame([], $this->assetMoves);
        $this->assertNotContains('COMMIT', $this->db->getOperationLog());
    }

    public function testUnknownListeningTeamRefusesPickLegWithoutMove(): void
    {
        $processor = $this->makeProcessor([self::leg(77, TradeItemType::DraftPick->value, 'Metros', 'Nobody')]);

        $this->assertSame(
            ['success' => false, 'error' => TradeProcessor::ASSET_NOT_OWNED_ERROR],
            $processor->processTrade(self::OFFER_ID)
        );
        $this->assertSame([], $this->assetMoves);
        $this->assertNotContains('COMMIT', $this->db->getOperationLog());
    }

    public function testUnknownItemTypeReportsFailureWithNoTradeLine(): void
    {
        $processor = $this->makeProcessor([]);

        $this->assertSame(
            ['success' => false, 'tradeLine' => ''],
            $processor->exposeProcessTradeItem(1, 'unknown', 'Metros', 'Stars', self::OFFER_ID)
        );
    }

    // ── Transaction order ────────────────────────────────────────

    public function testSuccessfulTradeOpensAndCommitsOneTransaction(): void
    {
        $processor = $this->makeProcessor([self::leg(501, TradeItemType::Player->value, 'Metros', 'Stars')]);

        $processor->processTrade(self::OFFER_ID);

        $this->assertSame(['BEGIN', 'COMMIT'], $this->db->getOperationLog());
    }

    public function testOfferWithNoRowsRollsBack(): void
    {
        $processor = $this->makeProcessor([]);

        $this->assertFalse($processor->processTrade(self::OFFER_ID)['success']);

        $this->assertSame(['BEGIN', 'ROLLBACK'], $this->db->getOperationLog());
    }

    public function testCashLegWithItsRowCommitsAndIsAnnounced(): void
    {
        $processor = $this->makeProcessor([
            self::leg(501, TradeItemType::Player->value, 'Metros', 'Stars'),
            self::leg(140030, TradeItemType::Cash->value, 'Metros', 'Stars'),
        ], ['cash' => self::cashRow(110, 0, 0, 0, 0, 0)]);

        $result = $processor->processTrade(self::OFFER_ID);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('send 110 in cash to the Stars', $result['storytext'] ?? '');
        $this->assertCount(2, $this->cashRows);
        $this->assertSame(['BEGIN', 'COMMIT'], $this->db->getOperationLog());
    }

    public function testMissingCashRowRollsBackTheWholeTrade(): void
    {
        $processor = $this->makeProcessor([
            self::leg(501, TradeItemType::Player->value, 'Metros', 'Stars'),
            self::leg(140030, TradeItemType::Cash->value, 'Metros', 'Stars'),
        ]);

        $this->assertRefused($processor, TradeProcessor::CASH_NOT_RECORDED_ERROR);
        $this->assertSame([], $this->cashRows);
    }

    /** The cash step reports failure when a ledger insert writes no row. It still returns a trade line. */
    public function testFailedCashLedgerInsertRollsBackTheWholeTrade(): void
    {
        $processor = $this->makeProcessor([
            self::leg(501, TradeItemType::Player->value, 'Metros', 'Stars'),
            self::leg(140030, TradeItemType::Cash->value, 'Metros', 'Stars'),
        ]);
        $processor->cashResult = ['success' => false, 'tradeLine' => 'The Metros send 110 in cash.<br>'];

        $this->assertRefused($processor, TradeProcessor::CASH_NOT_RECORDED_ERROR);
    }

    public function testUnknownItemTypeRollsBackTheWholeTrade(): void
    {
        $processor = $this->makeProcessor([
            self::leg(501, TradeItemType::Player->value, 'Metros', 'Stars'),
            self::leg(1, 'unknown', 'Metros', 'Stars'),
        ]);

        $this->assertRefused($processor, TradeProcessor::ITEM_NOT_PROCESSED_ERROR);
    }

    // ── Parties, story and audit record ──────────────────────────

    public function testTwoTeamTradeNamesEachPartyOnceAndTitlesFromTheLastRow(): void
    {
        $processor = $this->makeProcessor([
            self::leg(501, TradeItemType::Player->value, 'Metros', 'Stars'),
            self::leg(502, TradeItemType::Player->value, 'Stars', 'Metros'),
        ]);

        $result = $processor->processTrade(self::OFFER_ID);

        $text = 'The Metros send PG Player 501 to the Stars.<br>'
            . 'The Stars send PG Player 502 to the Metros.<br>';
        $title = 'Stars and Metros make a trade.';
        $this->assertSame(['success' => true, 'storytext' => $text, 'storytitle' => $title], $result);
        $this->assertSame([[$title, $text]], $processor->stories);
        $this->assertSame([[['Metros', 'Stars'], 'Stars', 'Metros', $text]], $processor->notifications);
    }

    public function testThreeTeamTradeTitlesEveryParty(): void
    {
        $processor = $this->makeProcessor([
            self::leg(501, TradeItemType::Player->value, 'Metros', 'Stars'),
            self::leg(502, TradeItemType::Player->value, 'Stars', 'Kings'),
        ]);

        $result = $processor->processTrade(self::OFFER_ID);

        $this->assertSame('Metros, Stars and Kings make a trade.', $result['storytitle'] ?? null);
        $this->assertSame(['Metros', 'Stars', 'Kings'], $processor->notifications[0][0]);
    }

    public function testAuditRecordHoldsTheWholeTrade(): void
    {
        $audit = $this->createMock(LoggerInterface::class);
        $audit->expects($this->once())->method('info')->with('trade_executed', [
            'action' => 'trade_executed',
            'offer_id' => self::OFFER_ID,
            'offering_team' => 'Metros',
            'listening_team' => 'Stars',
            'story_title' => 'Metros and Stars make a trade.',
        ]);
        $processor = $this->makeProcessor(
            [self::leg(501, TradeItemType::Player->value, 'Metros', 'Stars')],
            ['audit' => $audit]
        );

        $processor->processTrade(self::OFFER_ID);
    }

    // ── News story and email ─────────────────────────────────────

    public function testNewsStoryGoesToTradeNewsAndEmailsTheLeague(): void
    {
        $savedTransport = getenv('MAIL_TRANSPORT');
        $mailLog = new TestHandler();
        putenv('MAIL_TRANSPORT=log');
        LoggerFactory::forTesting($mailLog);

        try {
            $this->makeProcessor([])->exposeCreateNewsStory('A title', 'Some text');
        } finally {
            putenv($savedTransport === false ? 'MAIL_TRANSPORT' : 'MAIL_TRANSPORT=' . $savedTransport);
            LoggerFactory::reset();
        }

        $bound = $this->db->getLastBoundParams();
        $this->assertSame(2, $bound[0], 'category 2 is Trade News');
        $this->assertSame('A title', $bound[2]);
        $this->assertSame('Some text', $bound[4]);
        $this->assertSame(31, $bound[5], 'topic 31 is IBL News');

        $mails = array_values(array_filter(
            $mailLog->getRecords(),
            static fn (\Monolog\LogRecord $record): bool => $record->channel === 'mail'
        ));
        $this->assertCount(1, $mails);
        $this->assertSame([
            'to' => 'ibldepthcharts@gmail.com',
            'from' => 'trades@iblhoops.net',
            'subject' => 'A title',
            'body_length' => 9,
        ], $mails[0]->context);
    }

    // ── Discord lookups ──────────────────────────────────────────

    public function testTwoTeamNoticeLooksUpTheOfferingThenTheListeningTeam(): void
    {
        $this->makeProcessor([])->exposeSendNotifications(['Metros', 'Stars'], 'Stars', 'Metros', 'text');

        $this->assertSame(['Stars', 'Metros'], $this->discordLookups);
    }

    public function testThreeTeamNoticeLooksUpEveryParty(): void
    {
        $this->makeProcessor([])->exposeSendNotifications(['Metros', 'Stars', 'Kings'], 'Stars', 'Kings', 'text');

        $this->assertSame(['Metros', 'Stars', 'Kings'], $this->discordLookups);
    }

    // ── Helpers ──────────────────────────────────────────────────

    private function assertRefused(TradeProcessorEffectsDouble $processor, string $error): void
    {
        $this->assertSame(['success' => false, 'error' => $error], $processor->processTrade(self::OFFER_ID));
        $this->assertSame(['BEGIN', 'ROLLBACK'], $this->db->getOperationLog());
        $this->assertSame([], $processor->stories);
        $this->assertSame([], $processor->notifications);
    }

    /**
     * @param list<array{itemid: int, itemtype: string, trade_from: string, trade_to: string}> $legs
     * @param array{cash?: array<string, int|string|null>, audit?: LoggerInterface} $options
     */
    private function makeProcessor(array $legs, array $options = []): TradeProcessorEffectsDouble
    {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturnCallback(
            static fn (string $name): ?int => self::TEAM_IDS[$name] ?? null
        );
        $teams->method('getTeamDiscordID')->willReturnCallback(function (string $name): ?int {
            $this->discordLookups[] = $name;
            return null;
        });

        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('getTradesByOfferIdForUpdate')->willReturn($legs);

        $assets = self::createStub(TradeAssetRepositoryInterface::class);
        $assets->method('getPlayerById')->willReturnCallback(
            static fn (int $pid): array => ['pid' => $pid, 'pos' => 'PG', 'name' => 'Player ' . $pid]
        );
        $assets->method('getDraftPickById')->willReturn(['year' => '2032', 'teampick' => 'Kings', 'round' => '1']);
        $assets->method('updatePlayerTeam')->willReturnCallback(function (int $pid, int $to, int $from, bool $contractYearsAdvanced): int {
            $this->assetMoves[] = ['player', $pid, $to, $from];
            return 1;
        });
        $assets->method('updateDraftPickOwnerById')->willReturnCallback(
            function (int $pickId, string $owner, int $to, int $from): int {
                $this->assetMoves[] = ['pick', $pickId, $owner, $to, $from];
                return 1;
            }
        );

        $cash = self::createStub(TradeCashRepositoryInterface::class);
        $cash->method('getCashTransactionByOffer')->willReturn($options['cash'] ?? null);

        $ledger = self::createStub(BuyoutLedgerRepositoryInterface::class);
        $ledger->method('insertCashConsideration')->willReturnCallback(function (array $row): int {
            $this->cashRows[] = $row;
            return 1;
        });

        $season = self::createStub(Season::class);
        $season->endingYear = 2031;

        return new TradeProcessorEffectsDouble(
            $this->db,
            $teams,
            $offers,
            $assets,
            $cash,
            $ledger,
            $season,
            $options['audit'] ?? self::createStub(LoggerInterface::class),
            self::createStub(LoggerInterface::class),
        );
    }

    /** @return array{itemid: int, itemtype: string, trade_from: string, trade_to: string} */
    private static function leg(int $itemId, string $type, string $from, string $to): array
    {
        return ['itemid' => $itemId, 'itemtype' => $type, 'trade_from' => $from, 'trade_to' => $to];
    }

    /** @return array<string, int|string|null> */
    private static function cashRow(?int $y1, ?int $y2, ?int $y3, ?int $y4, ?int $y5, ?int $y6): array
    {
        return [
            'trade_offer_id' => self::OFFER_ID,
            'sending_team' => 'Metros',
            'receiving_team' => 'Stars',
            'salary_yr1' => $y1,
            'salary_yr2' => $y2,
            'salary_yr3' => $y3,
            'salary_yr4' => $y4,
            'salary_yr5' => $y5,
            'salary_yr6' => $y6,
        ];
    }

    /**
     * @param array{int, int, int, int, int, int} $years
     * @return array<string, int|string>
     */
    private static function ledgerRow(int $teamId, string $label, int $counterparty, int $totalYears, array $years): array
    {
        return [
            'teamid' => $teamId,
            'type' => 'cash',
            'label' => $label,
            'counterparty_teamid' => $counterparty,
            'trade_offer_id' => self::OFFER_ID,
            'cy' => 1,
            'cyt' => $totalYears,
            'salary_yr1' => $years[0],
            'salary_yr2' => $years[1],
            'salary_yr3' => $years[2],
            'salary_yr4' => $years[3],
            'salary_yr5' => $years[4],
            'salary_yr6' => $years[5],
        ];
    }
}

/**
 * Records the story and the notice processTrade() sends, and opens the protected
 * steps so a test can run the real code of each one alone.
 */
class TradeProcessorEffectsDouble extends TradeProcessor
{
    /** @var list<array{string, string}> */
    public array $stories = [];

    /** @var list<array{list<string>, string, string, string}> */
    public array $notifications = [];

    /** @var array{success: bool, tradeLine: string}|null Set to replace the cash step's own result. */
    public ?array $cashResult = null;

    protected function processCashTransaction(int $itemId, string $offeringTeamName, string $listeningTeamName, int $offerId): array
    {
        return $this->cashResult
            ?? parent::processCashTransaction($itemId, $offeringTeamName, $listeningTeamName, $offerId);
    }

    protected function createNewsStory(string $storytitle, string $storytext): void
    {
        $this->stories[] = [$storytitle, $storytext];
    }

    protected function sendNotifications(array $parties, string $offeringTeamName, string $listeningTeamName, string $storytext): void
    {
        $this->notifications[] = [$parties, $offeringTeamName, $listeningTeamName, $storytext];
    }

    public function exposeCreateNewsStory(string $title, string $text): void
    {
        parent::createNewsStory($title, $text);
    }

    /** @param list<string> $parties */
    public function exposeSendNotifications(array $parties, string $offering, string $listening, string $text): void
    {
        parent::sendNotifications($parties, $offering, $listening, $text);
    }

    /** @return array{success: bool, tradeLine: string, error?: string} */
    public function exposeProcessTradeItem(int $itemId, string $type, string $from, string $to, int $offerId): array
    {
        return $this->processTradeItem($itemId, $type, $from, $to, $offerId);
    }

    /** @return array{success: bool, tradeLine: string} */
    public function exposeProcessCashTransaction(int $itemId, string $from, string $to, int $offerId): array
    {
        return $this->processCashTransaction($itemId, $from, $to, $offerId);
    }
}
