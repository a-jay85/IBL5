<?php

declare(strict_types=1);

namespace OffseasonChecklist;

use PageLayout\PageLayout;
use Security\HtmlSanitizer;

/**
 * Renders the run-book page at modules.php?name=LeagueControlPanel&view=offseason.
 *
 * Every dynamic value goes through HtmlSanitizer::e(). The form holds one CSRF
 * token that both action buttons share.
 */
class OffseasonChecklistView
{
    public const CSRF_FORM_NAME = 'lcp_offseason';

    /**
     * @param list<array{step: OffseasonStep, status: ?bool, lastRun: ?array{ran_at: string, season_year: int, actor: ?string, summary: string}}> $rows
     */
    public function render(array $rows, ?string $flash, bool $flashSuccess): string
    {
        ob_start();
        ?>
<!DOCTYPE html>
<html lang="en">
<?= HtmlSanitizer::trusted($this->renderHead()) ?>
<body>
<main class="updater">
    <h1 class="updater__title">Offseason Checklist</h1>

    <?= HtmlSanitizer::trusted($this->renderFlash($flash, $flashSuccess)) ?>

    <form action="modules.php?name=LeagueControlPanel&amp;view=offseason" method="POST" data-ibl-confirm="Run this offseason step? It changes league data and this page cannot undo it.">
        <?= \Security\CsrfGuard::generateToken(self::CSRF_FORM_NAME) ?>
        <ol id="offseason-checklist">
<?php foreach ($rows as $row): ?>
            <?= HtmlSanitizer::trusted($this->renderRow($row)) ?>
<?php endforeach; ?>
        </ol>
    </form>

    <a href="modules.php?name=LeagueControlPanel" class="updater__return underline">Back to the Control Panel</a>
</main>
</body>
</html>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{step: OffseasonStep, status: ?bool, lastRun: ?array{ran_at: string, season_year: int, actor: ?string, summary: string}} $row
     */
    private function renderRow(array $row): string
    {
        $step = $row['step'];
        $statusKey = $row['status'] === null ? 'untracked' : ($row['status'] ? 'done' : 'pending');
        $statusText = $row['status'] === null ? 'Not tracked' : ($row['status'] ? 'Done' : 'Not done');

        $lastRun = $row['lastRun'];
        $summary = $lastRun['summary'] ?? '';

        ob_start();
        ?>
<li class="lcp-control-row" data-step-key="<?= HtmlSanitizer::e($step->key) ?>">
                <span class="offseason-step-label"><?= HtmlSanitizer::e($step->label) ?></span>
                <span class="offseason-step-status" data-status="<?= HtmlSanitizer::e($statusKey) ?>"><?= HtmlSanitizer::e($statusText) ?></span>
                <span class="offseason-step-last-run"><?php if ($lastRun === null): ?>Never<?php else: ?>Last run <?= HtmlSanitizer::e($lastRun['ran_at']) ?> for <?= HtmlSanitizer::e((string) $lastRun['season_year']) ?> by <?= HtmlSanitizer::e($lastRun['actor'] ?? 'unknown') ?>: <?= HtmlSanitizer::e($summary) ?><?php endif; ?></span>
<?php if ($step->kind === 'action'): ?>
                <button type="submit" name="offseason_action" value="<?= HtmlSanitizer::e($step->key) ?>" class="ibl-btn ibl-btn--secondary ibl-btn--sm" disabled data-ibl-confirm-submit>Run</button>
<?php elseif ($step->kind === 'link' && $step->target !== null): ?>
                <a href="<?= HtmlSanitizer::e($step->target) ?>">Open</a>
<?php else: ?>
                <span class="offseason-step-note">Runs in the sim updater</span>
<?php endif; ?>
            </li>
        <?php
        return (string) ob_get_clean();
    }

    private function renderHead(): string
    {
        return "<head>\n"
            . "    <meta charset=\"UTF-8\">\n"
            . "    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n"
            . "    <title>IBLv5 Offseason Checklist</title>\n"
            . '    ' . PageLayout::renderFontPreconnectLinks() . "\n"
            . "    <link rel=\"stylesheet\" href=\"/ibl5/themes/IBL/style/style.css\">\n"
            . '    <script src="/ibl5/jslib/ui-actions.js?v='
            . HtmlSanitizer::e(filemtime(__DIR__ . '/../../jslib/ui-actions.js'))
            . "\" defer></script>\n"
            . "</head>\n";
    }

    private function renderFlash(?string $message, bool $success): string
    {
        if ($message === null) {
            return '';
        }

        $alertClass = $success ? 'ibl-alert ibl-alert--success' : 'ibl-alert ibl-alert--error';

        ob_start();
        ?>
<div class="<?= HtmlSanitizer::e($alertClass) ?>">
    <strong><?= HtmlSanitizer::e($message) ?></strong>
</div>
        <?php
        return (string) ob_get_clean();
    }
}
