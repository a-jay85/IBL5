<?php

declare(strict_types=1);

namespace Trading;

use Security\CsrfGuard;
use Security\HtmlSanitizer;

/**
 * Called-off trade offers. Each card shows why the offer ended, then the whole offer,
 * with one button at the bottom: Dismiss.
 *
 * @phpstan-import-type TradeNote from \Trading\Contracts\TradeNoteRepositoryInterface
 */
class TradeNoteView
{
    /**
     * @param array<int, TradeNote> $notes Keyed by trade offer ID
     */
    public function render(array $notes): string
    {
        if ($notes === []) {
            return '';
        }

        // One token for every card, for the same MAX_TOKENS reason as the offer cards.
        $dismissToken = CsrfGuard::generateRawToken('trade_dismiss');

        $card = new TradeOfferCardView();
        $html = '';
        foreach ($notes as $offerId => $note) {
            $html .= $card->renderCalledOff(
                $offerId,
                $this->renderMessage($note) . $this->renderOffer($card, $note),
                $this->renderDismissForm($offerId, $dismissToken)
            );
        }

        return $html;
    }

    private function renderDismissForm(int $offerId, string $dismissToken): string
    {
        ob_start();
        ?>
        <form name="tradedismiss" method="post" action="/ibl5/modules/Trading/dismisstradenote.php" class="trade-offer-card__form">
            <input type="hidden" name="_csrf_token" value="<?= HtmlSanitizer::e($dismissToken) ?>">
            <input type="hidden" name="offer" value="<?= HtmlSanitizer::e($offerId) ?>">
            <button type="submit" class="ibl-btn ibl-btn--neutral">Dismiss</button><?php /* design-ok: the owner asked for a gray button at the bottom of the card, the same size as Accept and Reject on live cards */ ?>

        </form>
        <?php
        return rtrim((string) ob_get_clean(), ' ');
    }

    /**
     * A note saved before the items column has its whole offer in the text, so nothing follows it.
     *
     * @param TradeNote $note
     */
    private function renderMessage(array $note): string
    {
        ob_start();
        ?>
    <div class="trade-offer-card__message">
<?php foreach (explode("\n", $note['note']) as $line): ?>
        <p><?= HtmlSanitizer::e($line) ?></p>
<?php endforeach; ?>
    </div>
        <?php
        return rtrim((string) ob_get_clean(), ' ');
    }

    /**
     * The offer sits in its own block, so it reads apart from the reasons above it.
     *
     * @param TradeNote $note
     */
    private function renderOffer(TradeOfferCardView $card, array $note): string
    {
        if ($note['items'] === null) {
            return '';
        }

        return "    <div class=\"trade-offer-card__offer\">\n        <p>The offer was:</p>\n"
            . $card->renderItems($note['items']) . "    </div>\n";
    }
}
