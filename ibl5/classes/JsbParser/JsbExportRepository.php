<?php

declare(strict_types=1);

namespace JsbParser;

use JsbParser\Contracts\JsbExportRepositoryInterface;

/**
 * Repository for database queries needed for JSB file export.
 *
 * Gathers player data and transaction data from the database for writing
 * back to .plr and .trn files.
 */
class JsbExportRepository extends \Database\BaseMysqliRepository implements JsbExportRepositoryInterface
{
    /**
     * @see \PlrParser\Contracts\PlrExportRepositoryInterface::getAllPlayerDepthCharts()
     */
    public function getAllPlayerDepthCharts(): array
    {
        $rows = $this->fetchAll(
            'SELECT pid, teamid, ordinal, dc_teamid,
                    COALESCE(dc_pg_depth, 0) AS dc_pg_depth, COALESCE(dc_sg_depth, 0) AS dc_sg_depth,
                    COALESCE(dc_sf_depth, 0) AS dc_sf_depth, COALESCE(dc_pf_depth, 0) AS dc_pf_depth,
                    COALESCE(dc_c_depth, 0) AS dc_c_depth, dc_can_play_in_game,
                    COALESCE(dc_minutes, 0) AS dc_minutes, COALESCE(dc_of, 0) AS dc_of,
                    COALESCE(dc_df, 0) AS dc_df, COALESCE(dc_oi, 0) AS dc_oi,
                    COALESCE(dc_di, 0) AS dc_di, COALESCE(dc_bh, 0) AS dc_bh
             FROM `ibl_plr`
             WHERE ordinal <= 1440 AND pid <> 0
             ORDER BY pid',
        );

        $result = [];
        foreach ($rows as $row) {
            $pid = self::toInt($row['pid']);
            $result[$pid] = [
                'pid' => $pid,
                'teamid' => self::toInt($row['teamid']),
                'ordinal' => self::toInt($row['ordinal']),
                'dc_teamid' => $row['dc_teamid'] === null ? null : self::toInt($row['dc_teamid']),
                'dc_pg_depth' => self::toInt($row['dc_pg_depth']),
                'dc_sg_depth' => self::toInt($row['dc_sg_depth']),
                'dc_sf_depth' => self::toInt($row['dc_sf_depth']),
                'dc_pf_depth' => self::toInt($row['dc_pf_depth']),
                'dc_c_depth' => self::toInt($row['dc_c_depth']),
                'dc_can_play_in_game' => self::toInt($row['dc_can_play_in_game']),
                'dc_minutes' => self::toInt($row['dc_minutes']),
                'dc_of' => self::toInt($row['dc_of']),
                'dc_df' => self::toInt($row['dc_df']),
                'dc_oi' => self::toInt($row['dc_oi']),
                'dc_di' => self::toInt($row['dc_di']),
                'dc_bh' => self::toInt($row['dc_bh']),
            ];
        }

        return $result;
    }

    /**
     * COALESCE over a tinyint unsigned column comes back from mysqli as a numeric string.
     */
    private static function toInt(mixed $value): int
    {
        if (is_int($value)) {
            return $value;
        }

        return is_string($value) && is_numeric($value) ? (int) $value : 0;
    }

    /**
     * @see JsbExportRepositoryInterface::getAllPlayerChangeableFields()
     */
    public function getAllPlayerChangeableFields(): array
    {
        $rows = $this->fetchAll(
            'SELECT pid, name, teamid,
                    CAST(COALESCE(bird, 0) AS SIGNED) AS bird,
                    CAST(COALESCE(cy, 0) AS SIGNED) AS cy,
                    CAST(COALESCE(cyt, 0) AS SIGNED) AS cyt,
                    CAST(COALESCE(salary_yr1, 0) AS SIGNED) AS salary_yr1,
                    CAST(COALESCE(salary_yr2, 0) AS SIGNED) AS salary_yr2,
                    CAST(COALESCE(salary_yr3, 0) AS SIGNED) AS salary_yr3,
                    CAST(COALESCE(salary_yr4, 0) AS SIGNED) AS salary_yr4,
                    CAST(COALESCE(salary_yr5, 0) AS SIGNED) AS salary_yr5,
                    CAST(COALESCE(salary_yr6, 0) AS SIGNED) AS salary_yr6,
                    CAST(COALESCE(fa_signing_flag, 0) AS SIGNED) AS fa_signing_flag,
                    CAST(COALESCE(exp, 0) AS SIGNED) AS exp,
                    CAST(COALESCE(draftround, 0) AS SIGNED) AS draftround,
                    CAST(COALESCE(draftpickno, 0) AS SIGNED) AS draftpickno,
                    CAST(COALESCE(ordinal, 0) AS SIGNED) AS ordinal,
                    CAST(COALESCE(droptime, 0) AS SIGNED) AS droptime
             FROM `ibl_plr`
             WHERE ordinal <= 1440 AND pid <> 0
             ORDER BY pid',
        );

        $result = [];
        foreach ($rows as $row) {
            $pid = is_int($row['pid']) ? $row['pid'] : 0;
            $result[$pid] = [
                'pid' => $pid,
                'name' => is_string($row['name']) ? $row['name'] : '',
                'teamid' => is_int($row['teamid']) ? $row['teamid'] : 0,
                'bird' => is_int($row['bird']) ? $row['bird'] : 0,
                'cy' => is_int($row['cy']) ? $row['cy'] : 0,
                'cyt' => is_int($row['cyt']) ? $row['cyt'] : 0,
                'salary_yr1' => is_int($row['salary_yr1']) ? $row['salary_yr1'] : 0,
                'salary_yr2' => is_int($row['salary_yr2']) ? $row['salary_yr2'] : 0,
                'salary_yr3' => is_int($row['salary_yr3']) ? $row['salary_yr3'] : 0,
                'salary_yr4' => is_int($row['salary_yr4']) ? $row['salary_yr4'] : 0,
                'salary_yr5' => is_int($row['salary_yr5']) ? $row['salary_yr5'] : 0,
                'salary_yr6' => is_int($row['salary_yr6']) ? $row['salary_yr6'] : 0,
                'fa_signing_flag' => is_int($row['fa_signing_flag']) ? $row['fa_signing_flag'] : 0,
                'exp' => self::toInt($row['exp']),
                'draftround' => self::toInt($row['draftround']),
                'draftpickno' => self::toInt($row['draftpickno']),
                'ordinal' => self::toInt($row['ordinal']),
                'droptime' => self::toInt($row['droptime']),
            ];
        }

        return $result;
    }

