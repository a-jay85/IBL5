<?php

declare(strict_types=1);

namespace Tests\LeagueSchedule;

use LeagueSchedule\LeagueScheduleView;
use PHPUnit\Framework\TestCase;

/**
 * @phpstan-import-type LeagueGame from \LeagueSchedule\Contracts\LeagueScheduleServiceInterface
 * @phpstan-import-type MonthData from \LeagueSchedule\Contracts\LeagueScheduleServiceInterface
 * @phpstan-import-type SchedulePageData from \LeagueSchedule\Contracts\LeagueScheduleServiceInterface
 */
class LeagueScheduleViewTest extends TestCase
{
    private LeagueScheduleView $view;

    protected function setUp(): void
    {
        $this->view = new LeagueScheduleView();
    }

    public function testRenderReturnsHtmlWithScheduleContainer(): void
    {
        $pageData = $this->createPageData();

        $html = $this->view->render($pageData);

        $this->assertStringContainsString('<div class="schedule-container">', $html);
        $this->assertStringContainsString('</div>', $html);
    }

    public function testRenderShowsSimLengthDays(): void
    {
        $pageData = $this->createPageData(simLengthDays: 7);

        $html = $this->view->render($pageData);

        $this->assertStringContainsString('Next sim length: 7 days', $html);
    }

    public function testRenderShowsJumpButtonWhenUnplayedGamesExist(): void
    {
        $pageData = $this->createPageData(firstUnplayedId: 'game-101');

        $html = $this->view->render($pageData);

        $this->assertStringContainsString('Next Games', $html);
        $this->assertStringContainsString('schedule-jump-btn', $html);
        $this->assertStringContainsString('#game-101', $html);
    }

    public function testRenderHidesJumpButtonWhenNoUnplayedGames(): void
    {
        $pageData = $this->createPageData(firstUnplayedId: null);

        $html = $this->view->render($pageData);

        $this->assertStringNotContainsString('schedule-jump-btn', $html);
    }

    public function testRenderShowsMonthNavigation(): void
    {
        $pageData = $this->createPageData(gamesByMonth: [
            '2025-11' => [
                'label' => 'November',
                'dates' => [],
            ],
            '2025-12' => [
                'label' => 'December',
                'dates' => [],
            ],
        ]);

        $html = $this->view->render($pageData);

        $this->assertStringContainsString('November', $html);
        $this->assertStringContainsString('December', $html);
        $this->assertStringContainsString('schedule-months', $html);
    }

    public function testRenderShowsGameData(): void
    {
        $pageData = $this->createPageData(gamesByMonth: [
            '2025-11' => [
                'label' => 'November',
                'dates' => [
                    '2025-11-01' => [
                        [
                            'date' => '2025-11-01',
                            'visitor' => 1,
                            'visitorScore' => 100,
                            'visitorTeam' => 'Team A',
                            'visitorRecord' => '25-10',
                            'home' => 2,
                            'homeScore' => 95,
                            'homeTeam' => 'Team B',
                            'home_record' => '20-15',
                            'boxid' => 101,
                            'gameOfThatDay' => 1,
                            'boxScoreUrl' => 'boxscore.php?id=101',
                            'visitorBoxScoreUrl' => 'boxscore.php?id=101&team=1',
                            'homeBoxScoreUrl' => 'boxscore.php?id=101&team=2',
                            'isUnplayed' => false,
                            'isUpcoming' => false,
                            'visitorWon' => true,
                            'homeWon' => false,
                            'visitorTier' => '',
                            'homeTier' => '',
                        ],
                    ],
                ],
            ],
        ]);

        $html = $this->view->render($pageData);

        $this->assertStringContainsString('<a href="boxscore.php?id=101&amp;team=1" class="schedule-game__score-link schedule-game__team--win">100</a>', $html);
        $this->assertStringContainsString('<a href="boxscore.php?id=101" class="schedule-game__vs">@</a>', $html);
        $this->assertStringContainsString('<a href="boxscore.php?id=101&amp;team=2" class="schedule-game__score-link">95</a>', $html);
        $this->assertStringContainsString('Team A', $html);
        $this->assertStringContainsString('Team B', $html);
        $this->assertStringContainsString('25-10', $html);
        $this->assertStringContainsString('20-15', $html);
        $this->assertStringContainsString('100', $html);
        $this->assertStringContainsString('95', $html);
    }

