<?php

declare(strict_types=1);

namespace PlrParser;

use PlrParser\Contracts\PlrExportRepositoryInterface;
use PlrParser\Contracts\PlrExportServiceInterface;
use PlrParser\Contracts\PlrNewRowRepositoryInterface;

/**
 * Writes current database player state into an existing .plr file.
 *
 * Read-modify-write: reads the baseline .plr, overwrites only the changeable
 * fields whose database value differs, and writes a same-size file via PlrFileWriter.
 *
 * @phpstan-import-type RookieCandidate from PlrNewRowRepositoryInterface
 */
class PlrExportService implements PlrExportServiceInterface
{
    private PlrExportRepositoryInterface $repository;

    /**
     * Map of database field names to PlrFileWriter field names.
     *
     * Depth chart fields come from DEPTH_TO_PLR_FIELD_MAP, and only for teams that
     * PlrDepthChartSelector marks as charted.
     *
     * @var array<string, string>
     */
    private const DB_TO_PLR_FIELD_MAP = [
        'teamid' => 'teamid',
        'bird' => 'bird',
        'cy' => 'cy',
        'cyt' => 'cyt',
        'salary_yr1' => 'salary_yr1',
        'salary_yr2' => 'salary_yr2',
        'salary_yr3' => 'salary_yr3',
        'salary_yr4' => 'salary_yr4',
        'salary_yr5' => 'salary_yr5',
        'salary_yr6' => 'salary_yr6',
        'fa_signing_flag' => 'freeAgentSigningFlag',
    ];

    /**
     * Map of GM depth-chart columns to PlrFileWriter field names.
     *
     * @var array<string, string>
     */
    private const DEPTH_TO_PLR_FIELD_MAP = [
        'dc_pg_depth' => 'PGDepth',
        'dc_sg_depth' => 'SGDepth',
        'dc_sf_depth' => 'SFDepth',
        'dc_pf_depth' => 'PFDepth',
        'dc_c_depth' => 'CDepth',
        'dc_can_play_in_game' => 'canPlayInGame',
    ];

    /**
     * @param PlrNewRowRepositoryInterface|null $newRowRepository Set for the offseason export: it
     *        writes new rookie rows and moves free-agency signings and releases. Null is the
     *        standard export.
     */
    public function __construct(
        PlrExportRepositoryInterface $repository,
        private readonly ?PlrNewRowRepositoryInterface $newRowRepository = null,
    ) {
        $this->repository = $repository;
    }

