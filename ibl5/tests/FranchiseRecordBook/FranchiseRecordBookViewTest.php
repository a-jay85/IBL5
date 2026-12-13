<?php

declare(strict_types=1);

namespace Tests\FranchiseRecordBook;

use FranchiseRecordBook\FranchiseRecordBookView;
use PHPUnit\Framework\TestCase;
use Player\PlayerImageHelper;
use UI\TeamCellHelper;

/**
 * @covers \FranchiseRecordBook\FranchiseRecordBookView
 */
class FranchiseRecordBookViewTest extends TestCase
{
    private FranchiseRecordBookView $view;

    protected function setUp(): void
    {
        $this->view = new FranchiseRecordBookView();
    }

    /**
     * @return array{id: int, scope: string, teamid: int, record_type: string, stat_category: string, ranking: int, player_name: string, car_block_id: int|null, pid: int|null, stat_value: string, stat_raw: int, team_of_record: int|null, season_year: int|null, career_total: int|null}
     */
    private static function makeRecord(
        string $recordType = 'career',
        int $teamOfRecord = 0,
        ?int $careerTotal = 25000,
    ): array {
        return [
            'id' => 1,
            'scope' => 'league',
            'teamid' => 0,
            'record_type' => $recordType,
            'stat_category' => 'pts',
            'ranking' => 1,
            'player_name' => 'Test Player',
            'car_block_id' => 100,
            'pid' => 42,
            'stat_value' => '20.5',
            'stat_raw' => 2050,
            'team_of_record' => $teamOfRecord,
            'season_year' => null,
            'career_total' => $careerTotal,
        ];
    }

    /**
     * @return array{teamid: int, team_name: string, color1: string, color2: string}
     */
    private static function makeTeam(int $teamId = 1): array
    {
        return [
            'teamid' => $teamId,
            'team_name' => 'Test Team',
            'color1' => '008040',
            'color2' => 'FFFFFF',
        ];
    }