    public function testRenderMarksUpcomingGames(): void
    {
        $pageData = $this->createPageData(gamesByMonth: [
            '2025-11' => [
                'label' => 'November',
                'dates' => [
                    '2025-11-10' => [
                        [
                            'date' => '2025-11-10',
                            'visitor' => 1,
                            'visitorScore' => 0,
                            'visitorTeam' => 'Team A',
                            'visitorRecord' => '',
                            'home' => 2,
                            'homeScore' => 0,
                            'homeTeam' => 'Team B',
                            'home_record' => '',
                            'boxid' => 101,
                            'gameOfThatDay' => 0,
                            'boxScoreUrl' => '',
                            'visitorBoxScoreUrl' => '',
                            'homeBoxScoreUrl' => '',
                            'isUnplayed' => true,
                            'isUpcoming' => true,
                            'visitorWon' => false,
                            'homeWon' => false,
                            'visitorTier' => '',
                            'homeTier' => '',
                        ],
                    ],
                ],
            ],
        ]);

        $html = $this->view->render($pageData);

        $this->assertStringContainsString('schedule-game--upcoming', $html);
    }

    public function testRenderIncludesSharedScrollScriptTag(): void
    {
        $html = $this->view->render($this->createPageData());

        $this->assertSame(1, substr_count($html, '<script src="jslib/schedule-scroll.js" defer></script>'));
        $this->assertStringNotContainsString('<script>', $html);
    }

    public function testRenderOmitsInlineScrollHandlers(): void
    {
        $html = $this->view->render($this->createPageData(
            gamesByMonth: ['2026-02' => ['label' => 'February', 'dates' => []]],
            firstUnplayedId: 'game-77',
        ));

        foreach (['onclick=', 'scrollToMonth', 'scrollToNextGames', 'headerOffset'] as $legacy) {
            $this->assertStringNotContainsString($legacy, $html);
        }
    }

    public function testMonthLinkCarriesScrollTargetAttribute(): void
    {
        $html = $this->view->render($this->createPageData(
            gamesByMonth: ['2026-02' => ['label' => 'February', 'dates' => []]],
        ));

        $this->assertStringContainsString(
            '<a href="#month-2026-02" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-02">',
            $html,
        );
        $this->assertStringNotContainsString('data-scroll-next', $html);
    }

    public function testNextGamesLinkCarriesTargetAndNextFlag(): void
    {
        $html = $this->view->render($this->createPageData(firstUnplayedId: 'game-77'));

        $this->assertStringContainsString(
            '<a href="#game-77" class="schedule-jump-btn" data-scroll-target="game-77" data-scroll-next>',
            $html,
        );
    }

    public function testNextGamesLinkAbsentWithoutUpcomingGame(): void
    {
        $html = $this->view->render($this->createPageData(firstUnplayedId: null));

        $this->assertStringNotContainsString('schedule-jump-btn', $html);
        $this->assertStringNotContainsString('data-scroll-next', $html);
        // The script tag is unconditional, so a page with no upcoming game still loads it.
        $this->assertStringContainsString('<script src="jslib/schedule-scroll.js" defer></script>', $html);
    }

    public function testRenderEscapesHostileScrollIds(): void
    {
        $html = $this->view->render($this->createPageData(
            gamesByMonth: ['2026-02"><b>' => ['label' => 'February', 'dates' => []]],
            firstUnplayedId: 'game-1"><b>',
        ));

        $this->assertStringNotContainsString('"><b>', $html);
        $this->assertStringContainsString('href="#game-1&quot;&gt;&lt;b&gt;"', $html);
        $this->assertStringContainsString('data-scroll-target="game-1&quot;&gt;&lt;b&gt;"', $html);
        $this->assertStringContainsString('href="#month-2026-02&quot;&gt;&lt;b&gt;"', $html);
        $this->assertStringContainsString('data-scroll-target="month-2026-02&quot;&gt;&lt;b&gt;"', $html);
        $this->assertStringContainsString('id="month-2026-02&quot;&gt;&lt;b&gt;"', $html);
    }

