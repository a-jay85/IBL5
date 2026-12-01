<?php

declare(strict_types=1);

namespace PlrParser;

use League\JsbConstants;

/**
 * Picks the depth-chart rows the JSB export may write.
 *
 * A team counts as charted when any of its fresh rows has dc_minutes > 0 or any
 * dc_*_depth > 0. A row is fresh when dc_teamid (the team whose GM last wrote
 * it) equals teamid and the player is not on waivers (ordinal at most 960).
 * Post-sim parsing never writes those columns, so a team with no fresh chart
 * value never submitted a chart and its JSB bytes must pass through unchanged,
 * a relocated traded player's included. A charted team's stale rows are written
 * as unsubmitted: depth 0, minutes 0, can play.
 */
final class PlrDepthChartSelector
{
    private const MAX_TEAM_ID = 32;

    private const DEPTH_COLUMNS = ['dc_pg_depth', 'dc_sg_depth', 'dc_sf_depth', 'dc_pf_depth', 'dc_c_depth'];

    /**
     * Return the pid-keyed rows of charted teams only.
     *
     * @param array<int, array{pid: int, teamid: int, ordinal: int, dc_teamid: int|null, dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_can_play_in_game: int, dc_minutes: int, dc_of: int, dc_df: int, dc_oi: int, dc_di: int, dc_bh: int}> $rows
     * A charted team's fresh rows are written as stored. That includes a traded player once the new
     * GM submits, because the submit stamps dc_teamid. Its stale rows come back as unsubmitted().
     *
     * @param array<int, int>|null $sourceTeamByPid pid => teamid in the source .plr. When given, a player
     *        only counts toward charting his team if his source team equals his DB team. A traded
     *        player alone does not mark his new team charted, because until that GM submits a chart
     *        his dc_* values are still his old team's.
     * @return array<int, array{pid: int, teamid: int, ordinal: int, dc_teamid: int|null, dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_can_play_in_game: int, dc_minutes: int, dc_of: int, dc_df: int, dc_oi: int, dc_di: int, dc_bh: int}>
     */
    public static function chartedByPid(array $rows, ?array $sourceTeamByPid = null): array
    {
        $chartedTeams = [];
        foreach ($rows as $pid => $row) {
            if ($sourceTeamByPid !== null && ($sourceTeamByPid[$pid] ?? null) !== $row['teamid']) {
                continue;
            }
            if (self::isStale($row)) {
                continue;
            }
            if (self::isRealTeam($row['teamid']) && self::hasChartValue($row)) {
                $chartedTeams[$row['teamid']] = $row['teamid'];
            }
        }

        $result = [];
        foreach ($rows as $pid => $row) {
            if (isset($chartedTeams[$row['teamid']])) {
                $result[$pid] = self::isStale($row) ? self::unsubmitted($row) : $row;
            }
        }

        return $result;
    }

    /**
     * Map pid => teamid from raw .plr lines.
     *
     * @param array<int, string> $lines
     * @return array<int, int>
     */
    public static function sourceTeamByPid(array $lines): array
    {
        $map = [];
        foreach (PlrFileWriter::indexPlayerRecords($lines) as $lineIndex => $pid) {
            $map[$pid] = PlrFileWriter::readField($lines[$lineIndex], 'teamid');
        }

        return $map;
    }

    /**
     * Count the distinct teams present in a chartedByPid() result.
     *
     * @param array<int, array{teamid: int, ...}> $charted
     */
    public static function countTeams(array $charted): int
    {
        return count(array_unique(array_column($charted, 'teamid')));
    }

    private static function isRealTeam(int $teamid): bool
    {
        return $teamid >= 1 && $teamid <= self::MAX_TEAM_ID;
    }

    /**
     * A row is stale when no GM of the player's current team wrote its dc_* values,
     * or when the player is on waivers (ordinal above JsbConstants::WAIVERS_ORDINAL).
     * That covers a traded or signed player whose new GM has not submitted, a waived
     * player even on the team that dropped him, and a row no GM has ever written
     * (dc_teamid NULL).
     *
     * @param array{teamid: int, ordinal: int, dc_teamid: int|null, ...} $row
     */
    private static function isStale(array $row): bool
    {
        return $row['dc_teamid'] !== $row['teamid'] || $row['ordinal'] > JsbConstants::WAIVERS_ORDINAL;
    }

    /**
     * The values a charted team's export gives a player who is left off the chart.
     *
     * @param array{pid: int, teamid: int, ordinal: int, dc_teamid: int|null, dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_can_play_in_game: int, dc_minutes: int, dc_of: int, dc_df: int, dc_oi: int, dc_di: int, dc_bh: int} $row
     * @return array{pid: int, teamid: int, ordinal: int, dc_teamid: int|null, dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_can_play_in_game: int, dc_minutes: int, dc_of: int, dc_df: int, dc_oi: int, dc_di: int, dc_bh: int}
     */
    private static function unsubmitted(array $row): array
    {
        return [
            'pid' => $row['pid'],
            'teamid' => $row['teamid'],
            'ordinal' => $row['ordinal'],
            'dc_teamid' => $row['dc_teamid'],
            'dc_pg_depth' => 0,
            'dc_sg_depth' => 0,
            'dc_sf_depth' => 0,
            'dc_pf_depth' => 0,
            'dc_c_depth' => 0,
            'dc_can_play_in_game' => 1,
            'dc_minutes' => 0,
            'dc_of' => 0,
            'dc_df' => 0,
            'dc_oi' => 0,
            'dc_di' => 0,
            'dc_bh' => 0,
        ];
    }

    /**
     * @param array{dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_minutes: int, ...} $row
     */
    private static function hasChartValue(array $row): bool
    {
        if ($row['dc_minutes'] > 0) {
            return true;
        }

        foreach (self::DEPTH_COLUMNS as $column) {
            if ($row[$column] > 0) {
                return true;
            }
        }

        return false;
    }
}
