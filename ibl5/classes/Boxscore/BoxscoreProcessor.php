<?php

declare(strict_types=1);

namespace Boxscore;

use Boxscore\Contracts\AllStarTeamRepositoryInterface;
use Boxscore\Contracts\BoxscoreAuditRepositoryInterface;
use Boxscore\Contracts\BoxscoreProcessorInterface;
use Boxscore\Contracts\BoxscoreRepositoryInterface;
use Boxscore\Contracts\ProgressReporterInterface;
use Boxscore\FlushProgressReporter;
use JsbParser\ScoFileParser;
use League\LeagueContext;
use Season\Season;

/**
 * BoxscoreProcessor - Orchestrates .sco file parsing and boxscore insertion
 *
 * Handles the complete .sco file processing pipeline: parsing game/player data,
 * upsert logic (insert/skip/update), and sim date management.
 *
 * @see BoxscoreProcessorInterface
 *
 * @phpstan-type ImportCounters array{inserted: int, updated: int, skipped: int, rejected: int, linesProcessed: int, rejectedGames: list<RejectedGame>, outOfWindowDates: array<string, int>}
 */
class BoxscoreProcessor implements BoxscoreProcessorInterface
{
    public const DEFAULT_AWAY_NAME = 'Team Away';
    public const DEFAULT_HOME_NAME = 'Team Home';

    protected \mysqli $db;
    protected BoxscoreRepositoryInterface $repository;
    private BoxscoreAuditRepositoryInterface $auditRepository;
    protected Season $season;
    private ?LeagueContext $leagueContext;
    private ProgressReporterInterface $progressReporter;
    private RegularSeasonGameProcessor $regularSeasonProcessor;
    private RisingStarsGameProcessor $risingStarsProcessor;
    private AllStarGameProcessor $allStarProcessor;

    public function __construct(
        \mysqli $db,
        ?BoxscoreRepositoryInterface $repository = null,
        ?Season $season = null,
        ?LeagueContext $leagueContext = null,
        ?ProgressReporterInterface $progressReporter = null,
        ?RegularSeasonGameProcessor $regularSeasonProcessor = null,
        ?RisingStarsGameProcessor $risingStarsProcessor = null,
        ?AllStarGameProcessor $allStarProcessor = null,
        ?BoxscoreAuditRepositoryInterface $auditRepository = null,
        ?AllStarTeamRepositoryInterface $allStarRepository = null,
    ) {
        $this->db = $db;
        $this->leagueContext = $leagueContext;
        $this->repository = $repository ?? new BoxscoreRepository($db, $leagueContext);
        $this->auditRepository = $auditRepository ?? new BoxscoreAuditRepository($db, $leagueContext);
        // Fresh build, never the request-shared Season: this processor writes sim
        // dates and reads them back, so a shared instance could be stale.
        $this->season = $season ?? new Season($db);
        $this->progressReporter = $progressReporter ?? new FlushProgressReporter();
        $resolver = new GameUpsertResolver($this->repository);
        $writer = new GameLineWriter($db, $this->repository);
        $this->regularSeasonProcessor = $regularSeasonProcessor ?? new RegularSeasonGameProcessor($resolver, $writer, $this->repository);
        $this->risingStarsProcessor = $risingStarsProcessor ?? new RisingStarsGameProcessor($resolver, $writer);
        $this->allStarProcessor = $allStarProcessor ?? new AllStarGameProcessor(
            $resolver,
            $writer,
            $this->repository,
            $allStarRepository ?? new AllStarTeamRepository($db, $leagueContext),
        );
    }

