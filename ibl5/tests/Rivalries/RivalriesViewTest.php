<?php

declare(strict_types=1);

namespace Tests\Rivalries;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Player\PlayerImageHelper;
use Rivalries\Contracts\RivalriesServiceInterface;
use Rivalries\Contracts\RivalryScorerInterface;
use Rivalries\RivalriesView;
use UI\TeamCellHelper;

/**
 * @phpstan-import-type PairPage from RivalriesServiceInterface
 * @phpstan-import-type ScoredRivalry from RivalryScorerInterface
 */
final class RivalriesViewTest extends TestCase
{
    private const HOSTILE = '<script>alert(1)</script>';

    private RivalriesView $view;

    protected function setUp(): void
    {
        $this->view = new RivalriesView();
    }

    public function testHostileGmNameIsEscapedEverywhere(): void
    {
        $outputs = [
            $this->view->renderPair(self::page(['kind' => 'gms', 'a' => self::HOSTILE, 'a_label' => self::HOSTILE]), 'gms'),
            $this->view->renderGm(self::HOSTILE, [self::rivalry(self::HOSTILE, 'Rival Gm')], true, null),
            $this->view->renderIndex(['franchises' => [], 'gms' => [self::rivalry(self::HOSTILE, 'Rival Gm')]], null, null),
        ];

        foreach ($outputs as $html) {
            self::assertStringContainsString('&lt;script&gt;', $html);
            self::assertStringNotContainsString('<script>alert', $html);
        }
    }

    public function testPairLinksUseUrlencodedParams(): void
    {
        $html = $this->view->renderIndex(['franchises' => [], 'gms' => [self::rivalry('Amy', 'Zed <b>')]], null, null);

        self::assertStringContainsString('a=Amy&amp;b=Zed+%3Cb%3E', $html);
    }

    public function testTeamPageEscapesNameLinksRowsAndShowsEmptyState(): void
    {
        $html = $this->view->renderTeam(self::HOSTILE, [self::rivalry('3', '7')], [], null, [], [], null, null);

        self::assertStringContainsString('&lt;script&gt;alert(1)&lt;/script&gt;&apos;s Rivals</h2>', $html);
        self::assertStringNotContainsString('<script>alert', $html);
        self::assertStringContainsString('op=teams&amp;a=3&amp;b=7', $html);

        $empty = $this->view->renderTeam('New York Metros', [], [], null, [], [], null, null);

        self::assertStringContainsString('This franchise has no rival with 10 or more games yet.', $empty);
        self::assertStringContainsString('<h1 class="ibl-title">Rivalries</h1>', $empty);
        self::assertStringContainsString('>New York Metros&apos;s Rivals</h2>', $empty);
        self::assertStringNotContainsString("Metros' rivals", $empty);
    }

    public function testTeamPageRendersTeamAndGmTitles(): void
    {
        $html = $this->view->renderTeam(
            'Metros',
            [self::rivalry('3', '7')],
            [],
            'Mover Gm',
            [self::rivalry('Mover Gm', 'Rival Gm')],
            [],
            null,
            null,
        );

        self::assertStringContainsString('>Metros&apos;s Rivals</h2>', $html);
        self::assertStringContainsString('Mover Gm&apos;s Rivals', $html);
        self::assertSame(2, substr_count($html, '<table'));
        self::assertStringContainsString('op=gms&amp;a=Mover+Gm&amp;b=Rival+Gm', $html);
    }

    public function testTeamPageWithoutGmShowsEmptyGmTable(): void
    {
        $html = $this->view->renderTeam('Metros', [], [], null, [], [], null, null);

        self::assertStringContainsString('>GM Rivals</h2>', $html);
        self::assertStringContainsString('This franchise has no general manager right now.', $html);
    }

    public function testTeamPageEscapesGmNameInTitle(): void
    {
        $html = $this->view->renderTeam('Metros', [], [], self::HOSTILE, [], [], null, null);

        self::assertStringContainsString('&lt;script&gt;', $html);
        self::assertStringNotContainsString('<script>alert', $html);
    }

    public function testTeamPageWrapsTablesInViewerColorWhenCaptionColorGiven(): void
    {
        $html = $this->view->renderTeam('Metros', [], [], null, [], [], null, null, '112233');

        self::assertStringContainsString('<div class="rivalries-team-colored" style="--team-tab-bg-color: #112233;">', $html);
        self::assertStringEndsWith('</div>', $html);
        self::assertStringStartsWith('<h1 class="ibl-title">Rivalries</h1><div', $html);
    }

    public function testTeamPageHasNoColorWrapperWithoutCaptionColor(): void
    {
        $html = $this->view->renderTeam('Metros', [], [], null, [], [], null, null);

        self::assertStringNotContainsString('rivalries-team-colored', $html);
        self::assertStringNotContainsString('--team-tab-bg-color', $html);
    }

    public function testCaptionColorIsSanitized(): void
    {
        $html = $this->view->renderTeam('Metros', [], [], null, [], [], null, null, '"><script>alert(1)</script>');

        self::assertStringNotContainsString('<script>', $html);
        self::assertStringContainsString('--team-tab-bg-color: #000000;', $html);
    }

    public function testTeamPageHighlightsViewerGmRow(): void
    {
        $html = $this->view->renderTeam('Metros', [], [], 'Mover Gm', [self::rivalry('Mover Gm', 'Rival Gm')], [], null, 'Rival Gm');

        self::assertSame(1, substr_count($html, 'user-team-row'));
    }

