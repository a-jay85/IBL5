<?php

declare(strict_types=1);

namespace Tests\GameBoxscore;

use GameBoxscore\Contracts\GameBoxscoreServiceInterface;
use GameBoxscore\GameBoxscoreView;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Player\PlayerImageHelper;

/**
 * @phpstan-import-type GameBoxscoreViewModel from GameBoxscoreServiceInterface
 * @phpstan-import-type GameBoxscorePlayerRow from GameBoxscoreServiceInterface
 * @phpstan-import-type GameBoxscoreTeamHeader from GameBoxscoreServiceInterface
 * @phpstan-import-type GameBoxscoreTotals from GameBoxscoreServiceInterface
 *
 * @covers \GameBoxscore\GameBoxscoreView
 */
class GameBoxscoreViewTest extends TestCase
{
    private GameBoxscoreView $view;

    protected function setUp(): void
    {
        $this->view = new GameBoxscoreView();
    }

    public function testRendersScoreHeaderWithScoresDateAndGame(): void
    {
        $output = $this->view->render($this->buildViewModel());

        self::assertStringContainsString('105', $output);
        self::assertStringContainsString('98', $output);
        self::assertStringContainsString('2026-02-20', $output);
        self::assertStringContainsString('Game 1', $output);
        self::assertStringContainsString('images/logo/new1.png', $output);
        self::assertStringContainsString('images/logo/new2.png', $output);
    }

    public function testRendersBothTeamPanelsWithSortableTables(): void
    {
        $output = $this->view->render($this->buildViewModel());

        self::assertStringContainsString('data-team-panel="away"', $output);
        self::assertStringContainsString('data-team-panel="home"', $output);
        self::assertSame(
            2,
            substr_count($output, 'class="ibl-data-table team-table sortable game-boxscore__table"'),
        );

        // Home is the default-selected side.
        self::assertStringContainsString('id="boxscore-team-home" checked', $output);
        self::assertStringNotContainsString('id="boxscore-team-away" checked', $output);
    }

    public function testRenderWithoutSelectedTeamKeepsHomeChecked(): void
    {
        $output = $this->view->render($this->buildViewModel());

        self::assertStringContainsString('id="boxscore-team-home" checked', $output);
        self::assertStringNotContainsString('id="boxscore-team-away" checked', $output);
        self::assertSame(1, substr_count($output, ' checked'));
    }

    public function testRenderWithAwayTeamIdChecksAwayRadio(): void
    {
        $output = $this->view->render($this->buildViewModel(), 1);

        self::assertStringContainsString('id="boxscore-team-away" checked', $output);
        self::assertStringNotContainsString('id="boxscore-team-home" checked', $output);
        self::assertSame(1, substr_count($output, ' checked'));
    }

    #[DataProvider('nonAwayTeamIdProvider')]
    public function testRenderKeepsHomeCheckedForNonAwayTeamIds(int $selectedTeamId): void
    {
        $output = $this->view->render($this->buildViewModel(), $selectedTeamId);

        self::assertStringContainsString('id="boxscore-team-home" checked', $output);
        self::assertStringNotContainsString('id="boxscore-team-away" checked', $output);
    }

    /**
     * @return array<string, array{int}>
     */
    public static function nonAwayTeamIdProvider(): array
    {
        return [
            'home id' => [2],
            'no selection (missing or junk narrowed to 0)' => [0],
            'unknown id' => [99],
            'negative id' => [-1],
        ];
    }

    public function testRenderKeepsHomeCheckedWhenAwayTeamIdIsZero(): void
    {
        $viewModel = $this->buildViewModel();
        $viewModel['awayTeam']['teamId'] = 0;

        $output = $this->view->render($viewModel, 0);

        self::assertStringContainsString('id="boxscore-team-home" checked', $output);
        self::assertStringNotContainsString('id="boxscore-team-away" checked', $output);
    }

    public function testEachTableCarriesItsOwnTeamColorVariables(): void
    {
        $output = $this->view->render($this->buildViewModel());

        // Away table takes the away team's colour pair, home table the home pair.
        self::assertStringContainsString(
            'game-boxscore__table" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;"',
            $output,
        );
        self::assertStringContainsString(
            'game-boxscore__table" style="--team-color-primary: #00FF00; --team-color-secondary: #FFFF00;"',
            $output,
        );
    }