    /**
     * @see BoxscoreProcessorInterface::processScoFile()
     */
    public function processScoFile(string $filePath, int $seasonEndingYear, string $seasonPhase, bool $skipSimDates = false, ?string $sourceArchive = null): array
    {
        $data = @file_get_contents($filePath);
        if ($data === false) {
            return [
                'success' => false,
                'gamesInserted' => 0,
                'gamesUpdated' => 0,
                'gamesSkipped' => 0,
                'linesProcessed' => 0,
                'messages' => [],
                'error' => 'Failed to open .sco file',
                'gamesRejected' => 0,
                'rejectedGames' => [],
                'rejectsRecorded' => 0,
                'scheduleGuardEnabled' => true,
                'sourceArchive' => $sourceArchive,
            ];
        }

        return $this->processScoData($data, $seasonEndingYear, $seasonPhase, $skipSimDates, $sourceArchive ?? basename($filePath));
    }

    /**
     * @see BoxscoreProcessorInterface::processScoData()
     */
    public function processScoData(string $data, int $seasonEndingYear, string $seasonPhase, bool $skipSimDates = false, ?string $sourceArchive = null): array
    {
        /** @var list<string> $messages */
        $messages = [];

        $operatingSeasonEndingYear = $seasonEndingYear > 0 ? $seasonEndingYear : $this->season->endingYear;
        $operatingSeasonPhase = $seasonPhase !== '' ? $seasonPhase : $this->season->phase;
        $operatingSeasonStartingYear = $operatingSeasonEndingYear - 1;

        $messages[] = "Parsing .sco file for the {$operatingSeasonStartingYear}-{$operatingSeasonEndingYear} {$operatingSeasonPhase}...";

        $scheduleGuard = $this->makeScheduleGuard($operatingSeasonEndingYear, $operatingSeasonPhase);

        if (strlen($data) < ScoFileParser::HEADER_OFFSET_BYTES) {
            return $this->buildTooShortResult(
                $messages,
                $operatingSeasonEndingYear,
                $operatingSeasonPhase,
                $scheduleGuard->isEnabled(),
                $sourceArchive,
            );
        }

        $league = $this->leagueContext !== null ? $this->leagueContext->getCurrentLeague() : 'ibl';

        if (!$scheduleGuard->isEnabled()) {
            $messages[] = "Schedule guard disabled: ibl_schedule has no rows for season {$operatingSeasonEndingYear}; importing without membership validation.";
        }

        // Detector B: tally games whose decoded date falls outside the schedule window.
        // Skip entirely when the schedule index is empty (same fail-open as isEnabled()).
        $window = $scheduleGuard->scheduleDateWindow();

        $counters = $this->importRecords(
            $data,
            $operatingSeasonEndingYear,
            $operatingSeasonPhase,
            $league,
            $scheduleGuard,
            $window,
        );

        $messages = array_merge($messages, $this->buildSummaryMessages(
            $counters['linesProcessed'],
            $counters['inserted'],
            $counters['updated'],
            $counters['skipped'],
            $counters['rejected'],
            $operatingSeasonEndingYear,
            $counters['outOfWindowDates'],
            $window,
        ));

        if (!$skipSimDates) {
            $simDateMessages = $this->updateSimDates($operatingSeasonPhase);
            $messages = array_merge($messages, $simDateMessages);
        }

        $rejectsRecorded = $this->auditRepository->recordRejectedGames(
            $operatingSeasonEndingYear,
            $counters['rejectedGames'],
            $sourceArchive,
        );

        return $this->buildSuccessResult(
            $messages,
            $counters,
            $operatingSeasonEndingYear,
            $operatingSeasonPhase,
            $rejectsRecorded,
            $scheduleGuard->isEnabled(),
            $sourceArchive,
        );
    }

