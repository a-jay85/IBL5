<?php

declare(strict_types=1);

namespace Trading;

use Season\Season;
use Security\HtmlSanitizer;

/**
 * @phpstan-import-type TradeNote from \Trading\Contracts\TradeNoteRepositoryInterface
 */
class TradeClosedView
{
    /**
     * @see \Trading\Contracts\TradingViewInterface::renderTradesClosed()
     *
     * @param array<int, TradeNote> $tradeNotes Keyed by trade offer ID
     */
    public function renderTradesClosed(Season $season, array $tradeNotes = [], ?string $result = null, ?string $error = null): string
    {
        ob_start();
        echo \UI\AlertRenderer::fromCode($result, \Trading\TradeAlertMap::MAP, $error);
        echo HtmlSanitizer::trusted($this->renderTradeNotes($tradeNotes));
        echo 'Sorry, but trades are not allowed right now.';
        if ($season->areWaiversAllowed()) {
            echo '<br>Players may still be <a href="modules.php?name=Waivers&amp;action=add">Added From Waivers</a>';
            echo ' or they may be <a href="modules.php?name=Waivers&amp;action=waive">Waived</a>.';
        } else {
            echo '<br>The waiver wire is also closed.';
        }
        return (string) ob_get_clean();
    }

    /**
     * @param array<int, TradeNote> $notes Keyed by trade offer ID
     */
    private function renderTradeNotes(array $notes): string
    {
        $cards = (new TradeNoteView())->render($notes);
        if ($cards === '') {
            return '';
        }

        // The same width limit the cards have on the open page.
        return '<div class="trading-review-wrapper"><div class="trading-review-offers">' . $cards . '</div></div>';
    }
}