    public function testRenderShowsPlayoffHeader(): void
    {
        $pageData = $this->createPageData(
            gamesByMonth: [
                '2026-06' => [
                    'label' => 'Playoffs',
                    'dates' => [],
                ],
            ],
            isPlayoffPhase: true,
            playoffMonthKey: '2026-06',
        );

        $html = $this->view->render($pageData);

        $this->assertStringContainsString('schedule-month__header--playoffs', $html);
        $this->assertStringContainsString('Playoffs', $html);
    }

    public function testMonthHeaderCarriesIblCardHeaderClass(): void
    {
        $regular = $this->view->render($this->createPageData(gamesByMonth: [
            '2025-11' => ['label' => 'November', 'dates' => []],
        ]));
        $this->assertStringContainsString('class="schedule-month__header"', $regular);

        $playoffs = $this->view->render($this->createPageData(
            gamesByMonth: [
                '2026-06' => ['label' => 'Playoffs', 'dates' => []],
            ],
            isPlayoffPhase: true,
            playoffMonthKey: '2026-06',
        ));
        $this->assertStringContainsString(
            'class="schedule-month__header schedule-month__header--playoffs"',
            $playoffs
        );
    }

    public function testRenderShowsDashForUnplayedScores(): void
    {
        $pageData = $this->createPageData(gamesByMonth: [
            '2025-11' => [
                'label' => 'November',
                'dates' => [
                    '2025-11-10' => [
                        [
                            'date' => '2025-11-10',
                            'visitor' => 1,
                            'visitorScore' => 0,
                            'visitorTeam' => 'Team A',
                            'visitorRecord' => '',
                            'home' => 2,
                            'homeScore' => 0,
                            'homeTeam' => 'Team B',
                            'home_record' => '',
                            'boxid' => 101,
                            'gameOfThatDay' => 0,
                            'boxScoreUrl' => 'boxscore.php?id=101',
                            'visitorBoxScoreUrl' => 'boxscore.php?id=101&team=1',
                            'homeBoxScoreUrl' => 'boxscore.php?id=101&team=2',
                            'isUnplayed' => true,
                            'isUpcoming' => false,
                            'visitorWon' => false,
                            'homeWon' => false,
                            'visitorTier' => '',
                            'homeTier' => '',
                        ],
                    ],
                ],
            ],
        ]);

        $html = $this->view->render($pageData);

        // The en-dash character for unplayed games
        $this->assertStringContainsString('–', $html);
    }

    public function testExactMarkupForFullSchedulePage(): void
    {
        $html = $this->view->render($this->createPageData(
            gamesByMonth: $this->createThreeMonths(
                april: [
                    $this->createGame(
                        boxid: 902,
                        isUnplayed: true,
                        isUpcoming: true,
                        visitorTier: 'elite',
                        homeTier: 'weak',
                    ),
                    $this->createGame(
                        boxid: 901,
                        boxScoreUrl: 'boxscore.php?id=901',
                        visitorScore: 112,
                        homeScore: 104,
                    ),
                ],
                may: [$this->createGame(boxid: 903, visitorScore: 88, homeScore: 97)],
                june: [$this->createGame(boxid: 904, isUnplayed: true)],
            ),
            firstUnplayedId: 'game-902',
        ));

        $this->assertSame(<<<'HTML'
<div class="schedule-container"><div class="schedule-header"><h1 class="ibl-title">Schedule</h1><div class="schedule-header__center"><a href="#game-902" class="schedule-jump-btn" data-scroll-target="game-902" data-scroll-next><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M12 5v14M5 12l7 7 7-7"/></svg>Next Games</a><p class="schedule-highlight-note">Next sim length: 7 days</p></div></div><div class="sos-legend"><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--elite"></span> Elite</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--strong"></span> Strong</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--average"></span> Average</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--weak"></span> Weak</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--bottom"></span> Bottom</span></div><nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"><a href="#month-2026-04" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-04"><span class="schedule-months__full">April 2026</span><span class="schedule-months__abbr">Apr</span></a><a href="#month-2026-05" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-05"><span class="schedule-months__full">May 2026</span><span class="schedule-months__abbr">May</span></a><a href="#month-2026-06" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-06"><span class="schedule-months__full">June 2026</span><span class="schedule-months__abbr">Jun</span></a></nav><div class="schedule-month" id="month-2026-04"><div class="schedule-month__header">April 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">7</span></div><div class="schedule-day__games"><div class="schedule-game schedule-game--upcoming" id="game-902" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"><span class="sos-tier-dot--sm sos-tier--elite" title="elite"></span></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><span class="schedule-game__score-link">–</span><span class="schedule-game__vs">@</span><span class="schedule-game__score-link">–</span><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"><span class="sos-tier-dot--sm sos-tier--weak" title="weak"></span></span></div><div class="schedule-game" id="game-901" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team schedule-game__team--win"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><a href="boxscore.php?id=901&amp;team=3" class="schedule-game__score-link schedule-game__team--win">112</a><a href="boxscore.php?id=901" class="schedule-game__vs">@</a><a href="boxscore.php?id=901&amp;team=8" class="schedule-game__score-link">104</a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"></span></div></div></div></div><div class="schedule-month" id="month-2026-05"><div class="schedule-month__header">May 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">12</span></div><div class="schedule-day__games"><div class="schedule-game" id="game-903" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><span class="schedule-game__score-link">88</span><span class="schedule-game__vs">@</span><span class="schedule-game__score-link schedule-game__team--win">97</span><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team schedule-game__team--win"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"></span></div></div></div></div><div class="schedule-month" id="month-2026-06"><div class="schedule-month__header">June 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">23</span></div><div class="schedule-day__games"><div class="schedule-game" id="game-904" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><span class="schedule-game__score-link">–</span><span class="schedule-game__vs">@</span><span class="schedule-game__score-link">–</span><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"></span></div></div></div></div></div><script src="jslib/schedule-scroll.js" defer></script>
HTML, $html);
    }

