<?php

declare(strict_types=1);

namespace Tests\OffseasonChecklist;

use OffseasonChecklist\OffseasonChecklistView;
use OffseasonChecklist\OffseasonStep;
use OffseasonChecklist\OffseasonStepRegistry;
use PageLayout\PageLayout;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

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
            substr_count($output, 'class="ibl-btn ibl-btn--secondary ibl-btn--sm" disabled data-ibl-confirm-submit>Run</button>'),
        );
    }

    public function testShowsNeverWhenStepHasNoLog(): void
    {
        $step = new OffseasonStep('champion_award', 'Award IBL Champion', 'action', null, null);

        $output = $this->view->render([['step' => $step, 'status' => false, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<span class="offseason-step-last-run">Never</span>', $output);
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

        $this->assertStringContainsString('<span class="offseason-step-status" data-status="' . $key . '">' . $text . '</span>', $output);
    }

    public function testLinkStepWithTargetRendersOpenLink(): void
    {
        $step = new OffseasonStep('draft', 'Run the draft', 'link', 'modules.php?name=Draft', null);

        $output = $this->view->render([['step' => $step, 'status' => null, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<a href="modules.php?name=Draft">Open</a>', $output);
        $this->assertStringNotContainsString('offseason-step-note', $output);
    }

    public function testLinkStepWithoutTargetRendersNote(): void
    {
        $step = new OffseasonStep('draft', 'Run the draft', 'link', null, null);

        $output = $this->view->render([['step' => $step, 'status' => null, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<span class="offseason-step-note">Runs in the sim updater</span>', $output);
        $this->assertStringNotContainsString('>Open</a>', $output);
    }

    public function testAutomaticStepWithTargetRendersNote(): void
    {
        $step = new OffseasonStep('division_champions', 'Division champions set', 'automatic', 'modules.php?name=Standings', null);

        $output = $this->view->render([['step' => $step, 'status' => null, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<span class="offseason-step-note">Runs in the sim updater</span>', $output);
        $this->assertStringNotContainsString('>Open</a>', $output);
    }

    public function testRendersFullHead(): void
    {
        // Pin the script mtime to a fixed value. On a fresh CI checkout the
        // jslib/ directory and ui-actions.js share one mtime, so reading the
        // live value cannot tell the file apart from its directory.
        $script = dirname(__DIR__, 2) . '/jslib/ui-actions.js';
        clearstatcache(true, $script);
        $originalMtime = (int) filemtime($script);
        touch($script, 1234567890);
        clearstatcache(true, $script);
        try {
            $output = $this->view->render([], null, true);
        } finally {
            touch($script, $originalMtime);
            clearstatcache(true, $script);
        }

        $expected = "<head>\n"
            . "    <meta charset=\"UTF-8\">\n"
            . "    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n"
            . "    <title>IBLv5 Offseason Checklist</title>\n"
            . '    ' . PageLayout::renderFontPreconnectLinks() . "\n"
            . "    <link rel=\"stylesheet\" href=\"/ibl5/themes/IBL/style/style.css\">\n"
            . "    <script src=\"/ibl5/jslib/ui-actions.js?v=1234567890\" defer></script>\n"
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
}