    public function testCareerRecordWithNoTeamShowsRetired(): void
    {
        $record = self::makeRecord('career', 0);

        $data = [
            'singleSeason' => ['ppg' => [], 'rpg' => [], 'apg' => [], 'spg' => [], 'bpg' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'career' => ['pts' => [$record], 'trb' => [], 'ast' => [], 'stl' => [], 'blk' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'team' => null,
            'teams' => [self::makeTeam()],
            'scope' => 'league',
        ];

        $html = $this->view->render($data);

        $this->assertStringContainsString('<td class="record-book-retired-cell">Retired</td>', $html);
    }

    public function testCareerRecordWithTeamShowsTeamCell(): void
    {
        $record = self::makeRecord('career', 1);

        $data = [
            'singleSeason' => ['ppg' => [], 'rpg' => [], 'apg' => [], 'spg' => [], 'bpg' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'career' => ['pts' => [$record], 'trb' => [], 'ast' => [], 'stl' => [], 'blk' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'team' => null,
            'teams' => [self::makeTeam(1)],
            'scope' => 'league',
        ];

        $html = $this->view->render($data);

        $this->assertStringNotContainsString('Retired</td>', $html);
        $this->assertStringContainsString('Test Team', $html);
    }

    public function testRenderContentReturnsTitle(): void
    {
        $data = [
            'singleSeason' => ['ppg' => [], 'rpg' => [], 'apg' => [], 'spg' => [], 'bpg' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'career' => ['pts' => [], 'trb' => [], 'ast' => [], 'stl' => [], 'blk' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'team' => null,
            'teams' => [self::makeTeam()],
            'scope' => 'league',
        ];

        $html = $this->view->renderContent($data);

        $this->assertStringContainsString('ibl-title', $html);
        $this->assertStringContainsString('League-Wide', $html);
    }

    public function testRenderContentDoesNotContainSelector(): void
    {
        $data = [
            'singleSeason' => ['ppg' => [], 'rpg' => [], 'apg' => [], 'spg' => [], 'bpg' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'career' => ['pts' => [], 'trb' => [], 'ast' => [], 'stl' => [], 'blk' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'team' => null,
            'teams' => [self::makeTeam()],
            'scope' => 'league',
        ];

        $html = $this->view->renderContent($data);

        $this->assertStringNotContainsString('<select', $html);
        $this->assertStringNotContainsString('record-book-team-selector', $html);
    }

    public function testRenderWrapsContentInTargetDiv(): void
    {
        $data = [
            'singleSeason' => ['ppg' => [], 'rpg' => [], 'apg' => [], 'spg' => [], 'bpg' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'career' => ['pts' => [], 'trb' => [], 'ast' => [], 'stl' => [], 'blk' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'team' => null,
            'teams' => [self::makeTeam()],
            'scope' => 'league',
        ];

        $html = $this->view->render($data);

        $this->assertStringContainsString('id="record-book-content"', $html);
    }

    public function testRenderSelectHasHtmxAttributes(): void
    {
        $data = [
            'singleSeason' => ['ppg' => [], 'rpg' => [], 'apg' => [], 'spg' => [], 'bpg' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'career' => ['pts' => [], 'trb' => [], 'ast' => [], 'stl' => [], 'blk' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'team' => null,
            'teams' => [self::makeTeam()],
            'scope' => 'league',
        ];

        $html = $this->view->render($data);

        $this->assertStringContainsString('hx-get=', $html);
        $this->assertStringContainsString('hx-target="#record-book-content"', $html);
        $this->assertStringContainsString('hx-swap="innerHTML"', $html);
    }

    public function testSingleSeasonRecordWithNoTeamShowsEmptyCell(): void
    {
        $record = self::makeRecord('single_season', 0, null);
        $record['stat_category'] = 'ppg';
        $record['season_year'] = 2005;

        $data = [
            'singleSeason' => ['ppg' => [$record], 'rpg' => [], 'apg' => [], 'spg' => [], 'bpg' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'career' => ['pts' => [], 'trb' => [], 'ast' => [], 'stl' => [], 'blk' => [], 'fg_pct' => [], 'ft_pct' => [], 'three_pct' => []],
            'team' => null,
            'teams' => [self::makeTeam()],
            'scope' => 'league',
        ];

        $html = $this->view->render($data);

        $this->assertStringNotContainsString('Retired</td>', $html);
        $this->assertStringContainsString('<td></td>', $html);
    }

    public function testExactMarkupForLeaguePageSelectorAndSections(): void
    {
        $secondTeam = self::makeTeam(2);
        $secondTeam['team_name'] = 'Two <Team>';

        $linked = self::makeRecord('single_season', 1, null);
        $linked['player_name'] = 'A & B';
        $linked['pid'] = 1;
        $linked['season_year'] = 2005;
        $noTeam = self::makeRecord('single_season', 0, null);
        $noTeam['pid'] = 0;
        $noTeam['season_year'] = 2006;
        $nullTeam = self::makeRecord('single_season', 0, null);
        $nullTeam['team_of_record'] = null;
        $nullTeam['pid'] = null;
        $nullTeam['season_year'] = 2007;
        $noYear = self::makeRecord('single_season', 1, null);

        $onTeam = self::makeRecord('career', 1, 25000);
        $onTeam['pid'] = 1;
        $retired = self::makeRecord('career', 0, null);
        $nullCareerTeam = self::makeRecord('career', 0, 0);
        $nullCareerTeam['team_of_record'] = null;

        $html = $this->view->render([
            'singleSeason' => ['ppg' => [], 'rpg' => [$linked, $noTeam, $nullTeam, $noYear]],
            'career' => ['pts' => [], 'trb' => [$onTeam, $retired, $nullCareerTeam]],
            'team' => null,
            'teams' => [self::makeTeam(1), $secondTeam],
            'scope' => 'league',
        ]);
        $html = strtr($html, [
            PlayerImageHelper::renderThumbnail(1) => '{thumb-1}',
            PlayerImageHelper::renderThumbnail(42) => '{thumb-42}',
            TeamCellHelper::renderTeamCell(1, 'Test Team', '008040', 'FFFFFF') => '{team-1}',
            TeamCellHelper::teamPageUrl(1, 2005) => '{team-url-1-2005}',
        ]);
        self::assertSame(<<<'HTML'
<form method="get" class="record-book-team-selector">
    <input type="hidden" name="name" value="FranchiseRecordBook">
    <label for="record-book-team">Select Team:</label>
    <select name="teamid" id="record-book-team"
        hx-get="modules.php?name=FranchiseRecordBook&amp;op=api"
        hx-target="#record-book-content"
        hx-swap="innerHTML"
        hx-trigger="change"
        hx-include="this"
        data-ibl-change="nohtmx-submit">
        <option value="0" selected>League-Wide</option>
                <option value="1">
            Test Team        </option>
                <option value="2">
            Two &lt;Team&gt;        </option>
            </select>
</form>
        <div id="record-book-content"><h1 class="ibl-title">League-Wide Record Book</h1><h3 class="ibl-title record-book-section-title" aria-level="2">Single-Season Records</h3><div class="ibl-grid ibl-grid--3col"><div class="stat-table-wrapper"><table class="ibl-data-table stat-table"><thead><tr><th colspan="5">Rebounds Per Game</th></tr></thead><tbody><tr><td class="rank-cell">1</td><td class="name-cell"><a href="modules.php?name=Player&amp;pa=showpage&amp;pid=1">{thumb-1}A &amp; B</a></td><td class="ibl-stat-highlight">20.50</td><td><a href="{team-url-1-2005}">2005</a></td>{team-1}</tr><tr><td class="rank-cell">1</td><td class="name-cell">Test Player</td><td class="ibl-stat-highlight">20.50</td><td>2006</td><td></td></tr><tr><td class="rank-cell">1</td><td class="name-cell">Test Player</td><td class="ibl-stat-highlight">20.50</td><td>2007</td><td></td></tr><tr><td class="rank-cell">1</td><td class="name-cell"><a href="modules.php?name=Player&amp;pa=showpage&amp;pid=42">{thumb-42}Test Player</a></td><td class="ibl-stat-highlight">20.50</td><td></td>{team-1}</tr></tbody></table></div></div><h3 class="ibl-title record-book-section-title" aria-level="2">Career Records</h3><div class="ibl-grid ibl-grid--3col"><div class="stat-table-wrapper"><table class="ibl-data-table stat-table"><thead><tr><th colspan="5">Total Rebounds</th></tr></thead><tbody><tr><td class="rank-cell">1</td><td class="name-cell"><a href="modules.php?name=Player&amp;pa=showpage&amp;pid=1">{thumb-1}Test Player</a></td><td class="ibl-stat-highlight">20.50</td><td>25,000</td>{team-1}</tr><tr><td class="rank-cell">1</td><td class="name-cell"><a href="modules.php?name=Player&amp;pa=showpage&amp;pid=42">{thumb-42}Test Player</a></td><td class="ibl-stat-highlight">20.50</td><td></td><td class="record-book-retired-cell">Retired</td></tr><tr><td class="rank-cell">1</td><td class="name-cell"><a href="modules.php?name=Player&amp;pa=showpage&amp;pid=42">{thumb-42}Test Player</a></td><td class="ibl-stat-highlight">20.50</td><td>0</td><td class="record-book-retired-cell">Retired</td></tr></tbody></table></div></div></div>
HTML, $html);
    }

    public function testExactMarkupForTeamPageSelectorTitleAndGrid(): void
    {
        $team = self::makeTeam(2);
        $team['team_name'] = "O'Brien & Co";
        $single = self::makeRecord('single_season', 1, null);
        $single['pid'] = 1;
        $single['season_year'] = 2005;
        $career = self::makeRecord('career', 1, 25000);
        $career['pid'] = 1;

        $html = $this->view->render([
            'singleSeason' => ['rpg' => [$single]],
            'career' => ['trb' => [$career]],
            'team' => $team,
            'teams' => [self::makeTeam(1), $team],
            'scope' => 'team',
        ]);
        $html = strtr($html, [
            PlayerImageHelper::renderThumbnail(1) => '{thumb-1}',
            TeamCellHelper::teamPageUrl(1, 2005) => '{team-url-1-2005}',
        ]);
        self::assertSame(<<<'HTML'
<form method="get" class="record-book-team-selector">
    <input type="hidden" name="name" value="FranchiseRecordBook">
    <label for="record-book-team">Select Team:</label>
    <select name="teamid" id="record-book-team"
        hx-get="modules.php?name=FranchiseRecordBook&amp;op=api"
        hx-target="#record-book-content"
        hx-swap="innerHTML"
        hx-trigger="change"
        hx-include="this"
        data-ibl-change="nohtmx-submit">
        <option value="0">League-Wide</option>
                <option value="1">
            Test Team        </option>
                <option value="2" selected>
            O&apos;Brien &amp; Co        </option>
            </select>
</form>
        <div id="record-book-content"><h1 class="ibl-title">O&apos;Brien &amp; Co Franchise Record Book</h1><img src="images/logo/2.jpg" alt="" class="team-logo-banner"><h3 class="ibl-title record-book-section-title" aria-level="2">Single-Season Records</h3><div class="ibl-grid ibl-grid--4col"><div class="stat-table-wrapper"><table class="ibl-data-table stat-table"><thead><tr><th colspan="4">Rebounds Per Game</th></tr></thead><tbody><tr><td class="rank-cell">1</td><td class="name-cell"><a href="modules.php?name=Player&amp;pa=showpage&amp;pid=1">{thumb-1}Test Player</a></td><td class="ibl-stat-highlight">20.50</td><td><a href="{team-url-1-2005}">2005</a></td></tr></tbody></table></div></div></div>
HTML, $html);
    }

    public function testExactMarkupForRenderContentAlone(): void
    {
        $career = self::makeRecord('career', 1, 25000);
        $career['pid'] = 1;

        $html = $this->view->renderContent([
            'singleSeason' => [],
            'career' => ['trb' => [$career]],
            'team' => null,
            'teams' => [self::makeTeam(1)],
            'scope' => 'league',
        ]);
        $html = strtr($html, [
            PlayerImageHelper::renderThumbnail(1) => '{thumb-1}',
            TeamCellHelper::renderTeamCell(1, 'Test Team', '008040', 'FFFFFF') => '{team-1}',
        ]);
        self::assertSame(<<<'HTML'
<h1 class="ibl-title">League-Wide Record Book</h1><h3 class="ibl-title record-book-section-title" aria-level="2">Career Records</h3><div class="ibl-grid ibl-grid--3col"><div class="stat-table-wrapper"><table class="ibl-data-table stat-table"><thead><tr><th colspan="5">Total Rebounds</th></tr></thead><tbody><tr><td class="rank-cell">1</td><td class="name-cell"><a href="modules.php?name=Player&amp;pa=showpage&amp;pid=1">{thumb-1}Test Player</a></td><td class="ibl-stat-highlight">20.50</td><td>25,000</td>{team-1}</tr></tbody></table></div></div>
HTML, $html);
    }

    public function testExactMarkupForPercentageCategories(): void
    {
        $single = self::makeRecord('single_season', 1, null);
        $single['stat_value'] = '0.9';
        $single['season_year'] = 2005;
        $career = self::makeRecord('career', 1, 25000);
        $career['stat_value'] = '0.523';

        $html = $this->view->renderContent([
            'singleSeason' => ['ft_pct' => [$single]],
            'career' => ['fg_pct' => [$career]],
            'team' => null,
            'teams' => [self::makeTeam(1)],
            'scope' => 'league',
        ]);
        $html = strtr($html, [
            PlayerImageHelper::renderThumbnail(42) => '{thumb-42}',
            TeamCellHelper::renderTeamCell(1, 'Test Team', '008040', 'FFFFFF') => '{team-1}',
            TeamCellHelper::teamPageUrl(1, 2005) => '{team-url-1-2005}',
        ]);
        self::assertSame(<<<'HTML'
<h1 class="ibl-title">League-Wide Record Book</h1><h3 class="ibl-title record-book-section-title" aria-level="2">Single-Season Records</h3><div class="ibl-grid ibl-grid--3col"><div class="stat-table-wrapper"><table class="ibl-data-table stat-table"><thead><tr><th colspan="5">Free Throw %</th></tr></thead><tbody><tr><td class="rank-cell">1</td><td class="name-cell"><a href="modules.php?name=Player&amp;pa=showpage&amp;pid=42">{thumb-42}Test Player</a></td><td class="ibl-stat-highlight">0.900</td><td><a href="{team-url-1-2005}">2005</a></td>{team-1}</tr></tbody></table></div></div><h3 class="ibl-title record-book-section-title" aria-level="2">Career Records</h3><div class="ibl-grid ibl-grid--3col"><div class="stat-table-wrapper"><table class="ibl-data-table stat-table"><thead><tr><th colspan="4">Field Goal %</th></tr></thead><tbody><tr><td class="rank-cell">1</td><td class="name-cell"><a href="modules.php?name=Player&amp;pa=showpage&amp;pid=42">{thumb-42}Test Player</a></td><td class="ibl-stat-highlight">0.523</td>{team-1}</tr></tbody></table></div></div>
HTML, $html);
    }

    public function testExactRetiredCellForZeroAndUnknownTeamIds(): void
    {
        $html = $this->view->renderContent([
            'singleSeason' => [],
            'career' => ['trb' => [self::makeRecord('career', 0, null), self::makeRecord('career', 99, null)]],
            'team' => null,
            'teams' => [self::makeTeam(0), self::makeTeam(1)],
            'scope' => 'league',
        ]);

        self::assertSame(2, substr_count($html, '<td class="record-book-retired-cell">Retired</td>'));
    }
}