    public function testExactMarkupForEmptySchedule(): void
    {
        $html = $this->view->render($this->createPageData());

        $this->assertSame(<<<'HTML'
<div class="schedule-container"><div class="schedule-header"><h1 class="ibl-title">Schedule</h1><div class="schedule-header__center"><p class="schedule-highlight-note">Next sim length: 7 days</p></div></div><div class="sos-legend"><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--elite"></span> Elite</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--strong"></span> Strong</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--average"></span> Average</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--weak"></span> Weak</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--bottom"></span> Bottom</span></div><nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"></nav></div><script src="jslib/schedule-scroll.js" defer></script>
HTML, $html);
    }

    public function testPlayoffPhaseNavSkipsOnlyThePlayoffMonth(): void
    {
        $html = $this->view->render($this->createPageData(
            gamesByMonth: $this->createThreeMonths(
                april: [$this->createGame(boxid: 901)],
                may: [$this->createGame(boxid: 902)],
                june: [$this->createGame(boxid: 903)],
            ),
            isPlayoffPhase: true,
            playoffMonthKey: '2026-05',
        ));

        $start = strpos($html, '<nav ');
        $end = strpos($html, '</nav>');
        $this->assertNotFalse($start);
        $this->assertNotFalse($end);
        $nav = substr($html, $start, $end + strlen('</nav>') - $start);

        $this->assertSame(<<<'HTML'
<nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"><a href="#month-2026-04" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-04"><span class="schedule-months__full">April 2026</span><span class="schedule-months__abbr">Apr</span></a><a href="#month-2026-06" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-06"><span class="schedule-months__full">June 2026</span><span class="schedule-months__abbr">Jun</span></a></nav>
HTML, $nav);
        $this->assertSame(1, substr_count($html, 'schedule-month__header--playoffs'));
        $this->assertStringContainsString(
            '<div class="schedule-month__header schedule-month__header--playoffs">May 2026</div>',
            $html,
        );
    }

    public function testNonPlayoffPhaseKeepsEveryMonthAndPlainHeaders(): void
    {
        $html = $this->view->render($this->createPageData(
            gamesByMonth: $this->createThreeMonths(
                april: [$this->createGame(boxid: 901)],
                may: [$this->createGame(boxid: 902)],
                june: [$this->createGame(boxid: 903)],
            ),
            isPlayoffPhase: false,
            playoffMonthKey: '2026-05',
        ));

        $this->assertStringContainsString('href="#month-2026-04"', $html);
        $this->assertStringContainsString('href="#month-2026-05"', $html);
        $this->assertStringContainsString('href="#month-2026-06"', $html);
        $this->assertStringNotContainsString('schedule-month__header--playoffs', $html);
    }

