<?php

declare(strict_types=1);

namespace Tests\Cli;

use Cli\LighthouseAuditReportFormatter;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use PHPUnit\Framework\TestCase;
use Tests\Clock\FixedClock;

#[Group('cli')]
final class LighthouseAuditReportFormatterTest extends TestCase
{
    private LighthouseAuditReportFormatter $formatter;
    private string $fixtureDir;
    private string $savedTimezone;

    private const CAVEATS_THROUGH_RULE = "## Caveats\n\n"
        . "- Phase-gated modules (Draft, FreeAgency, Waivers) may render a \"not active\" gate page \u{2014} still audited for accessibility/best-practices.\n"
        . "- All pages audited in anonymous context (no authenticated user).\n\n"
        . "---\n\n";

    private const TABLE_HEADER = "| URL | Performance | Accessibility | Best Practices | LCP | TBT | Page Weight | Composite |\n"
        . "|-----|------------|---------------|----------------|-----|-----|-------------|----------|\n";

    private const NO_METRICS_TAIL = " pages are missing at least one of LCP, TBT or page weight, and the missing limits were not checked."
        . " An old baseline or a failed Lighthouse audit can cause it.\n\n";

    private const ALL_PASS_BODY = "## Summary\n\n"
        . "- **URLs audited:** 2\n"
        . "- \u{2705} **Pass:** 2\n"
        . "- \u{1F7E1} **Warn:** 0\n"
        . "- \u{1F534} **Error:** 0\n"
        . "- \u{26A0}\u{FE0F} **No metrics:** 2 of 2" . self::NO_METRICS_TAIL
        . "## Full Results\n\n"
        . self::TABLE_HEADER
        . "| `/modules.php?name=Standings` | 0.85 | 0.93 | 0.92 | n/a | n/a | n/a | 0.90 |\n"
        . "| `/index.php` | 0.92 | 0.96 | 0.91 | n/a | n/a | n/a | 0.93 |\n\n"
        . self::CAVEATS_THROUGH_RULE;

    private const MIXED_BODY = "## Summary\n\n"
        . "- **URLs audited:** 3\n"
        . "- \u{2705} **Pass:** 1\n"
        . "- \u{1F7E1} **Warn:** 1\n"
        . "- \u{1F534} **Error:** 1\n"
        . "- \u{26A0}\u{FE0F} **No metrics:** 3 of 3" . self::NO_METRICS_TAIL
        . "## Flagged Pages\n\n"
        . self::TABLE_HEADER
        . "| `/modules.php?name=Player&pa=showpage&pid=1` | 0.70 | \u{1F534} 0.75 | 0.92 | n/a | n/a | n/a | 0.79 |\n"
        . "| `/modules.php?name=Standings` | \u{1F7E1} 0.55 | 0.95 | 0.92 | n/a | n/a | n/a | 0.81 |\n\n"
        . "## Full Results\n\n"
        . self::TABLE_HEADER
        . "| `/modules.php?name=Player&pa=showpage&pid=1` | 0.70 | \u{1F534} 0.75 | 0.92 | n/a | n/a | n/a | 0.79 |\n"
        . "| `/modules.php?name=Standings` | \u{1F7E1} 0.55 | 0.95 | 0.92 | n/a | n/a | n/a | 0.81 |\n"
        . "| `/index.php` | 0.92 | 0.96 | 0.91 | n/a | n/a | n/a | 0.93 |\n\n"
        . self::CAVEATS_THROUGH_RULE;

    private const METRICS_BODY = "## Summary\n\n"
        . "- **URLs audited:** 4\n"
        . "- \u{2705} **Pass:** 2\n"
        . "- \u{1F7E1} **Warn:** 2\n"
        . "- \u{1F534} **Error:** 0\n"
        . "- \u{26A0}\u{FE0F} **No metrics:** 1 of 4" . self::NO_METRICS_TAIL
        . "## Flagged Pages\n\n"
        . self::TABLE_HEADER
        . "| `/modules.php?name=LeagueStarters` | 0.74 | 1.00 | 1.00 | \u{1F7E1} 9830 ms | 0 ms | 2.03 MB | 0.91 |\n"
        . "| `/modules.php?name=Schedule` | 0.80 | 1.00 | 1.00 | 1404 ms | \u{1F7E1} 1011 ms | 2.48 MB | 0.93 |\n\n"
        . "## Full Results\n\n"
        . self::TABLE_HEADER
        . "| `/modules.php?name=LeagueStarters` | 0.74 | 1.00 | 1.00 | \u{1F7E1} 9830 ms | 0 ms | 2.03 MB | 0.91 |\n"
        . "| `/modules.php?name=Schedule` | 0.80 | 1.00 | 1.00 | 1404 ms | \u{1F7E1} 1011 ms | 2.48 MB | 0.93 |\n"
        . "| `/modules.php?name=DraftHistory` | 0.90 | 1.00 | 1.00 | 1053 ms | 45 ms | 3.31 MB | 0.97 |\n"
        . "| `/index.php` | 0.95 | 1.00 | 1.00 | n/a | n/a | n/a | 0.98 |\n\n"
        . self::CAVEATS_THROUGH_RULE;

