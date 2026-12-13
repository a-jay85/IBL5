<?php

declare(strict_types=1);

namespace PlrParser;

/**
 * Moves traded .plr records into the first empty slot of their new team's block.
 *
 * JSB keeps each team's players in a 30-slot ordinal block: team t owns
 * ordinals (t-1)*30+1 .. t*30. A record whose file teamid differs from the
 * database teamid is swapped with the first pid-0 line of the target block.
 * The empty line takes the vacated ordinal, so every line keeps its length and
 * the file keeps its size. Candidates move in ascending source ordinal, and a
 * slot vacated by an earlier move is free for a later one.
 *
 * Findings behind these rules: ibl5/docs/JSB_EXPORT_RUNBOOK.md (F1-F5).
 */
final class PlrTradeRelocator
{
    public const SLOTS_PER_TEAM = 30;
    public const MAX_TEAM_ID = 32;

    /**
     * @param bool $includeFreeAgentMoves when true, tid 0 counts as a valid end of a move:
     *        signings (tid 0 to team) and releases (team to tid 0) relocate too. Off by
     *        default so the standard export stays byte-identical.
     */
    public function __construct(private readonly bool $includeFreeAgentMoves = false)
    {
    }

    /**
     * @param array<int, string> $lines .plr lines from PlrFileWriter::splitIntoLines()
     * @param array<int, int> $dbTeamByPid pid => current database teamid
     * @param array<int, true> $releasePids pids whose contract ran out; in offseason mode each one
     *        in a team block moves to the first empty free-agent slot (961-1440) before any trade;
     *        one already in 961-1440 stays put and gets the release fields only when its file
     *        teamid differs from the database teamid
     * @throws \RuntimeException when a released player finds no empty free-agent slot
     */
    public function relocate(array $lines, array $dbTeamByPid, array $releasePids = []): PlrRelocationResult
    {
        $lineByOrdinal = self::mapOrdinals($lines);

        $moves = [];
        $warnings = [];

        if ($this->includeFreeAgentMoves) {
            foreach ($lineByOrdinal as $sourceOrdinal => $sourceIndex) {
                $record = $lines[$sourceIndex];
                $pid = self::readPid($record);
                // An empty row reads as pid 0, which is never in $releasePids.
                if (!isset($releasePids[$pid])) {
                    continue;
                }

                if ($sourceOrdinal > self::MAX_TEAM_ID * self::SLOTS_PER_TEAM) {
                    // Already in the free-agent area: no move, only fix a stale file teamid in place.
                    $fileTid = PlrFileWriter::readField($record, 'teamid');
                    $tid = $dbTeamByPid[$pid] ?? $fileTid;
                    if ($tid !== $fileTid) {
                        $lines[$sourceIndex] = self::releaseRecord($record, $sourceOrdinal, $fileTid, $tid);
                    }
                    continue;
                }

                $targetOrdinal = self::findEmptySlot($lines, $lineByOrdinal, 0);
                if ($targetOrdinal === null) {
                    throw new \RuntimeException('No empty free-agent slot (961-1440) for pid ' . $pid . '; export stopped');
                }

                $fileTid = PlrFileWriter::readField($record, 'teamid');
                $tid = $dbTeamByPid[$pid] ?? $fileTid;
                $lines = self::swapIntoSlot(
                    $lines,
                    $lineByOrdinal,
                    $sourceOrdinal,
                    $targetOrdinal,
                    self::releaseRecord($record, $targetOrdinal, $fileTid, $tid),
                );

                $moves[] = [
                    'pid' => $pid,
                    'name' => PlrFileWriter::readPlayerName($record),
                    'oldOrdinal' => $sourceOrdinal,
                    'newOrdinal' => $targetOrdinal,
                    'oldTid' => $tid,
                    'newTid' => $tid,
                ];
            }
        }

        $candidates = $this->findCandidates($lines, $lineByOrdinal, $dbTeamByPid, $releasePids);

        foreach ($candidates as $candidate) {
            ['ordinal' => $sourceOrdinal, 'pid' => $pid, 'oldTid' => $oldTid, 'newTid' => $newTid] = $candidate;

            $targetOrdinal = self::findEmptySlot($lines, $lineByOrdinal, $newTid);
            if ($targetOrdinal === null) {
                $warnings[] = 'WARNING: no empty slot in team ' . $newTid . ' block for pid ' . $pid
                    . '; teamid written in place';
                continue;
            }

            $record = $lines[$lineByOrdinal[$sourceOrdinal]];
            $lines = self::swapIntoSlot(
                $lines,
                $lineByOrdinal,
                $sourceOrdinal,
                $targetOrdinal,
                $this->moveRecord($record, $targetOrdinal, $newTid),
            );

            $moves[] = [
                'pid' => $pid,
                'name' => PlrFileWriter::readPlayerName($record),
                'oldOrdinal' => $sourceOrdinal,
                'newOrdinal' => $targetOrdinal,
                'oldTid' => $oldTid,
                'newTid' => $newTid,
            ];
        }

        return new PlrRelocationResult($lines, $moves, $warnings);
    }

