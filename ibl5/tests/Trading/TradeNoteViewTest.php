<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\TradeOfferGrouperInterface;
use Trading\DeadTradeOfferFinder;
use Trading\TradeNoteView;
use Trading\TradeOfferCardView;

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
        $html = (new TradeNoteView())->render([7 => self::note("First line\nSecond line")]);

        self::assertStringContainsString('data-trade-note="7"', $html);
        self::assertStringContainsString('<p>First line</p>', $html);
        self::assertStringContainsString('<p>Second line</p>', $html);
        self::assertSame(1, substr_count($html, '<button'));
        self::assertStringContainsString('>Dismiss</button>', $html);
        self::assertStringContainsString('action="/ibl5/modules/Trading/dismisstradenote.php"', $html);
        self::assertStringNotContainsString('tradeaccept', $html);
    }

    public function testCardListsEveryItemAndOneGrayDismissButton(): void
    {
        $html = (new TradeNoteView())->render([7 => self::note('Why it ended.', [
            self::item('The Stars send PG Al Ash to the Metros.'),
            self::item('The Metros send the 2027 Bulls round 1 pick to the Stars.', 'Top 3 protected'),
            self::item('The Metros send 150 in cash to the Stars for 2025-2026.'),
        ])]);

        self::assertSame(1, substr_count($html, 'class="trade-offer-card"'));
        self::assertStringContainsString('<strong>Trade Offer #7</strong>', $html);
        foreach (['Why it ended.', 'The offer was:', 'Al Ash to the Metros.', '2027 Bulls round 1 pick', 'Top 3 protected', '150 in cash'] as $text) {
            self::assertStringContainsString($text, $html);
        }
        self::assertSame(1, substr_count($html, '<button'));
        self::assertStringContainsString('<button type="submit" class="ibl-btn ibl-btn--neutral">Dismiss</button>', $html);
        self::assertStringNotContainsString('Accept', $html);
        self::assertStringNotContainsString('Reject', $html);
    }

    public function testMessageComesBeforeTheItems(): void
    {
        $html = (new TradeNoteView())->render([7 => self::note('Why it ended.', [self::item('Al Ash moves.')])]);

        self::assertLessThan(strpos($html, 'Al Ash moves.'), strpos($html, 'Why it ended.'));
    }

    public function testNoStrayIndentFollowsTheFormOrTheMessage(): void
    {
        $view = new TradeNoteView();
        $withItems = $view->render([7 => self::note('Why.', [self::item('Al Ash moves.')])]);
        $textOnly = $view->render([7 => self::note('Why.')]);

        self::assertStringContainsString("    </div>\n    <div class=\"trade-offer-card__offer\">", $withItems);
        self::assertStringContainsString("    </div>\n    <div class=\"trade-offer-card__actions trade-offer-card__actions--bottom\">\n", $withItems);
        self::assertStringContainsString("    </div>\n    <div class=\"trade-offer-card__actions trade-offer-card__actions--bottom\">\n", $textOnly);
        self::assertStringEndsWith("</form>\n    </div>\n</div>\n", $withItems);
        self::assertStringEndsWith("</form>\n    </div>\n</div>\n", $textOnly);
    }

    public function testDismissComesAfterTheLastItemAndItsNotesLine(): void
    {
        $html = (new TradeNoteView())->render([7 => self::note('Why.', [
            self::item('Al Ash moves.'),
            self::item('A pick moves.', 'Top 3 protected'),
        ])]);

        $dismiss = self::position($html, '>Dismiss</button>');
        self::assertLessThan($dismiss, self::position($html, 'A pick moves.'));
        self::assertLessThan($dismiss, self::position($html, 'Top 3 protected'));
    }

    public function testDismissComesAfterTheLastLineOfATextOnlyNote(): void
    {
        $html = (new TradeNoteView())->render([7 => self::note("Old note.\nThe offer was:\nThe Stars send Al Ash to the Metros.")]);

        self::assertLessThan(
            self::position($html, '>Dismiss</button>'),
            self::position($html, 'The Stars send Al Ash to the Metros.')
        );
    }

    public function testButtonRowAppearsOnceAtTheBottom(): void
    {
        $html = (new TradeNoteView())->render([7 => self::note('Why.', [self::item('Al Ash moves.')])]);

        self::assertSame(1, preg_match_all('/<div class="trade-offer-card__actions[ "]/', $html));
        self::assertStringContainsString("</strong>\n    </div>\n    <div class=\"trade-offer-card__message\">", $html);
    }

    public function testReasonsAndOfferAreSeparateBlocks(): void
    {
        $html = (new TradeNoteView())->render([7 => self::note('Why.', [self::item('Al Ash moves.')])]);

        self::assertMatchesRegularExpression(
            '~<div class="trade-offer-card__message">\s*<p>Why\.</p>\s*</div>\s*'
            . '<div class="trade-offer-card__offer">\s*<p>The offer was:</p>~',
            $html
        );
    }

    /** The note comes from the real finder, so a sentence the finder adds shows up here. */
    public function testOfferBlockWrapsTheItemLinesAndCloses(): void
    {
        $items = [self::item('Al Ash moves.'), self::item('Bo Birch moves.', 'Top 3 protected')];
        $html = (new TradeNoteView())->render([7 => self::note('Why it ended.', $items)]);

        self::assertStringContainsString(
            "    <div class=\"trade-offer-card__offer\">\n        <p>The offer was:</p>\n"
            . (new TradeOfferCardView())->renderItems($items)
            . "    </div>\n",
            $html,
        );
    }

    public function testCardFromTheFindersNoteReadsTopToBottom(): void
    {
        $html = (new TradeNoteView())->render([7 => self::finderNote()]);

        self::assertStringNotContainsString('Nothing in this offer', $html);
        self::assertSame(1, substr_count($html, 'Trade Offer #7</strong>'));
        $positions = [];
        foreach ([
            'Trade Offer #7</strong>',
            'This trade is no longer valid:',
            'The Stars no longer have Al Ash, who is now a free agent.',
            'The offer was:',
            'Al Ash moves.',
            '>Dismiss</button>',
        ] as $text) {
            $positions[] = self::position($html, $text);
        }
        $sorted = $positions;
        sort($sorted);
        self::assertSame($sorted, $positions);
    }

    private static function position(string $html, string $text): int
    {
        $position = strpos($html, $text);
        self::assertIsInt($position, "Card lacks: {$text}");

        return $position;
    }

    /** @return array{note: string, items: list<array{type: string, description: string, notes: string|null, from: string, to: string}>} */
    private static function finderNote(): array
    {
        $assets = self::createStub(TradeAssetRepositoryInterface::class);
        $assets->method('getPlayersByIds')->willReturn([10 => ['name' => 'Al Ash', 'teamid' => 0, 'ordinal' => 1, 'retired' => 0]]);
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturnCallback(
            static fn (string $name): int => $name === 'Metros' ? 1 : 2
        );
        $grouper = self::createStub(TradeOfferGrouperInterface::class);
        $grouper->method('describeItems')->willReturn([7 => [self::item('Al Ash moves.')]]);
        $finder = new DeadTradeOfferFinder(
            $assets,
            $teams,
            self::createStub(TradeCashRepositoryInterface::class),
            $grouper,
            static fn (): int => 2026,
            static fn (): bool => false,
        );

        $offer = $finder->findDead([[
            'tradeofferid' => 7, 'itemid' => 10, 'itemtype' => '1', 'trade_from' => 'Stars',
            'trade_to' => 'Metros', 'approval' => 'Metros', 'created_at' => '', 'updated_at' => '',
        ]])[7];

        return ['note' => $offer['notes'][1], 'items' => $offer['items']];
    }

    /** A note saved before the items column holds its whole offer in the text. */
    public function testTextOnlyNoteStillRendersWithItsDismissButton(): void
    {
        $html = (new TradeNoteView())->render([7 => self::note("Old note.\nThe offer was:\nThe Stars send Al Ash to the Metros.")]);

        self::assertStringContainsString('<p>Old note.</p>', $html);
        self::assertSame(1, substr_count($html, 'The offer was:'));
        self::assertStringNotContainsString('trade-offer-items', $html);
        self::assertStringContainsString('>Dismiss</button>', $html);
    }

    /**
     * @param list<array{type: string, description: string, notes: string|null, from: string, to: string}>|null $items
     * @return array{note: string, items: list<array{type: string, description: string, notes: string|null, from: string, to: string}>|null}
     */
    private static function note(string $note, ?array $items = null): array
    {
        return ['note' => $note, 'items' => $items];
    }

    /** @return array{type: string, description: string, notes: string|null, from: string, to: string} */
    private static function item(string $description, ?string $notes = null): array
    {
        return ['type' => 'player', 'description' => $description, 'notes' => $notes, 'from' => 'Stars', 'to' => 'Metros'];
    }

    public function testNoteCardEscapesPlayerAndTeamNames(): void
    {
        $html = (new TradeNoteView())->render([7 => self::note(
            'The <b>Stars</b> put <script>x</script> on waivers.',
            [self::item("The Stars send Shaq O'Neal <img src=x onerror=alert(1)> to the 76'ers.", "<i>n</i>")]
        )]);

        self::assertStringNotContainsString('<script>', $html);
        self::assertStringNotContainsString('<b>', $html);
        self::assertStringContainsString('&lt;script&gt;', $html);
        self::assertStringNotContainsString('<img', $html);
        self::assertStringNotContainsString('<i>', $html);
        self::assertStringContainsString("Shaq O'Neal", html_entity_decode($html, ENT_QUOTES | ENT_HTML5));
        self::assertStringNotContainsString('&amp;', $html, 'Names must not be escaped twice');
    }

    public function testAllCardsShareOneToken(): void
    {
        $html = (new TradeNoteView())->render([8 => self::note('b'), 7 => self::note('a', [])]);

        preg_match_all('/name="_csrf_token" value="([^"]+)"/', $html, $matches);
        self::assertCount(2, $matches[1]);
        self::assertSame($matches[1][0], $matches[1][1]);
    }
}
