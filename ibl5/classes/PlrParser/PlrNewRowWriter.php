<?php

declare(strict_types=1);

namespace PlrParser;

/**
 * Builds brand-new 607-byte .plr rows for rookies and places them in empty slots.
 *
 * The row starts from TEMPLATE_RECORD, a real JSB-written pre-camp rookie row
 * (Tony Jackson, pid 1999). Every field the site knows is overwritten. Bytes with
 * no site source, such as the personality digits at 274-285, keep the template
 * value. Depth and active bytes 132-137
 * belong to the export's depth pass.
 */
final class PlrNewRowWriter
{
    public const TEMPLATE_RECORD = '   1                    Tony Jackson22  1999 1  29PG  672345 128 391  19  62  12  68  66 372 647 249 136   9  58 5 9 4 9 3 1 1 9 2 200000150   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0 3 5 5 1 3 2 2 5 4 0 0 1 3   0 258 277 297   0   0   01111 1 31 1 0 00000 0 0 0 0 0 0 0 0 0 0 0 0     0     0     0     0     0     0     0     0     0     0     0     0    0    0    0    0    0    0    0    0    0    0    0    0    0    0    0                                05100072188  0  0  0  0  0  0  0  0  0  0  0  0 0 0 0 0 0 0 0 0';

    /** @var list<string> plr 52-111 order */
    public const STAT_KEYS = ['g', 'min', 'fgm', 'fga', 'ftm', 'fta', 'tgm', 'tga', 'orb', 'reb', 'ast', 'stl', 'to', 'blk', 'pf'];

    /** @var list<string> plr 112-127 order */
    public const DIGIT_KEYS = ['oo', 'od', 'do', 'dd', 'po', 'pd', 'to', 'td'];

    private const OFFSET_NAME = 4;
    private const WIDTH_NAME = 32;
    private const OFFSET_AGE = 36;
    private const WIDTH_AGE = 2;
    private const OFFSET_PEAK = 46;
    private const WIDTH_PEAK = 4;
    private const OFFSET_POS = 50;
    private const WIDTH_POS = 2;
    private const OFFSET_STATS = 52;
    private const WIDTH_STAT = 4;
    private const OFFSET_DIGITS = 112;
    private const WIDTH_DIGIT = 2;
    private const OFFSET_CLUTCH = 128;
    private const OFFSET_CONSISTENCY = 130;
    private const OFFSET_TALENT = 268;
    private const OFFSET_SKILL = 270;
    private const OFFSET_INTANGIBLES = 272;
    private const OFFSET_HEIGHT = 550;
    private const WIDTH_HEIGHT = 2;
    private const OFFSET_WEIGHT = 552;
    private const WIDTH_WEIGHT = 3;
    private const OFFSET_DRAFT_ROUND = 326;
    private const OFFSET_DRAFT_PICK = 328;
    private const WIDTH_DRAFT = 2;

    private const CONTRACT_KEYS = [
        'bird', 'cy', 'cyt', 'salary_yr1', 'salary_yr2', 'salary_yr3', 'salary_yr4', 'salary_yr5', 'salary_yr6',
        'freeAgentSigningFlag',
    ];