    /**
     * @param array<int, string> $lines
     * @return array<int, int> ordinal => line index, for ordinals 1..1440
     */
    public static function mapOrdinals(array $lines): array
    {
        $map = [];
        foreach ($lines as $index => $line) {
            $ordinal = self::readOrdinal($line);
            if ($ordinal >= 1 && $ordinal <= PlrFileWriter::MAX_PLAYER_ORDINAL && !isset($map[$ordinal])) {
                $map[$ordinal] = $index;
            }
        }

        return $map;
    }

    /**
     * @param array<int, string> $lines
     * @param array<int, int> $lineByOrdinal
     * @param array<int, int> $dbTeamByPid
     * @param array<int, true> $releasePids
     * @return list<array{ordinal: int, pid: int, oldTid: int, newTid: int}>
     */
    private function findCandidates(array $lines, array $lineByOrdinal, array $dbTeamByPid, array $releasePids): array
    {
        $candidates = [];
        foreach ($lineByOrdinal as $ordinal => $index) {
            $line = $lines[$index];
            $pid = self::readPid($line);
            if ($pid === 0 || !isset($dbTeamByPid[$pid]) || isset($releasePids[$pid])) {
                continue;
            }

            $fileTid = PlrFileWriter::readField($line, 'teamid');
            $dbTid = $dbTeamByPid[$pid];
            if ($this->isResignedFromFreeAgentArea($ordinal, $fileTid, $dbTid)) {
                $candidates[] = ['ordinal' => $ordinal, 'pid' => $pid, 'oldTid' => $fileTid, 'newTid' => $dbTid];
                continue;
            }
            if ($fileTid === $dbTid || !$this->isMovableTeam($fileTid) || !$this->isMovableTeam($dbTid)) {
                continue;
            }

            $candidates[] = ['ordinal' => $ordinal, 'pid' => $pid, 'oldTid' => $fileTid, 'newTid' => $dbTid];
        }

        usort($candidates, static fn (array $a, array $b): int => $a['ordinal'] <=> $b['ordinal']);

        return $candidates;
    }

    /**
     * @param array<int, string> $lines
     * @param array<int, int> $lineByOrdinal
     */
    public static function findEmptySlot(array $lines, array $lineByOrdinal, int $teamid): ?int
    {
        [$first, $last] = self::slotRange($teamid);

        for ($ordinal = $first; $ordinal <= $last; $ordinal++) {
            if (!isset($lineByOrdinal[$ordinal])) {
                continue;
            }
            if (self::readPid($lines[$lineByOrdinal[$ordinal]]) === 0) {
                return $ordinal;
            }
        }

        return null;
    }

    /**
     * Ordinal range a tid's rows live in: the team block for tid 1-32, and the
     * 961-1440 tail (released and undrafted rows) for tid 0.
     *
     * @return array{0: int, 1: int} [first, last] ordinal
     */
    private static function slotRange(int $teamid): array
    {
        if ($teamid === 0) {
            return [self::MAX_TEAM_ID * self::SLOTS_PER_TEAM + 1, PlrFileWriter::MAX_PLAYER_ORDINAL];
        }

        return [($teamid - 1) * self::SLOTS_PER_TEAM + 1, $teamid * self::SLOTS_PER_TEAM];
    }

