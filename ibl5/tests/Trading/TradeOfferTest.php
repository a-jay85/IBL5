<?php

declare(strict_types=1);

namespace Tests\Trading;

use Repositories\Contracts\SalaryCapRepositoryInterface;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Tests\WideUnit\Mocks\MockDatabase;
use Trading\CashTransactionHandler;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\BuyoutLedgerRepositoryInterface;
use Trading\TradeItemType;
use Trading\TradeOffer;
use Trading\TradeValidator;
use League\JsbConstants;
use Season\Season;
use Discord\Discord;
use Validation\ValidationError;
use Validation\ValidationResult;
use Validation\ValidationResultWithContext;

/**
 * @covers \Trading\TradeOffer
 */
class TradeOfferTest extends TestCase
{
    /**
     * Create a TradeOffer with injected test doubles via anonymous subclass.
     */
    private function makeTradeOffer(
        TradeOfferRepositoryInterface $offerRepository,
        TradeAssetRepositoryInterface $assetRepository,
        TradeValidator $validator,
        CashTransactionHandler $cashHandler,
        \Repositories\Contracts\TeamIdentityRepositoryInterface $commonRepo,
        Season $season,
        ?Discord $discord = null,
        ?TradeCashRepositoryInterface $cashRepo = null,
        ?BuyoutLedgerRepositoryInterface $cashConsiderationRepo = null,
    ): TradeOffer {
        $cashRepoStub = $cashRepo ?? self::createStub(TradeCashRepositoryInterface::class);
        $cashConsiderationRepoStub = $cashConsiderationRepo ?? self::createStub(BuyoutLedgerRepositoryInterface::class);

        $salaryCapRepoStub = self::createStub(SalaryCapRepositoryInterface::class);

        return new class ($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, $discord, $cashRepoStub, $cashConsiderationRepoStub, $salaryCapRepoStub) extends TradeOffer {
            // @phpstan-ignore constructor.missingParentCall (intentional: TradeOffer's real constructor wires concrete Season/TradeValidator/CashTransactionHandler/Discord against a live DB; this double skips it to inject test stubs directly)
            public function __construct(
                TradeOfferRepositoryInterface $offerRepository,
                TradeAssetRepositoryInterface $assetRepository,
                TradeValidator $validator,
                CashTransactionHandler $cashHandler,
                \Repositories\Contracts\TeamIdentityRepositoryInterface $commonRepo,
                Season $season,
                ?Discord $discord,
                TradeCashRepositoryInterface $cashRepo,
                BuyoutLedgerRepositoryInterface $cashConsiderationRepo,
                SalaryCapRepositoryInterface $salaryCapRepo,
            ) {
                // Skip parent constructor — inject directly
                $this->db = new MockDatabase();
                $this->offerRepository = $offerRepository;
                $this->assetRepository = $assetRepository;
                $this->cashRepository = $cashRepo;
                $this->cashConsiderationRepository = $cashConsiderationRepo;
                $this->commonRepository = $commonRepo;
                $this->season = $season;
                $this->cashHandler = $cashHandler;
                $this->validator = $validator;
                $this->salaryCapRepository = $salaryCapRepo;
                $this->discord = $discord;
                $this->logger = \Logging\LoggerFactory::getChannel('trade');
            }
        };
    }

    /**
     * Build minimal valid trade data.
     *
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
     * One checked offering-side player, so the offer has something to save.
     *
     * @return array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>}
     */
    private function makeOnePlayerTradeData(): array
    {
        $tradeData = $this->makeTradeData(1, 1);
        $tradeData['check'] = [0 => 'on'];
        $tradeData['type'] = [0 => '1'];
        $tradeData['index'] = [0 => '100'];
        $tradeData['contract'] = [0 => '500'];

        return $tradeData;
    }

    /**
     * @return array{TradeOfferRepositoryInterface&\PHPUnit\Framework\MockObject\MockObject, TradeAssetRepositoryInterface&\PHPUnit\Framework\MockObject\Stub, TradeValidator&\PHPUnit\Framework\MockObject\Stub, CashTransactionHandler&\PHPUnit\Framework\MockObject\Stub, \Repositories\Contracts\TeamIdentityRepositoryInterface&\PHPUnit\Framework\MockObject\Stub, Season&\PHPUnit\Framework\MockObject\Stub}
     */
    private function makeStubs(): array
    {
        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $assetRepository = self::createStub(TradeAssetRepositoryInterface::class);
        $validator = self::createStub(TradeValidator::class);
        $cashHandler = self::createStub(CashTransactionHandler::class);
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $season = self::createStub(Season::class);

        return [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season];
    }

    // ── Cash validation ──────────────────────────────────────────