    protected function setUp(): void
    {
        $this->savedTimezone = date_default_timezone_get();
        date_default_timezone_set('UTC');
        $this->formatter = new LighthouseAuditReportFormatter();
        $resolved = realpath(__DIR__ . '/../fixtures/lighthouse');
        self::assertNotFalse($resolved, 'Lighthouse fixture directory must exist');
        $this->fixtureDir = $resolved;
    }

    protected function tearDown(): void
    {
        date_default_timezone_set($this->savedTimezone);
    }

    public function testRanksWorstFirst(): void
    {
        $manifest = $this->loadJson('audit-manifest-mixed.json');

        $result = $this->formatter->format($manifest);

        $lines = explode("\n", $result['body']);
        $dataRows = array_values(array_filter($lines, static fn(string $l): bool => str_starts_with($l, '| `')));

        self::assertNotSame([], $dataRows);
        self::assertStringContainsString('Player', $dataRows[0]);
    }

    public function testFlagsThresholdViolations(): void
    {
        $manifest = $this->loadJson('audit-manifest-mixed.json');

        $result = $this->formatter->format($manifest);

        self::assertStringContainsString("\u{1F534}", $result['body']);
        self::assertStringContainsString('0.75', $result['body']);
    }

    public function testSummaryCountsAccurate(): void
    {
        $manifest = $this->loadJson('audit-manifest-mixed.json');

        $result = $this->formatter->format($manifest);

        self::assertStringContainsString('**URLs audited:** 3', $result['body']);
        self::assertStringContainsString('**Pass:** 1', $result['body']);
        self::assertStringContainsString('**Warn:** 1', $result['body']);
        self::assertStringContainsString('**Error:** 1', $result['body']);
    }

    public function testEmptyManifestProducesEmptyReport(): void
    {
        $result = $this->formatter->format([]);

        self::assertStringContainsString('No pages were audited', $result['body']);
        self::assertStringContainsString('Lighthouse Audit', $result['title']);
    }

    public function testTitleContainsDate(): void
    {
        $manifest = $this->loadJson('audit-manifest-all-pass.json');
        $formatter = new LighthouseAuditReportFormatter(new FixedClock(1791549296));

        $result = $formatter->format($manifest);

        self::assertSame("Lighthouse Audit \u{2014} Week of 2026-10-09", $result['title']);
    }

    public function testTitleDateRollsOverAtUtcMidnight(): void
    {
        $manifest = $this->loadJson('audit-manifest-all-pass.json');
        $clock = new FixedClock(1791763199);
        $formatter = new LighthouseAuditReportFormatter($clock);

        $before = $formatter->format($manifest);
        $clock->advance(1);
        $after = $formatter->format($manifest);

        self::assertSame("Lighthouse Audit \u{2014} Week of 2026-10-11", $before['title']);
        self::assertSame("Lighthouse Audit \u{2014} Week of 2026-10-12", $after['title']);
    }

    public function testEmptyManifestTitleUsesInjectedClock(): void
    {
        $formatter = new LighthouseAuditReportFormatter(new FixedClock(1791549296));

        $result = $formatter->format([]);

        self::assertSame("Lighthouse Audit \u{2014} Week of 2026-10-09", $result['title']);
        self::assertSame("No pages were audited.\n", $result['body']);
    }

    public function testTitleHasWeekOfIsoDateShape(): void
    {
        $manifest = $this->loadJson('audit-manifest-all-pass.json');

        $result = $this->formatter->format($manifest);

        self::assertMatchesRegularExpression('/^Lighthouse Audit \x{2014} Week of \d{4}-\d{2}-\d{2}$/u', $result['title']);
    }

