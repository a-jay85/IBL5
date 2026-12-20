<?php

declare(strict_types=1);

namespace Tests\OffseasonChecklist;

use OffseasonChecklist\OffseasonChecklistView;
use OffseasonChecklist\OffseasonStep;
use OffseasonChecklist\OffseasonStepRegistry;
use PageLayout\PageLayout;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Utilities\NukeCompat;

final class OffseasonChecklistViewTest extends TestCase
{
    private OffseasonChecklistView $view;

    protected function setUp(): void
    {
        $this->view = new OffseasonChecklistView();
    }

    public function testEscapesLastRunSummaryAndActor(): void
    {
        $step = new OffseasonStep('champion_award', 'Award IBL Champion', 'action', null, null);
        $rows = [[
            'step' => $step,
            'status' => false,
            'lastRun' => [
                'ran_at' => '2026-12-09 00:00:00',
                'season_year' => 2026,
                'actor' => '"><b>',
                'summary' => '<script>alert(1)</script>',
            ],
        ]];

        $output = $this->view->render($rows, null, true);

        $this->assertStringContainsString('&lt;script&gt;alert(1)&lt;/script&gt;', $output);
        $this->assertStringNotContainsString('<script>alert(1)</script>', $output);
        $this->assertStringNotContainsString('by "><b>', $output);
        $this->assertStringContainsString('by &quot;&gt;&lt;b&gt;', $output);
    }

    public function testRendersOneRowPerRegistryStep(): void
    {
        $rows = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $rows[] = ['step' => $step, 'status' => null, 'lastRun' => null];
        }

        $output = $this->view->render($rows, null, true);

