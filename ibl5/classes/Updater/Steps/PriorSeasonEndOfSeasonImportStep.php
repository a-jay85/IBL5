<?php

declare(strict_types=1);

namespace Updater\Steps;

use JsbParser\Contracts\JsbImportRepositoryInterface;
use JsbParser\DraFileParser;
use JsbParser\HofFileParser;
use JsbParser\JsbImportResult;
use JsbParser\JsbImportService;
use JsbParser\RetFileParser;
use Updater\ClosedSeasonCheck;
use Updater\Contracts\JsbSourceResolverInterface;
use Updater\Contracts\PipelineStepInterface;
use Updater\SourceProvenance;
use Updater\StepResult;

/**
 * Imports the prior season's end-of-season JSB files (.dra, .ret, .hof, .awa)
 * from that season's backup archive once its champion is recorded. Runs after
 * EndOfSeasonImportStep. IBL-only; registered inside the non-Olympics block.
 *
 * Each file has its own "already imported?" check against its own table, so a
 * file missing from the archive on one night is retried on a later night.
 * An archived file that parses to no entries counts as imported, because
 * importing it writes no rows and the table check could never pass for it.
 * Every import is an upsert, so a re-run writes no duplicate rows.
 * A season whose stored stat-leader rows lack a pid reads .awa and .car again
 * and only gives those rows their pid. That pass adds no rows, because another
 * writer may have stored a differently spelled holder for a spot. It counts as
 * done when the files are missing or nothing can be claimed.
 * The .dra, .ret and .hof imports read only a save whose .his ends at the
 * prior season (ClosedSeasonCheck); an earlier save waits for a later run.
 * Once the prior season's retirees are stored, the .ret is re-read from the
 * current season's save, so a retiree that a later save drops is removed.
 */
final class PriorSeasonEndOfSeasonImportStep implements PipelineStepInterface
{
    public function __construct(
        private readonly JsbImportRepositoryInterface $jsbRepo,
        private readonly JsbImportService $jsbService,
        private readonly int $priorYear,
        private readonly JsbSourceResolverInterface $priorSourceResolver,
        /** The current season's save still lists the prior season's retirees until the current season closes. */
        private readonly JsbSourceResolverInterface $currentSourceResolver,
    ) {
    }

    public function getLabel(): string
    {
        return 'Prior-season end-of-season imports';
    }

    public function execute(): StepResult
    {
        if (!$this->jsbRepo->hasChampionForSeason($this->priorYear)) {
            return StepResult::skipped($this->getLabel(), 'No champion recorded for ' . $this->priorYear);
        }

        $result = new JsbImportResult();
        /** @var list<string> $messages */
        $messages = [];

        $draDone = $this->importDra($result, $messages);
        $retDone = $this->importRet($result, $messages);
        $hofDone = $this->importHof($result, $messages);
        $awaDone = $this->importAwa($result, $messages);

        if ($draDone && $retDone && $hofDone && $awaDone) {
            return StepResult::skipped($this->getLabel(), 'Prior-season imports already ran for ' . $this->priorYear);
        }

        return StepResult::success(
            $this->getLabel(),
            $result->summary(),
            messages: $messages,
            messageErrorCount: $result->errors,
        );
    }

    /**
     * The .dra file holds every draft, and its newest draft year is not the
     * prior season's year, so the check keys on the newest year in the file.
     *
     * @param list<string> $messages
     * @return bool True when the newest draft in the archive is already stored, or the archived file lists no drafts
     */
    private function importDra(JsbImportResult $result, array &$messages): bool
    {
        $data = $this->fetchClosedArchived('dra', $messages);
        if ($data === null) {
            return false;
        }

        $newestYear = self::newestYear(array_column(DraFileParser::parse($data), 'draft_year'));
        if ($newestYear === null) {
            return true;
        }

        // A save made after the close can still predate the draft.
        if ($newestYear < $this->priorYear - 1) {
            $messages[] = 'DRA: newest draft in the save is ' . $newestYear . ', waiting for the '
                . ($this->priorYear - 1) . ' draft, will retry next run';
            return false;
        }

        if ($this->jsbRepo->hasDraftResultsForYear($newestYear)) {
            return true;
        }

        $draResult = $this->jsbService->processDraData($data);
        $result->merge($draResult);
        array_push($messages, 'DRA: ' . $draResult->summary(), ...$draResult->messages);

        return false;
    }

    /**
     * @param list<string> $messages
     * @return bool True when the stored retirees already match the newest save, or the archived file lists no retirees
     */
    private function importRet(JsbImportResult $result, array &$messages): bool
    {
        if ($this->jsbRepo->hasRetiredPlayersForYear($this->priorYear)) {
            return $this->reimportRetFromCurrentSave($result, $messages);
        }

        $data = $this->fetchClosedArchived('ret', $messages);
        if ($data === null) {
            return false;
        }

        // A season with no retirees writes no rows, so the table check above
        // can never pass for it. An archived file that lists nobody is done.
        if (RetFileParser::parse($data) === []) {
            return true;
        }

        $retResult = $this->jsbService->processRetData($data, $this->priorYear);
        $result->merge($retResult);
        array_push($messages, 'RET: ' . $retResult->summary(), ...$retResult->messages);

        return false;
    }