    public function testCreateTradeOfferFailsWhenCashValidationRejects(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::failure('Cash too low'));

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season);
        $result = $offer->createTradeOffer($this->makeTradeData());

        $this->assertFalse($result['success']);
        $this->assertSame('Cash too low', $result['error']);
    }

    public function testCreateTradeOfferPassesCashValidation(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCaps')->willReturn(self::capResult(['Over hard cap'], 999999, 0));
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season);
        $result = $offer->createTradeOffer($this->makeTradeData());

        // Cash validation passed, but salary cap failed
        $this->assertFalse($result['success']);
        $this->assertArrayHasKey('errors', $result);
    }

    // ── Salary cap ───────────────────────────────────────────────

    public function testCreateTradeOfferFailsOnCapExceeded(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCaps')->willReturn(self::capResult(['Over hard cap'], 999999, 0));
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season);
        $result = $offer->createTradeOffer($this->makeTradeData());

        $this->assertFalse($result['success']);
        $this->assertArrayHasKey('capData', $result);
    }

    public function testCreateTradeOfferIncludesCapDataOnFailure(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $capResult = self::capResult(['Over hard cap'], 150000, 0);
        $validator->method('validateSalaryCaps')->willReturn($capResult);
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season);
        $result = $offer->createTradeOffer($this->makeTradeData());

        $this->assertFalse($result['success']);
        $this->assertSame(['valid' => false, 'errors' => ['Over hard cap'], 'userPostTradeCapTotal' => 150000, 'partnerPostTradeCapTotal' => 0], $result['capData']);
        $this->assertSame(['Over hard cap'], $result['errors']);
    }

    public function testCreateTradeOfferReturnsValidatorCashErrorVerbatim(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::failure('Cash too low'));
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season);
        $result = $offer->createTradeOffer($this->makeTradeData());

        $this->assertSame(['success' => false, 'error' => 'Cash too low'], $result);
    }

    public function testCreateTradeOfferRosterFailureOmitsCapData(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCaps')->willReturn(self::capResult([], 0, 0));
        $validator->method('validateRosterLimits')->willReturn(ValidationResult::failures(['Roster over 15']));
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season);
        $result = $offer->createTradeOffer($this->makeTradeData());

        $this->assertSame(['success' => false, 'errors' => ['Roster over 15']], $result);
        $this->assertArrayNotHasKey('capData', $result);
    }

    // ── Roster limits ────────────────────────────────────────────

    public function testCreateTradeOfferFailsOnRosterLimit(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCaps')->willReturn(self::capResult([], 50000, 50000));
        $validator->method('validateRosterLimits')->willReturn(ValidationResult::failures(['Over roster limit']));
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season);
        $result = $offer->createTradeOffer($this->makeTradeData());

        $this->assertFalse($result['success']);
        $this->assertSame(['Over roster limit'], $result['errors']);
    }

    /**
     * @return array<string, array{int, int, array<int, string|null>, array<int, string>, array<int, string>, int}>
     */
    public static function rowsNamingNoRealAsset(): array
    {
        return [
            'pick 0' => [1, 1, [0 => 'on'], [0 => '0'], [0 => '0'], 0],
            'no index and no type posted' => [1, 1, [0 => 'on'], [], [], 0],
            'player 0' => [1, 1, [0 => 'on'], [0 => '0'], [0 => '1'], 0],
            'bad row on the listening side' => [0, 1, [0 => 'on'], [0 => '0'], [0 => '0'], 0],
            'missing pick beside a real player' => [2, 2, [0 => 'on', 1 => 'on'], [0 => '100', 1 => '999'], [0 => '1', 1 => '0'], 0],
            'pick 0 beside cash' => [1, 1, [0 => 'on'], [0 => '0'], [0 => '0'], 100],
        ];
    }

    /**
     * @param array<int, string|null> $check
     * @param array<int, string> $index
     * @param array<int, string> $type
     */
    #[DataProvider('rowsNamingNoRealAsset')]
    public function testRefusesCheckedRowThatNamesNoRealAsset(
        int $switchCounter,
        int $fieldsCounter,
        array $check,
        array $index,
        array $type,
        int $cashSent,
    ): void {
        $tradeData = $this->makeTradeData($switchCounter, $fieldsCounter);
        $tradeData['check'] = $check;
        $tradeData['index'] = $index;
        $tradeData['type'] = $type;
        $tradeData['userSendsCash'][1] = $cashSent;

        $this->assertRefusedForMissingAsset($tradeData, $this->assetsKnownOnlyById(), $cashSent > 0);
    }

    /** @return array<string, array{string}> */
    public static function unknownItemTypes(): array
    {
        return ['two' => ['2'], 'negative' => ['-1'], 'empty' => ['']];
    }

    #[DataProvider('unknownItemTypes')]
    public function testRefusesCheckedRowWithUnknownItemType(string $type): void
    {
        $tradeData = $this->makeOnePlayerTradeData();
        $tradeData['type'] = [0 => $type];

        $this->assertRefusedForMissingAsset($tradeData, $this->assetsForEveryId(), false);
    }

    /** @return array<string, array{string}> */
    public static function itemTypesThatOnlyCastToARealOne(): array
    {
        return ['leading zero' => ['01'], 'trailing letter' => ['1x'], 'leading space' => [' 1'], 'cash' => ['cash']];
    }

    #[DataProvider('itemTypesThatOnlyCastToARealOne')]
    public function testRefusesItemTypeThatOnlyCastsToARealOne(string $type): void
    {
        $tradeData = $this->makeOnePlayerTradeData();
        $tradeData['type'] = [0 => $type];

        $this->assertRefusedForMissingAsset($tradeData, $this->assetsForEveryId(), false);
    }

    public function testSavesOfferWhenEveryCheckedRowIsReal(): void
    {
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['index'] = [0 => '100', 1 => '200'];
        $tradeData['type'] = [0 => '1', 1 => '0'];
        $tradeData['contract'] = [0 => '500', 1 => '0'];

        $saved = [];
        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);
        $offerRepository->expects($this->exactly(2))->method('insertTradeItem')->willReturnCallback(
            static function (int $offerId, int $itemId, TradeItemType $type) use (&$saved): int {
                $saved[] = [$itemId, $type];
                return 1;
            }
        );

        $result = $this->makePassingOffer($offerRepository, $this->assetsKnownOnlyById(), false)
            ->createTradeOffer($tradeData);

        $this->assertTrue($result['success']);
        $this->assertSame([[100, TradeItemType::Player], [200, TradeItemType::DraftPick]], $saved);
        $this->assertSame(
            'The Lakers send PG Real Player to the Celtics.<br>'
                . 'The Celtics send the Kings 2032 Round 1 draft pick to the Lakers.<br>',
            $result['tradeText']
        );
    }

    public function testIgnoresUncheckedAndOutOfRangeRows(): void
    {
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['check'] = [0 => 'on', 1 => null, 5 => 'on'];
        $tradeData['index'] = [0 => '100', 1 => '0', 5 => '0'];
        $tradeData['type'] = [0 => '1', 1 => '1', 5 => '1'];

        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);
        $offerRepository->expects($this->once())->method('insertTradeItem')->willReturn(1);

        $result = $this->makePassingOffer($offerRepository, $this->assetsKnownOnlyById(), false)
            ->createTradeOffer($tradeData);

        $this->assertTrue($result['success']);
    }

    /** @return array<string, array{int, array<int, string>, array<int, string>}> */
    public static function sameAssetTwiceOnOneSide(): array
    {
        return [
            'offering side player' => [2, [0 => '100', 1 => '100'], [0 => '1', 1 => '1']],
            'listening side player' => [0, [0 => '100', 1 => '100'], [0 => '1', 1 => '1']],
            'offering side pick' => [2, [0 => '100', 1 => '100'], [0 => '0', 1 => '0']],
            'same id spelled two ways' => [2, [0 => '100', 1 => '0100'], [0 => '1', 1 => '1']],
        ];
    }

    /**
     * @param array<int, string> $index
     * @param array<int, string> $type
     */
    #[DataProvider('sameAssetTwiceOnOneSide')]
    public function testRefusesTheSameAssetCheckedTwiceOnOneSide(int $switchCounter, array $index, array $type): void
    {
        $tradeData = $this->makeTradeData($switchCounter, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['index'] = $index;
        $tradeData['type'] = $type;

        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $offerRepository->expects($this->never())->method('insertTradeItem');

        // Both rows sit on one side, so that side's team owns the asset.
        $owner = $switchCounter === 0 ? 2 : 1;
        $result = $this->makePassingOffer($offerRepository, $this->assetsForEveryId($owner), false)
            ->createTradeOffer($tradeData);

        $this->assertSame(['success' => false, 'error' => TradeOffer::REPEATED_ASSET_ERROR], $result);
    }

    /** @return array<string, array{array<int, string>, array<int, string>}> */
    public static function differentAssets(): array
    {
        return [
            'two players' => [[0 => '100', 1 => '200'], [0 => '1', 1 => '1']],
            'a pick and a player with the same id' => [[0 => '100', 1 => '100'], [0 => '0', 1 => '1']],
        ];
    }

    /** @return array<string, array{string, string}> */
    public static function assetRefusalMessages(): array
    {
        return [
            'missing asset' => [TradeOffer::MISSING_ASSET_ERROR, 'is not a real player or draft pick.'],
            'unowned asset' => [TradeOffer::UNOWNED_ASSET_ERROR, 'no longer belongs to the team sending it, or the player is on waivers or has retired.'],
            'repeated asset' => [TradeOffer::REPEATED_ASSET_ERROR, 'is checked more than once.'],
        ];
    }

    /** The trade form is already fresh when the GM reads these, so none asks for a reload. */
    #[DataProvider('assetRefusalMessages')]
    public function testAssetRefusalPutsTheNextStepOnItsOwnLine(string $message, string $reasonEnd): void
    {
        $lines = explode("\n", $message);

        $this->assertCount(2, $lines);
        $this->assertStringEndsWith($reasonEnd, $lines[0]);
        $this->assertSame('Check your players and picks, then send the offer again.', $lines[1]);
    }

    /**
     * @param array<int, string> $index
     * @param array<int, string> $type
     */
    #[DataProvider('differentAssets')]
    public function testSavesDifferentAssetsFromOneSide(array $index, array $type): void
    {
        $this->assertSavesTwoRows($index, $type);
    }

    /** Only one team can hold the player, so the other side's row is refused as not theirs. */
    public function testRefusesTheSamePlayerCheckedOnBothSides(): void
    {
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['index'] = [0 => '100', 1 => '100'];
        $tradeData['type'] = [0 => '1', 1 => '1'];

        $this->assertOwnershipRefusal($tradeData, [100 => $this->playerRow(1)]);
    }

    /**
     * @param array<int, string> $index
     * @param array<int, string> $type
     */
    private function assertSavesTwoRows(array $index, array $type): void
    {
        $tradeData = $this->makeTradeData(2, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['index'] = $index;
        $tradeData['type'] = $type;

        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);
        $offerRepository->expects($this->exactly(2))->method('insertTradeItem')->willReturn(1);

        $result = $this->makePassingOffer($offerRepository, $this->assetsForEveryId(), false)
            ->createTradeOffer($tradeData);

        $this->assertTrue($result['success']);
    }

    public function testCashOnlyOfferSkipsTheAssetLookup(): void
    {
        $tradeData = $this->makeTradeData(1, 1);
        $tradeData['userSendsCash'][1] = 100;

        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);
        $assetRepository = $this->createMock(TradeAssetRepositoryInterface::class);
        $assetRepository->expects($this->never())->method('getPlayerById');
        $assetRepository->expects($this->never())->method('getDraftPickById');

        $result = $this->makePassingOffer($offerRepository, $assetRepository, true)->createTradeOffer($tradeData);

        $this->assertTrue($result['success']);
    }

    /**
     * @param array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>} $tradeData
     */
    private function assertRefusedForMissingAsset(array $tradeData, TradeAssetRepositoryInterface $assetRepository, bool $hasCash): void
    {
        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $offerRepository->expects($this->never())->method('insertTradeItem');

        $result = $this->makePassingOffer($offerRepository, $assetRepository, $hasCash)->createTradeOffer($tradeData);

        $this->assertSame(['success' => false, 'error' => TradeOffer::MISSING_ASSET_ERROR], $result);
    }

    /** An offer whose cash, salary cap and roster checks all pass. */
    private function makePassingOffer(
        TradeOfferRepositoryInterface $offerRepository,
        TradeAssetRepositoryInterface $assetRepository,
        bool $hasCash,
    ): TradeOffer {
        $validator = self::createStub(TradeValidator::class);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCaps')->willReturn(self::capResult([], 50000, 50000));
        $validator->method('validateRosterLimits')->willReturn(ValidationResult::success());
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $cashHandler = self::createStub(CashTransactionHandler::class);
        $cashHandler->method('hasCashInTrade')->willReturnCallback(
            static fn (array $amounts): bool => $hasCash && array_sum($amounts) > 0
        );
        $cashHandler->method('insertCashTradeData')->willReturn(true);
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $commonRepo->method('getTidFromTeamname')->willReturnCallback(
            static fn (string $name): ?int => match ($name) {
                'Lakers' => 1,
                'Celtics' => 2,
                default => null,
            }
        );

        return $this->makeTradeOffer(
            $offerRepository,
            $assetRepository,
            $validator,
            $cashHandler,
            $commonRepo,
            self::createStub(Season::class),
        );
    }

    /** Player 100 and pick 200 exist. Every other id is missing from both lookups. */
    private function assetsKnownOnlyById(): TradeAssetRepositoryInterface
    {
        $assetRepository = self::createStub(TradeAssetRepositoryInterface::class);
        $assetRepository->method('getPlayerById')->willReturnCallback(
            static fn (int $pid): ?array => $pid === 100
                ? ['name' => 'Real Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1, 'retired' => 0]
                : null
        );
        $assetRepository->method('getDraftPickById')->willReturnCallback(
            static fn (int $pickId): ?array => $pickId === 200
                ? ['teampick' => 'Kings', 'year' => '2032', 'round' => '1', 'notes' => null, 'owner_teamid' => 2]
                : null
        );

        return $assetRepository;
    }

    /** Both lookups find a row, so only the posted type can cause a refusal. */
    private function assetsForEveryId(int $owner = 1): TradeAssetRepositoryInterface
    {
        $assetRepository = self::createStub(TradeAssetRepositoryInterface::class);
        $assetRepository->method('getPlayerById')->willReturn($this->playerRow($owner));
        $assetRepository->method('getDraftPickById')->willReturn($this->pickRow($owner));

        return $assetRepository;
    }

    public function testCreateTradeOfferCountsUserPlayersSent(): void
    {
        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $assetRepository = self::createStub(TradeAssetRepositoryInterface::class);
        $validator = $this->createMock(TradeValidator::class);
        $cashHandler = self::createStub(CashTransactionHandler::class);
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $season = self::createStub(Season::class);

        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);
        $validator->expects($this->once())->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->expects($this->once())->method('validateSalaryCaps')->willReturn(self::capResult([], 50000, 50000));
        $validator->expects($this->once())->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        // 2 user players checked, 1 partner player
        $tradeData = $this->makeTradeData(2, 3);
        $tradeData['check'] = [0 => 'on', 1 => 'on', 2 => 'on'];
        $tradeData['type'] = [0 => '1', 1 => '1', 2 => '1'];
        $tradeData['index'] = [0 => '100', 1 => '200', 2 => '300'];
        $tradeData['contract'] = [0 => '500', 1 => '600', 2 => '700'];

        $validator->expects($this->once())->method('validateRosterLimits')
            ->with(
                self::anything(),
                self::anything(),
                2, // 2 user players sent (indices 0,1 < switchCounter=2)
                1, // 1 partner player sent (index 2 >= switchCounter=2)
            )
            ->willReturn(ValidationResult::success());

        $offerRepository->method('insertTradeItem')->willReturn(1);
        $assetRepository->method('getDraftPickById')->willReturn(null);
        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1, 'retired' => 0]);

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, null);
        $result = $offer->createTradeOffer($tradeData);

        $this->assertTrue($result['success']);
    }

    // ── Insertion / happy path ────────────────────────────────────

    public function testCreateTradeOfferCallsGenerateTradeOfferId(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(42);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCaps')->willReturn(self::capResult([], 50000, 50000));
        $validator->method('validateRosterLimits')->willReturn(ValidationResult::success());
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1, 'retired' => 0]);
        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, null);
        $result = $offer->createTradeOffer($this->makeOnePlayerTradeData());

        $this->assertTrue($result['success']);
        $this->assertSame(42, $result['tradeOfferId']);
    }

    public function testCreateTradeOfferReturnsSuccessOnHappyPath(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCaps')->willReturn(self::capResult([], 50000, 50000));
        $validator->method('validateRosterLimits')->willReturn(ValidationResult::success());
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1, 'retired' => 0]);
        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, null);
        $result = $offer->createTradeOffer($this->makeOnePlayerTradeData());

        $this->assertTrue($result['success']);
        $this->assertArrayHasKey('tradeText', $result);
        $this->assertArrayHasKey('tradeOfferId', $result);
    }

    public function testCreateTradeOfferCallsInsertTradeItemPerCheckedItem(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCaps')->willReturn(self::capResult([], 50000, 50000));
        $validator->method('validateRosterLimits')->willReturn(ValidationResult::success());
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        // 2 checked items
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['type'] = [0 => '1', 1 => '1'];
        $tradeData['index'] = [0 => '100', 1 => '200'];
        $tradeData['contract'] = [0 => '500', 1 => '600'];

        $offerRepository->expects($this->exactly(2))->method('insertTradeItem')->willReturn(1);
        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1, 'retired' => 0]);

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, null);
        $result = $offer->createTradeOffer($tradeData);

        $this->assertTrue($result['success']);
    }

    // ── Asset ownership ──────────────────────────────────────────

    public function testOfferWithAnotherTeamsPlayerIsRefused(): void
    {
        $this->assertOwnershipRefusal($this->makeOnePlayerTradeData(), [100 => $this->playerRow(2)]);
    }

    public function testOfferWithAnotherTeamsPickIsRefused(): void
    {
        $tradeData = $this->makeOnePlayerTradeData();
        $tradeData['type'] = [0 => '0'];
        $tradeData['index'] = [0 => '200'];

        $this->assertOwnershipRefusal($tradeData, [], [200 => $this->pickRow(2)]);
    }

    public function testOfferWithAWaivedPlayerIsRefused(): void
    {
        $this->assertOwnershipRefusal(
            $this->makeOnePlayerTradeData(),
            [100 => $this->playerRow(1, JsbConstants::WAIVERS_ORDINAL + 1)],
        );
    }

    public function testPlayerAtTheWaiversOrdinalIsSaved(): void
    {
        $this->assertOfferIsSaved(
            $this->makeOnePlayerTradeData(),
            [100 => $this->playerRow(1, JsbConstants::WAIVERS_ORDINAL)],
        );
    }

    public function testPlayerWithoutAnOrdinalIsSaved(): void
    {
        $this->assertOfferIsSaved($this->makeOnePlayerTradeData(), [100 => $this->playerRow(1, null)]);
    }

    public function testOfferWithARetiredPlayerIsRefused(): void
    {
        $this->assertOwnershipRefusal($this->makeOnePlayerTradeData(), [100 => $this->playerRow(1, retired: 1)]);
    }

    public function testListeningSideAssetMustBelongToTheListeningTeam(): void
    {
        $tradeData = $this->makeTradeData(0, 1);
        $tradeData['check'] = [0 => 'on'];
        $tradeData['type'] = [0 => '1'];
        $tradeData['index'] = [0 => '100'];

        $this->assertOwnershipRefusal($tradeData, [100 => $this->playerRow(1)]);
    }

    public function testUnknownOfferingTeamCannotSendAFreeAgent(): void
    {
        $tradeData = $this->makeOnePlayerTradeData();
        $tradeData['offeringTeam'] = 'Nobody';

        $this->assertOwnershipRefusal($tradeData, [100 => $this->playerRow(0)]);
    }

    public function testOfferToAnUnknownTeamIsRefused(): void
    {
        $tradeData = $this->makeOnePlayerTradeData();
        $tradeData['listeningTeam'] = 'Nobody';

        $this->assertOwnershipRefusal($tradeData, [100 => $this->playerRow(1)]);
    }

    public function testOneUnownedRowRefusesTheWholeOffer(): void
    {
        $tradeData = $this->makeTradeData(2, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['type'] = [0 => '1', 1 => '1'];
        $tradeData['index'] = [0 => '100', 1 => '101'];

        $this->assertOwnershipRefusal($tradeData, [100 => $this->playerRow(1), 101 => $this->playerRow(2)]);
    }

    public function testOwnedPlayerAndPickOnBothSidesAreSaved(): void
    {
        $tradeData = $this->makeTradeData(2, 4);
        $tradeData['check'] = [0 => 'on', 1 => 'on', 2 => 'on', 3 => 'on'];
        $tradeData['type'] = [0 => '1', 1 => '0', 2 => '1', 3 => '0'];
        $tradeData['index'] = [0 => '100', 1 => '200', 2 => '101', 3 => '201'];

        $this->assertOfferIsSaved(
            $tradeData,
            [100 => $this->playerRow(1), 101 => $this->playerRow(2)],
            [200 => $this->pickRow(1), 201 => $this->pickRow(2)],
        );
    }

    public function testMissingAssetKeepsItsOwnError(): void
    {
        $tradeData = $this->makeTradeData(2, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['type'] = [0 => '1', 1 => '1'];
        $tradeData['index'] = [0 => '100', 1 => '999'];

        $this->assertRefusedForMissingAsset($tradeData, $this->assetsHolding([100 => $this->playerRow(1)]), false);
    }

    /** @return array{name: string, pos: string, teamid: int, ordinal: int|null, retired: int} */
    private function playerRow(int $teamId, ?int $ordinal = 1, int $retired = 0): array
    {
        return ['name' => 'Player', 'pos' => 'PG', 'teamid' => $teamId, 'ordinal' => $ordinal, 'retired' => $retired];
    }

    /** @return array{teampick: string, year: string, round: string, notes: null, owner_teamid: int} */
    private function pickRow(int $ownerTeamId): array
    {
        return ['teampick' => 'Kings', 'year' => '2032', 'round' => '1', 'notes' => null, 'owner_teamid' => $ownerTeamId];
    }

    /**
     * @param array<int, array{name: string, pos: string, teamid: int, ordinal: int|null, retired: int}> $players
     * @param array<int, array{teampick: string, year: string, round: string, notes: null, owner_teamid: int}> $picks
     */
    private function assetsHolding(array $players, array $picks = []): TradeAssetRepositoryInterface
    {
        $assetRepository = self::createStub(TradeAssetRepositoryInterface::class);
        $assetRepository->method('getPlayerById')->willReturnCallback(
            static fn (int $pid): ?array => $players[$pid] ?? null
        );
        $assetRepository->method('getDraftPickById')->willReturnCallback(
            static fn (int $pickId): ?array => $picks[$pickId] ?? null
        );

        return $assetRepository;
    }

    /**
     * Lakers are team 1, Celtics team 2, and every other name is unknown.
     *
     * @param array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>} $tradeData
     * @param array<int, array{name: string, pos: string, teamid: int, ordinal: int|null, retired: int}> $players
     * @param array<int, array{teampick: string, year: string, round: string, notes: null, owner_teamid: int}> $picks
     */
    private function assertOwnershipRefusal(array $tradeData, array $players, array $picks = []): void
    {
        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');

        $result = $this->makePassingOffer($offerRepository, $this->assetsHolding($players, $picks), false)
            ->createTradeOffer($tradeData);

        $this->assertFalse($result['success']);
        $this->assertSame(TradeOffer::UNOWNED_ASSET_ERROR, $result['error'] ?? null);
    }

    /**
     * @param array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>} $tradeData
     * @param array<int, array{name: string, pos: string, teamid: int, ordinal: int|null, retired: int}> $players
     * @param array<int, array{teampick: string, year: string, round: string, notes: null, owner_teamid: int}> $picks
     */
    private function assertOfferIsSaved(array $tradeData, array $players, array $picks = []): void
    {
        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);

        $result = $this->makePassingOffer($offerRepository, $this->assetsHolding($players, $picks), false)
            ->createTradeOffer($tradeData);

        $this->assertTrue($result['success']);
    }

    // ── Special cases ────────────────────────────────────────────

    public function testCreateTradeOfferDoesNotNotifyOnFailure(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->never())->method('generateNextTradeOfferId');
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::failure('Cash too low'));

        // Discord should never be called
        $discord = $this->createMock(Discord::class);
        $discord->expects($this->never())->method(self::anything());

        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, $discord);
        $result = $offer->createTradeOffer($this->makeTradeData());

        $this->assertFalse($result['success']);
    }

    public function testCreateTradeOfferSelfTradeZeroesCapSent(): void
    {
        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $assetRepository = self::createStub(TradeAssetRepositoryInterface::class);
        $validator = $this->createMock(TradeValidator::class);
        $cashHandler = self::createStub(CashTransactionHandler::class);
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $season = self::createStub(Season::class);

        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);
        $validator->expects($this->once())->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->expects($this->once())->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);

        // Cap validation: for self-trade, sent amounts should be zeroed
        $validator->expects($this->once())->method('validateSalaryCaps')
            ->with(self::callback(static function (array $capData): bool {
                return $capData['userCapSentToPartner'] === 0
                    && $capData['partnerCapSentToUser'] === 0;
            }))
            ->willReturn(self::capResult([], 50000, 50000));
        $validator->expects($this->once())->method('validateRosterLimits')->willReturn(ValidationResult::success());
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        // Self-trade: same team on both sides
        $tradeData = $this->makeOnePlayerTradeData();
        $tradeData['offeringTeam'] = 'Lakers';
        $tradeData['listeningTeam'] = 'Lakers';

        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1, 'retired' => 0]);
        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, null);
        $result = $offer->createTradeOffer($tradeData);

        $this->assertTrue($result['success']);
    }

    // ── Constructor injection (real ctor, no anonymous subclass) ──

    /**
     * The real constructor accepts every collaborator as an injected double and
     * wires them in place of its internal `new`s — provable without a live DB.
     */
    public function testConstructableWithInjectedCollaborators(): void
    {
        $offerRepository = $this->createMock(TradeOfferRepositoryInterface::class);
        $offerRepository->expects($this->never())
            ->method('generateNextTradeOfferId');

        $assetRepository = self::createStub(TradeAssetRepositoryInterface::class);
        $cashRepository = self::createStub(TradeCashRepositoryInterface::class);
        $cashConsiderationRepository = self::createStub(BuyoutLedgerRepositoryInterface::class);
        $season = self::createStub(Season::class);
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);

        // Injected validator short-circuits createTradeOffer, proving it is the
        // collaborator actually consulted (not an internally-constructed one).
        $validator = self::createStub(TradeValidator::class);
        $validator->method('validateMinimumCashAmounts')
            ->willReturn(ValidationResult::failure('injected validator reached'));

        $offer = new TradeOffer(
            new MockDatabase(),
            $commonRepo,
            $offerRepository,
            $assetRepository,
            $cashRepository,
            $cashConsiderationRepository,
            $season,
            $validator,
        );

        $result = $offer->createTradeOffer($this->makeTradeData());

        $this->assertFalse($result['success']);
        $this->assertSame('injected validator reached', $result['error']);
    }

    public function testCreateTradeOfferNullDiscordSkipsNotification(): void
    {
        [$offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season] = $this->makeStubs();

        $offerRepository->expects($this->once())->method('generateNextTradeOfferId')->willReturn(1);
        $validator->method('validateMinimumCashAmounts')->willReturn(ValidationResult::success());
        $validator->method('validateSalaryCaps')->willReturn(self::capResult([], 50000, 50000));
        $validator->method('validateRosterLimits')->willReturn(ValidationResult::success());
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn([
            'cashSentToThem' => 0,
            'cashSentToMe' => 0,
        ]);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashHandler->method('hasCashInTrade')->willReturn(false);

        // Null discord — should not throw
        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1, 'retired' => 0]);
        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, null);
        $result = $offer->createTradeOffer($this->makeOnePlayerTradeData());

        $this->assertTrue($result['success']);
    }

    // ── Cap pins through TradeOffer's default calculator ─────────

    /**
     * Cap-pin subject: team totals by name, player salaries by id, in-season or
     * offseason, and caller-supplied new cash.
     *
     * @param array<string, int> $teamTotals
     * @param array<int, int> $salaries
     * @param array{cashSentToThem: int, cashSentToMe: int} $cashConsiderations
     */
    private function makeCapPinSubject(
        array $teamTotals = [],
        array $salaries = [],
        bool $advances = false,
        array $cashConsiderations = ['cashSentToThem' => 0, 'cashSentToMe' => 0],
    ): TradeOfferCapPinDouble {
        $salaryCapRepo = self::createStub(SalaryCapRepositoryInterface::class);
        $total = static fn (string $team): int => $teamTotals[$team] ?? 0;
        $salary = static fn (int $pid): int => $salaries[$pid] ?? 0;
        $salaryCapRepo->method($advances ? 'getTeamNextYearSalary' : 'getTeamTotalSalary')->willReturnCallback($total);
        $salaryCapRepo->method($advances ? 'getPlayerNextYearSalary' : 'getPlayerCurrentSalary')->willReturnCallback($salary);
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn($advances);
        $validator = self::createStub(TradeValidator::class);
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn($cashConsiderations);

        return new TradeOfferCapPinDouble($salaryCapRepo, $season, $validator);
    }

    public function testCapPinCalculateSalaryCapDataAdvancesTrue(): void
    {
        $subject = $this->makeCapPinSubject(['Lakers' => 500, 'Celtics' => 500], advances: true);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 500, 'partnerCurrentSeasonCapTotal' => 500, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    public function testCapPinCalculateSalaryCapDataAdvancesFalse(): void
    {
        $subject = $this->makeCapPinSubject(['Lakers' => 100, 'Celtics' => 100]);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 100, 'partnerCurrentSeasonCapTotal' => 100, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    /** Self-trade (offeringTeam === listeningTeam) zeroes sent keys despite checked players. */
    public function testCapPinSelfTradeZeroesCapSentKeys(): void
    {
        $subject = $this->makeCapPinSubject(['Lakers' => 1100], [1 => 500, 2 => 600]);
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['offeringTeam'] = 'Lakers';
        $tradeData['listeningTeam'] = 'Lakers';
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['index'] = [0 => '1', 1 => '2'];
        $tradeData['type'] = [0 => '1', 1 => '1'];

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 1100, 'partnerCurrentSeasonCapTotal' => 1100, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($tradeData)
        );
    }

    /** Only "on"-checked rows add to sent/received; rows below switchCounter belong to the offering side. */
    public function testCapPinMultiPlayerSplitAcrossSwitchCounter(): void
    {
        $subject = $this->makeCapPinSubject(['Lakers' => 1700, 'Celtics' => 1000], [1 => 500, 2 => 1200, 3 => 700, 4 => 300]);

        $tradeData = $this->makeTradeData(2, 4);
        $tradeData['check'] = [0 => 'on', 1 => null, 2 => 'on', 3 => null];
        $tradeData['index'] = [0 => '1', 1 => '2', 2 => '3', 3 => '4'];
        $tradeData['type'] = [0 => '1', 1 => '1', 2 => '1', 3 => '1'];

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 1700, 'partnerCurrentSeasonCapTotal' => 1000, 'userCapSentToPartner' => 500, 'partnerCapSentToUser' => 700],
            $subject->exposeCalculateSalaryCapData($tradeData)
        );
    }

    /** Boundary: an empty offer (no players, no cash) freezes all four keys to 0. */
    public function testCapPinEmptyOfferAllZeros(): void
    {
        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 0, 'partnerCurrentSeasonCapTotal' => 0, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $this->makeCapPinSubject()->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    /** New cash the user SENDS raises the user total and lowers the partner total. */
    public function testCapPinCashSentToThemRaisesUserLowersPartner(): void
    {
        $subject = $this->makeCapPinSubject(cashConsiderations: ['cashSentToThem' => 250, 'cashSentToMe' => 0]);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 250, 'partnerCurrentSeasonCapTotal' => -250, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    /** New cash the user RECEIVES lowers the user total and raises the partner total. */
    public function testCapPinCashSentToMeLowersUserRaisesPartner(): void
    {
        $subject = $this->makeCapPinSubject(cashConsiderations: ['cashSentToThem' => 0, 'cashSentToMe' => 400]);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => -400, 'partnerCurrentSeasonCapTotal' => 400, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    public function testCapDataNeedsASalaryCapRepositoryOrACalculator(): void
    {
        $subject = new TradeOfferCapPinDouble(null, self::createStub(Season::class), self::createStub(TradeValidator::class));

        $this->expectException(\LogicException::class);
        $this->expectExceptionMessageIs('TradeOffer needs a salary cap repository or a cap calculator');

        $subject->exposeCalculateSalaryCapData($this->makeTradeData());
    }

    /**
     * @param list<string> $msgs
     * @return ValidationResultWithContext<array{userPostTradeCapTotal: int, partnerPostTradeCapTotal: int}>
     */
    private static function capResult(array $msgs, int $user, int $partner): ValidationResultWithContext
    {
        return ValidationResultWithContext::fromErrors(
            array_map(static fn (string $m): ValidationError => new ValidationError('salary_cap', $m), $msgs),
            ['userPostTradeCapTotal' => $user, 'partnerPostTradeCapTotal' => $partner],
        );
    }
}

/**
 * Test double for the cap pins: exposes the protected calculateSalaryCapData()
 * without the real constructor. Sets only what that method reads and never sets
 * tradeCapCalculator, so the fallback delegator builds it.
 *
 * @phpstan-import-type TradeFormData from \Trading\TradeOffer
 */
class TradeOfferCapPinDouble extends TradeOffer
{
    // @phpstan-ignore constructor.missingParentCall (test double: skip real ctor, inject the three cap collaborators directly)
    public function __construct(
        ?SalaryCapRepositoryInterface $salaryCapRepo,
        Season $season,
        TradeValidator $validator
    ) {
        $this->db = new MockDatabase();
        $this->salaryCapRepository = $salaryCapRepo;
        $this->season = $season;
        $this->validator = $validator;
        $this->logger = \Logging\LoggerFactory::getChannel('trade');
    }

    /**
     * @phpstan-param TradeFormData $tradeData
     * @return array{userCurrentSeasonCapTotal: int, partnerCurrentSeasonCapTotal: int, userCapSentToPartner: int, partnerCapSentToUser: int}
     */
    public function exposeCalculateSalaryCapData(array $tradeData): array
    {
        return $this->calculateSalaryCapData($tradeData);
    }
}
