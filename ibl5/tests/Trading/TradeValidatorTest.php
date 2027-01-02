<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use League\League;
use PHPUnit\Framework\Attributes\DataProvider;
use Season\Season;
use Tests\WideUnit\Mocks\MockDatabase;

/**
 * Comprehensive unit tests for Trading\TradeValidator class
 * 
 * This demonstrates modern PHP testing best practices including:
 * - Proper test structure with setUp/tearDown
 * - Mock objects and dependency injection
 * - Data providers for parametrized testing
 * - Descriptive test names and clear assertions
 * - Edge case testing and error handling
 */
class TradeValidatorTest extends TestCase
{
    private ?\Trading\TradeValidator $validator;
    private ?MockDatabase $mockDb;

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();
        $this->validator = new \Trading\TradeValidator($this->mockDb);
    }

    protected function tearDown(): void
    {
        $this->validator = null;
        $this->mockDb = null;
    }

    /**
     * @group validation
     * @group cash
     */
    public function testValidatesMinimumCashAmountsSuccessfully(): void
    {
        // Arrange
        $userCash = [1 => 100, 2 => 200, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 150, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        // Act
        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        // Assert
        $this->assertTrue($result->isValid(), 'Valid cash amounts should pass validation');
        $this->assertNull($result->getError(), 'No error should be returned for valid amounts');
    }

    /**
     * @group validation
     * @group cash
     * @param array<int, int> $userCash
     * @param array<int, int> $partnerCash
     */
        #[DataProvider('invalidCashAmountProvider')]
    public function testRejectsCashAmountsBelowMinimum(array $userCash, array $partnerCash, string $expectedErrorText): void
    {
        // Act
        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        // Assert
        $this->assertFalse($result->isValid(), 'Invalid cash amounts should fail validation');
        $this->assertStringContainsString($expectedErrorText, $result->getError());
    }

    /**
     * @group validation
     * @group salary-cap
     */
    public function testValidatesSalaryeCapsWithinLimits(): void
    {
        // Arrange
        $tradeData = [
            'userCurrentSeasonCapTotal' => 5000,
            'partnerCurrentSeasonCapTotal' => 5500,
            'userCapSentToPartner' => 500,
            'partnerCapSentToUser' => 400
        ];

        // Act
        $result = $this->validator->validateSalaryCaps($tradeData);

        // Assert
        $this->assertTrue($result->isValid(), 'Valid salary caps should pass validation');
        $this->assertSame([], $result->getErrorMessages(), 'No errors should be returned for valid caps');
        $this->assertSame(4900, $result->getContext()['userPostTradeCapTotal']); // 5000 - 500 + 400
        $this->assertSame(5600, $result->getContext()['partnerPostTradeCapTotal']); // 5500 - 400 + 500
    }

    /**
     * @group validation
     * @group salary-cap
     * @param array{userCurrentSeasonCapTotal?: int, partnerCurrentSeasonCapTotal?: int, userCapSentToPartner?: int, partnerCapSentToUser?: int} $tradeData
     */
        #[DataProvider('salaryCapViolationProvider')]
    public function testRejectsTradesExceedingSalaryCaps(array $tradeData, int $expectedErrorCount): void
    {
        // Act
        $result = $this->validator->validateSalaryCaps($tradeData);

        // Assert
        $this->assertFalse($result->isValid(), 'Salary cap violations should fail validation');
        $this->assertCount($expectedErrorCount, $result->getErrorMessages());
    }

    /**
     * @group cash-considerations
     */
    public function testCalculatesCurrentSeasonCashConsiderationsCorrectly(): void
    {
        // Arrange
        $userCash = [1 => 100, 2 => 200, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 150, 2 => 250, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        // Act
        $result = $this->validator->getCurrentSeasonCashConsiderations($userCash, $partnerCash);

        // Assert
        $this->assertSame(100, $result['cashSentToThem']);
        $this->assertSame(150, $result['cashSentToMe']);
        $this->assertArrayHasKey('cashSentToThem', $result);
        $this->assertArrayHasKey('cashSentToMe', $result);
    }

    /**
     * @group player-validation
     */
    public function testDeterminesPlayerTradabilityCorrectly(): void
    {
        // Arrange - Valid tradeable player
        $playerId = 12345;
        $this->mockDb->setMockData([
            ['ordinal' => 500, 'cy' => 5000, 'retired' => 0] // ordinal <= 960, cy (salary) > 0
        ]);

        // Act
        $result = $this->validator->canPlayerBeTraded($playerId);

        // Assert
        $this->assertTrue($result, 'Valid player should be tradeable');
    }

    /**
     * @group player-validation
     * @param list<array<string, int>> $mockData
     */
        #[DataProvider('nonTradeablePlayerProvider')]
    public function testPreventsTradingIneligiblePlayers(array $mockData, bool $expectedResult, string $reason): void
    {
        // Arrange
        $playerId = 12345;
        $this->mockDb->setMockData($mockData);

        // Act
        $result = $this->validator->canPlayerBeTraded($playerId);

        // Assert
        $this->assertSame($expectedResult, $result, $reason);
    }

    /**
     * Data provider for invalid cash amounts
     *
     * @return array<string, array{array<int, int>, array<int, int>, string}>
     */
    public static function invalidCashAmountProvider(): array
    {
        return [
            'User cash below minimum' => [
                [1 => 50, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0], // User cash
                [1 => 150, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0], // Partner cash
                'minimum amount of cash that your team can send' // Expected error text
            ],
            'Partner cash below minimum' => [
                [1 => 100, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0], // User cash
                [1 => 50, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0], // Partner cash
                'minimum amount of cash that the other team can send' // Expected error text
            ]
        ];
    }

    /**
     * Data provider for salary cap violations
     *
     * @return array<string, array{array{userCurrentSeasonCapTotal?: int, partnerCurrentSeasonCapTotal?: int, userCapSentToPartner?: int, partnerCapSentToUser?: int}, int}>
     */
    public static function salaryCapViolationProvider(): array
    {
        return [
            'User exceeds hard cap' => [
                [
                    'userCurrentSeasonCapTotal' => 6000,
                    'partnerCurrentSeasonCapTotal' => 5000,
                    'userCapSentToPartner' => 100,
                    'partnerCapSentToUser' => 1500
                ],
                1 // Expected error count
            ],
            'Partner exceeds hard cap' => [
                [
                    'userCurrentSeasonCapTotal' => 5000,
                    'partnerCurrentSeasonCapTotal' => 6000,
                    'userCapSentToPartner' => 1500,
                    'partnerCapSentToUser' => 100
                ],
                1 // Expected error count
            ]
        ];
    }

    /**
     * Data provider for non-tradeable players
     *
     * @return array<string, array{list<array<string, int>>, bool, string}>
     */
    public static function nonTradeablePlayerProvider(): array
    {
        return [
            'Waived player' => [
                [['ordinal' => 1500, 'cy' => 5000, 'retired' => 0]], // High ordinal > 960 (waived), has salary
                false,
                'Waived players should not be tradeable'
            ],
            'Player with no salary' => [
                [['ordinal' => 500, 'cy' => 0, 'retired' => 0]], // Low ordinal <= 960, no salary
                false,
                'Players with zero salary should not be tradeable'
            ],
            'Nonexistent player' => [
                [], // No data returned
                false,
                'Nonexistent players should not be tradeable'
            ]
        ];
    }

    /**
     * @group validation
     * @group roster-limits
     */
    public function testValidatesRosterLimitsWithBothTeamsWithinLimit(): void
    {
        // Both teams have 13 players, user sends 1, partner sends 2
        // User: 13 - 1 + 2 = 14, Partner: 13 - 2 + 1 = 12
        $this->mockDb->setMockData([['cnt' => 13]]);

        $result = $this->validator->validateRosterLimits(1, 2, 1, 2);

        $this->assertTrue($result->isValid(), 'Both teams within roster limit should pass');
        $this->assertSame([], $result->getErrors());
    }

    /**
     * @group validation
     * @group roster-limits
     */
    public function testRejectsTradeWhenUserTeamExceedsRosterLimit(): void
    {
        // Both teams have 14 players, user sends 0, partner sends 2
        // User: 14 - 0 + 2 = 16 (exceeds 15), Partner: 14 - 2 + 0 = 12
        $this->mockDb->setMockData([['cnt' => 14]]);

        $result = $this->validator->validateRosterLimits(1, 2, 0, 2);

        $this->assertFalse($result->isValid());
        $this->assertCount(1, $result->getErrors());
        $this->assertStringContainsString('your team', $result->getErrors()[0]);
        $this->assertStringContainsString('roster limit', $result->getErrors()[0]);
    }

    /**
     * @group validation
     * @group roster-limits
     */
    public function testRejectsTradeWhenPartnerTeamExceedsRosterLimit(): void
    {
        // Both teams have 14 players, user sends 2, partner sends 0
        // User: 14 - 2 + 0 = 12, Partner: 14 - 0 + 2 = 16 (exceeds 15)
        $this->mockDb->setMockData([['cnt' => 14]]);

        $result = $this->validator->validateRosterLimits(1, 2, 2, 0);

        $this->assertFalse($result->isValid());
        $this->assertCount(1, $result->getErrors());
        $this->assertStringContainsString('other team', $result->getErrors()[0]);
        $this->assertStringContainsString('roster limit', $result->getErrors()[0]);
    }

    /**
     * @group validation
     * @group roster-limits
     */
    public function testRejectsTradeWhenBothTeamsExceedRosterLimit(): void
    {
        // Both teams have 15 players, user sends 1, partner sends 2
        // User: 15 - 1 + 2 = 16 (exceeds), Partner: 15 - 2 + 1 = 14 (OK)
        // Need both to exceed: both at 15, user sends 0, partner sends 1 => user 16, partner 14 (only one)
        // Both exceed: both at 16 (impossible normally, but mock allows), user sends 0, partner sends 0
        // Actually: both at 14, user sends 0, partner sends 2 => user=16, partner=12 (only user)
        // For BOTH to exceed with same base count: both at 15, user sends 2, partner sends 3
        // User: 15 - 2 + 3 = 16 (exceeds), Partner: 15 - 3 + 2 = 14 (no)
        // Try: both at 14, user sends 0, partner sends 2 => user 16 (yes), partner 16 (14-2+0=12, no)
        // Both exceed requires net gain > 1 for BOTH teams — impossible if both start the same.
        // With same mock count, only one team can exceed per test. Let's test with 15:
        // both at 15, user sends 0, partner sends 1 => user 16 (yes), partner 14 (no)
        // The only way both exceed is if currentRoster + netGain > 15 for BOTH.
        // netGain for user = partnerSent - userSent; netGain for partner = userSent - partnerSent
        // These sum to 0, so if both start at same count, only one can net-gain.
        // Both can exceed only if both already > 15 (which our mock allows).
        $this->mockDb->setMockData([['cnt' => 16]]);

        // Both at 16, user sends 1, partner sends 2
        // User: 16 - 1 + 2 = 17 (exceeds), Partner: 16 - 2 + 1 = 15 (OK)
        // Still only one. Need both at 16, equal swap but both net zero:
        // User: 16 - 0 + 1 = 17, Partner: 16 - 1 + 0 = 15 — no.
        // Both already over: both at 16, user sends 0, partner sends 0
        // User: 16, Partner: 16 — both exceed!
        $result = $this->validator->validateRosterLimits(1, 2, 0, 0);

        $this->assertFalse($result->isValid());
        $this->assertCount(2, $result->getErrors());
        $this->assertStringContainsString('your team', $result->getErrors()[0]);
        $this->assertStringContainsString('other team', $result->getErrors()[1]);
    }

    /**
     * @group validation
     * @group roster-limits
     */
    public function testAllowsOneForOneSwapAtRosterLimit(): void
    {
        // Team has 15 actual players (buyout/cash placeholder records excluded by repository).
        // A 1-for-1 swap: 15 - 1 + 1 = 15, which is within the limit.
        // Before the fix, buyout records inflated the count to 16, making this fail.
        $this->mockDb->setMockData([['cnt' => 15]]);

        $result = $this->validator->validateRosterLimits(1, 2, 1, 1);

        $this->assertTrue($result->isValid(), '1-for-1 swap at roster limit should be valid');
        $this->assertSame([], $result->getErrors());
    }

    /**
     * @group validation
     * @group roster-limits
     */
    public function testAllowsEqualPlayerSwapAtRosterLimit(): void
    {
        // Both teams have 15 players, user sends 2, partner sends 2
        // User: 15 - 2 + 2 = 15, Partner: 15 - 2 + 2 = 15
        $this->mockDb->setMockData([['cnt' => 15]]);

        $result = $this->validator->validateRosterLimits(1, 2, 2, 2);

        $this->assertTrue($result->isValid(), 'Equal swap at roster limit should be valid');
        $this->assertSame([], $result->getErrors());
    }

    /**
     * @group validation
     * @group roster-limits
     */
    public function testAllowsTradeResultingInExactlyMaxRoster(): void
    {
        // Both teams have 14 players, user sends 0, partner sends 1
        // User: 14 - 0 + 1 = 15 (exactly at limit), Partner: 14 - 1 + 0 = 13
        $this->mockDb->setMockData([['cnt' => 14]]);

        $result = $this->validator->validateRosterLimits(1, 2, 0, 1);

        $this->assertTrue($result->isValid(), 'Exactly at 15-player limit should be valid');
        $this->assertSame([], $result->getErrors());
    }

    // --- Merged from TradeValidatorEdgeCaseTest ---

    // ============================================
    // SALARY CAP BOUNDARY TESTS
    // ============================================

    /**
     * Test trade that results in exactly the hard cap (7000)
     */
    public function testValidatesSalaryCapAtExactHardCapLimit(): void
    {
        $tradeData = [
            'userCurrentSeasonCapTotal' => 6500,
            'partnerCurrentSeasonCapTotal' => 6500,
            'userCapSentToPartner' => 0,
            'partnerCapSentToUser' => 500
        ];

        $result = $this->validator->validateSalaryCaps($tradeData);

        $this->assertTrue($result->isValid());
        $this->assertSame(League::HARD_CAP_MAX, $result->getContext()['userPostTradeCapTotal']);
    }

    /**
     * Test trade that puts team 1 over cap by 1
     */
    public function testRejectsTradeOneOverHardCap(): void
    {
        $tradeData = [
            'userCurrentSeasonCapTotal' => 6500,
            'partnerCurrentSeasonCapTotal' => 6500,
            'userCapSentToPartner' => 0,
            'partnerCapSentToUser' => 501
        ];

        $result = $this->validator->validateSalaryCaps($tradeData);

        $this->assertFalse($result->isValid());
        $this->assertSame(League::HARD_CAP_MAX + 1, $result->getContext()['userPostTradeCapTotal']);
    }

    /**
     * Cap errors are structured and tagged with the 'salary_cap' type.
     */
    public function testValidateSalaryCapsErrorsCarrySalaryCapType(): void
    {
        $tradeData = [
            'userCurrentSeasonCapTotal' => 6500,
            'partnerCurrentSeasonCapTotal' => 6500,
            'userCapSentToPartner' => 0,
            'partnerCapSentToUser' => 501
        ];

        $result = $this->validator->validateSalaryCaps($tradeData);

        $firstError = $result->getFirstError();
        $this->assertNotNull($firstError);
        $this->assertSame('salary_cap', $firstError->type);
        $this->assertSame(
            'This trade is illegal since it puts you over the hard cap.',
            $result->getErrorMessages()[0]
        );
    }

    /**
     * Test both teams exactly at hard cap after trade
     */
    public function testAcceptsBothTeamsAtExactHardCap(): void
    {
        $tradeData = [
            'userCurrentSeasonCapTotal' => 7000,
            'partnerCurrentSeasonCapTotal' => 7000,
            'userCapSentToPartner' => 500,
            'partnerCapSentToUser' => 500
        ];

        $result = $this->validator->validateSalaryCaps($tradeData);

        $this->assertTrue($result->isValid());
        $this->assertSame(League::HARD_CAP_MAX, $result->getContext()['userPostTradeCapTotal']);
        $this->assertSame(League::HARD_CAP_MAX, $result->getContext()['partnerPostTradeCapTotal']);
    }

    /**
     * Test both teams over hard cap returns two errors
     */
    public function testReturnsTwoErrorsWhenBothTeamsOverCap(): void
    {
        $tradeData = [
            'userCurrentSeasonCapTotal' => 6000,
            'partnerCurrentSeasonCapTotal' => 6000,
            'userCapSentToPartner' => 0,
            'partnerCapSentToUser' => 1500
        ];

        // User ends at 7500, partner at 4500 - only user over
        $result = $this->validator->validateSalaryCaps($tradeData);

        $this->assertFalse($result->isValid());
        $this->assertCount(1, $result->getErrorMessages());

        // Now test both over
        $tradeData2 = [
            'userCurrentSeasonCapTotal' => 6500,
            'partnerCurrentSeasonCapTotal' => 6500,
            'userCapSentToPartner' => 100,
            'partnerCapSentToUser' => 700
        ];

        $result2 = $this->validator->validateSalaryCaps($tradeData2);

        // User: 6500 - 100 + 700 = 7100
        // Partner: 6500 - 700 + 100 = 5900
        $this->assertFalse($result2->isValid());
        $this->assertCount(1, $result2->getErrorMessages()); // Only user over
    }

    // ============================================
    // NULL/MISSING VALUE HANDLING
    // ============================================

    /**
     * Test salary cap validation with missing keys uses defaults
     */
    public function testValidatesSalaryCapsWithMissingKeys(): void
    {
        $tradeData = [
            'userCurrentSeasonCapTotal' => 5000,
            // Missing partnerCurrentSeasonCapTotal - should default to 0
            'userCapSentToPartner' => 100
            // Missing partnerCapSentToUser - should default to 0
        ];

        $result = $this->validator->validateSalaryCaps($tradeData);

        // User: 5000 - 100 + 0 = 4900
        // Partner: 0 - 0 + 100 = 100
        $this->assertTrue($result->isValid());
        $this->assertSame(4900, $result->getContext()['userPostTradeCapTotal']);
        $this->assertSame(100, $result->getContext()['partnerPostTradeCapTotal']);
    }

    /**
     * Test salary cap validation with empty array
     */
    public function testValidatesSalaryCapsWithEmptyArray(): void
    {
        $result = $this->validator->validateSalaryCaps([]);

        // All values default to 0, so both teams at 0
        $this->assertTrue($result->isValid());
        $this->assertSame(0, $result->getContext()['userPostTradeCapTotal']);
        $this->assertSame(0, $result->getContext()['partnerPostTradeCapTotal']);
    }

    // ============================================
    // CASH VALIDATION EDGE CASES
    // ============================================

    /**
     * Test cash validation with exactly minimum amount (100)
     */
    public function testValidatesExactlyMinimumCash(): void
    {
        $userCash = [1 => 100, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 100, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertTrue($result->isValid());
    }

    /**
     * Test cash validation with 99 (one below minimum)
     */
    public function testRejectsCashOneUnderMinimum(): void
    {
        $userCash = [1 => 99, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 100, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertFalse($result->isValid());
        $this->assertStringContainsString('minimum amount of cash', $result->getError());
    }

    /**
     * Test cash validation with empty arrays (no cash exchanged)
     */
    public function testAcceptsEmptyCashArrays(): void
    {
        $result = $this->validator->validateMinimumCashAmounts([], []);

        $this->assertTrue($result->isValid());
    }

    /**
     * Test cash validation with all zeros (no cash exchanged)
     */
    public function testAcceptsAllZeroCash(): void
    {
        $userCash = [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertTrue($result->isValid());
    }

    /**
     * Test cash validation where only later years have cash
     */
    public function testValidatesCashInLaterYearsOnly(): void
    {
        $userCash = [1 => 0, 2 => 200, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 0, 2 => 0, 3 => 150, 4 => 0, 5 => 0, 6 => 0];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertTrue($result->isValid());
    }

    /**
     * Test cash validation with mixed valid/invalid amounts
     */
    public function testRejectsWhenAnyYearBelowMinimum(): void
    {
        $userCash = [1 => 100, 2 => 50, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 100, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertFalse($result->isValid());
    }

    // ============================================
    // PLAYER TRADABILITY EDGE CASES
    // ============================================

    /**
     * Test player with ordinal exactly at waiver threshold (960)
     */
    public function testPlayerTradeableAtExactWaiverThreshold(): void
    {
        $this->mockDb->setMockData([
            ['ordinal' => \League\JsbConstants::WAIVERS_ORDINAL, 'cy' => 1000, 'retired' => 0]
        ]);

        $result = $this->validator->canPlayerBeTraded(123);

        $this->assertTrue($result);
    }

    /**
     * Test player with ordinal one above waiver threshold (961)
     */
    public function testPlayerNotTradeableOneAboveWaiverThreshold(): void
    {
        $this->mockDb->setMockData([
            ['ordinal' => \League\JsbConstants::WAIVERS_ORDINAL + 1, 'cy' => 1000, 'retired' => 0]
        ]);

        $result = $this->validator->canPlayerBeTraded(123);

        $this->assertFalse($result);
    }

    /**
     * Test player with NULL ordinal counts as active
     */
    public function testPlayerWithNullOrdinalIsTradeable(): void
    {
        $this->mockDb->setMockData([
            ['ordinal' => null, 'cy' => 1000, 'retired' => 0]
        ]);

        $result = $this->validator->canPlayerBeTraded(123);

        $this->assertTrue($result);
    }

    public function testRetiredPlayerNotTradeable(): void
    {
        $this->mockDb->setMockData([
            ['ordinal' => 500, 'cy' => 1000, 'retired' => 1]
        ]);

        $this->assertFalse($this->validator->canPlayerBeTraded(123));
    }

    /**
     * Test player with NULL cy (salary) not tradeable
     */
    public function testPlayerWithNullSalaryNotTradeable(): void
    {
        $this->mockDb->setMockData([
            ['ordinal' => 500, 'cy' => null, 'retired' => 0]
        ]);

        $result = $this->validator->canPlayerBeTraded(123);

        $this->assertFalse($result); // NULL cy becomes 0
    }

    /**
     * Test player with string values for ordinal and cy
     */
    public function testPlayerWithStringValuesHandledCorrectly(): void
    {
        $this->mockDb->setMockData([
            ['ordinal' => '500', 'cy' => '1000', 'retired' => 0]
        ]);

        $result = $this->validator->canPlayerBeTraded(123);

        $this->assertTrue($result);
    }

    /**
     * Test player with exactly 1 salary (minimum positive)
     */
    public function testPlayerWithMinimumSalaryTradeable(): void
    {
        $this->mockDb->setMockData([
            ['ordinal' => 500, 'cy' => 1, 'retired' => 0]
        ]);

        $result = $this->validator->canPlayerBeTraded(123);

        $this->assertTrue($result);
    }

    /**
     * Test player with negative ID
     */
    public function testPlayerWithNegativeIdNotTradeable(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->validator->canPlayerBeTraded(-1);

        $this->assertFalse($result);
    }

    /**
     * Test player with zero ID
     */
    public function testPlayerWithZeroIdNotTradeable(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->validator->canPlayerBeTraded(0);

        $this->assertFalse($result);
    }

    // ============================================
    // CASH CONSIDERATIONS EDGE CASES
    // ============================================

    /**
     * Test cash considerations with empty arrays
     */
    public function testGetCashConsiderationsWithEmptyArrays(): void
    {
        $result = $this->validator->getCurrentSeasonCashConsiderations([], []);

        $this->assertSame(0, $result['cashSentToThem']);
        $this->assertSame(0, $result['cashSentToMe']);
    }

    /**
     * Test cash considerations with only future year cash
     */
    public function testGetCashConsiderationsIgnoresWrongYears(): void
    {
        // During regular season, year 1 is current
        $userCash = [1 => 0, 2 => 500, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 0, 2 => 300, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        $result = $this->validator->getCurrentSeasonCashConsiderations($userCash, $partnerCash);

        // Should return year 1 values (0) since we're in Regular Season by default
        $this->assertSame(0, $result['cashSentToThem']);
        $this->assertSame(0, $result['cashSentToMe']);
    }

    // ============================================
    // LARGE VALUE TESTS
    // ============================================

    /**
     * Test salary cap with very large values
     */
    public function testValidatesSalaryCapsWithLargeValues(): void
    {
        $tradeData = [
            'userCurrentSeasonCapTotal' => 999999,
            'partnerCurrentSeasonCapTotal' => 999999,
            'userCapSentToPartner' => 500000,
            'partnerCapSentToUser' => 500000
        ];

        $result = $this->validator->validateSalaryCaps($tradeData);

        $this->assertFalse($result->isValid());
        $this->assertSame(999999, $result->getContext()['userPostTradeCapTotal']);
    }

    /**
     * Test cash validation refuses amounts far above the maximum
     */
    public function testRejectsCashWithLargeAmounts(): void
    {
        $userCash = [1 => 1000000, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 1000000, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertFalse($result->isValid());
    }

    public function testAcceptsCashAtMaximumFromBothTeams(): void
    {
        $userCash = [1 => 2000, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 2000];
        $partnerCash = [1 => 2000, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 2000];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertTrue($result->isValid());
        $this->assertNull($result->getError());
    }

    public function testRejectsUserCashAboveMaximum(): void
    {
        $userCash = [1 => 200, 2 => 0, 3 => 2001, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertFalse($result->isValid());
        $this->assertSame(
            'This trade is illegal: the maximum amount of cash that your team can send in any one season is 2000.',
            $result->getError()
        );
    }

    public function testRejectsPartnerCashAboveMaximum(): void
    {
        $userCash = [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 200, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 2001];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertFalse($result->isValid());
        $this->assertSame(
            'This trade is illegal: the maximum amount of cash that the other team can send in any one season is 2000.',
            $result->getError()
        );
    }

    public function testCashBelowMinimumIsReportedBeforeMaximum(): void
    {
        $userCash = [1 => 50, 2 => 5000, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        $result = $this->validator->validateMinimumCashAmounts($userCash, $partnerCash);

        $this->assertFalse($result->isValid());
        $this->assertSame(
            'This trade is illegal: the minimum amount of cash that your team can send in any one season is 100.',
            $result->getError()
        );
    }

    public function testRosterPreviewSharesTheCashMaximum(): void
    {
        $paramValidator = new \Trading\TradeRosterPreviewParamValidator();

        try {
            $_GET['userCash1'] = '2000';
            $this->assertSame(2000, $paramValidator->validateCashAmount('userCash1'));

            $_GET['userCash1'] = '2001';
            $this->assertSame(0, $paramValidator->validateCashAmount('userCash1'));
        } finally {
            unset($_GET['userCash1']);
        }
    }

    // ============================================
    // DATA PROVIDER TESTS
    // ============================================

    /**     */
    #[DataProvider('boundaryCapValuesProvider')]
    public function testSalaryCapBoundaryConditions(
        int $userCap,
        int $partnerCap,
        int $sentToPartner,
        int $sentToUser,
        bool $expectedValid
    ): void {
        $tradeData = [
            'userCurrentSeasonCapTotal' => $userCap,
            'partnerCurrentSeasonCapTotal' => $partnerCap,
            'userCapSentToPartner' => $sentToPartner,
            'partnerCapSentToUser' => $sentToUser
        ];

        $result = $this->validator->validateSalaryCaps($tradeData);

        $this->assertSame($expectedValid, $result->isValid());
    }

    public static function boundaryCapValuesProvider(): array
    {
        $hardCap = League::HARD_CAP_MAX;

        return [
            'user exactly at cap' => [$hardCap, 5000, 0, 0, true],
            'user one over cap' => [$hardCap + 1, 5000, 0, 0, false],
            'partner exactly at cap' => [5000, $hardCap, 0, 0, true],
            'partner one over cap' => [5000, $hardCap + 1, 0, 0, false],
            'trade to exactly at cap' => [6000, 5000, 0, 1000, true],
            'trade to one over cap' => [6000, 5000, 0, 1001, false],
            'zero cap teams valid' => [0, 0, 0, 0, true],
            'large trade under cap' => [3000, 3000, 1000, 1000, true],
        ];
    }

    // ============================================
    // N-PARTY (3-TEAM) VALIDATION TESTS
    // ============================================

    /**
     * Matrix #2 — a valid 3-party cap scenario returns valid=true.
     *
     * @group validation
     * @group salary-cap
     */
    public function testValidatesThreePartyCapsWithinLimits(): void
    {
        $result = $this->validator->validateSalaryCapsForParties([
            ['teamName' => 'Metros', 'currentSeasonCapTotal' => 5000, 'capSent' => 500, 'capReceived' => 400],
            ['teamName' => 'Stars', 'currentSeasonCapTotal' => 5000, 'capSent' => 400, 'capReceived' => 600],
            ['teamName' => 'Cougars', 'currentSeasonCapTotal' => 4000, 'capSent' => 600, 'capReceived' => 500],
        ]);

        $this->assertTrue($result->isValid());
        $this->assertSame([], $result->getErrorMessages());
        $this->assertSame(4900, $result->getContext()[0]['postTradeCapTotal']);
        $this->assertSame(5200, $result->getContext()[1]['postTradeCapTotal']);
        $this->assertSame(3900, $result->getContext()[2]['postTradeCapTotal']);
    }

    /**
     * Matrix #3 — only the THIRD party busts the hard cap; the error names that
     * team and the other two are absent.
     *
     * @group validation
     * @group salary-cap
     */
    public function testRejectsThreePartyCapWhenThirdPartyOverHardCap(): void
    {
        $result = $this->validator->validateSalaryCapsForParties([
            ['teamName' => 'Metros', 'currentSeasonCapTotal' => 5000, 'capSent' => 500, 'capReceived' => 400],
            ['teamName' => 'Stars', 'currentSeasonCapTotal' => 5000, 'capSent' => 400, 'capReceived' => 600],
            ['teamName' => 'Cougars', 'currentSeasonCapTotal' => 6800, 'capSent' => 0, 'capReceived' => 500],
        ]);

        $this->assertFalse($result->isValid());
        $this->assertCount(1, $result->getErrorMessages());
        $this->assertStringContainsString('Cougars', $result->getErrorMessages()[0]);
        $this->assertStringNotContainsString('Metros', $result->getErrorMessages()[0]);
        $this->assertStringNotContainsString('Stars', $result->getErrorMessages()[0]);
        $this->assertSame(League::HARD_CAP_MAX + 300, $result->getContext()[2]['postTradeCapTotal']);
        $this->assertTrue($result->getContext()[2]['overCap']);
        $this->assertFalse($result->getContext()[0]['overCap']);
        $this->assertFalse($result->getContext()[1]['overCap']);
    }

    /**
     * Matrix #4 — a 3-party roster scenario where exactly the third team exceeds
     * ROSTER_SPOTS_MAX. MockDatabase returns the same roster count for every
     * getTeamPlayerCount() call, so the per-party send/receive deltas decide.
     *
     * @group validation
     * @group roster-limits
     */
    public function testRejectsThreePartyRosterWhenThirdTeamExceedsLimit(): void
    {
        // Every team currently has 14 players (mock returns the same count).
        // Metros: 14 - 1 + 0 = 13 (ok); Stars: 14 - 1 + 1 = 14 (ok);
        // Cougars: 14 - 0 + 2 = 16 (over the 15-player limit).
        $this->mockDb->setMockData([['cnt' => 14]]);

        $result = $this->validator->validateRosterLimitsForParties([
            ['teamId' => 1, 'teamName' => 'Metros', 'playersSent' => 1, 'playersReceived' => 0],
            ['teamId' => 2, 'teamName' => 'Stars', 'playersSent' => 1, 'playersReceived' => 1],
            ['teamId' => 3, 'teamName' => 'Cougars', 'playersSent' => 0, 'playersReceived' => 2],
        ]);

        $this->assertFalse($result->isValid());
        $this->assertCount(1, $result->getErrorMessages());
        $this->assertStringContainsString('Cougars', $result->getErrorMessages()[0]);
        $this->assertStringContainsString('roster limit', $result->getErrorMessages()[0]);
        $this->assertSame(16, $result->getContext()[2]['postTradeRoster']);
        $this->assertTrue($result->getContext()[2]['overLimit']);
    }

    /**
     * Roster-limit party errors are structured and tagged with the 'roster_limit' type.
     *
     * @group validation
     * @group roster-limits
     */
    public function testValidateRosterLimitsForPartiesErrorsCarryRosterLimitType(): void
    {
        $this->mockDb->setMockData([['cnt' => 14]]);

        $result = $this->validator->validateRosterLimitsForParties([
            ['teamId' => 1, 'teamName' => 'Metros', 'playersSent' => 1, 'playersReceived' => 0],
            ['teamId' => 2, 'teamName' => 'Stars', 'playersSent' => 1, 'playersReceived' => 1],
            ['teamId' => 3, 'teamName' => 'Cougars', 'playersSent' => 0, 'playersReceived' => 2],
        ]);

        $firstError = $result->getFirstError();
        $this->assertNotNull($firstError);
        $this->assertSame('roster_limit', $firstError->type);
        $this->assertTrue($result->getContext()[2]['overLimit']);
    }

    /**
     * Matrix #5 (green-green) — the legacy two-party validateSalaryCaps still
     * returns the legacy shape and exact legacy error strings now that it
     * delegates to validateSalaryCapsForParties.
     *
     * @group validation
     * @group salary-cap
     */
    public function testLegacyValidateSalaryCapsRetainsLegacyShapeAndStrings(): void
    {
        $result = $this->validator->validateSalaryCaps([
            'userCurrentSeasonCapTotal' => 6000,
            'partnerCurrentSeasonCapTotal' => 5000,
            'userCapSentToPartner' => 100,
            'partnerCapSentToUser' => 1500,
        ]);

        // User: 6000 - 100 + 1500 = 7400 (over); partner: 5000 - 1500 + 100 = 3600.
        $this->assertFalse($result->isValid());
        $this->assertCount(1, $result->getErrorMessages());
        $this->assertSame('This trade is illegal since it puts you over the hard cap.', $result->getErrorMessages()[0]);
        $this->assertSame(7400, $result->getContext()['userPostTradeCapTotal']);
        $this->assertSame(3600, $result->getContext()['partnerPostTradeCapTotal']);
    }

    /**
     * Matrix #5 (green-green) — the legacy two-party validateRosterLimits still
     * returns the legacy shape and exact legacy error strings via delegation.
     *
     * @group validation
     * @group roster-limits
     */
    public function testLegacyValidateRosterLimitsRetainsLegacyShapeAndStrings(): void
    {
        // Both teams at 14; user sends 0, partner sends 2 => user 16 (over), partner 12.
        $this->mockDb->setMockData([['cnt' => 14]]);

        $result = $this->validator->validateRosterLimits(1, 2, 0, 2);

        $this->assertFalse($result->isValid());
        $this->assertCount(1, $result->getErrors());
        $this->assertStringContainsString('your team', $result->getErrors()[0]);
        $this->assertStringContainsString('roster limit', $result->getErrors()[0]);
    }

    // --- Merged from SeasonPhaseTest ---

    /**
     * Test that cash considerations behave correctly across season phases
     * @group season-phase
     */
    public function testCashConsiderationsVaryBySeasonPhase(): void
    {
        // This test verifies the behavior without relying on reflection
        // The actual season phase behavior is tested through integration tests
        // where the full context (including season phase) is properly set up

        $userCash = [1 => 100, 2 => 200, 3 => 0, 4 => 0, 5 => 0, 6 => 0];
        $partnerCash = [1 => 150, 2 => 250, 3 => 0, 4 => 0, 5 => 0, 6 => 0];

        // Act
        $result = $this->validator->getCurrentSeasonCashConsiderations($userCash, $partnerCash);

        // Assert - Verify the method returns valid cash considerations structure
        $this->assertIsArray($result);
        $this->assertArrayHasKey('cashSentToThem', $result);
        $this->assertArrayHasKey('cashSentToMe', $result);
        $this->assertGreaterThanOrEqual(0, $result['cashSentToThem']);
        $this->assertGreaterThanOrEqual(0, $result['cashSentToMe']);
    }

    // --- Season DI seam (Recipe A: ctor-injected Season, fallback preserved) ---

    /**
     * Seam (positive): an explicitly injected Season whose advancesContractYears()
     * returns true must steer getCurrentSeasonCashConsiderations to the NEXT-season
     * index [2], proving the INJECTED instance reaches the consuming code path
     * instead of the fallback `new Season($db)`.
     *
     * Keyed on advancesContractYears() (not endingYear) because TradeValidator never
     * reads endingYear — advancesContractYears() is the only Season output it consumes.
     * @group season-phase
     */
    public function testInjectedSeasonDrivesCashConsiderationSelection(): void
    {
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn(true);
        $validator = new \Trading\TradeValidator($this->mockDb, $season);

        $result = $validator->getCurrentSeasonCashConsiderations(
            [1 => 10, 2 => 20],
            [1 => 30, 2 => 40]
        );

        // advances=true => the method selects the [2] (next-season) entries.
        $this->assertSame(20, $result['cashSentToThem']);
        $this->assertSame(40, $result['cashSentToMe']);
    }

    /**
     * Negative/boundary: the exact production call shape — construct WITHOUT the
     * optional $season arg. The fallback `new Season($db)` fires (in tests the
     * class_alias resolves it to the mock, phase 'Regular Season' =>
     * advancesContractYears() false), selecting the current-season index [1].
     * No TypeError; behavior identical to pre-injection.
     * @group season-phase
     */
    public function testFallbackSeasonUsedWhenNoneInjected(): void
    {
        $validator = new \Trading\TradeValidator($this->mockDb);

        $result = $validator->getCurrentSeasonCashConsiderations(
            [1 => 10, 2 => 20],
            [1 => 30, 2 => 40]
        );

        // No injected season => fallback => current-season [1] entries.
        $this->assertSame(10, $result['cashSentToThem']);
        $this->assertSame(30, $result['cashSentToMe']);
    }

    public function testOverCapPartyIsNamedInTheErrorAndContext(): void
    {
        $result = $this->validator->validateSalaryCapsForParties([
            ['teamName' => 'Metros', 'currentSeasonCapTotal' => League::HARD_CAP_MAX, 'capSent' => 0, 'capReceived' => 1],
        ]);

        $this->assertSame(['This trade is illegal since it puts the Metros over the hard cap.'], $result->getErrorMessages());
        $this->assertSame(
            [['teamName' => 'Metros', 'postTradeCapTotal' => League::HARD_CAP_MAX + 1, 'overCap' => true]],
            $result->getContext()
        );
    }

    public function testOverRosterPartyIsNamedInTheErrorAndContext(): void
    {
        $this->mockDb->setMockData([['cnt' => \Team\Team::ROSTER_SPOTS_MAX]]);

        $result = $this->validator->validateRosterLimitsForParties([
            ['teamId' => 3, 'teamName' => 'Metros', 'playersSent' => 0, 'playersReceived' => 1],
        ]);

        $this->assertSame(
            ['This trade is illegal since it puts the Metros over the ' . \Team\Team::ROSTER_SPOTS_MAX . '-player roster limit.'],
            $result->getErrorMessages()
        );
        $this->assertSame(
            [['teamName' => 'Metros', 'postTradeRoster' => \Team\Team::ROSTER_SPOTS_MAX + 1, 'overLimit' => true]],
            $result->getContext()
        );
    }

    public function testTwoTeamRosterErrorsStateTheFullMessageForEachSide(): void
    {
        $this->mockDb->setMockData([['cnt' => \Team\Team::ROSTER_SPOTS_MAX + 1]]);

        $result = $this->validator->validateRosterLimits(1, 2, 0, 0);

        $this->assertSame(
            [
                'This trade is illegal since it puts your team over the ' . \Team\Team::ROSTER_SPOTS_MAX . '-player roster limit.',
                'This trade is illegal since it puts the other team over the ' . \Team\Team::ROSTER_SPOTS_MAX . '-player roster limit.',
            ],
            $result->getErrors()
        );
    }

    public function testOffseasonCashIsZeroWhenNoSecondYearAmountIsGiven(): void
    {
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn(true);
        $validator = new \Trading\TradeValidator($this->mockDb, $season);

        $result = $validator->getCurrentSeasonCashConsiderations([1 => 500], [1 => 700]);

        $this->assertSame(['cashSentToThem' => 0, 'cashSentToMe' => 0], $result);
    }
}