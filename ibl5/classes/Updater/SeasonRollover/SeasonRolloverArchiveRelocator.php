<?php

declare(strict_types=1);

namespace Updater\SeasonRollover;

use BulkImport\BackupArchiveLocator;
use BulkImport\Contracts\ArchiveExtractorInterface;
use LeagueConfig\LgeFileParser;

/**
 * Moves the save that triggered a season rollover, and every other save in the
 * current-season folder that declares the target season, into the target
 * season's backups folder. The pipeline steps that read the new season's folder
 * then import it, and the prior season's folder keeps its own latest save.
 *
 * Filesystem only: holds no DB handle, reads no request data, renders nothing.
 */
final class SeasonRolloverArchiveRelocator
{
    public function __construct(
        private readonly string $basePath,
        private readonly ArchiveExtractorInterface $extractor,
        private readonly string $filePrefix,
    ) {
    }

    /**
     * @return string|null the save's new path, or null when it did not move
     * @throws \RuntimeException when the move cannot finish; the caller must not write the season
     */
    public function relocate(SeasonRolloverDecisionResult $decision): ?string
    {
        if (!$decision->shouldWrite() || $decision->archivePath === null || $decision->targetYear === null) {
            return null;
        }

        $source = $decision->archivePath;
        $targetYear = $decision->targetYear;
        $backupsRoot = $this->basePath . '/backups';
        $targetDir = $backupsRoot . '/' . BackupArchiveLocator::seasonLabel($targetYear - 1, $targetYear);
        $currentDir = $backupsRoot . '/' . BackupArchiveLocator::seasonLabel($targetYear - 2, $targetYear - 1);

        if (!is_file($source)) {
            throw new \RuntimeException(sprintf('Rollover save %s is missing, so it was not moved to %s. Run the update again.', $source, $targetDir));
        }

        $chosenMoves = realpath(dirname($source)) !== realpath($targetDir);
        if ($chosenMoves && realpath(dirname($source, 2)) !== realpath($backupsRoot)) {
            throw new \RuntimeException(sprintf('Rollover save %s is outside %s, so it was not moved.', $source, $backupsRoot));
        }

        $siblings = $this->nextSeasonSaves($currentDir, $source, $targetYear);
        // An empty list means the chosen save already sits in the target folder,
        // so every check below passes and the method returns null.
        $moves = $chosenMoves ? [$source, ...$siblings] : $siblings;

        if (file_exists($targetDir) && !is_dir($targetDir)) {
            throw new \RuntimeException(sprintf('%s is not a folder, so rollover save %s was not moved into it.', $targetDir, basename($source)));
        }

        foreach ($moves as $save) {
            if (file_exists($targetDir . '/' . basename($save))) {
                throw new \RuntimeException(sprintf('%s already holds %s, so the rollover save was not moved.', $targetDir, basename($save)));
            }
        }

        $chosenMtime = filemtime($source);
        foreach ($siblings as $sibling) {
            if (filemtime($sibling) > $chosenMtime) {
                throw new \RuntimeException(sprintf('%s is newer than rollover save %s, so neither was moved to %s. Move it out of %s and run the update again.', basename($sibling), basename($source), $targetDir, $currentDir));
            }
        }

        if (!is_dir($targetDir) && !mkdir($targetDir, 0775, true)) {
            throw new \RuntimeException(sprintf('Could not create %s for rollover save %s.', $targetDir, basename($source)));
        }

        // The chosen save moves first, so a retry after a failed sibling move
        // still finds it as the next folder's newest save.
        $chosenTarget = null;
        foreach ($moves as $save) {
            $target = $targetDir . '/' . basename($save);
            if (!rename($save, $target)) {
                throw new \RuntimeException(sprintf('Could not move rollover save %s to %s.', $save, $target));
            }
            if ($save === $source) {
                $chosenTarget = $target;
            }
        }

        return $chosenTarget;
    }

    /**
     * Saves in the current-season folder whose .lge declares the target season.
     * A save with no readable .lge, or any other season, stays where it is.
     *
     * @return list<string>
     */
    private function nextSeasonSaves(string $currentDir, string $chosen, int $targetYear): array
    {
        if (!is_dir($currentDir)) {
            return [];
        }
        $chosenReal = realpath($chosen);
        $saves = [];
        $files = glob($currentDir . '/*.{zip,rar,ZIP,RAR}', GLOB_BRACE);
        foreach ($files === false ? [] : $files as $path) {
            if (realpath($path) === $chosenReal) {
                continue;
            }
            $contents = $this->extractor->extractToString($path, $this->filePrefix . '.lge');
            if ($contents === false) {
                continue;
            }
            $meta = LgeFileParser::parseSeasonMetadata($contents);
            if ($meta['season_ending_year'] === $targetYear) {
                $saves[] = $path;
            }
        }

        return $saves;
    }
}
