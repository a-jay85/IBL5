<?php

declare(strict_types=1);

namespace PlrParser\Contracts;

/**
 * Repository interface for PLR file database operations.
 */
interface PlrParserRepositoryInterface
{
    /**
     * Upsert a player record into `ibl_plr`.
     *
     * @param array<string, int|string|float> $data Column-value pairs for the player
     * @return int Number of affected rows
     */
    public function upsertPlayer(array $data): int;

    /**
     * Upsert a player rating snapshot into `ibl_plr_snapshots`.
     *
     * @param array<string, int|string> $data Column-value pairs for the snapshot
     * @return int Number of affected rows
     */
    public function upsertSnapshot(array $data): int;

    /**
     * Promote a finished season's 'mid-season' snapshots to 'end-of-season'.
     *
     * @param int $priorYear Season ending year of the finished season
     * @return int Rows promoted (0 when already promoted or nothing to copy)
     */
    public function promotePriorSeasonSnapshots(int $priorYear): int;

    /**
     * Load every snapshot row for one season and phase, keyed by pid.
     *
     * @param int $seasonYear Season ending year
     * @param string $phase snapshot_phase value, e.g. 'preseason'
     * @return array<int, array<string, mixed>> Rows keyed by pid; empty when none exist
     */
    public function getSnapshotsByPhase(int $seasonYear, string $phase): array;

    /**
     * Prior-season stat lines keyed by pid, one entry per snapshot row of that season
     * (a pid holds one line per phase). Each line carries the seven columns of
     * SnapshotPriorSeasonCopyGuard::COMPARED_COLUMNS as ints.
     *
     * @return array<int, list<array<string, int>>>
     */
    public function getPriorSeasonStatLines(int $priorYear): array;
}
