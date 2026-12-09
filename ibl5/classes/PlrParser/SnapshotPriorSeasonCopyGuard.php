<?php

declare(strict_types=1);

namespace PlrParser;

use Updater\Steps\IblHistPriorYearCopyCheck;

/**
 * Refuses a snapshot archive whose played rows repeat each player's prior-season line,
 * the failure migration 224 repaired for 1998 playoffs-rd1-gm4-7. The match is
 * migration 224's: same pid, season_year - 1, equal on the seven COMPARED_COLUMNS.
 * The limit is IblHistPriorYearCopyCheck::MAX_COPIES_PER_YEAR.
 */
final class SnapshotPriorSeasonCopyGuard
{
    /** @var list<string> */
    public const array COMPARED_COLUMNS = ['stats_gm', 'stats_min', 'stats_pts', 'stats_fgm', 'stats_fga', 'stats_reb', 'stats_ast'];

    /** Same scope as RefreshIblHistStep's snapshot filter: preseason and offseason% never feed ibl_hist. */
    public static function phaseFeedsIblHist(string $phase): bool
    {
        return $phase !== 'preseason' && !str_starts_with($phase, 'offseason');
    }

    /**
     * Counts rows with stats_gm > 0 equal to at least one same-pid prior line on every
     * compared column. A row counts once however many prior phases it matches (break
     * after the first match), as migration 224's EXISTS does.
     *
     * @param list<array<string, int|string|float>> $rows snapshot rows as built for upsertSnapshot; each has pid and every COMPARED_COLUMNS key
     * @param array<int, list<array<string, int>>> $priorLinesByPid from getPriorSeasonStatLines
     */
    public static function countCopies(array $rows, array $priorLinesByPid): int
    {
        $copies = 0;
        foreach ($rows as $row) {
            if ($row['stats_gm'] <= 0) {
                continue;
            }
            foreach ($priorLinesByPid[(int) $row['pid']] ?? [] as $prior) {
                if (self::linesMatch($row, $prior)) {
                    $copies++;
                    break;
                }
            }
        }

        return $copies;
    }

    public static function refuses(int $copies): bool
    {
        return $copies > IblHistPriorYearCopyCheck::MAX_COPIES_PER_YEAR;
    }

    public static function wouldRefuse(string $phase, int $copies): bool
    {
        return self::phaseFeedsIblHist($phase) && self::refuses($copies);
    }

    public static function refusalMessage(string $sourceArchive, int $seasonYear, string $phase, int $copies): string
    {
        return sprintf(
            'Refused snapshot archive %s for %d phase %s: %d played rows repeat the same player\'s %d line on games, minutes, points, FGM, FGA, rebounds and assists (limit %d). No row was written.',
            $sourceArchive,
            $seasonYear,
            $phase,
            $copies,
            $seasonYear - 1,
            IblHistPriorYearCopyCheck::MAX_COPIES_PER_YEAR,
        );
    }

    /**
     * @param array<string, int|string|float> $row
     * @param array<string, int> $prior
     */
    private static function linesMatch(array $row, array $prior): bool
    {
        foreach (self::COMPARED_COLUMNS as $column) {
            if ((int) $row[$column] !== ($prior[$column] ?? null)) {
                return false;
            }
        }

        return true;
    }
}