    public function testRowWithBothSideColorsGetsGradientCell(): void
    {
        $html = $this->view->renderTeam('Metros', [self::rivalry('3', '7')], ['3' => '002B5C', '7' => 'CE1141'], null, [], [], null, null);

        self::assertStringContainsString('<td class="rivalries-gradient" style="', $html);
        self::assertStringContainsString('--rivalry-color-a: #002B5C', $html);
        self::assertStringContainsString('--rivalry-color-b: #CE1141', $html);
        self::assertStringContainsString('--rivalry-text: #ffffff; --rivalry-text-shadow: #000000;', $html);
    }

    public function testGmRowsGetGradientFromGmColorMap(): void
    {
        $html = $this->view->renderGm('Amy', [self::rivalry('Amy', 'Zed')], true, null, ['Amy' => '112233', 'Zed' => 'e9eaeb']);

        self::assertStringContainsString('<td class="rivalries-gradient" style="--rivalry-color-a: #112233; --rivalry-color-b: #e9eaeb;', $html);
    }

    public function testRowMissingASideColorGetsPlainCell(): void
    {
        $html = $this->view->renderTeam('Metros', [self::rivalry('3', '7')], ['3' => '002B5C'], null, [], [], null, null);

        self::assertStringNotContainsString('rivalries-gradient', $html);
        self::assertMatchesRegularExpression('/<td>1<\/td><td><a href=/', $html);
    }

    public function testIndexStacksCardsWithGradientCellsAndSiteHeaders(): void
    {
        $html = $this->view->renderIndex(
            ['franchises' => [self::rivalry('3', '7')], 'gms' => [self::rivalry('Amy', 'Zed')]],
            null,
            null,
            ['3' => '112233', '7' => 'e9eaeb'],
            ['Amy' => '445566', 'Zed' => 'e9eaeb'],
        );

        self::assertSame(2, substr_count($html, '<td class="rivalries-gradient"'));
        self::assertStringContainsString('--rivalry-color-a: #112233; --rivalry-color-b: #e9eaeb;', $html);
        self::assertStringContainsString('--rivalry-color-a: #445566; --rivalry-color-b: #e9eaeb;', $html);
        self::assertSame(2, substr_count($html, '<h2 class="ibl-card__header">'));
        self::assertStringNotContainsString('rivalries-caption', $html);
        self::assertStringNotContainsString('ibl-grid', $html);
    }

    public function testNullPairRendersEmptyState(): void
    {
        $html = $this->view->renderPair(null, 'teams');

        self::assertStringContainsString('ibl-empty-state', $html);
        self::assertStringNotContainsString('<table', $html);
    }

    public function testBelowCutoffNoteShowsWhenNotQualifying(): void
    {
        $note = 'Fewer than 10 meetings';

        self::assertStringContainsString($note, $this->view->renderPair(self::page(['qualifies' => false]), 'teams'));
        self::assertStringNotContainsString($note, $this->view->renderPair(self::page(['qualifies' => true]), 'teams'));
    }

    public function testEmptyLeagueListsRenderEmptyState(): void
    {
        $html = $this->view->renderIndex(['franchises' => [], 'gms' => []], null, null);

        self::assertSame(2, substr_count($html, 'ibl-empty-state'));
    }

    public function testPairPageRendersRecordStreakSeriesGamesAndPerformers(): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams');

