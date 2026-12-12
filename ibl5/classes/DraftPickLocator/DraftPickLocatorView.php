<?php

declare(strict_types=1);

namespace DraftPickLocator;

use DraftPickLocator\Contracts\DraftPickLocatorViewInterface;
use UI\TeamCellHelper;
use Security\HtmlSanitizer;

/**
 * DraftPickLocatorView - HTML rendering for draft pick matrix
 *
 * Generates HTML table displaying draft pick ownership.
 *
 * @phpstan-import-type TeamWithPicks from DraftPickLocatorViewInterface
 *
 * @see DraftPickLocatorViewInterface For the interface contract
 */
class DraftPickLocatorView implements DraftPickLocatorViewInterface
{
    /**
     * @see DraftPickLocatorViewInterface::render()
     *
     * @param list<array{teamId: int, teamCity: string, teamName: string, color1: string, color2: string, picks: list<array{ownerofpick: string, year: int, round: int}>}> $teamsWithPicks
     */
    public function render(array $teamsWithPicks, int $currentEndingYear): string
    {
        $teamColorMap = $this->buildTeamColorMap($teamsWithPicks);
        $firstYear = $this->firstColumnYear($teamsWithPicks, $currentEndingYear);

        $html = '';
        $html .= $this->renderTitle();
        $html .= '<div class="sticky-scroll-wrapper">';
        $html .= '<div class="sticky-scroll-container">';
        $html .= $this->renderTableStart($firstYear);
        $html .= $this->renderTableRows($teamsWithPicks, $teamColorMap, $firstYear);
        $html .= '</tbody></table>';
        $html .= '</div></div></div>';

        return $html;
    }

    /**
     * Year of the first column. The offseason pick rollover moves the finished
     * draft's picks out of ibl_draft_picks while the season year still names that
     * draft, so the columns then start at the earliest year that still has picks.
     *
     * @param list<array{teamId: int, teamCity: string, teamName: string, color1: string, color2: string, picks: list<array{ownerofpick: string, year: int, round: int}>}> $teamsWithPicks
     */
    private function firstColumnYear(array $teamsWithPicks, int $currentEndingYear): int
    {
        $earliest = null;
        foreach ($teamsWithPicks as $team) {
            foreach ($team['picks'] as $pick) {
                if ($earliest === null || $pick['year'] < $earliest) {
                    $earliest = $pick['year'];
                }
            }
        }

        return ($earliest !== null && $earliest > $currentEndingYear) ? $earliest : $currentEndingYear;
    }

    /**
     * Render the title
     *
     * @return string HTML for title
     */
    private function renderTitle(): string
    {
        return '<h1 class="ibl-title">Draft Pick Locator</h1>';
    }

    /**
     * Render table start with headers
     *
     * @param int $firstYear Year of the first pick column
     * @return string HTML for table start
     */
    private function renderTableStart(int $firstYear): string
    {
        $html = '<div class="draft-pick-locator-container">';
        $html .= '<table class="draft-pick-table sticky-table">';
        $html .= '<thead>';

        // First header row - year spans
        $html .= '<tr><th rowspan="2" class="sticky-col sticky-corner">Team</th>';
        for ($i = 0; $i < 6; $i++) {
            $year = $firstYear + $i;
            $safeYear = HtmlSanitizer::safeHtmlOutput((string)$year);
            $html .= '<th colspan="2" class="draft-pick-year-sep">' . $safeYear . '</th>';
        }
        $html .= '</tr>';

        // Second header row - round labels
        $html .= '<tr>';
        for ($i = 0; $i < 6; $i++) {
            $html .= '<th class="draft-pick-year-sep">R1</th><th>R2</th>';
        }
        $html .= '</tr>';

        $html .= '</thead><tbody>';

        return $html;
    }

    /**
     * Build a lookup map of team name to team info (colors, ID)
     *
     * @param list<array{teamId: int, teamCity: string, teamName: string, color1: string, color2: string, picks: list<array{ownerofpick: string, year: int, round: int}>}> $teamsWithPicks Teams with draft pick data
     * @return array<string, array{color1: string, color2: string, teamId: int}> Map of team name to info
     */
    private function buildTeamColorMap(array $teamsWithPicks): array
    {
        $map = [];
        foreach ($teamsWithPicks as $team) {
            $map[$team['teamName']] = [
                'color1' => $team['color1'],
                'color2' => $team['color2'],
                'teamId' => $team['teamId'],
            ];
        }

        return $map;
    }

