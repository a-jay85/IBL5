<?php

declare(strict_types=1);

namespace Tests\Waivers;

use PHPUnit\Framework\TestCase;
use Validation\ValidationResult;
use Waivers\Contracts\WaiversRepositoryInterface;
use Waivers\Contracts\WaiversValidatorInterface;
use Waivers\WaiverSignOutcome;
use Waivers\WaiversProcessor;

class WaiversProcessorWriteTest extends TestCase
{
    /** @var WaiversRepositoryInterface&\PHPUnit\Framework\MockObject\Stub */
    private WaiversRepositoryInterface $repoStub;
    /** @var \Repositories\Contracts\TeamIdentityRepositoryInterface&\PHPUnit\Framework\MockObject\Stub */
    private \Repositories\Contracts\TeamIdentityRepositoryInterface $teamIdentityRepoStub;
    /** @var \Repositories\Contracts\PlayerLookupRepositoryInterface&\PHPUnit\Framework\MockObject\Stub */
    private \Repositories\Contracts\PlayerLookupRepositoryInterface $playerLookupRepoStub;
    /** @var WaiversValidatorInterface&\PHPUnit\Framework\MockObject\Stub */
    private WaiversValidatorInterface $validatorStub;
    private \Topics\News\NewsRepository $newsServiceStub;
    private WaiversProcessor $processor;

