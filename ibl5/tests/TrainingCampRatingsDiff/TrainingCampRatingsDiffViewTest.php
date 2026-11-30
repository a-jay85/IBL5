<?php

declare(strict_types=1);

namespace Tests\TrainingCampRatingsDiff;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Player\PlayerImageHelper;
use TrainingCampRatingsDiff\RatingDelta;
use TrainingCampRatingsDiff\RatingRow;
use TrainingCampRatingsDiff\TrainingCampRatingsDiffService;
use TrainingCampRatingsDiff\TrainingCampRatingsDiffView;
use UI\TeamCellHelper;

class TrainingCampRatingsDiffViewTest extends TestCase
{
    private TrainingCampRatingsDiffView $view;

    protected function setUp(): void
    {
        $this->view = new TrainingCampRatingsDiffView();
    }

    // ---------------------------------------------------------------------------
    // Helpers
    // ---------------------------------------------------------------------------

    /**
     * Builds a RatingRow with all deltas set to a constant value.
     * When $isNew is true, before/delta are null (new-player pattern).
     */
    private function buildRatingRow(
        int $pid,
        string $name,
        int $maxAbs = 0,
        bool $isNew = false,
        string $pos = 'PG',
        int $teamid = 1,
        ?string $teamName = 'Test Team',
    ): RatingRow {
        /** @var array<string, RatingDelta> $deltas */
        $deltas = [];

        foreach (TrainingCampRatingsDiffService::RATED_FIELDS as $field) {
            if ($isNew) {
                $deltas[$field] = new RatingDelta($field, null, 50, null);
            } else {
                $after  = 50 + $maxAbs;
                $before = 50;
                $delta  = $maxAbs;
                $deltas[$field] = new RatingDelta($field, $before, $after, $delta);
            }
        }

        $sumAbs = $isNew ? 0 : ($maxAbs * count(TrainingCampRatingsDiffService::RATED_FIELDS));

        return new RatingRow(
            pid: $pid,
            name: $name,
            pos: $pos,
            age: 25,
            teamid: $teamid,
            teamName: $teamName,
            teamColor1: 'FF0000',
            teamColor2: 'FFFFFF',
            deltas: $deltas,
            maxAbsDelta: $isNew ? 0 : $maxAbs,
            sumAbsDelta: $sumAbs,
            isNewPlayer: $isNew,
        );
    }

    /**
     * Builds a RatingRow with a specific delta for the 'oo' field and zero for all others.
     */
    private function buildRatingRowWithOoDelta(
        int $pid,
        string $name,
        int $ooDelta,
    ): RatingRow {
        /** @var array<string, RatingDelta> $deltas */
        $deltas = [];

        foreach (TrainingCampRatingsDiffService::RATED_FIELDS as $field) {
            if ($field === 'oo') {
                $deltas[$field] = new RatingDelta($field, 50, 50 + $ooDelta, $ooDelta);
            } else {
                $deltas[$field] = new RatingDelta($field, 50, 50, 0);
            }
        }

        $maxAbs = abs($ooDelta);

        return new RatingRow(
            pid: $pid,
            name: $name,
            pos: 'PG',
            age: 25,
            teamid: 1,
            teamName: 'Test Team',
            teamColor1: 'FF0000',
            teamColor2: 'FFFFFF',
            deltas: $deltas,
            maxAbsDelta: $maxAbs,
            sumAbsDelta: $maxAbs,
            isNewPlayer: false,
        );
    }

    // ---------------------------------------------------------------------------
    // Empty-state rendering
    // ---------------------------------------------------------------------------

    public function test_it_renders_empty_state_block_when_baseline_year_is_null(): void
    {
        $html = $this->view->render(null, null, []);

        self::assertStringContainsString('ibl-card', $html);
        self::assertStringContainsString('No prior-season baseline found', $html);
    }