    /**
     * @see PlrExportServiceInterface::exportPlrFile()
     */
    public function exportPlrFile(string $inputPath, string $outputPath): PlrWriteResult
    {
        $result = new PlrWriteResult();

        // Step 1: Read existing .plr file
        $content = PlrFileWriter::readFile($inputPath);
        $inputSize = strlen($content);
        $lines = PlrFileWriter::splitIntoLines($content);
        $baseContractByPid = [];
        foreach (PlrFileWriter::indexPlayerRecords($lines) as $baseLineIndex => $basePid) {
            $baseLine = $lines[$baseLineIndex];
            $baseContractByPid[$basePid] = [
                'cy' => PlrFileWriter::readField($baseLine, 'cy'),
                'cyt' => PlrFileWriter::readField($baseLine, 'cyt'),
            ];
        }
        $preFa = [];

        // Step 3: Query DB for all changeable fields
        $dbPlayers = $this->repository->getAllPlayerChangeableFields();

        $sourceTeamByPid = PlrDepthChartSelector::sourceTeamByPid($lines);

        // Step 3a: Offseason only: translate site contracts into JSB's pre-camp contract year
        $releasePids = [];
        if ($this->newRowRepository !== null) {
            $preFa = $this->repository->getPreFaSnapshot();
            if ($preFa === []) {
                $result->addError('Offseason export stopped: no ' . PlrOffseasonContractPolicy::PRE_FA_SNAPSHOT_PHASE
                    . ' snapshot for this season. JSB previousTeamIndex needs the rosters from the Free Agency phase change.');
                return $result;
            }
            // droptime is a real clock time, so the cutoff must be one too. The game year is not.
            $seasonStart = $this->repository->getSeasonStartTimestamp();
            if ($seasonStart === 0) {
                $result->addMessage('WARNING: no player snapshot for this season, so every waiver drop on record counts as a release.');
            }
            $offseason = PlrOffseasonContractPolicy::apply($dbPlayers, $seasonStart);
            $dbPlayers = $offseason['players'];
            $releasePids = $offseason['releasePids'];
            foreach ($offseason['warnings'] as $warning) {
                $result->addMessage($warning);
            }
        }

        // Step 3b: Move traded players into their new team's slot block
        $teamByPid = [];
        foreach ($dbPlayers as $pid => $dbPlayer) {
            $teamByPid[$pid] = $dbPlayer['teamid'];
        }
        $relocation = (new PlrTradeRelocator($this->newRowRepository !== null))->relocate($lines, $teamByPid, $releasePids);
        $lines = $relocation->lines;

        // Step 3c: Offseason only: write new rookie rows into empty slots
        if ($this->newRowRepository !== null) {
            $lines = $this->writeNewRookieRows($lines, $this->newRowRepository, $releasePids, array_column($dbPlayers, 'name', 'pid'), $result);
        }

        // Step 2: Index player records (line index → pid), after relocation moved lines
        $playerIndex = PlrFileWriter::indexPlayerRecords($lines);
        foreach ($relocation->warnings as $warning) {
            $result->addMessage($warning);
        }
        foreach ($relocation->moves as $move) {
            $result->addPlayerChanges($move['pid'], $move['name'], [
                ['field' => 'ordinal', 'old' => $move['oldOrdinal'], 'new' => $move['newOrdinal']],
                ['field' => 'teamid', 'old' => $move['oldTid'], 'new' => $move['newTid']],
            ]);
        }
        $result->addMessage('Loaded ' . count($dbPlayers) . ' players from database');
        $result->addMessage('Found ' . count($playerIndex) . ' player records in .plr file');

        $charted = PlrDepthChartSelector::chartedByPid($this->repository->getAllPlayerDepthCharts(), $sourceTeamByPid);
        $result->addMessage('Depth charts applied for ' . PlrDepthChartSelector::countTeams($charted) . ' teams');

        // Step 4: For each player, compare and build change set
        foreach ($playerIndex as $lineIndex => $pid) {
            if (!isset($dbPlayers[$pid])) {
                continue;
            }

            $dbPlayer = $dbPlayers[$pid];
            $line = $lines[$lineIndex];
            $changes = $this->buildChangeSet($line, $dbPlayer) + $this->buildDepthChangeSet($line, $charted[$pid] ?? null);

            if ($changes === []) {
                continue;
            }

            // Track old values for audit log
            $changeDetails = [];
            foreach ($changes as $field => $newValue) {
                $oldValue = PlrFileWriter::readField($line, $field);
                $changeDetails[] = [
                    'field' => $field,
                    'old' => $oldValue,
                    'new' => $newValue,
                ];
            }

            // Apply changes
            $lines[$lineIndex] = PlrFileWriter::applyChangesToRecord($line, $changes);

            $playerName = PlrFileWriter::readPlayerName($line);
            $result->addPlayerChanges($pid, $playerName, $changeDetails);
        }

        // Step 4a: Offseason only: previousTeamIndex by JSB R1, from the base contract and the pre-FA team.
        if ($this->newRowRepository !== null) {
            $lines = $this->writePreviousTeamIndex($lines, $baseContractByPid, $preFa, $result);
        }

        // Step 5: Reassemble and write
        /** @infection-ignore-all Equivalent: $lines is already a list and assembleFile implodes it, so array_values changes nothing. */
        $output = PlrFileWriter::assembleFile(array_values($lines));

        // File size assertion
        /** @infection-ignore-all Unreachable: applyChangesToRecord throws on a length change and split/assemble are exact inverses. */
        if (strlen($output) !== $inputSize) {
            $result->addError(
                'Output size (' . strlen($output) . ') does not match input size (' . $inputSize . ')'
            );
            return $result;
        }

        PlrFileWriter::writeFile($output, $outputPath);
        $result->addMessage('Wrote ' . strlen($output) . ' bytes to ' . $outputPath);

        return $result;
    }

