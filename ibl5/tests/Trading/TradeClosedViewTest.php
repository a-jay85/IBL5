<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Season\Season;
use Trading\TradeClosedView;

class TradeClosedViewTest extends TestCase
{
    private TradeClosedView $view;

    protected function setUp(): void
    {
        $this->view = new TradeClosedView();
    }

    public function testRenderMatchesFacadeGolden(): void
    {
        $season = self::createStub(Season::class);
        $season->method('areWaiversAllowed')->willReturn(true);
        $html = $this->view->renderTradesClosed($season);
        $this->assertStringEqualsFile(
            __DIR__ . '/fixtures/trades-closed.golden.html',
            $html
        );
    }

    public function testRenderWhenWaiversNotAllowed(): void
    {
        $season = self::createStub(Season::class);
        $season->method('areWaiversAllowed')->willReturn(false);
        $html = $this->view->renderTradesClosed($season);
        $this->assertStringContainsString('waiver wire is also closed', $html);
    }

    public function testClosedPageShowsNotesWithDismissOnly(): void
    {
        $_SESSION = [];
        $season = self::createStub(Season::class);
        $html = $this->view->renderTradesClosed($season, [7 => 'The Stars put Al Ash on waivers.'], 'note_dismissed');

        $this->assertStringContainsString('Note dismissed.', $html);
        $this->assertStringContainsString('data-trade-note="7"', $html);
        $this->assertStringContainsString('The Stars put Al Ash on waivers.', $html);
        $this->assertMatchesRegularExpression(
            '~<div class="trading-review-wrapper"><div class="trading-review-offers"><section .*</section>\s*</div></div>Sorry~s',
            $html,
            'The note cards sit inside the width-limited wrapper',
        );
        $this->assertStringContainsString('name="tradedismiss"', $html);
        $this->assertStringContainsString('trades are not allowed right now', $html);
        $this->assertSame(1, substr_count($html, '<form'));
        $this->assertStringNotContainsString('tradeaccept', $html);
        $this->assertStringNotContainsString('tradereject', $html);
        $this->assertStringNotContainsString('offertrade', $html);
    }
}
