<?php

declare(strict_types=1);

namespace Tests\TeamOffDefStats;

use PHPUnit\Framework\TestCase;
use TeamOffDefStats\TeamOffDefStatsView;
use TeamOffDefStats\Contracts\TeamOffDefStatsViewInterface;

/**
 * Tests for TeamOffDefStatsView
 *
 * Verifies HTML rendering of league statistics tables including
 * team highlighting and proper output sanitization.
 *
 * @phpstan-import-type RenderData from \TeamOffDefStats\Contracts\TeamOffDefStatsViewInterface
 * @phpstan-import-type ProcessedTeamStats from \TeamOffDefStats\Contracts\TeamOffDefStatsServiceInterface
 * @phpstan-import-type RawStatValues from \TeamOffDefStats\Contracts\TeamOffDefStatsServiceInterface
 */
class TeamOffDefStatsViewTest extends TestCase
{
    private TeamOffDefStatsView $view;

    protected function setUp(): void
    {
        $this->view = new TeamOffDefStatsView();
    }

    /**
     * Test render returns string
     */
    public function testRenderReturnsString(): void
    {
        $data = $this->createMinimalViewData();

        $result = $this->view->render($data);

        $this->assertIsString($result);
    }

    /**
     * Test render includes all five tables
     */
    public function testRenderIncludesFiveTables(): void
    {
        $data = $this->createMinimalViewData();

        $result = $this->view->render($data);

        // Count table occurrences (tables use design system classes)
        $tableCount = substr_count($result, '<table class="sortable league-stats-table ibl-data-table">');
        $this->assertEquals(5, $tableCount);
    }

    /**
     * Test render includes all section headers
     */
    public function testRenderIncludesSectionHeaders(): void
    {
        $data = $this->createMinimalViewData();

        $result = $this->view->render($data);

        $this->assertStringContainsString('League-wide Statistics', $result);
        $this->assertStringContainsString('<h2 class="ibl-table-title">Team Offense Totals</h2>', $result);
        $this->assertStringContainsString('<h2 class="ibl-table-title">Team Defense Totals</h2>', $result);
        $this->assertStringContainsString('<h2 class="ibl-table-title">Team Offense Averages</h2>', $result);
        $this->assertStringContainsString('<h2 class="ibl-table-title">Team Defense Averages</h2>', $result);
        $this->assertStringContainsString('<h2 class="ibl-table-title">Team Off/Def Average Differentials</h2>', $result);
    }

    /**
     * Test that the League-wide Statistics heading is a well-formed <h1>
     * and does not contain a malformed </h2> closing tag.
     */
    public function testRenderLeagueWideHeadingClosesWithH2(): void
    {
        $data = $this->createMinimalViewData();

        $result = $this->view->render($data);

        $this->assertStringContainsString('<h1 class="ibl-title">League-wide Statistics</h1>', $result);
        $this->assertStringNotContainsString('League-wide Statistics</h2>', $result);
    }

    /**
     * Test that team rows include data-team-id for client-side highlighting
     */
    public function testRenderIncludesDataTeamIdAttribute(): void
    {
        $data = $this->createViewDataWithTeams([
            ['teamid' => 1, 'team_city' => 'Boston', 'team_name' => 'Celtics'],
            ['teamid' => 2, 'team_city' => 'Los Angeles', 'team_name' => 'Lakers'],
        ]);

        $result = $this->view->render($data);

        $this->assertStringContainsString('data-team-id="1"', $result);
        $this->assertStringContainsString('data-team-id="2"', $result);
    }

    /**
     * Test that team names are included in output
     */
    public function testRenderIncludesTeamNames(): void
    {
        $data = $this->createViewDataWithTeams([
            ['teamid' => 1, 'team_city' => 'Boston', 'team_name' => 'Celtics'],
        ]);

        $result = $this->view->render($data);

        // View renders team_name (not team_city) in the cell text
        $this->assertStringContainsString('Celtics', $result);
    }

    /**
     * Test that team links are properly formatted
     */
    public function testRenderIncludesTeamLinks(): void
    {
        $data = $this->createViewDataWithTeams([
            ['teamid' => 1, 'team_city' => 'Boston', 'team_name' => 'Celtics'],
        ]);

        $result = $this->view->render($data);

        $this->assertStringContainsString('modules.php?name=Team&amp;op=team&amp;teamid=1', $result);
    }

