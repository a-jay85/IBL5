<?php

declare(strict_types=1);

namespace LeagueControlPanel;

use LeagueControlPanel\Contracts\LeagueControlPanelViewInterface;
use PageLayout\PageLayout;
use Security\HtmlSanitizer;

/**
 * @see LeagueControlPanelViewInterface
 */
class LeagueControlPanelView implements LeagueControlPanelViewInterface
{
    /**
     * @see LeagueControlPanelViewInterface::render()
     */
    public function render(array $leagueConfig, string $currentLeague, array $panelData, ?string $resultMessage, bool $resultSuccess): string
    {
        ob_start();
        ?>
<!DOCTYPE html>
<html lang="en">
<?= HtmlSanitizer::trusted($this->renderHead()) ?>
<body>
<main class="updater">
    <h1 class="updater__title">League Control Panel</h1>

    <?= HtmlSanitizer::trusted($this->renderFlashMessage($resultMessage, $resultSuccess)) ?>
    <?= HtmlSanitizer::trusted($this->renderLeagueSwitcher($leagueConfig, $currentLeague)) ?>

<?php if ($currentLeague === 'ibl'): ?>
    <div class="lcp-control-row"><a href="modules.php?name=LeagueControlPanel&amp;view=offseason">Offseason checklist</a></div>
<?php endif; ?>
    <form action="modules.php?name=LeagueControlPanel" method="POST">
        <input type="hidden" name="current_phase" value="<?= HtmlSanitizer::e($panelData['phase']) ?>">
        <?= \Security\CsrfGuard::generateToken('lcp_update_all') ?>
<?php if ($currentLeague !== 'ibl'): ?>
        <input type="hidden" name="league" value="olympics">
<?php endif; ?>

        <?= HtmlSanitizer::trusted($this->renderSeasonPhaseControls($currentLeague, $panelData)) ?>
        <?= HtmlSanitizer::trusted($this->renderPhaseControls($currentLeague, $panelData)) ?>

<?php if ($currentLeague === 'ibl'): ?>
        <section class="updater-section">
            <div class="updater-section__label">Quick Links</div>
            <div class="lcp-control-row">
                <a href="/ibl5/modules.php?name=SeasonHighs">Season Highs</a>
            </div>
        </section>

        <section class="updater-section">
            <div class="updater-section__label">Discord Posting</div>
            <?= HtmlSanitizer::trusted($this->renderSimRecapPostingSelect($panelData)) ?>
        </section>

        <?= HtmlSanitizer::trusted($this->renderTriviaControls()) ?>
<?php endif; ?>
    </form>

    <a href="/ibl5/index.php" class="updater__return underline">Return to IBL</a>
</main>
</body>
</html>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{short_name: string, full_name: string} $leagueConfig
     */
    private function renderLeagueSwitcher(array $leagueConfig, string $currentLeague): string
    {
        $badgeClass = $currentLeague === 'ibl' ? 'league-badge-ibl' : 'league-badge-olympics';

        ob_start();
        ?>
<div class="league-switcher-admin">
    <label>Current League:</label>
    <span class="ibl-chip league-badge <?= HtmlSanitizer::e($badgeClass) ?>"><?= HtmlSanitizer::e(strtoupper($leagueConfig['short_name'])) ?></span>
    <label>Switch to:</label>
    <select data-ibl-change="navigate" aria-label="Switch league" class="ibl-select ibl-select--auto">
        <option value="modules.php?name=LeagueControlPanel&amp;league=ibl"<?= $currentLeague === 'ibl' ? ' selected' : '' ?>>IBL</option>
        <option value="modules.php?name=LeagueControlPanel&amp;league=olympics"<?= $currentLeague === 'olympics' ? ' selected' : '' ?>>Olympics</option>
    </select>
</div>
        <?php
        return (string) ob_get_clean();
    }

    private function renderHead(): string
    {
        return "<head>\n"
            . "    <meta charset=\"UTF-8\">\n"
            . "    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n"
            . "    <title>IBLv5 Control Panel</title>\n"
            . '    ' . PageLayout::renderFontPreloadLinks() . "\n"
            . "    <link rel=\"stylesheet\" href=\"/ibl5/themes/IBL/style/style.css\">\n"
            . '    <script src="/ibl5/jslib/ui-actions.js?v='
            . HtmlSanitizer::e(filemtime(__DIR__ . '/../../jslib/ui-actions.js'))
            . "\" defer></script>\n"
            . "</head>\n";
    }

    private function renderFlashMessage(?string $message, bool $success): string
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

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderSeasonPhaseControls(string $currentLeague, array $panelData): string
    {
        if ($currentLeague !== 'ibl') {
            return '';
        }

        $phases = ['Preseason', 'HEAT', 'Regular Season', 'Playoffs', 'Draft', 'Free Agency'];

        ob_start();
        ?>
<section class="updater-section">
    <div class="updater-section__label">Season Phase</div>
    <div class="lcp-control-row">
        <select name="SeasonPhase" aria-label="Current season phase" class="ibl-select ibl-select--auto">
        <?php foreach ($phases as $phase): ?>
            <option value="<?= HtmlSanitizer::e($phase) ?>"<?= $panelData['phase'] === $phase ? ' selected' : '' ?>><?= HtmlSanitizer::e($phase) ?></option>
        <?php endforeach; ?>
        </select>
        <button type="submit" name="action" value="set_season_phase" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Season Phase</button>
    </div>
</section>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderPhaseControls(string $currentLeague, array $panelData): string
    {
        return match ($panelData['phase']) {
            'Preseason' => $this->renderPreseasonControls($currentLeague, $panelData),
            'HEAT' => $this->renderHeatControls($panelData),
            'Regular Season' => $this->renderRegularSeasonControls($currentLeague, $panelData),
            'Playoffs' => $this->renderPlayoffsControls($currentLeague, $panelData),
            'Draft' => $this->renderDraftControls($currentLeague, $panelData),
            'Free Agency' => $this->renderFreeAgencyControls($currentLeague, $panelData),
            default => '',
        };
    }

    private function renderUpdateAllButton(): string
    {
        ob_start();
        ?>
<div class="lcp-control-row">
    <button type="submit" formaction="/ibl5/scripts/updateAllTheThings.php" formmethod="post" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Update All The Things</button>
</div>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderPreseasonControls(string $currentLeague, array $panelData): string
    {
        ob_start();
        ?>
<section class="updater-section">
    <div class="updater-section__label">Preseason Operations</div>
    <?= HtmlSanitizer::trusted($this->renderUpdateAllButton()) ?>
    <div class="lcp-note">Upload sim backup to <strong>backups/</strong> before running</div>
    <div class="lcp-control-row">
        <input type="number" name="SimLengthInDays" aria-label="Sim length in days" min="1" max="180" size="3" value="<?= HtmlSanitizer::e((string) $panelData['simLengthInDays']) ?>" data-ibl-no-enter class="ibl-input ibl-input--sm w-20">
        <button type="submit" name="action" value="set_sim_length" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Sim Length in Days</button>
    </div>
    <div class="lcp-note">You must click the button — pressing Enter will not work</div>
<?php if ($currentLeague === 'ibl'): ?>
    <?= HtmlSanitizer::trusted($this->renderWaiversSelect($panelData)) ?>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="set_waivers_to_free_agents" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set all players on waivers to Free Agents and reset their Bird years</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="delete_outdated_buyouts_cash" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Delete All Outdated Buyouts and Cash Considerations</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="reset_contract_extensions" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Reset All Contract Extensions</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="reset_mles_lles" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Reset All MLEs/LLEs</button>
    </div>
    <?= HtmlSanitizer::trusted($this->renderActivePlayersExport()) ?>
<?php endif; ?>
</section>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderHeatControls(array $panelData): string
    {
        ob_start();
        ?>
<section class="updater-section">
    <div class="updater-section__label">HEAT Operations</div>
    <?= HtmlSanitizer::trusted($this->renderUpdateAllButton()) ?>
    <div class="lcp-note">Upload sim backup to <strong>backups/</strong> before running</div>
    <div class="lcp-control-row">
        <input type="number" name="SimLengthInDays" aria-label="Sim length in days" min="1" max="180" size="3" value="<?= HtmlSanitizer::e((string) $panelData['simLengthInDays']) ?>" data-ibl-no-enter class="ibl-input ibl-input--sm w-20">
        <button type="submit" name="action" value="set_sim_length" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Sim Length in Days</button>
    </div>
    <div class="lcp-note">You must click the button — pressing Enter will not work</div>
</section>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderRegularSeasonControls(string $currentLeague, array $panelData): string
    {
        ob_start();
        ?>
<section class="updater-section">
    <div class="updater-section__label">Regular Season Operations</div>
    <?= HtmlSanitizer::trusted($this->renderUpdateAllButton()) ?>
    <div class="lcp-note">Upload sim backup to <strong>backups/</strong> before running</div>
    <div class="lcp-control-row">
        <input type="number" name="SimLengthInDays" aria-label="Sim length in days" min="1" max="180" size="3" value="<?= HtmlSanitizer::e((string) $panelData['simLengthInDays']) ?>" data-ibl-no-enter class="ibl-input ibl-input--sm w-20">
        <button type="submit" name="action" value="set_sim_length" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Sim Length in Days</button>
    </div>
    <div class="lcp-note">You must click the button — pressing Enter will not work</div>
<?php if ($currentLeague === 'ibl'): ?>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="reset_asg_voting" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Reset All-Star Voting</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="reset_eoy_voting" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Reset End of the Year Voting</button>
    </div>
    <?= HtmlSanitizer::trusted($this->renderTradesSelect($panelData)) ?>
    <?= HtmlSanitizer::trusted($this->renderDraftLinkSelect($panelData)) ?>
<?php endif; ?>
</section>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderPlayoffsControls(string $currentLeague, array $panelData): string
    {
        ob_start();
        ?>
<section class="updater-section">
    <div class="updater-section__label">Playoffs Operations</div>
    <?= HtmlSanitizer::trusted($this->renderUpdateAllButton()) ?>
    <div class="lcp-note">Upload sim backup to <strong>backups/</strong> before running</div>
    <div class="lcp-control-row">
        <input type="number" name="SimLengthInDays" aria-label="Sim length in days" min="1" max="180" size="3" value="<?= HtmlSanitizer::e((string) $panelData['simLengthInDays']) ?>" data-ibl-no-enter class="ibl-input ibl-input--sm w-20">
        <button type="submit" name="action" value="set_sim_length" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Sim Length in Days</button>
    </div>
    <div class="lcp-note">You must click the button — pressing Enter will not work</div>
<?php if ($currentLeague === 'ibl'): ?>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="reset_eoy_voting" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Reset End of the Year Voting</button>
    </div>
    <div class="lcp-control-row">
        <a href="/ibl5/import-demands.php">Free Agency Demands CSV Uploader</a>
    </div>
    <?= HtmlSanitizer::trusted($this->renderDraftClassUploadLink()) ?>
    <?= HtmlSanitizer::trusted($this->renderDraftLinkSelect($panelData)) ?>
    <?= HtmlSanitizer::trusted($this->renderAwardsControls($panelData)) ?>
<?php endif; ?>
</section>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderDraftControls(string $currentLeague, array $panelData): string
    {
        if ($currentLeague !== 'ibl') {
            return '';
        }

        ob_start();
        ?>
<section class="updater-section">
    <div class="updater-section__label">Draft Operations</div>
    <?= HtmlSanitizer::trusted($this->renderWaiversSelect($panelData)) ?>
    <?= HtmlSanitizer::trusted($this->renderAwardsControls($panelData)) ?>
    <?= HtmlSanitizer::trusted($this->renderDraftClassUploadLink()) ?>
</section>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderFreeAgencyControls(string $currentLeague, array $panelData): string
    {
        if ($currentLeague !== 'ibl') {
            return '';
        }

        ob_start();
        ?>
<section class="updater-section">
    <div class="updater-section__label">Free Agency Operations</div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="delete_draft_placeholders" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Delete Draft Player Placeholders</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="delete_outdated_buyouts_cash" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Delete All Outdated Buyouts and Cash Considerations</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="reset_contract_extensions" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Reset All Contract Extensions</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="reset_mles_lles" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Reset All MLEs/LLEs</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="set_fa_factors_pfw" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Free Agency factors for PFW</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="update_tradition" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Free Agency factors for Tradition</button>
    </div>
    <div class="lcp-control-row">
        <a href="/ibl5/import-demands.php">Free Agency Demands CSV Uploader</a>
    </div>
    <?= HtmlSanitizer::trusted($this->renderActivePlayersExport()) ?>
    <?= HtmlSanitizer::trusted($this->renderFaNotificationsSelect($panelData)) ?>
    <?= HtmlSanitizer::trusted($this->renderWaiversSelect($panelData)) ?>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="set_waivers_to_free_agents" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set all players on waivers to Free Agents and reset their Bird years</button>
    </div>
</section>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * Export button: fetches the CSV URL, triggers the download, then swaps
     * the spinner for a link so the admin can grab another copy.
     */
    private function renderActivePlayersExport(): string
    {
        ob_start();
        ?>
<div class="lcp-control-row" id="lcp-active-players-export">
    <button type="button" class="ibl-btn ibl-btn--secondary ibl-btn--sm" data-export="active_players" data-csrf-token="<?= HtmlSanitizer::e(\Security\CsrfGuard::generateRawToken('lcp_export_active_players')) ?>">Export .csv of all non-retired players</button>
    <span class="updater-step__spinner" hidden></span>
    <span class="lcp-export-result"></span>
</div>
<script>
(function () {
    var row = document.getElementById('lcp-active-players-export');
    var button = row.querySelector('button');
    var spinner = row.querySelector('.updater-step__spinner');
    var result = row.querySelector('.lcp-export-result');

    button.addEventListener('click', function () {
        button.disabled = true;
        spinner.hidden = false;
        result.textContent = '';

        var body = new FormData();
        body.append('export', button.dataset.export);
        body.append('_csrf_token', button.dataset.csrfToken);

        fetch('modules.php?name=LeagueControlPanel', {method: 'POST', body: body, credentials: 'same-origin', headers: {'Accept': 'application/json'}})
            .then(function (response) {
                return response.json().then(function (data) {
                    if (data.csrfToken) {
                        button.dataset.csrfToken = data.csrfToken;
                    }
                    if (!response.ok || !data.url) {
                        throw new Error(data.error || 'Export failed.');
                    }
                    return data;
                });
            })
            .then(function (data) {
                var download = document.createElement('a');
                download.href = data.url;
                download.download = data.filename;
                document.body.appendChild(download);
                download.click();
                download.remove();

                var link = document.createElement('a');
                link.href = data.url;
                link.download = data.filename;
                link.textContent = data.filename;
                result.appendChild(link);
            })
            .catch(function (error) {
                result.textContent = error.message || 'Export failed.';
            })
            .finally(function () {
                spinner.hidden = true;
                button.disabled = false;
            });
    });
})();
</script>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderWaiversSelect(array $panelData): string
    {
        ob_start();
        ?>
<div class="lcp-control-row">
    <select name="Waivers" aria-label="Allow waiver moves" class="ibl-select ibl-select--auto">
        <option value="Yes"<?= $panelData['allowWaivers'] === 'Yes' ? ' selected' : '' ?>>Yes</option>
        <option value="No"<?= $panelData['allowWaivers'] === 'No' ? ' selected' : '' ?>>No</option>
    </select>
    <button type="submit" name="action" value="set_allow_waivers" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Allow Waiver Moves Status</button>
</div>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderTradesSelect(array $panelData): string
    {
        ob_start();
        ?>
<div class="lcp-control-row">
    <select name="Trades" aria-label="Allow trades" class="ibl-select ibl-select--auto">
        <option value="Yes"<?= $panelData['allowTrades'] === 'Yes' ? ' selected' : '' ?>>Yes</option>
        <option value="No"<?= $panelData['allowTrades'] === 'No' ? ' selected' : '' ?>>No</option>
    </select>
    <button type="submit" name="action" value="set_allow_trades" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Allow Trades Status</button>
</div>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderDraftLinkSelect(array $panelData): string
    {
        ob_start();
        ?>
<div class="lcp-control-row">
    <select name="ShowDraftLink" aria-label="Show draft link" class="ibl-select ibl-select--auto">
        <option value="On"<?= $panelData['showDraftLink'] === 'On' ? ' selected' : '' ?>>On</option>
        <option value="Off"<?= $panelData['showDraftLink'] === 'Off' ? ' selected' : '' ?>>Off</option>
    </select>
    <button type="submit" name="action" value="set_show_draft_link" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Show Draft Link Status</button>
</div>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderFaNotificationsSelect(array $panelData): string
    {
        ob_start();
        ?>
<div class="lcp-control-row">
    <select name="FANotifs" aria-label="Free agency notifications" class="ibl-select ibl-select--auto">
        <option value="On"<?= $panelData['freeAgencyNotifications'] === 'On' ? ' selected' : '' ?>>On</option>
        <option value="Off"<?= $panelData['freeAgencyNotifications'] === 'Off' ? ' selected' : '' ?>>Off</option>
    </select>
    <button type="submit" name="action" value="toggle_fa_notifications" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Toggle Free Agency Notifications</button>
</div>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderSimRecapPostingSelect(array $panelData): string
    {
        $onSelected = $panelData['simRecapPosting'] === 'On' ? ' selected' : '';
        $offSelected = $panelData['simRecapPosting'] === 'Off' ? ' selected' : '';
        ob_start();
        ?>
<div class="lcp-control-row" id="lcp-sim-recap-posting-row">
    <label for="lcp-sim-recap-posting">Sim recap Discord posting</label>
    <select name="SimRecapPosting" id="lcp-sim-recap-posting" class="ibl-select ibl-select--auto">
        <option value="On"<?= HtmlSanitizer::e($onSelected) ?>>On</option>
        <option value="Off"<?= HtmlSanitizer::e($offSelected) ?>>Off</option>
    </select>
    <span class="lcp-sim-recap-posting-state">Currently: <?= HtmlSanitizer::e($panelData['simRecapPosting']) ?></span>
    <button type="submit" name="action" value="set_sim_recap_posting" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Sim recap Discord posting</button>
</div>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * @param array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData
     */
    private function renderAwardsControls(array $panelData): string
    {
        ob_start();
        ?>
<div class="updater-section__label">Season Awards</div>
<div class="lcp-control-row">
    <button type="submit" name="action" value="generate_awards" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Generate Season Awards</button>
</div>
<div class="lcp-note">Requires Leaders.htm and completed EOY voting</div>
<?php if (!$panelData['hasFinalsMvp']): ?>
<div class="lcp-control-row">
    <input type="text" name="finals_mvp_name" aria-label="Finals MVP name" placeholder="Finals MVP name" class="ibl-input ibl-input--sm" maxlength="32">
    <button type="submit" name="action" value="set_finals_mvp" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Set Finals MVP</button>
</div>
<?php endif; ?>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * Shared by the Playoffs and Draft sections — the draft class arrives before the
     * draft, so the commissioner needs the uploader in both phases.
     */
    private function renderDraftClassUploadLink(): string
    {
        return '<div class="lcp-control-row"><a href="/ibl5/uploadDraftClass.php">Draft Class CSV Uploader</a></div>'
            . '<div class="lcp-control-row"><a href="/ibl5/collegeLookupReview.php">Review College Lookups</a></div>';
    }

    private function renderTriviaControls(): string
    {
        ob_start();
        ?>
<section class="updater-section">
    <div class="updater-section__label">Trivia Management</div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="activate_trivia" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Deactivate Player and Season Leaders modules for Trivia</button>
    </div>
    <div class="lcp-control-row">
        <button type="submit" name="action" value="deactivate_trivia" class="ibl-btn ibl-btn--secondary ibl-btn--sm">Activate Player and Season Leaders modules after Trivia</button>
    </div>
</section>
        <?php
        return (string) ob_get_clean();
    }
}
