<?php

declare(strict_types=1);

namespace Updater\SeasonRollover;

use BulkImport\BackupArchiveLocator;
use BulkImport\Contracts\ArchiveExtractorInterface;
use BulkImport\Contracts\BackupArchiveLocatorInterface;
use LeagueConfig\LgeFileParser;

/**
 * Reads the most-recent backup archive for the current or next season and decides
 * whether an automatic season rollover is needed.
 *
 * The class has no knowledge of the database, $_POST, or any Season object.
 * Callers own skip-condition checks; this class only reads the filesystem and decides.
 */
final class SeasonRolloverDetector
{
    /** Phase name used when the .lge season_number and archive filename both fail to identify the phase. */
    public const DEFAULT_PHASE = 'Preseason';

    public function __construct(
        private readonly BackupArchiveLocatorInterface $locator,
        private readonly ArchiveExtractorInterface $extractor,
        private readonly string $basePath,
        private readonly string $filePrefix,
    ) {
    }

    /**
     * Detect whether a season rollover is required based on the latest backup archive.
     *
     * The next-season backup folder is checked first; if it contains an archive, that
     * archive wins — a freshly-uploaded new-season file lands in a folder the current
     * season settings would never look at, so the dual-folder peek is the whole point.
     */
    public function detect(int $currentBeginningYear, int $currentEndingYear, string $sitePhase): SeasonRolloverDecisionResult
    {
        $currentDir = $this->basePath . '/backups/' . BackupArchiveLocator::seasonLabel($currentBeginningYear, $currentEndingYear);
        $nextDir    = $this->basePath . '/backups/' . BackupArchiveLocator::seasonLabel($currentEndingYear, $currentEndingYear + 1);

        $archivePath = $this->locator->findLatestArchive($nextDir);
        $fromNextDir = $archivePath !== null;
        if ($archivePath === null) {
            $archivePath = $this->locator->findLatestArchive($currentDir);
        }

        if ($archivePath === null) {
            return SeasonRolloverDecisionResult::noOp(sprintf(
                'No backup archive found in %s or %s; skipping rollover detection.',
                $nextDir,
                $currentDir,
            ));
        }

        $decision = $this->decideForArchive($archivePath, $currentEndingYear, $sitePhase);
        if ($decision === null) {
            return SeasonRolloverDecisionResult::noOp(sprintf(
                'Archive %s contains no %s.lge; skipping rollover detection.',
                basename($archivePath),
                $this->filePrefix,
            ));
        }

        $decision = $decision->withArchive($archivePath);
        if ($decision->outcome !== RolloverOutcome::Refused) {
            return $decision;
        }

        $name = basename($archivePath);
        $currentLabel = BackupArchiveLocator::seasonLabel($currentBeginningYear, $currentEndingYear);
        $nextLabel = BackupArchiveLocator::seasonLabel($currentEndingYear, $currentEndingYear + 1);

        if ($fromNextDir) {
            // The run imports the current folder's save, so that one must pass the same check.
            $currentPath = $this->locator->findLatestArchive($currentDir);
            $currentDecision = $currentPath === null
                ? null
                : $this->decideForArchive($currentPath, $currentEndingYear, $sitePhase);

            if ($currentPath === null || $currentDecision?->outcome !== RolloverOutcome::Refused) {
                return SeasonRolloverDecisionResult::refuse(sprintf(
                    '%s Save %s in backups/%s/ was not imported, and this run used only the saves in backups/%s/.',
                    $decision->reason,
                    $name,
                    $nextLabel,
                    $currentLabel,
                ));
            }

            $name = basename($currentPath);
        }

        return SeasonRolloverDecisionResult::refuse(sprintf(
            '%s Save %s in backups/%s/ is next season\'s data, so the run stopped before importing it. Move it to backups/%s/ to keep running this season\'s saves.',
            $decision->reason,
            $name,
            $currentLabel,
            $nextLabel,
        ), true);
    }

    /** Returns null when the archive holds no .lge file. */
    private function decideForArchive(string $archivePath, int $currentEndingYear, string $sitePhase): ?SeasonRolloverDecisionResult
    {
        $contents = $this->extractor->extractToString($archivePath, $this->filePrefix . '.lge');

        if ($contents === false) {
            return null;
        }

        $meta = LgeFileParser::parseSeasonMetadata($contents);

        $phase = $meta['phase'];
        if ($phase === 'Unknown') {
            $parsed = $this->extractor->parseArchiveName(basename($archivePath));
            $phase  = $parsed !== null
                ? (BackupArchiveLocator::phaseFromSlug($parsed['phase']) ?? self::DEFAULT_PHASE)
                : self::DEFAULT_PHASE;
        }

        return SeasonRolloverDecision::decide($currentEndingYear, $meta['season_ending_year'], $phase, $sitePhase);
    }
}
