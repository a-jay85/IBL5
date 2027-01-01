<?php

declare(strict_types=1);

namespace Tests\Trading;

use Auth\Contracts\AuthServiceInterface;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Security\CsrfGuard;
use Tests\WideUnit\Mocks\MockDatabase;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\Contracts\TradeOfferInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradingServiceInterface;
use Trading\Contracts\TradingViewInterface;
use Trading\TradingController;

/**
 * Characterization tests for TradingController::submitTradeOffer().
 *
 * HtmxHelper::redirect() ends in exit, so each test halts the controller before its next
 * redirect by throwing an \Error from a mock callback. The controller only catches \Exception,
 * so the \Error escapes and the test catches it. A run that reaches exit prints no OK line.
 */
class TradingControllerSubmitOfferCharacterizationTest extends TestCase
{
    public const HALT = 'halt-before-redirect';

    /** URL passed to HtmxHelper::redirect(), recorded by the redirect trap. */
    public static mixed $redirectUrl = null;

    private MockDatabase $mockDb;
    private string $csrfToken = '';

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();
        self::$redirectUrl = null;
        $_SESSION = [];
        $_POST = [];
        $this->csrfToken = CsrfGuard::generateRawToken('trade_offer');
        $_POST['_csrf_token'] = $this->csrfToken;
    }

    protected function tearDown(): void
    {
        $_SESSION = [];
        $_POST = [];
    }

    /**
     * Mimics the utf8mb4_unicode_ci lookup: case and trailing spaces are ignored,
     * and the row carries the stored spelling.
     *
     * @return array{teamid: int, team_name: string}|null
     */
    private static function findTeamRow(string $teamName): ?array
    {
        $rows = [
            'free agents' => ['teamid' => 0, 'team_name' => 'Free Agents'],
            'metros' => ['teamid' => 1, 'team_name' => 'Metros'],
            'stars' => ['teamid' => 2, 'team_name' => 'Stars'],
            'rookies' => ['teamid' => 40, 'team_name' => 'Rookies'],
        ];

        return $rows[strtolower(rtrim($teamName))] ?? null;
    }

    private function buildController(
        ?TradeOfferInterface $tradeOffer = null,
        ?LoggerInterface $auditLogger = null,
        ?LoggerInterface $tradeLogger = null,
        string $sessionTeam = 'Metros',
    ): TradingController {
        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(true);

        $teamIdentityRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->method('getTeamnameFromUsername')->willReturnMap([['metrosgm', $sessionTeam]]);
        $teamIdentityRepo->method('getTeamByName')->willReturnCallback(self::findTeamRow(...));

        $authService = self::createStub(AuthServiceInterface::class);
        $authService->method('getUsername')->willReturn('metrosgm');

        return new TradingController(
            self::createStub(TradingServiceInterface::class),
            self::createStub(TradeOfferRepositoryInterface::class),
            $tradeOffer ?? self::createStub(TradeOfferInterface::class),
            self::createStub(TradingViewInterface::class),
            $teamIdentityRepo,
            $nukeCompat,
            $this->mockDb,
            self::createStub(TradeExecutionServiceInterface::class),
            $authService,
            $auditLogger ?? self::createStub(LoggerInterface::class),
            $tradeLogger ?? self::createStub(LoggerInterface::class),
        );
    }

    /**
     * @param array<string, mixed> $post
     */
    private function submitUntilHalt(TradingController $controller, array $post): void
    {
        try {
            $controller->submitTradeOffer(null, $post + ['_csrf_token' => $this->csrfToken]);
        } catch (\Error $e) {
            self::assertSame(self::HALT, $e->getMessage());
            return;
        }

        self::fail('submitTradeOffer returned without reaching the halt point');
    }

    /**
     * Mock whose createTradeOffer records its argument into $captured, then halts.
     *
     * @param array<string, mixed>|null $captured
     */
    private function buildCapturingTradeOffer(?array &$captured): TradeOfferInterface
    {
        $tradeOffer = self::createMock(TradeOfferInterface::class);
        $tradeOffer->expects(self::once())
            ->method('createTradeOffer')
            ->willReturnCallback(function (array $data) use (&$captured): array {
                $captured = $data;
                throw new \Error(self::HALT);
            });

        return $tradeOffer;
    }

    public function testCreateTradeOfferReceivesSessionTeamWhenPostClaimsAnotherTeam(): void
    {
        $captured = null;
        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::once())
            ->method('warning')
            ->with('trade_offer_team_mismatch', ['post' => 'Stars', 'session' => 'Metros']);

        $controller = $this->buildController($this->buildCapturingTradeOffer($captured), $auditLogger);
        $this->submitUntilHalt($controller, ['offeringTeam' => 'Stars', 'listeningTeam' => 'Stars']);

        self::assertIsArray($captured);
        self::assertSame('Metros', $captured['offeringTeam']);
    }

    /**
     * @param array<string, mixed> $post
     */
    #[DataProvider('postedOfferingTeamWithoutMismatchProvider')]
    public function testNoMismatchWarningWhenPostedOfferingTeamMatchesOrIsEmpty(array $post): void
    {
        $captured = null;
        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::never())->method('warning');

        $controller = $this->buildController($this->buildCapturingTradeOffer($captured), $auditLogger);
        $this->submitUntilHalt($controller, $post);

        self::assertIsArray($captured);
        self::assertSame('Metros', $captured['offeringTeam']);
    }

    /**
     * @return array<string, array{array<string, mixed>}>
     */
    public static function postedOfferingTeamWithoutMismatchProvider(): array
    {
        return [
            'matches session' => [['offeringTeam' => 'Metros', 'listeningTeam' => 'Stars']],
            'empty string' => [['offeringTeam' => '', 'listeningTeam' => 'Stars']],
            'non-string' => [['offeringTeam' => 5, 'listeningTeam' => 'Stars']],
            'absent' => [['listeningTeam' => 'Stars']],
        ];
    }

    public function testParsesPostedFieldsIntoTradeData(): void
    {
        $captured = null;
        $controller = $this->buildController($this->buildCapturingTradeOffer($captured));
        $this->submitUntilHalt($controller, [
            'listeningTeam' => 'Stars',
            'switchCounter' => '1',
            'fieldsCounter' => '2',
            'userSendsCash0' => '150',
            'userSendsCash1' => 'abc',
            'partnerSendsCash3' => '75',
            'partnerSendsCash5' => 'abc',
            'partnerSendsCash6' => '20',
            'check0' => 'on',
            'check2' => 'on',
            'contract0' => '1000',
            'contract1' => 7,
            'contract2' => ['x'],
            'index0' => '11',
            'index1' => 22,
            'index2' => ['x'],
            'type0' => '1',
            'type1' => 2,
            'type2' => ['bad'],
        ]);

        // contract[2], index[2] and type[2] hold arrays, so each coerces to '0'.
        self::assertSame([
            'offeringTeam' => 'Metros',
            'listeningTeam' => 'Stars',
            'switchCounter' => 1,
            'fieldsCounter' => 3,
            'userSendsCash' => [150, 0, 0, 0, 0, 0, 0],
            'partnerSendsCash' => [0, 0, 0, 75, 0, 0, 20],
            'check' => ['on', null, 'on'],
            'contract' => ['1000', '7', '0'],
            'index' => ['11', '22', '0'],
            'type' => ['1', '2', '0'],
        ], $captured);
    }

    /**
     * @param array<string, mixed> $post
     */
    #[DataProvider('fieldsCounterBoundaryProvider')]
    public function testNonNumericFieldsCounterParsesAsOneRow(array $post): void
    {
        $captured = null;
        $controller = $this->buildController($this->buildCapturingTradeOffer($captured));
        $this->submitUntilHalt($controller, $post);

        self::assertIsArray($captured);
        self::assertSame(1, $captured['fieldsCounter']);
        self::assertIsArray($captured['check']);
        self::assertSame([0], array_keys($captured['check']));
    }

    public function testDecimalFieldsCounterIsTruncatedToAWholeRowCount(): void
    {
        $captured = null;
        $controller = $this->buildController($this->buildCapturingTradeOffer($captured));
        $this->submitUntilHalt($controller, ['fieldsCounter' => '2.5', 'listeningTeam' => 'Stars']);

        self::assertIsArray($captured);
        self::assertSame(3, $captured['fieldsCounter']);
    }

    /**
     * @param array<string, mixed> $post
     */
    #[DataProvider('unusableSwitchCounterProvider')]
    public function testUnusableSwitchCounterParsesAsZero(array $post): void
    {
        $captured = null;
        $controller = $this->buildController($this->buildCapturingTradeOffer($captured));
        $this->submitUntilHalt($controller, $post);

        self::assertIsArray($captured);
        self::assertSame(0, $captured['switchCounter']);
    }

    /**
     * @return array<string, array{array<string, mixed>}>
     */
    public static function unusableSwitchCounterProvider(): array
    {
        return [
            'non-numeric' => [['switchCounter' => 'abc', 'listeningTeam' => 'Stars']],
            'absent' => [['listeningTeam' => 'Stars']],
        ];
    }

    /**
     * @return array<string, array{array<string, mixed>}>
     */
    public static function fieldsCounterBoundaryProvider(): array
    {
        return [
            'non-numeric' => [['fieldsCounter' => 'abc', 'listeningTeam' => 'Stars']],
            'absent' => [['listeningTeam' => 'Stars']],
        ];
    }

    #[DataProvider('counterInsideTheLimitProvider')]
    public function testCountersInsideTheLimitParseAsBefore(mixed $posted, int $expectedCount): void
    {
        $captured = null;
        $controller = $this->buildController($this->buildCapturingTradeOffer($captured));
        $this->submitUntilHalt($controller, ['fieldsCounter' => $posted, 'switchCounter' => $posted, 'listeningTeam' => 'Stars']);

        self::assertIsArray($captured);
        self::assertSame($expectedCount + 1, $captured['fieldsCounter']);
        self::assertSame($expectedCount, $captured['switchCounter']);
        self::assertIsArray($captured['check']);
        self::assertCount($expectedCount + 1, $captured['check']);
    }

    /**
     * @return array<string, array{mixed, int}>
     */
    public static function counterInsideTheLimitProvider(): array
    {
        return [
            'zero' => ['0', 0],
            'one' => ['1', 1],
            'largest measured form' => ['66', 66],
            'at the limit' => ['500', 500],
            'fraction above the limit' => ['500.9', 500],
            'fraction below zero' => ['-0.5', 0],
            'exponent form' => ['5e2', 500],
            'leading zeros' => ['007', 7],
            'leading space' => [' 7', 7],
            'digits then letters' => ['12abc', 0],
            'hex text' => ['0x1F', 0],
            'empty string' => ['', 0],
            'array' => [['5'], 0],
        ];
    }

    /**
     * @param array<string, mixed> $post
     */
    #[DataProvider('outOfRangeCounterProvider')]
    public function testOutOfRangeCounterIsRefusedBeforeTheOfferIsBuilt(array $post): void
    {
        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willThrowException(new \Error('createTradeOffer reached'));

        self::assertSame(
            '/ibl5/modules.php?name=Trading&op=offertrade&partner=Stars&error=Your%20trade%20offer%20was%20not%20sent%20because%20the%20form%20data%20was%20not%20valid.%0APick%20your%20players%20and%20picks%20again%2C%20then%20send%20the%20offer.',
            $this->captureRedirect($this->buildController($tradeOffer), $post + ['listeningTeam' => 'Stars'])
        );
    }

    /**
     * @return array<string, array{array<string, mixed>}>
     */
    public static function outOfRangeCounterProvider(): array
    {
        return [
            'fields one over' => [['fieldsCounter' => '501', 'switchCounter' => '1']],
            'fields exponent over' => [['fieldsCounter' => '6e2', 'switchCounter' => '1']],
            'fields minus one' => [['fieldsCounter' => '-1', 'switchCounter' => '1']],
            'switch one over' => [['fieldsCounter' => '2', 'switchCounter' => '501']],
            'switch minus one' => [['fieldsCounter' => '2', 'switchCounter' => '-1']],
            'switch far below zero' => [['fieldsCounter' => '2', 'switchCounter' => '-100000000']],
            'switch over after unusable fields' => [['fieldsCounter' => 'abc', 'switchCounter' => '501']],
        ];
    }

    /**
     * @param array<string, mixed> $post
     */
    #[DataProvider('enormousCounterProvider')]
    public function testEnormousCounterIsRefused(array $post): void
    {
        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willThrowException(new \Error('createTradeOffer reached'));

        self::assertStringContainsString(
            '&op=offertrade&partner=Stars&error=Your%20trade%20offer%20was%20not%20sent',
            $this->captureRedirect($this->buildController($tradeOffer), $post + ['listeningTeam' => 'Stars'])
        );
    }

    /**
     * @return array<string, array{array<string, mixed>}>
     */
    public static function enormousCounterProvider(): array
    {
        return [
            'value from the issue' => [['fieldsCounter' => '100000000']],
            'fields too big for an int' => [['fieldsCounter' => '1e300']],
            'fields infinite' => [['fieldsCounter' => '1e1000']],
            'switch too big for an int' => [['switchCounter' => '1e300']],
            'switch too small for an int' => [['switchCounter' => '-1e300']],
        ];
    }

    public function testSixDigitFieldsCounterIsRefusedWithoutBuildingRows(): void
    {
        $controller = $this->buildController();

        memory_reset_peak_usage();
        $before = memory_get_usage();
        $url = $this->captureRedirect($controller, ['listeningTeam' => 'Stars', 'fieldsCounter' => '999999']);
        $growth = memory_get_peak_usage() - $before;

        self::assertStringContainsString('form%20data%20was%20not%20valid', $url);
        // The four row arrays need over 60 MB at this count.
        self::assertLessThan(16 * 1024 * 1024, $growth);
    }

    public function testRefusedCounterIsAuditLoggedWithTeamAndField(): void
    {
        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::once())
            ->method('warning')
            ->with('trade_offer_counter_out_of_range', ['team' => 'Metros', 'field' => 'switchCounter'])
            ->willReturnCallback(static function (): void {
                throw new \Error(self::HALT);
            });

        $this->submitUntilHalt(
            $this->buildController(null, $auditLogger),
            ['fieldsCounter' => '2', 'switchCounter' => '501']
        );
    }

    #[DataProvider('unusablePartnerProvider')]
    public function testRefusedCounterWithAnUnusablePartnerRedirectsToThePartnerList(mixed $partner): void
    {
        self::assertSame(
            '/ibl5/modules.php?name=Trading&op=reviewtrade&error=That%20trade%20partner%20does%20not%20exist.%20Pick%20a%20team%20from%20the%20list.',
            $this->captureRedirect($this->buildController(), ['listeningTeam' => $partner, 'fieldsCounter' => '501'])
        );
    }

    /**
     * @return array<string, array{mixed}>
     */
    public static function unusablePartnerProvider(): array
    {
        return [
            'array' => [['Stars']],
            'empty' => [''],
            'made-up name' => ['No Such Team'],
            'very long name' => [str_repeat('A', 10000)],
        ];
    }

    public function testCreateTradeOfferExceptionIsLoggedToTradeLogger(): void
    {
        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willThrowException(new \RuntimeException('db down'));

        $tradeLogger = self::createMock(LoggerInterface::class);
        $tradeLogger->expects(self::once())
            ->method('error')
            ->with('Failed to create trade offer', ['error' => 'db down'])
            ->willReturnCallback(static function (): void {
                throw new \Error(self::HALT);
            });

        $controller = $this->buildController($tradeOffer, null, $tradeLogger);
        $this->submitUntilHalt($controller, ['listeningTeam' => 'Stars']);
    }

    public function testSuccessfulOfferWritesAuditInfoBeforeRedirect(): void
    {
        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willReturn(['success' => true]);

        // Logging through ->notice( instead of info would skip this halt and run on into exit.
        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::once())
            ->method('info')
            ->with('trade_offer_created', ['offering_team' => 'Metros', 'listening_team' => 'Stars'])
            ->willReturnCallback(static function (): void {
                throw new \Error(self::HALT);
            });

        $controller = $this->buildController($tradeOffer, $auditLogger);
        $this->submitUntilHalt($controller, ['listeningTeam' => 'Stars']);
    }

    /** @param array<string, mixed> $post */
    private function assertPartnerRefused(array $post, string $loggedName): void
    {
        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willThrowException(new \Error('createTradeOffer reached'));

        $auditLogger = self::createMock(LoggerInterface::class);
        $auditLogger->expects(self::once())
            ->method('warning')
            ->with('trade_offer_unknown_partner', ['post' => $loggedName, 'session' => 'Metros'])
            ->willReturnCallback(static function (): void {
                throw new \Error(self::HALT);
            });

        $this->submitUntilHalt($this->buildController($tradeOffer, $auditLogger), $post);
    }

    /**
     * @param array<string, mixed> $post
     */
    #[DataProvider('unknownPartnerProvider')]
    public function testUnknownPartnerIsRefusedBeforeCreatingOffer(array $post, string $loggedName): void
    {
        $this->assertPartnerRefused($post, $loggedName);
    }

    /**
     * @return array<string, array{array<string, mixed>, string}>
     */
    public static function unknownPartnerProvider(): array
    {
        return [
            'made up' => [['listeningTeam' => 'Nope FC'], 'Nope FC'],
            'empty' => [['listeningTeam' => ''], ''],
            'absent' => [[], ''],
            'non-string' => [['listeningTeam' => ['Stars']], ''],
        ];
    }

    #[DataProvider('partnerNameVariantProvider')]
    public function testPartnerNameVariantIsRefusedBeforeCreatingOffer(string $name): void
    {
        $this->assertPartnerRefused(['listeningTeam' => $name], $name);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function partnerNameVariantProvider(): array
    {
        return [
            'lower case' => ['stars'],
            'upper case' => ['STARS'],
            'trailing space' => ['Stars '],
        ];
    }

    #[DataProvider('nonFranchisePartnerProvider')]
    public function testNonFranchisePartnerIsRefusedBeforeCreatingOffer(string $name): void
    {
        $this->assertPartnerRefused(['listeningTeam' => $name], $name);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function nonFranchisePartnerProvider(): array
    {
        return [
            'free agents' => ['Free Agents'],
            'rookies' => ['Rookies'],
        ];
    }

    public function testRefusedPartnerRedirectsBeforeCreatingOffer(): void
    {
        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willThrowException(new \Error('createTradeOffer reached'));

        $originalServer = $_SERVER;
        $_SERVER = self::buildRedirectTrap($originalServer);

        try {
            $this->buildController($tradeOffer)->submitTradeOffer(null, ['listeningTeam' => 'Nope FC']);
            self::fail('submitTradeOffer returned despite an unknown partner');
        } catch (\Error $e) {
            self::assertSame(self::HALT, $e->getMessage());
        } finally {
            $_SERVER = $originalServer;
        }

        self::assertSame(
            '/ibl5/modules.php?name=Trading&op=reviewtrade&error=That%20trade%20partner%20does%20not%20exist.%20Pick%20a%20team%20from%20the%20list.',
            self::$redirectUrl,
        );
    }

    /**
     * HtmxHelper::redirect() checks HTTP_HX_REQUEST right before exit; this records
     * the redirect URL from the call stack and halts there.
     *
     * @param array<string, mixed> $server
     * @return \ArrayObject<string, mixed>
     */
    private static function buildRedirectTrap(array $server): \ArrayObject
    {
        return new class ($server) extends \ArrayObject {
            public function offsetExists(mixed $key): bool
            {
                if ($key === 'HTTP_HX_REQUEST') {
                    foreach (debug_backtrace(0) as $frame) {
                        if (($frame['class'] ?? '') === \Utilities\HtmxHelper::class && $frame['function'] === 'redirect') {
                            TradingControllerSubmitOfferCharacterizationTest::$redirectUrl = $frame['args'][0] ?? null;
                        }
                    }
                    throw new \Error(TradingControllerSubmitOfferCharacterizationTest::HALT);
                }
                return parent::offsetExists($key);
            }
        };
    }

    public function testInvalidCsrfTokenRedirectsBeforeCreatingOffer(): void
    {
        $_POST['_csrf_token'] = 'not-the-issued-token';

        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willThrowException(new \Error('createTradeOffer reached'));

        self::assertSame(
            '/ibl5/modules.php?name=Trading&error=Invalid%20or%20expired%20form%20submission.%20Please%20try%20again.',
            $this->captureRedirect($this->buildController($tradeOffer))
        );
    }

    #[DataProvider('teamlessSessionProvider')]
    public function testTeamlessSessionRedirectsBeforeCreatingOffer(string $sessionTeam): void
    {
        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willThrowException(new \Error('createTradeOffer reached'));

        self::assertSame(
            '/ibl5/modules.php?name=Trading&op=reviewtrade&error=Could%20not%20resolve%20your%20team.',
            $this->captureRedirect($this->buildController($tradeOffer, sessionTeam: $sessionTeam))
        );
    }

    /**
     * @return array<string, array{string}>
     */
    public static function teamlessSessionProvider(): array
    {
        return [
            'empty team name' => [''],
            'Free Agents' => [\League\League::FREE_AGENTS_TEAM_NAME],
        ];
    }

    /**
     * Submits an offer and returns the URL it redirects to.
     *
     * HtmxHelper::redirect() checks HTTP_HX_REQUEST right before exit, so the run halts
     * there and the URL is read from the redirect() call on the stack.
     *
     * @param array<string, mixed> $post
     */
    private function captureRedirect(TradingController $controller, array $post = ['listeningTeam' => 'Stars']): string
    {
        $originalServer = $_SERVER;
        $trap = new class ($originalServer) extends \ArrayObject {
            public string $url = '';

            public function offsetExists(mixed $key): bool
            {
                if ($key === 'HTTP_HX_REQUEST') {
                    foreach (debug_backtrace() as $frame) {
                        $url = $frame['args'][0] ?? null;
                        if ($frame['function'] === 'redirect' && is_string($url)) {
                            $this->url = $url;
                        }
                    }
                    throw new \Error(TradingControllerSubmitOfferCharacterizationTest::HALT);
                }
                return parent::offsetExists($key);
            }
        };
        $_SERVER = $trap;

        try {
            $this->submitUntilHalt($controller, $post);
        } finally {
            $_SERVER = $originalServer;
        }

        return $trap->url;
    }

    public function testFailedOfferStoresCheckedItemsAndCashInSession(): void
    {
        $trap = new class ([]) extends \ArrayObject {
            public mixed $captured = null;

            public function offsetSet(mixed $key, mixed $value): void
            {
                if ($key === 'tradeFormData') {
                    $this->captured = $value;
                    throw new \Error(TradingControllerSubmitOfferCharacterizationTest::HALT);
                }
                parent::offsetSet($key, $value);
            }
        };

        // Install the trap inside the callback: CsrfGuard has already read the real $_SESSION by then.
        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willReturnCallback(
            static function () use ($trap): array {
                $_SESSION = $trap;
                return ['success' => false, 'error' => 'Over the cap'];
            }
        );

        $controller = $this->buildController($tradeOffer);
        $this->submitUntilHalt($controller, [
            'listeningTeam' => 'Stars',
            'fieldsCounter' => '1',
            'check0' => 'on',
            'type0' => '1',
            'index0' => '11',
            'type1' => '2',
            'index1' => '22',
            'userSendsCash0' => '150',
            'partnerSendsCash3' => '75',
        ]);

        // checkedItems is keyed type:index, so type 1 + index 11 gives '1:11'.
        self::assertSame([
            'checkedItems' => ['1:11' => true],
            'userSendsCash' => [150, 0, 0, 0, 0, 0, 0],
            'partnerSendsCash' => [0, 0, 0, 75, 0, 0, 0],
        ], $trap->captured);
    }
}