    /**
     * @see \PlrParser\Contracts\PlrExportRepositoryInterface::getPreFaSnapshot()
     */
    public function getPreFaSnapshot(): array
    {
        $rows = $this->fetchAll(
            'SELECT pid, teamid, ordinal FROM `ibl_plr_snapshots` WHERE season_year = ? AND snapshot_phase = ?',
            'is',
            $this->getSeasonEndingYear(),
            \PlrParser\PlrOffseasonContractPolicy::PRE_FA_SNAPSHOT_PHASE,
        );

        $result = [];
        foreach ($rows as $row) {
            $result[self::toInt($row['pid'])] = [
                'teamid' => self::toInt($row['teamid']),
                'ordinal' => self::toInt($row['ordinal']),
            ];
        }

        return $result;
    }

    /**
     * @see \PlrParser\Contracts\PlrExportRepositoryInterface::getSeasonStartTimestamp()
     * Snapshot upserts never touch created_at, so MIN(created_at) is the first write.
     */
    public function getSeasonStartTimestamp(): int
    {
        $row = $this->fetchOne(
            'SELECT UNIX_TIMESTAMP(MIN(created_at)) AS started FROM `ibl_plr_snapshots` WHERE season_year = ? AND snapshot_phase <> ?',
            'is',
            $this->getSeasonEndingYear(),
            \PlrParser\PlrOffseasonContractPolicy::PRE_FA_SNAPSHOT_PHASE,
        );

        return self::toInt($row['started'] ?? null); // MIN() always returns one row; NULL when the season has no snapshot
    }

    /**
     * Same setting LeagueControlPanelRepository::getSetting reads when it writes the snapshot.
     */
    private function getSeasonEndingYear(): int
    {
        $row = $this->fetchOne(
            'SELECT setting_value FROM `ibl_settings` WHERE setting_key = ? AND league = ?',
            'ss',
            'Current Season Ending Year',
            \League\LeagueContext::LEAGUE_IBL,
        );

        return $row === null ? 0 : self::toInt($row['setting_value']);
    }

    /**
     * @see JsbExportRepositoryInterface::getCompletedTradeItems()
     */
    public function getCompletedTradeItems(int $seasonEndingYear): array
    {
        $rows = $this->fetchAll(
            'SELECT t.tradeofferid, t.itemid, t.itemtype,
                    t.trade_from, t.trade_to, t.created_at,
                    COALESCE(dp.year, dph.year) AS pick_year,
                    COALESCE(dp.round, dph.round) AS pick_round,
                    COALESCE(dp.teampick_teamid, dph.teampick_teamid) AS pick_teamid
             FROM `ibl_trade_info` t
             LEFT JOIN `ibl_draft_picks` dp ON t.itemtype = ? AND dp.pickid = t.itemid
             LEFT JOIN `ibl_draft_picks_history` dph ON t.itemtype = ? AND dp.pickid IS NULL AND dph.pickid = t.itemid
             WHERE t.approval = ? AND t.season_ending_year = ?
             ORDER BY t.tradeofferid, t.id',
            'sssi',
            \Trading\TradeItemType::DraftPick->value,
            \Trading\TradeItemType::DraftPick->value,
            'completed',
            $seasonEndingYear,
        );

        $result = [];
        foreach ($rows as $row) {
            $result[] = [
                'tradeofferid' => is_int($row['tradeofferid']) ? $row['tradeofferid'] : 0,
                'itemid' => is_int($row['itemid']) ? $row['itemid'] : 0,
                'itemtype' => is_string($row['itemtype']) ? $row['itemtype'] : '',
                'trade_from' => is_string($row['trade_from']) ? $row['trade_from'] : '',
                'trade_to' => is_string($row['trade_to']) ? $row['trade_to'] : '',
                'created_at' => is_string($row['created_at']) ? $row['created_at'] : '',
                'pick_year' => is_int($row['pick_year']) ? $row['pick_year'] : null,
                'pick_round' => is_int($row['pick_round']) ? $row['pick_round'] : null,
                'pick_teamid' => is_int($row['pick_teamid']) ? $row['pick_teamid'] : null,
            ];
        }

        return $result;
    }
}
