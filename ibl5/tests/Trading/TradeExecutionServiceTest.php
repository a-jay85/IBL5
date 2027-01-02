<?php

declare(strict_types=1);

namespace Tests\Trading;

use League\League;
use Monolog\Handler\TestHandler;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Repositories\Contracts\SalaryCapRepositoryInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradeProcessorInterface;
use Trading\Contracts\TradeValidatorInterface;
use Trading\TradeExecutionService;
use Trading\TradeItemType;
use Trading\TradeValidator;
use Validation\ValidationError;
use Validation\ValidationResult;
use Validation\ValidationResultWithContext;

/**
 * Unit tests for Trading\TradeExecutionService — the accept-path orchestrator
 * (authz/IDOR gate + N-party validation + delegated execution).
 */
class TradeExecutionServiceTest extends TestCase
{
    private string|false $savedE2eTesting = false;

    protected function setUp(): void
    {
        parent::setUp();
        $this->savedE2eTesting = getenv('E2E_TESTING');
        putenv('E2E_TESTING');
    }

    protected function tearDown(): void
    {
        if ($this->savedE2eTesting === false) {
            putenv('E2E_TESTING');
        } else {
            putenv('E2E_TESTING=' . $this->savedE2eTesting);
        }
        \Logging\LoggerFactory::reset();
        parent::tearDown();
    }

