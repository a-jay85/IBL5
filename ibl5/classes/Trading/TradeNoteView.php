<?php

declare(strict_types=1);

namespace Trading;

use Security\CsrfGuard;
use Security\HtmlSanitizer;

/**
 * Cards that tell a GM why a trade offer was called off. Each has one button: Dismiss.
 */
class TradeNoteView
{
    /**
     * @param array<int, string> $notes Note text keyed by trade offer ID, one line per paragraph
     */
    public function render(array $notes): string
    {
        if ($notes === []) {
            return '';
        }

        // One token for every card, for the same MAX_TOKENS reason as the offer cards.
        $dismissToken = CsrfGuard::generateRawToken('trade_dismiss');

        ob_start();
        foreach ($notes as $offerId => $note): ?>
<section class="d-card d-card-border bg-base-200 mb-6" data-trade-note="<?= HtmlSanitizer::e($offerId) ?>" aria-label="Note about trade offer #<?= HtmlSanitizer::e($offerId) ?>">
    <div class="d-card-body">
<?php foreach (explode("\n", $note) as $line): ?>
        <p><?= HtmlSanitizer::e($line) ?></p>
<?php endforeach; ?>
        <form name="tradedismiss" method="post" action="/ibl5/modules/Trading/dismisstradenote.php">
            <input type="hidden" name="_csrf_token" value="<?= HtmlSanitizer::e($dismissToken) ?>">
            <input type="hidden" name="offer" value="<?= HtmlSanitizer::e($offerId) ?>">
            <button type="submit" class="d-btn d-btn-primary d-btn-sm">Dismiss</button>
        </form>
    </div>
</section>
<?php endforeach;

        return (string) ob_get_clean();
    }
}
