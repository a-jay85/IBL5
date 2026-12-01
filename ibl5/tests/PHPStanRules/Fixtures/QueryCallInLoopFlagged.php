<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\QueryCallInLoopFlagged;

final class ExportService
{
    /** @return list<array<string, mixed>> */
    public function buildRows(): array
    {
        return [];
    }

    /** @return list<array<string, mixed>> */
    public function getAllPlayersForExport(): array
    {
        return [];
    }

    public function exportCount(): int
    {
        return 0;
    }

    public static function exportStatic(): void
    {
    }
}

final class ExportWorker
{
    public function __construct(
        private ExportService $export,
        private ?ExportService $maybe,
    ) {
    }

    /** @param list<int> $ids */
    public function tick(array $ids): void
    {
        foreach ($ids as $id) {
            try {
                $rows = $this->export->buildRows(); // flagged
            } catch (\Throwable $e) {
                break;
            }
        }
        $i = 0;
        while ($i < 3) {
            $this->export->getAllPlayersForExport(); // flagged
            $i++;
        }
        for ($j = 0; $j < $this->export->exportCount(); $j++) { // flagged
            $this->maybe?->buildRows(); // flagged
        }
        do {
            ExportService::exportStatic(); // flagged
        } while ($i < 0);
    }
}

final class RecordGamesRepository extends \Database\BaseMysqliRepository
{
    /**
     * @param list<string> $stats
     * @return array<int|string, mixed>
     */
    public function findRecordGames(array $stats): array
    {
        $out = [];
        foreach ($stats as $stat) {
            $out[$stat] = $this->fetchAll('SELECT ?', 's', $stat); // flagged
        }
        while ($this->fetchOne('SELECT 1') !== null) { // flagged
            break;
        }
        foreach ($stats as $stat) {
            foreach ($this->fetchAll('SELECT ?', 's', $stat) as $row) { // flagged
                $out[] = $this->fetchOne('SELECT ?', 's', $stat); // flagged
            }
        }
        return $out;
    }
}
