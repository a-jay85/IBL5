<?php

declare(strict_types=1);

namespace ComparePlayers;

use BasketballStats\StatsFormatter;
use ComparePlayers\Contracts\ComparePlayersViewInterface;
use Player\PlayerImageHelper;
use UI\TeamCellHelper;
use Security\HtmlSanitizer;

/**
 * ComparePlayersView - HTML rendering for player comparison
 *
 * Uses daisyUI d-* form classes for the search form
 * and ibl-data-table for comparison tables.
 *
 * @phpstan-type ComparePlayerRow array{pid: int, name: string, pos: string, age: ?int, teamid: int, teamname: ?string, color1: ?string, color2: ?string, team_city: ?string, r_fga: ?int, r_fgp: ?int, r_fta: ?int, r_ftp: ?int, r_3ga: ?int, r_3gp: ?int, r_orb: ?int, r_drb: ?int, r_ast: ?int, r_stl: ?int, r_tvr: ?int, r_blk: ?int, r_foul: ?int, oo: ?int, r_drive_off: ?int, po: ?int, r_trans_off: ?int, od: ?int, dd: ?int, pd: ?int, td: ?int, stats_gm: ?int, stats_gs: ?int, stats_min: ?int, stats_fgm: ?int, stats_fga: ?int, stats_ftm: ?int, stats_fta: ?int, stats_3gm: ?int, stats_3ga: ?int, stats_orb: ?int, stats_drb: ?int, stats_ast: ?int, stats_stl: ?int, stats_tvr: ?int, stats_blk: ?int, stats_pf: ?int, car_gm: ?int, car_min: ?int, car_fgm: ?int, car_fga: ?int, car_ftm: ?int, car_fta: ?int, car_3gm: ?int, car_3ga: ?int, car_orb: ?int, car_drb: ?int, car_reb: ?int, car_ast: ?int, car_stl: ?int, car_tvr: ?int, car_blk: ?int, car_pf: ?int, car_pts: ?int}
 *
 * @see ComparePlayersViewInterface
 */
class ComparePlayersView implements ComparePlayersViewInterface
{
    /**
     * @see ComparePlayersViewInterface::renderSearchForm()
     */
    public function renderSearchForm(array $playerNames): string
    {
        $output = '<h1 class="ibl-title">Compare Players</h1>';

        // Build datalist options for autocomplete
        $datalistHtml = '<datalist id="player-names">';
        foreach ($playerNames as $name) {
            $nameSafe = HtmlSanitizer::safeHtmlOutput(stripslashes($name));
            $datalistHtml .= '<option value="' . $nameSafe . '">';
        }
        $datalistHtml .= '</datalist>';

        $output .= '<form action="modules.php?name=ComparePlayers" method="POST" class="d-card d-card-border bg-base-200 p-4 mb-6">';
        $output .= '<div class="flex flex-wrap items-center justify-center gap-4">';

        $output .= '<div class="flex w-full flex-col gap-2 md:w-auto md:flex-row md:items-center">';
        $output .= '<label class="d-label" for="Player1">Player 1</label>';
        $output .= '<input type="text" name="Player1" id="Player1" class="d-input w-full md:w-80" list="player-names" placeholder="Search player..." autocomplete="off">';
        $output .= '</div>';

        $output .= '<div class="flex w-full flex-col gap-2 md:w-auto md:flex-row md:items-center">';
        $output .= '<label class="d-label" for="Player2">Player 2</label>';
        $output .= '<input type="text" name="Player2" id="Player2" class="d-input w-full md:w-80" list="player-names" placeholder="Search player..." autocomplete="off">';
        $output .= '</div>';

        $output .= '<button type="submit" class="d-btn d-btn-primary">Compare</button>';

        $output .= '</div>';
        $output .= '</form>';
        $output .= $datalistHtml;

        return $output;
    }

    /**
     * @see ComparePlayersViewInterface::renderComparisonResults()
     */
    public function renderComparisonResults(array $comparisonData): string
    {
        /** @var ComparePlayerRow $player1 */
        $player1 = $comparisonData['player1'];
        /** @var ComparePlayerRow $player2 */
        $player2 = $comparisonData['player2'];

        $output = '';
        $output .= $this->renderRatingsTable($player1, $player2);
        $output .= $this->renderSeasonStatsTable($player1, $player2);
        $output .= $this->renderCareerStatsTable($player1, $player2);

        return $output;
    }

