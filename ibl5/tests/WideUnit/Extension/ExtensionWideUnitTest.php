<?php

declare(strict_types=1);

namespace Tests\WideUnit\Extension;

use Tests\WideUnit\WideUnitTestCase;
use Extension\ExtensionService;
use Negotiation\Contracts\NegotiationServiceInterface;

/**
 * Integration tests for complete contract extension workflows
 * 
 * Tests end-to-end scenarios combining validation, evaluation, and database operations:
 * - Successful extension scenarios
 * - Failed extension scenarios
 * - Edge cases and special conditions
 * 
 * @covers \Extension\ExtensionService
 * @covers \Extension\ExtensionValidator
 * @covers \Extension\ExtensionOfferEvaluator
 * @covers \Extension\ExtensionRepository
 */
class ExtensionWideUnitTest extends WideUnitTestCase
{
    /**
     * Run the real service with server demands set to 85% of the offer's average,
     * the level these accept/reject scenarios were written against.
     *
     * @param array{teamName: string, playerID: int, offer: array{year1: int, year2: int, year3: int, year4: int, year5: int}} $extensionData
     * @return array<string, mixed>
     */
    private function processExtension(array $extensionData): array
    {
        $years = count(array_filter($extensionData['offer'], static fn (int $salary): bool => $salary !== 0));
        $total = $years === 0 ? 0 : (int) round(array_sum($extensionData['offer']) * 0.85);

        $negotiation = self::createStub(NegotiationServiceInterface::class);
        $negotiation->method('resolveExtensionDemands')->willReturn([
            'valid' => true,
            'demands' => [
                'year1' => 0, 'year2' => 0, 'year3' => 0, 'year4' => 0, 'year5' => 0,
                'year6' => 0, 'years' => max(1, $years), 'total' => max(1, $total), 'modifier' => 1.0,
            ],
        ]);

        return (new ExtensionService($this->mockDb, negotiationService: $negotiation))
            ->processExtension($extensionData);
    }

    /**
     * @group integration
     * @group success-scenarios
     */
    public function testCompleteSuccessfulExtensionWorkflow(): void
    {
        // Arrange - Setup complete player and team data
        $this->setupSuccessfulExtensionScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1100,
                'year3' => 1200,
                'year4' => 1300,
                'year5' => 1400
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertTrue($result['success']);
        $this->assertTrue($result['accepted']);
        $this->assertStringContainsString('accept', $result['message']);
        
        // Verify database operations were performed
        $queries = $this->getExecutedQueries();
        $this->assertGreaterThan(0, count($queries));
        
        $allQueries = implode(' ', $queries);
        
        // Verify sim flag was set
        $this->assertStringContainsString('used_extension_this_chunk = 1', $allQueries);

        // Verify season flag was set (for accepted extension)
        $this->assertStringContainsString('used_extension_this_season = 1', $allQueries);
        
        // Verify player contract was updated
        $this->assertQueryExecuted('UPDATE ibl_plr');
    }

