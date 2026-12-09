<?php

declare(strict_types=1);

namespace PlrParser;

/**
 * Translates the site's contract columns into what JSB expects in an offseason .plr file.
 *
 * The site stores a new deal at cy 0 ("not started"). JSB's pre-camp file holds every
 * contract one year ahead, so the export advances cy for players under contract. A player
 * whose contract ran out gets zeroed contract fields, and a veteran on a team goes on the
 * release list so the export moves him to a free-agent slot. A drafted rookie the site has
 * not paid gets JSB's rookie pay table. Only the export file changes; the DB stays as is.
 *
 * @phpstan-type ExportPlayer array{
 *     pid: int, name: string, teamid: int, bird: int, cy: int, cyt: int,
 *     salary_yr1: int, salary_yr2: int, salary_yr3: int, salary_yr4: int, salary_yr5: int, salary_yr6: int,
 *     fa_signing_flag: int, exp: int, draftround: int, draftpickno: int
 * }
 */
final class PlrOffseasonContractPolicy
{
    public const MAX_CONTRACT_YEAR = 6;

    /**
     * JSB's 93-94 rookie pay table, round 1: pick => [yr1, yr2, yr3].
     *
     * @var array<int, array{0: int, 1: int, 2: int}>
     */
    private const ROOKIE_SCALE_ROUND_ONE = [
        1 => [321, 345, 369],
        2 => [287, 309, 330],
        3 => [258, 277, 297],
        4 => [232, 250, 267],
        5 => [210, 226, 242],
        6 => [191, 205, 220],
        7 => [174, 187, 201],
        8 => [160, 172, 184],
        9 => [147, 158, 169],
        10 => [139, 150, 160],
        11 => [132, 142, 152],
        12 => [126, 135, 145],
        13 => [119, 128, 137],
        14 => [113, 125, 131],
        15 => [108, 116, 124],
        16 => [102, 110, 118],
        17 => [97, 105, 112],
        18 => [92, 99, 106],
        19 => [88, 95, 101],
        20 => [85, 91, 97],
        21 => [81, 87, 93],
        22 => [78, 84, 90],
        23 => [75, 80, 86],
        24 => [72, 77, 83],
        25 => [69, 74, 79],
        26 => [67, 72, 77],
        27 => [65, 70, 75],
        28 => [64, 69, 74],
    ];

    /** JSB's round-two rookie deal: [yr1, yr2] for every pick 1-28. */
    private const ROOKIE_SCALE_ROUND_TWO = [35, 51];

    private const SALARY_KEYS = ['salary_yr1', 'salary_yr2', 'salary_yr3', 'salary_yr4', 'salary_yr5', 'salary_yr6'];

    /**
     * True when the player still has a paid year after $cy: the same "no contract" rule
     * League uses (next year past 6, or a zero salary next year, means no contract).
     *
     * @param ExportPlayer $player
     */
    public static function isUnderContract(int $cy, array $player): bool
    {
        $next = $cy + 1;
        if ($next > self::MAX_CONTRACT_YEAR) {
            return false;
        }

        return self::salaryForYear($player, $next) !== 0;
    }

    /**
     * @param array<int, ExportPlayer> $dbPlayers keyed by pid
     * @return array{players: array<int, ExportPlayer>, releasePids: array<int, true>, warnings: list<string>}
     */
    public static function apply(array $dbPlayers): array
    {
        $players = [];
        $releasePids = [];
        $warnings = [];

        foreach ($dbPlayers as $pid => $player) {
            if ($player['exp'] === 0) {
                $players[$pid] = self::applyRookie($player, $warnings);
                continue;
            }

            if (self::isUnderContract($player['cy'], $player)) {
                $player['cy']++;
                $player['fa_signing_flag'] = 0;
                $players[$pid] = $player;
                continue;
            }

            $players[$pid] = self::expire($player);
            if ($player['teamid'] >= 1 && $player['teamid'] <= PlrTradeRelocator::MAX_TEAM_ID) {
                $releasePids[$pid] = true;
            }
        }

        return ['players' => $players, 'releasePids' => $releasePids, 'warnings' => $warnings];
    }

    /**
     * @param ExportPlayer $player
     * @param list<string> $warnings
     * @return ExportPlayer
     */
    private static function applyRookie(array $player, array &$warnings): array
    {
        $round = $player['draftround'];
        $pick = $player['draftpickno'];

        // A salary saved on the site wins, so a signing is never wiped.
        if (self::hasAnySalary($player)) {
            if (self::isUnderContract($player['cy'], $player)) {
                $player['cy']++;
            }
            if ($round >= 1) {
                $player['bird'] = 0;
                $player['fa_signing_flag'] = 1;
            } else {
                $player['fa_signing_flag'] = 0;
            }

            return $player;
        }

        if ($round === 0) {
            return self::expire($player);
        }

        $player = self::expire($player);
        $player['bird'] = 0;
        $player['fa_signing_flag'] = 1;

        if ($round === 1 && isset(self::ROOKIE_SCALE_ROUND_ONE[$pick])) {
            [$player['salary_yr1'], $player['salary_yr2'], $player['salary_yr3']] = self::ROOKIE_SCALE_ROUND_ONE[$pick];
            $player['cy'] = 1;
            $player['cyt'] = 3;

            return $player;
        }

        if ($round === 2 && $pick >= 1 && $pick <= count(self::ROOKIE_SCALE_ROUND_ONE)) {
            [$player['salary_yr1'], $player['salary_yr2']] = self::ROOKIE_SCALE_ROUND_TWO;
            $player['cy'] = 1;
            $player['cyt'] = 2;

            return $player;
        }

        $warnings[] = 'WARNING: pid ' . $player['pid'] . ' (' . $player['name'] . ') round ' . $round
            . ' pick ' . $pick . ' has no JSB rookie pay entry; contract left at zero';

        return $player;
    }

    /**
     * Zero the contract fields. teamid and bird stay.
     *
     * @param ExportPlayer $player
     * @return ExportPlayer
     */
    private static function expire(array $player): array
    {
        $player['cy'] = 0;
        $player['cyt'] = 0;
        foreach (self::SALARY_KEYS as $key) {
            $player[$key] = 0;
        }
        $player['fa_signing_flag'] = 0;

        return $player;
    }

    /**
     * @param ExportPlayer $player
     */
    private static function hasAnySalary(array $player): bool
    {
        foreach (self::SALARY_KEYS as $key) {
            if ($player[$key] !== 0) {
                return true;
            }
        }

        return false;
    }

    /**
     * @param ExportPlayer $player
     */
    private static function salaryForYear(array $player, int $year): int
    {
        return match ($year) {
            1 => $player['salary_yr1'],
            2 => $player['salary_yr2'],
            3 => $player['salary_yr3'],
            4 => $player['salary_yr4'],
            5 => $player['salary_yr5'],
            6 => $player['salary_yr6'],
            default => 0,
        };
    }
}