    /**
     * Render the Current Ratings comparison table.
     *
     * @param ComparePlayerRow $player1
     * @param ComparePlayerRow $player2
     */
    private function renderRatingsTable(array $player1, array $player2): string
    {
        $headers = [
            'Pos', 'Player', 'Team', 'Age',
            '2ga', '2g%', 'fta', 'ft%', '3ga', '3g%',
            'orb', 'drb', 'ast', 'stl', 'tvr', 'blk', 'foul',
            'oo', 'do', 'po', 'to', 'od', 'dd', 'pd', 'td',
        ];

        $output = '<h2 class="ibl-title">Current Ratings</h2>';
        $output .= '<div class="table-scroll-wrapper"><div class="table-scroll-container" tabindex="0" role="region" aria-label="Current ratings comparison">';
        $output .= '<table class="sortable ibl-data-table responsive-table">';
        $output .= '<thead><tr>';
        foreach ($headers as $h) {
            $hSafe = HtmlSanitizer::safeHtmlOutput($h);
            $output .= '<th>' . $hSafe . '</th>';
        }
        $output .= '</tr></thead><tbody>';

        foreach ([$player1, $player2] as $player) {
            $output .= $this->renderRatingsRow($player);
        }

        $output .= '</tbody></table></div></div>';

        return $output;
    }

    /**
     * Render a single ratings row for a player.
     *
     * @param ComparePlayerRow $player
     */
    private function renderRatingsRow(array $player): string
    {
        $pid = $player['pid'];
        $name = $player['name'];
        $posSafe = HtmlSanitizer::safeHtmlOutput($player['pos']);
        $output = '<tr>';
        $output .= '<td>' . $posSafe . '</td>';
        $output .= PlayerImageHelper::renderFlexiblePlayerCell($pid, $name);
        $output .= TeamCellHelper::renderTeamCellOrFreeAgent($player['teamid'], $player['teamname'] ?? '', $player['color1'] ?? 'FFFFFF', $player['color2'] ?? '000000');
        $output .= '<td>' . (int)$player['age'] . '</td>';
        $output .= '<td>' . (int)$player['r_fga'] . '</td>';
        $output .= '<td>' . (int)$player['r_fgp'] . '</td>';
        $output .= '<td>' . (int)$player['r_fta'] . '</td>';
        $output .= '<td>' . (int)$player['r_ftp'] . '</td>';
        $output .= '<td>' . (int)$player['r_3ga'] . '</td>';
        $output .= '<td>' . (int)$player['r_3gp'] . '</td>';
        $output .= '<td>' . (int)$player['r_orb'] . '</td>';
        $output .= '<td>' . (int)$player['r_drb'] . '</td>';
        $output .= '<td>' . (int)$player['r_ast'] . '</td>';
        $output .= '<td>' . (int)$player['r_stl'] . '</td>';
        $output .= '<td>' . (int)$player['r_tvr'] . '</td>';
        $output .= '<td>' . (int)$player['r_blk'] . '</td>';
        $output .= '<td>' . (int)$player['r_foul'] . '</td>';
        $output .= '<td>' . (int)$player['oo'] . '</td>';
        $output .= '<td>' . (int)$player['r_drive_off'] . '</td>';
        $output .= '<td>' . (int)$player['po'] . '</td>';
        $output .= '<td>' . (int)$player['r_trans_off'] . '</td>';
        $output .= '<td>' . (int)$player['od'] . '</td>';
        $output .= '<td>' . (int)$player['dd'] . '</td>';
        $output .= '<td>' . (int)$player['pd'] . '</td>';
        $output .= '<td>' . (int)$player['td'] . '</td>';
        $output .= '</tr>';

        return $output;
    }

    /**
     * Render the Current Season Stats comparison table.
     *
     * @param ComparePlayerRow $player1
     * @param ComparePlayerRow $player2
     */
    private function renderSeasonStatsTable(array $player1, array $player2): string
    {
        $headers = [
            'Pos', 'Player', 'Team',
            'g', 'gs', 'min', 'fgm', 'fga', 'ftm', 'fta',
            '3gm', '3ga', 'orb', 'reb', 'ast', 'stl', 'to', 'blk', 'pf', 'pts',
        ];

        $output = '<h2 class="ibl-title">Current Season Stats</h2>';
        $output .= '<div class="table-scroll-wrapper"><div class="table-scroll-container" tabindex="0" role="region" aria-label="Current season stats comparison">';
        $output .= '<table class="sortable ibl-data-table responsive-table">';
        $output .= '<thead><tr>';
        foreach ($headers as $h) {
            $hSafe = HtmlSanitizer::safeHtmlOutput($h);
            $output .= '<th>' . $hSafe . '</th>';
        }
        $output .= '</tr></thead><tbody>';

        foreach ([$player1, $player2] as $player) {
            $output .= $this->renderSeasonStatsRow($player);
        }

        $output .= '</tbody></table></div></div>';

        return $output;
    }