    public function testAllPassManifestHasNoFlaggedSection(): void
    {
        $manifest = $this->loadJson('audit-manifest-all-pass.json');

        $result = $this->formatter->format($manifest);

        self::assertStringNotContainsString('Flagged Pages', $result['body']);
    }

    public function testFooterContainsShaAndWorkflowUrl(): void
    {
        $manifest = $this->loadJson('audit-manifest-all-pass.json');

        $result = $this->formatter->format($manifest, 'abc1234', 'https://github.com/run/1');

        self::assertStringContainsString('`abc1234`', $result['body']);
        self::assertStringContainsString('[Workflow run](https://github.com/run/1)', $result['body']);
    }

    public function testAllPassBodyMatchesExactly(): void
    {
        $formatter = new LighthouseAuditReportFormatter(new FixedClock(1791549296));

        $result = $formatter->format($this->loadJson('audit-manifest-all-pass.json'));

        self::assertSame("Lighthouse Audit \u{2014} Week of 2026-10-09", $result['title']);
        self::assertSame(self::ALL_PASS_BODY, $result['body']);
    }

    public function testMixedBodyWithFlaggedSectionMatchesExactly(): void
    {
        $formatter = new LighthouseAuditReportFormatter(new FixedClock(1791549296));

        $result = $formatter->format($this->loadJson('audit-manifest-mixed.json'));

        self::assertSame(self::MIXED_BODY, $result['body']);
    }

    public function testMetricsBodyMatchesExactly(): void
    {
        $formatter = new LighthouseAuditReportFormatter(new FixedClock(1791549296));

        $result = $formatter->format($this->loadJson('audit-manifest-metrics.json'));

        self::assertSame(self::METRICS_BODY, $result['body']);
    }

    public function testFlagsMetricOverLimit(): void
    {
        $result = $this->formatter->format([$this->scoredEntry(4001.0, 0.0, 1000000.0)]);

        self::assertStringContainsString("\u{1F7E1} 4001 ms", $result['body']);
        self::assertStringContainsString('## Flagged Pages', $result['body']);
        self::assertStringContainsString('**Warn:** 1', $result['body']);
    }

    public function testMetricAtLimitPasses(): void
    {
        $result = $this->formatter->format([$this->scoredEntry(4000.0, 600.0, 3500000.0)]);

        self::assertStringNotContainsString('## Flagged Pages', $result['body']);
        self::assertStringContainsString('**Pass:** 1', $result['body']);
        self::assertStringNotContainsString('No metrics', $result['body']);
    }

    public function testFlagsTotalBlockingTimeAndByteWeightOverLimit(): void
    {
        $result = $this->formatter->format([$this->scoredEntry(1000.0, 601.0, 3500001.0)]);

        self::assertStringContainsString("\u{1F7E1} 601 ms", $result['body']);
        self::assertStringContainsString("\u{1F7E1} 3.50 MB", $result['body']);
    }

    public function testMetricCellsRoundToNearestUnit(): void
    {
        $result = $this->formatter->format([
            $this->scoredEntry(1000.4, 100.6, 3004999.0),
            $this->scoredEntry(1000.6, 100.4, 3005001.0),
        ]);

        self::assertStringContainsString('| 1000 ms | 101 ms | 3.00 MB |', $result['body']);
        self::assertStringContainsString('| 1001 ms | 100 ms | 3.01 MB |', $result['body']);
    }

    public function testMissingMetricsRenderNaWithNote(): void
    {
        $full = $this->scoredEntry(1000.0, 0.0, 1000000.0);
        $none = $this->scoredEntry(1000.0, 0.0, 1000000.0);
        unset($none['metrics']);
        $none['url'] = 'http://localhost:8080/ibl5/none.php';
        $partial = $this->scoredEntry(1000.0, 0.0, 1000000.0);
        $partial['metrics'] = ['largest-contentful-paint' => 1000.0];

        $result = $this->formatter->format([$full, $none, $partial]);

        self::assertStringContainsString('**No metrics:** 2 of 3 pages', $result['body']);
        self::assertStringContainsString('| `/none.php` | 1.00 | 1.00 | 1.00 | n/a | n/a | n/a | 1.00 |', $result['body']);
        self::assertStringContainsString('**Pass:** 3', $result['body']);
    }

    public function testPageMissingOnlyLcpGetsNoMetricsLine(): void
    {
        $entry = $this->scoredEntry(1000.0, 0.0, 1000000.0);
        $entry['metrics'] = ['total-blocking-time' => 0.0, 'total-byte-weight' => 1000000.0];

        $result = $this->formatter->format([$entry]);

        self::assertStringContainsString("**No metrics:** 1 of 1" . self::NO_METRICS_TAIL, $result['body']);
    }

