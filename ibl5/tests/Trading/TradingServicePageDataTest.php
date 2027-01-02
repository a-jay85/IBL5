<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Tests\WideUnit\Mocks\MockDatabase;
use Trading\Contracts\FutureSalaryCalculatorInterface;
use Trading\Contracts\TradeFormRepositoryInterface;
use Trading\Contracts\TradeOfferGrouperInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\TradingService;

/**
 * Pins the page data TradingService hands to the trade offer and trade review
 * pages, and the text of the decline message.
 *
 * @covers \Trading\TradingService
 */
class TradingServicePageDataTest extends TestCase
{
    private const TEAMS = [
        'Metros' => ['teamid' => 14, 'team_name' => 'Metros', 'color1' => 'aa0001', 'color2' => 'aa0002'],
        'Stars' => ['teamid' => 3, 'team_name' => 'Stars', 'color1' => 'bb0001', 'color2' => 'bb0002'],
    ];

    private const CASH_ROW = [
        'cy' => 1,
        'salary_yr1' => 110,
        'salary_yr2' => 220,
        'salary_yr3' => 0,
        'salary_yr4' => 0,
        'salary_yr5' => 0,
        'salary_yr6' => 0,
    ];

    // ── Trade offer page ─────────────────────────────────────────

    public function testOfferPageCarriesBothTeamsAndTheInjectedSeason(): void
    {
        $data = $this->makeService(username: 'Metros')->getTradeOfferPageData('gm', 'Stars');

        $this->assertSame([
            'userTeam' => 'Metros',
            'userTeamId' => 14,
            'partnerTeam' => 'Stars',
            'partnerTeamId' => 3,
            'userPlayers' => [['pid' => 1014]],
            'userPicks' => [['pickid' => 2014]],
            'userFutureSalary' => ['player' => [1014], 'hold' => [1]],
            'partnerPlayers' => [['pid' => 1003]],
            'partnerPicks' => [['pickid' => 2003]],
            'partnerFutureSalary' => ['player' => [1003], 'hold' => [1]],
            'seasonEndingYear' => 2031,
            'seasonPhase' => 'Regular Season',
            'cashStartYear' => 1,
            'cashEndYear' => 6,
            'userTeamColor1' => 'aa0001',
            'userTeamColor2' => 'aa0002',
            'partnerTeamColor1' => 'bb0001',
            'partnerTeamColor2' => 'bb0002',
        ], $data);
    }

    public function testOfferPageUsesTeamZeroAndPlainColorsForUnknownTeams(): void
    {
        $data = $this->makeService(username: null)->getTradeOfferPageData('stranger', 'Nobody');

        $this->assertSame('', $data['userTeam']);
        $this->assertSame(0, $data['userTeamId']);
        $this->assertSame(0, $data['partnerTeamId']);
        $this->assertSame('000000', $data['userTeamColor1']);
        $this->assertSame('ffffff', $data['userTeamColor2']);
        $this->assertSame('000000', $data['partnerTeamColor1']);
        $this->assertSame('ffffff', $data['partnerTeamColor2']);
    }

    /** Each team's salary total covers its players and its cash rows, in one flat list. */
    public function testFutureSalaryIsBuiltFromPlayersThenCashRows(): void
    {
        $partnerCashRow = ['cy' => 2] + self::CASH_ROW;
        $db = new MockDatabase();
        $db->onQuery('(?s)ibl_cash_considerations.*teamid = 14$', [self::CASH_ROW]);
        $db->onQuery('(?s)ibl_cash_considerations.*teamid = 3$', [$partnerCashRow]);
        $calculator = $this->createMock(FutureSalaryCalculatorInterface::class);
        $seen = [];
        $calculator->expects($this->exactly(2))->method('calculateFutureSalaries')->willReturnCallback(
            static function (array $rows) use (&$seen): array {
                $seen[] = $rows;
                return ['player' => [], 'hold' => []];
            }
        );

        $this->makeService(username: 'Metros', db: $db, calculator: $calculator)->getTradeOfferPageData('gm', 'Stars');

        $this->assertSame([
            [['pid' => 1014], self::CASH_ROW],
            [['pid' => 1003], $partnerCashRow],
        ], $seen);
    }