    public function test_it_renders_empty_state_block_when_rows_is_empty(): void
    {
        $html = $this->view->render(2025, 'playoffs', []);

        self::assertStringContainsString('ibl-card', $html);
        self::assertStringContainsString('No prior-season baseline found', $html);
    }

    public function test_it_renders_h1_title_in_empty_state(): void
    {
        $html = $this->view->render(null, null, []);

        self::assertStringContainsString('<h1 class="ibl-title">Training Camp Ratings Diff</h1>', $html);
    }

    // ---------------------------------------------------------------------------
    // Main table rendering — structure and content
    // ---------------------------------------------------------------------------

    public function test_it_renders_h1_title_and_intro_paragraph_including_the_baseline_year(): void
    {
        $row  = $this->buildRatingRow(1, 'Player A', 5);
        $html = $this->view->render(2025, 'playoffs', [$row]);

        self::assertStringContainsString('<h1', $html);
        self::assertStringContainsString('Training Camp Ratings Diff', $html);
        self::assertStringContainsString('<p', $html);
        self::assertStringContainsString('2025', $html);
    }

    /**
     * @return array<string, array{string, string}>
     */
    public static function baselinePhaseLabelProvider(): array
    {
        return [
            'finals'        => ['finals', 'last playoffs ratings'],
            'playoffs'      => ['playoffs', 'last playoffs ratings'],
            'rd1 archive'   => ['playoffs-rd1-gm1-3', 'last playoffs ratings'],
            'conf-finals gm4-7' => ['conf-finals-gm4-7', 'last playoffs ratings'],
            'conf-finals gm1-3' => ['conf-finals-gm1-3', 'last playoffs ratings'],
            'rd2 gm4-7'     => ['playoffs-rd2-gm4-7', 'last playoffs ratings'],
            'rd2 gm1-3'     => ['playoffs-rd2-gm1-3', 'last playoffs ratings'],
            'rd1 gm4-7'     => ['playoffs-rd1-gm4-7', 'last playoffs ratings'],
            'end-of-season' => ['end-of-season', 'end-of-season ratings'],
            'mid-season'    => ['mid-season', 'mid-season ratings'],
        ];
    }

    #[DataProvider('baselinePhaseLabelProvider')]
    public function test_intro_paragraph_labels_the_baseline_phase(string $phase, string $expectedLabel): void
    {
        $row  = $this->buildRatingRow(1, 'Player A', 5);
        $html = $this->view->render(2025, $phase, [$row]);

        self::assertStringContainsString('Live player ratings vs their ' . $expectedLabel . ' from 2025', $html);
    }

    public function test_unknown_baseline_phase_gets_generic_label_not_playoffs(): void
    {
        $row  = $this->buildRatingRow(1, 'Player A', 5);
        $html = $this->view->render(2025, 'preseason', [$row]);

        self::assertStringContainsString('Live player ratings vs their last season ratings from 2025', $html);
        self::assertStringNotContainsString('playoffs', $html);
        self::assertStringNotContainsString('preseason', $html);
    }

    public function test_empty_state_mentions_every_fallback_phase(): void
    {
        $html = $this->view->render(null, null, []);

        self::assertStringContainsString('playoffs, end-of-season, or mid-season snapshot', $html);
    }

    public function test_it_renders_the_sortable_ibl_data_table_sticky_table_ratings_diff_table_classes(): void
    {
        $row  = $this->buildRatingRow(1, 'Player A', 5);
        $html = $this->view->render(2025, 'playoffs', [$row]);

        self::assertStringContainsString('sortable', $html);
        self::assertStringContainsString('ibl-data-table', $html);
        self::assertStringContainsString('sticky-table', $html);
        self::assertStringContainsString('ratings-diff-table', $html);
        self::assertStringContainsString('sticky-scroll-wrapper page-sticky', $html);
        self::assertStringContainsString('sticky-corner', $html);
    }

    // ---------------------------------------------------------------------------
    // XSS protection
    // ---------------------------------------------------------------------------

