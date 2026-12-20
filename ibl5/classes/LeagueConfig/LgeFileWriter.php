<?php

declare(strict_types=1);

namespace LeagueConfig;

/**
 * LgeFileWriter - Flips a JSB .lge file from predraft to pre-camp state.
 *
 * JSB's Training Camp step runs only when the league file says the offseason
 * is at the pre-camp stage. The archive diff between a predraft and a
 * pre-camp save shows exactly five bytes change:
 *
 *   3995   year last digit   (year + 1)
 *   10432  draft-done flag   0 -> 1
 *   10482  FA-done flag      0 -> 1
 *   12002  phase             3 -> 7
 *   12004  phase (mirror)    3 -> 7
 *
 * LgeFileParser stays read-only; this class only writes.
 */
final class LgeFileWriter
{
    public const YEAR_OFFSET = LgeFileParser::SEASON_INFO_OFFSET;
    public const YEAR_WIDTH = 4;
    public const DRAFT_DONE_FLAG_OFFSET = 10432;
    public const FA_DONE_FLAG_OFFSET = 10482;
    /** @var list<int> */
    public const PHASE_OFFSETS = [12002, 12004];
    /** JSB's phase after the last playoff game and before its End Season button is pressed. */
    public const SEASON_NOT_ENDED_PHASE = '1';
    public const PREDRAFT_PHASE = '3';
    public const PRE_CAMP_PHASE = '7';

    private const MIN_LENGTH = 12005;

    /**
     * A save from before JSB's End Season step is refused. End Season ages every player and
     * rolls the career and history files, and no later step does that work.
     *
     * @throws \RuntimeException when the file is too short, the year field is not
     *                           4 digits, or a phase byte is neither '3' nor '7'
     */
    public static function markPreCamp(string $bytes): string
    {
        if (strlen($bytes) < self::MIN_LENGTH) {
            throw new \RuntimeException(
                'LGE file is ' . strlen($bytes) . ' bytes; need at least ' . self::MIN_LENGTH . '.'
            );
        }

        $year = substr($bytes, self::YEAR_OFFSET, self::YEAR_WIDTH);
        if (!ctype_digit($year)) {
            throw new \RuntimeException('LGE year field at offset ' . self::YEAR_OFFSET . ' is not 4 digits.');
        }

        if ($bytes[self::PHASE_OFFSETS[0]] === self::SEASON_NOT_ENDED_PHASE) {
            throw new \RuntimeException(
                'JSB has not ended the season in this save. Load it in JSB, click Progress, End Season, then Yes,'
                . ' and close Season Awards. JSB saves the league. Upload that save as the newest backup and run this export again.'
            );
        }

        $phases = [];
        foreach (self::PHASE_OFFSETS as $offset) {
            $value = $bytes[$offset];
            if ($value !== self::PREDRAFT_PHASE && $value !== self::PRE_CAMP_PHASE) {
                throw new \RuntimeException(
                    'LGE phase byte at offset ' . $offset . " is '" . $value . "'; expected '"
                    . self::PREDRAFT_PHASE . "' or '" . self::PRE_CAMP_PHASE . "'."
                );
            }
            $phases[] = $value;
        }

        $flagsDone = $bytes[self::DRAFT_DONE_FLAG_OFFSET] === '1' && $bytes[self::FA_DONE_FLAG_OFFSET] === '1';
        if ($phases === [self::PRE_CAMP_PHASE, self::PRE_CAMP_PHASE] && $flagsDone) {
            return $bytes;
        }

        if ($phases !== [self::PREDRAFT_PHASE, self::PREDRAFT_PHASE]) {
            throw new \RuntimeException('LGE phase bytes at offsets 12002 and 12004 disagree.');
        }

        /** @infection-ignore-all Equivalent: ctype_digit above proved $year is 4 digits, and PHP adds a numeric string to an int as a number, so dropping the cast gives the same sum. */
        $nextYear = str_pad((string) ((int) $year + 1), self::YEAR_WIDTH, '0', STR_PAD_LEFT);
        $bytes = substr_replace($bytes, $nextYear, self::YEAR_OFFSET, self::YEAR_WIDTH);
        $bytes[self::DRAFT_DONE_FLAG_OFFSET] = '1';
        $bytes[self::FA_DONE_FLAG_OFFSET] = '1';
        foreach (self::PHASE_OFFSETS as $offset) {
            $bytes[$offset] = self::PRE_CAMP_PHASE;
        }

        return $bytes;
    }
}
