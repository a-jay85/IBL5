<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\PreserveGlobalState;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Tests\Trading\Doubles\DiscordRecorder;
use Tests\WideUnit\Mocks\MockDatabase;
use Trading\Contracts\BuyoutLedgerRepositoryInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeCapCalculatorInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\TradeDecisionService;
use Trading\TradeOffer;
use Trading\TradeProcessor;
use Trading\TradeValidator;

/**
 * Pins the exact Discord channels, recipients and message text for an accepted,
 * declined and newly offered trade.
 *
 * Each test runs in its own process so a recording stand-in can take the place of
 * Discord\Discord before the real class loads. Nothing here reaches Discord.
 *
 * @covers \Trading\TradeProcessor
 * @covers \Trading\TradeDecisionService
 * @covers \Trading\TradeOffer
 */
#[RunTestsInSeparateProcesses]
#[PreserveGlobalState(false)]
class TradeDiscordMessagesTest extends TestCase
{
    private const STORY = 'The Metros send PG Player 501 to the Stars.';

    private const ALL_IDS = ['Metros' => 111, 'Stars' => 222, 'Kings' => 333];

    private const DECLINED_BY_METROS_GM = "Sorry, trade proposal declined by <@!111>.\n"
        . '[Click/tap to counter-offer](http://www.iblhoops.net/ibl5/modules.php?name=Trading&op=offertrade&partner=Metros)';

    protected function setUp(): void
    {
        // Fail before any send if the real class got there first.
        if (class_exists('Discord\Discord', false) || !class_alias(DiscordRecorder::class, 'Discord\Discord')) {
            throw new \LogicException('The recording stand-in could not take the place of Discord.');
        }
    }

    // ── Accepted trade ───────────────────────────────────────────

    public function testTwoTeamTradeMentionsBothGmsAndRepeatsTheStoryInGeneralChat(): void
    {
        $this->makeProcessor(self::ALL_IDS, 'iblhoops.net')
            ->exposeSendNotifications(['Metros', 'Stars'], 'Metros', 'Stars', self::STORY);

        $this->assertSame([
            ['#trades', "<@!111> and <@!222> agreed to a trade:\n" . self::STORY],
            ['#general-chat', self::STORY],
        ], DiscordRecorder::$channelPosts);
    }

    /** @return array<string, array{array<string, int>}> */
    public static function incompleteTwoTeamIds(): array
    {
        return [
            'offering GM has no ID' => [['Stars' => 222]],
            'listening GM has no ID' => [['Metros' => 111]],
            'neither GM has an ID' => [[]],
        ];
    }

    /** @param array<string, int> $ids */
    #[DataProvider('incompleteTwoTeamIds')]
    public function testTwoTeamTradeNamesTheTeamsWhenAnIdIsMissing(array $ids): void
    {
        $this->makeProcessor($ids, 'iblhoops.net')
            ->exposeSendNotifications(['Metros', 'Stars'], 'Metros', 'Stars', self::STORY);

        $this->assertSame([
            ['#trades', "Metros and Stars agreed to a trade:\n" . self::STORY],
            ['#general-chat', self::STORY],
        ], DiscordRecorder::$channelPosts);
    }

    public function testThreeTeamTradeListsEveryPartyAndNamesTheOneWithoutAnId(): void
    {
        $this->makeProcessor(['Metros' => 111, 'Kings' => 333], 'iblhoops.net')
            ->exposeSendNotifications(['Metros', 'Stars', 'Kings'], 'Metros', 'Stars', self::STORY);

        $this->assertSame([
            ['#trades', "<@!111>, Stars and <@!333> agreed to a trade:\n" . self::STORY],
            ['#general-chat', self::STORY],
        ], DiscordRecorder::$channelPosts);
    }

    /** @return array<string, array{string}> */
    public static function localServerNames(): array
    {
        return ['localhost' => ['localhost'], 'loopback address' => ['127.0.0.1']];
    }

    #[DataProvider('localServerNames')]
    public function testLocalServerPostsOnlyToTheTradesChannel(string $serverName): void
    {
        $this->makeProcessor(self::ALL_IDS, $serverName)
            ->exposeSendNotifications(['Metros', 'Stars'], 'Metros', 'Stars', self::STORY);

        $this->assertSame(
            [['#trades', "<@!111> and <@!222> agreed to a trade:\n" . self::STORY]],
            DiscordRecorder::$channelPosts
        );
    }

