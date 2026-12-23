<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Trading\TradeNoteView;

/**
 * @covers \Trading\TradeNoteView
 */
class TradeNoteViewTest extends TestCase
{
    protected function setUp(): void
    {
        $_SESSION = [];
    }

    public function testNoNotesRenderNothing(): void
    {
        self::assertSame('', (new TradeNoteView())->render([]));
        self::assertSame([], $_SESSION, 'No card means no form token');
    }

    public function testNoteCardOffersOnlyDismiss(): void
    {
        $html = (new TradeNoteView())->render([7 => "First line\nSecond line"]);

        self::assertStringContainsString('data-trade-note="7"', $html);
        self::assertStringContainsString('<p>First line</p>', $html);
        self::assertStringContainsString('<p>Second line</p>', $html);
        self::assertSame(1, substr_count($html, '<button'));
        self::assertStringContainsString('>Dismiss</button>', $html);
        self::assertStringContainsString('action="/ibl5/modules/Trading/dismisstradenote.php"', $html);
        self::assertStringNotContainsString('tradeaccept', $html);
    }

    public function testNoteCardEscapesPlayerAndTeamNames(): void
    {
        $html = (new TradeNoteView())->render([7 => 'The <b>Stars</b> put <script>x</script> on waivers.']);

        self::assertStringNotContainsString('<script>', $html);
        self::assertStringNotContainsString('<b>', $html);
        self::assertStringContainsString('&lt;script&gt;', $html);
    }

    public function testAllCardsShareOneToken(): void
    {
        $html = (new TradeNoteView())->render([8 => 'b', 7 => 'a']);

        preg_match_all('/name="_csrf_token" value="([^"]+)"/', $html, $matches);
        self::assertCount(2, $matches[1]);
        self::assertSame($matches[1][0], $matches[1][1]);
    }
}