    public function testNameCellUsesIblPlayerCell(): void
    {
        $output = $this->view->render($this->buildViewModel());

        self::assertStringContainsString('<td class="ibl-player-cell sep-r-team">', $output);
        self::assertStringNotContainsString('<td class="player-cell">', $output);
    }

    public function testRendersAllSeventeenColumnsInOrder(): void
    {
        $output = $this->view->render($this->buildViewModel());

        // Only the team-coloured boundaries (after Name, Min, 3PA and PTS) carry a
        // separator in the header; the weak shooting-pair splits are body-only, so
        // the FGA/FTA headers stay bare.
        $expectedOrder = [
            '<th>Pos</th>', '<th class="sep-r-team">Name</th>', '<th class="sep-r-team">Min</th>',
            '<th>FGM</th>', '<th>FGA</th>',
            '<th>FTM</th>', '<th>FTA</th>',
            '<th>3PM</th>', '<th class="sep-r-team">3PA</th>',
            '<th class="sep-r-team" data-col="pts">PTS</th>', '<th>ORB</th>', '<th>REB</th>', '<th>AST</th>',
            '<th>STL</th>', '<th>BLK</th>', '<th>TOV</th>', '<th>PF</th>',
        ];

        self::assertCount(17, $expectedOrder);
        self::assertStringContainsString(implode('', $expectedOrder), $output);
        self::assertStringContainsString('<td class="sep-r-team game-boxscore__cell--pts">30</td>', $output);
    }

    public function testRendersTotalsRowInTfoot(): void
    {
        $output = $this->view->render($this->buildViewModel());

        self::assertStringContainsString('<tfoot><tr class="game-boxscore__totals">', $output);
        // Away totals: 30 + 20 = 50 points.
        self::assertStringContainsString(
            '<tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td>'
                . '<td class="sep-r-team">60</td><td>18</td><td class="sep-r-weak">34</td>'
                . '<td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td>'
                . '<td class="sep-r-team game-boxscore__cell--pts">50</td>',
            $output,
        );
    }

    public function testRendersEmptyStateWhenNoPlayers(): void
    {
        $viewModel = $this->buildViewModel();
        $viewModel['awayPlayers'] = [];

        $output = $this->view->render($viewModel);

        self::assertStringContainsString('colspan="17"', $output);
        self::assertStringContainsString('No player stats recorded for this game.', $output);
        // The home side still renders its players.
        self::assertStringContainsString('Home Guard', $output);
    }

    public function testRendersNotFoundPanelWhenNotFound(): void
    {
        $viewModel = $this->buildViewModel();
        $viewModel['found'] = false;

        $output = $this->view->render($viewModel);

        self::assertStringContainsString('game-boxscore-not-found', $output);
        self::assertStringContainsString('Game Not Found', $output);
        self::assertStringNotContainsString('<table', $output);
        self::assertStringNotContainsString('2026-02-20', $output);
    }

    public function testFoundRenderHasExactlyOneVisuallyHiddenHeadingOne(): void
    {
        $output = $this->view->render($this->buildViewModel());

        self::assertSame(1, substr_count($output, '<h1'));
        self::assertStringContainsString('<h1 class="sr-only">Game Boxscore</h1>', $output);
    }

    public function testFoundRenderHeadingOneOpensSectionBeforeScoreboard(): void
    {
        $output = $this->view->render($this->buildViewModel());

        self::assertStringStartsWith('<section class="game-boxscore"><h1 class="sr-only">Game Boxscore</h1>', $output);

        $h1 = strpos($output, '<h1 class="sr-only">');
        $scoreboard = strpos($output, 'game-boxscore__scoreboard');
        self::assertNotFalse($h1);
        self::assertNotFalse($scoreboard);
        self::assertLessThan($scoreboard, $h1);
    }

    public function testNotFoundRenderKeepsSingleVisibleHeadingOne(): void
    {
        $viewModel = $this->buildViewModel();
        $viewModel['found'] = false;

        $output = $this->view->render($viewModel);

        self::assertSame(1, substr_count($output, '<h1'));
        self::assertStringContainsString('<h1 class="ibl-title">Game Not Found</h1>', $output);
        self::assertStringNotContainsString('sr-only', $output);
    }

