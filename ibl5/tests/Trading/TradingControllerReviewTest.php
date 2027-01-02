<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Tests\WideUnit\Mocks\MockDatabase;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Security\CsrfGuard;
use Trading\Contracts\TradeAutoRejectServiceInterface;
use Trading\Contracts\TradingServiceInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradeOfferInterface;
use Trading\Contracts\TradingViewInterface;
use Trading\Contracts\TradeExecutionServiceInterface;
use Auth\Contracts\AuthServiceInterface;
use Trading\TradingController;

class TradingControllerReviewTest extends TestCase
{
    private MockDatabase $mockDb;
    private TradingServiceInterface $stubService;
    private TradeOfferRepositoryInterface $stubOfferRepo;
    private TradeOfferInterface $stubTradeOffer;
    /** @var TeamIdentityRepositoryInterface&\PHPUnit\Framework\MockObject\Stub */
    private TeamIdentityRepositoryInterface $stubTeamIdentityRepo;

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();

        $this->stubService = self::createStub(TradingServiceInterface::class);
        $this->stubOfferRepo = self::createStub(TradeOfferRepositoryInterface::class);
        $this->stubTradeOffer = self::createStub(TradeOfferInterface::class);
        $this->stubTeamIdentityRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $_GET = [];
        $_POST = [];
        $_SESSION = [];
    }

    protected function tearDown(): void
    {
        $_GET = [];
        $_POST = [];
        $_SESSION = [];
        unset($_SERVER['HTTP_HX_BOOSTED']);
    }

    private function buildController(
        ?\Utilities\NukeCompat $nukeCompat = null,
        ?TradingViewInterface $view = null,
        ?TradingServiceInterface $service = null,
        ?TradeAutoRejectServiceInterface $autoReject = null,
        ?AuthServiceInterface $authService = null,
        ?TeamIdentityRepositoryInterface $teamIdentityRepo = null,
    ): TradingController {
        return new TradingController(
            $service ?? $this->stubService,
            $this->stubOfferRepo,
            $this->stubTradeOffer,
            $view ?? self::createStub(TradingViewInterface::class),
            $teamIdentityRepo ?? $this->stubTeamIdentityRepo,
            $nukeCompat ?? self::createStub(\Utilities\NukeCompat::class),
            $this->mockDb,
            self::createStub(TradeExecutionServiceInterface::class),
            $authService ?? self::createStub(AuthServiceInterface::class),
            autoReject: $autoReject,
        );
    }

    public function testRedirectsToLoginWhenUserNotAuthenticated(): void
    {
        $loginBoxCalled = false;
        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(false);
        $nukeCompat->method('loginBox')->willReturnCallback(function () use (&$loginBoxCalled): void {
            $loginBoxCalled = true;
        });

        $controller = $this->buildController(nukeCompat: $nukeCompat);
        $controller->handleTradeReview(null);

        $this->assertTrue($loginBoxCalled);
    }

    public function testClosedTradingPassesThisTeamsNotesToTheView(): void
    {
        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(true);
        $authService = self::createStub(AuthServiceInterface::class);
        $authService->method('getUsername')->willReturn('gm');
        $this->stubTeamIdentityRepo->method('getTeamnameFromUsername')->willReturn('Metros');

        $autoReject = $this->createMock(TradeAutoRejectServiceInterface::class);
        $autoReject->expects($this->once())->method('reviewNotes')
            ->with([], 'Metros')
            ->willReturn(['deadOfferIds' => [], 'notes' => [7 => ['note' => 'note', 'items' => []]]]);

        $view = $this->createMock(TradingViewInterface::class);
        $view->expects($this->once())->method('renderTradesClosed')
            ->with(self::anything(), [7 => ['note' => 'note', 'items' => []]], 'note_dismissed', null)
            ->willReturn('<p>closed</p>');

        // The boosted-request layout needs no theme. Its footer flushes one buffer, hence two.
        $_SERVER['HTTP_HX_BOOSTED'] = 'true';
        $GLOBALS['sitename'] = 'IBL';
        $GLOBALS['pagetitle'] = '';
        // Close trading on the one season instance the controller will read.
        \Season\SharedSeason::enable();
        \Season\SharedSeason::get($this->mockDb)->allowTrades = 'No';
        $_GET['result'] = 'note_dismissed';
        ob_start();
        ob_start();
        try {
            $this->buildController(
                nukeCompat: $nukeCompat,
                view: $view,
                authService: $authService,
                autoReject: $autoReject,
            )->handleTradeReview('gm');
        } finally {
            $html = (string) ob_get_clean();
            \Season\SharedSeason::disable();
            unset($_GET['result'], $_SERVER['HTTP_HX_BOOSTED'], $GLOBALS['sitename'], $GLOBALS['pagetitle']);
        }

        self::assertStringContainsString('<p>closed</p>', $html);
    }

    public function testUnauthenticatedDismissShowsLoginAndKeepsTheNote(): void
    {
        $token = CsrfGuard::generateRawToken('trade_dismiss');
        $_POST['_csrf_token'] = $token;

        $nukeCompat = self::createMock(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(false);
        $nukeCompat->expects(self::once())->method('loginBox');

        $autoReject = self::createMock(TradeAutoRejectServiceInterface::class);
        $autoReject->expects(self::never())->method('dismiss');

        $this->buildController(nukeCompat: $nukeCompat, autoReject: $autoReject)
            ->dismissTradeNote(null, ['offer' => '5', '_csrf_token' => $token]);
    }

    public function testDismissUsesTheSessionTeamAndNotThePostedOne(): void
    {
        $token = CsrfGuard::generateRawToken('trade_dismiss');
        $_POST['_csrf_token'] = $token;

        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(true);
        $authService = self::createStub(AuthServiceInterface::class);
        $authService->method('getUsername')->willReturn('gm_metros');
        $teamIdentityRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->method('getTeamnameFromUsername')->willReturn('Metros');

        // Throwing stops the run before the redirect, which exits the process.
        $autoReject = self::createMock(TradeAutoRejectServiceInterface::class);
        $autoReject->expects(self::once())
            ->method('dismiss')
            ->with(5, 'Metros')
            ->willThrowException(new \RuntimeException('dismiss_reached'));

        $this->expectExceptionMessageIsOrContains('dismiss_reached');

        $this->buildController(
            nukeCompat: $nukeCompat,
            autoReject: $autoReject,
            authService: $authService,
            teamIdentityRepo: $teamIdentityRepo,
        )->dismissTradeNote('gm_metros', ['offer' => '5', 'team' => 'Stars', '_csrf_token' => $token]);
    }

    /**
     * @param array<string, mixed> $query
     */
    #[DataProvider('reviewQueryProvider')]
    public function testReviewPagePassesOnlyTextQueryValuesToTheView(array $query, ?string $result, ?string $error): void
    {
        $_GET = $query;
        // A boosted request prints a short header, so the test needs no theme files.
        $_SERVER['HTTP_HX_BOOSTED'] = 'true';

        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(true);

        $received = null;
        $view = self::createStub(TradingViewInterface::class);
        $view->method('renderTradeReview')->willReturnCallback(
            static function (array $pageData) use (&$received): never {
                $received = $pageData;

                throw new \RuntimeException('view_reached');
            }
        );

        ob_start();
        try {
            $this->buildController(nukeCompat: $nukeCompat, view: $view)->handleTradeReview('gm_metros');
            self::fail('The review view was not reached');
        } catch (\RuntimeException $e) {
            self::assertSame('view_reached', $e->getMessage());
        } finally {
            ob_end_clean();
        }

        self::assertIsArray($received);
        self::assertSame($result, $received['result']);
        self::assertSame($error, $received['error']);
    }

    /**
     * @return array<string, array{array<string, mixed>, ?string, ?string}>
     */
    public static function reviewQueryProvider(): array
    {
        return [
            'text values' => [['result' => 'note_dismissed', 'error' => 'Try again'], 'note_dismissed', 'Try again'],
            'missing values' => [[], null, null],
            'array values' => [['result' => ['x'], 'error' => ['y']], null, null],
        ];
    }

    public function testImplementsInterface(): void
    {
        self::assertContains(
            \Trading\Contracts\TradingControllerInterface::class,
            (array) class_implements(TradingController::class)
        );
    }
}