    /**
     * Offseason export: write a new row for each rookie the file does not hold yet, and for each
     * draft-class player nobody drafted. An undrafted player becomes a free agent. The two counts
     * in the messages do not overlap.
     *
     * The rows start with contract fields at zero. The change-set pass that follows fills
     * contract, bird years and the signing flag from the database, like any other row.
     *
     * @param array<int, string> $lines
     * @param array<int, true> $releasePids
     * @param array<int, string> $dbNames pid => ibl_plr name
     * @return array<int, string>
     */
    private function writeNewRookieRows(array $lines, PlrNewRowRepositoryInterface $newRowRepository, array $releasePids, array $dbNames, PlrWriteResult $result): array
    {
        $pidsInFile = PlrFileWriter::indexPlayerRecords($lines);
        $undrafted = $this->undraftedCandidates($lines, $pidsInFile, $dbNames, $newRowRepository, $result);
        $assembled = PlrRookieRowAssembler::assemble(
            array_merge($newRowRepository->getRookieCandidates(), $undrafted),
            $newRowRepository->getPositionBodyAverages(),
            $pidsInFile,
        );
        foreach ($assembled['warnings'] as $warning) {
            $result->addMessage($warning);
        }

        $placement = PlrNewRowWriter::placeNewRows($lines, $assembled['inputs'], $releasePids);
        foreach ($placement->warnings as $warning) {
            $result->addMessage($warning);
        }
        foreach ($placement->moves as $move) {
            $result->addPlayerChanges($move['pid'], $move['name'], [
                ['field' => 'ordinal', 'old' => 0, 'new' => $move['newOrdinal']],
            ]);
        }
        $undraftedPids = array_column($undrafted, 'pid');
        $undraftedWritten = 0;
        foreach ($placement->moves as $move) {
            if (in_array($move['pid'], $undraftedPids, true)) {
                $undraftedWritten++;
            }
        }
        $result->addMessage('New rookie rows written: ' . (count($placement->moves) - $undraftedWritten));
        if ($undraftedWritten > 0) {
            $result->addMessage('Undrafted draft-class players written as free agents: ' . $undraftedWritten);
        }

        return $placement->lines;
    }

    /**
     * Draft-class players the draft passed over. They have no ibl_plr row, so they need a new
     * free-agent record. The pid depends only on the database and the base file, so a repeat
     * run on the same inputs gives the same pids. Nothing is written to the database.
     *
     * @param array<int, string> $lines
     * @param array<int, int> $pidsInFile line index => pid
     * @param array<int, string> $dbNames pid => ibl_plr name
     * @return list<RookieCandidate>
     */
    private function undraftedCandidates(array $lines, array $pidsInFile, array $dbNames, PlrNewRowRepositoryInterface $newRowRepository, PlrWriteResult $result): array
    {
        if ($newRowRepository->hasOpenDraftPicks()) {
            $result->addMessage('WARNING: the draft has open picks; undrafted draft-class players get no .plr row until it ends');

            return [];
        }
        if (!$newRowRepository->hasDraftedClassPlayer()) {
            $result->addMessage('WARNING: no draft-class player is marked drafted; undrafted draft-class players get no .plr row until the draft results are in the draft class');

            return [];
        }

        $firstPid = max(
            \Draft\DraftRepository::DRAFT_PID_START - 1,
            $newRowRepository->getMaxPid(),
            ...$pidsInFile,
        ) + 1;
        $candidates = $newRowRepository->getUndraftedCandidates($firstPid);

        // A file edited by hand can already hold the player under another pid. The repository has
        // judged every row whose pid and name the database knows, so only the others count here.
        $namesInFile = [];
        foreach ($pidsInFile as $lineIndex => $pid) {
            $fileName = strtolower(PlrNewRowWriter::readName($lines[$lineIndex]));
            $dbName = strtolower(PlrFieldSerializer::toCP1252($dbNames[$pid] ?? ''));
            if ($dbName !== '' && $dbName === $fileName) {
                continue;
            }
            $namesInFile[] = $fileName;
        }

        $undrafted = [];
        foreach ($candidates as $candidate) {
            if (in_array(strtolower(PlrFieldSerializer::toCP1252($candidate['name'])), $namesInFile, true)) {
                $result->addMessage('WARNING: ' . $candidate['name'] . ' is already in the .plr file under another pid; no new row written');
                continue;
            }
            $undrafted[] = $candidate;
        }

        return $undrafted;
    }