    /**
     * @return GameBoxscoreViewModel
     */
    private function buildViewModel(): array
    {
        return [
            'found' => true,
            'date' => '2026-02-20',
            'gameOfThatDay' => 1,
            'awayTeam' => $this->buildTeam(1, 'Away Team', 'Away City', 'FF0000', '0000FF', 105),
            'homeTeam' => $this->buildTeam(2, 'Home Team', 'Home City', '00FF00', 'FFFF00', 98),
            'awayPlayers' => [
                $this->buildPlayer(10, 'PG', 'Away Guard', 30),
                $this->buildPlayer(11, 'C', 'Away Center', 20),
            ],
            'homePlayers' => [
                $this->buildPlayer(20, 'SG', 'Home Guard', 25),
            ],
            'awayTotals' => $this->buildTotals(50),
            'homeTotals' => $this->buildTotals(25),
        ];
    }

    /**
     * @return GameBoxscoreTeamHeader
     */
    private function buildTeam(int $teamId, string $name, string $city, string $color1, string $color2, int $score): array
    {
        return [
            'teamId' => $teamId,
            'name' => $name,
            'city' => $city,
            'color1' => $color1,
            'color2' => $color2,
            'score' => $score,
        ];
    }

    /**
     * @return GameBoxscorePlayerRow
     */
    private function buildPlayer(int $pid, string $pos, string $name, int $pts): array
    {
        return [
            'pid' => $pid,
            'pos' => $pos,
            'name' => $name,
            'min' => 30,
            'fgm' => 9,
            'fga' => 17,
            'ftm' => 4,
            'fta' => 5,
            'tpm' => 2,
            'tpa' => 6,
            'pts' => $pts,
            'orb' => 2,
            'reb' => 8,
            'ast' => 5,
            'stl' => 1,
            'blk' => 1,
            'tov' => 3,
            'pf' => 2,
        ];
    }

    /**
     * @return GameBoxscoreTotals
     */
    private function buildTotals(int $pts): array
    {
        return [
            'min' => 60,
            'fgm' => 18,
            'fga' => 34,
            'ftm' => 8,
            'fta' => 10,
            'tpm' => 4,
            'tpa' => 11,
            'pts' => $pts,
            'orb' => 4,
            'reb' => 16,
            'ast' => 10,
            'stl' => 2,
            'blk' => 2,
            'tov' => 6,
            'pf' => 4,
        ];
    }

    public function testExactMarkupForFullBoxscore(): void
    {
        $html = $this->view->render($this->buildDistinctViewModel(), 11);

        self::assertSame(<<<'HTML'
<section class="game-boxscore"><h1 class="sr-only">Game Boxscore</h1><div class="game-boxscore__scoreboard" style="--team-color-primary: #AA1100; --team-color-secondary: #CC3300;"><div class="game-boxscore__meta"><span class="game-boxscore__date">2026-03-14</span><span class="game-boxscore__game-number">Game 7</span></div><div class="game-boxscore__matchup"><div class="game-boxscore__team game-boxscore__team--away"><img class="game-boxscore__logo" src="images/logo/new11.png" alt="Austin Comets logo"><span class="game-boxscore__team-name">Austin Comets</span><span class="game-boxscore__score">111</span></div><span class="game-boxscore__at">@</span><div class="game-boxscore__team game-boxscore__team--home"><img class="game-boxscore__logo" src="images/logo/new22.png" alt="Boston Rockets logo"><span class="game-boxscore__team-name">Boston Rockets</span><span class="game-boxscore__score">99</span></div></div></div><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-away" checked><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-home"><div class="game-boxscore__tabs"><label class="game-boxscore__tab" for="boxscore-team-away">Away</label><label class="game-boxscore__tab" for="boxscore-team-home">Home</label></div><div class="game-boxscore__panel game-boxscore__panel--away" data-team-panel="away"><h2 class="ibl-table-title">Austin Comets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #AA1100; --team-color-secondary: #BB2200;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td>PG</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(31, 'Ann Point', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">36</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">21</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr><tr><td>C</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(32, 'Bo Post', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">29</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">17</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">240</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">111</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div><div class="game-boxscore__panel game-boxscore__panel--home" data-team-panel="home"><h2 class="ibl-table-title">Boston Rockets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #CC3300; --team-color-secondary: #DD4400;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td>SG</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(41, 'Cy Wing', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">34</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">23</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr><tr><td>SF</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(42, 'Di Stretch', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">27</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">15</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">241</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">99</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div></section>
HTML, $html);
    }