    /**
     * @param array{
     *     name: string, age: int, pid: int, teamid: int, peak: int, pos: string,
     *     stats: array<string, int>, digits: array<string, int>,
     *     clutch: int, consistency: int, talent: int, skill: int, intangibles: int,
     *     height: int, weight: int, draftRound: int, draftPick: int,
     *     bird?: int, cy?: int, cyt?: int,
     *     salary_yr1?: int, salary_yr2?: int, salary_yr3?: int, salary_yr4?: int, salary_yr5?: int, salary_yr6?: int,
     *     freeAgentSigningFlag?: int
     * } $input
     * @throws \InvalidArgumentException when a value is wider than its field
     */
    public static function buildRecord(array $input, int $ordinal): string
    {
        $record = self::TEMPLATE_RECORD;

        $record = self::put($record, PlrFileWriter::OFFSET_ORDINAL, PlrFileWriter::WIDTH_ORDINAL, (string) $ordinal, 'ordinal');
        $record = self::put($record, self::OFFSET_NAME, self::WIDTH_NAME, PlrFieldSerializer::toCP1252($input['name']), 'name');
        $record = self::put($record, self::OFFSET_AGE, self::WIDTH_AGE, (string) $input['age'], 'age');
        $record = self::put($record, PlrFileWriter::OFFSET_PID, PlrFileWriter::WIDTH_PID, (string) $input['pid'], 'pid');
        $record = self::put($record, self::OFFSET_PEAK, self::WIDTH_PEAK, (string) $input['peak'], 'peak');
        $record = self::put($record, self::OFFSET_POS, self::WIDTH_POS, $input['pos'], 'pos');

        foreach (self::STAT_KEYS as $i => $key) {
            $record = self::put($record, self::OFFSET_STATS + $i * self::WIDTH_STAT, self::WIDTH_STAT, (string) $input['stats'][$key], $key);
        }
        foreach (self::DIGIT_KEYS as $i => $key) {
            $record = self::put($record, self::OFFSET_DIGITS + $i * self::WIDTH_DIGIT, self::WIDTH_DIGIT, (string) $input['digits'][$key], 'digit ' . $key);
        }

        $record = self::put($record, self::OFFSET_CLUTCH, 2, (string) $input['clutch'], 'clutch');
        $record = self::put($record, self::OFFSET_CONSISTENCY, 2, (string) $input['consistency'], 'consistency');
        $record = self::put($record, self::OFFSET_TALENT, 2, (string) $input['talent'], 'talent');
        $record = self::put($record, self::OFFSET_SKILL, 2, (string) $input['skill'], 'skill');
        $record = self::put($record, self::OFFSET_INTANGIBLES, 2, (string) $input['intangibles'], 'intangibles');
        $record = self::put($record, self::OFFSET_HEIGHT, self::WIDTH_HEIGHT, (string) $input['height'], 'height');
        $record = self::put($record, self::OFFSET_WEIGHT, self::WIDTH_WEIGHT, (string) $input['weight'], 'weight');
        $record = self::put($record, self::OFFSET_DRAFT_ROUND, self::WIDTH_DRAFT, (string) $input['draftRound'], 'draft round');
        $record = self::put($record, self::OFFSET_DRAFT_PICK, self::WIDTH_DRAFT, (string) $input['draftPick'], 'draft pick');

        $changes = ['teamid' => $input['teamid']];
        foreach (self::CONTRACT_KEYS as $key) {
            $changes[$key] = $input[$key] ?? 0;
        }

        try {
            $record = PlrFileWriter::applyChangesToRecord($record, $changes);
        } catch (\OverflowException $e) {
            throw new \InvalidArgumentException($e->getMessage(), 0, $e);
        }

        // JSB writes a rookie's previous-team index equal to his current one. The derived-field
        // pass computes it from the template's team, so set it here. A free agent (tid 0) gets -1.
        $currentIndex = $input['teamid'] - 1;

        return PlrFileWriter::applyChangesToRecord($record, ['previousTeamIndex' => $currentIndex]);
    }

    /**
     * The name field of a player record, without its padding (names are right-aligned).
     * Bytes stay in Windows-1252.
     */
    public static function readName(string $line): string
    {
        return trim(substr($line, self::OFFSET_NAME, self::WIDTH_NAME));
    }

    /**
     * Writes each input into the first empty slot of its tid's range (team block for
     * tid 1-32, ordinals 961-1440 for tid 0). A full range adds a warning and skips the row.
     * A released rookie goes to 961-1440 and keeps his teamid, like any released player (pid 2055).
     *
     * @param array<int, string> $lines .plr lines from PlrFileWriter::splitIntoLines()
     * @param list<array{
     *     name: string, age: int, pid: int, teamid: int, peak: int, pos: string,
     *     stats: array<string, int>, digits: array<string, int>,
     *     clutch: int, consistency: int, talent: int, skill: int, intangibles: int,
     *     height: int, weight: int, draftRound: int, draftPick: int,
     *     bird?: int, cy?: int, cyt?: int,
     *     salary_yr1?: int, salary_yr2?: int, salary_yr3?: int, salary_yr4?: int, salary_yr5?: int, salary_yr6?: int,
     *     freeAgentSigningFlag?: int
     * }> $inputs
     * @param array<int, true> $releasePids
     */
    public static function placeNewRows(array $lines, array $inputs, array $releasePids = []): PlrRelocationResult
    {
        $lineByOrdinal = PlrTradeRelocator::mapOrdinals($lines);
        $moves = [];
        $warnings = [];

        foreach ($inputs as $input) {
            $tid = $input['teamid'];
            $released = isset($releasePids[$input['pid']]);
            $ordinal = PlrTradeRelocator::findEmptySlot($lines, $lineByOrdinal, $released ? 0 : $tid);
            if ($ordinal === null) {
                $warnings[] = 'WARNING: no empty slot in ' . ($released ? 'free-agent area' : 'team ' . $tid . ' block') . ' for new pid ' . $input['pid'] . '; row not written';
                continue;
            }

            $record = self::buildRecord($input, $ordinal);
            if ($released) {
                $record = PlrTradeRelocator::releaseRecord($record, $ordinal, $tid, $tid);
            }
            $lines[$lineByOrdinal[$ordinal]] = $record;
            $moves[] = [
                'pid' => $input['pid'],
                'name' => $input['name'],
                'oldOrdinal' => 0,
                'newOrdinal' => $ordinal,
                'oldTid' => 0,
                'newTid' => $tid,
            ];
        }

        return new PlrRelocationResult($lines, $moves, $warnings);
    }

    private static function put(string $record, int $offset, int $width, string $value, string $label): string
    {
        if (strlen($value) > $width) {
            throw new \InvalidArgumentException(
                'Value "' . $value . '" for ' . $label . ' is ' . strlen($value) . ' characters but field width is ' . $width
            );
        }

        return substr_replace($record, str_pad($value, $width, ' ', STR_PAD_LEFT), $offset, $width);
    }
}