    public function test_it_wraps_dynamic_text_in_escaped_output(): void
    {
        $row  = $this->buildRatingRow(1, '<script>alert(1)</script>', 5);
        $html = $this->view->render(2025, 'playoffs', [$row]);

        self::assertStringContainsString('&lt;script&gt;alert(1)&lt;/script&gt;', $html);
        self::assertStringNotContainsString('<script>alert(1)</script>', $html);
    }

    // ---------------------------------------------------------------------------
    // Delta span classes
    // ---------------------------------------------------------------------------

    public function test_it_renders_a_delta_up_span_for_positive_deltas(): void
    {
        $row  = $this->buildRatingRowWithOoDelta(1, 'Player A', 5); // delta=+5
        $html = $this->view->render(2025, 'playoffs', [$row]);

        self::assertStringContainsString('delta-up', $html);
        self::assertStringContainsString('(+5)', $html);
    }

    public function test_it_renders_a_delta_down_span_for_negative_deltas(): void
    {
        $row  = $this->buildRatingRowWithOoDelta(1, 'Player A', -8); // delta=-8
        $html = $this->view->render(2025, 'playoffs', [$row]);

        self::assertStringContainsString('delta-down', $html);
        self::assertStringContainsString('(-8)', $html);
    }

    public function test_it_renders_no_delta_span_for_zero_deltas(): void
    {
        $row  = $this->buildRatingRow(1, 'Player A', 0);
        $html = $this->view->render(2025, 'playoffs', [$row]);

        self::assertStringNotContainsString('delta-zero', $html);
        self::assertStringNotContainsString('delta-up', $html);
        self::assertStringNotContainsString('delta-down', $html);
    }

    // ---------------------------------------------------------------------------
    // New-player (rookie) rows
    // ---------------------------------------------------------------------------

    public function test_it_renders_new_badge_for_rookie_rows(): void
    {
        $rookie = $this->buildRatingRow(99, 'Rookie Player', 0, true);
        $html   = $this->view->render(2025, 'playoffs', [$rookie]);

        self::assertStringContainsString('badge-new', $html);
        self::assertStringContainsString('NEW', $html);
    }

    // ---------------------------------------------------------------------------
    // Separator row between real rows and new rows
    // ---------------------------------------------------------------------------

    public function test_it_renders_the_ratings_separator_row_when_both_real_and_new_rows_are_present(): void
    {
        $real   = $this->buildRatingRow(1, 'Veteran',       5, false);
        $rookie = $this->buildRatingRow(2, 'Rookie Player', 0, true);

        // Service would have already sorted: real rows first, then new rows
        $html = $this->view->render(2025, 'playoffs', [$real, $rookie]);

        self::assertStringContainsString('ratings-separator', $html);
    }

    public function test_it_does_not_render_separator_when_only_real_rows_are_present(): void
    {
        $row  = $this->buildRatingRow(1, 'Veteran', 5, false);
        $html = $this->view->render(2025, 'playoffs', [$row]);

        self::assertStringNotContainsString('ratings-separator', $html);
    }

    public function test_it_does_not_render_separator_when_only_new_rows_are_present(): void
    {
        $rookie = $this->buildRatingRow(1, 'Rookie', 0, true);
        $html   = $this->view->render(2025, 'playoffs', [$rookie]);

        self::assertStringNotContainsString('ratings-separator', $html);
    }

    // ---------------------------------------------------------------------------
    // sorttable_customkey attributes
    // ---------------------------------------------------------------------------

    public function test_it_renders_sorttable_customkey_attributes_on_rating_cells(): void
    {
        $row  = $this->buildRatingRowWithOoDelta(1, 'Player A', 3);
        $html = $this->view->render(2025, 'playoffs', [$row]);

        self::assertStringContainsString('sorttable_customkey=', $html);
    }

