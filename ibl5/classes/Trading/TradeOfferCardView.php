<?php

declare(strict_types=1);

namespace Trading;

use Security\HtmlSanitizer;

/**
 * The frame and item list of a trade offer card. Live offers and called-off offers both use it,
 * so the two cards cannot drift apart.
 *
 * @phpstan-import-type TradeItemLine from \Trading\Contracts\TradeOfferGrouperInterface
 */
final class TradeOfferCardView
{
    /**
     * A live offer card: the button row sits under the heading.
     *
     * @param string $actionsHtml Safe HTML for the button row
     * @param string $bodyHtml Safe HTML for the part below the buttons
     */
    public function render(int $offerId, string $actionsHtml, string $bodyHtml): string
    {
        return $this->renderHeader($offerId, false)
            . $this->renderActions('trade-offer-card__actions', $actionsHtml)
            . $bodyHtml . "</div>\n";
    }

    /**
     * A called-off offer card: it reads top to bottom, so the button row comes last.
     *
     * @param string $bodyHtml Safe HTML for the part below the heading
     * @param string $actionsHtml Safe HTML for the button row
     */
    public function renderCalledOff(int $offerId, string $bodyHtml, string $actionsHtml): string
    {
        return $this->renderHeader($offerId, true)
            . $bodyHtml
            . $this->renderActions('trade-offer-card__actions trade-offer-card__actions--bottom', $actionsHtml)
            . "</div>\n";
    }

    private function renderActions(string $classes, string $actionsHtml): string
    {
        return '    <div class="' . HtmlSanitizer::e($classes) . "\">\n" . $actionsHtml . "    </div>\n";
    }

    private function renderHeader(int $offerId, bool $isCalledOff): string
    {
        ob_start();
        ?>
<div class="trade-offer-card"<?php if ($isCalledOff): ?> data-trade-note="<?= HtmlSanitizer::e($offerId) ?>" role="region" aria-label="Called-off trade offer #<?= HtmlSanitizer::e($offerId) ?>"<?php endif; ?>>
    <div class="trade-offer-card__header">
        <strong>Trade Offer #<?= HtmlSanitizer::e($offerId) ?></strong>
    </div>
        <?php
        return rtrim((string) ob_get_clean(), ' ');
    }

    /**
     * @param list<TradeItemLine> $items
     */
    public function renderItems(array $items): string
    {
        ob_start();
        ?>
    <div class="trade-offer-items">
<?php foreach ($items as $item): ?>
    <?php if ($item['description'] !== ''):
    ?>
        <p><?= HtmlSanitizer::safeHtmlOutput($item['description']) ?></p>
        <?php if ($item['notes'] !== null):
        ?>
            <p class="trade-offer-card__notes"><?= HtmlSanitizer::safeHtmlOutput($item['notes']) ?></p>
        <?php endif; ?>
    <?php endif; ?>
<?php endforeach; ?>
    </div>
        <?php
        return rtrim((string) ob_get_clean(), ' ');
    }
}
