<?php

declare(strict_types=1);

namespace Tests\OffseasonChecklist;

use OffseasonChecklist\OffseasonChecklistView;
use OffseasonChecklist\OffseasonStep;
use OffseasonChecklist\OffseasonStepRegistry;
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

    public function testShowsNeverWhenStepHasNoLog(): void
    {
        $step = new OffseasonStep('champion_award', 'Award IBL Champion', 'action', null, null);

        $output = $this->view->render([['step' => $step, 'status' => false, 'lastRun' => null]], null, true);

        $this->assertStringContainsString('<span class="offseason-step-last-run">Never</span>', $output);
    }
}
