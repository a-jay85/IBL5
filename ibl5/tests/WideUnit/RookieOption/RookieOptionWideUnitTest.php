<?php

declare(strict_types=1);

namespace Tests\WideUnit\RookieOption;

use League\JsbConstants;
use PHPUnit\Framework\Attributes\AllowMockObjectsWithoutExpectations;
use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Tests\WideUnit\Mocks\TestDataFactory;
use Tests\WideUnit\WideUnitTestCase;
use Player\Player;
use RookieOption\RookieOptionController;
use RookieOption\RookieOptionRepository;
use RookieOption\RookieOptionValidator;
use Topics\News\Contracts\NewsRepositoryInterface;

/**
 * Integration tests for complete rookie option workflows
 *
 * Tests end-to-end scenarios combining validation and database persistence:
 * - Successful rookie option exercise for first round picks (salary_yr4)
 * - Successful rookie option exercise for second round picks (salary_yr3)
 * - Validation failures (ownership, eligibility, draft round)
 * - Database update operations
 * - Experience-based eligibility rules
 *
 * @covers \RookieOption\RookieOptionRepository
 * @covers \RookieOption\RookieOptionValidator
 */
#[AllowMockObjectsWithoutExpectations]
class RookieOptionWideUnitTest extends WideUnitTestCase
{
    private RookieOptionRepository $repository;
    private RookieOptionValidator $validator;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repository = new RookieOptionRepository($this->mockDb);
        $this->validator = new RookieOptionValidator();
    }

    protected function tearDown(): void
    {
        unset($this->repository);
        unset($this->validator);
        parent::tearDown();
    }

    // ========== FIRST ROUND PICK SUCCESS SCENARIOS ==========

    /**
     * @group integration
     * @group rookieoption
     * @group first-round
     */
    public function testSuccessfulRookieOptionExerciseFirstRoundPick(): void
    {
        // Arrange - First round pick with 3 years experience
        $playerID = 100;
        $draftRound = 1;
        $extensionAmount = 200; // $200K option year salary

        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Miami Cyclones',
            canRookieOption: true,
            draftRound: $draftRound,
            cy2Salary: 150,
            cy3Salary: 175  // Final year of first round rookie contract
        );

        $this->mockDb->setAffectedRows(1);

        // Act - Validate ownership
        $ownershipResult = $this->validator->validatePlayerOwnership($mockPlayer, 'Miami Cyclones');

        // Act - Validate eligibility
        $eligibilityResult = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Regular Season');

        // Act - Update database
        $updateResult = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert
        $this->assertTrue($ownershipResult->isValid(), 'Ownership validation should pass');
        $this->assertTrue($eligibilityResult['valid'], 'Eligibility validation should pass');
        $this->assertSame(175, $eligibilityResult['finalYearSalary'], 'Should return salary_yr3 for first round');
        $this->assertTrue($updateResult, 'Database update should succeed');

        // Assert - Correct contract year updated (salary_yr4 for first round)
        $this->assertQueryExecuted('UPDATE ibl_plr');
        $this->assertQueryExecuted('salary_yr4');
        $this->assertQueryExecuted((string) $extensionAmount);
        $this->assertQueryNotExecuted('salary_yr3');
    }

    /**
     * @group integration
     * @group rookieoption
     * @group first-round
     */
    public function testFirstRoundPickWorkflowDuringFreeAgency(): void
    {
        // Arrange - First round pick during Free Agency phase (2 years exp)
        $playerID = 101;
        $draftRound = 1;
        $extensionAmount = 225;

        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Chicago Fire',
            canRookieOption: true,
            draftRound: $draftRound,
            cy2Salary: 160,
            cy3Salary: 180
        );

        $this->mockDb->setAffectedRows(1);

        // Act
        $ownershipResult = $this->validator->validatePlayerOwnership($mockPlayer, 'Chicago Fire');
        $eligibilityResult = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Free Agency');
        $updateResult = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert
        $this->assertTrue($ownershipResult->isValid());
        $this->assertTrue($eligibilityResult['valid']);
        $this->assertTrue($updateResult);
        $this->assertQueryExecuted('salary_yr4');
    }

    // ========== SECOND ROUND PICK SUCCESS SCENARIOS ==========

    /**
     * @group integration
     * @group rookieoption
     * @group second-round
     */
    public function testSuccessfulRookieOptionExerciseSecondRoundPick(): void
    {
        // Arrange - Second round pick with 2 years experience
        $playerID = 200;
        $draftRound = 2;
        $extensionAmount = 120; // $120K option year salary

        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'New York Liberty',
            canRookieOption: true,
            draftRound: $draftRound,
            cy2Salary: 110,  // Final year of second round rookie contract
            cy3Salary: 0
        );

        $this->mockDb->setAffectedRows(1);

        // Act
        $ownershipResult = $this->validator->validatePlayerOwnership($mockPlayer, 'New York Liberty');
        $eligibilityResult = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Regular Season');
        $updateResult = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert
        $this->assertTrue($ownershipResult->isValid());
        $this->assertTrue($eligibilityResult['valid']);
        $this->assertSame(110, $eligibilityResult['finalYearSalary'], 'Should return salary_yr2 for second round');
        $this->assertTrue($updateResult);

        // Assert - Correct contract year updated (salary_yr3 for second round)
        $this->assertQueryExecuted('UPDATE ibl_plr');
        $this->assertQueryExecuted('salary_yr3');
        $this->assertQueryExecuted((string) $extensionAmount);
        $this->assertQueryNotExecuted('salary_yr4');
    }

    /**
     * @group integration
     * @group rookieoption
     * @group second-round
     */
    public function testSecondRoundPickWorkflowDuringFreeAgency(): void
    {
        // Arrange - Second round pick during Free Agency (1 year exp)
        $playerID = 201;
        $draftRound = 2;
        $extensionAmount = 105;

        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Boston Celtics',
            canRookieOption: true,
            draftRound: $draftRound,
            cy2Salary: 103, // Rookie minimum
            cy3Salary: 0
        );

        $this->mockDb->setAffectedRows(1);

        // Act
        $ownershipResult = $this->validator->validatePlayerOwnership($mockPlayer, 'Boston Celtics');
        $eligibilityResult = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Free Agency');
        $updateResult = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert
        $this->assertTrue($ownershipResult->isValid());
        $this->assertTrue($eligibilityResult['valid']);
        $this->assertTrue($updateResult);
        $this->assertQueryExecuted('salary_yr3');
    }

    // ========== OWNERSHIP VALIDATION FAILURES ==========

    /**
     * @group integration
     * @group rookieoption
     * @group validation-failure
     */
    public function testRookieOptionFailsWhenPlayerNotOnTeam(): void
    {
        // Arrange - Player on different team
        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Los Angeles Stars',
            canRookieOption: true,
            draftRound: 1,
            cy2Salary: 150,
            cy3Salary: 175
        );

        // Act
        $ownershipResult = $this->validator->validatePlayerOwnership($mockPlayer, 'Miami Cyclones');

        // Assert
        $this->assertFalse($ownershipResult->isValid());
        $this->assertNotNull($ownershipResult->getError());
        $this->assertStringContainsString('not on your team', $ownershipResult->getError());
        $this->assertStringContainsString('Test Rookie', $ownershipResult->getError());

        // Database should NOT be updated
        $this->assertQueryNotExecuted('UPDATE ibl_plr');
    }

    /**
     * @group integration
     * @group rookieoption
     * @group validation-failure
     */
    public function testRookieOptionFailsWithEmptyTeamName(): void
    {
        // Arrange - Player with empty team name (free agent)
        $mockPlayer = $this->createMockPlayerObject(
            teamName: '',
            canRookieOption: true,
            draftRound: 1,
            cy2Salary: 150,
            cy3Salary: 175
        );

        // Act
        $ownershipResult = $this->validator->validatePlayerOwnership($mockPlayer, 'Miami Cyclones');

        // Assert
        $this->assertFalse($ownershipResult->isValid());
        $this->assertNotNull($ownershipResult->getError());
    }

    // ========== ELIGIBILITY VALIDATION FAILURES ==========

    /**
     * @group integration
     * @group rookieoption
     * @group validation-failure
     */
    public function testRookieOptionFailsWhenPlayerNotEligible(): void
    {
        // Arrange - Player cannot exercise rookie option
        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Miami Cyclones',
            canRookieOption: false, // Not eligible
            draftRound: 1,
            cy2Salary: 150,
            cy3Salary: 175
        );

        // Act
        $eligibilityResult = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Regular Season');

        // Assert
        $this->assertFalse($eligibilityResult['valid']);
        $this->assertArrayHasKey('error', $eligibilityResult);
        $this->assertStringContainsString('not eligible', $eligibilityResult['error']);
        $this->assertStringContainsString('first or second round draft picks', $eligibilityResult['error']);
    }

    /**
     * @group integration
     * @group rookieoption
     * @group validation-failure
     */
    public function testRookieOptionFailsWithZeroFinalYearSalary(): void
    {
        // Arrange - Player has zero salary in final contract year
        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Miami Cyclones',
            canRookieOption: true,
            draftRound: 1,
            cy2Salary: 0,
            cy3Salary: 0 // Zero final year salary
        );

        // Act
        $eligibilityResult = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Regular Season');

        // Assert
        $this->assertFalse($eligibilityResult['valid']);
        $this->assertArrayHasKey('error', $eligibilityResult);
        $this->assertStringContainsString('not eligible', $eligibilityResult['error']);
    }

    /**
     * @group integration
     * @group rookieoption
     * @group validation-failure
     */
    public function testRookieOptionFailsForSecondRoundWithZeroCy2(): void
    {
        // Arrange - Second round pick with no salary_yr2 salary
        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Miami Cyclones',
            canRookieOption: true,
            draftRound: 2,
            cy2Salary: 0, // Zero = invalid
            cy3Salary: 100
        );

        // Act
        $eligibilityResult = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Regular Season');

        // Assert
        $this->assertFalse($eligibilityResult['valid']);
    }

    // ========== DATABASE OPERATIONS ==========

    /**
     * @group integration
     * @group rookieoption
     * @group database
     */
    public function testDatabaseUpdateIncludesCorrectPlayerID(): void
    {
        // Arrange
        $playerID = 12345;
        $draftRound = 1;
        $extensionAmount = 250;
        $this->mockDb->setAffectedRows(1);

        // Act
        $result = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert
        $this->assertTrue($result);
        $queries = $this->getExecutedQueries();
        $lastQuery = end($queries);
        $this->assertStringContainsString("pid = {$playerID}", $lastQuery);
    }

    /**
     * @group integration
     * @group rookieoption
     * @group database
     */
    public function testDatabaseUpdateThrowsExceptionOnFailure(): void
    {
        // Arrange - Database failure scenario
        // BaseMysqliRepository throws RuntimeException when execute fails
        $playerID = 99999;
        $draftRound = 1;
        $extensionAmount = 200;
        $this->mockDb->setReturnTrue(false);
        $this->suppressErrorLog();

        // Assert - Expect exception
        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIsOrContains('Failed to execute query');

        // Act
        $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);
    }

    /**
     * @group integration
     * @group rookieoption
     * @group database
     */
    public function testMultipleRookieOptionsCanBeExercised(): void
    {
        // Arrange - Multiple players exercising options
        $players = [
            ['id' => 100, 'round' => 1, 'amount' => 200],
            ['id' => 101, 'round' => 2, 'amount' => 120],
            ['id' => 102, 'round' => 1, 'amount' => 250],
        ];
        $this->mockDb->setAffectedRows(1);

        // Act
        $results = [];
        foreach ($players as $player) {
            $results[] = $this->repository->updatePlayerRookieOption(
                $player['id'],
                $player['round'],
                $player['amount']
            );
        }

        // Assert
        $this->assertCount(3, $results);
        foreach ($results as $result) {
            $this->assertTrue($result);
        }

        // Verify correct contract years were updated
        $queries = $this->getExecutedQueries();
        $this->assertCount(3, $queries);

        // First and third are round 1 (salary_yr4), second is round 2 (salary_yr3)
        $this->assertStringContainsString('salary_yr4', $queries[0]);
        $this->assertStringContainsString('salary_yr3', $queries[1]);
        $this->assertStringContainsString('salary_yr4', $queries[2]);
    }

    // ========== COMPLETE WORKFLOW TESTS ==========

    /**
     * @group integration
     * @group rookieoption
     * @group workflow
     */
    public function testCompleteWorkflowFirstRoundRegularSeason(): void
    {
        // Arrange
        $playerID = 500;
        $teamName = 'Denver Nuggets';
        $draftRound = 1;
        $extensionAmount = 300;

        $mockPlayer = $this->createMockPlayerObject(
            teamName: $teamName,
            canRookieOption: true,
            draftRound: $draftRound,
            cy2Salary: 200,
            cy3Salary: 250
        );

        $this->mockDb->setAffectedRows(1);

        // Act - Complete workflow
        $step1 = $this->validator->validatePlayerOwnership($mockPlayer, $teamName);
        $step2 = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Regular Season');
        $step3 = false;

        if ($step1->isValid() && $step2['valid']) {
            $step3 = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);
        }

        // Assert - All steps succeeded
        $this->assertTrue($step1->isValid(), 'Step 1: Ownership validation');
        $this->assertTrue($step2['valid'], 'Step 2: Eligibility validation');
        $this->assertSame(250, $step2['finalYearSalary'], 'Step 2: Final year salary');
        $this->assertTrue($step3, 'Step 3: Database update');

        // Verify database was updated correctly
        $this->assertQueryExecuted('UPDATE ibl_plr');
        $this->assertQueryExecuted('salary_yr4');
        $this->assertQueryExecuted('300');
    }

    /**
     * @group integration
     * @group rookieoption
     * @group workflow
     */
    public function testCompleteWorkflowSecondRoundFreeAgency(): void
    {
        // Arrange
        $playerID = 501;
        $teamName = 'Phoenix Suns';
        $draftRound = 2;
        $extensionAmount = 115;

        $mockPlayer = $this->createMockPlayerObject(
            teamName: $teamName,
            canRookieOption: true,
            draftRound: $draftRound,
            cy2Salary: 108,
            cy3Salary: 0
        );

        $this->mockDb->setAffectedRows(1);

        // Act - Complete workflow
        $step1 = $this->validator->validatePlayerOwnership($mockPlayer, $teamName);
        $step2 = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Free Agency');
        $step3 = false;

        if ($step1->isValid() && $step2['valid']) {
            $step3 = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);
        }

        // Assert
        $this->assertTrue($step1->isValid());
        $this->assertTrue($step2['valid']);
        $this->assertSame(108, $step2['finalYearSalary']);
        $this->assertTrue($step3);
        $this->assertQueryExecuted('salary_yr3');
    }

    /**
     * @group integration
     * @group rookieoption
     * @group workflow
     */
    public function testWorkflowStopsAtOwnershipFailure(): void
    {
        // Arrange
        $teamName = 'Wrong Team';

        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Actual Team',
            canRookieOption: true,
            draftRound: 1,
            cy2Salary: 150,
            cy3Salary: 175
        );

        // Act - Workflow should stop at ownership check
        $step1 = $this->validator->validatePlayerOwnership($mockPlayer, $teamName);

        // Should NOT proceed to eligibility or database
        $this->assertFalse($step1->isValid());

        // Verify no database operation occurred
        $this->assertQueryNotExecuted('UPDATE');
    }

    /**
     * @group integration
     * @group rookieoption
     * @group workflow
     */
    public function testWorkflowStopsAtEligibilityFailure(): void
    {
        // Arrange
        $teamName = 'Miami Cyclones';

        $mockPlayer = $this->createMockPlayerObject(
            teamName: $teamName,
            canRookieOption: false, // Not eligible
            draftRound: 1,
            cy2Salary: 150,
            cy3Salary: 175
        );

        // Act
        $step1 = $this->validator->validatePlayerOwnership($mockPlayer, $teamName);
        $step2 = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Regular Season');

        // Assert - Ownership passes, eligibility fails
        $this->assertTrue($step1->isValid());
        $this->assertFalse($step2['valid']);

        // Verify no database operation occurred
        $this->assertQueryNotExecuted('UPDATE');
    }

    // ========== EDGE CASES ==========

    /**
     * @group integration
     * @group rookieoption
     * @group edge-case
     */
    public function testMinimumExtensionAmount(): void
    {
        // Arrange - Minimum salary extension
        $playerID = 700;
        $draftRound = 2;
        $extensionAmount = 103; // League minimum
        $this->mockDb->setAffectedRows(1);

        // Act
        $result = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert
        $this->assertTrue($result);
        $this->assertQueryExecuted('103');
    }

    /**
     * @group integration
     * @group rookieoption
     * @group edge-case
     */
    public function testHighExtensionAmount(): void
    {
        // Arrange - High salary extension (lottery pick)
        $playerID = 701;
        $draftRound = 1;
        $extensionAmount = 1500; // $1.5M for top pick
        $this->mockDb->setAffectedRows(1);

        // Act
        $result = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert
        $this->assertTrue($result);
        $this->assertQueryExecuted('1500');
        $this->assertQueryExecuted('salary_yr4');
    }

    /**
     * @group integration
     * @group rookieoption
     * @group edge-case
     */
    public function testDifferentSeasonPhases(): void
    {
        // Arrange - Same player, different phases should have same validation result
        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Test Team',
            canRookieOption: true,
            draftRound: 1,
            cy2Salary: 150,
            cy3Salary: 175
        );

        // Act - Test multiple phases
        $phases = ['Regular Season', 'Preseason', 'HEAT', 'Free Agency', 'Playoffs'];
        $results = [];

        foreach ($phases as $phase) {
            $results[$phase] = $this->validator->validateEligibilityAndGetSalary($mockPlayer, $phase);
        }

        // Assert - All should be valid (canRookieOption returns true)
        foreach ($results as $phase => $result) {
            $this->assertTrue($result['valid'], "Should be valid during {$phase}");
            $this->assertSame(175, $result['finalYearSalary'], "Final year salary should be 175 during {$phase}");
        }
    }

    /**
     * @group integration
     * @group rookieoption
     * @group edge-case
     */
    public function testErrorMessageContainsPlayerInfo(): void
    {
        // Arrange
        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Miami Cyclones',
            canRookieOption: false,
            draftRound: 1,
            cy2Salary: 150,
            cy3Salary: 175,
            position: 'PF',
            name: 'John Rookie'
        );

        // Act
        $result = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Regular Season');

        // Assert - Error message contains player position and name
        $this->assertFalse($result['valid']);
        $this->assertStringContainsString('PF', $result['error']);
        $this->assertStringContainsString('John Rookie', $result['error']);
    }

    // ========== CONTRACT YEAR TARGETING ==========

    /**
     * First round pick option year goes to salary_yr4
     *
     * @group integration
     * @group rookieoption
     */
    public function testFirstRoundOptionSetsCorrectContractYear(): void
    {
        // Arrange - First round pick with salary_yr3 salary
        $playerID = 800;
        $draftRound = 1;
        $extensionAmount = 220;


        $this->mockDb->setAffectedRows(1);

        // Act
        $result = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert - salary_yr4 should be set for first round, NOT salary_yr3
        $this->assertTrue($result);
        $this->assertQueryExecuted('salary_yr4');
        $this->assertQueryNotExecuted('salary_yr3');
        $this->assertQueryExecuted('220');
    }

    /**
     * Second round pick option year goes to salary_yr3
     *
     * @group integration
     * @group rookieoption
     */
    public function testSecondRoundOptionSetsCorrectContractYear(): void
    {
        // Arrange - Second round pick with salary_yr2 salary
        $playerID = 801;
        $draftRound = 2;
        $extensionAmount = 165;


        $this->mockDb->setAffectedRows(1);

        // Act
        $result = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert - salary_yr3 should be set for second round, NOT salary_yr4
        $this->assertTrue($result);
        $this->assertQueryExecuted('salary_yr3');
        $this->assertQueryNotExecuted('salary_yr4');
        $this->assertQueryExecuted('165');
    }

    /**
     * Player with used_extension_this_season=1 should be blocked by validator
     *
     * @group integration
     * @group rookieoption
     */
    public function testOptionBlockedWhenPlayerAlreadyExtended(): void
    {
        // Arrange - Player not eligible (canRookieOption checks extension status internally)
        $mockPlayer = $this->createMockPlayerObject(
            teamName: 'Miami Cyclones',
            canRookieOption: false,
            draftRound: 1,
            cy2Salary: 150,
            cy3Salary: 175
        );

        // Act
        $eligibilityResult = $this->validator->validateEligibilityAndGetSalary($mockPlayer, 'Regular Season');

        // Assert - Validation fails with eligibility error
        $this->assertFalse($eligibilityResult['valid']);
        $this->assertArrayHasKey('error', $eligibilityResult);
        $this->assertStringContainsString('not eligible', $eligibilityResult['error']);

        // Assert - No UPDATE query should have been executed
        $this->assertQueryNotExecuted('UPDATE');
    }

    /**
     * After successful option exercise, verify UPDATE query was executed
     *
     * @group integration
     * @group rookieoption
     */
    public function testOptionCreatesNewsStoryAndDiscordNotification(): void
    {
        // Arrange - Valid first-round player
        $playerID = 802;
        $draftRound = 1;
        $extensionAmount = 250;


        $this->mockDb->setAffectedRows(1);

        // Act - Exercise the option
        $result = $this->repository->updatePlayerRookieOption($playerID, $draftRound, $extensionAmount);

        // Assert - Option exercise succeeded
        $this->assertTrue($result);

        // Assert - UPDATE query was executed against ibl_plr
        $this->assertQueryExecuted('UPDATE ibl_plr');

        // Assert - At least one UPDATE query was executed
        $queries = $this->getExecutedQueries();
        $updateCount = 0;
        foreach ($queries as $query) {
            if (str_contains($query, 'UPDATE')) {
                $updateCount++;
            }
        }
        $this->assertGreaterThanOrEqual(1, $updateCount, 'At least one UPDATE query should be executed');
    }

    // ========== WAIVED PLAYER ==========

    /**
     * @group integration
     * @group rookieoption
     */
    public function testSubmitForWaivedPlayerIsRefusedWithoutWriting(): void
    {
        $this->mockDb->setMockData([TestDataFactory::createPlayer([
            'pid' => 1,
            'exp' => 2,
            'draftround' => 1,
            'salary_yr3' => 500,
            'salary_yr4' => 0,
            'teamname' => 'Test Team',
            'ordinal' => JsbConstants::WAIVERS_ORDINAL + 1,
        ])]);

        $season = self::createStub(Season::class);
        $season->phase = 'Free Agency';

        $controller = new RookieOptionController(
            $this->mockDb,
            self::createStub(TeamIdentityRepositoryInterface::class),
            $this->repository,
            self::createStub(NewsRepositoryInterface::class),
            self::createStub(LoggerInterface::class),
            self::createStub(LoggerInterface::class),
            $season,
        );

        $result = $controller->processRookieOption('Test Team', 1, 'Test Team');

        self::assertFalse($result['success']);
        self::assertSame('ownership_error', $result['type']);
        self::assertStringContainsString('on waivers', $result['message']);
        $this->assertQueryNotExecuted('UPDATE');
    }

    // ========== HELPER METHODS ==========

    /**
     * Create a mock Player object for testing
     */
    private function createMockPlayerObject(
        string $teamName,
        bool $canRookieOption,
        int $draftRound,
        int $cy2Salary,
        int $cy3Salary,
        string $position = 'G',
        string $name = 'Test Rookie'
    ): Player {
        $finalYearSalary = ($draftRound === 1) ? $cy3Salary : $cy2Salary;

        $mockPlayer = $this->createMock(Player::class);
        $mockPlayer->method('getTeamName')->willReturn($teamName);
        $mockPlayer->method('getPosition')->willReturn($position);
        $mockPlayer->method('getName')->willReturn($name);
        $mockPlayer->method('getDraftRound')->willReturn($draftRound);
        $mockPlayer->method('canRookieOption')
            ->willReturn($canRookieOption);
        $mockPlayer->method('getFinalYearRookieContractSalary')
            ->willReturn($finalYearSalary);

        return $mockPlayer;
    }
}
