<?php

declare(strict_types=1);

namespace Tests\DraftPickLocator;

use PHPUnit\Framework\TestCase;
use DraftPickLocator\DraftPickLocatorView;
use DraftPickLocator\Contracts\DraftPickLocatorViewInterface;

/**
 * DraftPickLocatorViewTest - Tests for DraftPickLocatorView HTML rendering
 *
 * @covers \DraftPickLocator\DraftPickLocatorView
 */
class DraftPickLocatorViewTest extends TestCase
{
    private DraftPickLocatorViewInterface $view;

    protected function setUp(): void
    {
        $this->view = new DraftPickLocatorView();
    }

    public function testRenderReturnsString(): void
    {
        $result = $this->view->render([], 2025);

        $this->assertIsString($result);
    }

    public function testRenderContainsTableStructure(): void
    {
        $result = $this->view->render([], 2025);

        $this->assertStringContainsString('<table', $result);
        $this->assertStringContainsString('</table>', $result);
    }

    public function testRenderContainsTitle(): void
    {
        $result = $this->view->render([], 2025);

        $this->assertStringContainsString('Draft Pick Locator', $result);
        $this->assertStringContainsString('ibl-title', $result);
    }

    public function testRenderContainsYearHeaders(): void
    {
        $currentYear = 2025;
        $result = $this->view->render([], $currentYear);

        $this->assertStringContainsString((string) $currentYear, $result);
        $this->assertStringContainsString((string) ($currentYear + 1), $result);
        $this->assertStringContainsString((string) ($currentYear + 2), $result);
    }

    public function testRenderContainsRoundHeaders(): void
    {
        $result = $this->view->render([], 2025);

        // Round headers are abbreviated as R1, R2
        $this->assertStringContainsString('R1', $result);
        $this->assertStringContainsString('R2', $result);
    }

    public function testRenderEscapesHtmlEntities(): void
    {
        $teams = [
            [
                'teamId' => 1,
                'teamCity' => 'Test<script>',
                'teamName' => 'Team&Name',
                'color1' => '000000',
                'color2' => 'FFFFFF',
                'picks' => [],
            ],
        ];

        $result = $this->view->render($teams, 2025);

        // Should escape HTML entities - verify the escaped versions appear
        $this->assertStringContainsString('Team&amp;Name', $result);
        // City is no longer displayed, so only team name escaping matters
        // Should NOT contain the raw dangerous characters
        $this->assertStringNotContainsString('<script>', $result);
    }

    public function testTradedPickUsesOwningTeamColors(): void
    {
        $teams = [
            [
                'teamId' => 1,
                'teamCity' => 'Miami',
                'teamName' => 'Heat',
                'color1' => '98002E',
                'color2' => 'F9A01B',
                'picks' => [
                    ['ownerofpick' => 'Celtics', 'year' => 2025, 'round' => 1],
                ],
            ],
            [
                'teamId' => 2,
                'teamCity' => 'Boston',
                'teamName' => 'Celtics',
                'color1' => '007A33',
                'color2' => 'FFFFFF',
                'picks' => [
                    ['ownerofpick' => 'Celtics', 'year' => 2025, 'round' => 1],
                ],
            ],
        ];

        $result = $this->view->render($teams, 2025);

        // Heat's row should show Celtics' colors for the traded pick
        $this->assertStringContainsString('--pick-bg: #007A33', $result);
        $this->assertStringContainsString('--team-cell-color: #ffffff', $result);
        $this->assertStringContainsString('--team-cell-shadow: #FFFFFF', $result);
    }

    public function testOwnPickDoesNotUseInlineColors(): void
    {
        $teams = [
            [
                'teamId' => 1,
                'teamCity' => 'Miami',
                'teamName' => 'Heat',
                'color1' => '98002E',
                'color2' => 'F9A01B',
                'picks' => [
                    ['ownerofpick' => 'Heat', 'year' => 2025, 'round' => 1],
                ],
            ],
        ];

        $result = $this->view->render($teams, 2025);

        // Own pick should use draft-pick-own class, not inline team colors
        $this->assertStringContainsString('draft-pick-own', $result);
        $this->assertStringNotContainsString('draft-pick-traded', $result);
    }

