<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use PHPUnit\Framework\Attributes\Group;
use League\League;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\TradeCapCalculator;
use Trading\TradeOffer;
use Trading\TradeValidator;
use Validation\ValidationError;
use Validation\ValidationResult;
use Validation\ValidationResultWithContext;

/**
 * Pins the offer-time salary-cap totals END-TO-END against the REAL
 * `vw_current_salary` SQL (`SalaryCapRepository`), which unions rostered players
 * with `ibl_cash_considerations` rows, observed through the REAL `TradeOffer`
 * constructor. Also sends forged over-cap offers through `createTradeOffer()`.
 *
 * Unit tests stub the salary repository and `Season`, so the query, the view's
 * contract-year columns and the phase-driven basis switch only run here.
 *
 * Side-effect containment: every case here ends in a rejection, so none reaches
 * the offer insert, the trade transaction or Discord. Seeded rows are never
 * committed, so `DatabaseTestCase::tearDown()`'s `rollback()` discards them.
 *
 * @see \Trading\TradeCapCalculator::calculateSalaryCapData()
 * @see \Repositories\SalaryCapRepository
 */
#[Group('database')]
class TradeOfferCapDataIntegrationTest extends DatabaseTestCase
{
    private const METROS_TID = 1;
    private const OFFERING_FILLER_PID = 200027971;
    private const PARTNER_PLAYER_PID = 200027972;
    private const PARTNER_SALARY = 500;

    /** @var array{userCurrentSeasonCapTotal: int, partnerCurrentSeasonCapTotal: int, userCapSentToPartner: int, partnerCapSentToUser: int}|null */
    private ?array $capturedCapData = null;

    protected function setUp(): void
    {
        parent::setUp();
        $_SERVER['SERVER_NAME'] = 'localhost';
    }

    protected function tearDown(): void
    {
        unset($_SERVER['SERVER_NAME']);
        parent::tearDown();
    }

    /**
     * Seed one cash-consideration row for a team. Only the columns the cap walk
     * reads (`teamid`, `cy`, `salary_yr1..6`) carry meaning; `type`/`label` are
     * given explicit values so the row is realistic.
     */
    private function seedCash(int $teamid, int $cy, int $yr1, int $yr2 = 0): void
    {
        $this->insertRow('ibl_cash_considerations', [
            'teamid' => $teamid,
            'type' => 'cash',
            'label' => 'Cash test',
            'cy' => $cy,
            'cyt' => 1,
            'salary_yr1' => $yr1,
            'salary_yr2' => $yr2,
            'salary_yr3' => 0,
            'salary_yr4' => 0,
            'salary_yr5' => 0,
            'salary_yr6' => 0,
        ]);
    }