    public function testTierBadgeRequiresUnplayedGameAndNonEmptyTier(): void
    {
        $unplayedWithTiers = $this->renderSingleGame($this->createGame(
            isUnplayed: true,
            visitorTier: 'strong',
            homeTier: 'bottom',
        ));

        $this->assertSame(<<<'HTML'
<div class="schedule-container"><div class="schedule-header"><h1 class="ibl-title">Schedule</h1><div class="schedule-header__center"><p class="schedule-highlight-note">Next sim length: 7 days</p></div></div><div class="sos-legend"><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--elite"></span> Elite</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--strong"></span> Strong</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--average"></span> Average</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--weak"></span> Weak</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--bottom"></span> Bottom</span></div><nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"><a href="#month-2026-04" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-04"><span class="schedule-months__full">April 2026</span><span class="schedule-months__abbr">Apr</span></a></nav><div class="schedule-month" id="month-2026-04"><div class="schedule-month__header">April 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">7</span></div><div class="schedule-day__games"><div class="schedule-game" id="game-901" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"><span class="sos-tier-dot--sm sos-tier--strong" title="strong"></span></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><span class="schedule-game__score-link">–</span><span class="schedule-game__vs">@</span><span class="schedule-game__score-link">–</span><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"><span class="sos-tier-dot--sm sos-tier--bottom" title="bottom"></span></span></div></div></div></div></div><script src="jslib/schedule-scroll.js" defer></script>
HTML, $unplayedWithTiers);

        $unplayedWithoutTiers = $this->renderSingleGame($this->createGame(isUnplayed: true));

        $this->assertSame(<<<'HTML'
<div class="schedule-container"><div class="schedule-header"><h1 class="ibl-title">Schedule</h1><div class="schedule-header__center"><p class="schedule-highlight-note">Next sim length: 7 days</p></div></div><div class="sos-legend"><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--elite"></span> Elite</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--strong"></span> Strong</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--average"></span> Average</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--weak"></span> Weak</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--bottom"></span> Bottom</span></div><nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"><a href="#month-2026-04" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-04"><span class="schedule-months__full">April 2026</span><span class="schedule-months__abbr">Apr</span></a></nav><div class="schedule-month" id="month-2026-04"><div class="schedule-month__header">April 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">7</span></div><div class="schedule-day__games"><div class="schedule-game" id="game-901" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><span class="schedule-game__score-link">–</span><span class="schedule-game__vs">@</span><span class="schedule-game__score-link">–</span><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"></span></div></div></div></div></div><script src="jslib/schedule-scroll.js" defer></script>
HTML, $unplayedWithoutTiers);

        $playedWithTiers = $this->renderSingleGame($this->createGame(
            visitorScore: 101,
            homeScore: 99,
            visitorTier: 'strong',
            homeTier: 'bottom',
        ));

        $this->assertSame(<<<'HTML'
<div class="schedule-container"><div class="schedule-header"><h1 class="ibl-title">Schedule</h1><div class="schedule-header__center"><p class="schedule-highlight-note">Next sim length: 7 days</p></div></div><div class="sos-legend"><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--elite"></span> Elite</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--strong"></span> Strong</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--average"></span> Average</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--weak"></span> Weak</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--bottom"></span> Bottom</span></div><nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"><a href="#month-2026-04" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-04"><span class="schedule-months__full">April 2026</span><span class="schedule-months__abbr">Apr</span></a></nav><div class="schedule-month" id="month-2026-04"><div class="schedule-month__header">April 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">7</span></div><div class="schedule-day__games"><div class="schedule-game" id="game-901" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team schedule-game__team--win"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><span class="schedule-game__score-link schedule-game__team--win">101</span><span class="schedule-game__vs">@</span><span class="schedule-game__score-link">99</span><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"></span></div></div></div></div></div><script src="jslib/schedule-scroll.js" defer></script>
HTML, $playedWithTiers);
    }

