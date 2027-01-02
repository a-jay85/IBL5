<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Trading\TradeOfferCardView;

/**
 * @covers \Trading\TradeOfferCardView
 */
class TradeOfferCardViewTest extends TestCase
{
    /** A live card keeps its button row under the heading. */
    public function testLiveCardMarkup(): void
    {
        self::assertSame(
            "<div class=\"trade-offer-card\">\n"
            . "    <div class=\"trade-offer-card__header\">\n"
            . "        <strong>Trade Offer #7</strong>\n"
            . "    </div>\n"
            . "    <div class=\"trade-offer-card__actions\">\n"
            . "<a>actions</a>\n"
            . "    </div>\n"
            . "<b>body</b>\n"
            . "</div>\n",
            (new TradeOfferCardView())->render(7, "<a>actions</a>\n", "<b>body</b>\n")
        );
    }
}
