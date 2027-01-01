<?php

declare(strict_types=1);

namespace UI\Tables;

use League\League;
use Player\Player;
use Player\PlayerImageHelper;
use Security\HtmlSanitizer;
use Team\Team;
use Season\Season;
use UI\Contracts\ContractsTableInterface;

/**
 * Contracts - Displays team contracts table
 *
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 * @phpstan-type ContractRow array{player: Player, con1: int, con2: int, con3: int, con4: int, con5: int, con6: int, isCashRow: bool}
 */
class Contracts implements ContractsTableInterface
{
    /**
     * Render the contracts table
     *
     * @param \mysqli $db Database connection
     * @param iterable<int, array<string, mixed>> $result Player result set
     * @param Team $team Team object
     * @param Season $season Season object
     * @param list<int> $starterPids Starter player IDs
     * @param list<int> $excludeFromCapPids PIDs to exclude from cap total sums (e.g. outgoing trade players)
     * @param bool $showActionLinks When false, Rookie Option / Contract Extension eligibility markers still render but are not clickable links (used when previewing another GM's roster in the Trading module)
     * @param bool $markExpiringRows When true, rows whose player has an expiring contract get the player-fa-expiring-row class (Team page during Draft/Free Agency only)
     * @return string HTML table
     */
    public static function render(\mysqli $db, iterable $result, Team $team, Season $season, array $starterPids = [], array $excludeFromCapPids = [], bool $showActionLinks = true, bool $markExpiringRows = false): string
    {
        $isFreeAgency = $season->isOffseasonPhase();
        // Contract extensions are only actionable during in-season phases. During
        // Draft and Free Agency, the eligibility marker still renders (so GMs can
        // see who will be eligible next season) but it renders as a non-clickable
        // span rather than a hyperlink to the negotiation form.
        $isExtensionActionablePhase = in_array($season->phase, ['Preseason', 'HEAT', 'Regular Season', 'Playoffs'], true);

        // Offseason (Draft / Free Agency) labels shift one year forward. Computed
        // locally: the Season is request-shared and must never be mutated here.
        $headerEndingYear = $season->endingYear + ($isFreeAgency ? 1 : 0);

        $cap1 = $cap2 = $cap3 = $cap4 = $cap5 = $cap6 = 0;
        /** @var list<ContractRow> $playerRows */
        $playerRows = [];

        foreach ($result as $plrRow) {
            /** @var PlayerRow $plrRow */
            $player = Player::withPlrRow($db, $plrRow);

            // Calculate contract year offset based on free agency phase
            $yearOffset = $isFreeAgency ? 1 : 0;

            // Build salary lookup from explicit properties
            $salaryByYear = [
                1 => $player->getContractYear1Salary() ?? 0,
                2 => $player->getContractYear2Salary() ?? 0,
                3 => $player->getContractYear3Salary() ?? 0,
                4 => $player->getContractYear4Salary() ?? 0,
                5 => $player->getContractYear5Salary() ?? 0,
                6 => $player->getContractYear6Salary() ?? 0,
            ];

            // Calculate contract values for each year
            /** @var array<int, int> $contracts */
            $contracts = [];
            for ($y = 1; $y <= 6; $y++) {
                $contractCurrentYear = $player->getContractCurrentYear() ?? 0;
                $yearNum = $contractCurrentYear + ($y - 1) + $yearOffset;
                if ($yearNum < 7) {
                    if ($contractCurrentYear === 0) {
                        $contracts[$y] = $salaryByYear[$y];
                    } else {
                        $contracts[$y] = $salaryByYear[$yearNum] ?? 0;
                    }
                } else {
                    $contracts[$y] = 0;
                }
            }

            $playerRows[] = [
                'player' => $player,
                'con1' => $contracts[1],
                'con2' => $contracts[2],
                'con3' => $contracts[3],
                'con4' => $contracts[4],
                'con5' => $contracts[5],
                'con6' => $contracts[6],
                'isCashRow' => (bool) ($plrRow['isCashRow'] ?? false),
            ];

            $pid = (int) ($plrRow['pid'] ?? 0);
            if (!in_array($pid, $excludeFromCapPids, true)) {
                $cap1 += $contracts[1];
                $cap2 += $contracts[2];
                $cap3 += $contracts[3];
                $cap4 += $contracts[4];
                $cap5 += $contracts[5];
                $cap6 += $contracts[6];
            }
        }

        ob_start();
        ?>
<table class="ibl-data-table team-table responsive-table contracts-table sortable" style="<?= \UI\TableStyles::inlineTeamVars($team->color1, $team->color2) ?>">
<?= self::renderHeader($headerEndingYear) ?>
    <tbody>
<?php foreach ($playerRows as $row): ?>
<?= self::renderPlayerRow($row, $season, $starterPids, $showActionLinks, $markExpiringRows, $isExtensionActionablePhase) ?>
<?php endforeach; ?>
    </tbody>
<?= self::renderFooter($cap1, $cap2, $cap3, $cap4, $cap5, $cap6) ?>
</table>
        <?php
        return (string) ob_get_clean();
    }