    /**
     * Walk every .sco game record after the header and import it.
     *
     * Order inside each record is load-bearing: blank-slot skip, Detector B tally,
     * guard evaluate, then the game processor. Progress is reported on the reject
     * path and at the end of the loop body; skip and blank slots do not report.
     * The loop owns every report() call and every continue; decodeGameInfo() and buildImportCounters() never report.
     *
     * @param array{0: string, 1: string}|null $window
     * @return ImportCounters
     */
    private function importRecords(
        string $data,
        int $operatingSeasonEndingYear,
        string $operatingSeasonPhase,
        string $league,
        ScheduleMembershipGuard $scheduleGuard,
        ?array $window,
    ): array {
        $offset = ScoFileParser::HEADER_OFFSET_BYTES;
        $gamesInserted = 0;
        $gamesUpdated = 0;
        $gamesSkipped = 0;
        $linesProcessed = 0;

        $gamesRejected = 0;
        /** @var list<RejectedGame> $rejectedGames */
        $rejectedGames = [];
        /** @var array<string, int> $outOfWindowDates date => count */
        $outOfWindowDates = [];

        $dataLength = strlen($data);

        // Bound on GAME_PAYLOAD_SIZE, not RECORD_SIZE: JSB omits the 352-byte trailing
        // padding on the last record it writes, so the final game is short. substr()
        // returns the short remainder and all 30 player slots still resolve within it.
        while ($offset + ScoFileParser::GAME_PAYLOAD_SIZE <= $dataLength) {
            $line = substr($data, $offset, ScoFileParser::RECORD_SIZE);
            $offset += ScoFileParser::RECORD_SIZE;

            $boxscoreGameInfo = $this->decodeGameInfo($line, $operatingSeasonEndingYear, $operatingSeasonPhase, $league);

            // Blank JSB slot: no Detector B tally, no guard, no progress report.
            if ($boxscoreGameInfo === null) {
                continue;
            }

            // Detector B: check this game's decoded date against the schedule window.
            // Tallied BEFORE the reject continue on purpose: a game outside the window
            // is almost always also absent from the schedule index, so the guard rejects
            // it first. Tallying only accepted games would make this detector unreachable,
            // because an accepted game is in the index and therefore inside [min, max].
            $outOfWindowDates = $this->tallyOutOfWindow($outOfWindowDates, $boxscoreGameInfo, $scheduleGuard, $window);

            $rejection = $scheduleGuard->evaluate($boxscoreGameInfo);

            if ($rejection !== null) {
                $gamesRejected++;
                $rejectedGames[] = $rejection;
                $this->progressReporter->report($gamesInserted + $gamesUpdated + $gamesSkipped + $gamesRejected);
                continue;
            }

            $result = $this->regularSeasonProcessor->process($line, $operatingSeasonEndingYear, $operatingSeasonPhase, $league);
            $upsertAction = $result['action'];

            if ($upsertAction === 'skip') {
                $gamesSkipped++;
                continue;
            }

            $gameLinesProcessed = $result['linesProcessed'];

            if ($gameLinesProcessed > 0) {
                if ($upsertAction === 'update') {
                    $gamesUpdated++;
                } else {
                    $gamesInserted++;
                }
                $linesProcessed += $gameLinesProcessed;
            }

            $totalGames = $gamesInserted + $gamesUpdated + $gamesSkipped + $gamesRejected;
            $this->progressReporter->report($totalGames);
        }

        return $this->buildImportCounters(
            $gamesInserted,
            $gamesUpdated,
            $gamesSkipped,
            $gamesRejected,
            $linesProcessed,
            $rejectedGames,
            $outOfWindowDates,
        );
    }

    /**
     * Decode one .sco record's game-info line, or return null for an unused slot.
     *
     * JSB pre-allocates every game slot; an unused one is all spaces. It decodes to
     * "<season ending year>-10-01, team 1 @ team 1" and writes nothing, so it must not
     * reach the guard or Detector B (a Preseason-phase import would reject every one).
     */
    private function decodeGameInfo(string $line, int $operatingSeasonEndingYear, string $operatingSeasonPhase, string $league): ?Boxscore
    {
        $gameInfoLine = ScoFileParser::extractGameInfo($line);

        if (trim($gameInfoLine) === '') {
            return null;
        }

        return Boxscore::withGameInfoLine($gameInfoLine, $operatingSeasonEndingYear, $operatingSeasonPhase, $league);
    }

