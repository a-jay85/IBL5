<?php

declare(strict_types=1);

namespace BulkImport;

/**
 * Season archives whose IBL5.plr is a copy of an earlier season's player lines.
 * Keyed by ImportEntry::$sourceLabel (archive filename without extension).
 * FileTypeHandler skips the .plr of every listed archive before any parse, so a bulk
 * re-import writes none of their rows (the 97-98 ones are what migration 224 deleted)
 * and SnapshotPriorSeasonCopyGuard never fails the run over them.
 * An unlisted stale copy reaches SnapshotPriorSeasonCopyGuard and fails the import.
 */
final class KnownStaleSnapshotArchives
{
    /** @var array<string, string> sourceLabel => reason */
    private const STALE_ARCHIVES = [
        '97-98_30_playoffs-rd1-gm4-7' => 'Its IBL5.plr holds the 1996-97 player lines (346 of 346 played rows equal a 1997 snapshot), and RefreshIblHistStep would rank them into 1998 ibl_hist. Migration 224 deletes the rows it wrote.',
        '07-08_36_playoffs' => 'Its IBL5.plr holds the 2006-07 player lines (349 of 349 played rows equal 06-07_36_finals).',
    ];

    /** Returns why the archive is skipped, or null when it imports normally. */
    public static function reasonFor(string $sourceLabel): ?string
    {
        return self::STALE_ARCHIVES[$sourceLabel] ?? null;
    }
}
