<?php

declare(strict_types=1);

namespace Cli;

final class LighthouseThresholds
{
    /** @var array<string, array{level: string, minScore: float}> */
    public const THRESHOLDS = [
        'performance' => ['level' => 'warn', 'minScore' => 0.7],
        'accessibility' => ['level' => 'error', 'minScore' => 0.93],
        'best-practices' => ['level' => 'warn', 'minScore' => 0.9],
    ];

    /**
     * Lighthouse audit id => level and upper limit on audits.<id>.numericValue.
     * LCP and TBT are milliseconds, total-byte-weight is bytes. The audit-id
     * assertions in .lighthouserc.json mirror this (ADR-0345 addendum 2026-12-19).
     *
     * @var array<string, array{level: string, maxNumericValue: float}>
     */
    public const METRIC_LIMITS = [
        'largest-contentful-paint' => ['level' => 'warn', 'maxNumericValue' => 4000.0],
        'total-blocking-time' => ['level' => 'warn', 'maxNumericValue' => 600.0],
        'total-byte-weight' => ['level' => 'warn', 'maxNumericValue' => 3500000.0],
    ];

    public const REGRESSION_THRESHOLD = 0.03;

    /** @var list<string> */
    public const CATEGORIES = ['performance', 'accessibility', 'best-practices'];
}