    /**
     * Counters returned by importRecords(). Key order matches the ImportCounters alias.
     *
     * @param list<RejectedGame> $rejectedGames
     * @param array<string, int> $outOfWindowDates date => count
     * @return ImportCounters
     */
    private function buildImportCounters(
        int $gamesInserted,
        int $gamesUpdated,
        int $gamesSkipped,
        int $gamesRejected,
        int $linesProcessed,
        array $rejectedGames,
        array $outOfWindowDates,
    ): array {
        return [
            'inserted' => $gamesInserted,
            'updated' => $gamesUpdated,
            'skipped' => $gamesSkipped,
            'rejected' => $gamesRejected,
            'linesProcessed' => $linesProcessed,
            'rejectedGames' => $rejectedGames,
            'outOfWindowDates' => $outOfWindowDates,
        ];
    }

    /**
     * Result for a completed import. Key order is part of the contract and mirrors buildTooShortResult().
     *
     * @param list<string> $messages
     * @param ImportCounters $counters
     * @return array{success: bool, gamesInserted: int, gamesUpdated: int, gamesSkipped: int, linesProcessed: int, messages: list<string>, error?: string, gamesRejected?: int, rejectedGames?: list<\Boxscore\RejectedGame>, operatingSeasonEndingYear?: int, operatingSeasonPhase?: string, outOfWindowGames?: int, rejectsRecorded: int, scheduleGuardEnabled: bool, sourceArchive: string|null}
     */
    private function buildSuccessResult(
        array $messages,
        array $counters,
        int $operatingSeasonEndingYear,
        string $operatingSeasonPhase,
        int $rejectsRecorded,
        bool $scheduleGuardEnabled,
        ?string $sourceArchive,
    ): array {
        return [
            'success' => true,
            'gamesInserted' => $counters['inserted'],
            'gamesUpdated' => $counters['updated'],
            'gamesSkipped' => $counters['skipped'],
            'linesProcessed' => $counters['linesProcessed'],
            'messages' => $messages,
            'gamesRejected' => $counters['rejected'],
            'rejectedGames' => $counters['rejectedGames'],
            'operatingSeasonEndingYear' => $operatingSeasonEndingYear,
            'operatingSeasonPhase' => $operatingSeasonPhase,
            'outOfWindowGames' => array_sum($counters['outOfWindowDates']),
            'rejectsRecorded' => $rejectsRecorded,
            'scheduleGuardEnabled' => $scheduleGuardEnabled,
            'sourceArchive' => $sourceArchive,
        ];
    }

    /**
     * Result for data shorter than the .sco header. Key order is part of the contract.
     *
     * @param list<string> $messages
     * @return array{success: bool, gamesInserted: int, gamesUpdated: int, gamesSkipped: int, linesProcessed: int, messages: list<string>, error?: string, gamesRejected?: int, rejectedGames?: list<\Boxscore\RejectedGame>, operatingSeasonEndingYear?: int, operatingSeasonPhase?: string, outOfWindowGames?: int, rejectsRecorded: int, scheduleGuardEnabled: bool, sourceArchive: string|null}
     */
    private function buildTooShortResult(
        array $messages,
        int $operatingSeasonEndingYear,
        string $operatingSeasonPhase,
        bool $scheduleGuardEnabled,
        ?string $sourceArchive,
    ): array {
        return [
            'success' => false,
            'gamesInserted' => 0,
            'gamesUpdated' => 0,
            'gamesSkipped' => 0,
            'linesProcessed' => 0,
            'messages' => $messages,
            'error' => 'Data too short for .sco format',
            'gamesRejected' => 0,
            'rejectedGames' => [],
            'operatingSeasonEndingYear' => $operatingSeasonEndingYear,
            'operatingSeasonPhase' => $operatingSeasonPhase,
            'rejectsRecorded' => 0,
            'scheduleGuardEnabled' => $scheduleGuardEnabled,
            'sourceArchive' => $sourceArchive,
        ];
    }