    /** @return array<string, array{bool, int}> */
    public static function cashStartYears(): array
    {
        return [
            'contracts still on this season' => [false, 1],
            'contracts already moved to next season' => [true, 2],
        ];
    }

    #[DataProvider('cashStartYears')]
    public function testCashStartsNextYearOnceContractsAdvance(bool $advances, int $expected): void
    {
        $data = $this->makeService(username: 'Metros', advances: $advances)->getTradeOfferPageData('gm', 'Stars');

        $this->assertSame($expected, $data['cashStartYear']);
    }

    // ── Trade review page ────────────────────────────────────────

    public function testReviewPageGroupsOffersForTheInjectedSeason(): void
    {
        $grouper = $this->createMock(TradeOfferGrouperInterface::class);
        $grouper->expects($this->once())->method('groupOffers')->with([], 'Metros', 2031)->willReturn([]);
        $grouper->expects($this->once())->method('enrichWithPreviewData')->willReturn([]);

        $data = $this->makeService(username: 'Metros', grouper: $grouper)->getTradeReviewPageData('gm');

        $this->assertSame(14, $data['userTeamId']);
    }

    public function testReviewPageUsesTeamZeroForAUserWithNoTeam(): void
    {
        $data = $this->makeService(username: null)->getTradeReviewPageData('stranger');

        $this->assertSame('', $data['userTeam']);
        $this->assertSame(0, $data['userTeamId']);
    }

    /** Free Agents comes first and names arrive unsorted, so skipping and sorting both show. */
    public function testReviewPageSkipsFreeAgentsAndNumbersTeamsByName(): void
    {
        $data = $this->makeService(username: 'Metros', teamRows: [
            self::teamRow(0, 'Free Agents', ''),
            self::teamRow(14, 'Zephyrs', 'Austin'),
            self::teamRow(6, 'Aces', 'Yuma'),
            self::teamRow(3, 'Yaks', 'Boston'),
            self::teamRow(1, 'Bears', 'Windsor'),
        ])->getTradeReviewPageData('gm');

        $this->assertSame(
            [['Zephyrs', 2], ['Yaks', 3], ['Aces', 0], ['Bears', 1]],
            array_map(static fn (array $team): array => [$team['name'], $team['mobileOrder']], $data['teams'])
        );
    }

    public function testDeadOfferBecomesANoteAndLeavesTheOfferList(): void
    {
        $grouper = self::createStub(TradeOfferGrouperInterface::class);
        $grouper->method('groupOffers')->willReturn([7 => ['items' => []], 8 => ['items' => []]]);
        $grouper->method('enrichWithPreviewData')->willReturnArgument(0);
        $autoReject = self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('reviewNotes')->willReturn(['deadOfferIds' => [7], 'notes' => [7 => ['note' => 'called off', 'items' => []]]]);

        $data = $this->makeService(username: 'Metros', grouper: $grouper, autoReject: $autoReject)
            ->getTradeReviewPageData('gm');

        $this->assertSame([8], array_keys($data['tradeOffers']));
        $this->assertSame([7 => ['note' => 'called off', 'items' => []]], $data['tradeNotes']);
    }

    public function testReviewPageDataWritesNothing(): void
    {
        $offers = $this->createMock(TradeOfferRepositoryInterface::class);
        $offers->expects($this->never())->method('autoRejectOffer');
        $offers->expects($this->never())->method('deleteTradeOffer');
        $notes = $this->createMock(\Trading\Contracts\TradeNoteRepositoryInterface::class);
        $notes->expects($this->never())->method('insertNote');
        $notes->expects($this->never())->method('deleteNote');
        $finder = self::createStub(\Trading\Contracts\DeadTradeOfferFinderInterface::class);
        $finder->method('findDead')->willReturn([7 => ['reasons' => ['gone'], 'notes' => [14 => 'called off'], 'items' => []]]);
        $autoReject = new \Trading\TradeAutoRejectService(
            $offers,
            $finder,
            $notes,
            self::createStub(TeamIdentityRepositoryInterface::class),
            static function (string $team, string $message): void {
                self::fail('The review page must not send a message');
            },
            new \Psr\Log\NullLogger(),
            new \Psr\Log\NullLogger(),
        );

        $this->makeService(username: 'Metros', autoReject: $autoReject)->getTradeReviewPageData('gm');
    }

