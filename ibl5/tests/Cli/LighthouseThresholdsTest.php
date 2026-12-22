<?php

declare(strict_types=1);

namespace Tests\Cli;

use Cli\LighthouseThresholds;
use PHPUnit\Framework\Attributes\Group;
use PHPUnit\Framework\TestCase;

#[Group('cli')]
final class LighthouseThresholdsTest extends TestCase
{
    /**
     * Returns its argument typed as mixed so PHPStan does not constant-fold an
     * assertion that compares class constants.
     */
    private static function unfoldedConstant(mixed $value): mixed
    {
        return $value;
    }

    public function testPerformanceThreshold(): void
    {
        $thresholds = LighthouseThresholds::THRESHOLDS;

        self::assertArrayHasKey('performance', $thresholds);
        self::assertGreaterThan(0.0, self::unfoldedConstant($thresholds['performance']['minScore']));
        self::assertContains($thresholds['performance']['level'], ['error', 'warn']);
    }

    public function testAccessibilityThreshold(): void
    {
        $thresholds = LighthouseThresholds::THRESHOLDS;

        self::assertArrayHasKey('accessibility', $thresholds);
        self::assertGreaterThan(0.0, self::unfoldedConstant($thresholds['accessibility']['minScore']));
        self::assertContains($thresholds['accessibility']['level'], ['error', 'warn']);
    }

    public function testBestPracticesThreshold(): void
    {
        $thresholds = LighthouseThresholds::THRESHOLDS;

        self::assertArrayHasKey('best-practices', $thresholds);
        self::assertGreaterThan(0.0, self::unfoldedConstant($thresholds['best-practices']['minScore']));
        self::assertContains($thresholds['best-practices']['level'], ['error', 'warn']);
    }

    public function testRegressionThreshold(): void
    {
        self::assertGreaterThan(0.0, self::unfoldedConstant(LighthouseThresholds::REGRESSION_THRESHOLD));
        self::assertLessThan(1.0, self::unfoldedConstant(LighthouseThresholds::REGRESSION_THRESHOLD));
    }

    public function testCategories(): void
    {
        self::assertContains('performance', LighthouseThresholds::CATEGORIES);
        self::assertContains('accessibility', LighthouseThresholds::CATEGORIES);
        self::assertContains('best-practices', LighthouseThresholds::CATEGORIES);
    }

    public function testMetricLimits(): void
    {
        self::assertSame(
            [
                'largest-contentful-paint' => ['level' => 'warn', 'maxNumericValue' => 4000.0],
                'total-blocking-time' => ['level' => 'warn', 'maxNumericValue' => 600.0],
                'total-byte-weight' => ['level' => 'warn', 'maxNumericValue' => 3500000.0],
            ],
            self::unfoldedConstant(LighthouseThresholds::METRIC_LIMITS)
        );
        // 2500.0 is Lighthouse's "good" LCP cutoff. ADR-0345 picks the looser "poor" one.
        self::assertGreaterThan(
            2500.0,
            self::unfoldedConstant(LighthouseThresholds::METRIC_LIMITS['largest-contentful-paint']['maxNumericValue'])
        );
    }

    /**
     * The weekly audit report reads THRESHOLDS; a local `lhci autorun` reads
     * .lighthouserc.json. Both must hold the same floors (ADR-0345).
     */
    public function testLighthouseRcAssertionsMatchThresholds(): void
    {
        $raw = file_get_contents(__DIR__ . '/../../.lighthouserc.json');
        self::assertIsString($raw, '.lighthouserc.json must be readable');

        $decoded = json_decode($raw, true);
        self::assertIsArray($decoded);
        self::assertIsArray($decoded['ci'] ?? null);
        self::assertIsArray($decoded['ci']['assert'] ?? null);
        $assertions = $decoded['ci']['assert']['assertions'] ?? null;
        self::assertIsArray($assertions);

        $categoriesFromRc = [];
        $metricsFromRc = [];
        foreach ($assertions as $key => $rule) {
            self::assertIsString($key);
            self::assertIsArray($rule);
            self::assertIsArray($rule[1] ?? null);
            if (str_starts_with($key, 'categories:')) {
                $categoriesFromRc[substr($key, strlen('categories:'))] = [
                    'level' => $rule[0],
                    'minScore' => (float) $rule[1]['minScore'],
                ];
                continue;
            }
            $metricsFromRc[$key] = [
                'level' => $rule[0],
                'maxNumericValue' => (float) $rule[1]['maxNumericValue'],
            ];
        }

        self::assertSame(
            LighthouseThresholds::THRESHOLDS,
            $categoriesFromRc,
            '.lighthouserc.json categories:* assertions must stay equal to LighthouseThresholds::THRESHOLDS'
        );
        self::assertSame(
            LighthouseThresholds::METRIC_LIMITS,
            $metricsFromRc,
            '.lighthouserc.json audit-id assertions must stay equal to LighthouseThresholds::METRIC_LIMITS'
        );
    }
}
