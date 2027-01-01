<?php

declare(strict_types=1);

namespace Trading;

use Player\Views\TeamColorHelper;
use Security\HtmlSanitizer;
use Team\TeamTableService;
use UI\TableStyles;

/**
 * The "View" dropdown above a trade roster preview table.
 *
 * It is on the page before the first preview request, so a GM can pick a view
 * while that request loads and after it fails. trade-preview-view.js adds the
 * split options once the preview API has answered.
 */
final class TradePreviewViewDropdownView
{
    /**
     * @param string $id Unique id that ties the label to the select
     * @param string $color1 Previewed team's primary hex color (without #)
     * @param string $color2 Previewed team's secondary hex color (without #)
     */
    public static function render(string $id, string $color1, string $color2): string
    {
        $color = TableStyles::sanitizeColor($color1);
        ob_start();
        ?>
    <div class="trade-roster-preview__view" style="--team-color-primary: #<?= HtmlSanitizer::e($color) ?>; --team-color-on-primary: #<?= HtmlSanitizer::e(self::textColor($color1, $color2)) ?>;">
        <label class="d-label" for="<?= HtmlSanitizer::e($id) ?>">View</label>
        <select class="d-select" id="<?= HtmlSanitizer::e($id) ?>">
<?php foreach (TeamTableService::everyPhaseViews() as $value => $label): ?>
            <option value="<?= HtmlSanitizer::e($value) ?>"><?= HtmlSanitizer::e($label) ?></option>
<?php endforeach; ?>
        </select>
    </div>
<?php
        return (string) ob_get_clean();
    }

    /**
     * The team's secondary color when it reads at 4.5:1 or better on the
     * primary color, otherwise black or white.
     */
    public static function textColor(string $color1, string $color2): string
    {
        return TeamColorHelper::getReadableTextColor(
            TableStyles::sanitizeColor($color1),
            TableStyles::sanitizeColor($color2)
        );
    }
}
