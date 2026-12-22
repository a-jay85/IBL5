<?php

declare(strict_types=1);

namespace Cli;

/**
 * Copies LCP, TBT and page weight from each Lighthouse report into its
 * manifest entry, so the numbers travel inside manifest.json to the weekly
 * audit's baseline path (backlog#2389).
 */
final class LighthouseManifestMetrics
{
    /**
     * Reads each report by the basename of its jsonPath inside $reportDir,
     * because the absolute runner path in jsonPath never exists on the reader.
     *
     * @param list<array<string, mixed>> $manifest
     * @return array{manifest: list<array<string, mixed>>, warnings: list<string>}
     */
    public function embed(array $manifest, string $reportDir): array
    {
        $out = [];
        $warnings = [];
        foreach ($manifest as $entry) {
            $jsonPath = $entry['jsonPath'] ?? null;
            $report = is_string($jsonPath) && $jsonPath !== ''
                ? $this->readReport($reportDir . '/' . basename($jsonPath))
                : null;
            if ($report === null) {
                $url = $entry['url'] ?? null;
                $warnings[] = 'No readable Lighthouse report for ' . (is_string($url) ? $url : '(entry without url)');
                $out[] = $entry;
                continue;
            }
            $entry['metrics'] = self::extract($report);
            $out[] = $entry;
        }

        return ['manifest' => $out, 'warnings' => $warnings];
    }

    /**
     * @param array<mixed> $report
     * @return array<string, float>
     */
    public static function extract(array $report): array
    {
        $audits = $report['audits'] ?? null;
        if (!is_array($audits)) {
            return [];
        }
        $metrics = [];
        foreach (array_keys(LighthouseThresholds::METRIC_LIMITS) as $auditId) {
            $audit = $audits[$auditId] ?? null;
            $value = is_array($audit) ? ($audit['numericValue'] ?? null) : null;
            if (!is_int($value) && !is_float($value)) {
                continue;
            }
            $metrics[$auditId] = (float) $value;
        }

        return $metrics;
    }

    /**
     * @return array<mixed>|null
     */
    private function readReport(string $path): ?array
    {
        if (!is_file($path)) {
            return null;
        }
        $raw = file_get_contents($path);
        if ($raw === false) {
            return null;
        }
        try {
            $decoded = json_decode($raw, true, 512, JSON_THROW_ON_ERROR);
        } catch (\JsonException) {
            // A truncated report counts as unreadable: embed() warns and moves on.
            return null;
        }

        return is_array($decoded) ? $decoded : null;
    }
}