    public function testFailedTradeAnnouncementIsLoggedAndDoesNotEscape(): void
    {
        DiscordRecorder::$sendFailure = new \RuntimeException('webhook down');
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->once())->method('error')
            ->with('Discord notification failed', ['error' => 'webhook down']);

        $this->makeProcessor(self::ALL_IDS, 'iblhoops.net', $logger)
            ->exposeSendNotifications(['Metros', 'Stars'], 'Metros', 'Stars', self::STORY);

        $this->assertSame([], DiscordRecorder::$channelPosts);
    }

    public function testNothingIsAnnouncedWhenDiscordIsUnavailable(): void
    {
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->never())->method('error');
        $processor = $this->makeProcessor(self::ALL_IDS, 'iblhoops.net', $logger);
        $processor->turnDiscordOff();

        $processor->exposeSendNotifications(['Metros', 'Stars'], 'Metros', 'Stars', self::STORY);

        $this->assertSame([], DiscordRecorder::$channelPosts);
    }

    // ── Declined offer ───────────────────────────────────────────

    /** @return array<string, array{string, string}> */
    public static function offerDirections(): array
    {
        return [
            'the first item leaves the acting team' => ['Metros', 'Stars'],
            'the first item goes to the acting team' => ['Stars', 'Metros'],
        ];
    }

    #[DataProvider('offerDirections')]
    public function testDeclineIsSentToTheOtherGm(string $from, string $to): void
    {
        $this->rejectAsMetros(
            [['tradeofferid' => 42, 'trade_from' => $from, 'trade_to' => $to, 'approval' => 'Metros']],
            self::ALL_IDS
        );

        $this->assertSame([['222', self::DECLINED_BY_METROS_GM]], DiscordRecorder::$dms);
    }

    #[DataProvider('offerDirections')]
    public function testWithdrawalTellsTheOtherGmWithoutACounterOffer(string $from, string $to): void
    {
        $this->rejectAsMetros(
            [['tradeofferid' => 42, 'trade_from' => $from, 'trade_to' => $to, 'approval' => 'Stars']],
            self::ALL_IDS
        );

        $this->assertSame([['222', 'Trade offer withdrawn by <@!111>.']], DiscordRecorder::$dms);
    }

    public function testDeclineNamesTheTeamWhenTheDeclinerHasNoDiscordId(): void
    {
        $this->rejectAsMetros(
            [['tradeofferid' => 42, 'trade_from' => 'Stars', 'trade_to' => 'Metros', 'approval' => 'Metros']],
            ['Stars' => 222]
        );

        $this->assertSame(
            [['222', str_replace('<@!111>', 'Metros', self::DECLINED_BY_METROS_GM)]],
            DiscordRecorder::$dms
        );
    }

    public function testWithdrawalNamesTheTeamWhenTheProposerHasNoDiscordId(): void
    {
        $this->rejectAsMetros(
            [['tradeofferid' => 42, 'trade_from' => 'Metros', 'trade_to' => 'Stars', 'approval' => 'Stars']],
            ['Stars' => 222]
        );

        $this->assertSame([['222', 'Trade offer withdrawn by Metros.']], DiscordRecorder::$dms);
    }

    /** @return array<string, array{array<string, string>}> */
    public static function approvalsThatNameNoTeam(): array
    {
        return [
            'no approval key' => [[]],
            'empty approval' => [['approval' => '']],
            'test approval' => [['approval' => 'test']],
        ];
    }

    /** @param array<string, string> $approval */
    #[DataProvider('approvalsThatNameNoTeam')]
    public function testOfferThatNamesNoApproverKeepsTheDeclineMessage(array $approval): void
    {
        $this->rejectAsMetros(
            [['tradeofferid' => 42, 'trade_from' => 'Metros', 'trade_to' => 'Stars'] + $approval],
            self::ALL_IDS
        );

        $this->assertSame([['222', self::DECLINED_BY_METROS_GM]], DiscordRecorder::$dms);
    }

    // ── New offer ────────────────────────────────────────────────

    public function testNewOfferIsSentToTheListeningGmAsPlainText(): void
    {
        $this->makeOffer(self::ALL_IDS)->exposeSendTradeNotification(
            self::tradeData(),
            'The Metros send a pick.<br><em>&nbsp;&nbsp;Top 3 protected</em><br>',
            77
        );

        $this->assertSame(
            [['222', 77, 'Metros', "The Metros send a pick.\n_  Top 3 protected_\n"]],
            DiscordRecorder::$tradeDms
        );
    }

    public function testFailedOfferNoticeIsLoggedAndDoesNotEscape(): void
    {
        DiscordRecorder::$sendFailure = new \RuntimeException('bot down');
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->once())->method('error')
            ->with('Discord notification failed', ['trade_id' => 77, 'error' => 'bot down']);

        $this->makeOffer(self::ALL_IDS, $logger)
            ->exposeSendTradeNotification(self::tradeData(), 'text', 77);

        $this->assertSame([], DiscordRecorder::$tradeDms);
    }

    // ── Helpers ──────────────────────────────────────────────────

    /**
     * Metros press Reject on offer 42.
     *
     * @param list<array<string, int|string>> $rows
     * @param array<string, int> $ids
     */
    private function rejectAsMetros(array $rows, array $ids): void
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('getTradesByOfferId')->willReturn($rows);
        $offers->method('deleteTradeOffer')->willReturn(true);
        $execution = self::createStub(TradeExecutionServiceInterface::class);
        $execution->method('assertActingTeamIsParty')->willReturn(true);
        $service = new TradeDecisionService(
            $offers,
            $execution,
            $this->teamsWithIds($ids),
            self::createStub(LoggerInterface::class),
            self::createStub(LoggerInterface::class),
            self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class),
        );

        $service->reject(42, 'Metros');
    }

    /** @param array<string, int> $ids */
    private function teamsWithIds(array $ids): TeamIdentityRepositoryInterface
    {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTeamDiscordID')->willReturnCallback(
            static fn (string $name): ?int => $ids[$name] ?? null
        );
        return $teams;
    }

    /** @param array<string, int> $ids */
    private function makeProcessor(array $ids, string $serverName, ?LoggerInterface $tradeLogger = null): TradeDiscordProcessorDouble
    {
        return new TradeDiscordProcessorDouble(
            new MockDatabase(),
            $this->teamsWithIds($ids),
            $serverName,
            self::createStub(TradeOfferRepositoryInterface::class),
            self::createStub(TradeAssetRepositoryInterface::class),
            self::createStub(TradeCashRepositoryInterface::class),
            self::createStub(BuyoutLedgerRepositoryInterface::class),
            self::createStub(Season::class),
            self::createStub(LoggerInterface::class),
            $tradeLogger ?? self::createStub(LoggerInterface::class),
        );
    }

    /** @param array<string, int> $ids */
    private function makeOffer(array $ids, ?LoggerInterface $logger = null): TradeDiscordOfferDouble
    {
        return new TradeDiscordOfferDouble(
            new MockDatabase(),
            $this->teamsWithIds($ids),
            self::createStub(TradeOfferRepositoryInterface::class),
            self::createStub(TradeAssetRepositoryInterface::class),
            self::createStub(TradeCashRepositoryInterface::class),
            self::createStub(BuyoutLedgerRepositoryInterface::class),
            self::createStub(Season::class),
            self::createStub(TradeValidator::class),
            $logger ?? self::createStub(LoggerInterface::class),
            self::createStub(TradeCapCalculatorInterface::class),
        );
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
            'userSendsCash' => [],
            'partnerSendsCash' => [],
        ];
    }
}

/** Opens the real notification step of an accepted trade. */
class TradeDiscordProcessorDouble extends TradeProcessor
{
    public function turnDiscordOff(): void
    {
        $this->discord = null;
    }

    /** @param list<string> $parties */
    public function exposeSendNotifications(array $parties, string $offering, string $listening, string $text): void
    {
        parent::sendNotifications($parties, $offering, $listening, $text);
    }
}

/**
 * Opens the real notification step of a new offer.
 *
 * @phpstan-import-type TradeFormData from TradeOffer
 */
class TradeDiscordOfferDouble extends TradeOffer
{
    /** @param TradeFormData $tradeData */
    public function exposeSendTradeNotification(array $tradeData, string $tradeText, int $tradeOfferId): void
    {
        parent::sendTradeNotification($tradeData, $tradeText, $tradeOfferId);
    }
}