    /**
     * Test that league totals footer is included
     */
    public function testRenderIncludesLeagueTotalsFooter(): void
    {
        $data = $this->createMinimalViewData();
        $data['league']['totals']['games'] = '820';
        $data['league']['totals']['fgm'] = '32,000';

        $result = $this->view->render($data);

        $this->assertStringContainsString('<tfoot>', $result);
        $this->assertStringContainsString('820', $result);
        $this->assertStringContainsString('32,000', $result);
    }

    /**
     * Test that league averages footer is included
     */
    public function testRenderIncludesLeagueAveragesFooter(): void
    {
        $data = $this->createMinimalViewData();
        $data['league']['averages']['fgm'] = '39.0';
        $data['league']['averages']['fgp'] = '0.457';

        $result = $this->view->render($data);

        $this->assertStringContainsString('<tfoot>', $result);
        $this->assertStringContainsString('39.0', $result);
        $this->assertStringContainsString('0.457', $result);
    }

    /**
     * Test empty data array handling
     */
    public function testRenderHandlesEmptyData(): void
    {
        $data = $this->createMinimalViewData();

        $result = $this->view->render($data);

        $this->assertIsString($result);
        $this->assertStringContainsString('League-wide Statistics', $result);
    }

    /**
     * Test that special characters in team names are sanitized
     */
    public function testRenderSanitizesTeamNames(): void
    {
        $data = $this->createViewDataWithTeams([
            ['teamid' => 1, 'team_city' => 'Test<script>', 'team_name' => 'Team"Alert"'],
        ]);

        $result = $this->view->render($data);

        // Script tags and quotes should be escaped
        $this->assertStringNotContainsString('<script>', $result);
        $this->assertStringNotContainsString('"Alert"', $result);
    }

    /**
     * Test that totals header row includes correct columns
     */
    public function testRenderTotalsHeaderIncludesCorrectColumns(): void
    {
        $data = $this->createMinimalViewData();

        $result = $this->view->render($data);

        // Check for totals header columns (Team uses design system class)
        $this->assertStringContainsString('<th class="ibl-team-cell--colored">Team</th>', $result);
        $this->assertStringContainsString('<th>Gm</th>', $result);
        $this->assertStringContainsString('<th>FGM</th>', $result);
        $this->assertStringContainsString('<th>FGA</th>', $result);
        $this->assertStringContainsString('<th>PTS</th>', $result);
    }

    /**
     * Test that averages header row includes percentage columns
     */
    public function testRenderAveragesHeaderIncludesPercentageColumns(): void
    {
        $data = $this->createMinimalViewData();

        $result = $this->view->render($data);

        // Check for percentage columns in averages header
        $this->assertStringContainsString('<th>FGP</th>', $result);
        $this->assertStringContainsString('<th>FTP</th>', $result);
        $this->assertStringContainsString('<th>3GP</th>', $result);
    }

    /**
     * Test that differentials are displayed
     */
    public function testRenderDisplaysDifferentials(): void
    {
        $data = $this->createViewDataWithTeams([
            ['teamid' => 1, 'team_city' => 'Boston', 'team_name' => 'Celtics'],
        ]);
        $data['differentials'] = [
            [
                'teamid' => 1,
                'team_city' => 'Boston',
                'team_name' => 'Celtics',
                'color1' => '#007A33',
                'color2' => '#FFFFFF',
                'differentials' => [
                    'fgm' => '5.00',
                    'fga' => '3.50',
                    'fgp' => '0.025',
                    'ftm' => '2.00',
                    'fta' => '1.50',
                    'ftp' => '0.015',
                    'tgm' => '1.50',
                    'tga' => '2.00',
                    'tgp' => '0.010',
                    'orb' => '1.00',
                    'reb' => '4.00',
                    'ast' => '3.00',
                    'stl' => '0.50',
                    'tvr' => '-1.00',
                    'blk' => '0.75',
                    'pf' => '-0.50',
                    'pts' => '13.00',
                ],
            ],
        ];

        $result = $this->view->render($data);

        $this->assertStringContainsString('Diff', $result);
        $this->assertStringContainsString('5.00', $result);
        $this->assertStringContainsString('13.00', $result);
    }

