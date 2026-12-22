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

    /** Tail every SeasonRolloverDecision halt reason ends with; wrong once the run stops. */
    private const HALT_REASON_TAIL = '; leaving settings unchanged.';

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
     * The next-season backup folder is checked first, because a freshly uploaded
     * new-season file lands in a folder the current season settings never look at.
     * Its archive wins only when it advances the season. Otherwise the run imports the
     * current folder's save, so that save gets the same check.
     *
     * When that check finds a next-season save, it advances the season only if the next
     * folder is empty and the site phase allows a rollover. Otherwise it stops the run.
     * A current-folder save from any other season (a Halt decision) stops the run too.
     */
    public function detect(int $currentBeginningYear, int $currentEndingYear, string $sitePhase): SeasonRolloverDecisionResult
    {
        $currentLabel = BackupArchiveLocator::seasonLabel($currentBeginningYear, $currentEndingYear);
        $nextLabel    = BackupArchiveLocator::seasonLabel($currentEndingYear, $currentEndingYear + 1);
        $currentDir   = $this->basePath . '/backups/' . $currentLabel;
        $nextDir      = $this->basePath . '/backups/' . $nextLabel;

        $nextPath = $this->locator->findLatestArchive($nextDir);

        if ($nextPath === null) {
            $currentPath = $this->locator->findLatestArchive($currentDir);
            if ($currentPath === null) {
                return SeasonRolloverDecisionResult::noOp(sprintf(
                    'No backup archive found in %s or %s; skipping rollover detection.',
                    $nextDir,
                    $currentDir,
                ));
            }

            $decision = $this->decideForArchive($currentPath, $currentEndingYear, $sitePhase);
            if ($decision === null) {
                return $this->noLgeResult($currentPath);
            }

            if ($decision->outcome === RolloverOutcome::Refused) {
                return $this->nextSeasonSaveInCurrentFolder($decision->reason, $currentPath, $currentLabel, $nextLabel);
            }

            if ($decision->outcome === RolloverOutcome::Halt) {
                return $this->currentFolderHalt($decision->reason, $currentPath, $currentLabel);
            }

            return $decision;
        }

        $nextDecision = $this->decideForArchive($nextPath, $currentEndingYear, $sitePhase);
        if ($nextDecision?->outcome === RolloverOutcome::Advance) {
            return $nextDecision;
        }

        // The run imports the current folder's save unless the next folder's save advances
        // the season, so that save must pass the same check.
        $currentPath = $this->locator->findLatestArchive($currentDir);
        if ($currentPath !== null) {
            $currentDecision = $this->decideForArchive($currentPath, $currentEndingYear, $sitePhase);
            if ($currentDecision !== null && $currentDecision->outcome === RolloverOutcome::Refused) {
                return $this->nextSeasonSaveInCurrentFolder($currentDecision->reason, $currentPath, $currentLabel, $nextLabel);
            }

            if ($currentDecision !== null && $currentDecision->outcome === RolloverOutcome::Halt) {
                return $this->currentFolderHalt($currentDecision->reason, $currentPath, $currentLabel);
            }

            if ($currentDecision !== null && $currentDecision->outcome === RolloverOutcome::Advance) {
                return SeasonRolloverDecisionResult::refuse(sprintf(
                    'Save %s in backups/%s/ is next season\'s data, but the newest save in backups/%s/, %s, cannot start the new season (%s). The run stopped before importing either save. Fix or remove %s, then move %s to backups/%s/.',
                    basename($currentPath),
                    $currentLabel,
                    $nextLabel,
                    basename($nextPath),
                    $nextDecision === null ? sprintf('it holds no %s.lge', $this->filePrefix) : rtrim($nextDecision->reason, '.'),
                    basename($nextPath),
                    basename($currentPath),
                    $nextLabel,
                ), true);
            }
        }

        if ($nextDecision === null) {
            return $this->noLgeResult($nextPath);
        }

        if ($nextDecision->outcome !== RolloverOutcome::Refused) {
            return $nextDecision;
        }

        return SeasonRolloverDecisionResult::refuse(sprintf(
            $currentPath === null
                ? '%s Save %s in backups/%s/ was not imported, and backups/%s/ holds no save, so this run used the files already in place.'
                : '%s Save %s in backups/%s/ was not imported, and this run used only the saves in backups/%s/.',
            $nextDecision->reason,
            basename($nextPath),
            $nextLabel,
            $currentLabel,
        ));
    }

    private function noLgeResult(string $archivePath): SeasonRolloverDecisionResult
    {
        return SeasonRolloverDecisionResult::noOp(sprintf(
            'Archive %s contains no %s.lge; skipping rollover detection.',
            basename($archivePath),
            $this->filePrefix,
        ));
    }

    private function nextSeasonSaveInCurrentFolder(string $reason, string $currentPath, string $currentLabel, string $nextLabel): SeasonRolloverDecisionResult
    {
        return SeasonRolloverDecisionResult::refuse(sprintf(
            '%s Save %s in backups/%s/ is next season\'s data, so the run stopped before importing it. Move it to backups/%s/ to keep running this season\'s saves.',
            $reason,
            basename($currentPath),
            $currentLabel,
            $nextLabel,
        ), true);
    }

    private function currentFolderHalt(string $reason, string $currentPath, string $currentLabel): SeasonRolloverDecisionResult
    {
        $cause = str_ends_with($reason, self::HALT_REASON_TAIL)
            ? substr($reason, 0, -strlen(self::HALT_REASON_TAIL))
            : rtrim($reason, '.');

        $message = sprintf(
            '%s. Save %s in backups/%s/ is not this season\'s data, so the run stopped before importing it and changed no settings. Remove it from backups/%s/ or replace it with this season\'s newest save, then run the updater again.',
            $cause,
            basename($currentPath),
            $currentLabel,
            $currentLabel,
        );

        return SeasonRolloverDecisionResult::refuse($message, true);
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

        return SeasonRolloverDecision::decide($currentEndingYear, $meta['season_ending_year'], $phase, $sitePhase)
            ->withArchive($archivePath);
    }
}