        $this->assertSame(count(OffseasonStepRegistry::steps()), substr_count($output, 'data-step-key='));
    }

    public function testRendersOneCsrfTokenForAllActionButtons(): void
    {
        $rows = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $rows[] = ['step' => $step, 'status' => false, 'lastRun' => null];
        }

        $output = $this->view->render($rows, null, true);

        $this->assertSame(1, substr_count($output, 'name="_csrf_token"'));
        $this->assertSame(2, substr_count($output, 'name="offseason_action"'));
    }

    public function testEveryRunButtonAsksBeforeSubmitting(): void
    {
        $rows = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $rows[] = ['step' => $step, 'status' => false, 'lastRun' => null];
        }

        $output = $this->view->render($rows, null, true);

        $this->assertStringContainsString(
            'method="POST" data-ibl-confirm="Run this offseason step? It changes league data and this page cannot undo it.">',
            $output,
        );
        $this->assertSame(
            substr_count($output, 'name="offseason_action"'),
            substr_count($output, 'class="d-btn d-btn-sm" disabled data-ibl-confirm-submit>Run</button>'),
        );
    }

    public function testActionStepWithNoLogSaysLastRunNever(): void
    {
        $step = new OffseasonStep('champion_award', 'Award IBL Champion', 'action', null, null);

        $output = $this->view->render([['step' => $step, 'status' => false, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<span class="lcp-step-last-run">Last run: never</span>', $output);
    }

    public function testActionStepLastRunShowsLocalTimeElementWithUtcFallback(): void
    {
        $step = new OffseasonStep('draft_pick_rollover', 'Roll draft picks forward', 'action', null, null);
        $rows = [[
            'step' => $step,
            'status' => true,
            'lastRun' => [
                'ran_at' => '2026-12-11 20:01:53',
                'season_year' => 2026,
                'actor' => 'A-Jay',
                'summary' => 'Moved 6 picks.',
            ],
        ]];

        $output = $this->view->render($rows, null, true);

        $this->assertStringContainsString(
            '>Last run: <time datetime="2026-12-11T20:01:53+00:00" class="local-time">Friday, December 11 @ 20:01 GMT</time>'
            . ' for 2026 by A-Jay: Moved 6 picks.</span>',
            $output,
        );
        $this->assertStringContainsString(
            'title="Last run: 2026-12-11 20:01:53 UTC for 2026 by A-Jay: Moved 6 picks."',
            $output,
        );
    }

    public function testLastRunTimeComesFromInjectedNukeCompat(): void
    {
        $nukeCompat = self::createStub(NukeCompat::class);
        $nukeCompat->method('formatLocalTime')->willReturn('INJECTED-TIME');
        $view = new OffseasonChecklistView($nukeCompat);

        $step = new OffseasonStep('draft_pick_rollover', 'Roll draft picks forward', 'action', null, null);
        $rows = [[
            'step' => $step,
            'status' => true,
            'lastRun' => [
                'ran_at' => '2026-12-11 20:01:53',
                'season_year' => 2026,
                'actor' => 'A-Jay',
                'summary' => 'Moved 6 picks.',
            ],
        ]];

        $output = $view->render($rows, null, true);

        $this->assertStringContainsString('>Last run: INJECTED-TIME for 2026 by A-Jay: Moved 6 picks.</span>', $output);
    }

    /**
     * Only a Run button on this page writes the step log, so a link or sim-updater
     * row has no "Last run" line that would read "never" beside a Done status.
     *
     * @return array<string, array{string, ?string}>
     */
    public static function nonActionKindProvider(): array
    {
        return [
            'link' => ['link', '/ibl5/import-demands.php'],
            'automatic' => ['automatic', null],
        ];
    }

    #[DataProvider('nonActionKindProvider')]
    public function testNonActionStepHasNoLastRunLine(string $kind, ?string $target): void
    {
        $step = new OffseasonStep('fa_demands', 'Generate FA demands', $kind, $target, null);
        $rows = [[
            'step' => $step,
            'status' => true,
            'lastRun' => ['ran_at' => '2026-12-11 20:01:53', 'season_year' => 2026, 'actor' => 'A-Jay', 'summary' => 'x'],
        ]];

        $output = $this->view->render($rows, null, true);

        $this->assertStringNotContainsString('lcp-step-last-run', $output);
        $this->assertStringNotContainsString('Last run', $output);
    }

    public function testNumbersEveryStepInOrder(): void
    {
        $rows = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $rows[] = ['step' => $step, 'status' => null, 'lastRun' => null];
        }

        $output = $this->view->render($rows, null, true);

        $this->assertStringContainsString('<ol id="offseason-checklist">', $output);
        $count = count($rows);
        for ($n = 1; $n <= $count; $n++) {
            $this->assertSame(1, substr_count($output, '<span class="lcp-step-number">' . $n . '.</span>'), "step number $n");
        }
        $this->assertStringNotContainsString('<span class="lcp-step-number">' . ($count + 1) . '.</span>', $output);
        $first = strpos($output, 'data-step-key="' . $rows[0]['step']->key . '"');
        $second = strpos($output, 'data-step-key="' . $rows[1]['step']->key . '"');
        $this->assertIsInt($first);
        $this->assertIsInt($second);
        $this->assertLessThan($second, $first);
        $this->assertLessThan(strpos($output, '<span class="lcp-step-number">2.</span>'), strpos($output, '<span class="lcp-step-number">1.</span>'));
    }

    /**
     * @return array<string, array{?bool, string, string}>
     */
    public static function statusProvider(): array
    {
        return [
            'done' => [true, 'done', 'Done'],
            'pending' => [false, 'pending', 'Not done'],
            'untracked' => [null, 'untracked', 'Not tracked'],
        ];
    }

    #[DataProvider('statusProvider')]
    public function testRendersStatusKeyAndText(?bool $status, string $key, string $text): void
    {
        $step = new OffseasonStep('champion_award', 'Award IBL Champion', 'action', null, null);

        $output = $this->view->render([['step' => $step, 'status' => $status, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<span class="lcp-step-status" data-status="' . $key . '">' . $text . '</span>', $output);
    }

    public function testLinkStepWithTargetRendersOpenLink(): void
    {
        $step = new OffseasonStep('draft', 'Run the draft', 'link', 'modules.php?name=Draft', null);

        $output = $this->view->render([['step' => $step, 'status' => null, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<a href="modules.php?name=Draft">Open</a>', $output);
        $this->assertStringNotContainsString('lcp-step-note', $output);
    }

    public function testLinkStepWithoutTargetRendersNote(): void
    {
        $step = new OffseasonStep('draft', 'Run the draft', 'link', null, null);

        $output = $this->view->render([['step' => $step, 'status' => null, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<span class="lcp-step-note">Runs in the sim updater</span>', $output);
        $this->assertStringNotContainsString('>Open</a>', $output);
    }

    public function testAutomaticStepWithTargetRendersNote(): void
    {
        $step = new OffseasonStep('division_champions', 'Division champions set', 'automatic', 'modules.php?name=Standings', null);

        $output = $this->view->render([['step' => $step, 'status' => null, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<span class="lcp-step-note">Runs in the sim updater</span>', $output);
        $this->assertStringNotContainsString('>Open</a>', $output);
    }

    public function testRendersFullHead(): void
    {
        // Pin the script mtimes to fixed values. On a fresh CI checkout the
        // jslib/ directory and its scripts share one mtime, so reading the
        // live value cannot tell a file apart from its directory.
        $scripts = [
            dirname(__DIR__, 2) . '/jslib/ui-actions.js' => 1234567890,
            dirname(__DIR__, 2) . '/jslib/local-time.js' => 1234567891,
        ];
        $originalMtimes = [];
        foreach ($scripts as $script => $pinned) {
            clearstatcache(true, $script);
            $originalMtimes[$script] = (int) filemtime($script);
            touch($script, $pinned);
            clearstatcache(true, $script);
        }
        try {
            $output = $this->view->render([], null, true);
        } finally {
            foreach ($originalMtimes as $script => $mtime) {
                touch($script, $mtime);
                clearstatcache(true, $script);
            }
        }

        $expected = "<head>\n"
            . "    <meta charset=\"UTF-8\">\n"
            . "    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n"
            . "    <title>IBLv5 Offseason Checklist</title>\n"
            . '    ' . PageLayout::renderFontPreloadLinks() . "\n"
            . "    <link rel=\"stylesheet\" href=\"/ibl5/themes/IBL/style/style.css\">\n"
            . "    <script src=\"/ibl5/jslib/ui-actions.js?v=1234567890\" defer></script>\n"
            . "    <script src=\"/ibl5/jslib/local-time.js?v=1234567891\" defer></script>\n"
            . "</head>\n";

        $this->assertStringContainsString($expected, $output);
    }

    public function testNoFlashRendersNoAlert(): void
    {
        $output = $this->view->render([], null, true);

        $this->assertStringNotContainsString('ibl-alert', $output);
    }

    public function testFlashMessageRendersAlert(): void
    {
        $output = $this->view->render([], 'Champion awarded', false);

        $this->assertStringContainsString('<div class="ibl-alert ibl-alert--error">', $output);
        $this->assertStringContainsString('<strong>Champion awarded</strong>', $output);
    }

    public function testShowsNeverWhenStepHasNoLog(): void
    {
        $rows = [];
        $actionCount = 0;
        foreach (OffseasonStepRegistry::steps() as $step) {
            $rows[] = ['step' => $step, 'status' => false, 'lastRun' => null];
            if ($step->kind === 'action') {
                $actionCount++;
            }
        }

        $output = $this->view->render($rows, null, true);

        $this->assertGreaterThan(0, $actionCount);
        $this->assertSame($actionCount, substr_count($output, 'Last run: never</span>'));
    }
}
