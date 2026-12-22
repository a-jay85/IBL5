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

    public function testExtractSkipsNonNumericAuditValues(): void
    {
        $report = ['audits' => [
            'largest-contentful-paint' => ['numericValue' => '1404'],
            'total-blocking-time' => ['numericUnit' => 'millisecond'],
            'total-byte-weight' => ['numericValue' => 0],
        ]];

        self::assertSame(['total-byte-weight' => 0.0], LighthouseManifestMetrics::extract($report));
        self::assertSame([], LighthouseManifestMetrics::extract(['audits' => 'x']));
    }
}
