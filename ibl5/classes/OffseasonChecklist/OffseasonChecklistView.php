<?php

declare(strict_types=1);

namespace OffseasonChecklist;

use PageLayout\PageLayout;
use Security\HtmlSanitizer;
use Utilities\NukeCompat;

/**
 * Renders the run-book page at modules.php?name=LeagueControlPanel&view=offseason.
 *
 * Every dynamic value goes through HtmlSanitizer::e(). The form holds one CSRF
 * token that both action buttons share.
 */
class OffseasonChecklistView
{
    public const CSRF_FORM_NAME = 'lcp_offseason';

    private NukeCompat $nukeCompat;

    public function __construct(?NukeCompat $nukeCompat = null)
    {
        $this->nukeCompat = $nukeCompat ?? new NukeCompat();
    }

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
<?php foreach ($rows as $index => $row): ?>
            <?= HtmlSanitizer::trusted($this->renderRow($row, $index + 1)) ?>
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
    private function renderRow(array $row, int $number): string
    {
        $step = $row['step'];
        $statusKey = $row['status'] === null ? 'untracked' : ($row['status'] ? 'done' : 'pending');
        $statusText = $row['status'] === null ? 'Not tracked' : ($row['status'] ? 'Done' : 'Not done');

        ob_start();
        ?>
<li class="lcp-step" data-step-key="<?= HtmlSanitizer::e($step->key) ?>">
                <span class="lcp-step-number"><?= HtmlSanitizer::e((string) $number) ?>.</span>
                <div class="lcp-control-row">
                <span class="lcp-step-label"><?= HtmlSanitizer::e($step->label) ?></span>
                <span class="lcp-step-status" data-status="<?= HtmlSanitizer::e($statusKey) ?>"><?= HtmlSanitizer::e($statusText) ?></span>
<?php if ($step->kind === 'action'): ?>
                <button type="submit" name="offseason_action" value="<?= HtmlSanitizer::e($step->key) ?>" class="d-btn d-btn-sm" disabled data-ibl-confirm-submit>Run</button>
                <?= HtmlSanitizer::trusted($this->renderLastRun($row['lastRun'])) ?>
<?php elseif ($step->kind === 'link' && $step->target !== null): ?>
                <a href="<?= HtmlSanitizer::e($step->target) ?>">Open</a>
<?php else: ?>
                <span class="lcp-step-note">Runs in the sim updater</span>
<?php endif; ?>
                </div>
            </li>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * The "Last run" line. Only action rows get one, because only a Run button on
     * this page writes the step log; a link or sim-updater step would always read
     * "never" even when its status says Done.
     *
     * The time is a <time class="local-time"> element that jslib/local-time.js
     * rewrites into the viewer's own timezone; without JS the UTC fallback shows.
     *
     * @param ?array{ran_at: string, season_year: int, actor: ?string, summary: string} $lastRun
     */
    private function renderLastRun(?array $lastRun): string
    {
        if ($lastRun === null) {
            return '<span class="lcp-step-last-run">Last run: never</span>';
        }

        $plainText = 'Last run: ' . $lastRun['ran_at'] . ' UTC for ' . $lastRun['season_year']
            . ' by ' . ($lastRun['actor'] ?? 'unknown') . ': ' . $lastRun['summary'];

        return '<span class="lcp-step-last-run" title="' . HtmlSanitizer::e($plainText) . '">Last run: '
            . $this->nukeCompat->formatLocalTime($lastRun['ran_at'])
            . ' for ' . HtmlSanitizer::e((string) $lastRun['season_year'])
            . ' by ' . HtmlSanitizer::e($lastRun['actor'] ?? 'unknown')
            . ': ' . HtmlSanitizer::e($lastRun['summary'])
            . '</span>';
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
            . '    <script src="/ibl5/jslib/local-time.js?v='
            . HtmlSanitizer::e(filemtime(__DIR__ . '/../../jslib/local-time.js'))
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
