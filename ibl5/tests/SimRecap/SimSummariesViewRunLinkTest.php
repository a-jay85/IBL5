<?php

declare(strict_types=1);

namespace Tests\SimRecap;

use PHPUnit\Framework\TestCase;
use SimRecap\SimSummariesView;

final class SimSummariesViewRunLinkTest extends TestCase
{
    private const REPO = 'a-jay85/IBL5';

    /**
     * @return array<string, mixed>
     */
    private function row(mixed $runId, string $status = 'pending'): array
    {
        return [
            'sim' => 689,
            'status' => $status,
            'attempts' => 0,
            'generated_at' => null,
            'created_at' => '2026-03-01 09:00:00',
            'recap_length' => null,
            'github_run_id' => $runId,
        ];
    }

    public function testStatusLinksToRunWhenRunIdPresent(): void
    {
        $html = (new SimSummariesView())->render([$this->row('46956379176')], null, [], null, null, [], self::REPO);

        self::assertStringContainsString(
            '<a href="https://github.com/a-jay85/IBL5/actions/runs/46956379176" target="_blank" rel="noopener">pending</a>',
            $html,
        );
    }

    public function testStatusIsPlainWhenRunIdNull(): void
    {
        $html = (new SimSummariesView())->render([$this->row(null)], null, [], null, null, [], self::REPO);

        self::assertStringNotContainsString('/actions/runs/', $html);
        self::assertStringContainsString('<td>pending</td>', $html);
    }

    public function testStatusIsPlainWhenRepoUnconfigured(): void
    {
        $html = (new SimSummariesView())->render([$this->row('46956379176')], null, [], null, null, [], null);

        self::assertStringNotContainsString('/actions/runs/', $html);
        self::assertStringContainsString('<td>pending</td>', $html);
    }

    public function testNonNumericRunIdRendersPlainAndEscapesStatus(): void
    {
        $html = (new SimSummariesView())->render([$this->row('12x<b>', '<b>')], null, [], null, null, [], self::REPO);

        self::assertStringNotContainsString('/actions/runs/', $html);
        self::assertStringNotContainsString('<b>', $html);
        self::assertStringContainsString('<td>&lt;b&gt;</td>', $html);
    }
}
