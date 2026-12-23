<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Tests\WideUnit\Mocks\MockDatabase;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\TradingServiceInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradeOfferInterface;
use Trading\Contracts\TradingViewInterface;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\Contracts\TradeAutoRejectServiceInterface;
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
    }

    private function buildController(
        ?\Utilities\NukeCompat $nukeCompat = null,
        ?TradingViewInterface $view = null,
        ?TradingServiceInterface $service = null,
        ?AuthServiceInterface $authService = null,
        ?TradeAutoRejectServiceInterface $autoReject = null,
    ): TradingController {
        return new TradingController(
            $service ?? $this->stubService,
            $this->stubOfferRepo,
            $this->stubTradeOffer,
            $view ?? self::createStub(TradingViewInterface::class),
            $this->stubTeamIdentityRepo,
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
            ->willReturn(['deadOfferIds' => [], 'notes' => [7 => 'note']]);

        $view = $this->createMock(TradingViewInterface::class);
        $view->expects($this->once())->method('renderTradesClosed')
            ->with(self::anything(), [7 => 'note'], 'note_dismissed', null)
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

    public function testImplementsInterface(): void
    {
        self::assertContains(
            \Trading\Contracts\TradingControllerInterface::class,
            (array) class_implements(TradingController::class)
        );
    }
}
