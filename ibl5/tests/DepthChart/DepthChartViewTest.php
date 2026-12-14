<?php

declare(strict_types=1);

namespace Tests\DepthChart;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use DepthChart\DepthChartView;
use Player\PlayerImageHelper;

/**
 * Tests for DepthChartView
 */
class DepthChartViewTest extends TestCase
{
    private const PHOTO_URL_SHAPE = '/\A(?:\.\/images\/player\/[1-9][0-9]*\.jpg|data:image\/png;base64,[A-Za-z0-9+\/]+={0,2})\z/';

    private DepthChartView $view;

    private ?string $photoDir = null;

    protected function setUp(): void
    {
        $this->view = new DepthChartView(self::createStub(\League\LeagueContext::class), new \DepthChart\DepthChartService());
    }

    protected function tearDown(): void
    {
        PlayerImageHelper::usePhotoDirectory(null);

        if ($this->photoDir !== null) {
            $entries = scandir($this->photoDir);
            if ($entries !== false) {
                foreach ($entries as $name) {
                    if ($name !== '.' && $name !== '..') {
                        unlink($this->photoDir . $name);
                    }
                }
            }
            rmdir($this->photoDir);
            $this->photoDir = null;
        }

        parent::tearDown();
    }

    /**
     * Point PlayerImageHelper at a fresh temp directory, optionally holding
     * a photo file for the given pid. tearDown() removes the directory.
     */
    private function usePhotoDirectoryWith(int $pid, bool $photoFileExists): void
    {
        $this->photoDir = sys_get_temp_dir() . '/ibl-photo-dc-' . bin2hex(random_bytes(4)) . '/';
        mkdir($this->photoDir);
        if ($photoFileExists) {
            touch($this->photoDir . $pid . '.jpg');
        }
        PlayerImageHelper::usePhotoDirectory($this->photoDir);
    }

    /**
     * Build a minimal player array matching the PlayerRow type shape
     * with depth chart fields for testing.
     *
     * @return array<string, mixed>
     */
    private function buildTestPlayer(int $pid = 12345, string $name = 'Test Player', string $pos = 'PG'): array
    {
        return [
            'pid' => $pid,
            'name' => $name,
            'pos' => $pos,
            'injured' => 0,
            'stamina' => -5,
            'dc_pg_depth' => 1,
            'dc_sg_depth' => 0,
            'dc_sf_depth' => 0,
            'dc_pf_depth' => 0,
            'dc_c_depth' => 0,
            'dc_can_play_in_game' => 1,
            'dc_minutes' => 0,
            'dc_of' => 0,
            'dc_df' => 0,
            'dc_oi' => 0,
            'dc_di' => 0,
            'dc_bh' => 0,
            'quality_score' => 0.0,
        ];
    }

    // =====================================================================
    // Characterization tests — lock existing behavior before changes
    // =====================================================================