    public function testExactMarkupForScoreCellsAcrossBoxScoreAndPlayedStates(): void
    {
        $linkedUnplayed = $this->renderSingleGame($this->createGame(
            isUnplayed: true,
            boxScoreUrl: 'boxscore.php?id=901',
        ));

        $this->assertSame(<<<'HTML'
<div class="schedule-container"><div class="schedule-header"><h1 class="ibl-title">Schedule</h1><div class="schedule-header__center"><p class="schedule-highlight-note">Next sim length: 7 days</p></div></div><div class="sos-legend"><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--elite"></span> Elite</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--strong"></span> Strong</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--average"></span> Average</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--weak"></span> Weak</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--bottom"></span> Bottom</span></div><nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"><a href="#month-2026-04" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-04"><span class="schedule-months__full">April 2026</span><span class="schedule-months__abbr">Apr</span></a></nav><div class="schedule-month" id="month-2026-04"><div class="schedule-month__header">April 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">7</span></div><div class="schedule-day__games"><div class="schedule-game" id="game-901" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><a href="boxscore.php?id=901&amp;team=3" class="schedule-game__score-link">–</a><a href="boxscore.php?id=901" class="schedule-game__vs">@</a><a href="boxscore.php?id=901&amp;team=8" class="schedule-game__score-link">–</a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"></span></div></div></div></div></div><script src="jslib/schedule-scroll.js" defer></script>
HTML, $linkedUnplayed);

        $linkedPlayed = $this->renderSingleGame($this->createGame(
            boxScoreUrl: 'boxscore.php?id=901',
            visitorScore: 90,
            homeScore: 115,
        ));

        $this->assertSame(<<<'HTML'
<div class="schedule-container"><div class="schedule-header"><h1 class="ibl-title">Schedule</h1><div class="schedule-header__center"><p class="schedule-highlight-note">Next sim length: 7 days</p></div></div><div class="sos-legend"><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--elite"></span> Elite</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--strong"></span> Strong</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--average"></span> Average</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--weak"></span> Weak</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--bottom"></span> Bottom</span></div><nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"><a href="#month-2026-04" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-04"><span class="schedule-months__full">April 2026</span><span class="schedule-months__abbr">Apr</span></a></nav><div class="schedule-month" id="month-2026-04"><div class="schedule-month__header">April 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">7</span></div><div class="schedule-day__games"><div class="schedule-game" id="game-901" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><a href="boxscore.php?id=901&amp;team=3" class="schedule-game__score-link">90</a><a href="boxscore.php?id=901" class="schedule-game__vs">@</a><a href="boxscore.php?id=901&amp;team=8" class="schedule-game__score-link schedule-game__team--win">115</a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team schedule-game__team--win"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"></span></div></div></div></div></div><script src="jslib/schedule-scroll.js" defer></script>
HTML, $linkedPlayed);

        $plainUnplayed = $this->renderSingleGame($this->createGame(isUnplayed: true));

        $this->assertSame(<<<'HTML'
<div class="schedule-container"><div class="schedule-header"><h1 class="ibl-title">Schedule</h1><div class="schedule-header__center"><p class="schedule-highlight-note">Next sim length: 7 days</p></div></div><div class="sos-legend"><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--elite"></span> Elite</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--strong"></span> Strong</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--average"></span> Average</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--weak"></span> Weak</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--bottom"></span> Bottom</span></div><nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"><a href="#month-2026-04" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-04"><span class="schedule-months__full">April 2026</span><span class="schedule-months__abbr">Apr</span></a></nav><div class="schedule-month" id="month-2026-04"><div class="schedule-month__header">April 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">7</span></div><div class="schedule-day__games"><div class="schedule-game" id="game-901" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><span class="schedule-game__score-link">–</span><span class="schedule-game__vs">@</span><span class="schedule-game__score-link">–</span><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"></span></div></div></div></div></div><script src="jslib/schedule-scroll.js" defer></script>
HTML, $plainUnplayed);

        $plainPlayed = $this->renderSingleGame($this->createGame(visitorScore: 90, homeScore: 115));

        $this->assertSame(<<<'HTML'
<div class="schedule-container"><div class="schedule-header"><h1 class="ibl-title">Schedule</h1><div class="schedule-header__center"><p class="schedule-highlight-note">Next sim length: 7 days</p></div></div><div class="sos-legend"><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--elite"></span> Elite</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--strong"></span> Strong</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--average"></span> Average</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--weak"></span> Weak</span><span class="sos-legend__item"><span class="sos-tier-dot sos-tier--bottom"></span> Bottom</span></div><nav class="ibl-jump-menu schedule-months" aria-label="Jump to month"><a href="#month-2026-04" class="ibl-jump-menu__link schedule-months__link" data-scroll-target="month-2026-04"><span class="schedule-months__full">April 2026</span><span class="schedule-months__abbr">Apr</span></a></nav><div class="schedule-month" id="month-2026-04"><div class="schedule-month__header">April 2026</div><div class="schedule-day"><div class="schedule-day__header"><span class="schedule-day__num">7</span></div><div class="schedule-day__games"><div class="schedule-game" id="game-901" data-home-team-id="8" data-visitor-team-id="3"><span class="schedule-game__sos-indicator"></span><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__team-link"><span class="schedule-game__team"><span class="schedule-game__team-text">Visitors</span> <span class="schedule-game__record">(41-20)</span></span></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=3" class="schedule-game__logo-link" aria-label="Visitors"><img class="schedule-game__logo" src="images/logo/new3.png" alt="" width="25" height="25" loading="lazy"></a><span class="schedule-game__score-link">90</span><span class="schedule-game__vs">@</span><span class="schedule-game__score-link schedule-game__team--win">115</span><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__logo-link" aria-label="Hosts"><img class="schedule-game__logo" src="images/logo/new8.png" alt="" width="25" height="25" loading="lazy"></a><a href="modules.php?name=Team&amp;op=team&amp;teamid=8" class="schedule-game__team-link"><span class="schedule-game__team schedule-game__team--win"><span class="schedule-game__team-text">Hosts</span> <span class="schedule-game__record">(30-31)</span></span></a><span class="schedule-game__sos-indicator"></span></div></div></div></div></div><script src="jslib/schedule-scroll.js" defer></script>
HTML, $plainPlayed);
    }

