<?php

declare(strict_types=1);

namespace Tests\Cli;

use Cli\LighthouseManifestMetrics;
use PHPUnit\Framework\Attributes\Group;
use PHPUnit\Framework\TestCase;

#[Group('cli')]
final class LighthouseManifestMetricsTest extends TestCase
{
    private const URL = 'http://localhost:8080/ibl5/index.php';

    private string $fixtureDir;

    protected function setUp(): void
    {
        $resolved = realpath(__DIR__ . '/../fixtures/lighthouse');
        self::assertNotFalse($resolved, 'Lighthouse fixture directory must exist');
        $this->fixtureDir = $resolved;
    }

    public function testEmbedReadsNumericValuesFromReportBesideManifest(): void
    {
        $entry = [
            'url' => self::URL,
            'summary' => ['performance' => 0.9],
            'jsonPath' => '/home/runner/work/IBL5/IBL5/ibl5/.lighthouseci/lhr-index.report.json',
        ];

        $result = (new LighthouseManifestMetrics())->embed([$entry], $this->fixtureDir);

        self::assertSame(
            $entry + ['metrics' => [
                'largest-contentful-paint' => 1404.6,
                'total-blocking-time' => 12.5,
                'total-byte-weight' => 2091034.0,
            ]],
            $result['manifest'][0]
        );
        self::assertSame([], $result['warnings']);
    }

    public function testEmbedOmitsMetricsWhenReportMissing(): void
    {
        $entry = [
            'url' => self::URL,
            'jsonPath' => '/home/runner/work/IBL5/IBL5/ibl5/.lighthouseci/absent.report.json',
        ];

        $result = (new LighthouseManifestMetrics())->embed([$entry], $this->fixtureDir);

        self::assertArrayNotHasKey('metrics', $result['manifest'][0]);
        self::assertSame(['No readable Lighthouse report for ' . self::URL], $result['warnings']);
    }

    public function testEmbedKeepsGoingAfterEntriesWithoutReport(): void
    {
        $noPath = ['url' => self::URL];
        $emptyPath = ['jsonPath' => ''];
        $good = ['url' => self::URL, 'jsonPath' => '/ci/lhr-index.report.json'];

        $result = (new LighthouseManifestMetrics())->embed([$noPath, $emptyPath, $good], $this->fixtureDir);

        self::assertCount(3, $result['manifest']);
        self::assertSame($noPath, $result['manifest'][0]);
        self::assertSame($emptyPath, $result['manifest'][1]);
        self::assertArrayHasKey('metrics', $result['manifest'][2]);
        self::assertSame(
            [
                'No readable Lighthouse report for ' . self::URL,
                'No readable Lighthouse report for (entry without url)',
            ],
            $result['warnings']
        );
    }

    public function testEmbedOmitsMetricsWhenReportIsNotJson(): void
    {
        $report = tempnam(sys_get_temp_dir(), 'lh');
        self::assertNotFalse($report);

        try {
            file_put_contents($report, '{not json');

            $result = (new LighthouseManifestMetrics())->embed(
                [['url' => self::URL, 'jsonPath' => $report]],
                dirname($report),
            );

            self::assertArrayNotHasKey('metrics', $result['manifest'][0]);
            self::assertSame(['No readable Lighthouse report for ' . self::URL], $result['warnings']);
        } finally {
            unlink($report);
        }
    }

    public function testEmbedRejectsReportsNestedPastTheDepthLimit(): void
    {
        $report = tempnam(sys_get_temp_dir(), 'lh');
        self::assertNotFalse($report);
        $manifest = [['url' => self::URL, 'jsonPath' => $report]];
        // json_decode counts the innermost value as a level, so depth 512 allows 511 nested arrays.

        try {
            file_put_contents($report, str_repeat('[', 511) . str_repeat(']', 511));
            $atLimit = (new LighthouseManifestMetrics())->embed($manifest, dirname($report));

            file_put_contents($report, str_repeat('[', 512) . str_repeat(']', 512));
            $overLimit = (new LighthouseManifestMetrics())->embed($manifest, dirname($report));

            self::assertSame([], $atLimit['warnings']);
            self::assertSame(['No readable Lighthouse report for ' . self::URL], $overLimit['warnings']);
        } finally {
            unlink($report);
        }
    }

    public function testExtractSkipsNonNumericAuditValues(): void
    {
        $report = ['audits' => [
            'largest-contentful-paint' => ['numericValue' => "1404"],
            'total-blocking-time' => ['numericUnit' => 'millisecond'],
            'total-byte-weight' => ['numericValue' => 0],
        ]];

        self::assertSame(['total-byte-weight' => 0.0], LighthouseManifestMetrics::extract($report));
        self::assertSame([], LighthouseManifestMetrics::extract(['audits' => 'x']));
    }

    public function testWorkflowsEmbedMetricsAfterRepresentativeFilter(): void
    {
        $workflows = [
            'lighthouse-baseline.yml' => '--manifest=.lighthouseci/manifest.json --embed-metrics',
            'lighthouse-audit.yml' => '--manifest=.lighthouseci/manifest-filtered.json --embed-metrics',
        ];

        foreach ($workflows as $name => $arguments) {
            $path = realpath(__DIR__ . '/../../../.github/workflows/' . $name);
            self::assertNotFalse($path, $name . ' must exist');
            $yaml = (string) file_get_contents($path);

            $embed = strpos($yaml, '../bin/lighthouse-audit-report ' . $arguments);
            $filter = strpos($yaml, 'select(.isRepresentativeRun == true)');
            self::assertIsInt($embed, $name . ' must run the embed step');
            self::assertIsInt($filter, $name . ' must filter representative runs');
            self::assertGreaterThan($filter, $embed, $name . ' must embed after the filter');

            if ($name === 'lighthouse-baseline.yml') {
                $upload = strpos($yaml, 'name: Upload baseline manifest');
                self::assertIsInt($upload);
                self::assertLessThan($upload, $embed, $name . ' must embed before the upload');
            }
        }
    }
}