    /**
     * Detector B: count this game against its date when the date falls outside the schedule window.
     *
     * Skip games that the guard exempts (All-Star/Rising Stars, and off-schedule months as the guard rules for this import phase)
     * so we do not re-break the February All-Star import the Phase 3 whitelist protects.
     * ISO dates compare correctly with plain string operators; no DateTime construction.
     *
     * @param array<string, int> $outOfWindowDates date => count
     * @param array{0: string, 1: string}|null $window
     * @return array<string, int>
     */
    private function tallyOutOfWindow(
        array $outOfWindowDates,
        Boxscore $boxscoreGameInfo,
        ScheduleMembershipGuard $scheduleGuard,
        ?array $window,
    ): array {
        if ($window !== null
            && !in_array($boxscoreGameInfo->visitor_teamid, ScheduleMembershipGuard::EXEMPT_TEAMIDS, true)
            && !in_array($boxscoreGameInfo->home_teamid, ScheduleMembershipGuard::EXEMPT_TEAMIDS, true)
            && !$scheduleGuard->exemptsOffScheduleMonth((int) $boxscoreGameInfo->gameMonth)
        ) {
            $gameDate = $boxscoreGameInfo->gameDate;
            if ($gameDate < $window[0] || $gameDate > $window[1]) {
                $outOfWindowDates[$gameDate] = ($outOfWindowDates[$gameDate] ?? 0) + 1;
            }
        }

        return $outOfWindowDates;
    }

    /**
     * Post-loop summary lines, in display order: lines processed, counters, reject notice, window WARNING.
     *
     * @param array<string, int> $outOfWindowDates date => count (sorted here on a local copy)
     * @param array{0: string, 1: string}|null $window
     * @return list<string>
     */
    private function buildSummaryMessages(
        int $linesProcessed,
        int $gamesInserted,
        int $gamesUpdated,
        int $gamesSkipped,
        int $gamesRejected,
        int $operatingSeasonEndingYear,
        array $outOfWindowDates,
        ?array $window,
    ): array {
        $messages = [];
        $messages[] = "Number of .sco lines processed: {$linesProcessed}";
        $messages[] = "Games inserted: {$gamesInserted} | Games updated: {$gamesUpdated} | Games skipped: {$gamesSkipped} | Games rejected: {$gamesRejected}";

        if ($gamesRejected > 0) {
            $messages[] = "{$gamesRejected} game(s) rejected: not on the {$operatingSeasonEndingYear} schedule, or duplicate of an existing game at a different game_of_that_day.";
        }

        if ($outOfWindowDates !== [] && $window !== null) {
            ksort($outOfWindowDates);
            $messages[] = sprintf(
                'WARNING: %d game(s) on %d date(s) fall outside the %d schedule window %s..%s (earliest %s, latest %s). Wrong source archive?',
                array_sum($outOfWindowDates),
                count($outOfWindowDates),
                $operatingSeasonEndingYear,
                $window[0],
                $window[1],
                (string) array_key_first($outOfWindowDates),
                (string) array_key_last($outOfWindowDates),
            );
        }

        return $messages;
    }

    /**
     * @see BoxscoreProcessorInterface::processAllStarGames()
     */
    public function processAllStarGames(
        string $filePath,
        int $seasonEndingYear,
    ): array {
        $data = @file_get_contents($filePath);
        if ($data === false) {
            return [
                'success' => false,
                'messages' => ['Failed to open .sco file for All-Star games'],
            ];
        }

        return $this->processAllStarGamesData($data, $seasonEndingYear);
    }