        self::assertStringContainsString('8-4', $html);
        self::assertStringContainsString('Round 2', $html);
        self::assertStringContainsString('won 3 straight', $html);
        self::assertStringContainsString('pid=9001', $html);
        self::assertStringContainsString('<span class="award-year">All-time</span> 8-4', $html);
        self::assertStringNotContainsString('ibl-badge', $html);
        self::assertStringContainsString('101-99', $html);
    }

    /**
     * @return array<string, array{string, string, string}>
     */
    public static function captionTextProvider(): array
    {
        return [
            'two dark colors' => ['002B5C', 'CE1141', '--rivalry-text: #ffffff; --rivalry-text-shadow: #000000;'],
            'two light colors' => ['FDB927', 'FFFFFF', '--rivalry-text: #000000; --rivalry-text-shadow: #ffffff;'],
            // The blended middle (#807593) is dark enough that white wins the worst case.
            'dark into light' => ['1D1160', 'E3D9C6', '--rivalry-text: #ffffff; --rivalry-text-shadow: #000000;'],
        ];
    }

    #[DataProvider('captionTextProvider')]
    public function testTeamColorCaptionsPickReadableText(string $a, string $b, string $expected): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams', ['a' => $a, 'b' => $b]);

        self::assertStringContainsString(
            '<div class="rivalries-pair" style="--rivalry-color-a: #' . $a . '; --rivalry-color-b: #' . $b . '; ' . $expected . '">',
            $html,
        );
        self::assertStringEndsWith('</div></div>', $html);
    }

    public function testTeamColorsAreSanitized(): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams', ['a' => '"><script>', 'b' => '#abc']);

        self::assertStringContainsString('--rivalry-color-a: #000000; --rivalry-color-b: #abc;', $html);
        self::assertStringNotContainsString('<script>', $html);
    }

    public function testPairWithoutColorsHasNoColorWrapper(): void
    {
        self::assertStringNotContainsString('rivalries-pair', $this->view->renderPair(self::page([]), 'teams'));
    }

    /**
     * @return array<string, array{?string, string}>
     */
    public static function marginProvider(): array
    {
        return [
            'visitor side won' => ['3', '<td class="rivalries-margin rivalries-margin--win">+2</td>'],
            'home side lost' => ['7', '<td class="rivalries-margin rivalries-margin--loss">-2</td>'],
            'no viewer' => [null, '<td>2</td></tr>'],
            'viewer outside the pair' => ['9', '<td>2</td></tr>'],
        ];
    }

    #[DataProvider('marginProvider')]
    public function testGameMarginIsSignedFromViewerSide(?string $viewer, string $expected): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams', null, [], $viewer);

        self::assertStringContainsString('<th>+/-</th>', $html);
        self::assertStringContainsString($expected, $html);
    }

    public function testSummaryAndSeriesAreColoredFromWinningViewerSide(): void
    {
        $html = $this->view->renderPair(self::page(['closest' => []]), 'teams', null, [], '3');

        self::assertStringContainsString('All-time</span> <span class="rivalries-margin rivalries-margin--win">8-4</span> (12 games)', $html);
        self::assertStringContainsString('Playoffs</span> <span class="rivalries-margin rivalries-margin--win">4-2</span>', $html);
        self::assertStringContainsString('Threes has <span class="rivalries-margin rivalries-margin--win">won 3 straight</span>', $html);
        self::assertStringContainsString('<td class="rivalries-margin rivalries-margin--win">4-2</td></tr>', $html);
    }

    public function testSummaryAndSeriesFlipToLosingViewerSide(): void
    {
        $html = $this->view->renderPair(self::page(['closest' => []]), 'teams', null, [], '7');

        self::assertStringContainsString('All-time</span> <span class="rivalries-margin rivalries-margin--loss">4-8</span> (12 games)', $html);
        self::assertStringContainsString('Playoffs</span> <span class="rivalries-margin rivalries-margin--loss">2-4</span>', $html);
        self::assertStringContainsString('Threes has <span class="rivalries-margin rivalries-margin--loss">won 3 straight</span>', $html);
        self::assertStringContainsString('<td class="rivalries-margin rivalries-margin--loss">2-4</td></tr>', $html);
        self::assertStringNotContainsString('rivalries-margin--win', $html);
    }

    public function testEvenRecordAndOutsideViewerGetNoColor(): void
    {
        $even = $this->view->renderPair(self::page(['closest' => [], 'playoff_b_wins' => 4, 'streak' => null, 'series' => []]), 'teams', null, [], '3');
        self::assertStringContainsString('Playoffs</span> 4-4</li>', $even);

        $outside = $this->view->renderPair(self::page(['closest' => []]), 'teams', null, [], '9');
        self::assertStringContainsString('All-time</span> 8-4 (12 games)', $outside);
        self::assertStringContainsString('Threes has won 3 straight', $outside);
        self::assertStringContainsString('<td>4-2</td></tr>', $outside);
        self::assertStringNotContainsString('rivalries-margin', $outside);
    }

    public function testTiedGameMarginIsZeroWithNoColor(): void
    {
        $tie = self::page([])['closest'][0];
        $tie['home_points'] = 101;

        $html = $this->view->renderPair(self::page(['closest' => [$tie]]), 'teams', null, [], '3');

        self::assertStringContainsString('101-101</a></td>', $html);
        self::assertStringContainsString('</span></a></td><td>0</td></tr>', $html);
        self::assertStringNotContainsString('rivalries-margin--win">0', $html);
        self::assertStringNotContainsString('rivalries-margin--loss">0', $html);
    }

    public function testGameDatesAndScoresLinkToBoxScore(): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams');
        $game = 'href="modules.php?name=GameBoxscore&amp;date=2001-12-01&amp;game=1"';

        self::assertStringContainsString('<a ' . $game . '>2001-12-01</a>', $html);
        self::assertStringContainsString('<a ' . $game . '>101-99</a>', $html);
        self::assertStringContainsString('<a href="modules.php?name=GameBoxscore&amp;date=2001-12-01&amp;game=2">2001-12-01</a>', $html);
    }

    public function testTeamPairShowsColoredTeamCells(): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams', null, [3 => ['color1' => '112233', 'color2' => 'FFFFFF']]);

        self::assertStringContainsString('<th>Team</th>', $html);
        self::assertStringNotContainsString('<th>Side</th>', $html);
        self::assertStringContainsString('ibl-team-cell--colored', $html);
        self::assertStringContainsString('112233', $html);
        self::assertStringContainsString('<td class="rivalries-nowrap">Round 2</td>', $html);
    }

    public function testGameFromRetiredIdentityUsesEraColors(): void
    {
        $game = self::page([])['closest'][0];
        $game['visitor_era_colors'] = ['color1' => '00653A', 'color2' => 'FFC200'];
        $teamColors = [3 => ['color1' => '2D7BB9', 'color2' => 'FFFFFF'], 7 => ['color1' => 'AABBCC', 'color2' => '000000']];

        $html = $this->view->renderPair(self::page(['closest' => [$game], 'blowouts' => []]), 'teams', null, $teamColors);
        $start = (int) strpos($html, 'Closest games');
        $games = substr($html, $start, (int) strpos($html, 'Biggest blowouts') - $start);

        self::assertStringContainsString('00653A', $games);
        self::assertStringNotContainsString('2D7BB9', $games);
        self::assertStringContainsString('AABBCC', $games);
    }

    public function testTeamPairTableCellsUseShortLabels(): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams', null, [], null, ['3' => 'Tres']);

        // Series winner, top scorer, and best single game; the streak line keeps the full label.
        self::assertSame(3, substr_count($html, 'Tres'));
        self::assertStringContainsString('Threes has', $html);
    }

    public function testPairCardsShareOneGrid(): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams');
        $grid = (string) strstr($html, '<div class="ibl-grid rivalries-cards">');

        self::assertSame(4, substr_count($grid, '<section class="rivalries-section">'));
    }

    public function testTeamPairHeadingShowsBothTeamBanners(): void
    {
        $teamColors = [3 => ['color1' => '112233', 'color2' => 'FFFFFF'], 7 => ['color1' => 'AABBCC', 'color2' => '000000']];
        $html = $this->view->renderPair(self::page(['b_label' => self::HOSTILE]), 'teams', null, $teamColors);

        self::assertStringStartsWith(
            '<h1 class="rivalries-banner-title"><a class="team-banner-box" style="--team-color-primary: #112233;" href="modules.php?name=Team&amp;op=team&amp;teamid=3">'
            . '<img src="images/logo/3.jpg" alt="Threes" width="415" height="50"></a>'
            . '<span class="rivalries-banner-vs">vs</span><a class="team-banner-box" style="--team-color-primary: #AABBCC;" href="modules.php?name=Team&amp;op=team&amp;teamid=7">'
            . '<img src="images/logo/7.jpg" alt="&lt;script&gt;',
            $html,
        );
    }

    public function testGmPairLabelsPerformersByGm(): void
    {
        $html = $this->view->renderPair(self::page(['kind' => 'gms', 'a' => 'Mover Gm', 'b' => 'Rival Gm', 'a_label' => 'Mover Gm', 'b_label' => 'Rival Gm']), 'gms');

        self::assertStringContainsString('<h1 class="ibl-title">Mover Gm vs Rival Gm</h1>', $html);
        self::assertStringContainsString('<th>GM</th>', $html);
        self::assertStringNotContainsString('<th>Team</th>', $html);
    }

    public function testTitledTableKeepsTitleOutsideScrollBox(): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams');

        self::assertStringContainsString(
            '<section class="rivalries-section"><h2 class="rivalries-caption">Closest games</h2><div class="table-scroll-wrapper">',
            $html,
        );
        self::assertStringNotContainsString('<caption', $html);
    }

    public function testIndexHighlightsUserTeamRow(): void
    {
        $league = ['franchises' => [self::rivalry('3', '7'), self::rivalry('1', '9')], 'gms' => []];

        $html = $this->view->renderIndex($league, '3', null);

        self::assertSame(1, substr_count($html, 'user-team-row'));
        self::assertMatchesRegularExpression('/<tr class="user-team-row"><td>1<\/td><td><a href="[^"]*a=3&amp;b=7"/', $html);
    }

    public function testIndexHighlightsUserGmRow(): void
    {
        $league = ['franchises' => [], 'gms' => [self::rivalry('Mover Gm', 'Rival Gm'), self::rivalry('Alpha Gm', 'Zed Gm')]];

        $html = $this->view->renderIndex($league, null, 'Rival Gm');

        self::assertSame(1, substr_count($html, 'user-team-row'));
    }

    public function testRenderedClassesExistInDesignSystem(): void
    {
        $html = $this->view->renderPair(self::page(['kind' => 'gms']), 'gms')
            . $this->view->renderPair(self::page(['series' => []]), 'teams', ['a' => '002B5C', 'b' => 'CE1141'])
            . $this->view->renderIndex(['franchises' => [self::rivalry('3', '7')], 'gms' => []], '3', null)
            . $this->view->renderGm('Mover Gm', [], true, null)
            . $this->view->renderTeam('Metros', [self::rivalry('3', '7')], ['3' => '002B5C', '7' => 'CE1141'], 'Mover Gm', [], [], null, null)
            . $this->view->renderTeam('Metros', [], [], null, [], [], null, null, '002B5C');
        self::assertStringContainsString('rivalries-gradient', $html);
        self::assertStringContainsString('rivalries-team-colored', $html);

        $css = '';
        $iterator = new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator(dirname(__DIR__, 2) . '/design'));
        foreach ($iterator as $file) {
            if ($file instanceof \SplFileInfo && $file->getExtension() === 'css') {
                $css .= (string) file_get_contents($file->getPathname());
            }
        }

        preg_match_all('/class="([^"]+)"/', $html, $matches);
        $tokens = array_unique(array_merge(...array_map(
            static fn (string $c): array => explode(' ', trim($c)),
            $matches[1],
        )));
        self::assertNotSame([], $tokens);
        foreach ($tokens as $token) {
            self::assertStringContainsString('.' . $token, $css, "Class {$token} is not in ibl5/design");
        }
    }

    public function testExactMarkupForEmptyState(): void
    {
        $html = $this->view->renderEmpty('No <rows>');
        self::assertSame(<<<'HTML'
<div class="ibl-empty-state">No &lt;rows&gt;</div>
HTML, $html);
    }

    public function testExactMarkupForGmPageWithAndWithoutRivals(): void
    {
        $html = $this->view->renderGm("O'Neal", [], true, null);
        self::assertSame(<<<'HTML'
<h1 class="ibl-title">O&apos;Neal's rivals</h1><div class="ibl-empty-state">This general manager has no rival with 10 or more games yet.</div>
HTML, $html);

        $html = $this->view->renderGm("O'Neal", [self::rivalry('Amy', 'Zed')], true, 'Zed');
        self::assertSame(<<<'HTML'
<h1 class="ibl-title">O&apos;Neal's rivals</h1><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Rank</th><th>Rivalry</th><th>Record</th><th>Games</th></tr></thead><tbody><tr class="user-team-row"><td>1</td><td><a href="modules.php?name=Rivalries&amp;op=gms&amp;a=Amy&amp;b=Zed">Amy vs Zed</a></td><td>7-5</td><td>12</td></tr></tbody></table></div>
HTML, $html);
    }

    public function testExactMarkupForIndexPageWithHighlightAndGradient(): void
    {
        $html = $this->view->renderIndex(
            ['franchises' => [self::rivalry('3', '7'), self::rivalry('4', '9')], 'gms' => []],
            '9',
            null,
            ['3' => '002B5C', '7' => 'CE1141'],
        );
        self::assertSame(<<<'HTML'
<h1 class="ibl-title">Rivalries</h1><section class="rivalries-section"><h2 class="ibl-card__header">Top franchise rivalries</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Rank</th><th>Rivalry</th><th>Record</th><th>Games</th></tr></thead><tbody><tr><td>1</td><td class="rivalries-gradient" style="--rivalry-color-a: #002B5C; --rivalry-color-b: #CE1141; --rivalry-text: #ffffff; --rivalry-text-shadow: #000000;"><a href="modules.php?name=Rivalries&amp;op=teams&amp;a=3&amp;b=7">3 vs 7</a></td><td>7-5</td><td>12</td></tr><tr class="user-team-row"><td>2</td><td><a href="modules.php?name=Rivalries&amp;op=teams&amp;a=4&amp;b=9">4 vs 9</a></td><td>7-5</td><td>12</td></tr></tbody></table></div></section><section class="rivalries-section"><h2 class="ibl-card__header">Top GM rivalries</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Rank</th><th>Rivalry</th><th>Record</th><th>Games</th></tr></thead><tbody><tr><td colspan="4"><div class="ibl-empty-state">No pair has met 10 times yet.</div></td></tr></tbody></table></div></section>
HTML, $html);
    }

    public function testExactMarkupForTeamPageWithColorAndGmTable(): void
    {
        $html = $this->view->renderTeam('Metros', [self::rivalry('03', '7')], [], 'Amy Gm', [self::rivalry('Amy Gm', 'Zed')], [], '7', 'Zed', '112233');
        self::assertSame(<<<'HTML'
<h1 class="ibl-title">Rivalries</h1><div class="rivalries-team-colored" style="--team-tab-bg-color: #112233;"><section class="rivalries-section"><h2 class="rivalries-caption">Metros&apos;s Rivals</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Rank</th><th>Rivalry</th><th>Record</th><th>Games</th></tr></thead><tbody><tr class="user-team-row"><td>1</td><td><a href="modules.php?name=Rivalries&amp;op=teams&amp;a=3&amp;b=7">03 vs 7</a></td><td>7-5</td><td>12</td></tr></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Amy Gm&apos;s Rivals</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Rank</th><th>Rivalry</th><th>Record</th><th>Games</th></tr></thead><tbody><tr class="user-team-row"><td>1</td><td><a href="modules.php?name=Rivalries&amp;op=gms&amp;a=Amy+Gm&amp;b=Zed">Amy Gm vs Zed</a></td><td>7-5</td><td>12</td></tr></tbody></table></div></section></div>
HTML, $html);

        $html = $this->view->renderTeam('Metros', [], [], null, [], [], null, null);
        self::assertSame(<<<'HTML'
<h1 class="ibl-title">Rivalries</h1><section class="rivalries-section"><h2 class="rivalries-caption">Metros&apos;s Rivals</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Rank</th><th>Rivalry</th><th>Record</th><th>Games</th></tr></thead><tbody><tr><td colspan="4"><div class="ibl-empty-state">This franchise has no rival with 10 or more games yet.</div></td></tr></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">GM Rivals</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Rank</th><th>Rivalry</th><th>Record</th><th>Games</th></tr></thead><tbody><tr><td colspan="4"><div class="ibl-empty-state">This franchise has no general manager right now.</div></td></tr></tbody></table></div></section>
HTML, $html);
    }

    public function testExactMarkupForTeamPairPageFromViewerSide(): void
    {
        $game = [
            'game_date' => '2001-12-01', 'game_of_that_day' => 1, 'season_year' => 2002, 'game_type' => 1,
            'visitor_teamid' => 3, 'home_teamid' => 7, 'visitor_label' => 'Threes', 'home_label' => 'Sevens', 'visitor_era_colors' => null, 'home_era_colors' => null,
            'visitor_points' => 100, 'home_points' => 99, 'visitor_side' => '3', 'home_side' => '7',
        ];
        $eraColors = ['color1' => '006400', 'color2' => 'FFD700'];
        $page = self::page([
            'qualifies' => false,
            'streak' => ['side' => '7', 'length' => 2],
            'series' => [
                ['year' => 2002, 'round' => 2, 'winner_tid' => 3, 'loser_tid' => 7, 'winner_games' => 4, 'loser_games' => 2, 'winner_side' => '3'],
                ['year' => 2003, 'round' => 1, 'winner_tid' => 7, 'loser_tid' => 3, 'winner_games' => 4, 'loser_games' => 1, 'winner_side' => '7'],
            ],
            'closest' => [
                $game,
                array_merge($game, ['game_date' => '2002-01-05', 'visitor_points' => 90, 'home_points' => 90]),
            ],
            'blowouts' => [array_merge($game, [
                'game_date' => '2002-02-09', 'visitor_teamid' => 7, 'home_teamid' => 3, 'visitor_label' => 'Sonics', 'home_label' => 'Threes',
                'visitor_era_colors' => $eraColors, 'visitor_points' => 120, 'home_points' => 80, 'visitor_side' => '7', 'home_side' => '3',
            ])],
            'totals' => [
                ['pid' => 9001, 'name' => 'Star Player', 'side' => '3', 'games' => 10, 'total_points' => 250],
                ['pid' => 9002, 'name' => 'Other Player', 'side' => '7', 'games' => 9, 'total_points' => 180],
            ],
            'highs' => [
                ['pid' => 9001, 'name' => 'Star Player', 'side' => '3', 'points' => 41, 'game_date' => '2001-12-01', 'game_of_that_day' => 2],
                ['pid' => 9002, 'name' => 'Other Player', 'side' => '7', 'points' => 33, 'game_date' => '2002-01-05', 'game_of_that_day' => 1],
            ],
        ]);

        $html = $this->view->renderPair(
            $page,
            'teams',
            ['a' => '002B5C', 'b' => 'CE1141'],
            [3 => ['color1' => '111111', 'color2' => 'eeeeee'], 7 => ['color1' => '222222', 'color2' => 'dddddd']],
            '3',
            ['3' => 'Thr', '7' => 'Sev'],
        );
        $html = strtr($html, [
            PlayerImageHelper::renderPlayerCell(9001, 'Star Player') => '{player-9001}',
            PlayerImageHelper::renderPlayerCell(9002, 'Other Player') => '{player-9002}',
            TeamCellHelper::renderTeamCell(3, 'Thr', '111111', 'eeeeee') => '{team-3-short}',
            TeamCellHelper::renderTeamCell(7, 'Sev', '222222', 'dddddd') => '{team-7-short}',
            TeamCellHelper::renderTeamCell(3, 'Threes', '111111', 'eeeeee') => '{team-3}',
            TeamCellHelper::renderTeamCell(7, 'Sevens', '222222', 'dddddd') => '{team-7}',
            TeamCellHelper::renderTeamCell(7, 'Sonics', '006400', 'FFD700') => '{team-7-era}',
        ]);
        self::assertSame(<<<'HTML'
<h1 class="rivalries-banner-title"><a class="team-banner-box" style="--team-color-primary: #111111;" href="modules.php?name=Team&amp;op=team&amp;teamid=3"><img src="images/logo/3.jpg" alt="Threes" width="415" height="50"></a><span class="rivalries-banner-vs">vs</span><a class="team-banner-box" style="--team-color-primary: #222222;" href="modules.php?name=Team&amp;op=team&amp;teamid=7"><img src="images/logo/7.jpg" alt="Sevens" width="415" height="50"></a></h1><div class="rivalries-pair" style="--rivalry-color-a: #002B5C; --rivalry-color-b: #CE1141; --rivalry-text: #ffffff; --rivalry-text-shadow: #000000;"><section class="rivalries-section"><h2 class="rivalries-caption">Head to head</h2><div class="ibl-card rivalries-summary"><ul class="team-awards-list"><li><span class="award-year">All-time</span> <span class="rivalries-margin rivalries-margin--win">8-4</span> (12 games)</li><li><span class="award-year">Playoffs</span> <span class="rivalries-margin rivalries-margin--win">4-2</span></li><li><span class="award-year">Streak</span> Sevens has <span class="rivalries-margin rivalries-margin--loss">won 2 straight</span></li></ul><p>Fewer than 10 meetings, so this pair is not ranked as a rivalry.</p></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Playoff series</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Year</th><th>Round</th><th>Winner</th><th>Result</th></tr></thead><tbody><tr><td>2002</td><td class="rivalries-nowrap">Round 2</td>{team-3-short}<td class="rivalries-margin rivalries-margin--win">4-2</td></tr><tr><td>2003</td><td class="rivalries-nowrap">Round 1</td>{team-7-short}<td class="rivalries-margin rivalries-margin--loss">1-4</td></tr></tbody></table></div></section><div class="ibl-grid rivalries-cards"><section class="rivalries-section"><h2 class="rivalries-caption">Closest games</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Date</th><th>Away</th><th>Score</th><th>Home</th><th>+/-</th></tr></thead><tbody><tr><td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2001-12-01&amp;game=1">2001-12-01</a></td>{team-3}<td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2001-12-01&amp;game=1">100-99</a></td>{team-7}<td class="rivalries-margin rivalries-margin--win">+1</td></tr><tr><td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2002-01-05&amp;game=1">2002-01-05</a></td>{team-3}<td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2002-01-05&amp;game=1">90-90</a></td>{team-7}<td>0</td></tr></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Biggest blowouts</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Date</th><th>Away</th><th>Score</th><th>Home</th><th>+/-</th></tr></thead><tbody><tr><td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2002-02-09&amp;game=1">2002-02-09</a></td>{team-7-era}<td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2002-02-09&amp;game=1">120-80</a></td>{team-3}<td class="rivalries-margin rivalries-margin--loss">-40</td></tr></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Top scorers in the matchup</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Player</th><th>Team</th><th>Games</th><th>Points</th></tr></thead><tbody><tr>{player-9001}{team-3-short}<td>10</td><td><span class="leaders-tabbed__leader-value rivalries-top-value">250</span></td></tr><tr>{player-9002}{team-7-short}<td>9</td><td>180</td></tr></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Best single games</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Player</th><th>Team</th><th>Points</th><th>Date</th></tr></thead><tbody><tr>{player-9001}{team-3-short}<td><span class="leaders-tabbed__leader-value rivalries-top-value">41</span></td><td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2001-12-01&amp;game=2">2001-12-01</a></td></tr><tr>{player-9002}{team-7-short}<td>33</td><td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2002-01-05&amp;game=1">2002-01-05</a></td></tr></tbody></table></div></section></div></div>
HTML, $html);
    }

    public function testExactMarkupForGmPairPage(): void
    {
        $page = self::page([
            'kind' => 'gms',
            'a' => 'Amy Gm',
            'b' => 'Zed Gm',
            'a_label' => 'Amy <G>',
            'b_label' => 'Zed G',
            'streak' => ['side' => 'Amy Gm', 'length' => 4],
            'series' => [],
            'closest' => [],
            'blowouts' => [],
            'totals' => [['pid' => 9001, 'name' => 'Star Player', 'side' => 'Zed Gm', 'games' => 10, 'total_points' => 250]],
            'highs' => [['pid' => 9001, 'name' => 'Star Player', 'side' => 'Amy Gm', 'points' => 41, 'game_date' => '2001-12-01', 'game_of_that_day' => 2]],
        ]);

        $html = $this->view->renderPair($page, 'gms', null, [], 'Amy Gm');
        $html = strtr($html, [PlayerImageHelper::renderPlayerCell(9001, 'Star Player') => '{player-9001}']);
        self::assertSame(<<<'HTML'
<h1 class="ibl-title">Amy &lt;G&gt; vs Zed G</h1><section class="rivalries-section"><h2 class="rivalries-caption">Head to head</h2><div class="ibl-card rivalries-summary"><p><a href="modules.php?name=Rivalries&amp;op=gm&amp;gm=Amy+Gm">Amy &lt;G&gt;</a> vs <a href="modules.php?name=Rivalries&amp;op=gm&amp;gm=Zed+Gm">Zed G</a></p><ul class="team-awards-list"><li><span class="award-year">All-time</span> <span class="rivalries-margin rivalries-margin--win">8-4</span> (12 games)</li><li><span class="award-year">Playoffs</span> <span class="rivalries-margin rivalries-margin--win">4-2</span></li><li><span class="award-year">Streak</span> Amy &lt;G&gt; has <span class="rivalries-margin rivalries-margin--win">won 4 straight</span></li></ul></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Playoff series</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Year</th><th>Round</th><th>Winner</th><th>Result</th></tr></thead><tbody><tr><td colspan="4"><div class="ibl-empty-state">No playoff series between them.</div></td></tr></tbody></table></div></section><div class="ibl-grid rivalries-cards"><section class="rivalries-section"><h2 class="rivalries-caption">Closest games</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Date</th><th>Away</th><th>Score</th><th>Home</th><th>+/-</th></tr></thead><tbody></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Biggest blowouts</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Date</th><th>Away</th><th>Score</th><th>Home</th><th>+/-</th></tr></thead><tbody></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Top scorers in the matchup</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Player</th><th>GM</th><th>Games</th><th>Points</th></tr></thead><tbody><tr>{player-9001}<td class="rivalries-nowrap">Zed G</td><td>10</td><td><span class="leaders-tabbed__leader-value rivalries-top-value">250</span></td></tr></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Best single games</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Player</th><th>GM</th><th>Points</th><th>Date</th></tr></thead><tbody><tr>{player-9001}<td class="rivalries-nowrap">Amy &lt;G&gt;</td><td><span class="leaders-tabbed__leader-value rivalries-top-value">41</span></td><td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2001-12-01&amp;game=2">2001-12-01</a></td></tr></tbody></table></div></section></div>
HTML, $html);
    }

    public function testExactMarkupForPairPageWithoutViewerOrColors(): void
    {
        $html = $this->view->renderPair(self::page([]), 'teams');
        $html = strtr($html, [
            PlayerImageHelper::renderPlayerCell(9001, 'Star Player') => '{player-9001}',
            TeamCellHelper::renderTeamCell(3, 'Threes', '333333', 'FFFFFF') => '{team-3}',
            TeamCellHelper::renderTeamCell(7, 'Sevens', '333333', 'FFFFFF') => '{team-7}',
        ]);
        self::assertSame(<<<'HTML'
<h1 class="rivalries-banner-title"><a class="team-banner-box" style="--team-color-primary: #D4AF37;" href="modules.php?name=Team&amp;op=team&amp;teamid=3"><img src="images/logo/3.jpg" alt="Threes" width="415" height="50"></a><span class="rivalries-banner-vs">vs</span><a class="team-banner-box" style="--team-color-primary: #D4AF37;" href="modules.php?name=Team&amp;op=team&amp;teamid=7"><img src="images/logo/7.jpg" alt="Sevens" width="415" height="50"></a></h1><section class="rivalries-section"><h2 class="rivalries-caption">Head to head</h2><div class="ibl-card rivalries-summary"><ul class="team-awards-list"><li><span class="award-year">All-time</span> 8-4 (12 games)</li><li><span class="award-year">Playoffs</span> 4-2</li><li><span class="award-year">Streak</span> Threes has won 3 straight</li></ul></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Playoff series</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Year</th><th>Round</th><th>Winner</th><th>Result</th></tr></thead><tbody><tr><td>2002</td><td class="rivalries-nowrap">Round 2</td><td class="ibl-team-cell--colored" style="--team-cell-bg: #D4AF37; --team-cell-color: #000000; --team-cell-shadow: #1e3a5f;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="ibl-team-cell__name"><img src="images/logo/new3.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Threes</span></a></td><td>4-2</td></tr></tbody></table></div></section><div class="ibl-grid rivalries-cards"><section class="rivalries-section"><h2 class="rivalries-caption">Closest games</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Date</th><th>Away</th><th>Score</th><th>Home</th><th>+/-</th></tr></thead><tbody><tr><td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2001-12-01&amp;game=1">2001-12-01</a></td><td class="ibl-team-cell--colored" style="--team-cell-bg: #D4AF37; --team-cell-color: #000000; --team-cell-shadow: #1e3a5f;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="ibl-team-cell__name"><img src="images/logo/new3.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Threes</span></a></td><td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2001-12-01&amp;game=1">101-99</a></td><td class="ibl-team-cell--colored" style="--team-cell-bg: #D4AF37; --team-cell-color: #000000; --team-cell-shadow: #1e3a5f;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=7" class="ibl-team-cell__name"><img src="images/logo/new7.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Sevens</span></a></td><td>2</td></tr></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Biggest blowouts</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Date</th><th>Away</th><th>Score</th><th>Home</th><th>+/-</th></tr></thead><tbody></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Top scorers in the matchup</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Player</th><th>Team</th><th>Games</th><th>Points</th></tr></thead><tbody><tr>{player-9001}<td class="ibl-team-cell--colored" style="--team-cell-bg: #D4AF37; --team-cell-color: #000000; --team-cell-shadow: #1e3a5f;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="ibl-team-cell__name"><img src="images/logo/new3.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Threes</span></a></td><td>10</td><td><span class="leaders-tabbed__leader-value rivalries-top-value">250</span></td></tr></tbody></table></div></section><section class="rivalries-section"><h2 class="rivalries-caption">Best single games</h2><div class="table-scroll-wrapper"><table class="ibl-data-table rivalries-table"><thead><tr><th>Player</th><th>Team</th><th>Points</th><th>Date</th></tr></thead><tbody><tr>{player-9001}<td class="ibl-team-cell--colored" style="--team-cell-bg: #D4AF37; --team-cell-color: #000000; --team-cell-shadow: #1e3a5f;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="ibl-team-cell__name"><img src="images/logo/new3.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Threes</span></a></td><td><span class="leaders-tabbed__leader-value rivalries-top-value">41</span></td><td class="rivalries-nowrap"><a href="modules.php?name=GameBoxscore&amp;date=2001-12-01&amp;game=2">2001-12-01</a></td></tr></tbody></table></div></section></div>
HTML, $html);

        $noStreak = $this->view->renderPair(self::page(['streak' => null]), 'teams');

        self::assertStringNotContainsString('>Streak<', $noStreak);
    }

    public function testExactPairLinkNormalizesBothTeamIds(): void
    {
        $html = $this->view->renderTeam('Metros', [self::rivalry('03', '07')], [], null, [], [], null, null);

        self::assertStringContainsString('&amp;op=teams&amp;a=3&amp;b=7"', $html);
    }

    public function testExactTextColorsAcrossGradientPairs(): void
    {
        $pairs = [
            ['ff0000', '00ff00', '000000'],
            ['006699', 'ff00cc', 'ffffff'],
            ['0033ff', 'ff6633', '000000'],
            ['003300', '00cc00', 'ffffff'],
            ['0000ff', '00cc00', '000000'],
            ['0000ff', 'ff66ff', '000000'],
            ['006699', 'ff00ff', '000000'],
            // Black to white ties both text colors at 1:1, and the tie goes to white.
            ['000000', 'ffffff', 'ffffff'],
        ];

        foreach ($pairs as [$a, $b, $text]) {
            $html = $this->view->renderGm('A', [self::rivalry('A', 'B')], true, null, ['A' => $a, 'B' => $b]);

            self::assertStringContainsString("--rivalry-color-a: #{$a}; --rivalry-color-b: #{$b}; --rivalry-text: #{$text};", $html);
        }
    }

    /**
     * @return ScoredRivalry
     */
    private static function rivalry(string $a, string $b): array
    {
        return ['a' => $a, 'b' => $b, 'a_label' => $a, 'b_label' => $b, 'games' => 12, 'a_wins' => 7, 'b_wins' => 5, 'score' => 40];
    }

    /**
     * @param array<string, mixed> $overrides
     * @return PairPage
     */
    private static function page(array $overrides): array
    {
        $page = [
            'kind' => 'teams',
            'a' => '3',
            'b' => '7',
            'a_label' => 'Threes',
            'b_label' => 'Sevens',
            'games' => 12,
            'a_wins' => 8,
            'b_wins' => 4,
            'playoff_a_wins' => 4,
            'playoff_b_wins' => 2,
            'score' => 55,
            'qualifies' => true,
            'streak' => ['side' => '3', 'length' => 3],
            'series' => [['year' => 2002, 'round' => 2, 'winner_tid' => 3, 'loser_tid' => 7, 'winner_games' => 4, 'loser_games' => 2, 'winner_side' => '3']],
            'closest' => [[
                'game_date' => '2001-12-01', 'game_of_that_day' => 1, 'season_year' => 2002, 'game_type' => 1,
                'visitor_teamid' => 3, 'home_teamid' => 7, 'visitor_label' => 'Threes', 'home_label' => 'Sevens', 'visitor_era_colors' => null, 'home_era_colors' => null,
                'visitor_points' => 101, 'home_points' => 99, 'visitor_side' => '3', 'home_side' => '7',
            ]],
            'blowouts' => [],
            'totals' => [['pid' => 9001, 'name' => 'Star Player', 'side' => '3', 'games' => 10, 'total_points' => 250]],
            'highs' => [['pid' => 9001, 'name' => 'Star Player', 'side' => '3', 'points' => 41, 'game_date' => '2001-12-01', 'game_of_that_day' => 2]],
        ];

        /** @var PairPage $merged */
        $merged = array_merge($page, $overrides);

        return $merged;
    }
}