    // ── Decline message ──────────────────────────────────────────

    public function testDeclineMessageNamesTheGmAndLinksACounterOffer(): void
    {
        $this->assertSame(
            "Sorry, trade proposal declined by <@!12345>.\n"
                . '[Click/tap to counter-offer](http://www.iblhoops.net/ibl5/modules.php?name=Trading&op=offertrade&partner=Trail%20Blazers)',
            TradingService::buildDeclineMessage('12345', 'Trail Blazers')
        );
    }

    public function testDeclineMessageNamesTheTeamWhenTheGmHasNoDiscordId(): void
    {
        $this->assertSame(
            "Sorry, trade proposal declined by Trail Blazers.\n"
                . '[Click/tap to counter-offer](http://www.iblhoops.net/ibl5/modules.php?name=Trading&op=offertrade&partner=Trail%20Blazers)',
            TradingService::buildDeclineMessage('', 'Trail Blazers')
        );
    }

    public function testWithdrawalMessageNamesTheGmAndHasNoCounterOfferLink(): void
    {
        $this->assertSame(
            'Trade offer withdrawn by <@!12345>.',
            TradingService::buildWithdrawalMessage('12345', 'Trail Blazers')
        );
    }

    public function testWithdrawalMessageNamesTheTeamWhenTheGmHasNoDiscordId(): void
    {
        $this->assertSame(
            'Trade offer withdrawn by Trail Blazers.',
            TradingService::buildWithdrawalMessage('', 'Trail Blazers')
        );
    }

    // ── Helpers ──────────────────────────────────────────────────

    /**
     * @param string|null $username Team name the logged-in user resolves to
     * @param list<array{teamid: int, team_name: string, team_city: string, color1: string, color2: string}> $teamRows
     */
    private function makeService(
        ?string $username,
        ?MockDatabase $db = null,
        ?FutureSalaryCalculatorInterface $calculator = null,
        ?TradeOfferGrouperInterface $grouper = null,
        bool $advances = false,
        array $teamRows = [],
        ?\Trading\Contracts\TradeAutoRejectServiceInterface $autoReject = null,
    ): TradingService {
        $identity = self::createStub(TeamIdentityRepositoryInterface::class);
        $identity->method('getTeamnameFromUsername')->willReturn($username);
        $identity->method('getTeamByName')->willReturnCallback(
            static fn (string $name): ?array => self::TEAMS[$name] ?? null
        );
        $identity->method('getTidFromTeamname')->willReturnCallback(
            static fn (string $name): ?int => self::TEAMS[$name]['teamid'] ?? null
        );

        $form = self::createStub(TradeFormRepositoryInterface::class);
        $form->method('getTeamPlayersForTrading')->willReturnCallback(
            static fn (int $teamId): array => [['pid' => 1000 + $teamId]]
        );
        $form->method('getTeamDraftPicksForTrading')->willReturnCallback(
            static fn (int $teamId): array => [['pickid' => 2000 + $teamId]]
        );
        $form->method('getAllTeamsWithCity')->willReturn($teamRows);

        if ($calculator === null) {
            $calculator = self::createStub(FutureSalaryCalculatorInterface::class);
            $calculator->method('calculateFutureSalaries')->willReturnCallback(
                static fn (array $rows): array => ['player' => array_column($rows, 'pid'), 'hold' => [count($rows)]]
            );
        }

        $season = self::createStub(Season::class);
        $season->endingYear = 2031;
        $season->phase = 'Regular Season';
        $season->method('advancesContractYears')->willReturn($advances);

        return new TradingService(
            self::createStub(TradeOfferRepositoryInterface::class),
            $form,
            $identity,
            $db ?? new MockDatabase(),
            $grouper ?? self::createStub(TradeOfferGrouperInterface::class),
            $calculator,
            $season,
            $autoReject,
        );
    }

    /** @return array{teamid: int, team_name: string, team_city: string, color1: string, color2: string} */
    private static function teamRow(int $teamId, string $name, string $city): array
    {
        return ['teamid' => $teamId, 'team_name' => $name, 'team_city' => $city, 'color1' => '111111', 'color2' => '222222'];
    }
}