    /**
     * @param list<array<string, mixed>> $tradeRows
     */
    private function buildService(
        array $tradeRows,
        ?TradeProcessorInterface $processor = null,
        ?TradeValidatorInterface $validator = null,
        ?SalaryCapRepositoryInterface $salaryCap = null,
        ?TradeCashRepositoryInterface $cashRepo = null,
        ?Season $season = null,
        ?TeamIdentityRepositoryInterface $teamIdentity = null,
        ?\Trading\Contracts\TradeAutoRejectServiceInterface $autoReject = null,
        ?TradeOfferRepositoryInterface $offerRepo = null,
    ): TradeExecutionService {
        if ($offerRepo === null) {
            $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
            $offerRepo->method('getTradesByOfferId')->willReturn($tradeRows);
        }

        if ($teamIdentity === null) {
            $teamIdentity = self::createStub(TeamIdentityRepositoryInterface::class);
            $teamIdentity->method('getTidFromTeamname')->willReturn(1);
        }

        if ($cashRepo === null) {
            $cashRepo = self::createStub(TradeCashRepositoryInterface::class);
            $cashRepo->method('getCashTransactionByOffer')->willReturn(null);
        }

        if ($season === null) {
            // Default: a non-offseason phase (cy stays 1 -> salary_yr1).
            $season = self::createStub(Season::class);
            $season->method('advancesContractYears')->willReturn(false);
        }

        $salaryCap ??= self::createStub(SalaryCapRepositoryInterface::class);
        $validator ??= self::createStub(TradeValidatorInterface::class);
        $processor ??= self::createStub(TradeProcessorInterface::class);

        return new TradeExecutionService(
            $offerRepo,
            $processor,
            $validator,
            $salaryCap,
            $teamIdentity,
            $cashRepo,
            $season,
            $autoReject ?? self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class),
        );
    }

    /**
     * @param string $from
     * @param string $to
     * @return array<string, mixed>
     */
    private function playerRow(int $pid, string $from, string $to): array
    {
        return [
            'tradeofferid' => 1,
            'itemid' => $pid,
            'itemtype' => TradeItemType::Player->value,
            'trade_from' => $from,
            'trade_to' => $to,
            'approval' => 'Metros',
            'created_at' => '',
            'updated_at' => '',
        ];
    }

    /** @return list<array<string, mixed>> */
    private function threeTeamRows(): array
    {
        // Metros -> Stars, Stars -> Cougars, Cougars -> Metros (a 3-team cycle).
        return [
            $this->playerRow(101, 'Metros', 'Stars'),
            $this->playerRow(102, 'Stars', 'Cougars'),
            $this->playerRow(103, 'Cougars', 'Metros'),
        ];
    }

    /**
     * Matrix #6 — deriveParties returns the 3 distinct team names for a 3-team offer.
     */
    public function testDerivePartiesReturnsThreeDistinctNames(): void
    {
        $service = $this->buildService($this->threeTeamRows());

        $parties = $service->deriveParties(1);

        $this->assertCount(3, $parties);
        $this->assertSame(['Metros', 'Stars', 'Cougars'], $parties);
    }

    /**
     * Matrix #13 (substance) — assertActingTeamIsParty is true for a party,
     * false for a non-party (the reject-path IDOR gate, exit-free seam).
     */
    public function testAssertActingTeamIsPartyDistinguishesPartyFromNonParty(): void
    {
        $service = $this->buildService($this->threeTeamRows());

        $this->assertTrue($service->assertActingTeamIsParty(1, 'Cougars'));
        $this->assertFalse($service->assertActingTeamIsParty(1, 'Heat'));
        $this->assertFalse($service->assertActingTeamIsParty(1, ''));
    }

    /**
     * Matrix #12 (IDOR) — a non-party acting team is rejected and processTrade
     * is NEVER called (no mutation).
     */
    public function testValidateAndExecuteRejectsNonPartyWithoutExecuting(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->never())->method('processTrade');

        $service = $this->buildService($this->threeTeamRows(), processor: $processor);

        $result = $service->validateAndExecute(1, 'Heat');

        $this->assertFalse($result['success']);
        $this->assertArrayHasKey('error', $result);
    }

    /**
     * An honored 'test' approval lets any party accept, so the party gate is the
     * only check that stops a non-party here.
     */
    public function testValidateAndExecuteRejectsNonPartyOnTestApprovalOffer(): void
    {
        putenv('E2E_TESTING=1');
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->never())->method('processTrade');

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $rows = array_map(
            static fn (array $row): array => ['approval' => 'test'] + $row,
            $this->threeTeamRows()
        );

        $service = $this->buildService($rows, processor: $processor, validator: $validator);

        $result = $service->validateAndExecute(1, 'Heat');

        self::assertSame(['success' => false, 'error' => 'You are not authorized to act on this trade.'], $result);
    }

    /**
     * Matrix #7 — when validation fails, validateAndExecute short-circuits and
     * processTrade is NEVER called.
     */
    public function testValidateAndExecuteShortCircuitsOnValidationFailure(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->never())->method('processTrade');

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::fromErrors(array_map(static fn (string $m): ValidationError => new ValidationError('salary_cap', $m), ['This trade is illegal since it puts the Stars over the hard cap.']), []));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $service = $this->buildService($this->threeTeamRows(), processor: $processor, validator: $validator);

        $result = $service->validateAndExecute(1, 'Metros');

        $this->assertFalse($result['success']);
        $this->assertContains('This trade is illegal since it puts the Stars over the hard cap.', $result['errors']);
    }

    public function testValidationErrorsListCapErrorsBeforeRosterErrors(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->never())->method('processTrade');

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::fromErrors(array_map(static fn (string $m): ValidationError => new ValidationError('salary_cap', $m), ['CAP']), []));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::fromErrors(array_map(static fn (string $m): ValidationError => new ValidationError('roster_limit', $m), ['ROSTER']), []));

        $service = $this->buildService($this->threeTeamRows(), processor: $processor, validator: $validator);

        $result = $service->validateAndExecute(1, 'Metros');

        $this->assertFalse($result['success']);
        $this->assertSame(['CAP', 'ROSTER'], $result['errors']);
    }

    /**
     * On valid input by a party GM, processTrade is called exactly once and its
     * result is returned.
     */
    public function testValidateAndExecuteExecutesOnceWhenValid(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->once())
            ->method('processTrade')
            ->with(1)
            ->willReturn(['success' => true, 'storytext' => 'x', 'storytitle' => 'y']);

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $service = $this->buildService($this->threeTeamRows(), processor: $processor, validator: $validator);

        $result = $service->validateAndExecute(1, 'Metros');

        $this->assertTrue($result['success']);
    }

    /**
     * Only the approval team may accept. Metros is a party in every case, so the
     * party gate passes and the refusal comes from the approval check. E2E mode is
     * on, so a 'test' row mixed with another value must still refuse.
     */
    #[DataProvider('approvalRefusalProvider')]
    public function testValidateAndExecuteRefusesUnlessApprovalIsActingTeam(string $approvalA, string $approvalB): void
    {
        putenv('E2E_TESTING=1');
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects(self::never())->method('processTrade');

        $rows = [
            ['approval' => $approvalA] + $this->playerRow(1, 'Metros', 'Stars'),
            ['approval' => $approvalB] + $this->playerRow(2, 'Stars', 'Metros'),
        ];

        $service = $this->buildService($rows, processor: $processor);

        $result = $service->validateAndExecute(1, 'Metros');

        self::assertSame(['success' => false, 'error' => 'You are not authorized to act on this trade.'], $result);
    }

    /** @return array<string, array{string, string}> */
    public static function approvalRefusalProvider(): array
    {
        return [
            'offering team self-accept' => ['Stars', 'Stars'],
            'empty approval' => ['', ''],
            'actor mixed with other party' => ['Metros', 'Stars'],
            'test mixed with actor' => ['test', 'Metros'],
        ];
    }

    /** Production leaves E2E_TESTING unset, so a stored 'test' approval opens nothing. */
    public function testValidateAndExecuteRefusesTestApprovalOutsideE2eRun(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects(self::never())->method('processTrade');

        $rows = [
            ['approval' => 'test'] + $this->playerRow(1, 'Metros', 'Stars'),
            ['approval' => 'test'] + $this->playerRow(2, 'Stars', 'Metros'),
        ];

        $result = $this->buildService($rows, processor: $processor)->validateAndExecute(1, 'Metros');

        self::assertSame(['success' => false, 'error' => 'You are not authorized to act on this trade.'], $result);
    }

    /**
     * In an E2E run (E2E_TESTING=1), any party may accept an offer with 'test' on every row.
     */
    public function testValidateAndExecuteAcceptsWhenEveryRowIsTestApproval(): void
    {
        putenv('E2E_TESTING=1');
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->once())
            ->method('processTrade')
            ->with(1)
            ->willReturn(['success' => true, 'storytext' => 'x', 'storytitle' => 'y']);

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $rows = [
            ['approval' => 'test'] + $this->playerRow(1, 'Metros', 'Stars'),
            ['approval' => 'test'] + $this->playerRow(2, 'Stars', 'Metros'),
        ];

        $service = $this->buildService($rows, processor: $processor, validator: $validator);

        $result = $service->validateAndExecute(1, 'Metros');

        self::assertSame(['success' => true, 'storytext' => 'x', 'storytitle' => 'y'], $result);
    }

    /**
     * Re-accept of an already-completed offer: completed rows stay in trade_info
     * for TRN export, so they must be dropped before validation. With only
     * completed rows left, the service returns NO_TRADE_DATA_ERROR (mapped to
     * already_processed by the controller) and never validates or executes.
     */
    public function testValidateAndExecuteReturnsNoTradeDataWhenAllRowsCompleted(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->never())->method('processTrade');

        $validator = $this->createMock(TradeValidatorInterface::class);
        $validator->expects($this->never())->method('validateSalaryCapsForParties');
        $validator->expects($this->never())->method('validateRosterLimitsForParties');

        $salaryCap = $this->createMock(SalaryCapRepositoryInterface::class);
        $salaryCap->expects($this->never())->method('getPlayerCurrentSalary');

        $rows = array_map(
            static fn (array $row): array => ['approval' => 'completed'] + $row,
            $this->threeTeamRows()
        );

        $service = $this->buildService($rows, processor: $processor, validator: $validator, salaryCap: $salaryCap);

        $result = $service->validateAndExecute(1, 'Metros');

        $this->assertSame(['success' => false, 'error' => TradeProcessorInterface::NO_TRADE_DATA_ERROR], $result);
    }

    /**
     * Mixed offer: only the non-completed rows reach cap validation.
     */
    public function testValidateAndExecuteValidatesOnlyPendingRows(): void
    {
        $salaryCap = $this->createMock(SalaryCapRepositoryInterface::class);
        $salaryCap->expects($this->once())
            ->method('getPlayerCurrentSalary')
            ->with(102)
            ->willReturn(0);

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->once())
            ->method('processTrade')
            ->with(1)
            ->willReturn(['success' => true, 'storytext' => 'x', 'storytitle' => 'y']);

        $rows = $this->threeTeamRows();
        $rows[0]['approval'] = 'completed';
        $rows[2]['approval'] = 'completed';

        $service = $this->buildService($rows, processor: $processor, validator: $validator, salaryCap: $salaryCap);

        $result = $service->validateAndExecute(1, 'Metros');

        $this->assertTrue($result['success']);
    }

    /**
     * Regression — accept-time cash cap basis must match the offer-time basis
     * ({@see \Trading\TradeValidator::getCurrentSeasonCashConsiderations()}).
     * Outside an offseason phase the current-season cash obligation is salary_yr1.
     */
    public function testCashLegUsesSalaryYr1OutsideOffseason(): void
    {
        $delta = $this->deltaFor(
            $this->captureCapDeltasForCashLeg(advancesContractYears: false, yr1: 100, yr2: 900),
            'Metros'
        );

        self::assertSame(100, $delta['capReceived'], 'cash sender cap must rise by salary_yr1 outside offseason');
    }

    /**
     * Regression (the bug this fix closes) — during phases that advance contract
     * years (Playoffs/Draft/Free Agency) the current-season cash obligation is
     * salary_yr2, matching the offer-time validator. The pre-fix accept path read
     * salary_yr1 unconditionally, so an offseason cash leg was validated on the
     * wrong year and could pass/fail the cap check inconsistently with offer time.
     */
    public function testCashLegUsesSalaryYr2DuringOffseason(): void
    {
        $delta = $this->deltaFor(
            $this->captureCapDeltasForCashLeg(advancesContractYears: true, yr1: 100, yr2: 900),
            'Metros'
        );

        self::assertSame(900, $delta['capReceived'], 'cash sender cap must rise by salary_yr2 during offseason');
    }

    /**
     * Characterization test: outside an offseason phase current_salary IS the correct
     * accept-time basis for player legs, and the phase fix must not change it.
     */
    public function testPlayerLegUsesCurrentSalaryBasisOutsideOffseason(): void
    {
        $salaryCap = self::createMock(SalaryCapRepositoryInterface::class);
        $salaryCap->expects(self::once())->method('getPlayerCurrentSalary')->with(4835)->willReturn(1063);
        $salaryCap->expects(self::atLeastOnce())->method('getTeamTotalSalary')
            ->willReturnMap([['Metros', 6861], ['Stars', 6926]]);
        $salaryCap->expects(self::never())->method('getTeamNextYearSalary');
        $deltas = $this->captureCapDeltasForPlayerLeg(false, $salaryCap, [$this->playerRow(4835, 'Metros', 'Stars')]);
        $metros = $this->deltaFor($deltas, 'Metros');
        self::assertSame(6861, $metros['currentSeasonCapTotal']);
        self::assertSame(1063, $metros['capSent']);
        self::assertSame(0, $metros['capReceived']);
        self::assertSame(1063, $this->deltaFor($deltas, 'Stars')['capReceived']);
    }

    /**
     * Run validateAndExecute over a single player leg and return the per-party cap
     * deltas the service hands to the cap validator. cashRepo is left as the default
     * null stub so getCashTransactionByOffer returns null and no cash leg fires.
     *
     * @param list<array<string, mixed>> $rows
     * @return list<array<string, mixed>>
     */
    private function captureCapDeltasForPlayerLeg(bool $advancesContractYears, SalaryCapRepositoryInterface $salaryCap, array $rows, string $actingTeam = 'Metros'): array
    {
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn($advancesContractYears);

        $captured = [];
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturnCallback(
            function (array $deltas) use (&$captured): ValidationResultWithContext {
                $captured = $deltas;
                return ValidationResultWithContext::success([]);
            }
        );
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturn(['success' => true]);

        $service = $this->buildService(
            array_map(static fn (array $row): array => ['approval' => $actingTeam] + $row, $rows),
            processor: $processor,
            validator: $validator,
            salaryCap: $salaryCap,
            season: $season,
        );

        $service->validateAndExecute(1, $actingTeam);

        return $captured;
    }

    /**
     * Run validateAndExecute over a single Metros->Stars cash leg and return the
     * per-party cap deltas the service hands to the cap validator. The acting team
     * (Metros) is a party, so the IDOR gate passes and validateParties runs.
     *
     * @return list<array<string, mixed>>
     */
    private function captureCapDeltasForCashLeg(bool $advancesContractYears, int $yr1, int $yr2): array
    {
        $cashRepo = self::createStub(TradeCashRepositoryInterface::class);
        $cashRepo->method('getCashTransactionByOffer')->willReturn(['salary_yr1' => $yr1, 'salary_yr2' => $yr2]);

        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn($advancesContractYears);

        $captured = [];
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCapsForParties')->willReturnCallback(
            function (array $deltas) use (&$captured): ValidationResultWithContext {
                $captured = $deltas;
                return ValidationResultWithContext::success([]);
            }
        );
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturn(['success' => true]);

        $service = $this->buildService(
            [$this->cashRow('Metros', 'Stars')],
            processor: $processor,
            validator: $validator,
            cashRepo: $cashRepo,
            season: $season,
        );

        $service->validateAndExecute(1, 'Metros');

        return $captured;
    }

    /**
     * @param list<array<string, mixed>> $deltas
     * @return array<string, mixed>
     */
    private function deltaFor(array $deltas, string $teamName): array
    {
        foreach ($deltas as $delta) {
            if (($delta['teamName'] ?? null) === $teamName) {
                return $delta;
            }
        }

        self::fail("No cap delta captured for {$teamName}");
    }

    /** @return array<string, mixed> */
    private function cashRow(string $from, string $to): array
    {
        return [
            'tradeofferid' => 1,
            'itemid' => 0,
            'itemtype' => TradeItemType::Cash->value,
            'trade_from' => $from,
            'trade_to' => $to,
            'approval' => 'Metros',
            'created_at' => '',
            'updated_at' => '',
        ];
    }

    public function testEmptyActingTeamIsNeverAPartyEvenWhenARowNamesNoTeam(): void
    {
        $service = $this->buildService([$this->playerRow(1, '', 'Stars')]);

        self::assertFalse($service->assertActingTeamIsParty(1, ''));
    }

    /** A renamed team leaves its old name on the pending offer. */
    public function testRenamedReceivingTeamRefusesTheTradeBeforeAnyMove(): void
    {
        $service = $this->buildServiceKnowingOnlyMetros([$this->playerRow(1, 'Metros', 'Old Stars')]);

        self::assertSame(
            [
                'success' => false,
                'errors' => ['This trade names a team that does not exist: "Old Stars". The team may have been renamed after the offer was made.'],
            ],
            $service->validateAndExecute(1, 'Metros')
        );
    }

    public function testEveryUnknownTeamIsNamedInTheRefusal(): void
    {
        $service = $this->buildServiceKnowingOnlyMetros([
            $this->playerRow(1, 'Metros', 'Old Stars'),
            $this->playerRow(2, 'Old Kings', 'Metros'),
        ]);

        $result = $service->executeAuthorizedOffer(1);

        self::assertFalse($result['success']);
        $errors = $result['errors'] ?? [];
        self::assertCount(2, $errors);
        self::assertStringContainsString('"Old Stars"', $errors[0]);
        self::assertStringContainsString('"Old Kings"', $errors[1]);
    }

    public function testCashOnlyOfferToAnUnknownTeamIsRefused(): void
    {
        $service = $this->buildServiceKnowingOnlyMetros([$this->cashRow('Metros', 'Old Stars')]);

        $result = $service->executeAuthorizedOffer(1);

        self::assertFalse($result['success']);
        self::assertCount(1, $result['errors'] ?? []);
    }

    /**
     * Both validators pass and the processor must never run, so only the
     * unknown-team check can refuse.
     *
     * @param list<array<string, mixed>> $rows
     */
    private function buildServiceKnowingOnlyMetros(array $rows): TradeExecutionService
    {
        $teamIdentity = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentity->method('getTidFromTeamname')->willReturnCallback(
            static fn (string $name): ?int => $name === 'Metros' ? 7 : null
        );

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->never())->method('processTrade');

        return $this->buildService($rows, processor: $processor, validator: $validator, teamIdentity: $teamIdentity);
    }

    public function testEachPartyGetsSummedSalaryCashAndPlayerCounts(): void
    {
        $salaries = [1 => 100, 2 => 200, 3 => 400, 4 => 800, 5 => 1600];
        $salaryCap = self::createStub(SalaryCapRepositoryInterface::class);
        $salaryCap->method('getPlayerCurrentSalary')->willReturnCallback(static fn (int $pid): int => $salaries[$pid]);
        $salaryCap->method('getTeamTotalSalary')->willReturnMap([['Metros', 5000], ['Stars', 6000]]);

        $cashRepo = self::createStub(TradeCashRepositoryInterface::class);
        $cashRepo->method('getCashTransactionByOffer')->willReturnCallback(
            static fn (int $offerId, string $team): array => ['salary_yr1' => $team === 'Metros' ? 300 : 50]
        );

        $teamIdentity = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentity->method('getTidFromTeamname')->willReturnMap([['Metros', 7], ['Stars', 3]]);

        $rows = [
            array_replace($this->playerRow(1, 'Metros', 'Stars'), ['itemid' => '1']),
            $this->playerRow(2, 'Metros', 'Stars'),
            $this->playerRow(3, 'Stars', 'Metros'),
            $this->playerRow(4, 'Stars', 'Metros'),
            $this->playerRow(5, 'Stars', 'Metros'),
            $this->cashRow('Metros', 'Stars'),
            $this->cashRow('Stars', 'Metros'),
        ];

        $capDeltas = null;
        $rosterDeltas = null;
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCapsForParties')->willReturnCallback(
            static function (array $deltas) use (&$capDeltas): ValidationResultWithContext {
                $capDeltas = $deltas;

                return ValidationResultWithContext::success([]);
            }
        );
        $validator->method('validateRosterLimitsForParties')->willReturnCallback(
            static function (array $deltas) use (&$rosterDeltas): ValidationResultWithContext {
                $rosterDeltas = $deltas;

                return ValidationResultWithContext::success([]);
            }
        );
        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturn(['success' => true]);

        $service = $this->buildService(
            $rows,
            processor: $processor,
            validator: $validator,
            salaryCap: $salaryCap,
            cashRepo: $cashRepo,
            teamIdentity: $teamIdentity,
        );

        self::assertSame(['success' => true], $service->executeAuthorizedOffer(1));
        self::assertSame(
            [
                ['teamName' => 'Metros', 'currentSeasonCapTotal' => 5000, 'capSent' => 350, 'capReceived' => 3100],
                ['teamName' => 'Stars', 'currentSeasonCapTotal' => 6000, 'capSent' => 3100, 'capReceived' => 350],
            ],
            $capDeltas
        );
        self::assertSame(
            [
                ['teamId' => 7, 'teamName' => 'Metros', 'playersSent' => 2, 'playersReceived' => 3],
                ['teamId' => 3, 'teamName' => 'Stars', 'playersSent' => 3, 'playersReceived' => 2],
            ],
            $rosterDeltas
        );
    }

    public function testCashRowWithoutASalaryForTheCurrentYearAddsNothing(): void
    {
        $cashRepo = self::createStub(TradeCashRepositoryInterface::class);
        $cashRepo->method('getCashTransactionByOffer')->willReturn(['salary_yr1' => null, 'salary_yr2' => 900]);

        $capDeltas = null;
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCapsForParties')->willReturnCallback(
            static function (array $deltas) use (&$capDeltas): ValidationResultWithContext {
                $capDeltas = $deltas;

                return ValidationResultWithContext::success([]);
            }
        );
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));
        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturn(['success' => true]);

        $this->buildService(
            [$this->cashRow('Metros', 'Stars')],
            processor: $processor,
            validator: $validator,
            cashRepo: $cashRepo,
        )->executeAuthorizedOffer(1);

        self::assertSame(
            [
                ['teamName' => 'Metros', 'currentSeasonCapTotal' => 0, 'capSent' => 0, 'capReceived' => 0],
                ['teamName' => 'Stars', 'currentSeasonCapTotal' => 0, 'capSent' => 0, 'capReceived' => 0],
            ],
            $capDeltas
        );
    }

    /**
     * During an offseason phase (advancesContractYears() === true) the service must
     * read next-year salary for player legs rather than current salary. Both provider
     * labels are documentation only — the Season stub returns advancesContractYears()
     * === true for both, which is what matters. Both runs must produce identical
     * deltas; this is verified by asserting the same hardcoded constants each time.
     *
     * @param string $_phase documentation label only — not used in assertions
     */
    #[DataProvider('offseasonPhaseProvider')]
    public function testPlayerLegUsesNextYearSalaryBasisDuringOffseason(string $_phase): void
    {
        $salaryCap = self::createMock(SalaryCapRepositoryInterface::class);
        $salaryCap->expects(self::once())->method('getPlayerNextYearSalary')->with(4835)->willReturn(1196);
        $salaryCap->expects(self::never())->method('getPlayerCurrentSalary');
        $salaryCap->expects(self::atLeastOnce())->method('getTeamNextYearSalary')
            ->willReturnMap([['Metros', 5159], ['Stars', 5950]]);
        $salaryCap->expects(self::never())->method('getTeamTotalSalary');

        $deltas = $this->captureCapDeltasForPlayerLeg(true, $salaryCap, [$this->playerRow(4835, 'Metros', 'Stars')]);
        $metros = $this->deltaFor($deltas, 'Metros');
        $stars  = $this->deltaFor($deltas, 'Stars');

        self::assertSame(5159, $metros['currentSeasonCapTotal']);
        self::assertSame(1196, $metros['capSent']);
        self::assertSame(0, $metros['capReceived']);
        self::assertSame(1196, $stars['capReceived']);
    }

    /** @return list<array{string}> */
    public static function offseasonPhaseProvider(): array
    {
        return [['Draft'], ['Free Agency']];
    }

    /**
     * Regression fixture for offer #12190 (Heat/Nuggets, two-player swap, Draft phase).
     * Part (a): the correct offseason basis (next-year salary) keeps both teams under
     * League::HARD_CAP_MAX. Part (b): the pre-fix basis (current salary + season total)
     * puts Heat at 7232 > 7000 — documents that the phase-blind path caused false rejections.
     */
    public function testProdFixtureOffer12190AcceptedDuringDraftPhase(): void
    {
        $rows = [$this->playerRow(4835, 'Heat', 'Nuggets'), $this->playerRow(2978, 'Nuggets', 'Heat')];

        // (a) Correct offseason basis — both teams stay under the hard cap.
        $salaryCap = self::createStub(SalaryCapRepositoryInterface::class);
        $salaryCap->method('getPlayerNextYearSalary')->willReturnMap([[4835, 1196], [2978, 1593]]);
        $salaryCap->method('getTeamNextYearSalary')->willReturnMap([['Heat', 5159], ['Nuggets', 5950]]);

        $deltas = $this->captureCapDeltasForPlayerLeg(true, $salaryCap, $rows, 'Heat');
        $heat   = $this->deltaFor($deltas, 'Heat');
        $nuggets = $this->deltaFor($deltas, 'Nuggets');

        $heatPost    = $heat['currentSeasonCapTotal'] - $heat['capSent'] + $heat['capReceived'];
        $nuggetsPost = $nuggets['currentSeasonCapTotal'] - $nuggets['capSent'] + $nuggets['capReceived'];

        self::assertSame(5556, $heatPost);
        self::assertSame(5553, $nuggetsPost);

        // (b) NEGATIVE — pre-fix basis: current salary with season totals produces false rejection.
        $salaryCap2 = self::createStub(SalaryCapRepositoryInterface::class);
        $salaryCap2->method('getPlayerCurrentSalary')->willReturnMap([[4835, 1063], [2978, 1434]]);
        $salaryCap2->method('getTeamTotalSalary')->willReturnMap([['Heat', 6861], ['Nuggets', 6926]]);

        $deltas2  = $this->captureCapDeltasForPlayerLeg(false, $salaryCap2, $rows, 'Heat');
        $heat2    = $this->deltaFor($deltas2, 'Heat');
        $heatPost2 = $heat2['currentSeasonCapTotal'] - $heat2['capSent'] + $heat2['capReceived'];

        // Pre-fix basis overshoots the hard cap by exactly 232 (the false-rejection case).
        self::assertSame(League::HARD_CAP_MAX + 232, $heatPost2);
    }

    /**
     * LOOSENING GUARD — even with the offseason basis fix engaged, a trade that
     * puts Metros over League::HARD_CAP_MAX must still be rejected and processTrade
     * must never be called. Metros post = 6900 - 100 + 900 = 7700 > 7000.
     */
    public function testOverCapTradeStillRejectedOnShiftedBasisDuringDraft(): void
    {
        $salaryCap = self::createStub(SalaryCapRepositoryInterface::class);
        $salaryCap->method('getTeamNextYearSalary')->willReturnMap([['Metros', 6900], ['Stars', 4000]]);
        $salaryCap->method('getPlayerNextYearSalary')->willReturnMap([[4835, 100], [2978, 900]]);

        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn(true);

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::fromErrors(array_map(static fn (string $m): ValidationError => new ValidationError('salary_cap', $m), ['This trade is illegal since it puts the Metros over the hard cap.']), []));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $processor = self::createMock(TradeProcessorInterface::class);
        $processor->expects(self::never())->method('processTrade');

        $rows    = [$this->playerRow(4835, 'Metros', 'Stars'), $this->playerRow(2978, 'Stars', 'Metros')];
        $service = $this->buildService(
            $rows,
            processor: $processor,
            validator: $validator,
            salaryCap: $salaryCap,
            season: $season,
        );

        $result = $service->validateAndExecute(1, 'Metros');

        self::assertFalse($result['success']);
        self::assertContains('This trade is illegal since it puts the Metros over the hard cap.', $result['errors']);
    }

    /**
     * When a player leg and a cash leg are both present during an offseason phase,
     * the cash column must be salary_yr2 (the same column the validator reads at
     * offer time). salary_yr1 = 100 must not appear in any captured delta.
     * Metros sends player 4835 (next-year salary 1196) and cash (yr2 = 900) to Stars.
     */
    public function testCashLegAndPlayerLegUseConsistentBasisDuringOffseason(): void
    {
        $cashRepo = self::createStub(TradeCashRepositoryInterface::class);
        $cashRepo->method('getCashTransactionByOffer')->willReturn(['salary_yr1' => 100, 'salary_yr2' => 900]);

        $salaryCap = self::createStub(SalaryCapRepositoryInterface::class);
        $salaryCap->method('getPlayerNextYearSalary')->willReturnMap([[4835, 1196]]);
        $salaryCap->method('getTeamNextYearSalary')->willReturnMap([['Metros', 5159], ['Stars', 5950]]);

        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn(true);

        $captured = [];
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCapsForParties')->willReturnCallback(
            function (array $deltas) use (&$captured): ValidationResultWithContext {
                $captured = $deltas;
                return ValidationResultWithContext::success([]);
            }
        );
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturn(['success' => true]);

        $rows    = [$this->playerRow(4835, 'Metros', 'Stars'), $this->cashRow('Metros', 'Stars')];
        $service = $this->buildService(
            $rows,
            processor: $processor,
            validator: $validator,
            salaryCap: $salaryCap,
            cashRepo: $cashRepo,
            season: $season,
        );

        $service->validateAndExecute(1, 'Metros');

        $metros = $this->deltaFor($captured, 'Metros');
        $stars  = $this->deltaFor($captured, 'Stars');

        self::assertSame(1196, $metros['capSent']);
        self::assertSame(900, $metros['capReceived']);
        self::assertSame(5159, $metros['currentSeasonCapTotal']);
        self::assertSame(1196, $stars['capReceived']);
        self::assertSame(900, $stars['capSent']);

        // Negative: salary_yr1 = 100 must not appear in any delta — both legs shifted to yr2.
        foreach ($captured as $delta) {
            self::assertNotSame(100, $delta['capSent'] ?? null, 'salary_yr1 must not appear in capSent');
            self::assertNotSame(100, $delta['capReceived'] ?? null, 'salary_yr1 must not appear in capReceived');
        }
    }

    public function testExecuteAuthorizedOfferRefusesOverCapWithoutProcessing(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects(self::never())->method('processTrade');

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::fromErrors([new ValidationError('salary_cap', 'CAP')], []));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $service = $this->buildService($this->threeTeamRows(), processor: $processor, validator: $validator);

        self::assertSame(['success' => false, 'errors' => ['CAP']], $service->executeAuthorizedOffer(1));
    }

    public function testExecuteAuthorizedOfferRefusesOverRosterWithoutProcessing(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects(self::never())->method('processTrade');

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::fromErrors([new ValidationError('roster_limit', 'ROSTER')], []));

        $service = $this->buildService($this->threeTeamRows(), processor: $processor, validator: $validator);

        self::assertSame(['success' => false, 'errors' => ['ROSTER']], $service->executeAuthorizedOffer(1));
    }

    /**
     * One player goes from Metros to Stars. Offsets are relative to League::HARD_CAP_MAX.
     */
    #[DataProvider('salaryBasisProvider')]
    public function testExecuteAuthorizedOfferUsesSalaryBasisOfSeasonPhase(
        bool $advancesContractYears,
        int $teamCurrentUnderCap,
        int $teamNextUnderCap,
        int $playerCurrent,
        int $playerNext,
        bool $expectedSuccess,
    ): void {
        $salaryCap = self::createStub(SalaryCapRepositoryInterface::class);
        $salaryCap->method('getTeamTotalSalary')->willReturn(League::HARD_CAP_MAX - $teamCurrentUnderCap);
        $salaryCap->method('getTeamNextYearSalary')->willReturn(League::HARD_CAP_MAX - $teamNextUnderCap);
        $salaryCap->method('getPlayerCurrentSalary')->willReturn($playerCurrent);
        $salaryCap->method('getPlayerNextYearSalary')->willReturn($playerNext);

        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn($advancesContractYears);

        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturnCallback(
            static function (array $deltas): ValidationResultWithContext {
                foreach ($deltas as $delta) {
                    if ($delta['currentSeasonCapTotal'] - $delta['capSent'] + $delta['capReceived'] > League::HARD_CAP_MAX) {
                        return ValidationResultWithContext::fromErrors([new ValidationError('salary_cap', 'CAP')], []);
                    }
                }

                return ValidationResultWithContext::success([]);
            }
        );
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($expectedSuccess ? self::once() : self::never())
            ->method('processTrade')
            ->willReturn(['success' => true]);

        $service = $this->buildService(
            [$this->playerRow(4835, 'Metros', 'Stars')],
            processor: $processor,
            validator: $validator,
            salaryCap: $salaryCap,
            season: $season,
        );

        self::assertSame($expectedSuccess, $service->executeAuthorizedOffer(1)['success']);
    }

    /** @return array<string, array{bool, int, int, int, int, bool}> */
    public static function salaryBasisProvider(): array
    {
        return [
            'current basis over, in season' => [false, 100, 1000, 200, 50, false],
            'current basis over, offseason' => [true, 100, 1000, 200, 50, true],
            'next basis over, in season' => [false, 1000, 100, 50, 200, true],
            'next basis over, offseason' => [true, 1000, 100, 50, 200, false],
        ];
    }

    public function testExecuteAuthorizedOfferReturnsNoTradeDataWhenAllRowsCompleted(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects(self::never())->method('processTrade');

        $rows = array_map(
            static fn (array $row): array => ['approval' => 'completed'] + $row,
            $this->threeTeamRows()
        );

        $result = $this->buildService($rows, processor: $processor)->executeAuthorizedOffer(1);

        self::assertSame(['success' => false, 'error' => TradeProcessorInterface::NO_TRADE_DATA_ERROR], $result);
    }

    /**
     * Metros accepts. The real validator judges the saved cash, so these prove the
     * accept path meets the same limits as a new offer.
     */
    #[DataProvider('overLimitCashProvider')]
    public function testAcceptRefusesSavedCashAboveTheMaximum(string $sender, string $column, string $side): void
    {
        $expected = [
            'success' => false,
            'errors' => ["This trade is illegal: the maximum amount of cash that {$side} can send in any one season is 2000."],
        ];
        $savedCash = [$sender => [$column => 2001]];

        self::assertSame($expected, $this->buildCashSwapService($savedCash, processes: 0)->validateAndExecute(1, 'Metros'));
        self::assertSame($expected, $this->buildCashSwapService($savedCash, processes: 0)->executeAuthorizedOffer(1));
    }

    /** @return iterable<string, array{string, string, string}> */
    public static function overLimitCashProvider(): iterable
    {
        foreach (['Metros' => 'your team', 'Stars' => 'the other team'] as $sender => $side) {
            for ($year = 1; $year <= 6; $year++) {
                yield "$sender sends in year $year" => [$sender, "salary_yr$year", $side];
            }
        }
    }

    public function testAcceptAllowsSavedCashAtTheMaximumInEverySeason(): void
    {
        $maximum = array_fill_keys(['salary_yr1', 'salary_yr2', 'salary_yr3', 'salary_yr4', 'salary_yr5', 'salary_yr6'], 2000);

        $service = $this->buildCashSwapService(['Metros' => $maximum, 'Stars' => $maximum], processes: 1);

        self::assertSame(['success' => true], $service->validateAndExecute(1, 'Metros'));
    }

    public function testAcceptAllowsAnOfferWithNoCash(): void
    {
        $service = $this->buildCashSwapService([], processes: 1);

        self::assertSame(['success' => true], $service->validateAndExecute(1, 'Metros'));
    }

    /**
     * A Metros/Stars player swap plus one cash leg per sender in $savedCash, judged by the real
     * cash rule with cap and roster always passing.
     *
     * @param array<string, array<string, int>> $savedCash sending team => cash columns
     */
    private function buildCashSwapService(array $savedCash, int $processes): TradeExecutionService
    {
        $rows = [$this->playerRow(1, 'Metros', 'Stars'), $this->playerRow(2, 'Stars', 'Metros')];
        foreach (array_keys($savedCash) as $sender) {
            $rows[] = $this->cashRow($sender, $sender === 'Metros' ? 'Stars' : 'Metros');
        }

        $cashRepo = self::createStub(TradeCashRepositoryInterface::class);
        $cashRepo->method('getCashTransactionByOffer')->willReturnCallback(
            static fn (int $offerId, string $team): ?array => $savedCash[$team] ?? null
        );

        $cashRule = new TradeValidator(self::createStub(\mysqli::class));
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateMinimumCashAmounts')->willReturnCallback($cashRule->validateMinimumCashAmounts(...));
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects(self::exactly($processes))->method('processTrade')->willReturn(['success' => true]);

        return $this->buildService($rows, processor: $processor, validator: $validator, cashRepo: $cashRepo);
    }

    /**
     * Matrix #9 (security) — the service holds no \mysqli handle; every DB touch
     * goes through an injected repository interface (prepared statements), so the
     * service itself cannot interpolate SQL.
     */
    public function testServiceHoldsNoRawDatabaseHandle(): void
    {
        $ctor = (new \ReflectionClass(TradeExecutionService::class))->getConstructor();
        self::assertNotNull($ctor);

        foreach ($ctor->getParameters() as $param) {
            $type = $param->getType();
            $typeName = $type instanceof \ReflectionNamedType ? $type->getName() : '';
            $this->assertNotSame(\mysqli::class, ltrim($typeName, '\\'), 'Service must not depend on a raw mysqli handle');
        }
    }

    /** Only the service may reach the write, so every accept passes the cap and roster checks. */
    public function testOnlyTheExecutionServiceCallsProcessTrade(): void
    {
        self::assertSame(['classes/Trading/TradeExecutionService.php'], $this->filesCalling('processTrade'));
    }

    /** executeAuthorizedOffer() does no authorization, so only the Discord controller may call it. */
    public function testOnlyTheDiscordControllerCallsExecuteAuthorizedOffer(): void
    {
        self::assertSame(['classes/Api/Controller/TradeAcceptController.php'], $this->filesCalling('executeAuthorizedOffer'));
    }

    public function testExecuteAuthorizedOfferTakesNoActorIdentity(): void
    {
        self::assertSame([], $this->actorParameters('executeAuthorizedOffer'));
    }

    public function testAcceptPathGuardsFlagForbiddenShapes(): void
    {
        self::assertTrue($this->callsMethod('$p->processTrade($id);', 'processTrade'));
        self::assertFalse($this->callsMethod('TradeProcessorInterface::processTrade()', 'processTrade'));
        self::assertFalse($this->callsMethod('$p->processTradeOffer($id)', 'processTrade'));
        self::assertSame(['actingTeam'], $this->actorParameters('validateAndExecute'));
    }

    private function callsMethod(string $source, string $method): bool
    {
        return preg_match('/->\s*' . preg_quote($method, '/') . '\s*\(/', $source) === 1;
    }

    /**
     * The property is which production files hold the call, and no runtime seam shows that.
     *
     * @return list<string> paths relative to ibl5/, sorted
     */
    private function filesCalling(string $method): array
    {
        $root = dirname(__DIR__, 2);
        $paths = [$root . '/api.php'];
        foreach (['classes', 'modules', 'scripts'] as $directory) {
            $iterator = new \RecursiveIteratorIterator(
                new \RecursiveDirectoryIterator($root . '/' . $directory, \FilesystemIterator::SKIP_DOTS)
            );
            foreach ($iterator as $file) {
                if ($file instanceof \SplFileInfo && $file->getExtension() === 'php') {
                    $paths[] = $file->getPathname();
                }
            }
        }

        $calling = [];
        foreach ($paths as $path) {
            // phpunit-hygiene-allow: the guard asserts which files contain a call, a source-shape property
            $source = (string) file_get_contents($path);
            if ($this->callsMethod($source, $method)) {
                $calling[] = substr($path, strlen($root) + 1);
            }
        }
        sort($calling);

        return $calling;
    }

    /** @return list<string> parameter names of the service method other than offerId */
    private function actorParameters(string $method): array
    {
        $names = [];
        foreach ((new \ReflectionMethod(TradeExecutionService::class, $method))->getParameters() as $parameter) {
            if ($parameter->getName() !== 'offerId') {
                $names[] = $parameter->getName();
            }
        }

        return $names;
    }

    public function testDeadOfferIsAutoRejectedBeforeTheCapCheck(): void
    {
        $processor = $this->createMock(TradeProcessorInterface::class);
        $processor->expects($this->never())->method('processTrade');
        $validator = $this->createMock(TradeValidatorInterface::class);
        $validator->expects($this->never())->method('validateSalaryCapsForParties');
        $autoReject = self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('rejectIfDead')->willReturn(['The Stars put Al Ash on waivers.']);

        $result = $this->buildService(
            [$this->playerRow(101, 'Stars', 'Metros')],
            processor: $processor,
            validator: $validator,
            autoReject: $autoReject,
        )->validateAndExecute(1, 'Metros');

        $this->assertSame(TradeExecutionService::OFFER_AUTO_REJECTED_ERROR, $result['error'] ?? null);
        $this->assertSame(\Trading\TradeDiscordText::calledOff(['The Stars put Al Ash on waivers.']), $result['notice'] ?? null);
        $this->assertFalse($result['success']);
    }

    /** @return array<string, array{string}> */
    public static function assetGoneErrorProvider(): array
    {
        return [
            'asset not owned' => [TradeProcessorInterface::ASSET_NOT_OWNED_ERROR],
            'draft pick unavailable' => [TradeProcessorInterface::DRAFT_PICK_UNAVAILABLE_ERROR],
            'cash not recorded' => [TradeProcessorInterface::CASH_NOT_RECORDED_ERROR],
            'item not processed' => [TradeProcessorInterface::ITEM_NOT_PROCESSED_ERROR],
        ];
    }

    #[DataProvider('assetGoneErrorProvider')]
    public function testAssetLostDuringAcceptIsAutoRejected(string $error): void
    {
        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturn(['success' => false, 'error' => $error]);
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));
        $autoReject = self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('rejectIfDead')->willReturn(null);
        $autoReject->method('rejectAfterFailedAccept')->willReturn(['gone']);

        $result = $this->buildService(
            [$this->playerRow(101, 'Stars', 'Metros')],
            processor: $processor,
            validator: $validator,
            autoReject: $autoReject,
        )->validateAndExecute(1, 'Metros');

        $this->assertSame(TradeExecutionService::OFFER_AUTO_REJECTED_ERROR, $result['error'] ?? null);
        $this->assertSame(\Trading\TradeDiscordText::calledOff(['gone']), $result['notice'] ?? null);
    }

    /** The dead-offer check finds nothing wrong, so the offer stays and the GM sees the error. */
    #[DataProvider('assetGoneErrorProvider')]
    public function testAssetErrorOnALiveOfferKeepsTheProcessorError(string $error): void
    {
        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturn(['success' => false, 'error' => $error]);
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));
        $autoReject = $this->createMock(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->expects($this->once())->method('rejectIfDead')->willReturn(null);
        $autoReject->expects($this->once())->method('rejectAfterFailedAccept')->willReturn(null);
        $autoReject->expects($this->never())->method('sweep');

        $result = $this->buildService(
            [$this->playerRow(101, 'Stars', 'Metros')],
            processor: $processor,
            validator: $validator,
            autoReject: $autoReject,
        )->validateAndExecute(1, 'Metros');

        $this->assertSame(['success' => false, 'error' => $error], $result);
    }

    /** A lost connection or a deadlock says nothing about the offer, so the offer must stay. */
    #[DataProvider('acceptEntryPoints')]
    public function testAThrownFaultKeepsTheOfferAndAsksTheGmToTryAgain(bool $web): void
    {
        $autoReject = $this->createMock(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('rejectIfDead')->willReturn(null);
        $autoReject->expects($this->never())->method('rejectAfterFailedAccept');
        $autoReject->expects($this->never())->method('sweep');
        $service = $this->buildServiceWithProcessor(new \RuntimeException('Deadlock found'), $autoReject);

        $result = $web ? $service->validateAndExecute(1, 'Metros') : $service->executeAuthorizedOffer(1);

        $this->assertSame(['success' => false, 'error' => TradeExecutionService::TRY_AGAIN_ERROR], $result);
    }

    public function testAFaultInsideTheCallOffKeepsTheOfferToo(): void
    {
        $autoReject = self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('rejectIfDead')->willReturn(null);
        $autoReject->method('rejectAfterFailedAccept')->willThrowException(new \RuntimeException('Lock wait timeout'));
        $service = $this->buildServiceWithProcessor(
            ['success' => false, 'error' => TradeProcessorInterface::CASH_NOT_RECORDED_ERROR],
            $autoReject
        );

        $this->assertSame(
            ['success' => false, 'error' => TradeExecutionService::TRY_AGAIN_ERROR],
            $service->validateAndExecute(1, 'Metros')
        );
    }

    public function testAssetErrorOnAnOfferThatEndedReportsTheOfferGone(): void
    {
        $autoReject = self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('rejectIfDead')->willReturn(null);
        $autoReject->method('rejectAfterFailedAccept')->willReturn(null);

        $result = $this->buildServiceWhoseOfferEndsDuringTheAccept(
            ['success' => false, 'error' => TradeProcessorInterface::ASSET_NOT_OWNED_ERROR],
            $autoReject
        )->validateAndExecute(1, 'Metros');

        $this->assertSame(['success' => false, 'error' => TradeProcessorInterface::NO_TRADE_DATA_ERROR], $result);
    }

    public function testAThrownFaultIsLoggedWithItsOffer(): void
    {
        $handler = new TestHandler();
        \Logging\LoggerFactory::forTesting($handler);
        $fault = new \RuntimeException('Deadlock found');
        $autoReject = self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('rejectIfDead')->willReturn(null);

        $this->buildServiceWithProcessor($fault, $autoReject)->validateAndExecute(1, 'Metros');

        $records = $handler->getRecords();
        $this->assertCount(1, $records);
        $this->assertSame('trade', $records[0]->channel);
        $this->assertSame('Trade accept failed on a fault', $records[0]->message);
        $this->assertSame(['offer_id' => 1, 'exception' => $fault], $records[0]->context);
    }

    public function testAFaultAfterTheOfferEndedReportsTheOfferGone(): void
    {
        $autoReject = self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('rejectIfDead')->willReturn(null);

        $result = $this->buildServiceWhoseOfferEndsDuringTheAccept(new \RuntimeException('Deadlock found'), $autoReject)
            ->validateAndExecute(1, 'Metros');

        $this->assertSame(['success' => false, 'error' => TradeProcessorInterface::NO_TRADE_DATA_ERROR], $result);
    }

    /**
     * The offer has its rows until processTrade() runs, and none afterwards.
     *
     * @param \Throwable|array{success: bool, error?: string} $outcome What processTrade() throws or returns
     */
    private function buildServiceWhoseOfferEndsDuringTheAccept(
        \Throwable|array $outcome,
        \Trading\Contracts\TradeAutoRejectServiceInterface $autoReject,
    ): TradeExecutionService {
        $rows = [$this->playerRow(101, 'Stars', 'Metros')];
        $currentRows = $rows;
        $offerRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $offerRepo->method('getTradesByOfferId')->willReturnCallback(
            static function () use (&$currentRows): array {
                return $currentRows;
            }
        );
        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturnCallback(
            static function () use (&$currentRows, $outcome): array {
                $currentRows = [];
                if ($outcome instanceof \Throwable) {
                    throw $outcome;
                }

                return $outcome;
            }
        );
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        return $this->buildService(
            $rows,
            processor: $processor,
            validator: $validator,
            autoReject: $autoReject,
            offerRepo: $offerRepo,
        );
    }

    /** A second accept waits on the lock and then finds the offer gone. */
    #[DataProvider('goneOfferProvider')]
    public function testOfferThatEndedDuringTheAcceptReportsHowItEnded(bool $web, bool $hasNote, string $expected): void
    {
        $autoReject = self::createStub(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('rejectIfDead')->willReturn(null);
        $autoReject->method('hasNote')->willReturn($hasNote);
        $service = $this->buildServiceWithProcessor(
            ['success' => false, 'error' => TradeProcessorInterface::NO_TRADE_DATA_ERROR],
            $autoReject
        );

        $result = $web ? $service->validateAndExecute(1, 'Metros') : $service->executeAuthorizedOffer(1);

        $this->assertSame(['success' => false, 'error' => $expected], $result);
    }

    /** @return array<string, array{bool}> */
    public static function acceptEntryPoints(): array
    {
        return ['web' => [true], 'api and discord' => [false]];
    }

    /** @return array<string, array{bool, bool, string}> */
    public static function goneOfferProvider(): array
    {
        return [
            'web, called off' => [true, true, TradeExecutionService::OFFER_AUTO_REJECTED_ERROR],
            'web, accepted or declined' => [true, false, TradeProcessorInterface::NO_TRADE_DATA_ERROR],
            'api, called off' => [false, true, TradeExecutionService::OFFER_AUTO_REJECTED_ERROR],
            'api, accepted or declined' => [false, false, TradeProcessorInterface::NO_TRADE_DATA_ERROR],
        ];
    }

    /**
     * @param \Throwable|array{success: bool, error?: string} $outcome What processTrade() throws or returns
     */
    private function buildServiceWithProcessor(
        \Throwable|array $outcome,
        \Trading\Contracts\TradeAutoRejectServiceInterface $autoReject,
    ): TradeExecutionService {
        $processor = self::createStub(TradeProcessorInterface::class);
        if ($outcome instanceof \Throwable) {
            $processor->method('processTrade')->willThrowException($outcome);
        } else {
            $processor->method('processTrade')->willReturn($outcome);
        }
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));

        return $this->buildService(
            [$this->playerRow(101, 'Stars', 'Metros')],
            processor: $processor,
            validator: $validator,
            autoReject: $autoReject,
        );
    }

    public function testStaleAcceptOnAnAlreadyRejectedOfferReportsTheNote(): void
    {
        $autoReject = $this->createMock(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('hasNote')->willReturn(true);
        $autoReject->expects($this->never())->method('rejectIfDead');

        $result = $this->buildService([], autoReject: $autoReject)->validateAndExecute(1, 'Metros');

        $this->assertSame(['success' => false, 'error' => TradeExecutionService::OFFER_AUTO_REJECTED_ERROR], $result);
    }

    public function testNonPartyAcceptNeverTriggersAutoReject(): void
    {
        $autoReject = $this->createMock(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->expects($this->never())->method('rejectIfDead');

        $result = $this->buildService([$this->playerRow(101, 'Stars', 'Metros')], autoReject: $autoReject)
            ->validateAndExecute(1, 'Heat');

        $this->assertSame('You are not authorized to act on this trade.', $result['error'] ?? null);
    }

    #[DataProvider('sweepAfterTradeProvider')]
    public function testOnlyACompletedTradeSweepsTheOtherOffers(bool $success, int $sweeps): void
    {
        $processor = self::createStub(TradeProcessorInterface::class);
        $processor->method('processTrade')->willReturn(['success' => $success]);
        $validator = self::createStub(TradeValidatorInterface::class);
        $validator->method('validateSalaryCapsForParties')->willReturn(ValidationResultWithContext::success([]));
        $validator->method('validateRosterLimitsForParties')->willReturn(ValidationResultWithContext::success([]));
        $autoReject = $this->createMock(\Trading\Contracts\TradeAutoRejectServiceInterface::class);
        $autoReject->method('rejectIfDead')->willReturn(null);
        $autoReject->expects($this->exactly($sweeps))->method('sweep');

        $result = $this->buildService(
            [$this->playerRow(101, 'Stars', 'Metros')],
            processor: $processor,
            validator: $validator,
            autoReject: $autoReject,
        )->validateAndExecute(1, 'Metros');

        $this->assertSame($success, $result['success']);
    }

    /**
     * @return array<string, array{bool, int}>
     */
    public static function sweepAfterTradeProvider(): array
    {
        return ['trade completed' => [true, 1], 'trade failed' => [false, 0]];
    }
}