    public function testPickCellsLinkToTeamPage(): void
    {
        $teams = [
            [
                'teamId' => 1,
                'teamCity' => 'Miami',
                'teamName' => 'Heat',
                'color1' => '98002E',
                'color2' => 'F9A01B',
                'picks' => [
                    ['ownerofpick' => 'Heat', 'year' => 2025, 'round' => 1],
                    ['ownerofpick' => 'Celtics', 'year' => 2025, 'round' => 2],
                ],
            ],
            [
                'teamId' => 2,
                'teamCity' => 'Boston',
                'teamName' => 'Celtics',
                'color1' => '007A33',
                'color2' => 'FFFFFF',
                'picks' => [
                    ['ownerofpick' => 'Celtics', 'year' => 2025, 'round' => 1],
                ],
            ],
        ];

        $result = $this->view->render($teams, 2025);

        // Own pick links to own team page
        $this->assertStringContainsString('href="modules.php?name=Team&amp;op=team&amp;teamid=1"', $result);
        // Traded pick links to owning team page
        $this->assertStringContainsString('href="modules.php?name=Team&amp;op=team&amp;teamid=2"', $result);
        // Pick cells show team logos
        $this->assertStringContainsString('class="draft-pick-logo"', $result);
    }

    public function testPickSitsUnderItsOwnYearWhenEarlierYearsAreMissing(): void
    {
        $teams = [
            [
                'teamId' => 1,
                'teamCity' => 'Miami',
                'teamName' => 'Heat',
                'color1' => '98002E',
                'color2' => 'F9A01B',
                'picks' => [
                    ['ownerofpick' => 'Celtics', 'year' => 2028, 'round' => 2],
                ],
            ],
            [
                'teamId' => 2,
                'teamCity' => 'Boston',
                'teamName' => 'Celtics',
                'color1' => '007A33',
                'color2' => 'FFFFFF',
                'picks' => [
                    ['ownerofpick' => 'Celtics', 'year' => 2026, 'round' => 1],
                ],
            ],
        ];

        $cells = $this->pickCellsForTeam($this->view->render($teams, 2026), 1);

        $this->assertCount(12, $cells);
        // 2026 R1, 2026 R2, 2027 R1, 2027 R2, 2028 R1 are empty; 2028 R2 holds the pick
        for ($i = 0; $i < 5; $i++) {
            $this->assertStringNotContainsString('draft-pick-logo', $cells[$i], "cell {$i} should be empty");
        }
        $this->assertStringContainsString('teamid=2', $cells[5]);
    }

    public function testColumnsStartAtEarliestPickYearAfterRollover(): void
    {
        $picks = [];
        for ($year = 2027; $year <= 2032; $year++) {
            $picks[] = ['ownerofpick' => 'Heat', 'year' => $year, 'round' => 1];
            $picks[] = ['ownerofpick' => 'Heat', 'year' => $year, 'round' => 2];
        }
        $teams = [[
            'teamId' => 1,
            'teamCity' => 'Miami',
            'teamName' => 'Heat',
            'color1' => '98002E',
            'color2' => 'F9A01B',
            'picks' => $picks,
        ]];

        $result = $this->view->render($teams, 2026);

        $this->assertStringNotContainsString('>2026</th>', $result);
        $this->assertStringContainsString('>2027</th>', $result);
        $this->assertStringContainsString('>2032</th>', $result);
        $cells = $this->pickCellsForTeam($result, 1);
        $this->assertCount(12, $cells);
        foreach ($cells as $i => $cell) {
            $this->assertStringContainsString('draft-pick-own', $cell, "cell {$i} should hold the own pick");
        }
    }