    /**
     * @return LeagueGame
     */
    private function createGame(
        int $boxid = 901,
        bool $isUnplayed = false,
        bool $isUpcoming = false,
        string $boxScoreUrl = '',
        int $visitorScore = 0,
        int $homeScore = 0,
        string $visitorTier = '',
        string $homeTier = '',
    ): array {
        return [
            'date' => '2026-04-07',
            'visitor' => 3,
            'visitorScore' => $visitorScore,
            'visitorTeam' => 'Visitors',
            'visitorRecord' => '41-20',
            'home' => 8,
            'homeScore' => $homeScore,
            'homeTeam' => 'Hosts',
            'home_record' => '30-31',
            'boxid' => $boxid,
            'gameOfThatDay' => 1,
            'boxScoreUrl' => $boxScoreUrl,
            'visitorBoxScoreUrl' => $boxScoreUrl === '' ? '' : $boxScoreUrl . '&team=3',
            'homeBoxScoreUrl' => $boxScoreUrl === '' ? '' : $boxScoreUrl . '&team=8',
            'isUnplayed' => $isUnplayed,
            'isUpcoming' => $isUpcoming,
            'visitorWon' => $visitorScore > $homeScore,
            'homeWon' => $homeScore > $visitorScore,
            'visitorTier' => $visitorTier,
            'homeTier' => $homeTier,
        ];
    }

    /**
     * @param list<LeagueGame> $april
     * @param list<LeagueGame> $may
     * @param list<LeagueGame> $june
     * @return array<string, MonthData>
     */
    private function createThreeMonths(array $april, array $may, array $june): array
    {
        return [
            '2026-04' => ['label' => 'April 2026', 'dates' => ['2026-04-07' => $april]],
            '2026-05' => ['label' => 'May 2026', 'dates' => ['2026-05-12' => $may]],
            '2026-06' => ['label' => 'June 2026', 'dates' => ['2026-06-23' => $june]],
        ];
    }

    /**
     * @param LeagueGame $game
     */
    private function renderSingleGame(array $game): string
    {
        return $this->view->render($this->createPageData(gamesByMonth: [
            '2026-04' => ['label' => 'April 2026', 'dates' => ['2026-04-07' => [$game]]],
        ]));
    }

    /**
     * @param array<string, MonthData> $gamesByMonth
     * @return SchedulePageData
     */
    private function createPageData(
        array $gamesByMonth = [],
        ?string $firstUnplayedId = null,
        bool $isPlayoffPhase = false,
        ?string $playoffMonthKey = null,
        int $simLengthDays = 7,
    ): array {
        return [
            'gamesByMonth' => $gamesByMonth,
            'firstUnplayedId' => $firstUnplayedId,
            'isPlayoffPhase' => $isPlayoffPhase,
            'playoffMonthKey' => $playoffMonthKey,
            'simLengthDays' => $simLengthDays,
        ];
    }
}
