<?php

declare(strict_types=1);

namespace Tests\Topics;

use PHPUnit\Framework\TestCase;
use Topics\TopicsView;

/**
 * @covers \Topics\TopicsView
 */
class TopicsViewTest extends TestCase
{
    private TopicsView $view;

    /** @var array{topics: list<array{topicId: int, topicText: string}>, categories: list<array{catId: int, title: string}>, authors: list<string>, articleComm: bool} */
    private array $searchFilters;

    protected function setUp(): void
    {
        $this->view = new TopicsView();
        $this->searchFilters = [
            'topics' => [['topicId' => 1, 'topicText' => 'IBL News']],
            'categories' => [['catId' => 1, 'title' => 'Trades']],
            'authors' => ['admin'],
            'articleComm' => false,
        ];
    }

    public function testRenderShowsEmptyStateWhenNoTopics(): void
    {
        $html = $this->view->render([], 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('ibl-empty-state', $html);
    }

    public function testRenderShowsPageHeader(): void
    {
        $topics = [self::createTopic()];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('Active Topics', $html);
    }

    public function testRenderShowsSearchForm(): void
    {
        $topics = [self::createTopic()];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('<form', $html);
        $this->assertStringContainsString('Search', $html);
    }

    public function testRenderShowsFilterDropdowns(): void
    {
        $topics = [self::createTopic()];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('search-form__select', $html);
        $this->assertStringContainsString('name="topic"', $html);
        $this->assertStringContainsString('name="category"', $html);
        $this->assertStringContainsString('name="author"', $html);
        $this->assertStringContainsString('name="days"', $html);
    }

    public function testRenderShowsSearchTypeRadios(): void
    {
        $topics = [self::createTopic()];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('name="type"', $html);
        $this->assertStringContainsString('value="stories"', $html);
        $this->assertStringContainsString('value="users"', $html);
        $this->assertStringContainsString('checked', $html);
    }

    public function testRenderShowsCommentsRadioWhenArticleCommEnabled(): void
    {
        $topics = [self::createTopic()];
        $filters = $this->searchFilters;
        $filters['articleComm'] = true;

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $filters);

        $this->assertStringContainsString('value="comments"', $html);
    }

    public function testRenderHidesCommentsRadioWhenArticleCommDisabled(): void
    {
        $topics = [self::createTopic()];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringNotContainsString('value="comments"', $html);
    }

    public function testRenderShowsTopicName(): void
    {
        $topics = [self::createTopic(['topicText' => 'Basketball News'])];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('Basketball News', $html);
    }

    public function testRenderShowsTopicImage(): void
    {
        $topics = [self::createTopic(['topicImage' => 'basketball.gif'])];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('basketball.gif', $html);
    }

    public function testRenderShowsStoryCount(): void
    {
        $topics = [self::createTopic(['storyCount' => 42])];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('42', $html);
    }

    public function testRenderShowsArticleLinks(): void
    {
        $topics = [self::createTopic([
            'storyCount' => 1,
            'recentArticles' => [
                ['sid' => 100, 'title' => 'Test Article', 'catId' => 1, 'catTitle' => 'News'],
            ],
        ])];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('Test Article', $html);
        $this->assertStringContainsString('sid=100', $html);
    }

    public function testRenderShowsMoreLinkWhenOverTenStories(): void
    {
        $topics = [self::createTopic(['storyCount' => 15])];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('More', $html);
    }

    public function testRenderShowsNoNewsForTopicWithZeroStories(): void
    {
        $topics = [self::createTopic(['storyCount' => 0])];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('any news yet for this topic', $html);
    }

    public function testRenderPopulatesFilterDropdownOptions(): void
    {
        $topics = [self::createTopic()];
        $filters = [
            'topics' => [
                ['topicId' => 5, 'topicText' => 'Trade News'],
                ['topicId' => 8, 'topicText' => 'Draft Coverage'],
            ],
            'categories' => [['catId' => 3, 'title' => 'Extensions']],
            'authors' => ['commissioner', 'admin'],
            'articleComm' => false,
        ];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $filters);