    public function testPickCellMarkupIsExactForEachOwnerKindAndRound(): void
    {
        $teams = [
            [
                'teamId' => 1,
                'teamCity' => 'Miami',
                'teamName' => 'Heat',
                'color1' => '98002E',
                'color2' => 'F9A01B',
                'picks' => [
                    ['ownerofpick' => 'Heat', 'year' => 2026, 'round' => 1],
                    ['ownerofpick' => 'Celtics', 'year' => 2026, 'round' => 2],
                    ['ownerofpick' => 'Celtics', 'year' => 2027, 'round' => 1],
                    ['ownerofpick' => 'Heat', 'year' => 2027, 'round' => 2],
                    ['ownerofpick' => 'Gone & Co', 'year' => 2028, 'round' => 1],
                    ['ownerofpick' => 'Gone & Co', 'year' => 2028, 'round' => 2],
                ],
            ],
            [
                'teamId' => 2,
                'teamCity' => 'Boston',
                'teamName' => 'Celtics',
                'color1' => '007A33',
                'color2' => 'FFFFFF',
                'picks' => [],
            ],
        ];

        $cells = $this->pickCellsForTeam($this->view->render($teams, 2026), 1);

        $heatLink = '<a href="modules.php?name=Team&amp;op=team&amp;teamid=1" title="Heat">'
            . '<img src="images/logo/new1.png" alt="Heat" class="draft-pick-logo" width="20" height="20" loading="lazy"></a>';
        $celticsLink = '<a href="modules.php?name=Team&amp;op=team&amp;teamid=2" title="Celtics">'
            . '<img src="images/logo/new2.png" alt="Celtics" class="draft-pick-logo" width="20" height="20" loading="lazy"></a>';

        $this->assertSame([
            '<td class="draft-pick-own draft-pick-year-sep">' . $heatLink . '</td>',
            '<td class="draft-pick-traded" style="--pick-bg: #007A33;">' . $celticsLink . '</td>',
            '<td class="draft-pick-traded draft-pick-year-sep" style="--pick-bg: #007A33;">' . $celticsLink . '</td>',
            '<td class="draft-pick-own">' . $heatLink . '</td>',
            '<td class="draft-pick-traded draft-pick-year-sep">Gone &amp; Co</td>',
            '<td class="draft-pick-traded">Gone &amp; Co</td>',
            '<td class="draft-pick-year-sep"></td>',
            '<td></td>',
            '<td class="draft-pick-year-sep"></td>',
            '<td></td>',
            '<td class="draft-pick-year-sep"></td>',
            '<td></td>',
        ], $cells);
    }

    public function testFirstPickWinsWhenTwoPicksShareAYearAndRound(): void
    {
        $teams = [[
            'teamId' => 1,
            'teamCity' => 'Miami',
            'teamName' => 'Heat',
            'color1' => '98002E',
            'color2' => 'F9A01B',
            'picks' => [
                ['ownerofpick' => 'First Owner', 'year' => 2026, 'round' => 1],
                ['ownerofpick' => 'Second Owner', 'year' => 2026, 'round' => 1],
            ],
        ]];

        $cells = $this->pickCellsForTeam($this->view->render($teams, 2026), 1);

        $this->assertSame('<td class="draft-pick-traded draft-pick-year-sep">First Owner</td>', $cells[0]);
    }

    public function testColumnsStayAtSeasonYearWhenPicksPredateIt(): void
    {
        $teams = [[
            'teamId' => 1,
            'teamCity' => 'Miami',
            'teamName' => 'Heat',
            'color1' => '98002E',
            'color2' => 'F9A01B',
            'picks' => [
                ['ownerofpick' => 'Heat', 'year' => 2025, 'round' => 1],
                ['ownerofpick' => 'Heat', 'year' => 2027, 'round' => 1],
            ],
        ]];

        $result = $this->view->render($teams, 2026);

        $this->assertStringNotContainsString('>2025</th>', $result);
        $this->assertStringContainsString('>2026</th>', $result);
        $this->assertStringContainsString('>2031</th>', $result);
    }

    public function testColumnsStartAtSeasonYearWithNoPicks(): void
    {
        $result = $this->view->render([], 2026);

        $this->assertStringContainsString('>2026</th>', $result);
        $this->assertStringContainsString('>2031</th>', $result);
        $this->assertStringNotContainsString('>2032</th>', $result);
    }

    /**
     * @return list<string> The pick cells of one team row, team cell excluded
     */
    private function pickCellsForTeam(string $html, int $teamId): array
    {
        $this->assertSame(1, preg_match('#<tr data-team-id="' . $teamId . '">(.*?)</tr>#s', $html, $row));
        preg_match_all('#<td[^>]*>.*?</td>#s', $row[1], $cells);

        return array_values(array_filter(
            $cells[0],
            static fn (string $cell): bool => !str_contains($cell, 'sticky-col')
        ));
    }
}
