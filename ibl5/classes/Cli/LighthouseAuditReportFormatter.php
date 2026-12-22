<?php

declare(strict_types=1);

namespace Cli;

final class LighthouseAuditReportFormatter
{
    private \Clock\ClockInterface $clock;

    public function __construct(?\Clock\ClockInterface $clock = null)
    {
        $this->clock = $clock ?? new \Clock\SystemClock();
    }

    /**
     * @param list<array{url: string, summary: array<string, float>, metrics?: array<string, float>}> $manifest
     * @return array{title: string, body: string}
     */
    public function format(
        array $manifest,
        ?string $sha = null,
        ?string $workflowUrl = null,
        ?float $durationSeconds = null,
    ): array {
        $date = date('Y-m-d', $this->clock->now());
        $title = "Lighthouse Audit \u{2014} Week of $date";

        if ($manifest === []) {
            return [
                'title' => $title,
                'body' => "No pages were audited.\n",
            ];
        }

        $ranked = $this->rankByComposite($manifest);
        $flagged = $this->filterFlagged($ranked);

        $body = $this->renderSummary(count($manifest), $this->tallyStatuses($ranked), $this->countMissingMetrics($ranked));

        if ($flagged !== []) {
            $body .= "## Flagged Pages\n\n";
            $body .= $this->renderTable($flagged);
            $body .= "\n";
        }

        $body .= "## Full Results\n\n";
        $body .= $this->renderTable($ranked);
        $body .= "\n";

        $body .= $this->renderCaveats();
        $body .= $this->renderFooter($sha, $workflowUrl, $durationSeconds);

        return [
            'title' => $title,
            'body' => $body,
        ];
    }

    /**
     * @param list<array{url: string, summary: array<string, float>, metrics: array<string, float>, composite: float}> $ranked
     * @return array{pass: int, warn: int, error: int}
     */
    private function tallyStatuses(array $ranked): array
    {
        $tally = ['pass' => 0, 'warn' => 0, 'error' => 0];

        foreach ($ranked as $entry) {
            $status = self::classifyEntry($entry['summary'], $entry['metrics']);
            if ($status === 'error') {
                $tally['error']++;
            } elseif ($status === 'warn') {
                $tally['warn']++;
            } else {
                $tally['pass']++;
            }
        }

        return $tally;
    }

    /**
     * @param array{pass: int, warn: int, error: int} $tally
     */
    private function renderSummary(int $totalUrls, array $tally, int $missingMetrics): string
    {
        $body = "## Summary\n\n";
        $body .= "- **URLs audited:** $totalUrls\n";
        $body .= "- \u{2705} **Pass:** {$tally['pass']}\n";
        $body .= "- \u{1F7E1} **Warn:** {$tally['warn']}\n";
        $body .= "- \u{1F534} **Error:** {$tally['error']}\n";
        if ($missingMetrics > 0) {
            $body .= "- \u{26A0}\u{FE0F} **No metrics:** $missingMetrics of $totalUrls pages carry no LCP, TBT or page-weight value, "
                . "so those limits were not checked for them. A baseline made before metric capture is the usual cause; "
                . "the next baseline run fills them in.\n";
        }
        $body .= "\n";

        return $body;
    }

    private function renderCaveats(): string
    {
        $body = "## Caveats\n\n";
        $body .= "- Phase-gated modules (Draft, FreeAgency, Waivers) may render a ";
        $body .= "\"not active\" gate page \u{2014} still audited for accessibility/best-practices.\n";
        $body .= "- All pages audited in anonymous context (no authenticated user).\n\n";

        return $body;
    }

    private function renderFooter(?string $sha, ?string $workflowUrl, ?float $durationSeconds): string
    {
        $footer = "---\n\n";
        $footerParts = [];
        if ($sha !== null) {
            $footerParts[] = "Commit: `$sha`";
        }
        if ($workflowUrl !== null) {
            $footerParts[] = "[Workflow run]($workflowUrl)";
        }
        if ($durationSeconds !== null) {
            $minutes = (int) ($durationSeconds / 60);
            $footerParts[] = "Duration: {$minutes}m";
        }
        if ($footerParts !== []) {
            $footer .= implode(' | ', $footerParts) . "\n";
        }

        return $footer;
    }

    /**
     * @param list<array{url: string, summary: array<string, float>, metrics?: array<string, float>}> $manifest
     * @return list<array{url: string, summary: array<string, float>, metrics: array<string, float>, composite: float}>
     */
    private function rankByComposite(array $manifest): array
    {
        $ranked = [];
        foreach ($manifest as $entry) {
            $scores = [];
            foreach (LighthouseThresholds::CATEGORIES as $cat) {
                if (isset($entry['summary'][$cat])) {
                    $scores[] = $entry['summary'][$cat];
                }
            }
            $composite = $scores !== [] ? array_sum($scores) / count($scores) : 0.0;
            $ranked[] = [
                'url' => $entry['url'],
                'summary' => $entry['summary'],
                'metrics' => $entry['metrics'] ?? [],
                'composite' => $composite,
            ];
        }

        usort($ranked, static fn(array $a, array $b): int => $a['composite'] <=> $b['composite']);

        return $ranked;
    }