    /**
     * Render all team rows
     *
     * @param list<array{teamId: int, teamCity: string, teamName: string, color1: string, color2: string, picks: list<array{ownerofpick: string, year: int, round: int}>}> $teamsWithPicks Teams with draft pick data
     * @param array<string, array{color1: string, color2: string, teamId: int}> $teamColorMap Team color lookup
     * @param int $firstYear Year of the first pick column
     * @return string HTML for all team rows
     */
    private function renderTableRows(array $teamsWithPicks, array $teamColorMap, int $firstYear): string
    {
        $html = '';

        foreach ($teamsWithPicks as $team) {
            $html .= $this->renderTeamRow($team, $teamColorMap, $firstYear);
        }

        return $html;
    }

    /**
     * Render a single team row
     *
     * @param array{teamId: int, teamCity: string, teamName: string, color1: string, color2: string, picks: list<array{ownerofpick: string, year: int, round: int}>} $team Team with draft pick data
     * @param array<string, array{color1: string, color2: string, teamId: int}> $teamColorMap Team color lookup
     * @param int $firstYear Year of the first pick column
     * @return string HTML for team row
     */
    private function renderTeamRow(array $team, array $teamColorMap, int $firstYear): string
    {
        $teamId = $team['teamId'];

        $html = '<tr data-team-id="' . $teamId . '">';
        $html .= TeamCellHelper::renderTeamCell($teamId, $team['teamName'], $team['color1'], $team['color2'], 'sticky-col');

        // Place each pick under its own year and round column, so a missing year leaves an empty cell
        /** @var array<int, array<int, array{ownerofpick: string, year: int, round: int}>> $slots */
        $slots = [];
        foreach ($team['picks'] as $pick) {
            $slots[$pick['year']][$pick['round']] ??= $pick;
        }

        for ($i = 0; $i < 6; $i++) {
            foreach ([1, 2] as $round) {
                $pick = $slots[$firstYear + $i][$round] ?? null;
                $html .= $pick === null
                    ? ($round === 1 ? '<td class="draft-pick-year-sep"></td>' : '<td></td>')
                    : $this->renderPickCell($pick, $team['teamName'], $teamColorMap);
            }
        }

        $html .= '</tr>';

        return $html;
    }

    /**
     * Render one pick cell with the owning team's logo
     *
     * @param array{ownerofpick: string, year: int, round: int} $pick
     * @param array<string, array{color1: string, color2: string, teamId: int}> $teamColorMap Team color lookup
     */
    private function renderPickCell(array $pick, string $teamName, array $teamColorMap): string
    {
        $html = '';
        $ownerOfPick = $pick['ownerofpick'];
        $isOwn = ($ownerOfPick === $teamName);
        $ownerInfo = $teamColorMap[$ownerOfPick] ?? null;

        $yearSepClass = ($pick['round'] === 1) ? ' draft-pick-year-sep' : '';

        if ($isOwn) {
            $html .= '<td class="draft-pick-own' . $yearSepClass . '">';
        } else {
            if ($ownerInfo !== null) {
                $bgColor = HtmlSanitizer::safeHtmlOutput($ownerInfo['color1']);
                $html .= '<td class="draft-pick-traded' . $yearSepClass . '" style="--pick-bg: #' . $bgColor . ';">';
            } else {
                $html .= '<td class="draft-pick-traded' . $yearSepClass . '">';
            }
        }

        $escapedOwner = HtmlSanitizer::safeHtmlOutput($ownerOfPick);
        if ($ownerInfo !== null) {
            $html .= '<a href="modules.php?name=Team&amp;op=team&amp;teamid=' . $ownerInfo['teamId'] . '" title="' . $escapedOwner . '">';
            $html .= '<img src="images/logo/new' . $ownerInfo['teamId'] . '.png" alt="' . $escapedOwner . '" class="draft-pick-logo" width="20" height="20" loading="lazy">';
            $html .= '</a>';
        } else {
            $html .= $escapedOwner;
        }
        $html .= '</td>';

        return $html;
    }
}