    // ---------------------------------------------------------------------------
    // No forbidden inline styles
    // ---------------------------------------------------------------------------

    public function test_it_does_not_contain_inline_style_attributes_except_allowed_patterns(): void
    {
        $row  = $this->buildRatingRow(1, 'Player A', 5);
        $html = $this->view->render(2025, 'playoffs', [$row]);

        // Allow: CSS custom properties (--), team cell colors (background-color/color from TeamCellHelper)
        $forbidden = (bool) preg_match('/style="(?!--|background-color: #|color: #)/', $html);
        self::assertFalse($forbidden, 'Output contains a forbidden inline style="..." attribute');
    }

    // ---------------------------------------------------------------------------
    // Exact markup
    // ---------------------------------------------------------------------------

    public function test_exact_markup_for_table_with_real_and_new_rows(): void
    {
        $real = $this->buildRowWithDeltas(1, $this->mixedDeltas(), 25, false, 'Test Team');
        $new  = $this->buildRowWithDeltas(2, $this->newPlayerDeltas(), 19, true, 'Rookie Team');

        $html = $this->view->render(2025, 'playoffs', [$real, $new]);

        self::assertSame(<<<'HTML'
<div class="ratings-diff-page"><h1 class="ibl-title">Training Camp Ratings Diff</h1><p>Live player ratings vs their last playoffs ratings from 2025. Sorted by largest single rating change.</p><div class="ratings-diff-filter"><label for="ratings-diff-status">Show: </label><select id="ratings-diff-status"><option value="" selected>All Players</option><option value="signed">Signed Players</option><option value="fa">Free Agents</option></select></div><script>document.getElementById("ratings-diff-status").addEventListener("change",function(){var u=new URLSearchParams(location.search);if(this.value)u.set("status",this.value);else u.delete("status");location.search=u;});</script><div class="sticky-scroll-wrapper page-sticky"><div class="sticky-scroll-container"><table class="sortable ibl-data-table sticky-table ratings-diff-table"><thead><tr><th class="sticky-col sticky-corner">Player</th><th class="ibl-team-cell--colored">Team</th><th>Age</th><th>Pos</th><th>Max &#916;</th><th>2ga</th><th>2g%</th><th>fta</th><th>ft%</th><th>3ga</th><th>3g%</th><th>orb</th><th>drb</th><th>ast</th><th>stl</th><th>tvr</th><th>blk</th><th>foul</th><th>oo</th><th>do</th><th>po</th><th>to</th><th>od</th><th>dd</th><th>pd</th><th>td</th></tr></thead><tbody><tr>
HTML
            . PlayerImageHelper::renderPlayerCell(1, 'Player 1')
            . TeamCellHelper::renderTeamCellOrFreeAgent(1, 'Test Team', 'FF0000', 'FFFFFF')
            . <<<'HTML'
<td>25</td><td>PG</td><td sorttable_customkey="45">45</td><td class="rating-cell rating-cell--up" style="--di: 0.2" sorttable_customkey="15">65 <span class="delta delta-up">(+15)</span></td><td class="rating-cell rating-cell--up" style="--di: 0.09" sorttable_customkey="7">57 <span class="delta delta-up">(+7)</span></td><td class="rating-cell rating-cell--down" style="--di: 0.4" sorttable_customkey="-45">5 <span class="delta delta-down">(-45)</span></td><td class="rating-cell rating-cell--up" style="--di: 0.06" sorttable_customkey="1">51 <span class="delta delta-up">(+1)</span></td><td class="rating-cell rating-cell--down" style="--di: 0.06" sorttable_customkey="-1">49 <span class="delta delta-down">(-1)</span></td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">55</td><td></td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td></tr><tr class="ratings-separator"><td colspan="26"></td></tr><tr>
HTML
            . PlayerImageHelper::renderPlayerCell(2, 'Player 2')
            . TeamCellHelper::renderTeamCellOrFreeAgent(1, 'Rookie Team', 'FF0000', 'FFFFFF')
            . <<<'HTML'
<td>19</td><td>PG</td><td sorttable_customkey="-9999999"><span class="badge-new">NEW</span></td><td sorttable_customkey="-9999999"></td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td></tr></tbody></table></div></div></div>
HTML, $html);
    }

