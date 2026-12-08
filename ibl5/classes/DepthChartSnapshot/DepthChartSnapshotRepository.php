<?php

declare(strict_types=1);

namespace DepthChartSnapshot;

use DepthChartSnapshot\Contracts\DepthChartSnapshotRepositoryInterface;

/**
 * @phpstan-import-type SavedDepthChartRow from Contracts\DepthChartSnapshotRepositoryInterface
 * @phpstan-import-type SavedDepthChartPlayerRow from Contracts\DepthChartSnapshotRepositoryInterface
 * @phpstan-import-type PlayerSnapshotData from Contracts\DepthChartSnapshotRepositoryInterface
 *
 * @see DepthChartSnapshotRepositoryInterface
 */
class DepthChartSnapshotRepository extends \Database\BaseMysqliRepository implements DepthChartSnapshotRepositoryInterface
{
    public function __construct(\mysqli $db, ?\League\LeagueContext $leagueContext = null)
    {
        parent::__construct($db, $leagueContext);
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::createSavedDepthChart()
     */
    public function createSavedDepthChart(
        int $teamid,
        string $username,
        ?string $name,
        string $phase,
        int $seasonYear,
        string $simStartDate,
        int $simNumberStart
    ): int {
        if ($name !== null) {
            $this->execute(
                "INSERT INTO `ibl_saved_depth_charts`
                    (teamid, username, name, phase, season_year, sim_start_date, sim_number_start, is_active)
                 VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
                "isssisi",
                $teamid,
                $username,
                $name,
                $phase,
                $seasonYear,
                $simStartDate,
                $simNumberStart
            );
        } else {
            $this->execute(
                "INSERT INTO `ibl_saved_depth_charts`
                    (teamid, username, phase, season_year, sim_start_date, sim_number_start, is_active)
                 VALUES (?, ?, ?, ?, ?, ?, 1)",
                "issisi",
                $teamid,
                $username,
                $phase,
                $seasonYear,
                $simStartDate,
                $simNumberStart
            );
        }

        return $this->getLastInsertId();
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::saveDepthChartPlayers()
     * @param list<PlayerSnapshotData> $playerSnapshots
     */
    public function saveDepthChartPlayers(int $depthChartId, array $playerSnapshots): void
    {
        foreach ($playerSnapshots as $snapshot) {
            $this->execute(
                "INSERT INTO `ibl_saved_depth_chart_players`
                    (depth_chart_id, pid, player_name, ordinal,
                     dc_pg_depth, dc_sg_depth, dc_sf_depth, dc_pf_depth, dc_c_depth,
                     dc_can_play_in_game, dc_minutes, dc_of, dc_df, dc_oi, dc_di, dc_bh)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                "iisiiiiiiiiiiiii",
                $depthChartId,
                $snapshot['pid'],
                $snapshot['player_name'],
                $snapshot['ordinal'],
                $snapshot['dc_pg_depth'],
                $snapshot['dc_sg_depth'],
                $snapshot['dc_sf_depth'],
                $snapshot['dc_pf_depth'],
                $snapshot['dc_c_depth'],
                $snapshot['dc_can_play_in_game'],
                $snapshot['dc_minutes'],
                $snapshot['dc_of'],
                $snapshot['dc_df'],
                $snapshot['dc_oi'],
                $snapshot['dc_di'],
                $snapshot['dc_bh']
            );
        }
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::deactivateForTeam()
     */
    public function deactivateForTeam(int $teamid, string $simEndDate, int $simNumberEnd): void
    {
        $this->execute(
            "UPDATE `ibl_saved_depth_charts`
             SET is_active = 0, sim_end_date = ?, sim_number_end = ?
             WHERE teamid = ? AND is_active = 1",
            "sii",
            $simEndDate,
            $simNumberEnd,
            $teamid
        );
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::deactivateOthersForTeam()
     */
    public function deactivateOthersForTeam(int $teamid, int $excludeId, string $simEndDate, int $simNumberEnd): void
    {
        $this->execute(
            "UPDATE `ibl_saved_depth_charts`
             SET is_active = 0, sim_end_date = ?, sim_number_end = ?
             WHERE teamid = ? AND is_active = 1 AND id != ?",
            "siii",
            $simEndDate,
            $simNumberEnd,
            $teamid,
            $excludeId
        );
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::getSavedDepthChartsForTeam()
     * @return list<SavedDepthChartRow>
     */
    public function getSavedDepthChartsForTeam(int $teamid): array
    {
        /** @var list<SavedDepthChartRow> */
        return $this->fetchAll(
            "SELECT * FROM `ibl_saved_depth_charts` WHERE teamid = ? ORDER BY created_at DESC, id DESC",
            "i",
            $teamid
        );
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::getSavedDepthChartById()
     * @return SavedDepthChartRow|null
     */
    public function getSavedDepthChartById(int $id, int $teamid): ?array
    {
        /** @var SavedDepthChartRow|null */
        return $this->fetchOne(
            "SELECT * FROM `ibl_saved_depth_charts` WHERE id = ? AND teamid = ? LIMIT 1",
            "ii",
            $id,
            $teamid
        );
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::getPlayersForDepthChart()
     * @return list<SavedDepthChartPlayerRow>
     */
    public function getPlayersForDepthChart(int $depthChartId): array
    {
        /** @var list<SavedDepthChartPlayerRow> */
        return $this->fetchAll(
            "SELECT * FROM `ibl_saved_depth_chart_players` WHERE depth_chart_id = ? ORDER BY ordinal ASC, id ASC",
            "i",
            $depthChartId
        );
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::updateName()
     */
    public function updateName(int $id, int $teamid, string $newName): bool
    {
        $affected = $this->execute(
            "UPDATE `ibl_saved_depth_charts` SET name = ? WHERE id = ? AND teamid = ?",
            "sii",
            $newName,
            $id,
            $teamid
        );
        return $affected > 0;
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::updateDepthChartPlayers()
     * @param list<PlayerSnapshotData> $playerSnapshots
     */
    public function updateDepthChartPlayers(int $depthChartId, array $playerSnapshots): void
    {
        $this->execute(
            "DELETE FROM `ibl_saved_depth_chart_players` WHERE depth_chart_id = ?",
            "i",
            $depthChartId
        );

        $this->saveDepthChartPlayers($depthChartId, $playerSnapshots);
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::extendActiveDepthCharts()
     */
    public function extendActiveDepthCharts(string $newEndDate, int $newSimNumber): int
    {
        return $this->execute(
            "UPDATE `ibl_saved_depth_charts` SET sim_end_date = ?, sim_number_end = ? WHERE is_active = 1",
            "si",
            $newEndDate,
            $newSimNumber
        );
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::reactivate()
     */
    public function reactivate(int $id, int $teamid): bool
    {
        $affected = $this->execute(
            "UPDATE `ibl_saved_depth_charts` SET is_active = 1 WHERE id = ? AND teamid = ?",
            "ii",
            $id,
            $teamid
        );
        return $affected > 0;
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::getMostRecentDepthChart()
     * @return SavedDepthChartRow|null
     */
    public function getMostRecentDepthChart(int $teamid): ?array
    {
        /** @var SavedDepthChartRow|null */
        return $this->fetchOne(
            "SELECT * FROM `ibl_saved_depth_charts` WHERE teamid = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            "i",
            $teamid
        );
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::getLiveRosterSettings()
     * Stale rows (PlrDepthChartSelector's rule) read the unsubmitted values (backlog#2124).
     * @return list<array{pid: int, name: string, ordinal: int, dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_can_play_in_game: int, dc_minutes: int, dc_of: int, dc_df: int, dc_oi: int, dc_di: int, dc_bh: int}>
     */
    public function getLiveRosterSettings(int $teamid): array
    {
        /** @var list<array{pid: int, name: string, ordinal: int, dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_can_play_in_game: int, dc_minutes: int, dc_of: int, dc_df: int, dc_oi: int, dc_di: int, dc_bh: int}> */
        return $this->fetchAll(
            "SELECT pid, name, ordinal, " . \DepthChart\StaleDepthChartSql::MASKED_DC_COLUMNS . "
             FROM `ibl_plr` p
             WHERE teamid = ? AND retired = '0' AND ordinal <= ?
             ORDER BY ordinal ASC, pid ASC",
            "ii",
            $teamid,
            \League\JsbConstants::WAIVERS_ORDINAL
        );
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::getActiveDepthChartForTeam()
     * @return SavedDepthChartRow|null
     */
    public function getActiveDepthChartForTeam(int $teamid): ?array
    {
        /** @var SavedDepthChartRow|null */
        return $this->fetchOne(
            "SELECT * FROM `ibl_saved_depth_charts` WHERE teamid = ? AND is_active = 1 ORDER BY updated_at DESC, id DESC LIMIT 1",
            "i",
            $teamid
        );
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::getWinLossRecord()
     * @return array{wins: int, losses: int}
     */
    public function getWinLossRecord(int $teamid, string $startDate, string $endDate): array
    {
        $row = $this->fetchOne(
            "SELECT
                SUM(CASE WHEN (visitor_teamid = ? AND visitor_score > home_score) OR (home_teamid = ? AND home_score > visitor_score) THEN 1 ELSE 0 END) as wins,
                SUM(CASE WHEN (visitor_teamid = ? AND visitor_score < home_score) OR (home_teamid = ? AND home_score < visitor_score) THEN 1 ELSE 0 END) as losses
            FROM `ibl_schedule`
            WHERE game_date BETWEEN ? AND ?
              AND (visitor_teamid = ? OR home_teamid = ?)
              AND (visitor_score > 0 OR home_score > 0)",
            "iiiissii",
            $teamid, $teamid, $teamid, $teamid,
            $startDate, $endDate,
            $teamid, $teamid
        );

        // mysqli returns SUM() aggregates as numeric strings (not ints), and
        // SUM over an empty set is NULL. Narrow with is_numeric() before
        // casting — PHPStan bans casting the mixed row value straight to int.
        $wins = $row['wins'] ?? 0;
        $losses = $row['losses'] ?? 0;

        return [
            'wins' => is_numeric($wins) ? (int) $wins : 0,
            'losses' => is_numeric($losses) ? (int) $losses : 0,
        ];
    }

    /**
     * @see DepthChartSnapshotRepositoryInterface::findActiveChartForTeamOnDate()
     * @return array{
     *   header: SavedDepthChartRow,
     *   starters: array{PG:int|null,SG:int|null,SF:int|null,PF:int|null,C:int|null}
     * }|null
     */
    public function findActiveChartForTeamOnDate(int $tid, string $date): ?array
    {
        /** @var SavedDepthChartRow|null $header */
        $header = $this->fetchOne(
            "SELECT * FROM `ibl_saved_depth_charts`
             WHERE teamid = ?
               AND sim_start_date <= ?
               AND (sim_end_date >= ? OR sim_end_date IS NULL)
             ORDER BY sim_start_date DESC, id DESC
             LIMIT 1",
            "iss",
            $tid,
            $date,
            $date
        );

        if ($header === null) {
            return null;
        }

        /** @var list<array{pid:int,pos:string}> $rows */
        $rows = $this->fetchAll(
            "SELECT pid,
                    CASE
                        WHEN dc_pg_depth = 1 THEN 'PG'
                        WHEN dc_sg_depth = 1 THEN 'SG'
                        WHEN dc_sf_depth = 1 THEN 'SF'
                        WHEN dc_pf_depth = 1 THEN 'PF'
                        WHEN dc_c_depth  = 1 THEN 'C'
                    END AS pos
             FROM `ibl_saved_depth_chart_players`
             WHERE depth_chart_id = ?
               AND (dc_pg_depth = 1 OR dc_sg_depth = 1 OR dc_sf_depth = 1 OR dc_pf_depth = 1 OR dc_c_depth = 1)",
            "i",
            $header['id']
        );

        $starters = ['PG' => null, 'SG' => null, 'SF' => null, 'PF' => null, 'C' => null];
        foreach ($rows as $row) {
            $pos = $row['pos'];
            if (in_array($pos, ['PG', 'SG', 'SF', 'PF', 'C'], true) && $starters[$pos] === null) {
                $starters[$pos] = $row['pid'];
            }
        }

        return [
            'header' => $header,
            'starters' => $starters,
        ];
    }
}
