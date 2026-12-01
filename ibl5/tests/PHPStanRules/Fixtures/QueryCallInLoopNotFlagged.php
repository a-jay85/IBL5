<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\QueryCallInLoopNotFlagged;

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

    public function exporter(): void
    {
    }

    public function exported(): void
    {
    }

    public function buildRowsCount(): int
    {
        return 0;
    }

    public function reportForExporting(): void
    {
    }
}

final class OnceWorker
{
    public function __construct(private ExportService $export)
    {
    }

    /** @param list<int> $ids */
    public function run(array $ids): void
    {
        $this->export->buildRows();
        foreach ($this->export->buildRows() as $row) {
        }
        for ($n = $this->export->exportCount(); $n > 0; $n--) {
        }
        foreach ($ids as $id) {
            $build = function (): array {
                return $this->export->buildRows();
            };
            $players = fn (): array => $this->export->getAllPlayersForExport();
            $this->export->exporter();
            $this->export->exported();
            $this->export->buildRowsCount();
            $this->export->reportForExporting();
            $name = 'buildRows';
            $this->export->$name();
        }
    }
}

final class LookalikeRepository
{
    /** @return list<array<string, mixed>> */
    public function fetchAll(string $query): array
    {
        return [];
    }

    /** @param list<int> $ids */
    public function load(array $ids): void
    {
        foreach ($ids as $id) {
            $this->fetchAll('SELECT 1');
        }
    }
}

final class OtherReceiverRepository extends \Database\BaseMysqliRepository
{
    /** @param list<int> $ids */
    public function load(LookalikeRepository $other, array $ids): void
    {
        foreach ($ids as $id) {
            $other->fetchAll('SELECT 1');
            $this->execute('UPDATE t SET c = ?', 'i', $id);
        }
    }
}