    /**
     * A page with every score at 1.0 and the given metric values.
     *
     * @return array{url: string, summary: array<string, float>, metrics?: array<string, float>}
     */
    private function scoredEntry(float $lcp, float $tbt, float $bytes): array
    {
        return [
            'url' => 'http://localhost:8080/ibl5/index.php',
            'summary' => ['performance' => 1.0, 'accessibility' => 1.0, 'best-practices' => 1.0],
            'metrics' => [
                'largest-contentful-paint' => $lcp,
                'total-blocking-time' => $tbt,
                'total-byte-weight' => $bytes,
            ],
        ];
    }

    /**
     * @return array<string, array{?string, ?string, ?float, string}>
     */
    public static function footerVariantProvider(): array
    {
        return [
            'none' => [null, null, null, ''],
            'sha only' => ['abc1234', null, null, "Commit: `abc1234`\n"],
            'url only' => [null, 'https://github.com/run/1', null, "[Workflow run](https://github.com/run/1)\n"],
            'duration only' => [null, null, 125.0, "Duration: 2m\n"],
            'duration just under one minute' => [null, null, 59.9, "Duration: 0m\n"],
            'duration exactly one minute' => [null, null, 60.0, "Duration: 1m\n"],
            'all three' => [
                'abc1234',
                'https://github.com/run/1',
                125.0,
                "Commit: `abc1234` | [Workflow run](https://github.com/run/1) | Duration: 2m\n",
            ],
        ];
    }

    #[DataProvider('footerVariantProvider')]
    public function testFooterVariantBodyMatchesExactly(
        ?string $sha,
        ?string $workflowUrl,
        ?float $durationSeconds,
        string $expectedTail,
    ): void {
        $formatter = new LighthouseAuditReportFormatter(new FixedClock(1791549296));

        $result = $formatter->format(
            $this->loadJson('audit-manifest-all-pass.json'),
            $sha,
            $workflowUrl,
            $durationSeconds,
        );

        self::assertSame(self::ALL_PASS_BODY . $expectedTail, $result['body']);
    }

    public function testCliExitsTwoOnMissingManifest(): void
    {
        $result = $this->runScript([]);

        self::assertSame(2, $result['exit']);
        self::assertStringContainsString('--manifest', $result['output']);
    }

    public function testCliExitsZeroOnValidManifest(): void
    {
        $result = $this->runScript([
            '--manifest=' . $this->fixtureDir . '/audit-manifest-all-pass.json',
        ]);

        self::assertSame(0, $result['exit']);
        self::assertStringContainsString('Lighthouse Audit', $result['output']);
    }

    /**
     * Catches: not assigning the resolver result to `$sha` (no Commit part),
     * and calling the formatter with the raw newest element (the expired
     * `ffffffff...` entry) instead of the resolver's pick.
     */
    public function testCliRendersAuditedCommitFromBaselineArtifacts(): void
    {
        $result = $this->runScript([
            '--manifest=' . $this->fixtureDir . '/audit-manifest-all-pass.json',
            '--baseline-artifacts=' . $this->fixtureDir . '/baseline-artifacts.json',
        ]);

        self::assertSame(0, $result['exit']);
        self::assertStringContainsString(
            'Commit: `39989da42eb8033c852937d16c6049b36007e167`',
            $result['output'],
        );
        self::assertStringNotContainsString('ffffffff', $result['output']);
    }

    /**
     * Catches: substituting any fallback value (for example the run sha) when
     * the resolver returns null.
     */
    public function testCliOmitsCommitWhenBaselineArtifactsYieldNoSha(): void
    {
        $result = $this->runScriptWithArtifactsContent('[]');

        self::assertSame(0, $result['exit']);
        self::assertStringNotContainsString('Commit:', $result['output']);
    }

    /**
     * Catches: deleting the warning `fwrite` when the resolver returns null.
     */
    public function testCliWarnsWhenBaselineArtifactsYieldNoSha(): void
    {
        $result = $this->runScriptWithArtifactsContent('[]');

        self::assertSame(0, $result['exit']);
        self::assertStringContainsString('Warning: no audited commit found', $result['output']);
    }

    /**
     * Catches: a resolver or script change that lets `JsonException` escape
     * (exit 255).
     */
    public function testCliOmitsCommitForMalformedBaselineArtifacts(): void
    {
        $result = $this->runScriptWithArtifactsContent('{not json');

        self::assertSame(0, $result['exit']);
        self::assertStringNotContainsString('Commit:', $result['output']);
    }

