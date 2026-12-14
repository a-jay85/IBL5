<?php

declare(strict_types=1);

namespace DepthChart;

use League\JsbConstants;

/**
 * SQL text for PlrDepthChartSelector's stale rule, for queries that alias ibl_plr as p.
 * A row is stale when NOT (p.dc_teamid <=> p.teamid) or p.ordinal > WAIVERS_ORDINAL,
 * the same two terms as PlrDepthChartSelector::isStale(). A stale row reads the
 * PlrDepthChartSelector::unsubmitted() values, held once in STALE_DC_VALUES.
 * A NULL ordinal is not stale, as in PHP.
 * CAST keeps each value a native int: unsigned dc_* columns make a bare CASE a DECIMAL.
 * Constants only, so no caller value reaches this SQL. StaleDepthChartSqlTest pins that.
 */
final class StaleDepthChartSql
{
    public const STALE_CONDITION =
        '(NOT (p.dc_teamid <=> p.teamid) OR p.ordinal > ' . JsbConstants::WAIVERS_ORDINAL . ')';

    /**
     * The value each dc_* field reads as on a stale row. This is the only copy:
     * MASKED_CAN_PLAY, MASKED_DC_COLUMNS and EngineBundleRepository::getPlayers()
     * all read their stale values from here. It mirrors
     * PlrDepthChartSelector::unsubmitted(), and
     * testStaleValuesMatchPlrDepthChartSelectorUnsubmitted pins the two together.
     */
    public const STALE_DC_VALUES = [
        'dc_minutes' => 0,
        'dc_pg_depth' => 0,
        'dc_sg_depth' => 0,
        'dc_sf_depth' => 0,
        'dc_pf_depth' => 0,
        'dc_c_depth' => 0,
        'dc_can_play_in_game' => 1,
        'dc_of' => 0,
        'dc_df' => 0,
        'dc_oi' => 0,
        'dc_di' => 0,
        'dc_bh' => 0,
    ];

    /**
     * A retired row keeps its stored flag here. EngineBundleRepository::getPlayers()
     * has no retired guard: a retired row inside its ordinal window (past the waivers
     * ordinal, up to 1440) reads as stale there and gets
     * STALE_DC_VALUES['dc_can_play_in_game'] instead of its stored value.
     */
    public const MASKED_CAN_PLAY =
        'CAST(CASE WHEN p.retired = 0 AND ' . self::STALE_CONDITION
        . ' THEN ' . self::STALE_DC_VALUES['dc_can_play_in_game'] . ' ELSE p.dc_can_play_in_game END AS SIGNED)';

    public const MASKED_DC_COLUMNS =
        'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_pg_depth'] . ' ELSE p.dc_pg_depth END AS SIGNED) AS dc_pg_depth, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_sg_depth'] . ' ELSE p.dc_sg_depth END AS SIGNED) AS dc_sg_depth, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_sf_depth'] . ' ELSE p.dc_sf_depth END AS SIGNED) AS dc_sf_depth, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_pf_depth'] . ' ELSE p.dc_pf_depth END AS SIGNED) AS dc_pf_depth, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_c_depth'] . ' ELSE p.dc_c_depth END AS SIGNED) AS dc_c_depth, '
        . self::MASKED_CAN_PLAY . ' AS dc_can_play_in_game, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_minutes'] . ' ELSE p.dc_minutes END AS SIGNED) AS dc_minutes, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_of'] . ' ELSE p.dc_of END AS SIGNED) AS dc_of, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_df'] . ' ELSE p.dc_df END AS SIGNED) AS dc_df, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_oi'] . ' ELSE p.dc_oi END AS SIGNED) AS dc_oi, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_di'] . ' ELSE p.dc_di END AS SIGNED) AS dc_di, '
        . 'CAST(CASE WHEN ' . self::STALE_CONDITION . ' THEN ' . self::STALE_DC_VALUES['dc_bh'] . ' ELSE p.dc_bh END AS SIGNED) AS dc_bh';
}