    public function testExactMarkupForBothSideModifiers(): void
    {
        $html = $this->view->render($this->buildDistinctViewModel(), 22);

        self::assertSame(<<<'HTML'
<section class="game-boxscore"><h1 class="sr-only">Game Boxscore</h1><div class="game-boxscore__scoreboard" style="--team-color-primary: #AA1100; --team-color-secondary: #CC3300;"><div class="game-boxscore__meta"><span class="game-boxscore__date">2026-03-14</span><span class="game-boxscore__game-number">Game 7</span></div><div class="game-boxscore__matchup"><div class="game-boxscore__team game-boxscore__team--away"><img class="game-boxscore__logo" src="images/logo/new11.png" alt="Austin Comets logo"><span class="game-boxscore__team-name">Austin Comets</span><span class="game-boxscore__score">111</span></div><span class="game-boxscore__at">@</span><div class="game-boxscore__team game-boxscore__team--home"><img class="game-boxscore__logo" src="images/logo/new22.png" alt="Boston Rockets logo"><span class="game-boxscore__team-name">Boston Rockets</span><span class="game-boxscore__score">99</span></div></div></div><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-away"><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-home" checked><div class="game-boxscore__tabs"><label class="game-boxscore__tab" for="boxscore-team-away">Away</label><label class="game-boxscore__tab" for="boxscore-team-home">Home</label></div><div class="game-boxscore__panel game-boxscore__panel--away" data-team-panel="away"><h2 class="ibl-table-title">Austin Comets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #AA1100; --team-color-secondary: #BB2200;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td>PG</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(31, 'Ann Point', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">36</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">21</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr><tr><td>C</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(32, 'Bo Post', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">29</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">17</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">240</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">111</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div><div class="game-boxscore__panel game-boxscore__panel--home" data-team-panel="home"><h2 class="ibl-table-title">Boston Rockets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #CC3300; --team-color-secondary: #DD4400;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td>SG</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(41, 'Cy Wing', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">34</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">23</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr><tr><td>SF</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(42, 'Di Stretch', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">27</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">15</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">241</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">99</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div></section>
HTML, $html);
        self::assertStringContainsString('game-boxscore__team--away', $html);
        self::assertStringContainsString('game-boxscore__team--home', $html);
        self::assertStringContainsString('game-boxscore__panel--away', $html);
        self::assertStringContainsString('game-boxscore__panel--home', $html);
    }

    public function testExactMarkupForNoSelectedTeam(): void
    {
        $html = $this->view->render($this->buildDistinctViewModel());

        self::assertSame(<<<'HTML'
<section class="game-boxscore"><h1 class="sr-only">Game Boxscore</h1><div class="game-boxscore__scoreboard" style="--team-color-primary: #AA1100; --team-color-secondary: #CC3300;"><div class="game-boxscore__meta"><span class="game-boxscore__date">2026-03-14</span><span class="game-boxscore__game-number">Game 7</span></div><div class="game-boxscore__matchup"><div class="game-boxscore__team game-boxscore__team--away"><img class="game-boxscore__logo" src="images/logo/new11.png" alt="Austin Comets logo"><span class="game-boxscore__team-name">Austin Comets</span><span class="game-boxscore__score">111</span></div><span class="game-boxscore__at">@</span><div class="game-boxscore__team game-boxscore__team--home"><img class="game-boxscore__logo" src="images/logo/new22.png" alt="Boston Rockets logo"><span class="game-boxscore__team-name">Boston Rockets</span><span class="game-boxscore__score">99</span></div></div></div><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-away"><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-home" checked><div class="game-boxscore__tabs"><label class="game-boxscore__tab" for="boxscore-team-away">Away</label><label class="game-boxscore__tab" for="boxscore-team-home">Home</label></div><div class="game-boxscore__panel game-boxscore__panel--away" data-team-panel="away"><h2 class="ibl-table-title">Austin Comets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #AA1100; --team-color-secondary: #BB2200;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td>PG</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(31, 'Ann Point', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">36</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">21</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr><tr><td>C</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(32, 'Bo Post', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">29</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">17</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">240</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">111</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div><div class="game-boxscore__panel game-boxscore__panel--home" data-team-panel="home"><h2 class="ibl-table-title">Boston Rockets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #CC3300; --team-color-secondary: #DD4400;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td>SG</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(41, 'Cy Wing', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">34</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">23</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr><tr><td>SF</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(42, 'Di Stretch', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">27</td><td>7</td><td class="sep-r-weak">13</td><td>3</td><td class="sep-r-weak">4</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">15</td><td>1</td><td>9</td><td>8</td><td>5</td><td>10</td><td>12</td><td>14</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">241</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">99</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div></section>
HTML, $html);
    }