    /**
     * @see BoxscoreProcessorInterface::processAllStarGamesData()
     */
    public function processAllStarGamesData(
        string $data,
        int $seasonEndingYear,
    ): array {
        /** @var list<string> $messages */
        $messages = [];

        if ($this->leagueContext !== null && $this->leagueContext->isOlympics()) {
            return [
                'success' => true,
                'messages' => ['All-Star games skipped (Olympics context).'],
                'skipped' => 'Olympics context',
            ];
        }

        $operatingSeasonEndingYear = $seasonEndingYear > 0 ? $seasonEndingYear : $this->season->endingYear;

        $lastBoxScoreDate = $this->season->getLastBoxScoreDate();
        $allStarCutoff = sprintf('%d-%02d-%02d', $operatingSeasonEndingYear, Season::IBL_ALL_STAR_MONTH, Season::IBL_ALL_STAR_BREAK_END_DAY);

        if ($lastBoxScoreDate === '' || $lastBoxScoreDate <= $allStarCutoff) {
            return [
                'success' => true,
                'messages' => $messages,
                'skipped' => 'All-Star Weekend not yet reached',
            ];
        }

        $risingStarsLine = strlen($data) >= ScoFileParser::RECORD_SIZE
            ? substr($data, 0, ScoFileParser::RECORD_SIZE)
            : null;
        $allStarLine = strlen($data) >= ScoFileParser::RECORD_SIZE * 2
            ? substr($data, ScoFileParser::RECORD_SIZE, ScoFileParser::RECORD_SIZE)
            : null;

        $league = $this->leagueContext !== null ? $this->leagueContext->getCurrentLeague() : 'ibl';

        if ($risingStarsLine !== null && trim(ScoFileParser::extractGameInfo($risingStarsLine)) !== '') {
            $result = $this->risingStarsProcessor->process($risingStarsLine, $operatingSeasonEndingYear, 'Regular Season/Playoffs', $league);
            $messages = array_merge($messages, $result['messages']);
        }

        if ($allStarLine !== null && trim(ScoFileParser::extractGameInfo($allStarLine)) !== '') {
            $result = $this->allStarProcessor->process($allStarLine, $operatingSeasonEndingYear, 'Regular Season/Playoffs', $league);
            $messages = array_merge($messages, $result['messages']);
        }

        return [
            'success' => true,
            'messages' => $messages,
        ];
    }

    /**
     * Factory for the schedule-membership guard — overridable in tests.
     */
    protected function makeScheduleGuard(int $seasonEndingYear, string $importPhase): ScheduleMembershipGuard
    {
        return ScheduleMembershipGuard::fromRepository($this->repository, $seasonEndingYear, $importPhase);
    }

    /**
     * Update sim dates after processing boxscores
     *
     * @return list<string> Log messages
     */
    protected function updateSimDates(string $operatingSeasonPhase): array
    {
        /** @var list<string> $messages */
        $messages = [];

        $newSimEndDate = $this->season->getLastBoxScoreDate();

        if ($this->season->lastSimEndDate !== '') {
            if ($this->season->lastSimEndDate !== $newSimEndDate) {
                $dateObjectForNewSimEndDate = date_create($this->season->lastSimEndDate);
                if ($dateObjectForNewSimEndDate !== false) {
                    date_modify($dateObjectForNewSimEndDate, '+1 day');
                    $newSimStartDate = date_format($dateObjectForNewSimEndDate, 'Y-m-d');
                } else {
                    $newSimStartDate = $newSimEndDate;
                }

                $newSimNumber = $this->season->lastSimNumber + 1;

                $result = $this->season->setLastSimDatesArray(
                    (string) $newSimNumber,
                    $newSimStartDate,
                    $newSimEndDate
                );

                if ($result > 0) {
                    $messages[] = "Added box scores from {$newSimStartDate} through {$newSimEndDate}.";
                } else {
                    $messages[] = 'Failed to insert sim dates.';
                }
            } else {
                $messages[] = "Looks like new box scores haven't been added. Sim Start/End Dates will stay set to {$this->season->lastSimStartDate} and {$this->season->lastSimEndDate}.";
            }
        } else {
            $newSimStartDate = $this->season->getFirstBoxScoreDate();
            $result = $this->season->setLastSimDatesArray('1', $newSimStartDate, $newSimEndDate);

            if ($result > 0) {
                $messages[] = "Added box scores from {$newSimStartDate} through {$newSimEndDate}.";
            } else {
                $messages[] = 'Failed to insert initial sim dates.';
            }
        }

        return $messages;
    }
}