    /**
     * Build the REAL TradeOffer (only the validator is a double) for a zero-player,
     * zero-new-cash offer between Metros (user) and Stars (partner), run
     * createTradeOffer(), and return the cap-data array the calculator produced —
     * captured off the validator's validateSalaryCaps() argument.
     *
     * NOTE: \Season\Season is aliased to Tests\WideUnit\Mocks\Season by TestAliasesBootstrap,
     * so new Season($db) never reads the DB. Control the phase via $season->phase.
     *
     * @param \Season\Season|null $season Season to inject (null = default mock, phase 'Regular Season')
     * @return array{userCurrentSeasonCapTotal: int, partnerCurrentSeasonCapTotal: int, userCapSentToPartner: int, partnerCapSentToUser: int}
     */
    private function captureCapData(?\Season\Season $season = null): array
    {
        $validator = $this->createMock(TradeValidator::class);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $validator->expects($this->once())->method('validateSalaryCaps')
            ->with(self::callback(function (array $capData): bool {
                /** @var array{userCurrentSeasonCapTotal: int, partnerCurrentSeasonCapTotal: int, userCapSentToPartner: int, partnerCapSentToUser: int} $capData */
                $this->capturedCapData = $capData;
                return true;
            }))
            ->willReturn(ValidationResultWithContext::fromErrors(
                [new ValidationError('salary_cap', 'characterization stop')],
                ['userPostTradeCapTotal' => 0, 'partnerPostTradeCapTotal' => 0],
            ));

        $offer = new TradeOffer(
            $this->db,
            new \Repositories\TeamIdentityRepository($this->db),
            null, // offerRepository  (real)
            null, // assetRepository  (real)
            null, // cashRepository   (real)
            null, // cashConsiderationRepository (real)
            $season, // null → TradeOffer creates new \Season\Season (aliased mock, phase 'Regular Season')
            $validator,
            salaryCapRepository: $this->salaryRepo(), // real: drives the SQL under test
        );

        $tradeData = [
            'offeringTeam' => 'Metros',
            'listeningTeam' => 'Stars',
            'switchCounter' => 0,
            'fieldsCounter' => 0,
            'check' => [],
            'index' => [],
            'type' => [],
            'contract' => [],
            'userSendsCash' => [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
            'partnerSendsCash' => [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
        ];

        $result = $offer->createTradeOffer($tradeData);

        // The injected validator short-circuits the cap gate — no write, no Discord.
        self::assertFalse($result['success']);
        self::assertNotNull($this->capturedCapData, 'validateSalaryCaps was never reached');

        return $this->capturedCapData;
    }

    private function salaryRepo(): \Repositories\SalaryCapRepository
    {
        return new \Repositories\SalaryCapRepository($this->db);
    }

    /**
     * Regular Season (seed default phase) → advancesContractYears() = false →
     * cy stays 1 → salary_yr1 is the current slot. The 500 cash row moves the
     * user (Metros) total via the real view; Stars does not move.
     */
    public function testCashRecordSalaryIncludedInUserCapTotalRegularSeason(): void
    {
        $userBaseline = $this->salaryRepo()->getTeamTotalSalary('Metros');
        $partnerBaseline = $this->salaryRepo()->getTeamTotalSalary('Stars');
        $this->seedCash(self::METROS_TID, cy: 1, yr1: 500);

        $capData = $this->captureCapData();

        self::assertSame($userBaseline + 500, $capData['userCurrentSeasonCapTotal']);
        self::assertSame($partnerBaseline, $capData['partnerCurrentSeasonCapTotal']);
    }

    /**
     * Playoffs counts as offseason for trade cap math → advancesContractYears() = true
     * → cy 1→2 → salary_yr2 is the current slot. The user total must reflect
     * the next-year amount (350), NOT salary_yr1 (999).
     *
     * NOTE: \Season\Season is aliased to the mock (TestAliasesBootstrap), so we set
     * phase directly on the injected mock instead of via a DB UPDATE.
     */
    public function testCashRecordSalaryUsesNextYearSlotInOffseason(): void
    {
        $season = new \Season\Season($this->db);
        $season->phase = 'Playoffs';

        $baseline = $this->salaryRepo()->getTeamNextYearSalary('Metros');
        $this->seedCash(self::METROS_TID, cy: 1, yr1: 999, yr2: 350);

        $capData = $this->captureCapData($season);

        self::assertSame($baseline + 350, $capData['userCurrentSeasonCapTotal']);
    }

    /**
     * Negative cash-record salary (incoming cash) lowers the cap total.
     */
    public function testNegativeCashRecordSalaryLowersCapTotal(): void
    {
        $baseline = $this->salaryRepo()->getTeamTotalSalary('Metros');
        $this->seedCash(self::METROS_TID, cy: 1, yr1: -200);

        $capData = $this->captureCapData();

        self::assertSame($baseline - 200, $capData['userCurrentSeasonCapTotal']);
    }

    /**
     * A team with no new cash-consideration rows gains nothing (Stars is never seeded).
     */
    public function testNoCashRecordsAddsNothing(): void
    {
        $baseline = $this->salaryRepo()->getTeamTotalSalary('Stars');
        $this->seedCash(self::METROS_TID, cy: 1, yr1: 500);

        $capData = $this->captureCapData();

        self::assertSame($baseline, $capData['partnerCurrentSeasonCapTotal']);
    }

    /** The view already unions cash rows, so the calculator must not add them again. */
    public function testOfferTotalCountsAStoredCashRowOnce(): void
    {
        $baseline = $this->salaryRepo()->getTeamTotalSalary('Metros');
        $this->seedCash(self::METROS_TID, cy: 1, yr1: 500);

        $capData = $this->captureCapData();

        self::assertSame($this->salaryRepo()->getTeamTotalSalary('Metros'), $capData['userCurrentSeasonCapTotal']);
        self::assertSame($baseline + 500, $capData['userCurrentSeasonCapTotal']);
    }

    public function testOverCapOfferWithZeroedContractsIsRejectedInSeason(): void
    {
        $filler = League::HARD_CAP_MAX - $this->salaryRepo()->getTeamTotalSalary('Metros');
        $this->seedOverCapPlayers(offeringYr1: $filler, offeringYr2: $filler);
        self::assertSame(League::HARD_CAP_MAX, $this->salaryRepo()->getTeamTotalSalary('Metros'));

        $this->assertForgedOfferRejected(null);
    }

    public function testOverCapOfferWithZeroedContractsIsRejectedInOffseason(): void
    {
        $filler = League::HARD_CAP_MAX - $this->salaryRepo()->getTeamNextYearSalary('Metros');
        $this->seedOverCapPlayers(offeringYr1: 1, offeringYr2: $filler);
        self::assertSame(League::HARD_CAP_MAX, $this->salaryRepo()->getTeamNextYearSalary('Metros'));

        // The same data is under the cap on the in-season basis, so a rejection proves the basis switched.
        $inSeason = self::createStub(\Season\Season::class);
        $inSeason->method('advancesContractYears')->willReturn(false);
        $validator = new TradeValidator($this->db);
        $calculator = new TradeCapCalculator($this->salaryRepo(), $inSeason, $validator);
        self::assertTrue($validator->validateSalaryCaps($calculator->calculateSalaryCapData($this->forgedTradeData()))->isValid());

        $offseason = self::createStub(\Season\Season::class);
        $offseason->method('advancesContractYears')->willReturn(true);

        $this->assertForgedOfferRejected($offseason);
    }

    /** A signing leaves the player at contract year 0 with the pay in year 1. */
    public function testOverCapOfferByTeamWithContractYearZeroPlayerIsRejectedInSeason(): void
    {
        $filler = League::HARD_CAP_MAX - $this->salaryRepo()->getTeamTotalSalary('Metros');
        $this->seedOverCapPlayers(offeringYr1: $filler, offeringYr2: 0, offeringContractYear: 0);

        $this->assertForgedOfferRejected(null);
    }

    public function testSendingContractYearZeroPlayerCountsHisSalaryInSeason(): void
    {
        $this->seedOverCapPlayers(offeringYr1: 640, offeringYr2: 0, offeringContractYear: 0);
        $tradeData = $this->forgedTradeData();
        $tradeData['switchCounter'] = 1;
        $tradeData['index'] = [0 => (string) self::OFFERING_FILLER_PID];

        $calculator = new TradeCapCalculator(
            $this->salaryRepo(),
            new \Season\Season($this->db),
            new TradeValidator($this->db),
        );
        $capData = $calculator->calculateSalaryCapData($tradeData);

        self::assertSame(640, $capData['userCapSentToPartner']);
        self::assertSame(0, $capData['partnerCapSentToUser']);
    }

    /** One Metros player carrying the team to the hard cap, and one Stars player to ask for. */
    private function seedOverCapPlayers(int $offeringYr1, int $offeringYr2, int $offeringContractYear = 1): void
    {
        $partnerTid = (new \Repositories\TeamIdentityRepository($this->db))->getTidFromTeamname('Stars');
        self::assertNotNull($partnerTid);

        $this->insertTestPlayer(self::OFFERING_FILLER_PID, 'Cap Filler', [
            'teamid' => self::METROS_TID,
            'cy' => $offeringContractYear,
            'salary_yr1' => $offeringYr1,
            'salary_yr2' => $offeringYr2,
        ]);
        $this->insertTestPlayer(self::PARTNER_PLAYER_PID, 'Cap Target', [
            'teamid' => $partnerTid,
            'salary_yr1' => self::PARTNER_SALARY,
            'salary_yr2' => self::PARTNER_SALARY,
        ]);
    }

    /**
     * Metros asks for the Stars player, sends nothing back, and posts a contract of '0'.
     *
     * @return array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>}
     */
    private function forgedTradeData(): array
    {
        return [
            'offeringTeam' => 'Metros',
            'listeningTeam' => 'Stars',
            'switchCounter' => 0,
            'fieldsCounter' => 1,
            'check' => [0 => 'on'],
            'index' => [0 => (string) self::PARTNER_PLAYER_PID],
            'type' => [0 => '1'],
            'contract' => [0 => '0'],
            'userSendsCash' => [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
            'partnerSendsCash' => [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0, 6 => 0],
        ];
    }

    private function assertForgedOfferRejected(?\Season\Season $season): void
    {
        $offersBefore = $this->countOffers();
        $offer = new TradeOffer(
            $this->db,
            new \Repositories\TeamIdentityRepository($this->db),
            season: $season,
            salaryCapRepository: $this->salaryRepo(),
        );

        $result = $offer->createTradeOffer($this->forgedTradeData());

        self::assertFalse($result['success']);
        self::assertArrayHasKey('capData', $result);
        self::assertFalse($result['capData']['valid']);
        self::assertSame($offersBefore, $this->countOffers());
    }

    private function countOffers(): int
    {
        $result = $this->db->query('SELECT COUNT(*) AS total FROM ibl_trade_offers');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);

        return (int) $row['total'];
    }
}