    public function testExactMarkupForEmptyAndSparseValues(): void
    {
        $empty = array_merge($this->buildDistinctViewModel(), ['awayPlayers' => [], 'homePlayers' => []]);
        $single = array_merge($this->buildDistinctViewModel(), [
            'awayPlayers' => [$this->buildPlayer(33, 'PF', 'Lone Away', 12)],
            'homePlayers' => [$this->buildPlayer(44, 'SF', 'Lone Home', 14)],
        ]);

        $html = $this->view->render($empty);
        self::assertSame(<<<'HTML'
<section class="game-boxscore"><h1 class="sr-only">Game Boxscore</h1><div class="game-boxscore__scoreboard" style="--team-color-primary: #AA1100; --team-color-secondary: #CC3300;"><div class="game-boxscore__meta"><span class="game-boxscore__date">2026-03-14</span><span class="game-boxscore__game-number">Game 7</span></div><div class="game-boxscore__matchup"><div class="game-boxscore__team game-boxscore__team--away"><img class="game-boxscore__logo" src="images/logo/new11.png" alt="Austin Comets logo"><span class="game-boxscore__team-name">Austin Comets</span><span class="game-boxscore__score">111</span></div><span class="game-boxscore__at">@</span><div class="game-boxscore__team game-boxscore__team--home"><img class="game-boxscore__logo" src="images/logo/new22.png" alt="Boston Rockets logo"><span class="game-boxscore__team-name">Boston Rockets</span><span class="game-boxscore__score">99</span></div></div></div><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-away"><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-home" checked><div class="game-boxscore__tabs"><label class="game-boxscore__tab" for="boxscore-team-away">Away</label><label class="game-boxscore__tab" for="boxscore-team-home">Home</label></div><div class="game-boxscore__panel game-boxscore__panel--away" data-team-panel="away"><h2 class="ibl-table-title">Austin Comets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #AA1100; --team-color-secondary: #BB2200;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td colspan="17" class="game-boxscore__empty">No player stats recorded for this game.</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">240</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">111</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div><div class="game-boxscore__panel game-boxscore__panel--home" data-team-panel="home"><h2 class="ibl-table-title">Boston Rockets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #CC3300; --team-color-secondary: #DD4400;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td colspan="17" class="game-boxscore__empty">No player stats recorded for this game.</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">241</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">99</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div></section>
HTML, $html);

        $html = $this->view->render($single);
        self::assertSame(<<<'HTML'
<section class="game-boxscore"><h1 class="sr-only">Game Boxscore</h1><div class="game-boxscore__scoreboard" style="--team-color-primary: #AA1100; --team-color-secondary: #CC3300;"><div class="game-boxscore__meta"><span class="game-boxscore__date">2026-03-14</span><span class="game-boxscore__game-number">Game 7</span></div><div class="game-boxscore__matchup"><div class="game-boxscore__team game-boxscore__team--away"><img class="game-boxscore__logo" src="images/logo/new11.png" alt="Austin Comets logo"><span class="game-boxscore__team-name">Austin Comets</span><span class="game-boxscore__score">111</span></div><span class="game-boxscore__at">@</span><div class="game-boxscore__team game-boxscore__team--home"><img class="game-boxscore__logo" src="images/logo/new22.png" alt="Boston Rockets logo"><span class="game-boxscore__team-name">Boston Rockets</span><span class="game-boxscore__score">99</span></div></div></div><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-away"><input class="game-boxscore__radio" type="radio" name="boxscore-team" id="boxscore-team-home" checked><div class="game-boxscore__tabs"><label class="game-boxscore__tab" for="boxscore-team-away">Away</label><label class="game-boxscore__tab" for="boxscore-team-home">Home</label></div><div class="game-boxscore__panel game-boxscore__panel--away" data-team-panel="away"><h2 class="ibl-table-title">Austin Comets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #AA1100; --team-color-secondary: #BB2200;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td>PF</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(33, 'Lone Away', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">30</td><td>9</td><td class="sep-r-weak">17</td><td>4</td><td class="sep-r-weak">5</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">12</td><td>2</td><td>8</td><td>5</td><td>1</td><td>1</td><td>3</td><td>2</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">240</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">111</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div><div class="game-boxscore__panel game-boxscore__panel--home" data-team-panel="home"><h2 class="ibl-table-title">Boston Rockets</h2><div class="table-scroll-wrapper"><div class="table-scroll-container"><table class="ibl-data-table team-table sortable game-boxscore__table" style="--team-color-primary: #CC3300; --team-color-secondary: #DD4400;"><thead><tr><th>Pos</th><th class="sep-r-team">Name</th><th class="sep-r-team">Min</th><th>FGM</th><th>FGA</th><th>FTM</th><th>FTA</th><th>3PM</th><th class="sep-r-team">3PA</th><th class="sep-r-team" data-col="pts">PTS</th><th>ORB</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TOV</th><th>PF</th></tr></thead><tbody><tr><td>SF</td>
HTML . PlayerImageHelper::renderFlexiblePlayerCell(44, 'Lone Home', 'sep-r-team') . <<<'HTML'
<td class="sep-r-team">30</td><td>9</td><td class="sep-r-weak">17</td><td>4</td><td class="sep-r-weak">5</td><td>2</td><td class="sep-r-team">6</td><td class="sep-r-team game-boxscore__cell--pts">14</td><td>2</td><td>8</td><td>5</td><td>1</td><td>1</td><td>3</td><td>2</td></tr></tbody><tfoot><tr class="game-boxscore__totals"><td>Totals</td><td class="sep-r-team"></td><td class="sep-r-team">241</td><td>18</td><td class="sep-r-weak">34</td><td>8</td><td class="sep-r-weak">10</td><td>4</td><td class="sep-r-team">11</td><td class="sep-r-team game-boxscore__cell--pts">99</td><td>4</td><td>16</td><td>10</td><td>2</td><td>2</td><td>6</td><td>4</td></tr></tfoot></table></div></div></div></section>
HTML, $html);

        $html = $this->view->render(array_merge($empty, ['found' => false]));
        self::assertSame(<<<'HTML'
<div class="ibl-card game-boxscore-not-found"><h1 class="ibl-title">Game Not Found</h1><p>No boxscore exists for the requested date and game.</p></div>
HTML, $html);
    }