        $this->assertStringContainsString('Trade News', $html);
        $this->assertStringContainsString('Draft Coverage', $html);
        $this->assertStringContainsString('Extensions', $html);
        $this->assertStringContainsString('commissioner', $html);
    }

    public function testRenderSearchFormContainsPresetSelect(): void
    {
        $html = $this->view->render([self::createTopic()], 'themes/IBL/images/topics/', $this->searchFilters);

        $this->assertStringContainsString('name="preset"', $html);
        $this->assertStringContainsString('aria-label="Preset"', $html);
        $this->assertStringContainsString('<option value="" selected>No Preset</option>', $html);
        $this->assertStringContainsString('<option value="transactions">Transactions</option>', $html);
    }

    public function testRenderSearchFormPlacesPresetAfterDays(): void
    {
        $html = $this->view->render([self::createTopic()], 'themes/IBL/images/topics/', $this->searchFilters);

        $daysPos = strpos($html, 'name="days"');
        $presetPos = strpos($html, 'name="preset"');
        $typesPos = strpos($html, 'search-form__types');

        $this->assertIsInt($daysPos);
        $this->assertIsInt($presetPos);
        $this->assertIsInt($typesPos);
        $this->assertGreaterThan($daysPos, $presetPos);
        $this->assertGreaterThan($presetPos, $typesPos);
    }

    public function testRenderSearchFormMarksSelectedPreset(): void
    {
        $filters = $this->searchFilters;
        $filters['preset'] = 'transactions';

        $html = $this->view->render([self::createTopic()], 'themes/IBL/images/topics/', $filters);

        $this->assertStringContainsString('<option value="transactions" selected>Transactions</option>', $html);
        $this->assertStringNotContainsString('<option value="" selected>', $html);
    }

    public function testRenderSearchFormDefaultsToNoPresetForUnknownValue(): void
    {
        $filters = $this->searchFilters;
        $filters['preset'] = 'bogus';

        $html = $this->view->render([self::createTopic()], 'themes/IBL/images/topics/', $filters);

        $this->assertStringNotContainsString('bogus', $html);
        $this->assertStringContainsString('<option value="transactions">Transactions</option>', $html);
    }

    public function testRenderMatchesExactMarkupForPopulatedTopics(): void
    {
        $filters = [
            'topics' => [
                ['topicId' => 1, 'topicText' => 'IBL News'],
                ['topicId' => 2, 'topicText' => 'Draft Talk'],
            ],
            'categories' => [
                ['catId' => 1, 'title' => 'Trades'],
                ['catId' => 2, 'title' => 'Rumors'],
            ],
            'authors' => ['admin', 'editor'],
            'articleComm' => false,
        ];
        $topics = [
            self::createTopic([
                'storyCount' => 11,
                'totalReads' => 1234,
                'recentArticles' => [
                    ['sid' => 10, 'title' => 'Blockbuster Deal', 'catId' => 1, 'catTitle' => 'Trades'],
                    ['sid' => 11, 'title' => 'Quiet Week', 'catId' => 0, 'catTitle' => ''],
                ],
            ]),
            self::createTopic([
                'topicId' => 2,
                'topicText' => 'Second Topic',
                'topicImage' => 'second.gif',
                'storyCount' => 0,
                'totalReads' => 7,
            ]),
        ];

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $filters);

        self::assertSame(<<<'HTML'
<div class="topics-page">
    <h1 class="ibl-title">Current Active Topics</h1>
    <p class="topics-page__subtitle">Click to list all articles in this topic</p><form action="modules.php?name=Search" method="post" class="topics-search search-form"><div class="search-form__input-row"><div class="ibl-search search-form__search-bar"><svg class="ibl-search__icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg><input type="text" name="query" class="ibl-search__input" placeholder="Search articles..."><button type="submit" class="ibl-search__btn">
HTML . _SEARCH . <<<'HTML'
</button></div></div><div class="search-form__filters"><select name="topic" aria-label="Topic" class="search-form__select"><option value="">
HTML . _ALLTOPICS . <<<'HTML'
</option><option value="1">IBL News</option><option value="2">Draft Talk</option></select><select name="category" aria-label="Category" class="search-form__select"><option value="0">
HTML . _ARTICLES . <<<'HTML'
</option><option value="1">Trades</option><option value="2">Rumors</option></select><select name="author" aria-label="Author" class="search-form__select"><option value="">
HTML . _ALLAUTHORS . <<<'HTML'
</option><option value="admin">admin</option><option value="editor">editor</option></select><select name="days" aria-label="Date range" class="search-form__select"><option value="0">
HTML . _ALL . <<<'HTML'
</option><option value="7">1 
HTML . _WEEK . <<<'HTML'
</option><option value="14">2 
HTML . _WEEKS . <<<'HTML'
</option><option value="30">1 
HTML . _MONTH . <<<'HTML'
</option><option value="60">2 
HTML . _MONTHS . <<<'HTML'
</option><option value="90">3 
HTML . _MONTHS . <<<'HTML'
</option></select><select name="preset" aria-label="Preset" class="search-form__select"><option value="" selected>No Preset</option><option value="transactions">Transactions</option></select></div><div class="search-form__types"><span class="search-form__types-label">
HTML . _SEARCHON . <<<'HTML'
</span><label class="search-form__type" for="search-type-stories">
            <input type="radio" name="type" value="stories" id="search-type-stories" checked>
            <span class="search-form__type-label">
HTML . _SSTORIES . <<<'HTML'
</span>
        </label><label class="search-form__type" for="search-type-users">
            <input type="radio" name="type" value="users" id="search-type-users">
            <span class="search-form__type-label">
HTML . _SUSERS . <<<'HTML'
</span>
        </label></div></form><div class="topics-grid"><div class="topic-card" style="--anim-delay: 0ms"><div class="topic-card__header"><a href="modules.php?name=News&amp;topic=1" class="topic-card__image-link" aria-label="Test Topic"><img src="themes/IBL/images/topics/test.gif" alt="" class="topic-card__image" loading="lazy"></a><div class="topic-card__meta"><h2 class="topic-card__title"><a href="modules.php?name=News&amp;topic=1">Test Topic</a></h2><div class="topic-card__stats"><span class="topic-card__stat"><strong>11</strong> Total News</span><span class="topic-card__stat-separator"></span><span class="topic-card__stat"><strong>1,234</strong> Total Reads</span></div></div></div><div class="topic-card__body"><ul class="topic-card__articles"><li class="topic-card__article"><a href="modules.php?name=News&amp;file=categories&amp;op=newindex&amp;catid=1" class="topic-card__cat">Trades</a><a href="modules.php?name=News&amp;file=article&amp;sid=10" class="topic-card__article-link">Blockbuster Deal</a></li><li class="topic-card__article"><a href="modules.php?name=News&amp;file=article&amp;sid=11" class="topic-card__article-link">Quiet Week</a></li></ul><div class="topic-card__more"><a href="modules.php?name=News&amp;new_topic=1">More &rarr;</a></div></div></div><div class="topic-card" style="--anim-delay: 30ms"><div class="topic-card__header"><a href="modules.php?name=News&amp;topic=2" class="topic-card__image-link" aria-label="Second Topic"><img src="themes/IBL/images/topics/second.gif" alt="" class="topic-card__image" loading="lazy"></a><div class="topic-card__meta"><h2 class="topic-card__title"><a href="modules.php?name=News&amp;topic=2">Second Topic</a></h2><div class="topic-card__stats"><span class="topic-card__stat"><strong>0</strong> Total News</span><span class="topic-card__stat-separator"></span><span class="topic-card__stat"><strong>7</strong> Total Reads</span></div></div></div><div class="topic-card__body"><p class="topic-card__empty">...There aren&apos;t any news yet for this topic...</p></div></div></div></div>
HTML, $html);
    }

    public function testRenderMatchesExactMarkupForEmptyTopics(): void
    {
        $html = $this->view->render([], 'themes/IBL/images/topics/', $this->searchFilters);

        self::assertSame(<<<'HTML'
<div class="ibl-empty-state">
            <svg class="ibl-empty-state__icon" width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M19 20H5a2 2 0 01-2-2V6a2 2 0 012-2h10a2 2 0 012 2v1m2 13a2 2 0 01-2-2V9a2 2 0 012-2h2a2 2 0 012 2v9a2 2 0 01-2 2h-2z"/></svg>
            <p class="ibl-empty-state__text">...There aren&apos;t any news yet for this topic...</p>
        </div>
HTML, $html);
    }

    public function testSearchFormMatchesExactMarkupWithCommentsAndPreset(): void
    {
        $filters = $this->searchFilters;
        $filters['articleComm'] = true;
        $filters['preset'] = 'transactions';

        $html = $this->view->render([self::createTopic()], 'themes/IBL/images/topics/', $filters);

        self::assertSame(1, preg_match('#<form\b.*?</form>#s', $html, $matches));
        self::assertSame(<<<'HTML'
<form action="modules.php?name=Search" method="post" class="topics-search search-form"><div class="search-form__input-row"><div class="ibl-search search-form__search-bar"><svg class="ibl-search__icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg><input type="text" name="query" class="ibl-search__input" placeholder="Search articles..."><button type="submit" class="ibl-search__btn">
HTML . _SEARCH . <<<'HTML'
</button></div></div><div class="search-form__filters"><select name="topic" aria-label="Topic" class="search-form__select"><option value="">
HTML . _ALLTOPICS . <<<'HTML'
</option><option value="1">IBL News</option></select><select name="category" aria-label="Category" class="search-form__select"><option value="0">
HTML . _ARTICLES . <<<'HTML'
</option><option value="1">Trades</option></select><select name="author" aria-label="Author" class="search-form__select"><option value="">
HTML . _ALLAUTHORS . <<<'HTML'
</option><option value="admin">admin</option></select><select name="days" aria-label="Date range" class="search-form__select"><option value="0">
HTML . _ALL . <<<'HTML'
</option><option value="7">1 
HTML . _WEEK . <<<'HTML'
</option><option value="14">2 
HTML . _WEEKS . <<<'HTML'
</option><option value="30">1 
HTML . _MONTH . <<<'HTML'
</option><option value="60">2 
HTML . _MONTHS . <<<'HTML'
</option><option value="90">3 
HTML . _MONTHS . <<<'HTML'
</option></select><select name="preset" aria-label="Preset" class="search-form__select"><option value="">No Preset</option><option value="transactions" selected>Transactions</option></select></div><div class="search-form__types"><span class="search-form__types-label">
HTML . _SEARCHON . <<<'HTML'
</span><label class="search-form__type" for="search-type-stories">
            <input type="radio" name="type" value="stories" id="search-type-stories" checked>
            <span class="search-form__type-label">
HTML . _SSTORIES . <<<'HTML'
</span>
        </label><label class="search-form__type" for="search-type-comments">
            <input type="radio" name="type" value="comments" id="search-type-comments">
            <span class="search-form__type-label">
HTML . _SCOMMENTS . <<<'HTML'
</span>
        </label><label class="search-form__type" for="search-type-users">
            <input type="radio" name="type" value="users" id="search-type-users">
            <span class="search-form__type-label">
HTML . _SUSERS . <<<'HTML'
</span>
        </label></div></form>
HTML, $matches[0]);
    }

    public function testTopicCardDelayStaggersAndCapsAtSixHundred(): void
    {
        $topics = [];
        for ($topicId = 1; $topicId <= 22; $topicId++) {
            $topics[] = self::createTopic(['topicId' => $topicId]);
        }

        $html = $this->view->render($topics, 'themes/IBL/images/topics/', $this->searchFilters);

        preg_match_all('/--anim-delay: (\d+)ms/', $html, $matches);
        self::assertSame('0,30,60,90,120,150,180,210,240,270,300,330,360,390,420,450,480,510,540,570,600,600', implode(',', $matches[1]));
    }

    public function testMoreLinkAppearsOnlyAboveTenStories(): void
    {
        $article = ['sid' => 10, 'title' => 'Blockbuster Deal', 'catId' => 1, 'catTitle' => 'Trades'];

        $html = $this->renderFirstCardToEnd(['storyCount' => 0]);

        self::assertSame(<<<'HTML'
<div class="topic-card" style="--anim-delay: 0ms"><div class="topic-card__header"><a href="modules.php?name=News&amp;topic=1" class="topic-card__image-link" aria-label="Test Topic"><img src="themes/IBL/images/topics/test.gif" alt="" class="topic-card__image" loading="lazy"></a><div class="topic-card__meta"><h2 class="topic-card__title"><a href="modules.php?name=News&amp;topic=1">Test Topic</a></h2><div class="topic-card__stats"><span class="topic-card__stat"><strong>0</strong> Total News</span><span class="topic-card__stat-separator"></span><span class="topic-card__stat"><strong>100</strong> Total Reads</span></div></div></div><div class="topic-card__body"><p class="topic-card__empty">...There aren&apos;t any news yet for this topic...</p></div></div></div></div>
HTML, $html);

        $html = $this->renderFirstCardToEnd(['storyCount' => 10, 'recentArticles' => [$article]]);

        self::assertSame(<<<'HTML'
<div class="topic-card" style="--anim-delay: 0ms"><div class="topic-card__header"><a href="modules.php?name=News&amp;topic=1" class="topic-card__image-link" aria-label="Test Topic"><img src="themes/IBL/images/topics/test.gif" alt="" class="topic-card__image" loading="lazy"></a><div class="topic-card__meta"><h2 class="topic-card__title"><a href="modules.php?name=News&amp;topic=1">Test Topic</a></h2><div class="topic-card__stats"><span class="topic-card__stat"><strong>10</strong> Total News</span><span class="topic-card__stat-separator"></span><span class="topic-card__stat"><strong>100</strong> Total Reads</span></div></div></div><div class="topic-card__body"><ul class="topic-card__articles"><li class="topic-card__article"><a href="modules.php?name=News&amp;file=categories&amp;op=newindex&amp;catid=1" class="topic-card__cat">Trades</a><a href="modules.php?name=News&amp;file=article&amp;sid=10" class="topic-card__article-link">Blockbuster Deal</a></li></ul></div></div></div></div>
HTML, $html);

        $html = $this->renderFirstCardToEnd(['storyCount' => 11, 'recentArticles' => [$article]]);

        self::assertSame(<<<'HTML'
<div class="topic-card" style="--anim-delay: 0ms"><div class="topic-card__header"><a href="modules.php?name=News&amp;topic=1" class="topic-card__image-link" aria-label="Test Topic"><img src="themes/IBL/images/topics/test.gif" alt="" class="topic-card__image" loading="lazy"></a><div class="topic-card__meta"><h2 class="topic-card__title"><a href="modules.php?name=News&amp;topic=1">Test Topic</a></h2><div class="topic-card__stats"><span class="topic-card__stat"><strong>11</strong> Total News</span><span class="topic-card__stat-separator"></span><span class="topic-card__stat"><strong>100</strong> Total Reads</span></div></div></div><div class="topic-card__body"><ul class="topic-card__articles"><li class="topic-card__article"><a href="modules.php?name=News&amp;file=categories&amp;op=newindex&amp;catid=1" class="topic-card__cat">Trades</a><a href="modules.php?name=News&amp;file=article&amp;sid=10" class="topic-card__article-link">Blockbuster Deal</a></li></ul><div class="topic-card__more"><a href="modules.php?name=News&amp;new_topic=1">More &rarr;</a></div></div></div></div></div>
HTML, $html);
    }

    public function testCategoryLinkRequiresPositiveIdAndTitle(): void
    {
        $html = $this->renderFirstCardToEnd([
            'recentArticles' => [['sid' => 10, 'title' => 'Blockbuster Deal', 'catId' => 0, 'catTitle' => 'Trades']],
        ]);

        self::assertSame(<<<'HTML'
<div class="topic-card" style="--anim-delay: 0ms"><div class="topic-card__header"><a href="modules.php?name=News&amp;topic=1" class="topic-card__image-link" aria-label="Test Topic"><img src="themes/IBL/images/topics/test.gif" alt="" class="topic-card__image" loading="lazy"></a><div class="topic-card__meta"><h2 class="topic-card__title"><a href="modules.php?name=News&amp;topic=1">Test Topic</a></h2><div class="topic-card__stats"><span class="topic-card__stat"><strong>5</strong> Total News</span><span class="topic-card__stat-separator"></span><span class="topic-card__stat"><strong>100</strong> Total Reads</span></div></div></div><div class="topic-card__body"><ul class="topic-card__articles"><li class="topic-card__article"><a href="modules.php?name=News&amp;file=article&amp;sid=10" class="topic-card__article-link">Blockbuster Deal</a></li></ul></div></div></div></div>
HTML, $html);

        $html = $this->renderFirstCardToEnd([
            'recentArticles' => [['sid' => 10, 'title' => 'Blockbuster Deal', 'catId' => 1, 'catTitle' => '']],
        ]);

        self::assertSame(<<<'HTML'
<div class="topic-card" style="--anim-delay: 0ms"><div class="topic-card__header"><a href="modules.php?name=News&amp;topic=1" class="topic-card__image-link" aria-label="Test Topic"><img src="themes/IBL/images/topics/test.gif" alt="" class="topic-card__image" loading="lazy"></a><div class="topic-card__meta"><h2 class="topic-card__title"><a href="modules.php?name=News&amp;topic=1">Test Topic</a></h2><div class="topic-card__stats"><span class="topic-card__stat"><strong>5</strong> Total News</span><span class="topic-card__stat-separator"></span><span class="topic-card__stat"><strong>100</strong> Total Reads</span></div></div></div><div class="topic-card__body"><ul class="topic-card__articles"><li class="topic-card__article"><a href="modules.php?name=News&amp;file=article&amp;sid=10" class="topic-card__article-link">Blockbuster Deal</a></li></ul></div></div></div></div>
HTML, $html);

        $html = $this->renderFirstCardToEnd([
            'recentArticles' => [['sid' => 10, 'title' => 'Blockbuster Deal', 'catId' => 1, 'catTitle' => 'Trades']],
        ]);

        self::assertSame(<<<'HTML'
<div class="topic-card" style="--anim-delay: 0ms"><div class="topic-card__header"><a href="modules.php?name=News&amp;topic=1" class="topic-card__image-link" aria-label="Test Topic"><img src="themes/IBL/images/topics/test.gif" alt="" class="topic-card__image" loading="lazy"></a><div class="topic-card__meta"><h2 class="topic-card__title"><a href="modules.php?name=News&amp;topic=1">Test Topic</a></h2><div class="topic-card__stats"><span class="topic-card__stat"><strong>5</strong> Total News</span><span class="topic-card__stat-separator"></span><span class="topic-card__stat"><strong>100</strong> Total Reads</span></div></div></div><div class="topic-card__body"><ul class="topic-card__articles"><li class="topic-card__article"><a href="modules.php?name=News&amp;file=categories&amp;op=newindex&amp;catid=1" class="topic-card__cat">Trades</a><a href="modules.php?name=News&amp;file=article&amp;sid=10" class="topic-card__article-link">Blockbuster Deal</a></li></ul></div></div></div></div>
HTML, $html);
    }

    /**
     * @param array<string, mixed> $overrides Overrides for the single rendered topic
     */
    private function renderFirstCardToEnd(array $overrides): string
    {
        $html = $this->view->render([self::createTopic($overrides)], 'themes/IBL/images/topics/', $this->searchFilters);

        self::assertSame(1, preg_match('#<div class="topic-card".*#s', $html, $matches));

        return $matches[0];
    }

    /**
     * @param array<string, mixed> $overrides
     * @return array{topicId: int, topicName: string, topicImage: string, topicText: string, storyCount: int, totalReads: int, recentArticles: array<int, array{sid: int, title: string, catId: int, catTitle: string}>}
     */
    private static function createTopic(array $overrides = []): array
    {
        /** @var array{topicId: int, topicName: string, topicImage: string, topicText: string, storyCount: int, totalReads: int, recentArticles: array<int, array{sid: int, title: string, catId: int, catTitle: string}>} */
        return array_merge([
            'topicId' => 1,
            'topicName' => 'Test',
            'topicImage' => 'test.gif',
            'topicText' => 'Test Topic',
            'storyCount' => 5,
            'totalReads' => 100,
            'recentArticles' => [],
        ], $overrides);
    }
}
