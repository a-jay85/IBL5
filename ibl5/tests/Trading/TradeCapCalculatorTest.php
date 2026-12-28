<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Repositories\Contracts\SalaryCapRepositoryInterface;
use Trading\TradeCapCalculator;
use Trading\TradeValidator;
use Season\Season;

/**
 * @covers \Trading\TradeCapCalculator
 */
class TradeCapCalculatorTest extends TestCase
{
    /**
     * @return array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>}
     */
    private function makeTradeData(int $switchCounter = 0, int $fieldsCounter = 0): array
    {
        return [
            'offeringTeam' => 'Lakers',
            'listeningTeam' => 'Celtics',
            'switchCounter' => $switchCounter,
            'fieldsCounter' => $fieldsCounter,
            'check' => [],
            'index' => [],
            'type' => [],
            'contract' => [],
            'userSendsCash' => [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
            'partnerSendsCash' => [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
        ];
    }

    /**
     * Salary repository holding separate current-year and next-year numbers.
     *
     * @param array<string, int> $teamTotals current-year total by team name
     * @param array<int, int> $salaries current-year salary by player id
     * @param array<string, int> $nextTeamTotals next-year total by team name
     * @param array<int, int> $nextSalaries next-year salary by player id
     */
    private function makeSalaryRepo(
        array $teamTotals = [],
        array $salaries = [],
        array $nextTeamTotals = [],
        array $nextSalaries = [],
    ): SalaryCapRepositoryInterface {
        $repo = self::createStub(SalaryCapRepositoryInterface::class);
        $repo->method('getTeamTotalSalary')->willReturnCallback(static fn (string $team): int => $teamTotals[$team] ?? 0);
        $repo->method('getTeamNextYearSalary')->willReturnCallback(static fn (string $team): int => $nextTeamTotals[$team] ?? 0);
        $repo->method('getPlayerCurrentSalary')->willReturnCallback(static fn (int $pid): int => $salaries[$pid] ?? 0);
        $repo->method('getPlayerNextYearSalary')->willReturnCallback(static fn (int $pid): int => $nextSalaries[$pid] ?? 0);

        return $repo;
    }

    private function makeCalculator(
        SalaryCapRepositoryInterface $repo,
        bool $advances = false,
        int $cashSentToThem = 0,
        int $cashSentToMe = 0,
    ): TradeCapCalculator {
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn($advances);
        $validator = self::createStub(TradeValidator::class);
        $validator->method('getCurrentSeasonCashConsiderations')
            ->willReturn(['cashSentToThem' => $cashSentToThem, 'cashSentToMe' => $cashSentToMe]);

        return new TradeCapCalculator($repo, $season, $validator);
    }

    /**
     * @return array{userCurrentSeasonCapTotal: int, partnerCurrentSeasonCapTotal: int, userCapSentToPartner: int, partnerCapSentToUser: int}
     */
    private static function capData(int $userTotal, int $partnerTotal, int $userSent, int $partnerSent): array
    {
        return [
            'userCurrentSeasonCapTotal' => $userTotal,
            'partnerCurrentSeasonCapTotal' => $partnerTotal,
            'userCapSentToPartner' => $userSent,
            'partnerCapSentToUser' => $partnerSent,
        ];
    }

    /**
     * Two offering rows and two listening rows, all checked players with ids 1 to 4.
     *
     * @return array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>}
     */
    private function makeFourPlayerTrade(): array
    {
        $tradeData = $this->makeTradeData(2, 4);
        $tradeData['check'] = [0 => 'on', 1 => 'on', 2 => 'on', 3 => 'on'];
        $tradeData['index'] = [0 => '1', 1 => '2', 2 => '3', 3 => '4'];
        $tradeData['type'] = [0 => '1', 1 => '1', 2 => '1', 3 => '1'];

        return $tradeData;
    }

    public function testEveryCheckedRowAddsToTheSalarySentByItsSide(): void
    {
        $repo = $this->makeSalaryRepo(['Lakers' => 700, 'Celtics' => 7000], [1 => 100, 2 => 200, 3 => 400, 4 => 800]);

        self::assertSame(
            self::capData(700, 7000, 300, 1200),
            $this->makeCalculator($repo)->calculateSalaryCapData($this->makeFourPlayerTrade())
        );
    }

    public function testPostedContractValuesAreIgnored(): void
    {
        $repo = $this->makeSalaryRepo(['Lakers' => 700, 'Celtics' => 7000], [1 => 100, 2 => 200, 3 => 400, 4 => 800]);
        $tradeData = $this->makeFourPlayerTrade();
        $tradeData['contract'] = [0 => '0', 1 => '0', 2 => '0', 3 => '0'];

        self::assertSame(
            self::capData(700, 7000, 300, 1200),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testInSeasonUsesCurrentSalaryBasis(): void
    {
        $repo = $this->makeSalaryRepo(
            ['Lakers' => 700, 'Celtics' => 7000],
            [1 => 100, 2 => 200, 3 => 400, 4 => 800],
            ['Lakers' => 900, 'Celtics' => 9000],
            [1 => 10, 2 => 20, 3 => 40, 4 => 80],
        );

        self::assertSame(
            self::capData(700, 7000, 300, 1200),
            $this->makeCalculator($repo)->calculateSalaryCapData($this->makeFourPlayerTrade())
        );
    }

    public function testOffseasonUsesNextYearSalaryBasis(): void
    {
        $repo = $this->makeSalaryRepo(
            ['Lakers' => 700, 'Celtics' => 7000],
            [1 => 100, 2 => 200, 3 => 400, 4 => 800],
            ['Lakers' => 900, 'Celtics' => 9000],
            [1 => 10, 2 => 20, 3 => 40, 4 => 80],
        );

        self::assertSame(
            self::capData(900, 9000, 30, 120),
            $this->makeCalculator($repo, advances: true)->calculateSalaryCapData($this->makeFourPlayerTrade())
        );
    }

    /** Self-trade (offeringTeam === listeningTeam) zeroes the sent keys despite checked players. */
    public function testCalculateSalaryCapDataSelfTradeZeroesCapSentKeys(): void
    {
        $repo = $this->makeSalaryRepo(['Lakers' => 1100], [1 => 500, 2 => 600]);
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['listeningTeam'] = 'Lakers';
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['index'] = [0 => '1', 1 => '2'];
        $tradeData['type'] = [0 => '1', 1 => '1'];

        self::assertSame(
            self::capData(1100, 1100, 0, 0),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    /**
     * @return array<string, array{bool, int, int}>
     */
    public static function advancesContractYearsProvider(): array
    {
        return [
            'offseason: advancesContractYears true' => [true, 500, 900],
            'in-season: advancesContractYears false' => [false, 100, 300],
        ];
    }

    #[DataProvider('advancesContractYearsProvider')]
    public function testCashConsiderationsAdjustTotalsInOppositeDirections(bool $advances, int $userBase, int $partnerBase): void
    {
        $userSendsCash = [1 => 200, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerSendsCash = [1 => 50, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        $repo = $this->makeSalaryRepo(['Lakers' => 100, 'Celtics' => 300], [], ['Lakers' => 500, 'Celtics' => 900]);
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn($advances);
        $validator = self::createMock(TradeValidator::class);
        $validator->expects(self::once())
            ->method('getCurrentSeasonCashConsiderations')
            ->with($userSendsCash, $partnerSendsCash)
            ->willReturn(['cashSentToThem' => 200, 'cashSentToMe' => 50]);

        $calculator = new TradeCapCalculator($repo, $season, $validator);
        $tradeData = $this->makeTradeData();
        $tradeData['userSendsCash'] = $userSendsCash;
        $tradeData['partnerSendsCash'] = $partnerSendsCash;

        self::assertSame(
            self::capData($userBase + 150, $partnerBase - 150, 0, 0),
            $calculator->calculateSalaryCapData($tradeData)
        );
    }

    public function testUncheckedRowsCountInTotalButNotInSent(): void
    {
        $repo = $this->makeSalaryRepo(['Lakers' => 700, 'Celtics' => 7000], [1 => 100, 2 => 200, 3 => 1000, 4 => 2000]);
        $tradeData = $this->makeTradeData(2, 4);
        $tradeData['check'] = [0 => 'on', 1 => 'off', 2 => 'on', 3 => null];
        $tradeData['index'] = [0 => '1', 1 => '2', 2 => '3', 3 => '4'];
        $tradeData['type'] = [0 => '1', 1 => '1', 2 => '1', 3 => '1'];

        self::assertSame(
            self::capData(700, 7000, 100, 1000),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testDraftPickAndUncheckedRowsSendNoSalary(): void
    {
        $repo = $this->makeSalaryRepo([], [1 => 100, 2 => 200]);
        $tradeData = $this->makeTradeData(2, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'off'];
        $tradeData['index'] = [0 => '1', 1 => '2'];
        $tradeData['type'] = [0 => '0', 1 => '1'];

        self::assertSame(
            self::capData(0, 0, 0, 0),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testHugeSwitchCounterLooksUpOnlyPostedRows(): void
    {
        $repo = self::createMock(SalaryCapRepositoryInterface::class);
        $repo->expects(self::once())->method('getPlayerCurrentSalary')->with(1)->willReturn(100);
        $tradeData = $this->makeTradeData(999999, 999999);
        $tradeData['check'] = [0 => 'on'];
        $tradeData['index'] = [0 => '1'];
        $tradeData['type'] = [0 => '1'];

        self::assertSame(
            self::capData(0, 0, 100, 0),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testCheckedRowPastFieldsCounterIsIgnored(): void
    {
        $repo = $this->makeSalaryRepo([], [1 => 100]);
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['check'] = [2 => 'on'];
        $tradeData['index'] = [2 => '1'];
        $tradeData['type'] = [2 => '1'];

        self::assertSame(
            self::capData(0, 0, 0, 0),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testRowBeforeTheFirstFormIndexIsIgnored(): void
    {
        $repo = $this->makeSalaryRepo([], [1 => 100, 9 => 9999]);
        $tradeData = $this->makeTradeData(1, 1);
        $tradeData['check'] = [-1 => 'on', 0 => 'on'];
        $tradeData['index'] = [-1 => '9', 0 => '1'];
        $tradeData['type'] = [-1 => '1', 0 => '1'];

        self::assertSame(
            self::capData(0, 0, 100, 0),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testPlayerRowAfterACheckedDraftPickStillCounts(): void
    {
        $repo = $this->makeSalaryRepo([], [1 => 100, 2 => 200]);
        $tradeData = $this->makeTradeData(2, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['index'] = [0 => '1', 1 => '2'];
        $tradeData['type'] = [0 => '0', 1 => '1'];

        self::assertSame(
            self::capData(0, 0, 200, 0),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testRowPostedAfterAnOutOfRangeRowStillCounts(): void
    {
        $repo = $this->makeSalaryRepo([], [1 => 100, 2 => 200]);
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['check'] = [2 => 'on', 0 => 'on'];
        $tradeData['index'] = [2 => '1', 0 => '2'];
        $tradeData['type'] = [2 => '1', 0 => '1'];

        self::assertSame(
            self::capData(0, 0, 200, 0),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testSamePlayerRepeatDoesNotDropLaterRows(): void
    {
        $repo = $this->makeSalaryRepo([], [5 => 100, 6 => 200]);
        $tradeData = $this->makeTradeData(3, 3);
        $tradeData['check'] = [0 => 'on', 1 => 'on', 2 => 'on'];
        $tradeData['index'] = [0 => '5', 1 => '5', 2 => '6'];
        $tradeData['type'] = [0 => '1', 1 => '1', 2 => '1'];

        self::assertSame(
            self::capData(0, 0, 300, 0),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testSamePlayerListedTwiceOnOneSideCountsOnce(): void
    {
        $repo = $this->makeSalaryRepo([], [5 => 100]);
        $tradeData = $this->makeTradeData(2, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['index'] = [0 => '5', 1 => '05'];
        $tradeData['type'] = [0 => '1', 1 => '1'];

        self::assertSame(
            self::capData(0, 0, 100, 0),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }

    public function testSamePlayerOnBothSidesCountsForEachSide(): void
    {
        $repo = $this->makeSalaryRepo([], [5 => 100]);
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['index'] = [0 => '5', 1 => '5'];
        $tradeData['type'] = [0 => '1', 1 => '1'];

        self::assertSame(
            self::capData(0, 0, 100, 100),
            $this->makeCalculator($repo)->calculateSalaryCapData($tradeData)
        );
    }
}