    /**
     * @param list<array{url: string, summary: array<string, float>, metrics: array<string, float>, composite: float}> $ranked
     * @return list<array{url: string, summary: array<string, float>, metrics: array<string, float>, composite: float}>
     */
    private function filterFlagged(array $ranked): array
    {
        $flagged = [];
        foreach ($ranked as $entry) {
            if (self::classifyEntry($entry['summary'], $entry['metrics']) !== 'pass') {
                $flagged[] = $entry;
            }
        }

        return $flagged;
    }

    /**
     * @param array<string, float> $summary
     * @param array<string, float> $metrics
     */
    private static function classifyEntry(array $summary, array $metrics): string
    {
        $metricStatuses = [];
        foreach (LighthouseThresholds::METRIC_LIMITS as $auditId => $limit) {
            $value = $metrics[$auditId] ?? null;
            if ($value !== null) {
                $metricStatuses[] = self::overLimitStatus($limit['level'], $value, $limit['maxNumericValue']);
            }
        }

        foreach (LighthouseThresholds::THRESHOLDS as $category => $threshold) {
            $score = $summary[$category] ?? null;
            if ($score === null) {
                continue;
            }
            if ($threshold['level'] === 'error' && $score < $threshold['minScore']) {
                return 'error';
            }
        }

        if (in_array('error', $metricStatuses, true)) {
            return 'error';
        }

        foreach (LighthouseThresholds::THRESHOLDS as $category => $threshold) {
            $score = $summary[$category] ?? null;
            if ($score === null) {
                continue;
            }
            if ($score < $threshold['minScore']) {
                return 'warn';
            }
        }

        return in_array('warn', $metricStatuses, true) ? 'warn' : 'pass';
    }

    /**
     * @param list<array{url: string, summary: array<string, float>, metrics: array<string, float>, composite: float}> $entries
     */
    private function renderTable(array $entries): string
    {
        $header = "| URL | Performance | Accessibility | Best Practices | LCP | TBT | Page Weight | Composite |\n";
        $header .= "|-----|------------|---------------|----------------|-----|-----|-------------|----------|\n";

        $rows = '';
        foreach ($entries as $entry) {
            $shortUrl = $this->shortenUrl($entry['url']);
            $cells = [];
            foreach (LighthouseThresholds::CATEGORIES as $category) {
                $score = $entry['summary'][$category] ?? null;
                if ($score === null) {
                    $cells[] = 'n/a';
                    continue;
                }
                $cells[] = $this->formatCell($category, $score);
            }
            foreach (LighthouseThresholds::METRIC_LIMITS as $auditId => $limit) {
                $value = $entry['metrics'][$auditId] ?? null;
                $cells[] = $value === null ? 'n/a' : $this->formatMetricCell($auditId, $value, $limit);
            }
            $compositeStr = sprintf('%.2f', $entry['composite']);
            $rows .= "| `$shortUrl` | " . implode(' | ', $cells) . " | $compositeStr |\n";
        }

        return $header . $rows;
    }

    private function formatCell(string $category, float $score): string
    {
        $threshold = LighthouseThresholds::THRESHOLDS[$category] ?? null;
        if ($threshold === null) {
            return sprintf('%.2f', $score);
        }

        $scoreStr = sprintf('%.2f', $score);

        $isErrorViolation = $threshold['level'] === 'error'
            && $score < $threshold['minScore'];
        $isWarnViolation = $score < $threshold['minScore'];

        if ($isErrorViolation) {
            return "\u{1F534} " . $scoreStr;
        }
        if ($isWarnViolation) {
            return "\u{1F7E1} " . $scoreStr;
        }

        return $scoreStr;
    }

    /**
     * @param array{level: string, maxNumericValue: float} $limit
     */
    private function formatMetricCell(string $auditId, float $value, array $limit): string
    {
        $text = $auditId === 'total-byte-weight'
            ? sprintf('%.2f MB', $value / 1_000_000)
            : sprintf('%d ms', (int) round($value));
        $status = self::overLimitStatus($limit['level'], $value, $limit['maxNumericValue']);
        if ($status === 'error') {
            return "\u{1F534} " . $text;
        }
        if ($status === 'warn') {
            return "\u{1F7E1} " . $text;
        }

        return $text;
    }

    /**
     * Over means strictly above the limit, as lhci's maxNumericValue reads it.
     */
    private static function overLimitStatus(string $level, float $value, float $max): string
    {
        if ($value <= $max) {
            return 'pass';
        }

        return $level === 'error' ? 'error' : 'warn';
    }

    /**
     * @param list<array{url: string, summary: array<string, float>, metrics: array<string, float>, composite: float}> $ranked
     */
    private function countMissingMetrics(array $ranked): int
    {
        $missing = 0;
        foreach ($ranked as $entry) {
            if (array_diff_key(LighthouseThresholds::METRIC_LIMITS, $entry['metrics']) !== []) {
                $missing++;
            }
        }

        return $missing;
    }

    private function shortenUrl(string $url): string
    {
        $parsed = parse_url($url);
        $path = $parsed['path'] ?? '/';
        $query = isset($parsed['query']) ? '?' . $parsed['query'] : '';

        $short = $path . $query;

        if (str_starts_with($short, '/ibl5')) {
            $short = substr($short, 5);
        }

        return $short !== '' ? $short : '/';
    }
}