    /**
     * Catches: deleting the exclusivity check (exit 0 with one flag silently
     * winning).
     */
    public function testCliRejectsShaWithBaselineArtifacts(): void
    {
        $result = $this->runScript([
            '--manifest=' . $this->fixtureDir . '/audit-manifest-all-pass.json',
            '--sha=' . str_repeat('a', 40),
            '--baseline-artifacts=' . $this->fixtureDir . '/baseline-artifacts.json',
        ]);

        self::assertSame(2, $result['exit']);
        self::assertStringContainsString('mutually exclusive', $result['output']);
    }

    /**
     * Catches: deleting the `is_file` check (the read-failure branch prints a
     * different message).
     */
    public function testCliRejectsMissingBaselineArtifactsFile(): void
    {
        $result = $this->runScript([
            '--manifest=' . $this->fixtureDir . '/audit-manifest-all-pass.json',
            '--baseline-artifacts=/nonexistent/lh-artifacts.json',
        ]);

        self::assertSame(2, $result['exit']);
        self::assertStringContainsString('Baseline artifacts file not found', $result['output']);
    }

    /**
     * Catches: removing the `=== ''` arm together with `is_file`.
     */
    public function testCliRejectsEmptyBaselineArtifactsPath(): void
    {
        $result = $this->runScript([
            '--manifest=' . $this->fixtureDir . '/audit-manifest-all-pass.json',
            '--baseline-artifacts=',
        ]);

        self::assertSame(2, $result['exit']);
        self::assertStringContainsString('Baseline artifacts file not found', $result['output']);
    }

    /**
     * Catches: loosening the parse to `str_starts_with($arg, '--baseline-artifacts')`.
     */
    public function testCliRejectsSpaceSeparatedBaselineArtifactsFlag(): void
    {
        $result = $this->runScript([
            '--manifest=' . $this->fixtureDir . '/audit-manifest-all-pass.json',
            '--baseline-artifacts',
            $this->fixtureDir . '/baseline-artifacts.json',
        ]);

        self::assertSame(2, $result['exit']);
        self::assertStringContainsString('Unknown argument: --baseline-artifacts', $result['output']);
    }

    /**
     * Catches: breaking the `--sha=` parse branch while inserting the new one.
     */
    public function testCliStillRendersShaFlag(): void
    {
        $sha = str_repeat('c', 40);
        $result = $this->runScript([
            '--manifest=' . $this->fixtureDir . '/audit-manifest-all-pass.json',
            '--sha=' . $sha,
        ]);

        self::assertSame(0, $result['exit']);
        self::assertStringContainsString('Commit: `' . $sha . '`', $result['output']);
    }

    /**
     * Catches: skipping the usage-text update.
     */
    public function testCliHelpListsBaselineArtifactsFlag(): void
    {
        $result = $this->runScript(['--help']);

        self::assertSame(0, $result['exit']);
        self::assertStringContainsString('--baseline-artifacts=PATH', $result['output']);
    }

    public function testCliEmbedMetricsRewritesManifest(): void
    {
        $this->withEmbedDir(true, function (string $dir, array $entry): void {
            $result = $this->runScript(['--manifest=' . $dir . '/manifest.json', '--embed-metrics']);

            self::assertSame(0, $result['exit'], $result['output']);
            $written = json_decode((string) file_get_contents($dir . '/manifest.json'), true, 512, JSON_THROW_ON_ERROR);
            self::assertSame(
                [$entry + ['metrics' => [
                    'largest-contentful-paint' => 1404.6,
                    'total-blocking-time' => 12.5,
                    'total-byte-weight' => 2091034,
                ]]],
                $written
            );
        });
    }

    public function testCliEmbedMetricsWarnsOnMissingReport(): void
    {
        $this->withEmbedDir(false, function (string $dir, array $entry): void {
            $result = $this->runScript(['--manifest=' . $dir . '/manifest.json', '--embed-metrics']);

            self::assertSame(0, $result['exit'], $result['output']);
            self::assertStringContainsString(
                '::warning::No readable Lighthouse report for http://localhost:8080/ibl5/index.php',
                $result['output'],
            );
            $written = json_decode((string) file_get_contents($dir . '/manifest.json'), true, 512, JSON_THROW_ON_ERROR);
            self::assertSame([$entry], $written);
        });
    }