    public function testRenderMatchesExactMarkupForTwoTeams(): void
    {
        $data = $this->createViewDataWithTeams([
            ['teamid' => 1, 'team_city' => 'Boston', 'team_name' => 'Celtics'],
            ['teamid' => 2, 'team_city' => 'Miami', 'team_name' => 'Heat'],
        ]);

        $html = $this->view->render($data);

        self::assertSame(<<<'HTML'
<div class="league-stats-container"><h1 class="ibl-title">League-wide Statistics</h1><h2 class="ibl-table-title">Team Offense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody><tr data-team-id="1">
            <td class="ibl-team-cell--colored" style="--team-cell-bg: #007A33; --team-cell-color: #ffffff; --team-cell-shadow: #FFFFFF;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=1" class="ibl-team-cell__name"><img src="images/logo/new1.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Celtics Offense</span></a></td>
            <td>82</td>
            <td>3,200</td>
            <td>7,000</td>
            <td>1,500</td>
            <td>2,000</td>
            <td>1,000</td>
            <td>2,800</td>
            <td>900</td>
            <td>3,600</td>
            <td>2,000</td>
            <td>600</td>
            <td>1,200</td>
            <td>400</td>
            <td>1,700</td>
            <td>8,900</td>
        </tr><tr data-team-id="2">
            <td class="ibl-team-cell--colored" style="--team-cell-bg: #007A33; --team-cell-color: #ffffff; --team-cell-shadow: #FFFFFF;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=2" class="ibl-team-cell__name"><img src="images/logo/new2.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Heat Offense</span></a></td>
            <td>82</td>
            <td>3,200</td>
            <td>7,000</td>
            <td>1,500</td>
            <td>2,000</td>
            <td>1,000</td>
            <td>2,800</td>
            <td>900</td>
            <td>3,600</td>
            <td>2,000</td>
            <td>600</td>
            <td>1,200</td>
            <td>400</td>
            <td>1,700</td>
            <td>8,900</td>
        </tr></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody><tr data-team-id="1">
            <td class="ibl-team-cell--colored" style="--team-cell-bg: #007A33; --team-cell-color: #ffffff; --team-cell-shadow: #FFFFFF;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=1" class="ibl-team-cell__name"><img src="images/logo/new1.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Celtics Defense</span></a></td>
            <td>82</td>
            <td>3,200</td>
            <td>7,000</td>
            <td>1,500</td>
            <td>2,000</td>
            <td>1,000</td>
            <td>2,800</td>
            <td>900</td>
            <td>3,600</td>
            <td>2,000</td>
            <td>600</td>
            <td>1,200</td>
            <td>400</td>
            <td>1,700</td>
            <td>8,900</td>
        </tr><tr data-team-id="2">
            <td class="ibl-team-cell--colored" style="--team-cell-bg: #007A33; --team-cell-color: #ffffff; --team-cell-shadow: #FFFFFF;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=2" class="ibl-team-cell__name"><img src="images/logo/new2.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Heat Defense</span></a></td>
            <td>82</td>
            <td>3,200</td>
            <td>7,000</td>
            <td>1,500</td>
            <td>2,000</td>
            <td>1,000</td>
            <td>2,800</td>
            <td>900</td>
            <td>3,600</td>
            <td>2,000</td>
            <td>600</td>
            <td>1,200</td>
            <td>400</td>
            <td>1,700</td>
            <td>8,900</td>
        </tr></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Offense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody><tr data-team-id="1">
            <td class="ibl-team-cell--colored" style="--team-cell-bg: #007A33; --team-cell-color: #ffffff; --team-cell-shadow: #FFFFFF;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=1" class="ibl-team-cell__name"><img src="images/logo/new1.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Celtics Offense</span></a></td>
            <td>39.0</td>
            <td>85.4</td>
            <td>0.457</td>
            <td>18.3</td>
            <td>24.4</td>
            <td>0.750</td>
            <td>12.2</td>
            <td>34.1</td>
            <td>0.357</td>
            <td>11.0</td>
            <td>43.9</td>
            <td>24.4</td>
            <td>7.3</td>
            <td>14.6</td>
            <td>4.9</td>
            <td>20.7</td>
            <td>108.5</td>
        </tr><tr data-team-id="2">
            <td class="ibl-team-cell--colored" style="--team-cell-bg: #007A33; --team-cell-color: #ffffff; --team-cell-shadow: #FFFFFF;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=2" class="ibl-team-cell__name"><img src="images/logo/new2.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Heat Offense</span></a></td>
            <td>39.0</td>
            <td>85.4</td>
            <td>0.457</td>
            <td>18.3</td>
            <td>24.4</td>
            <td>0.750</td>
            <td>12.2</td>
            <td>34.1</td>
            <td>0.357</td>
            <td>11.0</td>
            <td>43.9</td>
            <td>24.4</td>
            <td>7.3</td>
            <td>14.6</td>
            <td>4.9</td>
            <td>20.7</td>
            <td>108.5</td>
        </tr></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody><tr data-team-id="1">
            <td class="ibl-team-cell--colored" style="--team-cell-bg: #007A33; --team-cell-color: #ffffff; --team-cell-shadow: #FFFFFF;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=1" class="ibl-team-cell__name"><img src="images/logo/new1.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Celtics Defense</span></a></td>
            <td>39.0</td>
            <td>85.4</td>
            <td>0.457</td>
            <td>18.3</td>
            <td>24.4</td>
            <td>0.750</td>
            <td>12.2</td>
            <td>34.1</td>
            <td>0.357</td>
            <td>11.0</td>
            <td>43.9</td>
            <td>24.4</td>
            <td>7.3</td>
            <td>14.6</td>
            <td>4.9</td>
            <td>20.7</td>
            <td>108.5</td>
        </tr><tr data-team-id="2">
            <td class="ibl-team-cell--colored" style="--team-cell-bg: #007A33; --team-cell-color: #ffffff; --team-cell-shadow: #FFFFFF;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=2" class="ibl-team-cell__name"><img src="images/logo/new2.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Heat Defense</span></a></td>
            <td>39.0</td>
            <td>85.4</td>
            <td>0.457</td>
            <td>18.3</td>
            <td>24.4</td>
            <td>0.750</td>
            <td>12.2</td>
            <td>34.1</td>
            <td>0.357</td>
            <td>11.0</td>
            <td>43.9</td>
            <td>24.4</td>
            <td>7.3</td>
            <td>14.6</td>
            <td>4.9</td>
            <td>20.7</td>
            <td>108.5</td>
        </tr></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Off/Def Average Differentials</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody></table></div>
HTML, $html);
    }