    /**
     * Every printed value differs, so a moved or dropped operand changes the output.
     *
     * @return GameBoxscoreViewModel
     */
    private function buildDistinctViewModel(): array
    {
        $stats = ['fgm' => 7, 'fga' => 13, 'ftm' => 3, 'fta' => 4, 'tpm' => 2, 'tpa' => 6, 'orb' => 1, 'reb' => 9, 'ast' => 8, 'stl' => 5, 'blk' => 10, 'tov' => 12, 'pf' => 14];

        return [
            'found' => true,
            'date' => '2026-03-14',
            'gameOfThatDay' => 7,
            'awayTeam' => $this->buildTeam(11, 'Comets', 'Austin', 'AA1100', 'BB2200', 111),
            'homeTeam' => $this->buildTeam(22, 'Rockets', 'Boston', 'CC3300', 'DD4400', 99),
            'awayPlayers' => [
                array_merge($this->buildPlayer(31, 'PG', 'Ann Point', 21), $stats, ['min' => 36]),
                array_merge($this->buildPlayer(32, 'C', 'Bo Post', 17), $stats, ['min' => 29]),
            ],
            'homePlayers' => [
                array_merge($this->buildPlayer(41, 'SG', 'Cy Wing', 23), $stats, ['min' => 34]),
                array_merge($this->buildPlayer(42, 'SF', 'Di Stretch', 15), $stats, ['min' => 27]),
            ],
            'awayTotals' => array_merge($this->buildTotals(111), ['min' => 240]),
            'homeTotals' => array_merge($this->buildTotals(99), ['min' => 241]),
        ];
    }
}