    /**
     * @group integration
     * @group rejection-scenarios
     */
    public function testCompleteRejectedExtensionWorkflow(): void
    {
        // Arrange - Setup player who will reject
        $this->setupRejectedExtensionScenario();
        
        $extensionData = [
            'teamName' => 'Seattle SuperSonics',
            'playerID' => 1,
            'offer' => [
                'year1' => 800,
                'year2' => 850,
                'year3' => 900,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertTrue($result['success']); // Extension attempt was legal
        $this->assertFalse($result['accepted']); // But offer was rejected
        $this->assertStringContainsString('refuse', $result['message']);
        
        // Verify sim flag was set but NOT season flag
        $queries = $this->getExecutedQueries();
        $allQueries = implode(' ', $queries);
        $this->assertStringContainsString('used_extension_this_chunk = 1', $allQueries);
        $this->assertStringNotContainsString('used_extension_this_season = 1', $allQueries);
    }

    /**
     * @group integration
     * @group validation-failures
     */
    public function testRejectsExtensionWithZeroAmountInYear1(): void
    {
        // Arrange
        $this->setupBasicExtensionScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 0, // Invalid!
                'year2' => 1000,
                'year3' => 1100,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Year1', $result['error']);
        $this->assertStringContainsString('zero', $result['error']);
        
        // Verify NO database changes were made
        $this->assertQueryNotExecuted('used_extension_this_chunk');
    }

    /**
     * @group integration
     * @group validation-failures
     */
    public function testRejectsExtensionWhenAlreadyUsedThisSeason(): void
    {
        // Arrange
        $this->setupAlreadyExtendedScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1100,
                'year3' => 1200,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertFalse($result['success']);
        $this->assertStringContainsString('already used your extension for this season', $result['error']);
        
        // Verify only eligibility check query was made, no extension processing
        $queries = $this->getExecutedQueries();
        $this->assertGreaterThanOrEqual(1, count($queries));
        // But should NOT have updated contract
        $this->assertQueryNotExecuted('UPDATE ibl_plr');
    }

    /**
     * @group integration
     * @group validation-failures
     */
    public function testRejectsExtensionWithExcessiveRaise(): void
    {
        // Arrange
        $this->setupBasicExtensionScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1200, // 20% raise, but max is 10% without Bird rights
                'year3' => 1400,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertFalse($result['success']);
        $this->assertStringContainsString('larger raise than is permitted', $result['error']);
    }

    /**
     * @group integration
     * @group validation-failures
     */
    public function testRejectsExtensionOverMaximumSalary(): void
    {
        // Arrange
        $this->setupBasicExtensionScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1500, // Over max of 1063 for 0-6 years exp
                'year2' => 1600,
                'year3' => 1700,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertFalse($result['success']);
        $this->assertStringContainsString('over the maximum allowed', $result['error']);
    }

    /**
     * @group integration
     * @group bird-rights
     */
    public function testAllowsHigherRaisesWithBirdRights(): void
    {
        // Arrange - Player with Bird rights
        $this->setupBirdRightsExtensionScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1125, // 12.5% raise allowed with Bird rights
                'year3' => 1250, // Another ~11% raise
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertTrue($result['success']);
        $this->assertTrue($result['accepted']);
    }

    /**
     * @group integration
     * @group player-preferences
     */
    public function testPlayerWithHighLoyaltyAcceptsLowerOffer(): void
    {
        // Arrange - Player with high loyalty to current team
        $this->setupHighLoyaltyPlayerScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 900,
                'year2' => 950,
                'year3' => 1000,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertTrue($result['success']);
        $this->assertTrue($result['accepted']);
        $this->assertArrayHasKey('modifier', $result);
        $this->assertGreaterThan(1.0, $result['modifier']); // Loyalty increases modifier
    }

    /**
     * @group integration
     * @group player-preferences
     */
    public function testPlayerRejectsOfferDueToLackOfPlayingTime(): void
    {
        // Arrange - Player values playing time, team has lots of money at position
        $this->setupPlayingTimeScenario();
        
        $extensionData = [
            'teamName' => 'Stacked Team',
            'playerID' => 1,
            'offer' => [
                'year1' => 950,  // Under max of 1063 for 4 years exp
                'year2' => 1000, // Small raises
                'year3' => 1050,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertTrue($result['success']);
        $this->assertFalse($result['accepted']);
    }

    /**
     * @group integration
     * @group edge-cases
     */
    public function testHandles3YearMinimumExtension(): void
    {
        // Arrange
        $this->setupSuccessfulExtensionScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1100,
                'year3' => 1200,
                'year4' => 0, // 3-year extension
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertTrue($result['success']);
        $this->assertSame(3, $result['extensionYears']);
    }

    /**
     * @group integration
     * @group edge-cases
     */
    public function testHandles5YearMaximumExtension(): void
    {
        // Arrange
        $this->setupSuccessfulExtensionScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1100,
                'year3' => 1200,
                'year4' => 1300,
                'year5' => 1400 // 5-year extension
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertTrue($result['success']);
        $this->assertSame(5, $result['extensionYears']);
    }

    /**
     * @group integration
     * @group notifications
     */
    public function testSendsDiscordNotificationOnAcceptedExtension(): void
    {
        // Arrange
        $this->setupSuccessfulExtensionScenario();
        
        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1100,
                'year3' => 1200,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert
        $this->assertTrue($result['success']);
        $this->assertTrue($result['discordNotificationSent']);
        $this->assertStringContainsString('#extensions', $result['discordChannel']);
    }

    /**
     * @group integration
     * @group bird-rights
     */
    public function testBirdRightsThresholdExactlyThreeYears(): void
    {
        // Arrange - Bird years = 3 is the exact threshold for Bird Rights (12.5% raises allowed)
        $this->setupBirdRightsThresholdScenario();

        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1125, // 12.5% raise exactly, allowed at bird=3
                'year3' => 1250, // Max raise is 125/yr (12.5% of year1), so 1125+125=1250
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert - 12.5% raise should be allowed at exactly the Bird Rights threshold
        $this->assertTrue($result['success']);
    }

    /**
     * @group integration
     * @group bird-rights
     */
    public function testBirdRightsBelowThreshold(): void
    {
        // Arrange - Bird years = 2 means no Bird Rights (max 10% raise)
        $this->setupBasicExtensionScenario();

        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1125, // 12.5% raise exceeds 10% limit without Bird Rights
                'year3' => 1125, // Valid (no raise)
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert - 12.5% raise should be rejected without Bird Rights (bird=2)
        $this->assertFalse($result['success']);
        $this->assertStringContainsString('raise', $result['error']);
    }

    /**
     * @group integration
     * @group player-preferences
     */
    public function testExtensionRejectedByLowLoyaltyPlayer(): void
    {
        // Arrange - Player with low loyalty on a losing team
        $this->setupLowLoyaltyPlayerScenario();

        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 900,
                'year2' => 950,
                'year3' => 1000,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert - Legal offer but rejected due to low loyalty and losing team
        $this->assertTrue($result['success']);
        $this->assertFalse($result['accepted']);
    }

    /**
     * @group integration
     * @group player-preferences
     */
    public function testExtensionAcceptedByHighLoyaltyPlayer(): void
    {
        // Arrange - Player with high loyalty (loyalty=5)
        $this->setupHighLoyaltyPlayerScenario();

        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 850,  // Below market for 6yr exp player
                'year2' => 900,
                'year3' => 950,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert - High loyalty player accepts below-market offer
        $this->assertTrue($result['success']);
        $this->assertTrue($result['accepted']);
        $this->assertArrayHasKey('modifier', $result);
        $this->assertGreaterThan(1.0, $result['modifier']); // Loyalty boosts modifier above 1.0
    }

    /**
     * @group integration
     * @group validation-failures
     */
    public function testUsedExtensionThisChunkBlocksSecondAttempt(): void
    {
        // Arrange - Already used extension this sim chunk
        $this->setupAlreadyUsedChunkScenario();

        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1000,
                'year2' => 1100,
                'year3' => 1200,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert - Blocked by per-chunk extension limit
        $this->assertFalse($result['success']);
        $this->assertStringContainsString('already used your extension for this sim', $result['error']);

        // Verify no contract updates were made
        $this->assertQueryNotExecuted('UPDATE ibl_plr');
    }

    /**
     * @group integration
     * @group validation-failures
     */
    public function testMaxContractEnforcementByExperience(): void
    {
        // Arrange - exp=5 means max salary is 1063 for 0-6 years experience
        $this->setupBasicExtensionScenario();

        $extensionData = [
            'teamName' => 'Miami Cyclones',
            'playerID' => 1,
            'offer' => [
                'year1' => 1064, // Just one over the max of 1063
                'year2' => 1100,
                'year3' => 1200,
                'year4' => 0,
                'year5' => 0
            ]
        ];

        // Act
        $result = $this->processExtension($extensionData);

        // Assert - Rejected because year1 exceeds max for experience level
        $this->assertFalse($result['success']);
        $this->assertStringContainsString('over the maximum allowed', $result['error']);
    }

    // ==== HELPER METHODS TO SET UP TEST SCENARIOS ====

    private function setupSuccessfulExtensionScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                // Team info fields
                'used_extension_this_season' => 0,
                'used_extension_this_chunk' => 0,
                'contract_wins' => 50,
                'contract_losses' => 32,
                'contract_avg_w' => 2500,
                'contract_avg_l' => 2000,

                // Player info fields (scenario-specific overrides)
                'name' => 'Test Player',
                'nickname' => 'Tester',
                'teamname' => 'Miami Cyclones',
                // Free agency preferences
                'winner' => 3,
                'tradition' => 3,
                'loyalty' => 3,
                'playing_time' => 3,
                'security' => 3,
                // Contract details
                'exp' => 5,
                'bird' => 2,
                'cy' => 1,
                'cyt' => 1,
                'salary_yr1' => 800,
                'salary_yr2' => 0,
                'salary_yr3' => 0,
                'salary_yr4' => 0,
                'salary_yr5' => 0,
                'salary_yr6' => 0,
                // News story fields
                'catid' => 1,
                'counter' => 10,
                'topicid' => 5
            ])
        ]);
    }

    private function setupRejectedExtensionScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                // Team info fields - losing team
                'used_extension_this_season' => 0,
                'used_extension_this_chunk' => 0,
                'contract_wins' => 25,
                'contract_losses' => 57,
                'contract_avg_w' => 1500,
                'contract_avg_l' => 3500,

                // Player info fields - high demands (scenario-specific overrides)
                'pid' => 2,
                'ordinal' => 2,
                'name' => 'Demanding Player',
                'nickname' => 'Diva',
                'age' => 28,
                'teamid' => 2,
                'teamname' => 'Seattle SuperSonics',
                'pos' => 'SG',
                // Ratings (higher than base)
                'r_fga' => 60,
                'r_fgp' => 60,
                'r_fta' => 60,
                'r_ftp' => 60,
                'r_3ga' => 60,
                'r_3gp' => 60,
                'r_orb' => 60,
                'r_drb' => 60,
                'r_ast' => 60,
                'r_stl' => 60,
                'r_tvr' => 60,
                'r_blk' => 60,
                'r_foul' => 60,
                'oo' => 60,
                'od' => 60,
                'r_drive_off' => 60,
                'dd' => 60,
                'po' => 60,
                'pd' => 60,
                'r_trans_off' => 60,
                'td' => 60,
                'clutch' => 60,
                'consistency' => 60,
                'talent' => 60,
                'skill' => 60,
                'intangibles' => 60,
                // Free agency preferences
                'winner' => 5,
                'tradition' => 5,
                'loyalty' => 1,
                'playing_time' => 5,
                'security' => 1,
                // Contract details
                'exp' => 8,
                'bird' => 3,
                'cy' => 1,
                'cyt' => 1,
                'salary_yr1' => 1200,
                'salary_yr2' => 0,
                'salary_yr3' => 0,
                'salary_yr4' => 0,
                'salary_yr5' => 0,
                'salary_yr6' => 0,
                'draftyear' => 2015,
                // News story fields
                'catid' => 1,
                'counter' => 10,
                'topicid' => 5
            ])
        ]);
    }

    private function setupBasicExtensionScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                'used_extension_this_season' => 0,
                'used_extension_this_chunk' => 0,
                'name' => 'Test Player',
                'pid' => 3,
                'ordinal' => 3,
                'exp' => 5,
                'bird' => 2,
                'cy' => 1,
                'cyt' => 1,
                'salary_yr1' => 800,
                'salary_yr2' => 0,
                'salary_yr3' => 0,
                'salary_yr4' => 0,
                'salary_yr5' => 0,
                'salary_yr6' => 0,
                'catid' => 1,
                'counter' => 10
            ])
        ]);
    }

    private function setupAlreadyExtendedScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                'used_extension_this_season' => 1,
                'used_extension_this_chunk' => 0,
                'name' => 'Test Player',
                'pid' => 4,
                'ordinal' => 4,
                'exp' => 5,
                'bird' => 2
            ])
        ]);
    }

    private function setupBirdRightsExtensionScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                // Team info fields
                'used_extension_this_season' => 0,
                'used_extension_this_chunk' => 0,
                'contract_wins' => 50,
                'contract_losses' => 32,
                'contract_avg_w' => 2500,
                'contract_avg_l' => 2000,

                // Player info fields (combined in same row for mock)
                'pid' => 5,
                'ordinal' => 5,
                'name' => 'Veteran Player',
                'nickname' => 'Vet',
                'age' => 30,
                'exp' => 8,
                'bird' => 4,
                'cy' => 1,
                'cyt' => 1,
                'winner' => 3,
                'tradition' => 3,
                'loyalty' => 3,
                'playing_time' => 3,
                'security' => 3,
                'salary_yr1' => 900,
                'salary_yr2' => 0,
                'salary_yr3' => 0,
                'salary_yr4' => 0,
                'salary_yr5' => 0,
                'salary_yr6' => 0,
                // News story fields
                'catid' => 1,
                'counter' => 10,
                'topicid' => 5
            ])
        ]);
    }

    private function setupHighLoyaltyPlayerScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                // Team info fields
                'used_extension_this_season' => 0,
                'used_extension_this_chunk' => 0,
                'contract_wins' => 45,
                'contract_losses' => 37,
                'contract_avg_w' => 2300,
                'contract_avg_l' => 2100,

                // Player info fields (combined in same row for mock)
                'pid' => 6,
                'ordinal' => 6,
                'name' => 'Loyal Player',
                'nickname' => 'Loyal',
                'age' => 27,
                'exp' => 6,
                'bird' => 3,
                'winner' => 3,
                'tradition' => 3,
                'loyalty' => 5,
                'playing_time' => 3,
                'security' => 3,
                'cy' => 1,
                'cyt' => 1,
                'salary_yr1' => 850,
                'salary_yr2' => 0,
                'salary_yr3' => 0,
                'salary_yr4' => 0,
                'salary_yr5' => 0,
                'salary_yr6' => 0,
                // News story fields
                'catid' => 1,
                'counter' => 10,
                'topicid' => 5
            ])
        ]);
    }

    private function setupPlayingTimeScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                // Team info fields
                'used_extension_this_season' => 0,
                'used_extension_this_chunk' => 0,
                'contract_wins' => 30,
                'contract_losses' => 52,
                'contract_avg_w' => 1800,
                'contract_avg_l' => 2800,
                // Player info fields (combined in same row for mock)
                'pid' => 7,
                'ordinal' => 7,
                'name' => 'Rotation Player',
                'nickname' => 'Roto',
                'age' => 24,
                'pos' => 'G',
                'exp' => 4,
                'bird' => 2,
                'winner' => 3,
                'tradition' => 3,
                'loyalty' => 2,
                'playing_time' => 5,
                'security' => 3,
                'cy' => 1,
                'cyt' => 1,
                'salary_yr1' => 800,
                'salary_yr2' => 0,
                'salary_yr3' => 0,
                'salary_yr4' => 0,
                'salary_yr5' => 0,
                'salary_yr6' => 0,
                // News story fields
                'catid' => 1,
                'counter' => 10,
                'topicid' => 5
            ])
        ]);

        $base = $this->getBasePlayerData();
        $this->mockDb->onQuery('p\.teamid[\s\S]*p\.pos[\s\S]*salary_yr1', [
            array_merge($base, ['pid' => 100, 'ordinal' => 100, 'name' => 'Big Contract G1', 'nickname' => 'BCG1', 'pos' => 'G', 'cy' => 1, 'cyt' => 3, 'salary_yr1' => 1000, 'salary_yr2' => 1100, 'salary_yr3' => 1200]),
            array_merge($base, ['pid' => 101, 'ordinal' => 101, 'name' => 'Big Contract G2', 'nickname' => 'BCG2', 'pos' => 'G', 'cy' => 1, 'cyt' => 4, 'salary_yr1' => 900, 'salary_yr2' => 1000, 'salary_yr3' => 1100, 'salary_yr4' => 1200]),
            array_merge($base, ['pid' => 102, 'ordinal' => 102, 'name' => 'Big Contract G3', 'nickname' => 'BCG3', 'pos' => 'G', 'cy' => 1, 'cyt' => 5, 'salary_yr1' => 1200, 'salary_yr2' => 1300, 'salary_yr3' => 1400, 'salary_yr4' => 1500, 'salary_yr5' => 1600]),
            array_merge($base, ['pid' => 103, 'ordinal' => 103, 'name' => 'Big Contract G4', 'nickname' => 'BCG4', 'pos' => 'G', 'cy' => 1, 'cyt' => 3, 'salary_yr1' => 800, 'salary_yr2' => 900, 'salary_yr3' => 1000]),
            array_merge($base, ['pid' => 104, 'ordinal' => 104, 'name' => 'Big Contract G5', 'nickname' => 'BCG5', 'pos' => 'G', 'cy' => 1, 'cyt' => 3, 'salary_yr1' => 700, 'salary_yr2' => 800, 'salary_yr3' => 900]),
        ]);
    }

    private function setupBirdRightsThresholdScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                // Team info fields
                'used_extension_this_season' => 0,
                'used_extension_this_chunk' => 0,
                'contract_wins' => 50,
                'contract_losses' => 32,
                'contract_avg_w' => 2500,
                'contract_avg_l' => 2000,

                // Player info fields
                'pid' => 8,
                'ordinal' => 8,
                'name' => 'Bird Threshold Player',
                'nickname' => 'Birdy',
                'age' => 28,
                'exp' => 6,
                'bird' => 3, // Exactly at Bird Rights threshold
                'cy' => 1,
                'cyt' => 1,
                'winner' => 3,
                'tradition' => 3,
                'loyalty' => 3,
                'playing_time' => 3,
                'security' => 3,
                'salary_yr1' => 900,
                'salary_yr2' => 0,
                'salary_yr3' => 0,
                'salary_yr4' => 0,
                'salary_yr5' => 0,
                'salary_yr6' => 0,
                // News story fields
                'catid' => 1,
                'counter' => 10,
                'topicid' => 5
            ])
        ]);
    }

    private function setupLowLoyaltyPlayerScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                // Team info fields - losing team
                'used_extension_this_season' => 0,
                'used_extension_this_chunk' => 0,
                'contract_wins' => 20,
                'contract_losses' => 62,
                'contract_avg_w' => 1200,
                'contract_avg_l' => 3800,

                // Player info fields
                'pid' => 9,
                'ordinal' => 9,
                'name' => 'Disloyal Player',
                'nickname' => 'Leaver',
                'age' => 26,
                'exp' => 5,
                'bird' => 2,
                'cy' => 1,
                'cyt' => 1,
                // Low loyalty, high winner preference - wants to leave losing team
                'loyalty' => 1,
                'winner' => 5,
                'tradition' => 5,
                'playing_time' => 3,
                'security' => 3,
                'salary_yr1' => 800,
                'salary_yr2' => 0,
                'salary_yr3' => 0,
                'salary_yr4' => 0,
                'salary_yr5' => 0,
                'salary_yr6' => 0,
                // News story fields
                'catid' => 1,
                'counter' => 10,
                'topicid' => 5
            ])
        ]);
    }

    private function setupAlreadyUsedChunkScenario(): void
    {
        $this->mockDb->setMockData([
            array_merge($this->getBasePlayerData(), [
                'used_extension_this_season' => 0,
                'used_extension_this_chunk' => 1, // Already used this chunk
                'name' => 'Test Player',
                'pid' => 10,
                'ordinal' => 10,
                'exp' => 5,
                'bird' => 2
            ])
        ]);
    }

    /**
     * Helper method that returns base Player data fields to avoid duplication
     * and ensure all required fields are present in mock data
     */
    /**
     * @return array<string, mixed>
     */
    private function getBasePlayerData(): array
    {
        return [
            // Basic info
            'pid' => 1,
            'ordinal' => 1,
            'nickname' => 'Test',
            'age' => 25,
            'teamid' => 1,
            'teamname' => 'Test Team',
            'pos' => 'SF',
            // Ratings
            'r_fga' => 50,
            'r_fgp' => 50,
            'r_fta' => 50,
            'r_ftp' => 50,
            'r_3ga' => 50,
            'r_3gp' => 50,
            'r_orb' => 50,
            'r_drb' => 50,
            'r_ast' => 50,
            'r_stl' => 50,
            'r_tvr' => 50,
            'r_blk' => 50,
            'r_foul' => 50,
            'oo' => 50,
            'od' => 50,
            'r_drive_off' => 50,
            'dd' => 50,
            'po' => 50,
            'pd' => 50,
            'r_trans_off' => 50,
            'td' => 50,
            'clutch' => 50,
            'consistency' => 50,
            'talent' => 50,
            'skill' => 50,
            'intangibles' => 50,
            // Draft info
            'draftyear' => 2018,
            'draftround' => 1,
            'draftpickno' => 15,
            'draftedby' => 'Test Team',
            'draftedbycurrentname' => 'Test Team',
            'college' => 'Test University',
            // Physical attributes
            'htft' => 6,
            'htin' => 8,
            'wt' => 210,
            // Status
            'injured' => 0,
            'retired' => 0,
            'droptime' => 0,
            // Team info fields
            'team_city' => 'Test',
            'team_name' => 'Team',
            'color1' => 'Blue',
            'color2' => 'White',
            'arena' => 'Test Arena',
            'capacity' => 20000,
            'owner_name' => 'Test Owner',
            'owner_email' => 'owner@test.com',
            'discord_id' => '123456',
            'has_mle' => 0,
            'has_lle' => 0,
            'league_record' => '0-0',
            'SERVER_NAME' => 'test.ibl.com',
            // Free agency preferences (required by Player.php line 162-163)
            'loyalty' => 3,
            'playing_time' => 3,
            'winner' => 3,
            'tradition' => 3,
            'security' => 3,
            // Contract details
            'exp' => 5,
            'bird' => 2,
            'cy' => 1,
            'cyt' => 1,
            'salary_yr1' => 800,
            'salary_yr2' => 0,
            'salary_yr3' => 0,
            'salary_yr4' => 0,
            'salary_yr5' => 0,
            'salary_yr6' => 0,
        ];
    }
}