    public function testRenderFormHeaderOutputsFormAndTable(): void
    {
        ob_start();
        $this->view->renderFormHeader('Test Team', 1, ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('<form name="DepthChartEntry"', $output);
        $this->assertStringContainsString('method="post"', $output);
        $this->assertStringContainsString('modules.php?name=DepthChartEntry&amp;op=submit', $output);
        $this->assertStringContainsString('data-no-responsive', $output);
        $this->assertStringContainsString('depth-chart-table', $output);
        $this->assertStringContainsString('<th>Pos</th>', $output);
        $this->assertStringContainsString('<th>Player</th>', $output);
        $this->assertStringContainsString('<th>Active</th>', $output);
        $this->assertStringContainsString('<th>PG</th>', $output);
        $this->assertStringContainsString('<th>SG</th>', $output);
        $this->assertStringContainsString('<th>SF</th>', $output);
        $this->assertStringContainsString('<th>PF</th>', $output);
        $this->assertStringContainsString('<th>C</th>', $output);
    }

    public function testRenderPlayerRowOutputsCorrectFieldNames(): void
    {
        $player = $this->buildTestPlayer();

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('name="pg1"', $output);
        $this->assertStringContainsString('name="sg1"', $output);
        $this->assertStringContainsString('name="sf1"', $output);
        $this->assertStringContainsString('name="pf1"', $output);
        $this->assertStringContainsString('name="c1"', $output);
        $this->assertStringContainsString('name="canPlayInGame1"', $output);
        $this->assertStringContainsString('name="min1"', $output);
        // Role fields (OF, DF, OI, DI, BH) are no longer rendered
        $this->assertStringNotContainsString('name="OF1"', $output);
        $this->assertStringNotContainsString('name="DF1"', $output);
        $this->assertStringNotContainsString('name="OI1"', $output);
        $this->assertStringNotContainsString('name="DI1"', $output);
        $this->assertStringNotContainsString('name="BH1"', $output);
    }

    public function testRenderPlayerRowContainsHiddenFields(): void
    {
        $player = $this->buildTestPlayer(12345, 'Test Player');

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('name="pid1"', $output);
        $this->assertStringContainsString('value="12345"', $output);
        $this->assertStringContainsString('name="Injury1"', $output);
        $this->assertStringContainsString('name="Name1"', $output);
        $this->assertStringContainsString('data-pid="12345"', $output);
    }

    public function testRenderPlayerRowEmitsPhotoUrlWhenPhotoFileExists(): void
    {
        $this->usePhotoDirectoryWith(12345, true);

        ob_start();
        $this->view->renderPlayerRow($this->buildTestPlayer(12345), 1);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('data-photo-url="./images/player/12345.jpg"', $output);
    }

    public function testRenderPlayerRowEmitsPlaceholderPhotoUrlWithoutPhotoFile(): void
    {
        $this->usePhotoDirectoryWith(12345, false);

        ob_start();
        $this->view->renderPlayerRow($this->buildTestPlayer(12345), 1);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('data-photo-url="' . PlayerImageHelper::getImageUrl(0) . '"', $output);
        $this->assertStringNotContainsString('images/player/12345.jpg', $output);
    }

    #[DataProvider('photoFilePresenceProvider')]
    public function testRenderPlayerRowPhotoUrlMatchesThumbnailSrc(bool $photoFileExists): void
    {
        $this->usePhotoDirectoryWith(12345, $photoFileExists);

        ob_start();
        $this->view->renderPlayerRow($this->buildTestPlayer(12345), 1);
        $output = (string) ob_get_clean();

        $this->assertSame(1, preg_match('/data-photo-url="([^"]*)"/', $output, $attribute));
        $this->assertSame(1, preg_match('/<img src="([^"]*)" alt="" class="ibl-player-photo"/', $output, $thumbnail));
        $this->assertSame($thumbnail[1], $attribute[1]);
    }

    /**
     * @return array<string, array{bool}>
     */
    public static function photoFilePresenceProvider(): array
    {
        return [
            'photo file present' => [true],
            'photo file missing' => [false],
        ];
    }

    #[DataProvider('photoUrlShapeProvider')]
    public function testRenderPlayerRowPhotoUrlAttributeHasSafeShape(int $pid, bool $photoFileExists): void
    {
        $this->usePhotoDirectoryWith($pid, $photoFileExists);

        ob_start();
        $this->view->renderPlayerRow($this->buildTestPlayer($pid), 1);
        $output = (string) ob_get_clean();

        $this->assertSame(1, preg_match_all('/data-photo-url="([^"]*)"/', $output, $matches));
        $this->assertMatchesRegularExpression(self::PHOTO_URL_SHAPE, $matches[1][0]);

        if (!$photoFileExists) {
            $this->assertTrue(PlayerImageHelper::isPlaceholderUrl($matches[1][0]));
        }
    }

    /**
     * @return array<string, array{int, bool}>
     */
    public static function photoUrlShapeProvider(): array
    {
        return [
            'photo file present' => [12345, true],
            'photo file missing' => [12345, false],
            'zero pid' => [0, false],
            'negative pid' => [-7, false],
        ];
    }

    public function testPlaceholderDataUriContainsOnlyBase64Characters(): void
    {
        $constant = new \ReflectionClassConstant(PlayerImageHelper::class, 'PLACEHOLDER_DATA_URI');
        $value = $constant->getValue();

        $this->assertIsString($value);
        $this->assertMatchesRegularExpression('/\Adata:image\/png;base64,[A-Za-z0-9+\/]+={0,2}\z/', $value);
        $this->assertSame($value, PlayerImageHelper::getImageUrl(0));
    }

    public function testRenderPlayerRowEscapesPlayerName(): void
    {
        $player = $this->buildTestPlayer(99999, '<script>alert(1)</script>');

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        $this->assertStringNotContainsString('<script>alert(1)</script>', $output);
        $this->assertStringContainsString('&lt;script&gt;', $output);
    }

    public function testRenderPlayerRowMinutesIsNumberInput(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_minutes'] = 30;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        // Minutes is rendered as a <input type="number"> with a native stepper,
        // constrained to 0-40 (matching DepthChartProcessor::sanitizeMinutesValue).
        // The server sanitizer clamps the submitted value to the same range.
        $this->assertMatchesRegularExpression(
            '/<input type="number" name="min1"[^>]*value="30"[^>]*min="0"[^>]*max="40"[^>]*step="1"/',
            $output
        );
        // No <select> markup for the minutes field
        $this->assertDoesNotMatchRegularExpression('/<select[^>]*name="min1"/', $output);
    }

    public function testRenderPlayerRowActiveIsCheckbox(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_can_play_in_game'] = 1;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        // Active is rendered as a checkbox + sibling hidden input so the form
        // submits "0" when unchecked and "1" when checked.
        $this->assertMatchesRegularExpression(
            '/<input type="hidden" name="canPlayInGame1" value="0"/',
            $output
        );
        $this->assertMatchesRegularExpression(
            '/<input type="checkbox" name="canPlayInGame1" value="1"[^>]*class="dc-active-cb"[^>]*checked/',
            $output
        );
        // No <select> markup for the active field
        $this->assertDoesNotMatchRegularExpression('/<select[^>]*name="canPlayInGame1"/', $output);
    }

    public function testRenderPlayerRowActiveCheckboxNotCheckedWhenInactive(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_can_play_in_game'] = 0;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        // The checkbox should NOT have the "checked" attribute when inactive
        $this->assertDoesNotMatchRegularExpression(
            '/<input type="checkbox" name="canPlayInGame1"[^>]*checked/',
            $output
        );
    }

    public function testRenderPlayerRowEmitsJsbProductionAttribute(): void
    {
        // The data-jsb-production attribute exposes the inner sum of
        // FUN_0040af90's roster sort formula (verified at
        // jsb560_decompiled.c:5723-5728), pre-computed PHP-side from ibl_plr
        // stat columns. The lineup-preview JS reads this attribute and
        // applies the (dc_minutes + 100) × production multiplier to compute
        // the live JSB roster ordering used by FUN_004db520's bench-scan
        // fallback.
        $player = $this->buildTestPlayer();
        $player['stats_fgm'] = 100;   // total FGM (= 2pt + 3pt)
        $player['stats_3gm'] = 20;    // 3pt FGM
        $player['stats_ftm'] = 50;
        $player['stats_orb'] = 10;
        $player['stats_drb'] = 30;
        $player['stats_ast'] = 40;
        $player['stats_stl'] = 15;
        $player['stats_blk'] = 5;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        // Expected production = 2 × stats_fgm + stats_3gm + stats_ftm
        //                     + stats_orb + stats_drb + stats_ast
        //                     + stats_stl + stats_blk
        //                     = 200 + 20 + 50 + 10 + 30 + 40 + 15 + 5
        //                     = 370
        $this->assertStringContainsString('data-jsb-production="370"', $output);
    }

    public function testRenderPlayerRowJsbProductionDefaultsToZero(): void
    {
        // When stat fields are missing from the player array, computeJsbProduction
        // should default each one to 0 and emit data-jsb-production="0".
        $player = $this->buildTestPlayer();
        // (intentionally do not set any stats_* fields)

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('data-jsb-production="0"', $output);
    }

    public function testRenderPlayerRowEmitsQualityScoreAttribute(): void
    {
        $player = $this->buildTestPlayer();
        $player['quality_score'] = 12.34;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('data-quality-score="12.34"', $output);
    }

    public function testRenderPlayerRowQualityScoreDefaultsToZero(): void
    {
        $player = $this->buildTestPlayer();
        unset($player['quality_score']);

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('data-quality-score="0"', $output);
    }

    public function testMobileCardEmitsQualityScoreAttribute(): void
    {
        $player = $this->buildTestPlayer();
        $player['quality_score'] = 5.67;

        ob_start();
        $this->view->renderMobileView([$player], ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('data-quality-score="5.67"', $output);
    }

    // =====================================================================
    // Existing renderFormFooter tests
    // =====================================================================

    public function testRenderFormFooterIncludesResetButton(): void
    {
        ob_start();
        $this->view->renderFormFooter();
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('value="Reset"', $output);
        $this->assertStringContainsString('data-ibl-action="depth-chart-reset"', $output);
        $this->assertStringContainsString('value="Submit Depth Chart"', $output);
        $this->assertStringContainsString('depth-chart-reset-btn', $output);
        $this->assertStringContainsString('depth-chart-submit-btn', $output);
    }

    public function testRenderFormFooterIncludesResetScript(): void
    {
        // phpunit-hygiene-allow: the reset body is a JS file with no PHP seam to execute
        $source = (string) file_get_contents(__DIR__ . '/../../jslib/ui-actions.js');
        $start = strpos($source, "'depth-chart-reset': function");
        $end = strpos($source, "'player-search-reset': function");
        $this->assertIsInt($start);
        $this->assertIsInt($end);
        $output = substr($source, $start, $end - $start);

        $this->assertStringContainsString("'depth-chart-reset'", $output);
        $this->assertStringContainsString('document.forms[\'DepthChartEntry\']', $output);
        $this->assertStringContainsString('confirm(', $output);
        // Reset handles all three field types: selects (role slots), number
        // inputs (minutes), and checkboxes (canPlayInGame).
        $this->assertStringContainsString('getElementsByTagName(\'select\')', $output);
        $this->assertStringContainsString('input[type="number"][name^="min"]', $output);
        $this->assertStringContainsString('input[type="checkbox"][name^="canPlayInGame"]', $output);
    }

    public function testResetButtonIsButtonType(): void
    {
        ob_start();
        $this->view->renderFormFooter();
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('type="button" value="Reset"', $output);
    }

    public function testRadioButtonNotPresent(): void
    {
        ob_start();
        $this->view->renderFormFooter();
        $output = (string) ob_get_clean();

        $this->assertStringNotContainsString('Submit Depth Chart?', $output);
        $this->assertStringNotContainsString('type="radio"', $output);
    }

    public function testRenderFormFooterClosesTableButNotForm(): void
    {
        ob_start();
        $this->view->renderFormFooter();
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('</tbody>', $output);
        $this->assertStringContainsString('</table>', $output);
        // Form is now closed by renderMobileView() instead
        $this->assertStringNotContainsString('</form>', $output);
    }

    // =====================================================================
    // Mobile view tests
    // =====================================================================

    public function testPositionBadgeCarriesChipClasses(): void
    {
        $player = $this->buildTestPlayer();

        ob_start();
        $this->view->renderMobileView([$player], ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('<span class="ibl-chip ibl-chip--navy dc-card__pos-badge">', $output);
    }

    public function testRenderMobileViewContainsCardContainer(): void
    {
        $players = [$this->buildTestPlayer()];

        ob_start();
        $this->view->renderMobileView($players, ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('dc-mobile-cards', $output);
        $this->assertStringContainsString('</form>', $output);
    }

    public function testRenderMobileViewCardHasPhoto(): void
    {
        $this->photoDir = sys_get_temp_dir() . '/ibl-photo-dc-' . bin2hex(random_bytes(4)) . '/';
        mkdir($this->photoDir);
        touch($this->photoDir . '12345.jpg');
        PlayerImageHelper::usePhotoDirectory($this->photoDir);

        $players = [$this->buildTestPlayer(12345)];

        ob_start();
        $this->view->renderMobileView($players, ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('dc-card__photo', $output);
        $this->assertStringContainsString('images/player/', $output);
    }

    public function testRenderMobileViewAllInputsDisabled(): void
    {
        $players = [$this->buildTestPlayer()];

        ob_start();
        $this->view->renderMobileView($players, ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        // All selects should have the disabled attribute
        $selectCount = preg_match_all('/<select\b/', $output);
        $disabledSelectCount = preg_match_all('/<select[^>]+disabled/', $output);
        $this->assertGreaterThan(0, $selectCount);
        $this->assertSame($selectCount, $disabledSelectCount, 'All selects must have disabled attribute');

        // All hidden/checkbox/number inputs should have the disabled attribute
        // (excludes footer button/submit inputs which should NOT be disabled)
        $formInputCount = preg_match_all('/<input\s+type="(hidden|checkbox|number)"/', $output);
        $disabledFormInputCount = preg_match_all('/<input\s+type="(hidden|checkbox|number)"[^>]+disabled/', $output);
        $this->assertGreaterThan(0, $formInputCount);
        $this->assertSame($formInputCount, $disabledFormInputCount, 'All form inputs must have disabled attribute');
    }

    public function testRenderMobileViewFieldNamesMatchDesktop(): void
    {
        $players = [$this->buildTestPlayer()];

        ob_start();
        $this->view->renderMobileView($players, ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('name="pg1"', $output);
        $this->assertStringContainsString('name="sg1"', $output);
        $this->assertStringContainsString('name="sf1"', $output);
        $this->assertStringContainsString('name="pf1"', $output);
        $this->assertStringContainsString('name="c1"', $output);
        $this->assertStringContainsString('name="canPlayInGame1"', $output);
        $this->assertStringContainsString('name="min1"', $output);
        // Role fields (OF, DF, OI, DI, BH) are no longer rendered
        $this->assertStringNotContainsString('name="OF1"', $output);
        $this->assertStringNotContainsString('name="DF1"', $output);
        $this->assertStringNotContainsString('name="OI1"', $output);
        $this->assertStringNotContainsString('name="DI1"', $output);
        $this->assertStringNotContainsString('name="BH1"', $output);
    }

    public function testRenderMobileViewActiveCheckboxChecked(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_can_play_in_game'] = 1;

        ob_start();
        $this->view->renderMobileView([$player], ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertMatchesRegularExpression('/dc-card__active-cb[^>]*checked/', $output);
    }

    public function testRenderMobileViewActiveCheckboxUnchecked(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_can_play_in_game'] = 0;

        ob_start();
        $this->view->renderMobileView([$player], ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertDoesNotMatchRegularExpression('/dc-card__active-cb[^>]*checked/', $output);
    }

    public function testRenderMobileViewEscapesNames(): void
    {
        $player = $this->buildTestPlayer(99999, '<script>alert(1)</script>');

        ob_start();
        $this->view->renderMobileView([$player], ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertStringNotContainsString('<script>alert(1)</script>', $output);
        $this->assertStringContainsString('&lt;script&gt;', $output);
    }

    public function testRenderMobileViewHasGridContainers(): void
    {
        $players = [$this->buildTestPlayer()];

        ob_start();
        $this->view->renderMobileView($players, ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        // Single settings grid for 5 role slots (no separate pos-grid or divider)
        $this->assertStringContainsString('dc-card__settings-grid', $output);
        $this->assertStringNotContainsString('dc-card__pos-grid', $output);
        $this->assertStringNotContainsString('dc-card__divider', $output);
    }

    public function testRenderMobileViewHasSubmitAndResetButtons(): void
    {
        $players = [$this->buildTestPlayer()];

        ob_start();
        $this->view->renderMobileView($players, ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $this->assertStringContainsString('dc-mobile-cards__footer', $output);
        $this->assertStringContainsString('depth-chart-submit-btn', $output);
        $this->assertStringContainsString('depth-chart-reset-btn', $output);
    }

    public function testRenderMobileViewRendersStepperForEachRoleSlot(): void
    {
        // Two players × six steppers (five role slots + Min) = twelve pairs.
        $players = [$this->buildTestPlayer(1, 'Alice'), $this->buildTestPlayer(2, 'Bob')];

        ob_start();
        $this->view->renderMobileView($players, ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        $upCount = preg_match_all('/dc-card__stepper-arrow--up/', $output);
        $downCount = preg_match_all('/dc-card__stepper-arrow--down/', $output);

        $this->assertSame(12, $upCount, 'One up arrow per player per role slot and Min');
        $this->assertSame(12, $downCount, 'One down arrow per player per role slot and Min');
    }

    public function testRenderMobileViewStepperInitialLabelMatchesDcValue(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_pg_depth'] = 1; // PG depth → starter label "1st"
        $player['dc_sf_depth'] = 2; // SF depth → backup label "2nd"

        ob_start();
        $this->view->renderMobileView([$player], ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        // Initial labels are rendered server-side so stepper values are
        // correct before any JS runs. "No" is the unassigned label.
        $this->assertMatchesRegularExpression(
            '/dc-card__stepper-value[^>]*>1st</',
            $output,
            'PG slot with depth=1 should render initial label "1st"'
        );
        $this->assertMatchesRegularExpression(
            '/dc-card__stepper-value[^>]*>2nd</',
            $output,
            'SF slot with depth=2 should render initial label "2nd"'
        );
        $this->assertMatchesRegularExpression(
            '/dc-card__stepper-value[^>]*>No</',
            $output,
            'Unassigned slots should render the "No" label'
        );
    }

    public function testRenderMobileViewStepperButtonsHaveAriaLabels(): void
    {
        $player = $this->buildTestPlayer(99, 'Unique Player');

        ob_start();
        $this->view->renderMobileView([$player], ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        // aria-labels include direction + position + player name so screen
        // readers announce the action and its target.
        $this->assertStringContainsString('aria-label="Previous PG depth for Unique Player"', $output);
        $this->assertStringContainsString('aria-label="Next PG depth for Unique Player"', $output);
        $this->assertStringContainsString('aria-label="Previous C depth for Unique Player"', $output);
        $this->assertStringContainsString('aria-label="Next C depth for Unique Player"', $output);
    }

    public function testRenderMobileViewStepperButtonsAreTypeButton(): void
    {
        $players = [$this->buildTestPlayer()];

        ob_start();
        $this->view->renderMobileView($players, ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        // Every stepper arrow must be type="button" so tapping one never
        // submits the depth-chart form.
        $arrowMatches = preg_match_all('/<button[^>]*class="[^"]*dc-card__stepper-arrow[^"]*"[^>]*>/', $output);
        $typeButtonArrowMatches = preg_match_all(
            '/<button[^>]*type="button"[^>]*class="[^"]*dc-card__stepper-arrow[^"]*"[^>]*>/',
            $output
        );

        $this->assertGreaterThan(0, $arrowMatches);
        $this->assertSame($arrowMatches, $typeButtonArrowMatches);
    }

    public function testPositionDepthSelectsShowCorrectOptionLabels(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_sf_depth'] = 3;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        $expectedLabels = ['No', '1st', '2nd', '3rd', '4th', 'ok'];

        foreach (['pg', 'sg', 'sf', 'pf', 'c'] as $field) {
            preg_match('/<select name="' . $field . '1"[^>]*>(.*?)<\/select>/s', $output, $matches);
            $this->assertNotSame([], $matches, "Position depth select for {$field} not found");
            $selectHtml = $matches[1];

            foreach ($expectedLabels as $i => $label) {
                $this->assertMatchesRegularExpression(
                    '/value="' . $i . '"[^>]*>' . preg_quote($label, '/') . '<\/option>/',
                    $selectHtml,
                    "Position {$field}: option {$i} should have label '{$label}'"
                );
            }
        }
    }

    public function testPositionDepthSelectsHaveSixOptions(): void
    {
        $player = $this->buildTestPlayer();

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        preg_match('/<select name="pg1"[^>]*>(.*?)<\/select>/s', $output, $matches);
        $this->assertNotSame([], $matches);
        $optionCount = substr_count($matches[1], '<option');
        $this->assertSame(6, $optionCount, 'Position depth should have exactly 6 options (No/1st/2nd/3rd/4th/ok)');
    }

    public function testPositionDepthSelectPreselectsCorrectValue(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_sf_depth'] = 1;
        $player['dc_pg_depth'] = 0;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        preg_match('/<select name="sf1"[^>]*>(.*?)<\/select>/s', $output, $matches);
        $this->assertNotSame([], $matches);
        $this->assertMatchesRegularExpression('/value="1" SELECTED[^>]*>1st<\/option>/', $matches[1]);

        preg_match('/<select name="pg1"[^>]*>(.*?)<\/select>/s', $output, $matches);
        $this->assertNotSame([], $matches);
        $this->assertMatchesRegularExpression('/value="0" SELECTED[^>]*>No<\/option>/', $matches[1]);
    }

    // =====================================================================
    // Depth-value clamping (shared clampDepthValue, 0..5)
    // =====================================================================

    public function testDepthValueClampsNegativeToZero(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_pg_depth'] = -1;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        preg_match('/<select name="pg1"[^>]*>(.*?)<\/select>/s', $output, $matches);
        $this->assertNotSame([], $matches);
        $this->assertMatchesRegularExpression('/value="0" SELECTED[^>]*>No<\/option>/', $matches[1]);
    }

    public function testDepthValueClampsAboveFiveToFive(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_sg_depth'] = 6;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        preg_match('/<select name="sg1"[^>]*>(.*?)<\/select>/s', $output, $matches);
        $this->assertNotSame([], $matches);
        $this->assertMatchesRegularExpression('/value="5" SELECTED[^>]*>ok<\/option>/', $matches[1]);
    }

    public function testDepthValuePassesValidRangeThrough(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_sf_depth'] = 3;
        $player['dc_c_depth'] = 5;

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        preg_match('/<select name="sf1"[^>]*>(.*?)<\/select>/s', $output, $matches);
        $this->assertNotSame([], $matches);
        $this->assertMatchesRegularExpression('/value="3" SELECTED[^>]*>3rd<\/option>/', $matches[1]);

        preg_match('/<select name="c1"[^>]*>(.*?)<\/select>/s', $output, $matches);
        $this->assertNotSame([], $matches);
        $this->assertMatchesRegularExpression('/value="5" SELECTED[^>]*>ok<\/option>/', $matches[1]);
    }

    public function testMobileDepthValueClampsAboveFiveToFive(): void
    {
        $player = $this->buildTestPlayer();
        $player['dc_sg_depth'] = 6;

        ob_start();
        $this->view->renderMobileView([$player], ['PG', 'SG', 'SF', 'PF', 'C']);
        $output = (string) ob_get_clean();

        // Mobile card uses the same clamp before indexing the depth label and
        // rendering the (disabled) select.
        preg_match('/<select name="sg1"[^>]*>(.*?)<\/select>/s', $output, $matches);
        $this->assertNotSame([], $matches);
        $this->assertMatchesRegularExpression('/value="5" SELECTED[^>]*>ok<\/option>/', $matches[1]);
    }

    public function testHostilePlayerNameEscapedExactlyOnceNextToThumbnail(): void
    {
        $player = $this->buildTestPlayer(77, 'O\'Neal <xss>&"q"');

        ob_start();
        $this->view->renderPlayerRow($player, 1);
        $output = (string) ob_get_clean();

        $this->assertMatchesRegularExpression(
            '#<a href="\./modules\.php\?name=Player&amp;pa=showpage&amp;pid=77"><img src="[^"]*" alt="" class="ibl-player-photo"[^>]*>O&apos;Neal &lt;xss&gt;&amp;&quot;q&quot;</a>#',
            $output
        );
        $this->assertStringNotContainsString('&amp;lt;', $output);
    }

    private function capture(\Closure $render): string
    {
        ob_start();
        try {
            $render();
        } finally {
            $output = ob_get_clean();
        }

        return (string) $output;
    }

    private function viewWithImagesPath(): DepthChartView
    {
        $context = self::createStub(\League\LeagueContext::class);
        $context->method('getConfig')->willReturn(['images_path' => 'img-fixture/']);

        return new DepthChartView($context, new \DepthChart\DepthChartService());
    }

    public function testExactMarkupForTeamLogo(): void
    {
        $view = $this->viewWithImagesPath();

        $html = $this->capture(static fn () => $view->renderTeamLogo(17));

        self::assertSame(<<<'HTML'
<div class="depth-chart-logo"><img src="./img-fixture/logo/17.jpg" alt="Team Logo"></div>
HTML, $html);
    }

    public function testExactMarkupForEveryPublicRenderMethod(): void
    {
        $first = array_merge($this->buildTestPlayer(101, 'Alpha Guard', 'PG'), [
            'injured' => 6, 'quality_score' => 7.5, 'dc_pg_depth' => 1, 'dc_sg_depth' => 2,
            'dc_sf_depth' => 3, 'dc_pf_depth' => 4, 'dc_c_depth' => 5, 'dc_can_play_in_game' => 1,
            'dc_minutes' => 31, 'stats_fgm' => 50, 'stats_3gm' => 7,
        ]);
        $second = array_merge($this->buildTestPlayer(202, 'Bravo Center', 'C'), [
            'injured' => 9, 'quality_score' => 3.25, 'dc_pg_depth' => 5, 'dc_sg_depth' => 4,
            'dc_sf_depth' => 2, 'dc_pf_depth' => 3, 'dc_c_depth' => 1, 'dc_can_play_in_game' => 0,
            'dc_minutes' => 18, 'stats_ftm' => 11, 'stats_orb' => 2,
        ]);
        $slots = ['PG', 'SG', 'SF', 'PF', 'C'];
        $options = [
            ['id' => 41, 'label' => 'Opening Night', 'isActive' => true],
            ['id' => 42, 'label' => 'Playoff Run', 'isActive' => false],
        ];

        $html = $this->capture(fn () => $this->view->renderPositionDepthOptions(3));
        self::assertSame(<<<'HTML'
<option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3" SELECTED>3rd</option><option value="4">4th</option><option value="5">ok</option>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderHelpSection());
        self::assertSame(<<<'HTML'
<details class="dc-help-section">
<summary>How Depth Charts Work</summary>
<div class="dc-help-section__content">
<ol>
<li>Each row in the table is one of your players.</li>
<li>The five columns &ndash; <strong>PG SG SF PF C</strong> &ndash; are the five lineup slots you fill.</li>
<li>For each slot, set the player&rsquo;s depth priority:</li>
</ol>
<table class="ibl-data-table dc-help-table">
<thead><tr><th>Option</th><th>Meaning</th></tr></thead>
<tbody>
<tr><td><strong>1st</strong></td><td>Starter (highest lineup priority)</td></tr>
<tr><td><strong>2nd</strong></td><td>First backup</td></tr>
<tr><td><strong>3rd</strong></td><td>Second backup</td></tr>
<tr><td><strong>4th</strong></td><td>Third backup</td></tr>
<tr><td><strong>ok</strong></td><td>Emergency depth</td></tr>
<tr><td><strong>No</strong></td><td>Not assigned to this position</td></tr>
</tbody>
</table>
<p><strong>To set your lineup:</strong></p>
<ol>
<li>Set <strong>one</strong> player to <strong>1st</strong> for each position.</li>
<li>Set <strong>2nd</strong> for players you want to sub in first.</li>
<li>Set <strong>3rd</strong>/<strong>4th</strong> for deeper backups.</li>
<li>A player can back up multiple positions (e.g. 2nd at PG and 3rd at SG).</li>
<li>Set <strong>Min</strong> to control how long each player is on the floor.</li>
<li>Starters usually want 30&ndash;40; bench players want lower numbers.</li>
</ol>
<p><strong>Projected Lineup:</strong><br></p>
<p>If a name appears in <em>italic gray</em>, it means you didn&rsquo;t assign
enough players to that slot, so the sim is falling back on a backup automatically.
<br>Add a <strong>2nd</strong> or <strong>3rd</strong> to the player you actually want there.</p>
<p><strong>Note:</strong> a starter (1st) only plays their <strong>one</strong> slot &ndash;
starters are locked to that slot and removed from every other slot&rsquo;s
ladder. If you want one backup to cover multiple slots, set <strong>2nd</strong> or
<strong>3rd</strong> on them in several columns and leave <strong>1st</strong> off &mdash;
then they&rsquo;ll appear as a backup in each slot&rsquo;s ladder.</p>
<p>The sim fills slots in order <strong>PG &rarr; SG &rarr; SF &rarr; PF &rarr; C</strong>,
so if two slots both have a viable <strong>1st</strong> pick that includes the same player,
the earlier slot in that order claims them.</p>
</div>
</details>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderLineupPreview());
        self::assertSame(<<<'HTML'
<div id="dc-lineup-preview" class="dc-lineup-preview"></div>
HTML, $html);

        $raw = $this->capture(fn () => $this->view->renderFormHeader('Alpha Team', 4, $slots));
        $html = (string) preg_replace('/name="_csrf_token" value="[^"]+"/', 'name="_csrf_token" value="CSRF"', $raw, -1, $count);
        self::assertSame(1, $count);
        self::assertSame(<<<'HTML'
<form name="DepthChartEntry" method="post" action="modules.php?name=DepthChartEntry&amp;op=submit" class="depth-chart-form">
            <input type="hidden" name="_csrf_token" value="CSRF">
            <input type="hidden" name="Team_Name" value="Alpha Team">
            <input type="hidden" name="loaded_dc_id" id="loaded_dc_id" value="0"><div class="text-center"><table class="depth-chart-table ibl-data-table" data-no-responsive>
            <thead>
                <tr>
                    <th>Pos</th>
                    <th>Player</th>
                    <th>Active</th><th>PG</th><th>SG</th><th>SF</th><th>PF</th><th>C</th>              <th>Min</th>
                </tr>
            </thead>
            <tbody>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderPlayerRow($first, 2));
        self::assertSame(<<<'HTML'
<tr data-pid="101" data-pos="PG" data-jsb-production="107" data-quality-score="7.5" data-photo-url="
HTML . PlayerImageHelper::getImageUrl(101) . <<<'HTML'
"><td>PG</td><td class="ibl-player-cell"><input type="hidden" name="pid2" value="101"><input type="hidden" name="Injury2" value="6"><input type="hidden" name="Name2" value="Alpha Guard"><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=101">
HTML . PlayerImageHelper::renderThumbnail(101) . <<<'HTML'
Alpha Guard</a></td><td class="dc-active-cell"><input type="hidden" name="canPlayInGame2" value="0"><input type="checkbox" name="canPlayInGame2" value="1" class="dc-active-cb" checked aria-label="Active status for Alpha Guard"></td><td><select name="pg2" aria-label="PG depth for Alpha Guard"><option value="0">No</option><option value="1" SELECTED>1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="sg2" aria-label="SG depth for Alpha Guard"><option value="0">No</option><option value="1">1st</option><option value="2" SELECTED>2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="sf2" aria-label="SF depth for Alpha Guard"><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3" SELECTED>3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="pf2" aria-label="PF depth for Alpha Guard"><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4" SELECTED>4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="c2" aria-label="C depth for Alpha Guard"><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5" SELECTED>ok</option></select><span class="dc-score-debug"></span></td><td class="dc-minutes-cell"><input type="number" name="min2" value="31" min="0" max="40" step="1" class="dc-minutes-input" aria-label="Minutes for Alpha Guard"></td></tr>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderFormFooter());
        self::assertSame(<<<'HTML'
</tbody>
            <tfoot>
                <tr>
                    <td colspan="9" class="depth-chart-buttons">
                        <input type="button" value="Reset" data-ibl-action="depth-chart-reset" class="depth-chart-reset-btn">
                        <input type="submit" value="Submit Depth Chart" class="depth-chart-submit-btn">
                    </td>
                </tr>
            </tfoot>
        </table></div>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderSavedDepthChartDropdown($options, 'Live Lineup'));
        self::assertSame(<<<'HTML'
<div class="saved-dc-dropdown-container"><label for="saved-dc-select" class="saved-dc-label">Load Saved Depth Chart:</label><div class="saved-dc-select-wrapper"><select id="saved-dc-select" class="saved-dc-select"><option value="0">Live Lineup</option><option value="41">Opening Night</option><option value="42">Playoff Run</option></select><button type="button" id="saved-dc-rename-btn" class="saved-dc-rename-btn hidden" title="Rename selected depth chart">&#9998;</button></div><div id="saved-dc-loading" class="saved-dc-loading hidden">Loading...</div></div>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderMobileView([$first, $second], $slots));
        self::assertSame(<<<'HTML'
<div class="dc-mobile-cards" id="dc-mobile-cards" aria-hidden="true"><div class="dc-card" data-pid="101" data-pos="PG" data-jsb-production="107" data-quality-score="7.5"><div class="dc-card__header"><img class="dc-card__photo" src="
HTML . PlayerImageHelper::getImageUrl(101) . <<<'HTML'
" alt="" width="48" height="48" loading="lazy"><span class="ibl-chip ibl-chip--navy dc-card__pos-badge">PG</span><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=101" class="dc-card__name">Alpha Guard</a><input type="hidden" name="pid1" value="101" disabled><input type="hidden" name="Injury1" value="6" disabled><input type="hidden" name="Name1" value="Alpha Guard" disabled><input type="hidden" name="canPlayInGame1" value="0" disabled><input type="checkbox" name="canPlayInGame1" value="1" class="dc-card__active-cb" checked aria-label="Active status for Alpha Guard" disabled></div><div class="dc-card__body"><div class="dc-card__settings-grid"><div class="dc-card__field"><span class="dc-card__field-label">PG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PG depth for Alpha Guard"></button><span class="dc-card__stepper-value" aria-live="polite">1st</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PG depth for Alpha Guard"></button></div><select name="pg1" class="dc-card__field-select" aria-label="PG depth for Alpha Guard" disabled><option value="0">No</option><option value="1" SELECTED>1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SG depth for Alpha Guard"></button><span class="dc-card__stepper-value" aria-live="polite">2nd</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SG depth for Alpha Guard"></button></div><select name="sg1" class="dc-card__field-select" aria-label="SG depth for Alpha Guard" disabled><option value="0">No</option><option value="1">1st</option><option value="2" SELECTED>2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SF depth for Alpha Guard"></button><span class="dc-card__stepper-value" aria-live="polite">3rd</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SF depth for Alpha Guard"></button></div><select name="sf1" class="dc-card__field-select" aria-label="SF depth for Alpha Guard" disabled><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3" SELECTED>3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">PF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PF depth for Alpha Guard"></button><span class="dc-card__stepper-value" aria-live="polite">4th</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PF depth for Alpha Guard"></button></div><select name="pf1" class="dc-card__field-select" aria-label="PF depth for Alpha Guard" disabled><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4" SELECTED>4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">C</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous C depth for Alpha Guard"></button><span class="dc-card__stepper-value" aria-live="polite">ok</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next C depth for Alpha Guard"></button></div><select name="c1" class="dc-card__field-select" aria-label="C depth for Alpha Guard" disabled><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5" SELECTED>ok</option></select></div><div class="dc-card__field dc-card__field--min"><span class="dc-card__field-label">Min</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Increase Minutes for Alpha Guard"></button><input type="number" name="min1" value="31" min="0" max="40" step="1" class="dc-minutes-input dc-card__stepper-input" aria-label="Minutes for Alpha Guard" disabled><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Decrease Minutes for Alpha Guard"></button></div></div></div></div></div><div class="dc-card" data-pid="202" data-pos="C" data-jsb-production="13" data-quality-score="3.25"><div class="dc-card__header"><img class="dc-card__photo" src="
HTML . PlayerImageHelper::getImageUrl(202) . <<<'HTML'
" alt="" width="48" height="48" loading="lazy"><span class="ibl-chip ibl-chip--navy dc-card__pos-badge">C</span><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=202" class="dc-card__name">Bravo Center</a><input type="hidden" name="pid2" value="202" disabled><input type="hidden" name="Injury2" value="9" disabled><input type="hidden" name="Name2" value="Bravo Center" disabled><input type="hidden" name="canPlayInGame2" value="0" disabled><input type="checkbox" name="canPlayInGame2" value="1" class="dc-card__active-cb" aria-label="Active status for Bravo Center" disabled></div><div class="dc-card__body"><div class="dc-card__settings-grid"><div class="dc-card__field"><span class="dc-card__field-label">PG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PG depth for Bravo Center"></button><span class="dc-card__stepper-value" aria-live="polite">ok</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PG depth for Bravo Center"></button></div><select name="pg2" class="dc-card__field-select" aria-label="PG depth for Bravo Center" disabled><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5" SELECTED>ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SG depth for Bravo Center"></button><span class="dc-card__stepper-value" aria-live="polite">4th</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SG depth for Bravo Center"></button></div><select name="sg2" class="dc-card__field-select" aria-label="SG depth for Bravo Center" disabled><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4" SELECTED>4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SF depth for Bravo Center"></button><span class="dc-card__stepper-value" aria-live="polite">2nd</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SF depth for Bravo Center"></button></div><select name="sf2" class="dc-card__field-select" aria-label="SF depth for Bravo Center" disabled><option value="0">No</option><option value="1">1st</option><option value="2" SELECTED>2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">PF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PF depth for Bravo Center"></button><span class="dc-card__stepper-value" aria-live="polite">3rd</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PF depth for Bravo Center"></button></div><select name="pf2" class="dc-card__field-select" aria-label="PF depth for Bravo Center" disabled><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3" SELECTED>3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">C</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous C depth for Bravo Center"></button><span class="dc-card__stepper-value" aria-live="polite">1st</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next C depth for Bravo Center"></button></div><select name="c2" class="dc-card__field-select" aria-label="C depth for Bravo Center" disabled><option value="0">No</option><option value="1" SELECTED>1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field dc-card__field--min"><span class="dc-card__field-label">Min</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Increase Minutes for Bravo Center"></button><input type="number" name="min2" value="18" min="0" max="40" step="1" class="dc-minutes-input dc-card__stepper-input" aria-label="Minutes for Bravo Center" disabled><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Decrease Minutes for Bravo Center"></button></div></div></div></div></div><div class="dc-mobile-cards__footer">
            <input type="button" value="Reset" data-ibl-action="depth-chart-reset" class="depth-chart-reset-btn">
            <input type="submit" value="Submit Depth Chart" class="depth-chart-submit-btn">
        </div></div></form>
HTML, $html);
    }

    public function testExactMarkupForEmptyAndNullInputs(): void
    {
        $optionalKeys = array_flip([
            'injured', 'quality_score', 'dc_pg_depth', 'dc_sg_depth', 'dc_sf_depth',
            'dc_pf_depth', 'dc_c_depth', 'dc_can_play_in_game', 'dc_minutes',
        ]);
        $sparse = array_diff_key($this->buildTestPlayer(303, 'Sparse Wing', 'SF'), $optionalKeys);
        $nulls = array_merge($this->buildTestPlayer(404, 'Null Forward', 'PF'), array_fill_keys(array_keys($optionalKeys), null));

        $html = $this->capture(fn () => $this->view->renderSavedDepthChartDropdown([], 'Only Live'));
        self::assertSame(<<<'HTML'
<div class="saved-dc-dropdown-container"><label for="saved-dc-select" class="saved-dc-label">Load Saved Depth Chart:</label><div class="saved-dc-select-wrapper"><select id="saved-dc-select" class="saved-dc-select"><option value="0">Only Live</option></select><button type="button" id="saved-dc-rename-btn" class="saved-dc-rename-btn hidden" title="Rename selected depth chart">&#9998;</button></div><div id="saved-dc-loading" class="saved-dc-loading hidden">Loading...</div></div>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderMobileView([], []));
        self::assertSame(<<<'HTML'
<div class="dc-mobile-cards" id="dc-mobile-cards" aria-hidden="true"><div class="dc-mobile-cards__footer">
            <input type="button" value="Reset" data-ibl-action="depth-chart-reset" class="depth-chart-reset-btn">
            <input type="submit" value="Submit Depth Chart" class="depth-chart-submit-btn">
        </div></div></form>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderPlayerRow($sparse, 3));
        self::assertSame(<<<'HTML'
<tr data-pid="303" data-pos="SF" data-jsb-production="0" data-quality-score="0" data-photo-url="
HTML . PlayerImageHelper::getImageUrl(303) . <<<'HTML'
"><td>SF</td><td class="ibl-player-cell"><input type="hidden" name="pid3" value="303"><input type="hidden" name="Injury3" value="0"><input type="hidden" name="Name3" value="Sparse Wing"><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=303">
HTML . PlayerImageHelper::renderThumbnail(303) . <<<'HTML'
Sparse Wing</a></td><td class="dc-active-cell"><input type="hidden" name="canPlayInGame3" value="0"><input type="checkbox" name="canPlayInGame3" value="1" class="dc-active-cb" aria-label="Active status for Sparse Wing"></td><td><select name="pg3" aria-label="PG depth for Sparse Wing"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="sg3" aria-label="SG depth for Sparse Wing"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="sf3" aria-label="SF depth for Sparse Wing"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="pf3" aria-label="PF depth for Sparse Wing"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="c3" aria-label="C depth for Sparse Wing"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td class="dc-minutes-cell"><input type="number" name="min3" value="0" min="0" max="40" step="1" class="dc-minutes-input" aria-label="Minutes for Sparse Wing"></td></tr>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderPlayerRow($nulls, 4));
        self::assertSame(<<<'HTML'
<tr data-pid="404" data-pos="PF" data-jsb-production="0" data-quality-score="0" data-photo-url="
HTML . PlayerImageHelper::getImageUrl(404) . <<<'HTML'
"><td>PF</td><td class="ibl-player-cell"><input type="hidden" name="pid4" value="404"><input type="hidden" name="Injury4" value="0"><input type="hidden" name="Name4" value="Null Forward"><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=404">
HTML . PlayerImageHelper::renderThumbnail(404) . <<<'HTML'
Null Forward</a></td><td class="dc-active-cell"><input type="hidden" name="canPlayInGame4" value="0"><input type="checkbox" name="canPlayInGame4" value="1" class="dc-active-cb" aria-label="Active status for Null Forward"></td><td><select name="pg4" aria-label="PG depth for Null Forward"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="sg4" aria-label="SG depth for Null Forward"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="sf4" aria-label="SF depth for Null Forward"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="pf4" aria-label="PF depth for Null Forward"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="c4" aria-label="C depth for Null Forward"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td class="dc-minutes-cell"><input type="number" name="min4" value="0" min="0" max="40" step="1" class="dc-minutes-input" aria-label="Minutes for Null Forward"></td></tr>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderMobileView([$sparse, $nulls], []));
        self::assertSame(<<<'HTML'
<div class="dc-mobile-cards" id="dc-mobile-cards" aria-hidden="true"><div class="dc-card" data-pid="303" data-pos="SF" data-jsb-production="0" data-quality-score="0"><div class="dc-card__header"><img class="dc-card__photo" src="
HTML . PlayerImageHelper::getImageUrl(303) . <<<'HTML'
" alt="" width="48" height="48" loading="lazy"><span class="ibl-chip ibl-chip--navy dc-card__pos-badge">SF</span><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=303" class="dc-card__name">Sparse Wing</a><input type="hidden" name="pid1" value="303" disabled><input type="hidden" name="Injury1" value="0" disabled><input type="hidden" name="Name1" value="Sparse Wing" disabled><input type="hidden" name="canPlayInGame1" value="0" disabled><input type="checkbox" name="canPlayInGame1" value="1" class="dc-card__active-cb" aria-label="Active status for Sparse Wing" disabled></div><div class="dc-card__body"><div class="dc-card__settings-grid"><div class="dc-card__field"><span class="dc-card__field-label">PG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PG depth for Sparse Wing"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PG depth for Sparse Wing"></button></div><select name="pg1" class="dc-card__field-select" aria-label="PG depth for Sparse Wing" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SG depth for Sparse Wing"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SG depth for Sparse Wing"></button></div><select name="sg1" class="dc-card__field-select" aria-label="SG depth for Sparse Wing" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SF depth for Sparse Wing"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SF depth for Sparse Wing"></button></div><select name="sf1" class="dc-card__field-select" aria-label="SF depth for Sparse Wing" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">PF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PF depth for Sparse Wing"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PF depth for Sparse Wing"></button></div><select name="pf1" class="dc-card__field-select" aria-label="PF depth for Sparse Wing" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">C</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous C depth for Sparse Wing"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next C depth for Sparse Wing"></button></div><select name="c1" class="dc-card__field-select" aria-label="C depth for Sparse Wing" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field dc-card__field--min"><span class="dc-card__field-label">Min</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Increase Minutes for Sparse Wing"></button><input type="number" name="min1" value="0" min="0" max="40" step="1" class="dc-minutes-input dc-card__stepper-input" aria-label="Minutes for Sparse Wing" disabled><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Decrease Minutes for Sparse Wing"></button></div></div></div></div></div><div class="dc-card" data-pid="404" data-pos="PF" data-jsb-production="0" data-quality-score="0"><div class="dc-card__header"><img class="dc-card__photo" src="
HTML . PlayerImageHelper::getImageUrl(404) . <<<'HTML'
" alt="" width="48" height="48" loading="lazy"><span class="ibl-chip ibl-chip--navy dc-card__pos-badge">PF</span><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=404" class="dc-card__name">Null Forward</a><input type="hidden" name="pid2" value="404" disabled><input type="hidden" name="Injury2" value="0" disabled><input type="hidden" name="Name2" value="Null Forward" disabled><input type="hidden" name="canPlayInGame2" value="0" disabled><input type="checkbox" name="canPlayInGame2" value="1" class="dc-card__active-cb" aria-label="Active status for Null Forward" disabled></div><div class="dc-card__body"><div class="dc-card__settings-grid"><div class="dc-card__field"><span class="dc-card__field-label">PG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PG depth for Null Forward"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PG depth for Null Forward"></button></div><select name="pg2" class="dc-card__field-select" aria-label="PG depth for Null Forward" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SG depth for Null Forward"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SG depth for Null Forward"></button></div><select name="sg2" class="dc-card__field-select" aria-label="SG depth for Null Forward" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SF depth for Null Forward"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SF depth for Null Forward"></button></div><select name="sf2" class="dc-card__field-select" aria-label="SF depth for Null Forward" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">PF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PF depth for Null Forward"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PF depth for Null Forward"></button></div><select name="pf2" class="dc-card__field-select" aria-label="PF depth for Null Forward" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">C</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous C depth for Null Forward"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next C depth for Null Forward"></button></div><select name="c2" class="dc-card__field-select" aria-label="C depth for Null Forward" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field dc-card__field--min"><span class="dc-card__field-label">Min</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Increase Minutes for Null Forward"></button><input type="number" name="min2" value="0" min="0" max="40" step="1" class="dc-minutes-input dc-card__stepper-input" aria-label="Minutes for Null Forward" disabled><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Decrease Minutes for Null Forward"></button></div></div></div></div></div><div class="dc-mobile-cards__footer">
            <input type="button" value="Reset" data-ibl-action="depth-chart-reset" class="depth-chart-reset-btn">
            <input type="submit" value="Submit Depth Chart" class="depth-chart-submit-btn">
        </div></div></form>
HTML, $html);
    }

    public function testExactMarkupForAlternateBranchValues(): void
    {
        $edge = array_merge($this->buildTestPlayer(505, 'Edge Guard', 'SG'), [
            'injured' => 1, 'quality_score' => 1.5, 'dc_pg_depth' => -2, 'dc_sg_depth' => 9,
            'dc_sf_depth' => null, 'dc_pf_depth' => 3, 'dc_c_depth' => 5, 'dc_can_play_in_game' => 0,
            'dc_minutes' => 40,
        ]);

        $html = $this->capture(fn () => $this->view->renderPositionDepthOptions(0));
        self::assertSame(<<<'HTML'
<option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderPositionDepthOptions(5));
        self::assertSame(<<<'HTML'
<option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5" SELECTED>ok</option>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderPlayerRow($edge, 5));
        self::assertSame(<<<'HTML'
<tr data-pid="505" data-pos="SG" data-jsb-production="0" data-quality-score="1.5" data-photo-url="
HTML . PlayerImageHelper::getImageUrl(505) . <<<'HTML'
"><td>SG</td><td class="ibl-player-cell"><input type="hidden" name="pid5" value="505"><input type="hidden" name="Injury5" value="1"><input type="hidden" name="Name5" value="Edge Guard"><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=505">
HTML . PlayerImageHelper::renderThumbnail(505) . <<<'HTML'
Edge Guard</a></td><td class="dc-active-cell"><input type="hidden" name="canPlayInGame5" value="0"><input type="checkbox" name="canPlayInGame5" value="1" class="dc-active-cb" aria-label="Active status for Edge Guard"></td><td><select name="pg5" aria-label="PG depth for Edge Guard"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="sg5" aria-label="SG depth for Edge Guard"><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5" SELECTED>ok</option></select><span class="dc-score-debug"></span></td><td><select name="sf5" aria-label="SF depth for Edge Guard"><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="pf5" aria-label="PF depth for Edge Guard"><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3" SELECTED>3rd</option><option value="4">4th</option><option value="5">ok</option></select><span class="dc-score-debug"></span></td><td><select name="c5" aria-label="C depth for Edge Guard"><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5" SELECTED>ok</option></select><span class="dc-score-debug"></span></td><td class="dc-minutes-cell"><input type="number" name="min5" value="40" min="0" max="40" step="1" class="dc-minutes-input" aria-label="Minutes for Edge Guard"></td></tr>
HTML, $html);

        $html = $this->capture(fn () => $this->view->renderMobileView([$edge], []));
        self::assertSame(<<<'HTML'
<div class="dc-mobile-cards" id="dc-mobile-cards" aria-hidden="true"><div class="dc-card" data-pid="505" data-pos="SG" data-jsb-production="0" data-quality-score="1.5"><div class="dc-card__header"><img class="dc-card__photo" src="
HTML . PlayerImageHelper::getImageUrl(505) . <<<'HTML'
" alt="" width="48" height="48" loading="lazy"><span class="ibl-chip ibl-chip--navy dc-card__pos-badge">SG</span><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=505" class="dc-card__name">Edge Guard</a><input type="hidden" name="pid1" value="505" disabled><input type="hidden" name="Injury1" value="1" disabled><input type="hidden" name="Name1" value="Edge Guard" disabled><input type="hidden" name="canPlayInGame1" value="0" disabled><input type="checkbox" name="canPlayInGame1" value="1" class="dc-card__active-cb" aria-label="Active status for Edge Guard" disabled></div><div class="dc-card__body"><div class="dc-card__settings-grid"><div class="dc-card__field"><span class="dc-card__field-label">PG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PG depth for Edge Guard"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PG depth for Edge Guard"></button></div><select name="pg1" class="dc-card__field-select" aria-label="PG depth for Edge Guard" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SG</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SG depth for Edge Guard"></button><span class="dc-card__stepper-value" aria-live="polite">ok</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SG depth for Edge Guard"></button></div><select name="sg1" class="dc-card__field-select" aria-label="SG depth for Edge Guard" disabled><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5" SELECTED>ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">SF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous SF depth for Edge Guard"></button><span class="dc-card__stepper-value" aria-live="polite">No</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next SF depth for Edge Guard"></button></div><select name="sf1" class="dc-card__field-select" aria-label="SF depth for Edge Guard" disabled><option value="0" SELECTED>No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">PF</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous PF depth for Edge Guard"></button><span class="dc-card__stepper-value" aria-live="polite">3rd</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next PF depth for Edge Guard"></button></div><select name="pf1" class="dc-card__field-select" aria-label="PF depth for Edge Guard" disabled><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3" SELECTED>3rd</option><option value="4">4th</option><option value="5">ok</option></select></div><div class="dc-card__field"><span class="dc-card__field-label">C</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Previous C depth for Edge Guard"></button><span class="dc-card__stepper-value" aria-live="polite">ok</span><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Next C depth for Edge Guard"></button></div><select name="c1" class="dc-card__field-select" aria-label="C depth for Edge Guard" disabled><option value="0">No</option><option value="1">1st</option><option value="2">2nd</option><option value="3">3rd</option><option value="4">4th</option><option value="5" SELECTED>ok</option></select></div><div class="dc-card__field dc-card__field--min"><span class="dc-card__field-label">Min</span><div class="dc-card__stepper"><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--up" aria-label="Increase Minutes for Edge Guard"></button><input type="number" name="min1" value="40" min="0" max="40" step="1" class="dc-minutes-input dc-card__stepper-input" aria-label="Minutes for Edge Guard" disabled><button type="button" class="dc-card__stepper-arrow dc-card__stepper-arrow--down" aria-label="Decrease Minutes for Edge Guard"></button></div></div></div></div></div><div class="dc-mobile-cards__footer">
            <input type="button" value="Reset" data-ibl-action="depth-chart-reset" class="depth-chart-reset-btn">
            <input type="submit" value="Submit Depth Chart" class="depth-chart-submit-btn">
        </div></div></form>
HTML, $html);
    }
}