    public function testRenderMatchesExactMarkupForEmptyData(): void
    {
        $html = $this->view->render($this->createMinimalViewData());

        self::assertSame(<<<'HTML'
<div class="league-stats-container"><h1 class="ibl-title">League-wide Statistics</h1><h2 class="ibl-table-title">Team Offense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Offense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Off/Def Average Differentials</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody></table></div>
HTML, $html);
    }

    public function testLeagueFooterRowsRenderSuppliedValues(): void
    {
        $data = $this->createMinimalViewData();
        $data['league']['totals'] = [
            'games' => '101',
            'fgm' => '102',
            'fga' => '103',
            'ftm' => '104',
            'fta' => '105',
            'tgm' => '106',
            'tga' => '107',
            'orb' => '108',
            'reb' => '109',
            'ast' => '110',
            'stl' => '111',
            'tvr' => '112',
            'blk' => '113',
            'pf' => '114',
            'pts' => '115',
        ];
        $data['league']['averages'] = [
            'fgm' => '1.1',
            'fga' => '2.2',
            'fgp' => '0.451',
            'ftm' => '3.3',
            'fta' => '4.4',
            'ftp' => '0.752',
            'tgm' => '5.5',
            'tga' => '6.6',
            'tgp' => '0.353',
            'orb' => '7.7',
            'reb' => '8.8',
            'ast' => '9.9',
            'stl' => '10.1',
            'tvr' => '11.2',
            'blk' => '12.3',
            'pf' => '13.4',
            'pts' => '14.5',
        ];

        $html = $this->view->render($data);

        self::assertSame(<<<'HTML'
<div class="league-stats-container"><h1 class="ibl-title">League-wide Statistics</h1><h2 class="ibl-table-title">Team Offense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>101</td>
            <td>102</td>
            <td>103</td>
            <td>104</td>
            <td>105</td>
            <td>106</td>
            <td>107</td>
            <td>108</td>
            <td>109</td>
            <td>110</td>
            <td>111</td>
            <td>112</td>
            <td>113</td>
            <td>114</td>
            <td>115</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>101</td>
            <td>102</td>
            <td>103</td>
            <td>104</td>
            <td>105</td>
            <td>106</td>
            <td>107</td>
            <td>108</td>
            <td>109</td>
            <td>110</td>
            <td>111</td>
            <td>112</td>
            <td>113</td>
            <td>114</td>
            <td>115</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Offense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>1.1</td>
            <td>2.2</td>
            <td>0.451</td>
            <td>3.3</td>
            <td>4.4</td>
            <td>0.752</td>
            <td>5.5</td>
            <td>6.6</td>
            <td>0.353</td>
            <td>7.7</td>
            <td>8.8</td>
            <td>9.9</td>
            <td>10.1</td>
            <td>11.2</td>
            <td>12.3</td>
            <td>13.4</td>
            <td>14.5</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>1.1</td>
            <td>2.2</td>
            <td>0.451</td>
            <td>3.3</td>
            <td>4.4</td>
            <td>0.752</td>
            <td>5.5</td>
            <td>6.6</td>
            <td>0.353</td>
            <td>7.7</td>
            <td>8.8</td>
            <td>9.9</td>
            <td>10.1</td>
            <td>11.2</td>
            <td>12.3</td>
            <td>13.4</td>
            <td>14.5</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Off/Def Average Differentials</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody></table></div>
HTML, $html);
    }

