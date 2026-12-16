<?php

declare(strict_types=1);

namespace Tests\FranchiseHistory;

use PHPUnit\Framework\TestCase;
use UI\TeamCellHelper;
use FranchiseHistory\FranchiseHistoryView;

/**
 * FranchiseHistoryViewTest - Tests for FranchiseHistoryView HTML rendering
 *
 * @covers \FranchiseHistory\FranchiseHistoryView
 */
class FranchiseHistoryViewTest extends TestCase
{
    private FranchiseHistoryView $view;

    protected function setUp(): void
    {
        $this->view = new FranchiseHistoryView();
    }

    public function testRenderReturnsString(): void
    {
        $result = $this->view->render([]);

        $this->assertIsString($result);
    }

    public function testRenderContainsTableStructure(): void
    {
        $result = $this->view->render([]);

        $this->assertStringContainsString('<table', $result);
        $this->assertStringContainsString('</table>', $result);
    }

    public function testRenderContainsTableHeaders(): void
    {
        $result = $this->view->render([]);

        $this->assertStringContainsString('Team', $result);
        $this->assertStringContainsString('Titles', $result);
    }

    public function testRenderContainsRecordHeaders(): void
    {
        $result = $this->view->render([]);

        $this->assertStringContainsString('All-Time<br>Record', $result);
        $this->assertStringContainsString('Last Five<br>Seasons', $result);
    }

    public function testRenderEscapesHtmlEntities(): void
    {
        $franchises = [
            [
                'teamid' => 1,
                'team_city' => 'Test<script>',
                'team_name' => 'Team&Name',
                'color1' => '000000',
                'color2' => 'FFFFFF',
                'wins' => 0,
                'losses' => 0,
                'totwins' => 0,
                'totloss' => 0,
                'winpct' => '0.000',
                'five_season_wins' => 0,
                'five_season_losses' => 0,
                'five_season_winpct' => '0.000',
                'totalgames' => 0,
                'playoff_appearances' => 0,
                'playoffs' => 0,
                'playoff_total_wins' => 0,
                'playoff_total_losses' => 0,
                'playoff_winpct' => '.000',
                'heat_total_wins' => 0,
                'heat_total_losses' => 0,
                'heat_winpct' => '0.000',
                'heat_titles' => 0,
                'division_titles' => 0,
                'div_titles' => 0,
                'conference_titles' => 0,
                'conf_titles' => 0,
                'ibl_titles' => 0,
            ],
        ];

        $result = $this->view->render($franchises);

        // Should escape HTML entities - verify the escaped versions appear
        $this->assertStringContainsString('Team&amp;Name', $result);
        // City is no longer displayed, so only team name escaping matters
        // Should NOT contain the raw dangerous characters
        $this->assertStringNotContainsString('<script>', $result);
    }

    public function testRenderDisplaysTitleCounts(): void
    {
        $franchises = [
            [
                'teamid' => 1,
                'team_city' => 'Los Angeles',
                'team_name' => 'Lakers',
                'color1' => '552583',
                'color2' => 'FDB927',
                'totwins' => 100,
                'totloss' => 50,
                'winpct' => '0.667',
                'five_season_wins' => 50,
                'five_season_losses' => 25,
                'five_season_winpct' => '0.667',
                'totalgames' => 150,
                'playoffs' => 10,
                'playoff_total_wins' => 32,
                'playoff_total_losses' => 20,
                'playoff_winpct' => '0.615',
                'heat_total_wins' => 80,
                'heat_total_losses' => 40,
                'heat_winpct' => '0.667',
                'heat_titles' => 2,
                'div_titles' => 3,
                'conf_titles' => 4,
                'ibl_titles' => 1,
            ],
        ];

        $result = $this->view->render($franchises);

        // Verify merged record columns are rendered
        $this->assertStringContainsString('100-50 (0.667)', $result, 'All-time record should be displayed');
        $this->assertStringContainsString('50-25 (0.667)', $result, 'Last five seasons record should be displayed');
        $this->assertStringContainsString('32-20 (0.615)', $result, 'Playoff record should be displayed');

        // Verify all title types are rendered
        $this->assertStringContainsString('>2<', $result, 'HEAT titles should be displayed');
        $this->assertStringContainsString('>3<', $result, 'Division titles should be displayed');
        $this->assertStringContainsString('>4<', $result, 'Conference titles should be displayed');
        $this->assertStringContainsString('>1<', $result, 'IBL titles should be displayed');
    }

