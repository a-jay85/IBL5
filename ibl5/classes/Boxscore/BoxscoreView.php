<?php

declare(strict_types=1);

namespace Boxscore;

use Boxscore\Contracts\BoxscoreViewInterface;
use Security\CsrfGuard;
use Security\HtmlSanitizer;

/**
 * BoxscoreView - Renders parse results and All-Star rename UI for scoParser
 *
 * Handles all HTML rendering for the scoParser page.
 *
 * @see BoxscoreProcessor For the processing logic
 */
class BoxscoreView implements BoxscoreViewInterface
{
    /** CSRF form-name prefix for the All-Star rename card. One form name per record id. */
    public const ALL_STAR_RENAME_CSRF_PREFIX = 'all_star_rename_';

    /**
     * Form name for one All-Star rename card. BoxscoreView mints the token under it and
     * scripts/allStarRename.php validates under it, so a token binds to its record.
     */
    public static function allStarRenameCsrfForm(int $recordId): string
    {
        return self::ALL_STAR_RENAME_CSRF_PREFIX . $recordId;
    }

    /**
     * Render parse results log
     *
     * @param array{success: bool, gamesInserted: int, gamesUpdated: int, gamesSkipped: int, linesProcessed: int, messages: list<string>, error?: string, gamesRejected?: int, rejectedGames?: list<RejectedGame>, sourceArchive?: string|null, operatingSeasonEndingYear?: int, operatingSeasonPhase?: string, outOfWindowGames?: int, rejectsRecorded?: int, scheduleGuardEnabled?: bool} $result
     * @return string HTML parse log
     */
    public function renderParseLog(array $result): string
    {
        ob_start();
        ?>
<div class="ibl-card sco-parse-result">
    <div class="ibl-card__header">
        <h2 class="ibl-card__title">Parse Results</h2>
    </div>
    <div class="ibl-card__body">
        <div class="sco-summary">
            <span class="ibl-badge ibl-badge--success"><?= (int) $result['gamesInserted'] ?> Inserted</span>
            <span class="ibl-badge ibl-badge--info"><?= (int) $result['gamesUpdated'] ?> Updated</span>
            <span class="ibl-badge ibl-badge--warning"><?= (int) $result['gamesSkipped'] ?> Skipped</span>
            <?php if (($result['gamesRejected'] ?? 0) > 0): ?>
            <span class="ibl-badge ibl-badge--error"><?= (int) $result['gamesRejected'] ?> Rejected</span>
            <?php endif; ?>
            <span class="sco-summary__lines"><?= (int) $result['linesProcessed'] ?> lines processed</span>
        </div>
        <?php if ($result['messages'] !== []): ?>
        <div class="sco-log">
            <?php foreach ($result['messages'] as $message): ?>
            <p class="sco-log__message"><?= HtmlSanitizer::safeHtmlOutput($message) ?></p>
            <?php endforeach; ?>
        </div>
        <?php endif; ?>
        <?php $rejectSummary = RejectSummary::fromRejects($result['rejectedGames'] ?? [], $result['sourceArchive'] ?? null); ?>
        <?php if (!$rejectSummary->isEmpty()): ?>
        <div class="ibl-alert ibl-alert--warning sco-rejects">
          <strong>Rejected (not written):</strong>
          <?= HtmlSanitizer::safeHtmlOutput($rejectSummary->headline()) ?>
          <ul class="sco-rejects__list">
            <?php foreach ($rejectSummary->triples() as $triple): ?>
            <li class="sco-rejects__item"><?= HtmlSanitizer::safeHtmlOutput($triple) ?></li>
            <?php endforeach; ?>
          </ul>
          <?php if ($rejectSummary->overflowCount() > 0): ?>
          <p class="sco-rejects__overflow">... and <?= HtmlSanitizer::safeHtmlOutput((string) $rejectSummary->overflowCount()) ?> more.</p>
          <?php endif; ?>
        </div>
        <?php endif; ?>
        <?php if (isset($result['error']) && $result['error'] !== ''): ?>
        <div class="ibl-alert ibl-alert--error"><strong>Error:</strong> <?= HtmlSanitizer::safeHtmlOutput($result['error']) ?></div>
        <?php endif; ?>
    </div>
</div>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * Render All-Star game processing results
     *
     * @param array{success: bool, messages: list<string>, skipped?: string} $result
     * @return string HTML output
     */
    public function renderAllStarLog(array $result): string
    {
        ob_start();

        if ($result['messages'] !== []) {
            ?>
<div class="ibl-card sco-parse-result">
    <div class="ibl-card__header">
        <h2 class="ibl-card__title">All-Star Weekend</h2>
    </div>
    <div class="ibl-card__body">
        <div class="sco-log">
            <?php foreach ($result['messages'] as $message): ?>
            <p class="sco-log__message"><?= HtmlSanitizer::safeHtmlOutput($message) ?></p>
            <?php endforeach; ?>
        </div>
    </div>
</div>
            <?php
        }

        return (string) ob_get_clean();
    }

    /**
     * Render the async rename UI for All-Star teams with default placeholder names
     *
     * @param list<array{id: int, date: string, name: string, seasonYear: int, teamLabel: string, players: list<string>}> $pendingRenames
     * @return string HTML output
     */
    public function renderAllStarRenameUI(array $pendingRenames): string
    {
        if ($pendingRenames === []) {
            return '';
        }

        ob_start();
        ?>
<div class="ibl-card sco-parse-result">
    <div class="ibl-card__header">
        <h2 class="ibl-card__title">All-Star Team Names</h2>
        <div class="ibl-card__subtitle">These All-Star teams need custom names</div>
    </div>
    <div class="ibl-card__body">
        <?php foreach ($pendingRenames as $entry): ?>
        <div class="all-star-rename" data-record-id="<?= (int) $entry['id'] ?>" data-csrf-token="<?= HtmlSanitizer::safeHtmlOutput(CsrfGuard::generateRawToken(self::allStarRenameCsrfForm((int) $entry['id']))) ?>">
            <h3 class="all-star-rename__heading">
                <?= (int) $entry['seasonYear'] ?> All-Star Game &mdash;
                <?= HtmlSanitizer::safeHtmlOutput($entry['teamLabel']) ?>
            </h3>
            <div class="all-star-rename__players">
                <?php foreach ($entry['players'] as $player): ?>
                <span class="ibl-chip ibl-chip--navy all-star-rename__chip"><?= HtmlSanitizer::safeHtmlOutput($player) ?></span>
                <?php endforeach; ?>
            </div>
            <div class="all-star-rename__form">
                <input type="text" class="all-star-rename__input" maxlength="32" placeholder="Team name&hellip;" />
                <button type="button" class="ibl-btn ibl-btn--primary all-star-rename__btn">Rename</button>
            </div>
            <div class="all-star-rename__status"></div>
        </div>
        <?php endforeach; ?>
    </div>
</div>
<script>
(function () {
    function escapeHtml(str) {
        var div = document.createElement('div');
        div.appendChild(document.createTextNode(str));
        return div.innerHTML;
    }

    var cards = document.querySelectorAll('.all-star-rename');
    for (var i = 0; i < cards.length; i++) {
        (function (card) {
            var btn = card.querySelector('.all-star-rename__btn');
            var input = card.querySelector('.all-star-rename__input');
            var status = card.querySelector('.all-star-rename__status');
            var recordId = card.getAttribute('data-record-id');

            btn.addEventListener('click', function () {
                var name = input.value.trim();
                if (name === '') {
                    status.innerHTML = '<span class="all-star-rename__error">Please enter a team name.</span>';
                    return;
                }

                btn.disabled = true;
                status.innerHTML = '<span class="all-star-rename__saving">Saving&hellip;</span>';

                var fd = new FormData();
                fd.append('renameTeamId', recordId);
                fd.append('renameTeamName', name);
                fd.append('_csrf_token', card.getAttribute('data-csrf-token') || '');

                fetch('/ibl5/scripts/allStarRename.php', { method: 'POST', body: fd })
                    .then(function (r) { return r.json(); })
                    .then(function (data) {
                        if (typeof data.csrfToken === 'string') {
                            card.setAttribute('data-csrf-token', data.csrfToken);
                        }
                        if (data.success) {
                            card.classList.add('all-star-rename--done');
                            status.innerHTML = '<span class="all-star-rename__success">Renamed to &ldquo;' + escapeHtml(name) + '&rdquo;</span>';
                            btn.style.display = 'none';
                            input.disabled = true;
                        } else {
                            btn.disabled = false;
                            status.innerHTML = '<span class="all-star-rename__error">' + escapeHtml(data.error || 'Rename failed.') + '</span>';
                        }
                    })
                    .catch(function (err) {
                        btn.disabled = false;
                        status.innerHTML = '<span class="all-star-rename__error">' + escapeHtml(String(err)) + '</span>';
                    });
            });
        })(cards[i]);
    }
})();
</script>
        <?php
        return (string) ob_get_clean();
    }

}