    public function test_exact_markup_for_empty_state(): void
    {
        $real = $this->buildRowWithDeltas(1, $this->mixedDeltas(), 25, false, 'Test Team');

        $noBaselineNoRows = $this->view->render(null, null, []);
        $baselineNoRows   = $this->view->render(2025, 'playoffs', []);
        $rowsNoBaseline   = $this->view->render(null, 'playoffs', [$real]);

        $expected = <<<'HTML'
<div class="ratings-diff-page"><h1 class="ibl-title">Training Camp Ratings Diff</h1><div class="ibl-card"><p>No prior-season baseline found. This page is meaningful after a playoffs, end-of-season, or mid-season snapshot has been captured for last season.</p></div></div>
HTML;

        self::assertSame($expected, $noBaselineNoRows);
        self::assertSame($expected, $baselineNoRows);
        self::assertSame($expected, $rowsNoBaseline);
    }

    public function test_intensity_alpha_at_floor_midrange_and_clamp(): void
    {
        $plusOne = $this->renderOoCell(1);
        self::assertSame(<<<'HTML'
<td class="rating-cell rating-cell--up" style="--di: 0.06" sorttable_customkey="1">51 <span class="delta delta-up">(+1)</span></td>
HTML, $plusOne);

        $plusSeven = $this->renderOoCell(7);
        self::assertSame(<<<'HTML'
<td class="rating-cell rating-cell--up" style="--di: 0.09" sorttable_customkey="7">57 <span class="delta delta-up">(+7)</span></td>
HTML, $plusSeven);

        $plusFifteen = $this->renderOoCell(15);
        self::assertSame(<<<'HTML'
<td class="rating-cell rating-cell--up" style="--di: 0.2" sorttable_customkey="15">65 <span class="delta delta-up">(+15)</span></td>
HTML, $plusFifteen);

        $plusThirty = $this->renderOoCell(30);
        self::assertSame(<<<'HTML'
<td class="rating-cell rating-cell--up" style="--di: 0.4" sorttable_customkey="30">80 <span class="delta delta-up">(+30)</span></td>
HTML, $plusThirty);

        $minusFortyFive = $this->renderOoCell(-45);
        self::assertSame(<<<'HTML'
<td class="rating-cell rating-cell--down" style="--di: 0.4" sorttable_customkey="-45">5 <span class="delta delta-down">(-45)</span></td>
HTML, $minusFortyFive);

        $minusOne = $this->renderOoCell(-1);
        self::assertSame(<<<'HTML'
<td class="rating-cell rating-cell--down" style="--di: 0.06" sorttable_customkey="-1">49 <span class="delta delta-down">(-1)</span></td>
HTML, $minusOne);
    }

    public function test_null_and_zero_deltas_render_neutral_cells(): void
    {
        $real = $this->buildRowWithDeltas(1, $this->mixedDeltas(), 25, false, 'Test Team');
        $html = $this->view->render(2025, 'playoffs', [$real]);

        preg_match_all('#<td class="rating-cell[^"]*"[^>]*>.*?</td>#', $html, $matches);
        $zeroCell = $matches[0][5] ?? '';
        $nullCell = $matches[0][6] ?? '';

        self::assertSame(<<<'HTML'
<td class="rating-cell" sorttable_customkey="0">50</td>
HTML, $zeroCell);

        self::assertSame(<<<'HTML'
<td class="rating-cell" sorttable_customkey="0">55</td>
HTML, $nullCell);
    }