    public function testRenderHandlesZeroTitles(): void
    {
        $franchises = [
            [
                'teamid' => 2,
                'team_city' => 'Charlotte',
                'team_name' => 'Bobcats',
                'color1' => '000000',
                'color2' => 'FFFFFF',
                'totwins' => 20,
                'totloss' => 60,
                'winpct' => '0.250',
                'five_season_wins' => 10,
                'five_season_losses' => 30,
                'five_season_winpct' => '0.250',
                'playoffs' => 0,
                'playoff_total_wins' => 0,
                'playoff_total_losses' => 0,
                'playoff_winpct' => '.000',
                'heat_total_wins' => 5,
                'heat_total_losses' => 15,
                'heat_winpct' => '0.250',
                'totalgames' => 80,
                'heat_titles' => 0,
                'div_titles' => 0,
                'conf_titles' => 0,
                'ibl_titles' => 0,
            ],
        ];

        $result = $this->view->render($franchises);

        // Verify zeros are displayed (not empty cells)
        // The HTML should contain '>0<' for each title type
        $zeroCount = substr_count($result, '>0<');
        $this->assertGreaterThanOrEqual(4, $zeroCount, 'All four title types should display zero');
    }

    public function testExactMarkupForFullFranchiseTable(): void
    {
        $html = $this->view->render([
            $this->buildDistinctRow(3, 'Comets', 'AA1100', 'BB2200', 100),
            $this->buildDistinctRow(8, 'Rockets', 'CC3300', 'DD4400', 500),
        ]);

        self::assertSame(<<<'HTML'
<h1 class="ibl-title">Franchise History</h1><div class="sticky-scroll-wrapper"><div class="sticky-scroll-container"><table class="sortable ibl-data-table sticky-table">
            <thead>
            <tr>
                <th class="ibl-team-cell--colored sticky-col sticky-corner">Team</th>
                <th>All-Time<br>Record</th>
                <th>Last Five<br>Seasons</th>
                <th>All-Time<br>Playoffs Record</th>
                <th>All-Time<br>HEAT Record</th>
                <th>Playoff<br>Berths</th>
                <th>H.E.A.T.<br>Titles</th>
                <th>Div.<br>Titles</th>
                <th>Conf.<br>Titles</th>
                <th>IBL<br>Titles</th>
            </tr>
            </thead>
            <tbody><tr data-team-id="3">
HTML . TeamCellHelper::renderTeamCell(3, 'Comets', 'AA1100', 'BB2200', 'sticky-col') . <<<'HTML'
<td class="whitespace-nowrap" sorttable_customkey="0.103">101-102 (0.103)</td><td class="whitespace-nowrap" sorttable_customkey="0.106">104-105 (0.106)</td><td class="whitespace-nowrap" sorttable_customkey="0.111">109-110 (0.111)</td><td class="whitespace-nowrap" sorttable_customkey="0.114">112-113 (0.114)</td><td>108</td><td>115</td><td>116</td><td>117</td><td>118</td></tr><tr data-team-id="8">
HTML . TeamCellHelper::renderTeamCell(8, 'Rockets', 'CC3300', 'DD4400', 'sticky-col') . <<<'HTML'
<td class="whitespace-nowrap" sorttable_customkey="0.503">501-502 (0.503)</td><td class="whitespace-nowrap" sorttable_customkey="0.506">504-505 (0.506)</td><td class="whitespace-nowrap" sorttable_customkey="0.511">509-510 (0.511)</td><td class="whitespace-nowrap" sorttable_customkey="0.514">512-513 (0.514)</td><td>508</td><td>515</td><td>516</td><td>517</td><td>518</td></tr></tbody></table></div></div>
HTML, $html);
    }

