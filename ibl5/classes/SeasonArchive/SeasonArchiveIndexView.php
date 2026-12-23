<?php

declare(strict_types=1);

namespace SeasonArchive;

use SeasonArchive\Contracts\SeasonArchiveIndexViewInterface;
use SeasonArchive\Contracts\SeasonArchiveServiceInterface;

/**
 * SeasonArchiveIndexView - HTML rendering for the season archive index page
 *
 * Generates the table listing all seasons with links to detail pages.
 * All dynamic output is sanitized via HtmlSanitizer::safeHtmlOutput().
 *
 * @phpstan-import-type SeasonSummary from SeasonArchiveServiceInterface
 *
 * @see SeasonArchiveIndexViewInterface For the interface contract
 */
class SeasonArchiveIndexView implements SeasonArchiveIndexViewInterface
{
    use SeasonArchiveRenderHelpers;

    /**
     * @see SeasonArchiveIndexViewInterface::renderIndex()
     *
     * @param list<SeasonSummary> $seasons
     * @param array<string, array{color1: string, color2: string, teamid: int}> $teamColors
     * @param array<string, int> $teamIds
     * @param array<int, array<string, array{color1: string, color2: string, teamid: int}>> $teamColorsByYear Era colors per season; override $teamColors for that row
     */
    public function renderIndex(
        array $seasons,
        array $teamColors = [],
        array $teamIds = [],
        array $teamColorsByYear = []
    ): string {
        $html = '';
        $html .= '<h1 class="ibl-title">IBL Season Archive</h1>';
        $html .= '<table class="sortable ibl-data-table season-archive-index-table" data-no-responsive>';
        $html .= '<thead><tr><th>Season</th><th>HEAT Champion</th><th>IBL Champion</th><th>MVP</th></tr></thead>';
        $html .= '<tbody>';

        foreach ($seasons as $season) {
            /** @var array{year: int, label: string, iblChampion: string, heatChampion: string, mvp: string, mvpPid: int|null} $season */
            $year = $season['year'];
            $label = self::esc($season['label']);
            $yearColors = ($teamColorsByYear[$year] ?? []) + $teamColors;

            $html .= '<tr>';
            $html .= '<td><a href="modules.php?name=SeasonArchive&amp;year=' . $year . '">' . $label . '</a></td>';
            $html .= self::renderTeamCell($season['heatChampion'], $yearColors, $year);
            $html .= self::renderTeamCell($season['iblChampion'], $yearColors, $year);
            $mvpIds = $season['mvpPid'] === null ? [] : [$season['mvp'] => $season['mvpPid']];
            $html .= '<td>' . self::renderPlayerName($season['mvp'], $mvpIds) . '</td>';
            $html .= '</tr>';
        }

        $html .= '</tbody></table>';

        return $html;
    }
}
