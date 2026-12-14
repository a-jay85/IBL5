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
 *     fa_signing_flag: int, exp: int, draftround: int, draftpickno: int, ordinal: int, droptime: int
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

    /** ibl_plr_snapshots.snapshot_phase for the roster copy taken when the phase is set to Free Agency. */
    public const PRE_FA_SNAPSHOT_PHASE = 'offseason-prefa';

    /** Last team-block ordinal: team t owns (t-1)*30+1 .. t*30, 32 teams. Above it is the FA area. */
    public const LAST_TEAM_ORDINAL = 960;

    /**
     * True when the player still has a paid year after $cy: the same "no contract" rule
     * League uses (next year past 6, or a zero salary next year, means no contract).
     * salaryForYear returns 0 past year 6, so that covers the year-7 case.
     *
     * @param ExportPlayer $player
     */
    private static function isUnderContract(int $cy, array $player): bool
    {
        return self::salaryForYear($player, $cy + 1) !== 0;
    }

    /**
     * JSB R1: previousTeamIndex at the offseason export. Evidence: 647/647 rows, s03 -> a04.
     * -1 when the base contract is in its last year, or the pre-FA row sat in the FA area.
     * A pre-FA teamid of 0 also gives -1, from the teamid - 1 at the end.
     */
    public static function previousTeamIndex(int $baseCy, int $baseCyt, int $snapTeamid, int $snapOrdinal): int
    {
        if ($baseCyt > 0 && $baseCy >= $baseCyt) {
            return -1;
        }
        if ($snapOrdinal > self::LAST_TEAM_ORDINAL) {
            return -1;
        }

        return $snapTeamid - 1;
    }

    /**
     * Site release marker (D2): waiver drops write ordinal 1000 and a droptime; claims write
     * ordinal 800 and FA signings set fa_signing_flag, so neither matches. Only a waiver claim
     * clears droptime, so a drop from before $releasedSince (the season start) is an old one.
     *
     * @param ExportPlayer $player
     */
    public static function isSiteRelease(array $player, int $releasedSince): bool
    {
        return $player['ordinal'] > self::LAST_TEAM_ORDINAL
            && $player['droptime'] > 0
            && $player['droptime'] >= $releasedSince
            && $player['fa_signing_flag'] === 0;
    }

    /**
     * @param array<int, ExportPlayer> $dbPlayers keyed by pid
     * @param int $releasedSince unix time the season started; older waiver drops are not releases
     * @return array{players: array<int, ExportPlayer>, releasePids: array<int, true>, warnings: list<string>}
     */
    public static function apply(array $dbPlayers, int $releasedSince): array
    {
        $players = [];
        $releasePids = [];
        $warnings = [];

        foreach ($dbPlayers as $pid => $player) {
            // A rookie released on the site follows R4/R5 like a veteran (pid 2055: a04 cy 1, cyt 0, FA area).
            if ($player['exp'] === 0 && !self::isSiteRelease($player, $releasedSince)) {
                $players[$pid] = self::applyRookie($player, $warnings);
                continue;
            }

            $player = self::fillContractTotal($player);
            $onTeam = $player['teamid'] >= 1 && $player['teamid'] <= PlrTradeRelocator::MAX_TEAM_ID;

            if (self::isSiteRelease($player, $releasedSince)) {
                if (!$onTeam) {
                    $warnings[] = 'WARNING: pid ' . $pid . ' (' . $player['name'] . ') is marked released but has teamid 0;'
                        . ' export before Set Waivers To Free Agents';
                }
                if (!self::hasAnySalary($player)) {
                    // JSB R4: a release with no salary in any year ends cy 1, cyt 0, bird 0 (pids 31, 46, 54, 215, 280, 2055).
                    $player['bird'] = 0;
                    $player['cy'] = 1;
                    $player['cyt'] = 0;
                    $player['fa_signing_flag'] = 0;
                } else {
                    // JSB R5: a release with salary keeps the contract and the Bird years (pids 1766, 156, 131, 1270, 112).
                    $player = self::advanceContract($player);
                }
                if ($onTeam) {
                    $releasePids[$pid] = true;
                }
                $players[$pid] = $player;
                continue;
            }

            if (self::contractEnds($player)) {
                $players[$pid] = self::expire($player);
                if ($onTeam) {
                    $releasePids[$pid] = true;
                }
                continue;
            }

            // JSB R6: a player JSB released before the 03 import sits in the FA area with his team
            // and no droptime. JSB keeps him there with his contract (11/11 such rows s03 -> a04, pid 1529).
            if ($onTeam && $player['ordinal'] > self::LAST_TEAM_ORDINAL && $player['fa_signing_flag'] === 0) {
                $releasePids[$pid] = true;
            }

            $player['cy']++;
            $player['fa_signing_flag'] = 0;
            $players[$pid] = $player;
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
     * JSB R2: cyt is the last year with a nonzero salary (16,065/16,065 rows over 44 files).
     * A player with no salary keeps his cyt, since no year matches.
     *
     * @param ExportPlayer $player
     * @return ExportPlayer
     */
    private static function fillContractTotal(array $player): array
    {
        for ($year = self::MAX_CONTRACT_YEAR; $year >= 1; $year--) {
            if (self::salaryForYear($player, $year) !== 0) {
                $player['cyt'] = $year;
                break;
            }
        }

        return $player;
    }

    /**
     * JSB R3: cy 0 with cyt 0 has no contract; cyt > 0 with cy >= cyt is in its last year.
     * Both clear. Anything else advances one year (pid 183: cy 6, cyt 0 became 7).
     *
     * @param ExportPlayer $player
     */
    private static function contractEnds(array $player): bool
    {
        if ($player['cy'] === 0 && $player['cyt'] === 0) {
            return true;
        }

        return $player['cyt'] > 0 && $player['cy'] >= $player['cyt'];
    }

    /**
     * Apply the R3 three-way rule to a contract that stays with the player.
     * Only site releases reach here, and isSiteRelease already needs fa_signing_flag 0.
     *
     * @param ExportPlayer $player
     * @return ExportPlayer
     */
    private static function advanceContract(array $player): array
    {
        if (self::contractEnds($player)) {
            return self::expire($player);
        }
        $player['cy']++;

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
