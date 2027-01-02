<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Season\Season;
use Trading\TradeClosedView;
use Trading\TradeNoteView;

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
        $html = $this->view->renderTradesClosed($season, [7 => self::note()], 'note_dismissed');

        $this->assertStringContainsString('Trade offer dismissed.', $html);
        $this->assertStringContainsString('data-trade-note="7"', $html);
        $this->assertStringContainsString('The Stars put Al Ash on waivers.', $html);
        $this->assertMatchesRegularExpression(
            '~<div class="trading-review-wrapper"><div class="trading-review-offers"><div class="trade-offer-card" .*</div>\s*</div></div>Sorry~s',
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

    public function testClosedPageShowsTheWholeCalledOffCardWithDismissLast(): void
    {
        $_SESSION = [];
        $html = $this->view->renderTradesClosed(self::createStub(Season::class), [7 => self::note()]);

        $previous = -1;
        foreach ([
            'Trade Offer #7</strong>',
            '<p>This trade is no longer valid:</p>',
            '<p>The Stars put Al Ash on waivers.</p>',
            '<p>The offer was:</p>',
            'The Stars send PG Al Ash to the Metros.',
            'The Metros send the 2027 Metros Round 1 draft pick to the Stars.',
            '<button type="submit" class="ibl-btn ibl-btn--neutral">Dismiss</button>',
        ] as $text) {
            $position = strpos($html, $text);
            $this->assertIsInt($position, "Closed page lacks: {$text}");
            $this->assertGreaterThan($previous, $position, "Out of order: {$text}");
            $previous = $position;
        }
    }

    public function testClosedPageCardIsTheReviewPageCard(): void
    {
        $_SESSION = [];
        $notes = [7 => self::note(), 8 => ['note' => 'Old note.', 'items' => null]];
        $hideToken = static fn (string $html): string => (string) preg_replace('~(name="_csrf_token" value=")[^"]*~', '$1', $html);

        $closed = $this->view->renderTradesClosed(self::createStub(Season::class), $notes);

        $this->assertStringContainsString($hideToken((new TradeNoteView())->render($notes)), $hideToken($closed));
    }

    /** @return array{note: string, items: list<array{type: string, description: string, notes: string|null, from: string, to: string}>} */
    private static function note(): array
    {
        return [
            'note' => "This trade is no longer valid:\nThe Stars put Al Ash on waivers.",
            'items' => [
                ['type' => 'player', 'description' => 'The Stars send PG Al Ash to the Metros.', 'notes' => null, 'from' => 'Stars', 'to' => 'Metros'],
                ['type' => 'pick', 'description' => 'The Metros send the 2027 Metros Round 1 draft pick to the Stars.', 'notes' => null, 'from' => 'Metros', 'to' => 'Stars'],
            ],
        ];
    }
}