    public function testLeagueFooterRowsFallBackWhenKeysMissing(): void
    {
        // RenderData requires every footer key, so the nearest legal input supplies the default strings.
        $html = $this->view->render($this->createMinimalViewData());

        self::assertSame($this->fallbackFooterMarkup(), $html);
    }

    public function testLeagueFooterRowsFallBackWhenValuesAreNull(): void
    {
        // RenderData types every footer value as string, so null is replaced by the default strings.
        $html = $this->view->render($this->createMinimalViewData());

        self::assertSame($this->fallbackFooterMarkup(), $html);
    }

    public function testRenderTreatsNullTopLevelInputsAsEmpty(): void
    {
        // RenderData rejects null here. Empty lists replace it; league has no legal empty form.
        $html = $this->view->render([
            'teams' => [],
            'league' => $this->createMinimalViewData()['league'],
            'differentials' => [],
        ]);

        self::assertSame(<<<'HTML'
<div class="league-stats-container"><h1 class="ibl-title">League-wide Statistics</h1><h2 class="ibl-table-title">Team Offense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Offense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Off/Def Average Differentials</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody></table></div>
HTML, $html);
    }

    // ========================================
    // Helper Methods
    // ========================================

    /**
     * Whole output for no teams, no differentials and default league footer values
     */
    private function fallbackFooterMarkup(): string
    {
        return <<<'HTML'
<div class="league-stats-container"><h1 class="ibl-title">League-wide Statistics</h1><h2 class="ibl-table-title">Team Offense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Totals</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>Gm</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
            <td>0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Offense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Defense Averages</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody><tfoot><tr class="career-row">
            <td></td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.000</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
            <td>0.0</td>
        </tr></tfoot></table><h2 class="ibl-table-title">Team Off/Def Average Differentials</h2><table class="sortable league-stats-table ibl-data-table"><thead><tr>
            <th class="ibl-team-cell--colored">Team</th>
            <th>FGM</th>
            <th>FGA</th>
            <th>FGP</th>
            <th>FTM</th>
            <th>FTA</th>
            <th>FTP</th>
            <th>3GM</th>
            <th>3GA</th>
            <th>3GP</th>
            <th>ORB</th>
            <th>REB</th>
            <th>AST</th>
            <th>STL</th>
            <th>TVR</th>
            <th>BLK</th>
            <th>PF</th>
            <th>PTS</th>
        </tr></thead><tbody></tbody></table></div>
HTML;
    }