    /**
     * Compare database values to file values and build change set.
     *
     * @param string $line The current player record from the .plr file
     * @param array{pid: int, name: string, teamid: int, bird: int, cy: int, cyt: int, salary_yr1: int, salary_yr2: int, salary_yr3: int, salary_yr4: int, salary_yr5: int, salary_yr6: int, fa_signing_flag: int, exp: int, draftround: int, draftpickno: int, ordinal: int, droptime: int} $dbPlayer
     * @return array<string, int> Map of PlrFileWriter field name → new value (only fields that differ)
     */
    private function buildChangeSet(string $line, array $dbPlayer): array
    {
        $changes = [];

        foreach (self::DB_TO_PLR_FIELD_MAP as $dbField => $plrField) {
            $dbValue = $dbPlayer[$dbField];
            $fileValue = PlrFileWriter::readField($line, $plrField);

            if ($dbValue !== $fileValue) {
                $changes[$plrField] = $dbValue;
            }
        }

        return $changes;
    }

    /**
     * Build the depth and active changes for a record of a charted team.
     *
     * Returns no changes when the record sits outside its DB team's slot block or
     * its file teamid differs from the DB teamid (a trade with no free slot).
     *
     * @param array{pid: int, teamid: int, ordinal: int, dc_teamid: int|null, dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_can_play_in_game: int, dc_minutes: int, dc_of: int, dc_df: int, dc_oi: int, dc_di: int, dc_bh: int}|null $row
     * @return array<string, int>
     */
    private function buildDepthChangeSet(string $line, ?array $row): array
    {
        if ($row === null) {
            return [];
        }

        $ordinal = PlrTradeRelocator::readOrdinal($line);
        $blockTeam = intdiv($ordinal - 1, PlrTradeRelocator::SLOTS_PER_TEAM) + 1;
        if ($blockTeam !== $row['teamid'] || PlrFileWriter::readField($line, 'teamid') !== $row['teamid']) {
            return [];
        }

        $changes = [];
        foreach (self::DEPTH_TO_PLR_FIELD_MAP as $dbField => $plrField) {
            $dbValue = $row[$dbField];
            if ($dbValue !== PlrFileWriter::readField($line, $plrField)) {
                $changes[$plrField] = $dbValue;
            }
        }

        return $changes;
    }

    /**
     * Last offseason pass: JSB writes previousTeamIndex from the 03 save (R1, 647/647 rows).
     * New rookie rows and pids missing from the snapshot keep the bytes already written.
     *
     * @param array<int, string> $lines
     * @param array<int, array{cy: int, cyt: int}> $baseContractByPid
     * @param array<int, array{teamid: int, ordinal: int}> $preFa
     * @return array<int, string>
     */
    private function writePreviousTeamIndex(array $lines, array $baseContractByPid, array $preFa, PlrWriteResult $result): array
    {
        $misses = 0;
        foreach (PlrFileWriter::indexPlayerRecords($lines) as $lineIndex => $pid) {
            if (!isset($baseContractByPid[$pid])) {
                continue;
            }
            if (!isset($preFa[$pid])) {
                $misses++;
                continue;
            }
            $base = $baseContractByPid[$pid];
            $snap = $preFa[$pid];
            $prev = PlrOffseasonContractPolicy::previousTeamIndex($base['cy'], $base['cyt'], $snap['teamid'], $snap['ordinal']);
            $line = $lines[$lineIndex];
            $old = PlrFileWriter::readField($line, 'previousTeamIndex');
            if ($old === $prev) {
                continue;
            }
            $lines[$lineIndex] = PlrFileWriter::applyChangesToRecord($line, ['previousTeamIndex' => $prev]);
            $result->addPlayerChanges($pid, PlrFileWriter::readPlayerName($line), [
                ['field' => 'previousTeamIndex', 'old' => $old, 'new' => $prev],
            ]);
        }
        if ($misses > 0) {
            $result->addMessage($misses . ' players have no pre-FA snapshot row; previousTeamIndex left as written');
        }

        return $lines;
    }
}
