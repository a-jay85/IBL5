<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use PHPUnit\Framework\Attributes\DataProvider;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\CashTransactionHandler;
use Trading\Contracts\BuyoutLedgerRepositoryInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Tests\WideUnit\Mocks\MockDatabase;

/**
 * CashTransactionHandlerTest - Tests for CashTransactionHandler
 */
class CashTransactionHandlerTest extends TestCase
{
    private MockDatabase $mockDb;
    private TeamIdentityRepositoryInterface $mockCommonRepo;

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturn(7);
        $this->mockCommonRepo = $teams;
    }

    // ============================================
    // INSTANTIATION TESTS
    // ============================================

    // ============================================
    // CALCULATE CONTRACT TOTAL YEARS TESTS
    // ============================================

    public function testCalculateContractTotalYearsReturnsOneForOneYearContract(): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);
        $cashYear = [1 => 5000000];

        $result = $handler->calculateContractTotalYears($cashYear);

        $this->assertSame(1, $result);
    }

    public function testCalculateContractTotalYearsReturnsTwoForTwoYearContract(): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);
        $cashYear = [1 => 5000000, 2 => 5500000];

        $result = $handler->calculateContractTotalYears($cashYear);

        $this->assertSame(2, $result);
    }

    public function testCalculateContractTotalYearsReturnsThreeForThreeYearContract(): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);
        $cashYear = [1 => 5000000, 2 => 5500000, 3 => 6000000];

        $result = $handler->calculateContractTotalYears($cashYear);

        $this->assertSame(3, $result);
    }

    public function testCalculateContractTotalYearsReturnsFourForFourYearContract(): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);
        $cashYear = [1 => 5000000, 2 => 5500000, 3 => 6000000, 4 => 6500000];

        $result = $handler->calculateContractTotalYears($cashYear);

        $this->assertSame(4, $result);
    }

    public function testCalculateContractTotalYearsReturnsFiveForFiveYearContract(): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);
        $cashYear = [1 => 5000000, 2 => 5500000, 3 => 6000000, 4 => 6500000, 5 => 7000000];

        $result = $handler->calculateContractTotalYears($cashYear);

        $this->assertSame(5, $result);
    }

    public function testCalculateContractTotalYearsReturnsSixForSixYearContract(): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);
        $cashYear = [1 => 5000000, 2 => 5500000, 3 => 6000000, 4 => 6500000, 5 => 7000000, 6 => 7500000];

        $result = $handler->calculateContractTotalYears($cashYear);

        $this->assertSame(6, $result);
    }

    public function testCalculateContractTotalYearsHandlesEmptyArray(): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);
        $cashYear = [];

        $result = $handler->calculateContractTotalYears($cashYear);

        $this->assertSame(1, $result);
    }

    // --- Merged from CashTransactionHandlerModernTest ---

    private function createLegacyMockCashHandler(): \Trading\CashTransactionHandler
    {
        if (!isset($this->legacyMockDb)) {
            $this->legacyMockDb = new MockDatabase();
        }
        return new \Trading\CashTransactionHandler($this->legacyMockDb, $this->mockCommonRepo);
    }

    private ?MockDatabase $legacyMockDb = null;

    /**
     * @group contract-calculations
     */
    #[DataProvider('contractYearScenarios')]
    public function testCalculatesContractTotalYearsCorrectly(mixed $cashDistribution, int $expectedYears, string $description): void
    {
        // Act
        $result = $this->createLegacyMockCashHandler()->calculateContractTotalYears($cashDistribution);

        // Assert
        $this->assertSame($expectedYears, $result, $description);
    }

    /**
     * @group cash-detection
     */
    public function testDetectsCashPresenceInTradeAccurately(): void
    {
        // Test cases for cash detection
        $testCases = [
            'with_cash_first_year' => [[1 => 100, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0], true],
            'with_cash_last_year' => [[1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 500], true],
            'with_no_cash' => [[1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0], false],
            'with_empty_array' => [[], false],
            'with_multiple_years' => [[1 => 100, 2 => 200, 3 => 0, 4 => 0, 5 => 0, 6 => 0], true],
        ];

        $cashHandler = $this->createLegacyMockCashHandler();
        foreach ($testCases as $scenario => $data) {
            list($cashAmounts, $expected) = $data;

            // Act
            $result = $cashHandler->hasCashInTrade($cashAmounts);

            // Assert
            $this->assertSame($expected, $result, "Failed for scenario: $scenario");
        }
    }

    /**
     * @group cash-transactions
     */
    public function testCreatesCashTransactionWithProperStoryText(): void
    {
        // Arrange
        $fromTeamName = 'Los Angeles Lakers';
        $toTeamName = 'Boston Celtics';
        $cashYear = [1 => 100, 2 => 200, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $seasonEndingYear = 2007;

        // Act
        $result = $this->createLegacyMockCashHandler()->createCashTransaction($fromTeamName, $toTeamName, $cashYear, $seasonEndingYear);

        // Assert
        $this->assertTrue($result['success'], 'Cash transaction should succeed');
        $this->assertStringContainsString($fromTeamName, $result['tradeLine']);
        $this->assertStringContainsString($toTeamName, $result['tradeLine']);
        $this->assertStringContainsString('100 in cash', $result['tradeLine']);
        $this->assertStringContainsString('2006-2007', $result['tradeLine']);
        $this->assertStringContainsString('200 in cash', $result['tradeLine']);
        $this->assertStringContainsString('2007-2008', $result['tradeLine']);
    }

    /**
     * @group database-operations
     */
    public function testInsertsCashTradeDataSuccessfully(): void
    {
        // Arrange
        $tradeOfferId = 999;
        $offeringTeamName = 'Miami Heat';
        $listeningTeamName = 'Golden State Warriors';
        $cashAmounts = [1 => 100, 2 => 200, 3 => 300, 4 => 0, 5 => 0, 6 => 0];

        $this->legacyMockDb = new MockDatabase();
        $this->legacyMockDb->setReturnTrue(true); // INSERT should return true
        $cashHandler = new \Trading\CashTransactionHandler($this->legacyMockDb, $this->mockCommonRepo);

        // Act
        $result = $cashHandler->insertCashTradeData(
            $tradeOfferId,
            $offeringTeamName,
            $listeningTeamName,
            $cashAmounts
        );

        // Assert
        $this->assertTrue($result, 'Cash trade data insertion should succeed');
    }

    /**
     * @group database-operations
     */
    public function testHandlesPartialCashDataByFillingMissingYearsWithZeros(): void
    {
        // Arrange
        $tradeOfferId = 999;
        $offeringTeamName = 'Chicago Bulls';
        $listeningTeamName = 'New York Knicks';
        $partialCashAmounts = [1 => 100, 3 => 300, 5 => 500]; // Missing years 2, 4, 6

        $this->legacyMockDb = new MockDatabase();
        $this->legacyMockDb->setReturnTrue(true);
        $cashHandler = new \Trading\CashTransactionHandler($this->legacyMockDb, $this->mockCommonRepo);

        // Act
        $result = $cashHandler->insertCashTradeData(
            $tradeOfferId,
            $offeringTeamName,
            $listeningTeamName,
            $partialCashAmounts
        );

        // Assert
        $this->assertTrue($result, 'Partial cash data should be handled correctly');
    }

    /**
     * @group edge-cases
     */
    public function testHandlesEdgeCasesGracefully(): void
    {
        // Test various edge cases
        $edgeCases = [
            'zero_cash_all_years' => [
                [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
                1 // Should default to 1 year
            ],
            'cash_only_in_middle_year' => [
                [1 => 0, 2 => 0, 3 => 500, 4 => 0, 5 => 0, 6 => 0],
                3 // Should be 3 years based on last non-zero
            ],
            'maximum_contract_length' => [
                [1 => 100, 2 => 200, 3 => 300, 4 => 400, 5 => 500, 6 => 600],
                6 // Maximum 6 years
            ]
        ];

        $cashHandler = $this->createLegacyMockCashHandler();
        foreach ($edgeCases as $case => $data) {
            list($cashYear, $expectedYears) = $data;

            // Act
            $result = $cashHandler->calculateContractTotalYears($cashYear);

            // Assert
            $this->assertSame($expectedYears, $result, "Failed for edge case: $case");
        }
    }

    /**
     * Data provider for contract year calculation scenarios
     */
    public static function contractYearScenarios(): array
    {
        return [
            'front_loaded_contract' => [
                [1 => 1000, 2 => 500, 3 => 250, 4 => 0, 5 => 0, 6 => 0],
                3,
                'Front-loaded 3-year contract should return 3 years'
            ],
            'back_loaded_contract' => [
                [1 => 0, 2 => 0, 3 => 0, 4 => 1000, 5 => 2000, 6 => 3000],
                6,
                'Back-loaded contract should return 6 years'
            ],
            'uniform_contract' => [
                [1 => 500, 2 => 500, 3 => 500, 4 => 500, 5 => 0, 6 => 0],
                4,
                'Uniform 4-year contract should return 4 years'
            ],
            'single_year_contract' => [
                [1 => 2000, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
                1,
                'Single year contract should return 1 year'
            ],
            'irregular_pattern' => [
                [1 => 100, 2 => 0, 3 => 300, 4 => 0, 5 => 500, 6 => 0],
                5,
                'Irregular pattern should return years based on last non-zero year'
            ],
            'maximum_length' => [
                [1 => 1000, 2 => 1100, 3 => 1200, 4 => 1300, 5 => 1400, 6 => 1500],
                6,
                'Maximum 6-year contract should return 6 years'
            ]
        ];
    }

    /**
     * @group integration
     */
    public function testPerformsCompleteCashTransactionWorkflow(): void
    {
        // This is an integration-style test that combines multiple operations

        // Arrange
        $fromTeamName = 'San Antonio Spurs';
        $toTeamName = 'Portland Trail Blazers';
        $cashYear = [1 => 250, 2 => 275, 3 => 300, 4 => 0, 5 => 0, 6 => 0];
        $seasonEndingYear = 2007;

        $cashHandler = $this->createLegacyMockCashHandler();

        // Act - Test the complete workflow
        $contractYears = $cashHandler->calculateContractTotalYears($cashYear);
        $hasCash = $cashHandler->hasCashInTrade($cashYear);
        $transactionResult = $cashHandler->createCashTransaction($fromTeamName, $toTeamName, $cashYear, $seasonEndingYear);

        // Assert - Verify the complete workflow
        $this->assertSame(3, $contractYears, 'Should calculate 3 contract years');
        $this->assertTrue($hasCash, 'Should detect cash in trade');
        $this->assertTrue($transactionResult['success'], 'Transaction should succeed');
        $this->assertStringContainsString('250 in cash', $transactionResult['tradeLine']);
        $this->assertStringContainsString('275 in cash', $transactionResult['tradeLine']);
        $this->assertStringContainsString('300 in cash', $transactionResult['tradeLine']);
        $this->assertStringContainsString($fromTeamName, $transactionResult['tradeLine']);
        $this->assertStringContainsString($toTeamName, $transactionResult['tradeLine']);
    }

    // ============================================
    // SALARY ROW AND TRADE OFFER WRITE TESTS
    // ============================================

    /**
     * Handler whose ledger writes are recorded instead of reaching a database.
     *
     * @param list<array<mixed>> $rows receives each insertCashConsideration payload, in call order
     * @param list<int> $affectedRows affected-row count returned by each successive insert
     */
    private function createRecordingHandler(array &$rows, array $affectedRows = [1, 1]): CashTransactionHandler
    {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturnMap([
            ['Miami Heat', 7],
            ['Boston Celtics', 12],
            ['Seattle SuperSonics', null],
            ['Vancouver Grizzlies', null],
        ]);

        $ledger = self::createStub(BuyoutLedgerRepositoryInterface::class);
        $ledger->method('insertCashConsideration')->willReturnCallback(
            static function (array $data) use (&$rows, $affectedRows): int {
                $rows[] = $data;

                return $affectedRows[count($rows) - 1];
            }
        );

        return new CashTransactionHandler(
            $this->mockDb,
            $teams,
            $ledger,
            self::createStub(TradeCashRepositoryInterface::class)
        );
    }

    /**
     * @param list<int> $years salary_yr1 to salary_yr6, in order
     * @return array<string, int|string|null>
     */
    private static function ledgerRow(int $teamId, string $label, int $counterpartyId, ?int $tradeOfferId, int $cyt, array $years): array
    {
        return [
            'teamid' => $teamId,
            'type' => 'cash',
            'label' => $label,
            'counterparty_teamid' => $counterpartyId,
            'trade_offer_id' => $tradeOfferId,
            'cy' => 1,
            'cyt' => $cyt,
            'salary_yr1' => $years[0],
            'salary_yr2' => $years[1],
            'salary_yr3' => $years[2],
            'salary_yr4' => $years[3],
            'salary_yr5' => $years[4],
            'salary_yr6' => $years[5],
        ];
    }

    public function testCreateCashTransactionWritesMirroredRowsForSixDistinctYears(): void
    {
        $rows = [];
        $handler = $this->createRecordingHandler($rows);

        $result = $handler->createCashTransaction('Miami Heat', 'Boston Celtics', [1 => 101, 2 => 202, 3 => 303, 4 => 404, 5 => 505, 6 => 606], 2007, 999);

        $this->assertSame([
            self::ledgerRow(7, 'Cash to Boston Celtics', 12, 999, 6, [101, 202, 303, 404, 505, 606]),
            self::ledgerRow(12, 'Cash from Miami Heat', 7, 999, 6, [-101, -202, -303, -404, -505, -606]),
        ], $rows);
        $this->assertSame([
            'success' => true,
            'tradeLine' => 'The Miami Heat send 101 in cash to the Boston Celtics for 2006-2007.<br>'
                . 'The Miami Heat send 202 in cash to the Boston Celtics for 2007-2008.<br>'
                . 'The Miami Heat send 303 in cash to the Boston Celtics for 2008-2009.<br>'
                . 'The Miami Heat send 404 in cash to the Boston Celtics for 2009-2010.<br>'
                . 'The Miami Heat send 505 in cash to the Boston Celtics for 2010-2011.<br>'
                . 'The Miami Heat send 606 in cash to the Boston Celtics for 2011-2012.<br>',
        ], $result);
    }

    public function testCreateCashTransactionFillsSparseYearsWithZeroAndNullTradeOfferId(): void
    {
        $rows = [];
        $handler = $this->createRecordingHandler($rows);

        $result = $handler->createCashTransaction('Miami Heat', 'Boston Celtics', [1 => 101, 3 => 303, 5 => 505], 2007);

        $this->assertSame([
            self::ledgerRow(7, 'Cash to Boston Celtics', 12, null, 5, [101, 0, 303, 0, 505, 0]),
            self::ledgerRow(12, 'Cash from Miami Heat', 7, null, 5, [-101, 0, -303, 0, -505, 0]),
        ], $rows);
        $this->assertSame(
            'The Miami Heat send 101 in cash to the Boston Celtics for 2006-2007.<br>'
            . 'The Miami Heat send 303 in cash to the Boston Celtics for 2008-2009.<br>'
            . 'The Miami Heat send 505 in cash to the Boston Celtics for 2010-2011.<br>',
            $result['tradeLine']
        );
    }

    public function testCreateCashTransactionWithNoYearsWritesZeroRows(): void
    {
        $rows = [];
        $handler = $this->createRecordingHandler($rows);

        $result = $handler->createCashTransaction('Miami Heat', 'Boston Celtics', [], 2007, 999);

        $this->assertSame([
            self::ledgerRow(7, 'Cash to Boston Celtics', 12, 999, 1, [0, 0, 0, 0, 0, 0]),
            self::ledgerRow(12, 'Cash from Miami Heat', 7, 999, 1, [0, 0, 0, 0, 0, 0]),
        ], $rows);
        $this->assertSame(['success' => true, 'tradeLine' => ''], $result);
    }

    /**
     * Salaries, the year count and the trade text all read the cast amount, so a
     * string "0" is an unpaid year.
     */
    public function testCreateCashTransactionCastsStringAmountsForSalariesYearsAndText(): void
    {
        $rows = [];
        $handler = $this->createRecordingHandler($rows);

        // @phpstan-ignore argument.type (string amounts are the behavior under test)
        $result = $handler->createCashTransaction('Miami Heat', 'Boston Celtics', [1 => '101', 2 => '202', 3 => '303', 4 => '404', 5 => '505', 6 => '0'], 2007, 999);

        $this->assertSame([
            self::ledgerRow(7, 'Cash to Boston Celtics', 12, 999, 5, [101, 202, 303, 404, 505, 0]),
            self::ledgerRow(12, 'Cash from Miami Heat', 7, 999, 5, [-101, -202, -303, -404, -505, 0]),
        ], $rows);
        $this->assertSame(
            'The Miami Heat send 101 in cash to the Boston Celtics for 2006-2007.<br>'
            . 'The Miami Heat send 202 in cash to the Boston Celtics for 2007-2008.<br>'
            . 'The Miami Heat send 303 in cash to the Boston Celtics for 2008-2009.<br>'
            . 'The Miami Heat send 404 in cash to the Boston Celtics for 2009-2010.<br>'
            . 'The Miami Heat send 505 in cash to the Boston Celtics for 2010-2011.<br>',
            $result['tradeLine']
        );
    }

    #[DataProvider('unknownTeamScenarios')]
    public function testCreateCashTransactionRejectsUnknownTeamsBeforeAnyInsert(string $from, string $to, string $missing): void
    {
        $rows = [];
        $handler = $this->createRecordingHandler($rows);
        $message = null;

        try {
            $handler->createCashTransaction($from, $to, [1 => 101], 2007, 999);
        } catch (\RuntimeException $e) {
            $message = $e->getMessage();
        }

        $this->assertSame("Cash trade stopped: no team named '{$missing}'.", $message);
        $this->assertSame([], $rows);
    }

    /**
     * @return array<string, array{string, string, string}>
     */
    public static function unknownTeamScenarios(): array
    {
        return [
            'unknown sender' => ['Seattle SuperSonics', 'Boston Celtics', 'Seattle SuperSonics'],
            'unknown receiver' => ['Miami Heat', 'Vancouver Grizzlies', 'Vancouver Grizzlies'],
            'both unknown' => ['Seattle SuperSonics', 'Vancouver Grizzlies', 'Seattle SuperSonics'],
        ];
    }

    #[DataProvider('failedInsertScenarios')]
    public function testCreateCashTransactionStopsWhenALedgerInsertAffectsNoRows(int $first, int $second, string $team, int $attempted): void
    {
        $rows = [];
        $handler = $this->createRecordingHandler($rows, [$first, $second]);
        $message = null;

        try {
            $handler->createCashTransaction('Miami Heat', 'Boston Celtics', [1 => 101], 2007);
        } catch (\RuntimeException $e) {
            $message = $e->getMessage();
        }

        $this->assertSame("Cash trade stopped: no ledger row was written for {$team}.", $message);
        $this->assertCount($attempted, $rows);
    }

    /**
     * @return array<string, array{int, int, string, int}>
     */
    public static function failedInsertScenarios(): array
    {
        return [
            'first insert writes nothing' => [0, 1, 'Miami Heat', 1],
            'second insert writes nothing' => [1, 0, 'Boston Celtics', 2],
            'neither insert writes' => [0, 0, 'Miami Heat', 1],
        ];
    }

    /**
     * Handler whose trade-offer write is recorded instead of reaching a database.
     *
     * @param list<list<mixed>> $calls receives the positional arguments of each insertCashTradeOffer call
     */
    private function createOfferRecordingHandler(array &$calls, int $affectedRows = 1): CashTransactionHandler
    {
        $offers = self::createStub(TradeCashRepositoryInterface::class);
        $offers->method('insertCashTradeOffer')->willReturnCallback(
            static function (mixed ...$args) use (&$calls, $affectedRows): int {
                $calls[] = array_values($args);

                return $affectedRows;
            }
        );

        return new CashTransactionHandler(
            $this->mockDb,
            $this->mockCommonRepo,
            self::createStub(BuyoutLedgerRepositoryInterface::class),
            $offers
        );
    }

    public function testInsertCashTradeDataPassesCastAmountsInPositionalOrder(): void
    {
        $calls = [];
        $handler = $this->createOfferRecordingHandler($calls);

        // @phpstan-ignore argument.type (string amounts are the behavior under test)
        $result = $handler->insertCashTradeData(999, 'Miami Heat', 'Golden State Warriors', [1 => '101', 2 => '202', 3 => '303', 4 => '404', 5 => '505', 6 => '606']);

        $this->assertTrue($result);
        $this->assertSame([[999, 'Miami Heat', 'Golden State Warriors', 101, 202, 303, 404, 505, 606]], $calls);
    }

    /**
     * @param array<int, int> $cashAmounts
     * @param list<int> $expectedYears
     */
    #[DataProvider('missingYearScenarios')]
    public function testInsertCashTradeDataSendsZeroForMissingYears(array $cashAmounts, array $expectedYears): void
    {
        $calls = [];
        $handler = $this->createOfferRecordingHandler($calls);

        $handler->insertCashTradeData(999, 'Miami Heat', 'Golden State Warriors', $cashAmounts);

        $this->assertSame([[999, 'Miami Heat', 'Golden State Warriors', ...$expectedYears]], $calls);
    }

    /**
     * @return array<string, array{array<int, int>, list<int>}>
     */
    public static function missingYearScenarios(): array
    {
        return [
            'even years missing' => [[1 => 101, 3 => 303, 5 => 505], [101, 0, 303, 0, 505, 0]],
            'every year missing' => [[], [0, 0, 0, 0, 0, 0]],
        ];
    }

    public function testInsertCashTradeDataReturnsFalseWhenNoRowIsInserted(): void
    {
        $calls = [];
        $handler = $this->createOfferRecordingHandler($calls, 0);

        $this->assertFalse($handler->insertCashTradeData(999, 'Miami Heat', 'Golden State Warriors', [1 => 101]));
        $this->assertCount(1, $calls);
    }

    #[DataProvider('stringZeroYears')]
    public function testCalculateContractTotalYearsReadsStringZeroAsUnpaid(int $year): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);

        $this->assertSame(1, $handler->calculateContractTotalYears([1 => 100, $year => '0']));
        $this->assertSame($year, $handler->calculateContractTotalYears([1 => 100, $year => '5']));
    }

    /**
     * @return array<string, array{int}>
     */
    public static function stringZeroYears(): array
    {
        return ['year 2' => [2], 'year 3' => [3], 'year 4' => [4], 'year 5' => [5], 'year 6' => [6]];
    }

    public function testHasCashInTradeReadsStringZeroAsNoCash(): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);

        // @phpstan-ignore argument.type (string amounts are the behavior under test)
        $this->assertFalse($handler->hasCashInTrade([1 => '0', 2 => '0']));
        // @phpstan-ignore argument.type (string amounts are the behavior under test)
        $this->assertTrue($handler->hasCashInTrade([1 => '0', 2 => '5']));
    }

    public function testHasCashInTradeCountsOnlySavedYears(): void
    {
        $handler = new CashTransactionHandler($this->mockDb, $this->mockCommonRepo);

        $this->assertFalse($handler->hasCashInTrade([0 => 500]));
        $this->assertFalse($handler->hasCashInTrade([7 => 500]));
        $this->assertTrue($handler->hasCashInTrade([0 => 0, 1 => 100]));
        $this->assertTrue($handler->hasCashInTrade([6 => 100]));
    }

    public function testFormatCashTradeTextListsOnlyYearsOneThroughSix(): void
    {
        $text = CashTransactionHandler::formatCashTradeText([0 => 900, 1 => 101, 2 => 0, 3 => 303, 4 => 404, 5 => 505, 6 => 606, 7 => 700], 'Miami Heat', 'Boston Celtics', 2007);

        $this->assertSame(
            'The Miami Heat send 101 in cash to the Boston Celtics for 2006-2007.<br>'
            . 'The Miami Heat send 303 in cash to the Boston Celtics for 2008-2009.<br>'
            . 'The Miami Heat send 404 in cash to the Boston Celtics for 2009-2010.<br>'
            . 'The Miami Heat send 505 in cash to the Boston Celtics for 2010-2011.<br>'
            . 'The Miami Heat send 606 in cash to the Boston Celtics for 2011-2012.<br>',
            $text
        );
    }

    public function testFormatCashTradeTextSkipsAStringZeroAmount(): void
    {
        // @phpstan-ignore argument.type (string amounts are the behavior under test)
        $text = CashTransactionHandler::formatCashTradeText([1 => '0', 2 => '202'], 'Miami Heat', 'Boston Celtics', 2007);

        $this->assertSame('The Miami Heat send 202 in cash to the Boston Celtics for 2007-2008.<br>', $text);
    }
}