    /**
     * Header row. $endingYear is the already-shifted label year: render() adds 1
     * during Draft / Free Agency so the year labels move forward one season.
     */
    private static function renderHeader(int $endingYear): string
    {
        ob_start();
        ?>
    <thead>
        <tr>
            <th>Pos</th>
            <th class="sticky-col">Player</th>
            <th>Age</th>
            <th>Exp</th>
            <th class="sep-r-team">Bird</th>
            <th class="col-salary"><?= substr((string) ($endingYear - 1), -2) ?>-<?= substr((string) $endingYear, -2) ?></th>
            <th class="col-salary"><?= substr((string) $endingYear, -2) ?>-<?= substr((string) ($endingYear + 1), -2) ?></th>
            <th class="col-salary"><?= substr((string) ($endingYear + 1), -2) ?>-<?= substr((string) ($endingYear + 2), -2) ?></th>
            <th class="col-salary"><?= substr((string) ($endingYear + 2), -2) ?>-<?= substr((string) ($endingYear + 3), -2) ?></th>
            <th class="col-salary"><?= substr((string) ($endingYear + 3), -2) ?>-<?= substr((string) ($endingYear + 4), -2) ?></th>
            <th class="col-salary sep-r-team"><?= substr((string) ($endingYear + 4), -2) ?>-<?= substr((string) ($endingYear + 5), -2) ?></th>
            <th>Tal</th>
            <th>Skl</th>
            <th class="sep-r-team">Int</th>
            <th>Loy</th>
            <th>PFW</th>
            <th>PT</th>
            <th>Sec</th>
            <th>Trd</th>
        </tr>
    </thead>
<?php
        return (string) ob_get_clean();
    }

    /**
     * One <tr> for a player or cash-considerations row.
     *
     * @param ContractRow $row
     * @param list<int> $starterPids
     */
    private static function renderPlayerRow(array $row, Season $season, array $starterPids, bool $showActionLinks, bool $markExpiringRows, bool $isExtensionActionablePhase): string
    {
        $player = $row['player'];
        $isCashPlayer = $row['isCashRow'] || str_contains($player->getName() ?? '', '|');
        $canActOnContract = !$isCashPlayer && !$player->isOnWaivers();
        $hasRookieOption = $canActOnContract && $player->canRookieOption($season->phase);
        // Pass $season so eligibility reflects the incoming season's state during Draft / Free Agency.
        $hasExtension = $canActOnContract && !$hasRookieOption && $player->canRenegotiateContract($season);

        $hintActionUrl = '';
        $hintActionLabel = '';
        $renderHintAsLink = false;
        if ($hasRookieOption) {
            $hintActionUrl = 'modules.php?name=Player&amp;pa=rookieoption&amp;pid=' . (int)$player->getPlayerID() . '&amp;from=team';
            $hintActionLabel = 'Rookie Option';
            $renderHintAsLink = $showActionLinks;
        } elseif ($hasExtension) {
            $hintActionUrl = 'modules.php?name=Player&amp;pa=negotiate&amp;pid=' . (int)$player->getPlayerID();
            $hintActionLabel = 'Contract Extension';
            $renderHintAsLink = $showActionLinks && $isExtensionActionablePhase;
        }

        ob_start();
        ?>
        <tr<?= $row['isCashRow'] ? ' data-cash-row' : '' ?><?= (!$row['isCashRow'] && $markExpiringRows && $player->getNameStatusClass() === 'player-expiring') ? ' class="player-fa-expiring-row"' : '' ?>>
            <td><?= HtmlSanitizer::e($player->getPosition() ?? '') ?></td>
            <?= PlayerImageHelper::renderPlayerCell((int)$player->getPlayerID(), $player->getDecoratedName() ?? '', $starterPids, $player->getNameStatusClass()) ?>
            <td><?= (int)$player->getAge() ?></td>
            <td><?= (int)$player->getYearsOfExperience() ?></td>
            <td class="sep-r-team"><?= (int)$player->getBirdYears() ?></td>
            <td class="col-salary"><?= $row['con1'] ?></td>
<?= self::renderSalaryCells($row, $hasRookieOption || $hasExtension, $renderHintAsLink, $hintActionUrl, $hintActionLabel) ?>
            <td><?= (int)$player->getRatingTalent() ?></td>
            <td><?= (int)$player->getRatingSkill() ?></td>
            <td class="sep-r-team"><?= (int)$player->getRatingIntangibles() ?></td>
            <td><?= (int)$player->getFreeAgencyLoyalty() ?></td>
            <td><?= (int)$player->getFreeAgencyPlayForWinner() ?></td>
            <td><?= (int)$player->getFreeAgencyPlayingTime() ?></td>
            <td><?= (int)$player->getFreeAgencySecurity() ?></td>
            <td><?= (int)$player->getFreeAgencyTradition() ?></td>
        </tr>
<?php
        return (string) ob_get_clean();
    }

