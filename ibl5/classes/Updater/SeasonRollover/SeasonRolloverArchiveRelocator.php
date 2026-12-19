<?php

declare(strict_types=1);

namespace Updater\SeasonRollover;

use BulkImport\BackupArchiveLocator;

/**
 * Moves the save that triggered a season rollover into the target season's
 * backups folder, so the pipeline steps that read the new season's folder
 * import it and the prior season's folder keeps its own latest save.
 *
 * Filesystem only: holds no DB handle, reads no request data, renders nothing.
 */
final class SeasonRolloverArchiveRelocator
{
    public function __construct(private readonly string $basePath)
    {
    }

    /**
     * @return string|null the save's new path, or null when nothing had to move
     * @throws \RuntimeException when the move cannot finish; the caller must not write the season
     */
    public function relocate(SeasonRolloverDecisionResult $decision): ?string
    {
        if (!$decision->shouldWrite() || $decision->archivePath === null || $decision->targetYear === null) {
            return null;
        }

        $source = $decision->archivePath;
        $backupsRoot = $this->basePath . '/backups';
        $targetDir = $backupsRoot . '/' . BackupArchiveLocator::seasonLabel($decision->targetYear - 1, $decision->targetYear);

        if (!is_file($source)) {
            throw new \RuntimeException(sprintf('Rollover save %s is missing, so it was not moved to %s. Run the update again.', $source, $targetDir));
        }
        if (realpath(dirname($source)) === realpath($targetDir)) {
            return null;
        }
        if (realpath(dirname($source, 2)) !== realpath($backupsRoot)) {
            throw new \RuntimeException(sprintf('Rollover save %s is outside %s, so it was not moved.', $source, $backupsRoot));
        }
        if (file_exists($targetDir) && !is_dir($targetDir)) {
            throw new \RuntimeException(sprintf('%s is not a folder, so rollover save %s was not moved into it.', $targetDir, basename($source)));
        }
        if (!is_dir($targetDir) && !mkdir($targetDir, 0775, true)) {
            throw new \RuntimeException(sprintf('Could not create %s for rollover save %s.', $targetDir, basename($source)));
        }

        $target = $targetDir . '/' . basename($source);
        if (file_exists($target)) {
            throw new \RuntimeException(sprintf('%s already holds %s, so the rollover save was not moved.', $targetDir, basename($source)));
        }
        if (!rename($source, $target)) {
            throw new \RuntimeException(sprintf('Could not move rollover save %s to %s.', $source, $target));
        }

        return $target;
    }
}
