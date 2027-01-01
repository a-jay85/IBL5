<?php

declare(strict_types=1);

namespace Tests\Negotiation;

use PHPUnit\Framework\TestCase;
use Negotiation\NegotiationService;
use Negotiation\NegotiationRepository;
use Negotiation\NegotiationValidator;
use Player\Player;
use Negotiation\ExtensionContractDemandCalculator;
use Negotiation\Contracts\ExtensionContractDemandCalculatorInterface;
use Negotiation\Contracts\NegotiationRepositoryInterface;
use Negotiation\Contracts\NegotiationValidatorInterface;
use Validation\ValidationResult;
use Repositories\Contracts\SalaryCapRepositoryInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Tests\WideUnit\Mocks\MockDatabase;

/**
 * NegotiationServiceTest - Tests for the negotiation workflow service
 *
 * Tests:
 * - Service instantiation
 * - Player loading and error handling
 * - Validation flow behavior
 */
class NegotiationServiceTest extends TestCase
{
    private MockDatabase $mockDb;

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();
        $GLOBALS['mysqli_db'] = $this->mockDb;
    }

    protected function tearDown(): void
    {
        unset($GLOBALS['mysqli_db']);
    }

    // ============================================
    // CONSTRUCTOR TESTS
    // ============================================

    // ============================================
    // PROCESS NEGOTIATION ERROR HANDLING TESTS
    // ============================================

    public function testProcessNegotiationReturnsErrorForInvalidPlayer(): void
    {
        $service = $this->buildService();

        // Empty mock data means player won't be found
        $this->mockDb->setMockData([]);

        $result = $service->processNegotiation(999, 'Test Team', 'prefix');

        $this->assertStringContainsString('not found', $result);
    }

    public function testProcessNegotiationReturnsHtmlOutput(): void
    {
        $mockSeason = self::createStub(\Season\Season::class);
        $mockSeason->phase = 'Regular Season';
        $mockSeason->endingYear = 2026;
        $mockSeason->beginningYear = 2025;
        $service = $this->buildService(season: $mockSeason);

        // Setup complete player data
        $this->mockDb->setMockData([$this->getCompletePlayerData()]);

        // Route the trading card's team-color lookup so it does not fall through
        // to the player-row pool (which lacks color1/color2 → undefined-key warnings).
        $this->mockDb->onQuery('color1, color2 FROM ibl_team_info', [['color1' => 'D4AF37', 'color2' => '1e3a5f']]);

        $result = $service->processNegotiation(1, 'Test Team', 'prefix');

        $this->assertIsString($result);
        // Result should contain HTML markup
        $this->assertMatchesRegularExpression('/<.*>/', $result);
        // The happy path builds the trading card end-to-end through the service.
        $this->assertStringContainsString('card-flip-container', $result);
    }

    public function testProcessNegotiationPassesPlayerIdToSalaryCommitment(): void
    {
        $mockSeason = self::createStub(\Season\Season::class);
        $mockSeason->phase = 'Regular Season';
        $mockSeason->endingYear = 2026;
        $mockSeason->beginningYear = 2025;

        $salaryCap = self::createMock(SalaryCapRepositoryInterface::class);
        $salaryCap->expects($this->once())
            ->method('getPositionSalaryCommitmentNextYear')
            ->with(self::anything(), self::anything(), self::identicalTo(1))
            ->willReturn(0);

        $service = $this->buildService(season: $mockSeason, salaryCap: $salaryCap);

        $this->mockDb->setMockData([$this->getCompletePlayerData()]);
        $this->mockDb->onQuery('color1, color2 FROM ibl_team_info', [['color1' => 'D4AF37', 'color2' => '1e3a5f']]);

        $service->processNegotiation(1, 'Test Team', 'prefix');
    }

    public function testProcessNegotiationRendersEligibilityErrorFromSharedCheck(): void
    {
        $validator = self::createStub(NegotiationValidatorInterface::class);
        $validator->method('validateFreeAgencyNotActive')->willReturn(ValidationResult::success());
        $validator->method('validateNegotiationEligibility')
            ->willReturn(ValidationResult::failure('Shared eligibility refusal.'));

        $calculator = $this->createMock(ExtensionContractDemandCalculatorInterface::class);
        $calculator->expects(self::never())->method('calculateDemands');

        $this->mockDb->setMockData([$this->getCompletePlayerData()]);

        $service = $this->buildServiceWith(validator: $validator, calculator: $calculator);

        self::assertSame(
            '<div class="ibl-form-container"><h1 class="ibl-title">Contract Extension</h1>'
                . '<div role="alert" class="d-alert d-alert-error mb-4">Shared eligibility refusal.</div></div>',
            $service->processNegotiation(1, 'Test Team', 'prefix'),
        );
    }

    public function testResolveExtensionDemandsRefusesPlayerOnAnotherTeam(): void
    {
        $validator = self::createStub(NegotiationValidatorInterface::class);
        $validator->method('validateFreeAgencyNotActive')->willReturn(ValidationResult::success());
        $validator->method('validateNegotiationEligibility')
            ->willReturn(ValidationResult::failure('Not on your team.'));

        $calculator = $this->createMock(ExtensionContractDemandCalculatorInterface::class);
        $calculator->expects(self::never())->method('calculateDemands');

        $result = $this->buildServiceWith(validator: $validator, calculator: $calculator)
            ->resolveExtensionDemands(self::createStub(Player::class), 'Metros');

        self::assertFalse($result['valid']);
        self::assertSame('Not on your team.', $result['error'] ?? null);
    }

    public function testWaivedPlayerHasNoExtensionDemands(): void
    {
        $season = self::createStub(\Season\Season::class);
        $season->phase = 'Regular Season';

        $calculator = $this->createMock(ExtensionContractDemandCalculatorInterface::class);
        $calculator->expects(self::never())->method('calculateDemands');

        $player = self::createStub(Player::class);
        $player->method('getTeamName')->willReturn('Metros');
        $player->method('getPosition')->willReturn('PG');
        $player->method('getName')->willReturn('Waived Player');
        $player->method('isOnWaivers')->willReturn(true);

        $result = $this->buildServiceWith(
            validator: new NegotiationValidator($this->mockDb, $season),
            calculator: $calculator,
        )->resolveExtensionDemands($player, 'Metros');

        self::assertFalse($result['valid']);
        self::assertSame('Sorry, PG Waived Player is on waivers.', $result['error'] ?? null);
    }

    public function testResolveExtensionDemandsRefusesWhenFreeAgencyActive(): void
    {
        $validator = $this->createMock(NegotiationValidatorInterface::class);
        $validator->method('validateFreeAgencyNotActive')
            ->willReturn(ValidationResult::failure('Free agency is active.'));
        $validator->expects(self::never())->method('validateNegotiationEligibility');

        $result = $this->buildServiceWith(validator: $validator)
            ->resolveExtensionDemands(self::createStub(Player::class), 'Metros');

        self::assertFalse($result['valid']);
        self::assertSame('Free agency is active.', $result['error'] ?? null);
    }

    public function testResolveExtensionDemandsUsesSessionTeamFactors(): void
    {
        $validator = self::createStub(NegotiationValidatorInterface::class);
        $validator->method('validateFreeAgencyNotActive')->willReturn(ValidationResult::success());
        $validator->method('validateNegotiationEligibility')->willReturn(ValidationResult::success());

        $repository = $this->createMock(NegotiationRepositoryInterface::class);
        $repository->expects(self::once())
            ->method('getTeamPerformance')
            ->with('Metros')
            ->willReturn(['contract_wins' => 40, 'contract_losses' => 42, 'contract_avg_w' => 41, 'contract_avg_l' => 41]);
        $repository->method('getPositionSalaryCommitment')->willReturn(0);

        $demands = [
            'year1' => 100, 'year2' => 110, 'year3' => 120, 'year4' => 0, 'year5' => 0,
            'year6' => 0, 'years' => 3, 'total' => 330, 'modifier' => 1.0,
        ];
        $calculator = self::createStub(ExtensionContractDemandCalculatorInterface::class);
        $calculator->method('calculateDemands')->willReturn($demands);

        $result = $this->buildServiceWith(validator: $validator, calculator: $calculator, repository: $repository)
            ->resolveExtensionDemands(self::createStub(Player::class), 'Metros');

        self::assertTrue($result['valid']);
        self::assertSame($demands, $result['demands'] ?? null);
    }

    /**
     * @return array<string, array{?string, ?int, string, int}>
     */
    public static function positionSalaryCommitmentArgsProvider(): array
    {
        return [
            'player position and id' => ['PG', 7, 'PG', 7],
            'missing position and id' => [null, null, '', 0],
        ];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('positionSalaryCommitmentArgsProvider')]
    public function testResolveExtensionDemandsPassesPlayerPositionAndIdToSalaryCommitment(
        ?string $position,
        ?int $playerID,
        string $expectedPosition,
        int $expectedPlayerID,
    ): void {
        $validator = self::createStub(NegotiationValidatorInterface::class);
        $validator->method('validateFreeAgencyNotActive')->willReturn(ValidationResult::success());
        $validator->method('validateNegotiationEligibility')->willReturn(ValidationResult::success());

        $repository = $this->createMock(NegotiationRepositoryInterface::class);
        $repository->method('getTeamPerformance')
            ->willReturn(['contract_wins' => 40, 'contract_losses' => 42, 'contract_avg_w' => 41, 'contract_avg_l' => 41]);
        $repository->expects(self::once())
            ->method('getPositionSalaryCommitment')
            ->with('Metros', $expectedPosition, $expectedPlayerID)
            ->willReturn(0);

        $player = self::createStub(Player::class);
        $player->method('getPosition')->willReturn($position);
        $player->method('getPlayerID')->willReturn($playerID);

        $result = $this->buildServiceWith(validator: $validator, repository: $repository)
            ->resolveExtensionDemands($player, 'Metros');

        self::assertTrue($result['valid']);
    }

    // ============================================
    // INTERFACE COMPLIANCE TESTS
    // ============================================

    // ============================================
    // HELPER METHODS
    // ============================================

    private function buildService(?\Season\Season $season = null, ?SalaryCapRepositoryInterface $salaryCap = null): NegotiationService
    {
        $commonRepo = $salaryCap ?? self::createStub(SalaryCapRepositoryInterface::class);
        return new NegotiationService(
            $this->mockDb,
            new NegotiationRepository($this->mockDb, $commonRepo),
            new NegotiationValidator($this->mockDb, $season),
            new ExtensionContractDemandCalculator($this->mockDb, $commonRepo),
            self::createStub(TeamIdentityRepositoryInterface::class),
        );
    }

    private function buildServiceWith(
        ?NegotiationValidatorInterface $validator = null,
        ?ExtensionContractDemandCalculatorInterface $calculator = null,
        ?NegotiationRepositoryInterface $repository = null,
    ): NegotiationService {
        return new NegotiationService(
            $this->mockDb,
            $repository ?? self::createStub(NegotiationRepositoryInterface::class),
            $validator ?? self::createStub(NegotiationValidatorInterface::class),
            $calculator ?? self::createStub(ExtensionContractDemandCalculatorInterface::class),
            self::createStub(TeamIdentityRepositoryInterface::class),
        );
    }

    /**
     * Get complete player data with all required fields
     */
    /**
     * @param array<string, mixed> $overrides
     * @return array<string, mixed>
     */
    private function getCompletePlayerData(array $overrides = []): array
    {
        return array_merge([
            // Basic fields
            'pid' => 1,
            'name' => 'Test Player',
            'firstname' => 'Test',
            'lastname' => 'Player',
            'nickname' => '',
            'teamname' => 'Test Team',
            'teamid' => 1,
            'pos' => 'G',
            'position' => 'G',
            'age' => 25,
            'ordinal' => 1,
            // Physical attributes
            'height' => 75,
            'weight' => 200,
            'htft' => 6,
            'htin' => 3,
            'wt' => 200,
            // Contract fields
            'cy' => 0,
            'cyt' => 0,
            'salary_yr1' => 0,
            'salary_yr2' => 0,
            'salary_yr3' => 0,
            'salary_yr4' => 0,
            'salary_yr5' => 0,
            'salary_yr6' => 0,
            'exp' => 3,
            'bird' => 0,
            'bird_years' => 0,
            // Status fields
            'retired' => 0,
            'injured' => 0,
            'signed' => 0,
            'droptime' => 0,
            // Free agency preferences
            'loyalty' => 50,
            'playing_time' => 50,
            'winner' => 50,
            'tradition' => 50,
            'security' => 50,
            // Base rating fields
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
            // Position-based ratings
            'oo' => 50,
            'od' => 50,
            'r_drive_off' => 50,
            'dd' => 50,
            'po' => 50,
            'pd' => 50,
            'r_trans_off' => 50,
            'td' => 50,
            // Other ratings
            'clutch' => 50,
            'consistency' => 50,
            'talent' => 50,
            'skill' => 50,
            'intangibles' => 50,
            'ovr' => 75,
            // Draft fields
            'draftyear' => 2020,
            'draftround' => 1,
            'draftpickno' => 10,
            'draftedby' => 'Test Team',
            'draftedbycurrentname' => 'Test Team',
            'college' => 'Test University',
            // Season info
            'Phase' => 'Regular Season',
            'Beginning_Year' => 2024,
            'Ending_Year' => 2025,
        ], $overrides);
    }
}