    public function test_status_filter_marks_only_the_current_option(): void
    {
        $all = $this->renderFilterBlock('');
        self::assertSame(<<<'HTML'
<div class="ratings-diff-filter"><label for="ratings-diff-status">Show: </label><select id="ratings-diff-status"><option value="" selected>All Players</option><option value="signed">Signed Players</option><option value="fa">Free Agents</option></select></div><script>document.getElementById("ratings-diff-status").addEventListener("change",function(){var u=new URLSearchParams(location.search);if(this.value)u.set("status",this.value);else u.delete("status");location.search=u;});</script>
HTML, $all);
        self::assertSame(1, substr_count($all, ' selected'));

        $signed = $this->renderFilterBlock('signed');
        self::assertSame(<<<'HTML'
<div class="ratings-diff-filter"><label for="ratings-diff-status">Show: </label><select id="ratings-diff-status"><option value="">All Players</option><option value="signed" selected>Signed Players</option><option value="fa">Free Agents</option></select></div><script>document.getElementById("ratings-diff-status").addEventListener("change",function(){var u=new URLSearchParams(location.search);if(this.value)u.set("status",this.value);else u.delete("status");location.search=u;});</script>
HTML, $signed);
        self::assertSame(1, substr_count($signed, ' selected'));

        $freeAgents = $this->renderFilterBlock('fa');
        self::assertSame(<<<'HTML'
<div class="ratings-diff-filter"><label for="ratings-diff-status">Show: </label><select id="ratings-diff-status"><option value="">All Players</option><option value="signed">Signed Players</option><option value="fa" selected>Free Agents</option></select></div><script>document.getElementById("ratings-diff-status").addEventListener("change",function(){var u=new URLSearchParams(location.search);if(this.value)u.set("status",this.value);else u.delete("status");location.search=u;});</script>
HTML, $freeAgents);
        self::assertSame(1, substr_count($freeAgents, ' selected'));

        $bogus = $this->renderFilterBlock('bogus');
        self::assertSame(<<<'HTML'
<div class="ratings-diff-filter"><label for="ratings-diff-status">Show: </label><select id="ratings-diff-status"><option value="">All Players</option><option value="signed">Signed Players</option><option value="fa">Free Agents</option></select></div><script>document.getElementById("ratings-diff-status").addEventListener("change",function(){var u=new URLSearchParams(location.search);if(this.value)u.set("status",this.value);else u.delete("status");location.search=u;});</script>
HTML, $bogus);
        self::assertSame(0, substr_count($bogus, ' selected'));
    }

    public function test_new_row_renders_blank_cells_for_missing_delta_and_null_age(): void
    {
        $new     = $this->buildRowWithDeltas(2, $this->newPlayerDeltas(), null, true, 'Rookie Team');
        $newHtml = $this->extractBodyRows($this->view->render(2025, 'playoffs', [$new]));

        self::assertSame(<<<'HTML'
<tbody><tr>
HTML
            . PlayerImageHelper::renderPlayerCell(2, 'Player 2')
            . TeamCellHelper::renderTeamCellOrFreeAgent(1, 'Rookie Team', 'FF0000', 'FFFFFF')
            . <<<'HTML'
<td></td><td>PG</td><td sorttable_customkey="-9999999"><span class="badge-new">NEW</span></td><td sorttable_customkey="-9999999"></td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td><td sorttable_customkey="-9999999">60</td></tr></tbody>
HTML, $newHtml);

        $real     = $this->buildRowWithDeltas(1, $this->mixedDeltas(), null, false, 'Test Team');
        $realHtml = $this->extractBodyRows($this->view->render(2025, 'playoffs', [$real]));

        self::assertSame(<<<'HTML'
<tbody><tr>
HTML
            . PlayerImageHelper::renderPlayerCell(1, 'Player 1')
            . TeamCellHelper::renderTeamCellOrFreeAgent(1, 'Test Team', 'FF0000', 'FFFFFF')
            . <<<'HTML'
<td></td><td>PG</td><td sorttable_customkey="45">45</td><td class="rating-cell rating-cell--up" style="--di: 0.2" sorttable_customkey="15">65 <span class="delta delta-up">(+15)</span></td><td class="rating-cell rating-cell--up" style="--di: 0.09" sorttable_customkey="7">57 <span class="delta delta-up">(+7)</span></td><td class="rating-cell rating-cell--down" style="--di: 0.4" sorttable_customkey="-45">5 <span class="delta delta-down">(-45)</span></td><td class="rating-cell rating-cell--up" style="--di: 0.06" sorttable_customkey="1">51 <span class="delta delta-up">(+1)</span></td><td class="rating-cell rating-cell--down" style="--di: 0.06" sorttable_customkey="-1">49 <span class="delta delta-down">(-1)</span></td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">55</td><td></td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td><td class="rating-cell" sorttable_customkey="0">50</td></tr></tbody>
HTML, $realHtml);
    }