    /**
     * A save made after the season closed can drop a retiree that an earlier save listed.
     * Until the current season closes, the current save's .ret still lists the prior
     * season's retirees, so it is the newest list for that year.
     *
     * @param list<string> $messages
     * @return bool True when the current save changed nothing
     */
    private function reimportRetFromCurrentSave(JsbImportResult $result, array &$messages): bool
    {
        if ($this->currentSourceResolver->getContents('ret') === null) {
            return true;
        }

        $data = ClosedSeasonCheck::read($this->currentSourceResolver, 'ret', $this->priorYear)['contents'];
        if ($data === null) {
            return true;
        }

        $retResult = $this->jsbService->processRetData($data, $this->priorYear);
        if ($retResult->inserted + $retResult->removed + $retResult->errors === 0) {
            return true;
        }

        $result->merge($retResult);
        array_push($messages, 'RET: ' . $retResult->summary(), ...$retResult->messages);

        return false;
    }

    /**
     * The .hof file holds every induction and some years have none, so the
     * check keys on the newest induction year in the file.
     *
     * @param list<string> $messages
     * @return bool True when the newest induction in the archive is already stored, or the archived file lists no inductions
     */
    private function importHof(JsbImportResult $result, array &$messages): bool
    {
        $data = $this->fetchClosedArchived('hof', $messages);
        if ($data === null) {
            return false;
        }

        try {
            $inductionYears = array_column(HofFileParser::parse($data), 'induction_year');
        } catch (\RuntimeException) {
            // Unparseable: let processHofData run and report the parse error.
            $inductionYears = null;
        }

        if ($inductionYears !== null) {
            $newestYear = self::newestYear($inductionYears);
            if ($newestYear === null || $this->jsbRepo->hasHofInducteesForYear($newestYear)) {
                return true;
            }
        }

        $hofResult = $this->jsbService->processHofData($data);
        $result->merge($hofResult);
        array_push($messages, 'HOF: ' . $hofResult->summary(), ...$hofResult->messages);

        return false;
    }

    /**
     * @param list<string> $messages
     * @return bool True when the prior season's stat-leader awards are stored and no row can take a pid
     */
    private function importAwa(JsbImportResult $result, array &$messages): bool
    {
        if ($this->jsbRepo->hasStatLeaderAwardsForYear($this->priorYear)) {
            return !$this->jsbRepo->hasStatLeaderAwardsWithoutPid($this->priorYear)
                || $this->claimAwaRows($result, $messages);
        }

        $awaData = $this->fetchArchived('awa', $messages);
        $carData = $this->fetchArchived('car', $messages);
        if ($awaData === null || $carData === null) {
            return false;
        }

        $awaResult = $this->jsbService->processAwaData($awaData, $carData, $this->priorYear);
        $result->merge($awaResult);
        array_push($messages, 'AWA: ' . $awaResult->summary(), ...$awaResult->messages);

        return false;
    }

    /**
     * Give stored stat-leader rows their pid without adding rows.
     *
     * @param list<string> $messages
     * @return bool True when there was nothing to claim
     */
    private function claimAwaRows(JsbImportResult $result, array &$messages): bool
    {
        // A finished season must not report a missing archive every night.
        $discarded = [];
        $awaData = $this->fetchArchived('awa', $discarded);
        $carData = $this->fetchArchived('car', $discarded);
        if ($awaData === null || $carData === null) {
            return true;
        }

        $awaResult = $this->jsbService->processAwaData($awaData, $carData, $this->priorYear, claimOnly: true);
        if ($awaResult->updated === 0 && $awaResult->errors === 0) {
            return true;
        }

        $result->merge($awaResult);
        array_push($messages, 'AWA: ' . $awaResult->summary(), ...$awaResult->messages);

        return false;
    }

    /**
     * @param list<int> $years
     */
    private static function newestYear(array $years): ?int
    {
        return $years === [] ? null : max($years);
    }

    /**
     * Read a JSB file only when it came from the prior season's archive.
     *
     * The resolver is archive-first but falls back to the live disk file, which
     * after the Finals holds the new season's state. Importing that under the
     * prior year would write wrong-season rows, so anything but a prior-season
     * archive is rejected.
     *
     * @param list<string> $messages
     */
    private function fetchArchived(string $extension, array &$messages): ?string
    {
        $contents = $this->priorSourceResolver->getContents($extension);
        if ($contents === null) {
            $messages[] = strtoupper($extension) . ': not found in the ' . $this->priorYear . ' archive, will retry next run';
            return null;
        }

        return $this->acceptsArchiveSource($extension, $messages) ? $contents : null;
    }

    /**
     * The last resolver read must come from the prior season's archive.
     *
     * @param list<string> $messages
     */
    private function acceptsArchiveSource(string $extension, array &$messages): bool
    {
        $source = $this->priorSourceResolver->describeLastSource();
        if ($source === null || $source->kind !== SourceProvenance::KIND_ARCHIVE) {
            $messages[] = strtoupper($extension) . ': skipped, source is not the ' . $this->priorYear . ' archive';
            return false;
        }

        if ($source->declaredSeasonEndingYear !== null
            && $source->declaredSeasonEndingYear !== $this->priorYear) {
            $messages[] = strtoupper($extension) . ': skipped, archive declares season ' . $source->declaredSeasonEndingYear;
            return false;
        }

        return true;
    }

    /**
     * Read a prior-season archive file only from a save made after the prior
     * season closed (ClosedSeasonCheck). Waits and says why otherwise.
     *
     * @param list<string> $messages
     */
    private function fetchClosedArchived(string $extension, array &$messages): ?string
    {
        $read = ClosedSeasonCheck::read($this->priorSourceResolver, $extension, $this->priorYear);
        if ($read['contents'] === null) {
            $messages[] = strtoupper($extension) . ': waiting for a save made after the ' . $this->priorYear
                . ' season closed (' . $read['reason'] . '), will retry next run';
            return null;
        }

        return $this->acceptsArchiveSource($extension, $messages) ? $read['contents'] : null;
    }
}