    private function moveRecord(string $record, int $targetOrdinal, int $newTid): string
    {
        $previousTeamIndex = PlrFileWriter::readField($record, 'previousTeamIndex');

        $moved = self::writeOrdinal($record, $targetOrdinal);
        $moved = PlrFileWriter::applyChangesToRecord($moved, ['teamid' => $newTid]);

        // applyChangesToRecord sets previousTeamIndex to oldTid-1. JSB kept the old value
        // on the sim08 to sim09 trade sample (F3), so restore it.
        return PlrFileWriter::applyChangesToRecord($moved, ['previousTeamIndex' => $previousTeamIndex]);
    }

    /**
     * Put $movedRecord in the target slot and give the empty line found there the source ordinal.
     *
     * @param array<int, string> $lines
     * @param array<int, int> $lineByOrdinal
     * @return array<int, string>
     */
    private static function swapIntoSlot(array $lines, array $lineByOrdinal, int $sourceOrdinal, int $targetOrdinal, string $movedRecord): array
    {
        $sourceIndex = $lineByOrdinal[$sourceOrdinal];
        $targetIndex = $lineByOrdinal[$targetOrdinal];
        $emptyLine = $lines[$targetIndex];

        $lines[$targetIndex] = $movedRecord;
        $lines[$sourceIndex] = self::writeOrdinal($emptyLine, $sourceOrdinal);

        return $lines;
    }

    /**
     * A released player keeps his teamid (JSB does), owns his rights, and has no current
     * or previous team index.
     */
    public static function releaseRecord(string $record, int $targetOrdinal, int $fileTid, int $tid): string
    {
        $released = self::writeOrdinal($record, $targetOrdinal);
        if ($tid !== $fileTid) {
            $released = PlrFileWriter::applyChangesToRecord($released, ['teamid' => $tid]);
        }

        // After the teamid change, which rewrites previousTeamIndex.
        return PlrFileWriter::applyChangesToRecord($released, [
            'contractOwnedBy' => $tid,
            'currentTeamIndex' => -1,
            'previousTeamIndex' => -1,
        ]);
    }

    private static function writeOrdinal(string $line, int $ordinal): string
    {
        return substr_replace(
            $line,
            PlrFieldSerializer::formatInt($ordinal, PlrFileWriter::WIDTH_ORDINAL),
            PlrFileWriter::OFFSET_ORDINAL,
            PlrFileWriter::WIDTH_ORDINAL,
        );
    }

    /**
     * Read a .plr line's ordinal. A line too short to hold one reads as 0.
     */
    public static function readOrdinal(string $line): int
    {
        return (int) substr($line, PlrFileWriter::OFFSET_ORDINAL, PlrFileWriter::WIDTH_ORDINAL);
    }

    private static function readPid(string $line): int
    {
        return (int) substr($line, PlrFileWriter::OFFSET_PID, PlrFileWriter::WIDTH_PID);
    }

    /**
     * Offseason only. A released row keeps its teamid in the free-agent area (961-1440).
     * When the same team signs or claims him back, file and database teamid match, so the
     * teamid test alone never moves him. Callers skip release pids before this check.
     */
    private function isResignedFromFreeAgentArea(int $ordinal, int $fileTid, int $dbTid): bool
    {
        return $this->includeFreeAgentMoves
            && $ordinal > self::MAX_TEAM_ID * self::SLOTS_PER_TEAM
            && $fileTid === $dbTid
            && self::isRealTeam($dbTid);
    }

    private function isMovableTeam(int $teamid): bool
    {
        return ($this->includeFreeAgentMoves && $teamid === 0) || self::isRealTeam($teamid);
    }

    private static function isRealTeam(int $teamid): bool
    {
        return $teamid >= 1 && $teamid <= self::MAX_TEAM_ID;
    }
}