    /**
     * Render a single season stats row for a player.
     *
     * @param ComparePlayerRow $player
     */
    private function renderSeasonStatsRow(array $player): string
    {
        $pid = $player['pid'];
        $name = $player['name'];
        $fgm = (int)$player['stats_fgm'];
        $ftm = (int)$player['stats_ftm'];
        $tgm = (int)$player['stats_3gm'];
        $pts = StatsFormatter::calculatePoints($fgm, $ftm, $tgm);

        $posSafe = HtmlSanitizer::safeHtmlOutput($player['pos']);
        $output = '<tr>';
        $output .= '<td>' . $posSafe . '</td>';
        $output .= PlayerImageHelper::renderFlexiblePlayerCell($pid, $name);
        $output .= TeamCellHelper::renderTeamCellOrFreeAgent($player['teamid'], $player['teamname'] ?? '', $player['color1'] ?? 'FFFFFF', $player['color2'] ?? '000000');
        $output .= '<td>' . (int)$player['stats_gm'] . '</td>';
        $output .= '<td>' . (int)$player['stats_gs'] . '</td>';
        $output .= '<td>' . (int)$player['stats_min'] . '</td>';
        $output .= '<td>' . $fgm . '</td>';
        $output .= '<td>' . (int)$player['stats_fga'] . '</td>';
        $output .= '<td>' . $ftm . '</td>';
        $output .= '<td>' . (int)$player['stats_fta'] . '</td>';
        $output .= '<td>' . $tgm . '</td>';
        $output .= '<td>' . (int)$player['stats_3ga'] . '</td>';
        $output .= '<td>' . (int)$player['stats_orb'] . '</td>';
        $output .= '<td>' . ((int)$player['stats_orb'] + (int)$player['stats_drb']) . '</td>';
        $output .= '<td>' . (int)$player['stats_ast'] . '</td>';
        $output .= '<td>' . (int)$player['stats_stl'] . '</td>';
        $output .= '<td>' . (int)$player['stats_tvr'] . '</td>';
        $output .= '<td>' . (int)$player['stats_blk'] . '</td>';
        $output .= '<td>' . (int)$player['stats_pf'] . '</td>';
        $output .= '<td>' . $pts . '</td>';
        $output .= '</tr>';

        return $output;
    }

    /**
     * Render the Career Stats comparison table.
     *
     * @param ComparePlayerRow $player1
     * @param ComparePlayerRow $player2
     */
    private function renderCareerStatsTable(array $player1, array $player2): string
    {
        $headers = [
            'Pos', 'Player', 'Team',
            'g', 'min', 'fgm', 'fga', 'ftm', 'fta',
            '3gm', '3ga', 'orb', 'drb', 'reb', 'ast', 'stl', 'to', 'blk', 'pf', 'pts',
        ];

        $output = '<h2 class="ibl-title">Career Stats</h2>';
        $output .= '<div class="table-scroll-wrapper"><div class="table-scroll-container" tabindex="0" role="region" aria-label="Career stats comparison">';
        $output .= '<table class="sortable ibl-data-table responsive-table">';
        $output .= '<thead><tr>';
        foreach ($headers as $h) {
            $hSafe = HtmlSanitizer::safeHtmlOutput($h);
            $output .= '<th>' . $hSafe . '</th>';
        }
        $output .= '</tr></thead><tbody>';

        foreach ([$player1, $player2] as $player) {
            $output .= $this->renderCareerStatsRow($player);
        }

        $output .= '</tbody></table></div></div>';

        return $output;
    }

    /**
     * Render a single career stats row for a player.
     *
     * @param ComparePlayerRow $player
     */
    private function renderCareerStatsRow(array $player): string
    {
        $pid = $player['pid'];
        $name = $player['name'];

        $posSafe = HtmlSanitizer::safeHtmlOutput($player['pos']);
        $output = '<tr>';
        $output .= '<td>' . $posSafe . '</td>';
        $output .= PlayerImageHelper::renderFlexiblePlayerCell($pid, $name);
        $output .= TeamCellHelper::renderTeamCellOrFreeAgent($player['teamid'], $player['teamname'] ?? '', $player['color1'] ?? 'FFFFFF', $player['color2'] ?? '000000');
        $output .= '<td>' . (int)$player['car_gm'] . '</td>';
        $output .= '<td>' . (int)$player['car_min'] . '</td>';
        $output .= '<td>' . (int)$player['car_fgm'] . '</td>';
        $output .= '<td>' . (int)$player['car_fga'] . '</td>';
        $output .= '<td>' . (int)$player['car_ftm'] . '</td>';
        $output .= '<td>' . (int)$player['car_fta'] . '</td>';
        $output .= '<td>' . (int)$player['car_3gm'] . '</td>';
        $output .= '<td>' . (int)$player['car_3ga'] . '</td>';
        $output .= '<td>' . (int)$player['car_orb'] . '</td>';
        $output .= '<td>' . (int)$player['car_drb'] . '</td>';
        $output .= '<td>' . (int)$player['car_reb'] . '</td>';
        $output .= '<td>' . (int)$player['car_ast'] . '</td>';
        $output .= '<td>' . (int)$player['car_stl'] . '</td>';
        $output .= '<td>' . (int)$player['car_tvr'] . '</td>';
        $output .= '<td>' . (int)$player['car_blk'] . '</td>';
        $output .= '<td>' . (int)$player['car_pf'] . '</td>';
        $output .= '<td>' . (int)$player['car_pts'] . '</td>';
        $output .= '</tr>';

        return $output;
    }

}
