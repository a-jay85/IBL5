<?php

declare(strict_types=1);

namespace Tests\Trading;

use Auth\Contracts\AuthServiceInterface;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\RunInSeparateProcess;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\SharedSeason;
use Tests\Module\EntryPoints\ModuleEntryPointTestCase;
use Tests\WideUnit\Mocks\TestDataFactory;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\Contracts\TradeOfferInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradingServiceInterface;
use Trading\Contracts\TradingViewInterface;
use Trading\TradingController;

require_once __DIR__ . '/header-recorder.php';

/**
 * Covers what TradingController's page handlers send to the browser: the page frame, the
 * data handed to the view, and whose roster links are clickable in the preview.
 *
 * Extends ModuleEntryPointTestCase for the theme stubs, the boosted PageLayout and
 * $this->mockDb, the same way VotingControllerTest does.
 */
class TradingControllerPagesTest extends ModuleEntryPointTestCase
{
    /** @var list<string> Filled by the Trading\header() shadow in header-recorder.php. */
    public static array $sentHeaders = [];

    /** Number of buffers PageLayout::footer() popped during the last runAction(). */
    private int $footerCount = 0;

    protected function setUp(): void
    {
        parent::setUp();
        self::$sentHeaders = [];
    }

    protected function tearDown(): void
    {
        SharedSeason::disable();
        parent::tearDown();
    }

    /**
     * @param array<string, mixed> $get
     */
    #[DataProvider('alertParamProvider')]
    public function testTradeReviewRendersFramedPageForSessionUser(array $get, ?string $result, ?string $error): void
    {
        $_GET = $get;

        $service = self::createMock(TradingServiceInterface::class);
        $service->expects($this->once())
            ->method('getTradeReviewPageData')
            ->with('metrosgm')
            ->willReturn(['marker' => 'review-data']);

        $view = self::createMock(TradingViewInterface::class);
        $view->expects($this->never())->method('renderTradesClosed');
        $view->expects($this->once())
            ->method('renderTradeReview')
            ->with(['marker' => 'review-data', 'result' => $result, 'error' => $error])
            ->willReturn('<p>REVIEW</p>');

        $controller = $this->makeController(service: $service, view: $view);

        $this->assertFramedPage(
            '<p>REVIEW</p>',
            $this->runAction(static fn () => $controller->handleTradeReview('cookie'))
        );
    }

    /**
     * @param array<string, mixed> $get
     */
    #[DataProvider('alertParamProvider')]
    public function testTradeOfferRendersFramedPageForSessionUserAndPartner(array $get, ?string $result, ?string $error): void
    {
        $_GET = $get;
        $_SESSION['tradeFormData'] = ['checkedItems' => ['1:11' => true]];

        $service = self::createMock(TradingServiceInterface::class);
        $service->expects($this->once())
            ->method('getTradeOfferPageData')
            ->with('metrosgm', 'Stars')
            ->willReturn(['marker' => 'offer-data']);

        $view = self::createMock(TradingViewInterface::class);
        $view->expects($this->once())
            ->method('renderTradeOfferForm')
            ->with([
                'marker' => 'offer-data',
                'result' => $result,
                'error' => $error,
                'previousFormData' => ['checkedItems' => ['1:11' => true]],
            ])
            ->willReturn('<p>OFFER</p>');

        $controller = $this->makeController(service: $service, view: $view);

        $this->assertFramedPage(
            '<p>OFFER</p>',
            $this->runAction(static fn () => $controller->handleTradeOffer('cookie', 'Stars'))
        );
        self::assertArrayNotHasKey('tradeFormData', $_SESSION);
    }

    /**
     * @return array<string, array{array<string, mixed>, ?string, ?string}>
     */
    public static function alertParamProvider(): array
    {
        return [
            'strings reach the view' => [['result' => 'offer_sent', 'error' => 'Over the cap'], 'offer_sent', 'Over the cap'],
            'arrays are dropped' => [['result' => ['x'], 'error' => ['y']], null, null],
            'absent' => [[], null, null],
        ];
    }

    public function testTradeReviewShowsClosedPageWhenTradesAreOff(): void
    {
        // One shared Season per connection, so the controller sees the phase set here.
        SharedSeason::enable();
        SharedSeason::get($this->mockDb)->phase = 'Playoffs';

        $service = self::createMock(TradingServiceInterface::class);
        $service->expects($this->never())->method('getTradeReviewPageData');

        $view = self::createMock(TradingViewInterface::class);
        $view->expects($this->never())->method('renderTradeReview');
        $view->expects($this->once())->method('renderTradesClosed')->willReturn('<p>CLOSED</p>');

        $controller = $this->makeController(service: $service, view: $view);

        $this->assertFramedPage(
            '<p>CLOSED</p>',
            $this->runAction(static fn () => $controller->handleTradeReview('cookie'))
        );
    }