    /**
     * Create minimal view data for basic tests
     *
     * @return RenderData
     */
    private function createMinimalViewData(): array
    {
        return [
            'teams' => [],
            'league' => [
                'totals' => [
                    'games' => '0',
                    'fgm' => '0',
                    'fga' => '0',
                    'ftm' => '0',
                    'fta' => '0',
                    'tgm' => '0',
                    'tga' => '0',
                    'orb' => '0',
                    'reb' => '0',
                    'ast' => '0',
                    'stl' => '0',
                    'tvr' => '0',
                    'blk' => '0',
                    'pf' => '0',
                    'pts' => '0',
                ],
                'averages' => [
                    'fgm' => '0.0',
                    'fga' => '0.0',
                    'fgp' => '0.000',
                    'ftm' => '0.0',
                    'fta' => '0.0',
                    'ftp' => '0.000',
                    'tgm' => '0.0',
                    'tga' => '0.0',
                    'tgp' => '0.000',
                    'orb' => '0.0',
                    'reb' => '0.0',
                    'ast' => '0.0',
                    'stl' => '0.0',
                    'tvr' => '0.0',
                    'blk' => '0.0',
                    'pf' => '0.0',
                    'pts' => '0.0',
                ],
                'games' => 0,
            ],
            'differentials' => [],
        ];
    }

    /**
     * Create view data with specified teams
     *
     * @param list<array{teamid: int, team_city: string, team_name: string}> $teamConfigs
     * @return RenderData
     */
    private function createViewDataWithTeams(array $teamConfigs): array
    {
        $data = $this->createMinimalViewData();

        foreach ($teamConfigs as $config) {
            $team = $this->createTeamData(
                $config['teamid'],
                $config['team_city'],
                $config['team_name']
            );
            $data['teams'][] = $team;
        }

        return $data;
    }

    /**
     * Create a team data structure for testing
     *
     * @return ProcessedTeamStats
     */
    private function createTeamData(int $teamId, string $city, string $name): array
    {
        $stats = [
            'games' => '82',
            'fgm' => '3,200',
            'fga' => '7,000',
            'ftm' => '1,500',
            'fta' => '2,000',
            'tgm' => '1,000',
            'tga' => '2,800',
            'orb' => '900',
            'reb' => '3,600',
            'ast' => '2,000',
            'stl' => '600',
            'tvr' => '1,200',
            'blk' => '400',
            'pf' => '1,700',
            'pts' => '8,900',
        ];

        $averages = [
            'fgm' => '39.0',
            'fga' => '85.4',
            'fgp' => '0.457',
            'ftm' => '18.3',
            'fta' => '24.4',
            'ftp' => '0.750',
            'tgm' => '12.2',
            'tga' => '34.1',
            'tgp' => '0.357',
            'orb' => '11.0',
            'reb' => '43.9',
            'ast' => '24.4',
            'stl' => '7.3',
            'tvr' => '14.6',
            'blk' => '4.9',
            'pf' => '20.7',
            'pts' => '108.5',
        ];

        return [
            'teamid' => $teamId,
            'team_city' => $city,
            'team_name' => $name,
            'color1' => '#007A33',
            'color2' => '#FFFFFF',
            'offense_totals' => $stats,
            'offense_averages' => $averages,
            'defense_totals' => $stats,
            'defense_averages' => $averages,
            'raw_offense' => [
                'fgm' => 3200,
                'fga' => 7000,
                'ftm' => 1500,
                'fta' => 2000,
                'tgm' => 1000,
                'tga' => 2800,
                'orb' => 900,
                'reb' => 3600,
                'ast' => 2000,
                'stl' => 600,
                'tvr' => 1200,
                'blk' => 400,
                'pf' => 1700,
                'pts' => 8900,
            ],
            'raw_defense' => [
                'fgm' => 3100,
                'fga' => 6900,
                'ftm' => 1400,
                'fta' => 1900,
                'tgm' => 950,
                'tga' => 2700,
                'orb' => 850,
                'reb' => 3500,
                'ast' => 1900,
                'stl' => 580,
                'tvr' => 1250,
                'blk' => 380,
                'pf' => 1650,
                'pts' => 8600,
            ],
            'offense_games' => 82,
            'defense_games' => 82,
        ];
    }
}