    public function testExactMarkupForEmptyFranchiseList(): void
    {
        $html = $this->view->render([]);

        self::assertSame(<<<'HTML'
<h1 class="ibl-title">Franchise History</h1><div class="sticky-scroll-wrapper"><div class="sticky-scroll-container"><table class="sortable ibl-data-table sticky-table">
            <thead>
            <tr>
                <th class="ibl-team-cell--colored sticky-col sticky-corner">Team</th>
                <th>All-Time<br>Record</th>
                <th>Last Five<br>Seasons</th>
                <th>All-Time<br>Playoffs Record</th>
                <th>All-Time<br>HEAT Record</th>
                <th>Playoff<br>Berths</th>
                <th>H.E.A.T.<br>Titles</th>
                <th>Div.<br>Titles</th>
                <th>Conf.<br>Titles</th>
                <th>IBL<br>Titles</th>
            </tr>
            </thead>
            <tbody></tbody></table></div></div>
HTML, $html);
    }

    public function testExactMarkupForEveryRowSegment(): void
    {
        $html = $this->view->render([
            $this->buildDistinctRow(14, 'Sharks & Co', '123456', '654321', 200),
            $this->buildDistinctRow(21, "O'Briens", '0F0F0F', 'F0F0F0', 700),
        ]);

        self::assertSame(<<<'HTML'
<h1 class="ibl-title">Franchise History</h1><div class="sticky-scroll-wrapper"><div class="sticky-scroll-container"><table class="sortable ibl-data-table sticky-table">
            <thead>
            <tr>
                <th class="ibl-team-cell--colored sticky-col sticky-corner">Team</th>
                <th>All-Time<br>Record</th>
                <th>Last Five<br>Seasons</th>
                <th>All-Time<br>Playoffs Record</th>
                <th>All-Time<br>HEAT Record</th>
                <th>Playoff<br>Berths</th>
                <th>H.E.A.T.<br>Titles</th>
                <th>Div.<br>Titles</th>
                <th>Conf.<br>Titles</th>
                <th>IBL<br>Titles</th>
            </tr>
            </thead>
            <tbody><tr data-team-id="14">
HTML . TeamCellHelper::renderTeamCell(14, 'Sharks & Co', '123456', '654321', 'sticky-col') . <<<'HTML'
<td class="whitespace-nowrap" sorttable_customkey="0.203">201-202 (0.203)</td><td class="whitespace-nowrap" sorttable_customkey="0.206">204-205 (0.206)</td><td class="whitespace-nowrap" sorttable_customkey="0.211">209-210 (0.211)</td><td class="whitespace-nowrap" sorttable_customkey="0.214">212-213 (0.214)</td><td>208</td><td>215</td><td>216</td><td>217</td><td>218</td></tr><tr data-team-id="21">
HTML . TeamCellHelper::renderTeamCell(21, "O'Briens", '0F0F0F', 'F0F0F0', 'sticky-col') . <<<'HTML'
<td class="whitespace-nowrap" sorttable_customkey="0.703">701-702 (0.703)</td><td class="whitespace-nowrap" sorttable_customkey="0.706">704-705 (0.706)</td><td class="whitespace-nowrap" sorttable_customkey="0.711">709-710 (0.711)</td><td class="whitespace-nowrap" sorttable_customkey="0.714">712-713 (0.714)</td><td>708</td><td>715</td><td>716</td><td>717</td><td>718</td></tr></tbody></table></div></div>
HTML, $html);
    }