    public function testAcceptShowsLoginAndLeavesOfferAloneWhenLoggedOut(): void
    {
        $nukeCompat = self::createMock(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(false);
        $nukeCompat->expects($this->once())->method('loginBox');

        $offerRepo = self::createMock(TradeOfferRepositoryInterface::class);
        $offerRepo->expects($this->never())->method('getTradesByOfferId');

        // A valid token, so the login gate is the only thing that can stop the request.
        $_POST['_csrf_token'] = \Security\CsrfGuard::generateRawToken('trade_accept');

        $this->makeController(nukeCompat: $nukeCompat, offerRepo: $offerRepo)
            ->acceptTradeOffer(null, ['offer' => '5']);
    }

    // PHP keeps the first header() it resolves at a call site. A fresh process
    // makes sure no earlier test ran that line before header-recorder.php loaded.
    #[RunInSeparateProcess]
    public function testRosterPreviewDeclaresJsonWhenLoggedOut(): void
    {
        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(false);

        $controller = $this->makeController(nukeCompat: $nukeCompat);
        $output = $this->runAction(static fn () => $controller->handleRosterPreviewApi(null));

        self::assertSame('{"html":""}', $output);
        self::assertSame(['Content-Type: application/json; charset=utf-8'], self::$sentHeaders);
    }

    /**
     * Team 1's roster is on screen. Only team 1's own GM may get the extension link.
     */
    #[DataProvider('previewViewerProvider')]
    public function testRosterPreviewLinksExtensionOnlyForOwnTeam(?int $viewerTeamId, bool $expectLink): void
    {
        $_GET = ['teamid' => '1', 'display' => 'contracts'];
        $this->mockDb->onQuery('FROM ibl_plr', [
            TestDataFactory::createPlayer(['pid' => 103, 'name' => 'Final Year', 'teamid' => 1, 'ordinal' => 1, 'cy' => 6, 'cyt' => 6]),
        ]);
        $this->mockDb->onQuery('ibl_team_info', [TestDataFactory::createTeam(['teamid' => 1])]);
        $this->mockDb->onQuery('ibl_cash_considerations', []);

        $teamIdentityRepo = self::createMock(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->method('getTeamnameFromUsername')->willReturn('Metros');
        $teamIdentityRepo->expects($this->once())
            ->method('getTidFromTeamname')
            ->with('Metros')
            ->willReturn($viewerTeamId);

        $controller = $this->makeController(teamIdentityRepo: $teamIdentityRepo);
        $output = $this->runAction(static fn () => $controller->handleRosterPreviewApi('cookie'));

        $decoded = json_decode($output, true);
        self::assertIsArray($decoded);
        self::assertIsString($decoded['html']);
        self::assertStringContainsString('Final Year', $decoded['html']);
        self::assertSame($expectLink, str_contains($decoded['html'], 'pa=negotiate&amp;pid=103'));
    }

    /**
     * @return array<string, array{?int, bool}>
     */
    public static function previewViewerProvider(): array
    {
        return [
            'own team' => [1, true],
            'another team' => [2, false],
            'team id not found' => [null, false],
        ];
    }

    private function assertFramedPage(string $body, string $output): void
    {
        self::assertStringStartsWith('<title>', $output);
        self::assertSame(1, substr_count($output, '<title>'));
        self::assertStringEndsWith('</title>' . $body, $output);
        self::assertSame(1, $this->footerCount, 'PageLayout::footer() must run exactly once');
    }

    private function makeController(
        ?TradingServiceInterface $service = null,
        ?TradingViewInterface $view = null,
        ?\Utilities\NukeCompat $nukeCompat = null,
        ?TradeOfferRepositoryInterface $offerRepo = null,
        ?TeamIdentityRepositoryInterface $teamIdentityRepo = null,
    ): TradingController {
        if ($nukeCompat === null) {
            $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
            $nukeCompat->method('isUser')->willReturn(true);
        }

        $authService = self::createStub(AuthServiceInterface::class);
        $authService->method('getUsername')->willReturn('metrosgm');

        return new TradingController(
            $service ?? self::createStub(TradingServiceInterface::class),
            $offerRepo ?? self::createStub(TradeOfferRepositoryInterface::class),
            self::createStub(TradeOfferInterface::class),
            $view ?? self::createStub(TradingViewInterface::class),
            $teamIdentityRepo ?? self::createStub(TeamIdentityRepositoryInterface::class),
            $nukeCompat,
            $this->mockDb,
            self::createStub(TradeExecutionServiceInterface::class),
            $authService,
        );
    }

    /**
     * PageLayout::footer() pops one output buffer, so the action runs inside spare
     * buffers and footerCount reports how many it popped.
     *
     * @param callable(): void $action
     */
    private function runAction(callable $action): string
    {
        $baseLevel = ob_get_level();
        ob_start(); // capture
        ob_start(); // popped by footer()
        ob_start(); // spare, so a doubled footer() is countable

        try {
            $action();
        } finally {
            $this->footerCount = $baseLevel + 3 - ob_get_level();
            while (ob_get_level() > $baseLevel + 1) {
                ob_end_flush();
            }
            $output = (string) ob_get_clean(); // here so a throwing action leaks no buffer
        }

        return $output;
    }
}