    protected function setUp(): void
    {
        $this->repoStub = self::createStub(WaiversRepositoryInterface::class);
        $this->teamIdentityRepoStub = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $this->playerLookupRepoStub = self::createStub(\Repositories\Contracts\PlayerLookupRepositoryInterface::class);
        $this->validatorStub = self::createStub(WaiversValidatorInterface::class);
        $this->newsServiceStub = self::createStub(\Topics\News\NewsRepository::class);
        $dbStub = self::createStub(\mysqli::class);

        $this->processor = new WaiversProcessor(
            $this->repoStub,
            $this->teamIdentityRepoStub,
            $this->playerLookupRepoStub,
            $this->validatorStub,
            $this->newsServiceStub,
            $dbStub,
            self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class)
        );
    }

    // ============================================
    // processDrop tests
    // ============================================

    public function testProcessDropReturnsSuccessWhenRepoSucceeds(): void
    {
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(['team_name' => 'Test Team', 'teamid' => 1]);
        $this->repoStub->method('isPlayerDroppableByTeam')->willReturn(true);
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::success());
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn(['name' => 'Test Player', 'pid' => 1]);
        $this->repoStub->method('dropPlayerToWaivers')->willReturn(true);

        $result = $this->processor->processDrop(1, 'Test Team', 3, 5000);

        self::assertTrue($result['success']);
        self::assertSame('player_dropped', $result['result'] ?? '');
    }

    public function testProcessDropReturnsErrorWhenValidationFails(): void
    {
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::failure('Over hard cap'));

        $result = $this->processor->processDrop(1, 'Test Team', 3, 8000);

        self::assertFalse($result['success']);
        self::assertStringContainsString('Over hard cap', $result['error'] ?? '');
    }

    public function testProcessDropReturnsErrorForNullPlayerID(): void
    {
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::success());

        $result = $this->processor->processDrop(null, 'Test Team', 3, 5000);

        self::assertFalse($result['success']);
        self::assertStringContainsString('valid player', $result['error'] ?? '');
    }

    public function testProcessDropReturnsErrorForZeroPlayerID(): void
    {
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::success());

        $result = $this->processor->processDrop(0, 'Test Team', 3, 5000);

        self::assertFalse($result['success']);
        self::assertStringContainsString('valid player', $result['error'] ?? '');
    }

    public function testProcessDropReturnsErrorWhenPlayerNotFound(): void
    {
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::success());
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn(null);

        $result = $this->processor->processDrop(999, 'Test Team', 3, 5000);

        self::assertFalse($result['success']);
        self::assertSame('Player not found.', $result['error'] ?? '');
    }

    public function testProcessDropReturnsErrorWhenRepoFails(): void
    {
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(['team_name' => 'Test Team', 'teamid' => 1]);
        $this->repoStub->method('isPlayerDroppableByTeam')->willReturn(true);
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::success());
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn(['name' => 'Test Player', 'pid' => 1]);
        $this->repoStub->method('dropPlayerToWaivers')->willReturn(false);

        $result = $this->processor->processDrop(1, 'Test Team', 3, 5000);

        self::assertFalse($result['success']);
        self::assertStringContainsString('Failed to drop', $result['error'] ?? '');
    }

    // ============================================
    // processAdd tests
    // ============================================

    public function testProcessAddReturnsErrorForNullPlayerID(): void
    {
        $result = $this->processor->processAdd(null, 'Test Team', 5, 5, 3000);

        self::assertFalse($result['success']);
        self::assertStringContainsString('valid player', $result['error'] ?? '');
    }

    public function testProcessAddReturnsErrorWhenPlayerNotFound(): void
    {
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn(null);

        $result = $this->processor->processAdd(999, 'Test Team', 5, 5, 3000);

        self::assertFalse($result['success']);
        self::assertSame('Player not found.', $result['error'] ?? '');
    }

    /**
     * Pins the salary hand-off: the validator receives the determineContractData() salary,
     * which is the veteran minimum for a no-contract player in-season.
     */
    public function testProcessAddPassesContractSalaryToValidator(): void
    {
        $this->repoStub->method('isPlayerSignable')->willReturn(true);
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'exp' => 3,
            'cy' => 0, 'cyt' => 0,
            'salary_yr1' => 0, 'salary_yr2' => 0, 'salary_yr3' => 0,
            'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0,
        ]);
        $validatorMock = $this->createMock(WaiversValidatorInterface::class);
        $validatorMock->expects($this->once())->method('validateAdd')
            ->with(1, 4, 5, 3000, \League\ContractRules::getVeteranMinimumSalary(3), \League\ContractRules::getVeteranMinimumSalary(3))
            ->willReturn(ValidationResult::failure('stop'));
        $processor = new WaiversProcessor(
            $this->repoStub,
            $this->teamIdentityRepoStub,
            $this->playerLookupRepoStub,
            $validatorMock,
            $this->newsServiceStub,
            self::createStub(\mysqli::class),
            self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class),
            null,
            new \Tests\WideUnit\Mocks\Season(self::createStub(\mysqli::class))
        );

        $result = $processor->processAdd(1, 'Test Team', 4, 5, 3000);

        self::assertFalse($result['success']);
    }

    /**
     * Offseason (Draft / Free Agency) contracts use one extra year of experience, so the
     * validator's veteran minimum comes from exp + 1.
     */
    public function testProcessAddPassesOffseasonVeteranMinimumToValidator(): void
    {
        $this->repoStub->method('isPlayerSignable')->willReturn(true);
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'exp' => 3,
            'cy' => 0, 'cyt' => 0,
            'salary_yr1' => 0, 'salary_yr2' => 0, 'salary_yr3' => 0,
            'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0,
        ]);
        $validatorMock = $this->createMock(WaiversValidatorInterface::class);
        $validatorMock->expects($this->once())->method('validateAdd')
            ->with(1, 5, 5, 3000, \League\ContractRules::getVeteranMinimumSalary(4), \League\ContractRules::getVeteranMinimumSalary(4))
            ->willReturn(ValidationResult::failure('stop'));
        $season = new \Tests\WideUnit\Mocks\Season(self::createStub(\mysqli::class));
        $season->phase = 'Free Agency';
        $processor = new WaiversProcessor(
            $this->repoStub,
            $this->teamIdentityRepoStub,
            $this->playerLookupRepoStub,
            $validatorMock,
            $this->newsServiceStub,
            self::createStub(\mysqli::class),
            self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class),
            null,
            $season
        );

        $result = $processor->processAdd(1, 'Test Team', 5, 5, 3000);

        self::assertFalse($result['success']);
    }

    /**
     * Offseason with an existing contract: the validator receives the next-year salary
     * and the veteran minimum for exp + 1.
     */
    public function testProcessAddOffseasonContractedPlayerPassesNextYearSalaryAndExpPlusOneVetMin(): void
    {
        $this->repoStub->method('isPlayerSignable')->willReturn(true);
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'exp' => 3,
            'cy' => 1, 'cyt' => 3,
            'salary_yr1' => 500, 'salary_yr2' => 600, 'salary_yr3' => 700,
            'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0,
        ]);
        $validatorMock = $this->createMock(WaiversValidatorInterface::class);
        $validatorMock->expects($this->once())->method('validateAdd')
            ->with(1, 5, 5, 3000, 600, \League\ContractRules::getVeteranMinimumSalary(4))
            ->willReturn(ValidationResult::failure('stop'));
        $season = new \Tests\WideUnit\Mocks\Season(self::createStub(\mysqli::class));
        $season->phase = 'Free Agency';
        $processor = new WaiversProcessor(
            $this->repoStub,
            $this->teamIdentityRepoStub,
            $this->playerLookupRepoStub,
            $validatorMock,
            $this->newsServiceStub,
            self::createStub(\mysqli::class),
            self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class),
            null,
            $season
        );

        $result = $processor->processAdd(1, 'Test Team', 5, 5, 3000);

        self::assertFalse($result['success']);
    }

    /**
     * A player with an existing contract hands that salary to the validator, and the
     * veteran minimum still comes from the player's own experience.
     */
    public function testProcessAddPassesExistingContractSalaryAndOwnVeteranMinimum(): void
    {
        $this->repoStub->method('isPlayerSignable')->willReturn(true);
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'exp' => 2,
            'cy' => 1, 'cyt' => 2,
            'salary_yr1' => 500, 'salary_yr2' => 500, 'salary_yr3' => 0,
            'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0,
        ]);
        $validatorMock = $this->createMock(WaiversValidatorInterface::class);
        $validatorMock->expects($this->once())->method('validateAdd')
            ->with(1, 5, 5, 3000, 500, \League\ContractRules::getVeteranMinimumSalary(2))
            ->willReturn(ValidationResult::failure('stop'));
        $season = new \Tests\WideUnit\Mocks\Season(self::createStub(\mysqli::class));
        $season->phase = 'Regular Season';
        $processor = new WaiversProcessor(
            $this->repoStub,
            $this->teamIdentityRepoStub,
            $this->playerLookupRepoStub,
            $validatorMock,
            $this->newsServiceStub,
            self::createStub(\mysqli::class),
            self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class),
            null,
            $season
        );

        $result = $processor->processAdd(1, 'Test Team', 5, 5, 3000);

        self::assertFalse($result['success']);
    }

    public function testProcessAddReturnsErrorWhenValidationFails(): void
    {
        $this->repoStub->method('isPlayerSignable')->willReturn(true);
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'salary_yr1' => 0, 'exp' => 5,
        ]);
        $this->validatorStub->method('validateAdd')->willReturn(ValidationResult::failure('Full roster'));

        $result = $this->processor->processAdd(1, 'Test Team', 0, 0, 3000);

        self::assertFalse($result['success']);
        self::assertStringContainsString('Full roster', $result['error'] ?? '');
    }

    public function testProcessAddReturnsErrorWhenTeamNotFound(): void
    {
        $this->repoStub->method('isPlayerSignable')->willReturn(true);
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'salary_yr1' => 0, 'exp' => 5,
        ]);
        $this->validatorStub->method('validateAdd')->willReturn(ValidationResult::success());
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(null);

        $result = $this->processor->processAdd(1, 'Fake Team', 5, 5, 3000);

        self::assertFalse($result['success']);
        self::assertSame('Team not found.', $result['error'] ?? '');
    }

    public function testProcessAddShowsBugMessageWhenSignHitsDatabaseError(): void
    {
        $this->repoStub->method('isPlayerSignable')->willReturn(true);
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'salary_yr1' => 0, 'exp' => 5,
        ]);
        $this->validatorStub->method('validateAdd')->willReturn(ValidationResult::success());
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(['team_name' => 'Test Team', 'teamid' => 1]);
        $this->repoStub->method('signPlayerFromWaivers')->willReturn(WaiverSignOutcome::DatabaseError);

        $result = $this->processor->processAdd(1, 'Test Team', 5, 5, 3000);

        self::assertFalse($result['success']);
        self::assertStringContainsString('something went wrong', $result['error'] ?? '');
        self::assertStringContainsString('#site-bugs-and-to-do', $result['error'] ?? '');
    }

    public function testProcessAddShowsNotAvailableWhenSignMatchesNoRow(): void
    {
        $this->repoStub->method('isPlayerSignable')->willReturn(true);
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'salary_yr1' => 0, 'exp' => 5,
        ]);
        $this->validatorStub->method('validateAdd')->willReturn(ValidationResult::success());
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(['team_name' => 'Test Team', 'teamid' => 1]);
        $this->repoStub->method('signPlayerFromWaivers')->willReturn(WaiverSignOutcome::NotEligible);

        $result = $this->processor->processAdd(1, 'Test Team', 5, 5, 3000);

        self::assertFalse($result['success']);
        self::assertSame('That player is not available to sign.', $result['error'] ?? '');
        self::assertArrayNotHasKey('notification', $result);
    }

    public function testProcessAddReturnsSuccessWhenAllValid(): void
    {
        $this->repoStub->method('isPlayerSignable')->willReturn(true);
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'salary_yr1' => 0, 'exp' => 5,
        ]);
        $this->validatorStub->method('validateAdd')->willReturn(ValidationResult::success());
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(['team_name' => 'Test Team', 'teamid' => 1]);
        $this->repoStub->method('signPlayerFromWaivers')->willReturn(WaiverSignOutcome::Signed);

        $result = $this->processor->processAdd(1, 'Test Team', 5, 5, 3000);

        self::assertTrue($result['success']);
        self::assertSame('player_added', $result['result'] ?? '');
    }

    // ============================================
    // eligibility checks
    // ============================================

    public function testProcessDropRefusesPlayerNotEligibleForActingTeam(): void
    {
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::success());
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn(['name' => 'Test Player', 'pid' => 1]);
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(['team_name' => 'Test Team', 'teamid' => 1]);
        $repo = $this->createMock(WaiversRepositoryInterface::class);
        $repo->method('isPlayerDroppableByTeam')->willReturn(false);
        $repo->expects($this->never())->method('dropPlayerToWaivers');

        $result = $this->buildProcessor($repo)->processDrop(1, 'Test Team', 3, 5000);

        self::assertFalse($result['success']);
        self::assertSame('You can only waive players shown on your waive list.', $result['error'] ?? '');
    }

    public function testProcessDropChecksEligibilityWithActingTeamId(): void
    {
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::success());
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn(['name' => 'Test Player', 'pid' => 1]);
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(['team_name' => 'Test Team', 'teamid' => 7]);
        $repo = $this->createMock(WaiversRepositoryInterface::class);
        $repo->expects($this->once())->method('isPlayerDroppableByTeam')
            ->with(1, 7, self::anything())
            ->willReturn(true);
        $repo->expects($this->once())->method('dropPlayerToWaivers')
            ->with(1, 7, self::anything(), self::anything())
            ->willReturn(true);

        $result = $this->buildProcessor($repo)->processDrop(1, 'Test Team', 3, 5000);

        self::assertTrue($result['success']);
    }

    public function testProcessDropChecksOwnershipWithInjectedSeason(): void
    {
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::success());
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn(['name' => 'Test Player', 'pid' => 1]);
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(['team_name' => 'Test Team', 'teamid' => 7]);
        $season = new \Tests\WideUnit\Mocks\Season(self::createStub(\mysqli::class));
        $repo = $this->createMock(WaiversRepositoryInterface::class);
        $repo->expects($this->once())->method('isPlayerDroppableByTeam')
            ->with(1, 7, self::identicalTo($season))
            ->willReturn(true);
        $repo->expects($this->once())->method('dropPlayerToWaivers')
            ->with(1, 7, self::identicalTo($season), self::anything())
            ->willReturn(true);
        $processor = new WaiversProcessor(
            $repo,
            $this->teamIdentityRepoStub,
            $this->playerLookupRepoStub,
            $this->validatorStub,
            $this->newsServiceStub,
            self::createStub(\mysqli::class),
            self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class),
            null,
            $season
        );

        $result = $processor->processDrop(1, 'Test Team', 3, 5000);

        self::assertTrue($result['success']);
    }

    public function testProcessDropReturnsTeamNotFoundWhenTeamMissing(): void
    {
        $this->validatorStub->method('validateDrop')->willReturn(ValidationResult::success());
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn(['name' => 'Test Player', 'pid' => 1]);
        $this->teamIdentityRepoStub->method('getTeamByName')->willReturn(null);
        $repo = $this->createMock(WaiversRepositoryInterface::class);
        $repo->expects($this->never())->method('isPlayerDroppableByTeam');

        $result = $this->buildProcessor($repo)->processDrop(1, 'Fake Team', 3, 5000);

        self::assertFalse($result['success']);
        self::assertSame('Team not found.', $result['error'] ?? '');
    }

    public function testProcessAddRefusesIneligiblePlayerBeforeValidation(): void
    {
        $this->playerLookupRepoStub->method('getPlayerByID')->willReturn([
            'name' => 'Test Player', 'pid' => 1, 'salary_yr1' => 0, 'exp' => 5,
        ]);
        $repo = $this->createMock(WaiversRepositoryInterface::class);
        $repo->method('isPlayerSignable')->willReturn(false);
        $repo->expects($this->never())->method('signPlayerFromWaivers');
        $validator = $this->createMock(WaiversValidatorInterface::class);
        $validator->expects($this->never())->method('validateAdd');

        $result = $this->buildProcessor($repo, $validator)->processAdd(1, 'Test Team', 5, 5, 3000);

        self::assertFalse($result['success']);
        self::assertSame('That player is not available to sign.', $result['error'] ?? '');
    }

    private function buildProcessor(
        WaiversRepositoryInterface $repository,
        ?WaiversValidatorInterface $validator = null
    ): WaiversProcessor {
        return new WaiversProcessor(
            $repository,
            $this->teamIdentityRepoStub,
            $this->playerLookupRepoStub,
            $validator ?? $this->validatorStub,
            $this->newsServiceStub,
            self::createStub(\mysqli::class),
            self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class)
        );
    }
}