    /**
     * @param array<string, RatingDelta> $deltas
     */
    private function buildRowWithDeltas(
        int $pid,
        array $deltas,
        ?int $age,
        bool $isNew,
        string $teamName,
    ): RatingRow {
        return new RatingRow(
            pid: $pid,
            name: 'Player ' . $pid,
            pos: 'PG',
            age: $age,
            teamid: 1,
            teamName: $teamName,
            teamColor1: 'FF0000',
            teamColor2: 'FFFFFF',
            deltas: $deltas,
            maxAbsDelta: $isNew ? 0 : 45,
            sumAbsDelta: 0,
            isNewPlayer: $isNew,
        );
    }

    /**
     * Rises, falls, zero, a null delta at index 6 and a missing entry at index 7.
     *
     * @return array<string, RatingDelta>
     */
    private function mixedDeltas(): array
    {
        $changes = [0 => 15, 1 => 7, 2 => -45, 3 => 1, 4 => -1, 5 => 0];
        $deltas = [];
        foreach (TrainingCampRatingsDiffService::RATED_FIELDS as $index => $field) {
            if ($index === 7) {
                continue;
            }
            $change = $changes[$index] ?? 0;
            $deltas[$field] = $index === 6
                ? new RatingDelta($field, null, 55, null)
                : new RatingDelta($field, 50, 50 + $change, $change);
        }

        return $deltas;
    }

    /**
     * Every field has no baseline; the entry at index 0 is missing.
     *
     * @return array<string, RatingDelta>
     */
    private function newPlayerDeltas(): array
    {
        $deltas = [];
        foreach (TrainingCampRatingsDiffService::RATED_FIELDS as $index => $field) {
            if ($index !== 0) {
                $deltas[$field] = new RatingDelta($field, null, 60, null);
            }
        }

        return $deltas;
    }

    private function renderOoCell(int $delta): string
    {
        $html = $this->view->render(2025, 'playoffs', [$this->buildRatingRowWithOoDelta(1, 'Player A', $delta)]);
        $found = preg_match_all('#<td class="rating-cell rating-cell--(?:up|down)"[^>]*>.*?</td>#', $html, $matches);
        self::assertSame(1, $found);

        return $matches[0][0] ?? '';
    }

    private function renderFilterBlock(string $filterStatus): string
    {
        $row  = $this->buildRowWithDeltas(1, $this->mixedDeltas(), 25, false, 'Test Team');
        $html = $this->view->render(2025, 'playoffs', [$row], $filterStatus);

        return $this->extractBetween($html, '<div class="ratings-diff-filter">', '</script>');
    }

    private function extractBodyRows(string $html): string
    {
        return $this->extractBetween($html, '<tbody>', '</tbody>');
    }

    private function extractBetween(string $html, string $open, string $close): string
    {
        $start = strpos($html, $open);
        $end   = strpos($html, $close);
        self::assertNotFalse($start);
        self::assertNotFalse($end);

        return substr($html, $start, $end + strlen($close) - $start);
    }
}