    public function testExactMarkupForZeroAndNullRowValues(): void
    {
        $zero = array_merge($this->buildDistinctRow(5, 'Zeros', '000000', 'FFFFFF', 0), [
            'totwins' => 0, 'totloss' => 0, 'winpct' => '.000', 'five_season_wins' => 0,
            'five_season_losses' => 0, 'five_season_winpct' => null, 'playoffs' => 0,
            'playoff_total_wins' => 0, 'playoff_total_losses' => 0, 'heat_total_wins' => 0,
            'heat_total_losses' => 0, 'heat_titles' => 0, 'div_titles' => 0, 'conf_titles' => 0,
            'ibl_titles' => 0,
        ]);
        $strings = array_merge($this->buildDistinctRow(9, 'Strings', '111111', 'EEEEEE', 300), [
            'teamid' => '09', 'totwins' => '041', 'totloss' => '042', 'five_season_wins' => '043',
            'five_season_losses' => '044', 'playoffs' => '045',
        ]);

        $html = $this->view->render([$zero, $strings]);

        self::assertSame(<<<'HTML'
<h1 class="ibl-title">Franchise History</h1><div class="sticky-scroll-wrapper"><div class="sticky-scroll-container"><table class="sortable ibl-data-table sticky-table">
            <thead>
            <tr>
                <th class="ibl-team-cell--colored sticky-col sticky-corner">Team</th>
                <th>All-Time<br>Record</th>
                <th>Last Five<br>Seasons</th>
                <th>All-Time<br>Playoffs Record</th>
                <th>All-Time<br>HEAT Record</th>
                <th>Playoff<br>Berths</th>
                <th>H.E.A.T.<br>Titles</th>
                <th>Div.<br>Titles</th>
                <th>Conf.<br>Titles</th>
                <th>IBL<br>Titles</th>
            </tr>
            </thead>
            <tbody><tr data-team-id="5">
HTML . TeamCellHelper::renderTeamCell(5, 'Zeros', '000000', 'FFFFFF', 'sticky-col') . <<<'HTML'
<td class="whitespace-nowrap" sorttable_customkey=".000">0-0 (.000)</td><td class="whitespace-nowrap" sorttable_customkey="">0-0 ()</td><td class="whitespace-nowrap" sorttable_customkey="0.11">0-0 (0.11)</td><td class="whitespace-nowrap" sorttable_customkey="0.14">0-0 (0.14)</td><td>0</td><td>0</td><td>0</td><td>0</td><td>0</td></tr><tr data-team-id="9">
HTML . TeamCellHelper::renderTeamCell(9, 'Strings', '111111', 'EEEEEE', 'sticky-col') . <<<'HTML'
<td class="whitespace-nowrap" sorttable_customkey="0.303">41-42 (0.303)</td><td class="whitespace-nowrap" sorttable_customkey="0.306">43-44 (0.306)</td><td class="whitespace-nowrap" sorttable_customkey="0.311">309-310 (0.311)</td><td class="whitespace-nowrap" sorttable_customkey="0.314">312-313 (0.314)</td><td>45</td><td>315</td><td>316</td><td>317</td><td>318</td></tr></tbody></table></div></div>
HTML, $html);
    }

    /**
     * @return array{teamid: int, team_name: string, color1: string, color2: string, totwins: int, totloss: int, winpct: string, five_season_wins: int, five_season_losses: int, five_season_winpct: string, totalgames: int, playoffs: int, playoff_total_wins: int, playoff_total_losses: int, playoff_winpct: string, heat_total_wins: int, heat_total_losses: int, heat_winpct: string, heat_titles: int, div_titles: int, conf_titles: int, ibl_titles: int}
     */
    private function buildDistinctRow(int $teamId, string $name, string $color1, string $color2, int $base): array
    {
        return [
            'teamid' => $teamId, 'team_name' => $name, 'color1' => $color1, 'color2' => $color2,
            'totwins' => $base + 1, 'totloss' => $base + 2, 'winpct' => '0.' . ($base + 3),
            'five_season_wins' => $base + 4, 'five_season_losses' => $base + 5,
            'five_season_winpct' => '0.' . ($base + 6), 'totalgames' => $base + 7,
            'playoffs' => $base + 8, 'playoff_total_wins' => $base + 9,
            'playoff_total_losses' => $base + 10, 'playoff_winpct' => '0.' . ($base + 11),
            'heat_total_wins' => $base + 12, 'heat_total_losses' => $base + 13,
            'heat_winpct' => '0.' . ($base + 14), 'heat_titles' => $base + 15,
            'div_titles' => $base + 16, 'conf_titles' => $base + 17, 'ibl_titles' => $base + 18,
        ];
    }
}
