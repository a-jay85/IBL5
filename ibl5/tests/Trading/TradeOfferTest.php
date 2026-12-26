<?php

declare(strict_types=1);

namespace Tests\Trading;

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

        return new class ($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, $discord, $cashRepoStub, $cashConsiderationRepoStub) extends TradeOffer {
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
                ? ['name' => 'Real Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1]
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
    private function assetsForEveryId(): TradeAssetRepositoryInterface
    {
        $assetRepository = self::createStub(TradeAssetRepositoryInterface::class);
        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Real Player', 'pos' => 'PG']);
        $assetRepository->method('getDraftPickById')->willReturn(
            ['teampick' => 'Kings', 'year' => '2032', 'round' => '1', 'notes' => null]
        );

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
        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1]);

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

        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1]);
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

        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1]);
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
        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1]);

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

    public function testPlayerWithoutAnOrdinalIsRefused(): void
    {
        $this->assertOwnershipRefusal($this->makeOnePlayerTradeData(), [100 => $this->playerRow(1, null)]);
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

    /** @return array{name: string, pos: string, teamid: int, ordinal: int|null} */
    private function playerRow(int $teamId, ?int $ordinal = 1): array
    {
        return ['name' => 'Player', 'pos' => 'PG', 'teamid' => $teamId, 'ordinal' => $ordinal];
    }

    /** @return array{teampick: string, year: string, round: string, notes: null, owner_teamid: int} */
    private function pickRow(int $ownerTeamId): array
    {
        return ['teampick' => 'Kings', 'year' => '2032', 'round' => '1', 'notes' => null, 'owner_teamid' => $ownerTeamId];
    }

    /**
     * @param array<int, array{name: string, pos: string, teamid: int, ordinal: int|null}> $players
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
     * @param array<int, array{name: string, pos: string, teamid: int, ordinal: int|null}> $players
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
     * @param array<int, array{name: string, pos: string, teamid: int, ordinal: int|null}> $players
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

        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1]);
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
        $assetRepository->method('getPlayerById')->willReturn(['name' => 'Player', 'pos' => 'PG', 'teamid' => 1, 'ordinal' => 1]);
        $offer = $this->makeTradeOffer($offerRepository, $assetRepository, $validator, $cashHandler, $commonRepo, $season, null);
        $result = $offer->createTradeOffer($this->makeOnePlayerTradeData());

        $this->assertTrue($result['success']);
    }

    // ── Characterization pin — PRE-IMPL — do not edit ────────────

    /**
     * Exposes the protected calculateSalaryCapData() for the characterization pin.
     * The test double sets only the four props that method reads; it never sets
     * tradeCapCalculator (added later) — the Phase-4 delegator must tolerate this.
     */
    private function makeCapPinSubject(
        \Repositories\Contracts\TeamIdentityRepositoryInterface $commonRepo,
        BuyoutLedgerRepositoryInterface $cashConsiderationRepo,
        Season $season,
        TradeValidator $validator
    ): TradeOfferCapPinDouble {
        return new TradeOfferCapPinDouble($commonRepo, $cashConsiderationRepo, $season, $validator);
    }

    /**
     * @return array{cy: int, salary_yr1: int, salary_yr2: int, salary_yr3: int, salary_yr4: int, salary_yr5: int, salary_yr6: int}
     */
    private function makeDiscriminatorRow(): array
    {
        // yr1=100, yr2=500: yr1 ≠ yr2 proves cy-offset changes the sum
        return ['cy' => 1, 'salary_yr1' => 100, 'salary_yr2' => 500, 'salary_yr3' => 0, 'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0];
    }

    /** V1: advances=true → cy 1→2 → yr2=500 per team */
    public function testCapPinCalculateSalaryCapDataAdvancesTrue(): void
    {
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashConsiderationRepo = self::createStub(BuyoutLedgerRepositoryInterface::class);
        $cashConsiderationRepo->method('getTeamCashForSalary')->willReturn([$this->makeDiscriminatorRow()]);
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn(true);
        $validator = self::createStub(TradeValidator::class);
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn(['cashSentToThem' => 0, 'cashSentToMe' => 0]);

        $subject = $this->makeCapPinSubject($commonRepo, $cashConsiderationRepo, $season, $validator);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 500, 'partnerCurrentSeasonCapTotal' => 500, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    /** V2: advances=false → cy stays 1 → yr1=100 per team */
    public function testCapPinCalculateSalaryCapDataAdvancesFalse(): void
    {
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashConsiderationRepo = self::createStub(BuyoutLedgerRepositoryInterface::class);
        $cashConsiderationRepo->method('getTeamCashForSalary')->willReturn([$this->makeDiscriminatorRow()]);
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn(false);
        $validator = self::createStub(TradeValidator::class);
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn(['cashSentToThem' => 0, 'cashSentToMe' => 0]);

        $subject = $this->makeCapPinSubject($commonRepo, $cashConsiderationRepo, $season, $validator);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 100, 'partnerCurrentSeasonCapTotal' => 100, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    /** V3: self-trade (offeringTeam === listeningTeam) zeroes sent keys despite checked contracts */
    public function testCapPinSelfTradeZeroesCapSentKeys(): void
    {
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashConsiderationRepo = self::createStub(BuyoutLedgerRepositoryInterface::class);
        $cashConsiderationRepo->method('getTeamCashForSalary')->willReturn([]);
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn(false);
        $validator = self::createStub(TradeValidator::class);
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn(['cashSentToThem' => 0, 'cashSentToMe' => 0]);

        $subject = $this->makeCapPinSubject($commonRepo, $cashConsiderationRepo, $season, $validator);
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['offeringTeam'] = 'Lakers';
        $tradeData['listeningTeam'] = 'Lakers';
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['type'] = [0 => '1', 1 => '1'];
        $tradeData['contract'] = [0 => '500', 1 => '600'];

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 500, 'partnerCurrentSeasonCapTotal' => 600, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($tradeData)
        );
    }

    /** V4: cash record CY-offset row summed into cap total alongside contracts */
    public function testCapPinCashRecordCyOffsetIncludedInTotal(): void
    {
        // advances=true → cy 1→2 → yr2=500 per team; contracts 300 (user), 400 (partner)
        // user total = 300+500=800, partner total = 400+500=900, sent = 300, received = 400
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $commonRepo->method('getTidFromTeamname')->willReturn(1);
        $cashConsiderationRepo = self::createStub(BuyoutLedgerRepositoryInterface::class);
        $cashConsiderationRepo->method('getTeamCashForSalary')->willReturn([$this->makeDiscriminatorRow()]);
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn(true);
        $validator = self::createStub(TradeValidator::class);
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn(['cashSentToThem' => 0, 'cashSentToMe' => 0]);

        $subject = $this->makeCapPinSubject($commonRepo, $cashConsiderationRepo, $season, $validator);
        $tradeData = $this->makeTradeData(1, 2);
        $tradeData['check'] = [0 => 'on', 1 => 'on'];
        $tradeData['type'] = [0 => '1', 1 => '1'];
        $tradeData['contract'] = [0 => '300', 1 => '400'];

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 800, 'partnerCurrentSeasonCapTotal' => 900, 'userCapSentToPartner' => 300, 'partnerCapSentToUser' => 400],
            $subject->exposeCalculateSalaryCapData($tradeData)
        );
    }

    // ── Additive cap-math pins (gaps the V1–V4 pins above do not cover) ──
    // V1–V4 pin self-trade zeroing, both cy branches, and the cash-record
    // cy-offset. The pins below add: the switchCounter checked/unchecked split,
    // the empty-offer boundary, the new-cash-consideration direction (both ways),
    // and the null-team-id fallback. No DB, no Discord.

    /**
     * Build a cap-pin subject with no cash records, in-season (advances=false),
     * a fixed tid, and caller-supplied new-cash considerations.
     *
     * @param array{cashSentToThem: int, cashSentToMe: int} $cashConsiderations
     */
    private function makeNoCashRecordSubject(array $cashConsiderations, ?int $tid = 1): TradeOfferCapPinDouble
    {
        $commonRepo = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $commonRepo->method('getTidFromTeamname')->willReturn($tid);
        $cashConsiderationRepo = self::createStub(BuyoutLedgerRepositoryInterface::class);
        $cashConsiderationRepo->method('getTeamCashForSalary')->willReturn([]);
        $season = self::createStub(Season::class);
        $season->method('advancesContractYears')->willReturn(false);
        $validator = self::createStub(TradeValidator::class);
        $validator->method('getCurrentSeasonCashConsiderations')->willReturn($cashConsiderations);

        return $this->makeCapPinSubject($commonRepo, $cashConsiderationRepo, $season, $validator);
    }

    /**
     * Pins the switchCounter boundary AND the checked/unchecked split for the
     * sent/received keys: user contracts are indices < switchCounter, partner
     * contracts are indices >= switchCounter; only "on"-checked contracts add to
     * the sent/received totals while ALL contracts add to the season totals.
     */
    public function testCapPinMultiPlayerSplitAcrossSwitchCounter(): void
    {
        $subject = $this->makeNoCashRecordSubject(['cashSentToThem' => 0, 'cashSentToMe' => 0]);

        // switchCounter=2 (indices 0,1 = user), fieldsCounter=4 (indices 2,3 = partner)
        $tradeData = $this->makeTradeData(2, 4);
        $tradeData['check'] = [0 => 'on', 1 => null, 2 => 'on', 3 => null];
        $tradeData['type'] = [0 => '1', 1 => '1', 2 => '1', 3 => '1'];
        $tradeData['contract'] = [0 => '500', 1 => '1200', 2 => '700', 3 => '300'];

        // user total = 500+1200=1700, sent = 500 (only index 0 checked)
        // partner total = 700+300=1000, received = 700 (only index 2 checked)
        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 1700, 'partnerCurrentSeasonCapTotal' => 1000, 'userCapSentToPartner' => 500, 'partnerCapSentToUser' => 700],
            $subject->exposeCalculateSalaryCapData($tradeData)
        );
    }

    /** Boundary: an empty offer (no players, no cash) freezes all four keys to 0. */
    public function testCapPinEmptyOfferAllZeros(): void
    {
        $subject = $this->makeNoCashRecordSubject(['cashSentToThem' => 0, 'cashSentToMe' => 0]);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 0, 'partnerCurrentSeasonCapTotal' => 0, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    /** New cash the user SENDS raises the user total and lowers the partner total. */
    public function testCapPinCashSentToThemRaisesUserLowersPartner(): void
    {
        $subject = $this->makeNoCashRecordSubject(['cashSentToThem' => 250, 'cashSentToMe' => 0]);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 250, 'partnerCurrentSeasonCapTotal' => -250, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    /** New cash the user RECEIVES lowers the user total and raises the partner total. */
    public function testCapPinCashSentToMeLowersUserRaisesPartner(): void
    {
        $subject = $this->makeNoCashRecordSubject(['cashSentToThem' => 0, 'cashSentToMe' => 400]);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => -400, 'partnerCurrentSeasonCapTotal' => 400, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
    }

    /**
     * Negative/fallback: when getTidFromTeamname() returns null (e.g. an unknown
     * or Free-Agents team), the `?? 0` fallback resolves the tid to 0 and the cap
     * math proceeds without exception.
     */
    public function testCapPinNullTeamIdResolvesToZero(): void
    {
        $subject = $this->makeNoCashRecordSubject(['cashSentToThem' => 0, 'cashSentToMe' => 0], tid: null);

        $this->assertSame(
            ['userCurrentSeasonCapTotal' => 0, 'partnerCurrentSeasonCapTotal' => 0, 'userCapSentToPartner' => 0, 'partnerCapSentToUser' => 0],
            $subject->exposeCalculateSalaryCapData($this->makeTradeData())
        );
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
 * Test double for the characterization pin: exposes the protected
 * calculateSalaryCapData() without going through the real constructor.
 * Sets only the four props that method reads; never sets tradeCapCalculator
 * (added in Phase 4) — the fallback delegator must tolerate this.
 *
 * @phpstan-import-type TradeFormData from \Trading\TradeOffer
 */
class TradeOfferCapPinDouble extends TradeOffer
{
    // @phpstan-ignore constructor.missingParentCall (test double: skip real ctor, inject the four cap collaborators directly)
    public function __construct(
        \Repositories\Contracts\TeamIdentityRepositoryInterface $commonRepo,
        \Trading\Contracts\BuyoutLedgerRepositoryInterface $cashConsiderationRepo,
        Season $season,
        TradeValidator $validator
    ) {
        $this->db = new MockDatabase();
        $this->commonRepository = $commonRepo;
        $this->cashConsiderationRepository = $cashConsiderationRepo;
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