    /**
     * Salary cells for contract years 2-6. The twelve spaces before the opening
     * <?php if ?> and before the endif are emitted in both branches and are part
     * of the pinned output; keep them.
     *
     * @param ContractRow $row
     */
    private static function renderSalaryCells(array $row, bool $hasHint, bool $renderHintAsLink, string $hintActionUrl, string $hintActionLabel): string
    {
        ob_start();
        ?>
            <?php if ($hasHint): ?>
            <td class="col-salary contract-hint-cell" tabindex="0"><?= $row['con2'] === 0 ? '0*' : $row['con2'] ?><?php if ($renderHintAsLink): ?><a href="<?= $hintActionUrl ?>" class="contract-hint-link" data-no-abbreviate><?= $hintActionLabel ?></a><?php else: ?><span class="contract-hint-link" data-no-abbreviate><?= $hintActionLabel ?></span><?php endif; ?></td>
            <td class="col-salary contract-hint-cell" tabindex="0"><?= $row['con3'] ?></td>
            <td class="col-salary contract-hint-cell" tabindex="0"><?= $row['con4'] ?></td>
            <td class="col-salary contract-hint-cell" tabindex="0"><?= $row['con5'] ?></td>
            <td class="col-salary contract-hint-cell sep-r-team" tabindex="0"><?= $row['con6'] ?></td>
            <?php else: ?>
            <td class="col-salary"><?= $row['con2'] ?></td>
            <td class="col-salary"><?= $row['con3'] ?></td>
            <td class="col-salary"><?= $row['con4'] ?></td>
            <td class="col-salary"><?= $row['con5'] ?></td>
            <td class="col-salary sep-r-team"><?= $row['con6'] ?></td>
            <?php endif;
        return (string) ob_get_clean();
    }

    /**
     * Cap totals row plus the legend row.
     */
    private static function renderFooter(int $cap1, int $cap2, int $cap3, int $cap4, int $cap5, int $cap6): string
    {
        $hardCapMax = League::HARD_CAP_MAX;
        ob_start();
        ?>
    <tfoot>
        <tr>
            <td></td>
            <td class="sticky-col">Cap Totals</td>
            <td></td>
            <td></td>
            <td class="sep-r-team"></td>
            <td class="col-salary<?= $cap1 > $hardCapMax ? ' cap-exceeded' : '' ?>"><?= $cap1 ?></td>
            <td class="col-salary<?= $cap2 > $hardCapMax ? ' cap-exceeded' : '' ?>"><?= $cap2 ?></td>
            <td class="col-salary<?= $cap3 > $hardCapMax ? ' cap-exceeded' : '' ?>"><?= $cap3 ?></td>
            <td class="col-salary<?= $cap4 > $hardCapMax ? ' cap-exceeded' : '' ?>"><?= $cap4 ?></td>
            <td class="col-salary<?= $cap5 > $hardCapMax ? ' cap-exceeded' : '' ?>"><?= $cap5 ?></td>
            <td class="col-salary sep-r-team<?= $cap6 > $hardCapMax ? ' cap-exceeded' : '' ?>"><?= $cap6 ?></td>
            <td></td>
            <td></td>
            <td class="sep-r-team"></td>
            <td></td>
            <td></td>
            <td></td>
            <td></td>
            <td></td>
        </tr>
        <tr class="tfoot-legend">
            <td colspan="19" class="text-left">
                Key: &nbsp; <em>(Waived)*</em> &nbsp; Becomes Free Agent^ &nbsp; Eligible for Rookie Option/Extension 0* (hover/tap to reveal link)
            </td>
        </tr>
    </tfoot>
<?php
        return (string) ob_get_clean();
    }
}