    public function testCliRejectsEmbedMetricsWithReportFlags(): void
    {
        $this->withEmbedDir(true, function (string $dir): void {
            $before = file_get_contents($dir . '/manifest.json');

            $result = $this->runScript([
                '--manifest=' . $dir . '/manifest.json',
                '--embed-metrics',
                '--out-body=' . $dir . '/b.md',
            ]);

            self::assertSame(2, $result['exit']);
            self::assertStringContainsString('--embed-metrics takes only --manifest', $result['output']);
            self::assertSame($before, file_get_contents($dir . '/manifest.json'));
        });
    }

    /**
     * @return array<string, array{string}>
     */
    public static function embedMetricsNearMissProvider(): array
    {
        return [
            'with a value' => ['--embed-metrics=1'],
            'singular' => ['--embed-metric'],
        ];
    }

    #[DataProvider('embedMetricsNearMissProvider')]
    public function testCliRejectsEmbedMetricsNearMissFlags(string $flag): void
    {
        $result = $this->runScript([
            '--manifest=' . $this->fixtureDir . '/audit-manifest-all-pass.json',
            $flag,
        ]);

        self::assertSame(2, $result['exit']);
        self::assertStringContainsString('Unknown argument: ' . $flag, $result['output']);
    }

    public function testCliHelpListsEmbedMetricsFlag(): void
    {
        $result = $this->runScript(['--help']);

        self::assertSame(0, $result['exit']);
        self::assertStringContainsString('--manifest=PATH --embed-metrics', $result['output']);
        self::assertStringContainsString('--baseline-artifacts=PATH', $result['output']);
    }

    /**
     * Builds a temp dir holding a one-entry manifest and, when asked, the
     * report its jsonPath names.
     *
     * @param \Closure(string, array<string, mixed>): void $test
     */
    private function withEmbedDir(bool $withReport, \Closure $test): void
    {
        $dir = sys_get_temp_dir() . '/lh-embed-' . bin2hex(random_bytes(8));
        self::assertTrue(mkdir($dir));
        $report = 'localhost-ibl5_index_php.report.json';
        $entry = [
            'url' => 'http://localhost:8080/ibl5/index.php',
            'isRepresentativeRun' => true,
            'summary' => ['performance' => 0.9],
            'jsonPath' => '/home/runner/work/IBL5/IBL5/ibl5/.lighthouseci/' . $report,
        ];

        try {
            file_put_contents($dir . '/manifest.json', json_encode([$entry], JSON_THROW_ON_ERROR));
            if ($withReport) {
                self::assertTrue(copy($this->fixtureDir . '/lhr-index.report.json', $dir . '/' . $report));
            }

            $test($dir, $entry);
        } finally {
            foreach (['manifest.json', $report, 'b.md'] as $file) {
                if (is_file($dir . '/' . $file)) {
                    unlink($dir . '/' . $file);
                }
            }
            rmdir($dir);
        }
    }

    /**
     * @return array{output: string, exit: int}
     */
    private function runScriptWithArtifactsContent(string $content): array
    {
        $tmp = tempnam(sys_get_temp_dir(), 'lh');
        self::assertNotFalse($tmp);

        try {
            file_put_contents($tmp, $content);

            return $this->runScript([
                '--manifest=' . $this->fixtureDir . '/audit-manifest-all-pass.json',
                '--baseline-artifacts=' . $tmp,
            ]);
        } finally {
            unlink($tmp);
        }
    }

    /**
     * @param list<string> $args
     * @return array{output: string, exit: int}
     */
    private function runScript(array $args): array
    {
        $scriptPath = realpath(__DIR__ . '/../../../bin/lighthouse-audit-report');
        self::assertNotFalse($scriptPath, 'bin/lighthouse-audit-report must exist');

        $cmd = escapeshellcmd($scriptPath);
        foreach ($args as $arg) {
            $cmd .= ' ' . escapeshellarg($arg);
        }
        $cmd .= ' 2>&1';

        $output = [];
        $exit = 0;
        exec($cmd, $output, $exit);

        return ['output' => implode("\n", $output), 'exit' => $exit];
    }

    /**
     * @return mixed
     */
    private function loadJson(string $filename): mixed
    {
        $content = file_get_contents($this->fixtureDir . '/' . $filename);
        self::assertNotFalse($content);
        $decoded = json_decode($content, true, 512, JSON_THROW_ON_ERROR);
        self::assertNotNull($decoded);
        return $decoded;
    }
}
