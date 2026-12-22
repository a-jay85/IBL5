<?php

declare(strict_types=1);

namespace Updater\Steps;

use Updater\Contracts\PipelineStepInterface;
use Updater\StepResult;

/**
 * Refresh the materialized ibl_hist table from `ibl_plr_snapshots`.
 *
 * Runs DELETE + INSERT inside a transaction so the table is never empty on
 * error. Uses DELETE (not TRUNCATE) because TRUNCATE is DDL and causes an
 * implicit commit in MariaDB, breaking rollback safety.
 *
 * Snapshots whose snapshot_phase is exactly 'preseason' never feed ibl_hist: their stats_gm holds games that are
 * not regular-season games, so a preseason-only player gets no row for that season.
 *
 * Offseason snapshots (snapshot_phase 'offseason-*') never feed ibl_hist either. They
 * carry the prior season's stat line, so an offseason-only player gets no row for that
 * season, and an offseason row never outranks the season's own in-season rows.
 *
 * HEAT snapshots (snapshot_phase 'heat', 'pre-heat', 'post-heat' or 'heat-*') rank below
 * every other phase. HEAT is a tournament played before the regular season and the stat
 * counters reset when the season starts, so a HEAT row can carry more games than the
 * season's real line. A HEAT row feeds ibl_hist only when the player-season has no other row.
 *
 * Games-bearing preseason and training-camp snapshots (snapshot_phase 'post-preseason',
 * 'pre-preseason', 'training-camp', 'pre-training-camp', 'post-training-camp' or 'preseason-*')
 * rank below every other phase, HEAT included. Their games are not regular-season games, so
 * such a row feeds ibl_hist only when the player-season has no other row. 'mid-season' and
 * 'all-star' are regular-season rows and keep their normal rank.
 *
 * IBL-only — Olympics league does not use this step.
 */
final class RefreshIblHistStep implements PipelineStepInterface
{
    use MysqliExecTrait;

    public function __construct(
        private readonly \mysqli $db,
    ) {
    }

    public function getLabel(): string
    {
        return 'ibl_hist refreshed';
    }

    public function execute(): StepResult
    {
        $this->db->begin_transaction();

        try {
            $this->dbExec('DELETE FROM `ibl_hist`');
            $rowCount = $this->dbExec('INSERT INTO `ibl_hist` ' . self::SELECT_SQL);
            $this->db->commit();
        } catch (\Throwable $e) {
            $this->db->rollback();
            return StepResult::failure($this->getLabel(), $e->getMessage());
        }

        $copyCheck = $this->checkPriorYearCopies();

        return StepResult::success(
            $this->getLabel(),
            $rowCount . ' rows',
            messages: $copyCheck['messages'],
            messageErrorCount: $copyCheck['errorCount'],
        );
    }

    /**
     * Runs after the refresh commits, so a copy-check failure never rolls back ibl_hist.
     *
     * @return array{messages: list<string>, errorCount: int}
     */
    private function checkPriorYearCopies(): array
    {
        try {
            $copiesByYear = (new IblHistPriorYearCopyCheck($this->db))->countCopiesByYear();
        } catch (\Throwable $e) {
            return [
                'messages' => ['ERROR: ibl_hist prior-season copy check did not run: ' . $e->getMessage()],
                'errorCount' => 1,
            ];
        }

        return IblHistPriorYearCopyCheck::summarize($copiesByYear);
    }

    /**
     * The canonical SELECT that deduplicates ibl_plr_snapshots into one row
     * per (pid, season_year). Derived from migration 109; the phase-rank CASE
     * has since diverged from it ('playoffs' rank 0, and conf-finals ranked
     * above playoffs-rd2/rd1 so the latest playoff round wins a stats_gm tie).
     * PhaseRankOrderConsistencyTest pins the playoff-round order against
     * TrainingCampRatingsDiffRepository::getBaselinePhase() and the CASE copies in
     * ci-seed.sql and PromotePriorSeasonSnapshotTest.
     *
     * The two leading demotion keys (preseason/camp first, then HEAT) are copied verbatim
     * into the same two files. PhaseRankOrderConsistencyTest pins them with
     * testPreseasonDemotionKeyMatchesAcrossCopies and testHeatDemotionKeyMatchesAcrossCopies.
     * Repositories\CareerTotalsQuery holds a third copy of their phase lists, plus this query's
     * snapshot filter. testCareerTotalsExhibitionFilterMatchesDemotionKeys pins that one.
     */
    private const string SELECT_SQL = <<<'SQL'
SELECT
  snap.pid,
  snap.name,
  snap.season_year                                           AS `year`,
  snap.teamid                                                AS teamid,
  COALESCE(fs.team_name, '')                                 AS team,
  CAST(snap.stats_gm - snap.phantom_games AS SIGNED)         AS games,
  CAST(snap.stats_min AS SIGNED)                             AS minutes,
  CAST(snap.stats_fgm AS SIGNED)                             AS fgm,
  CAST(snap.stats_fga AS SIGNED)                             AS fga,
  CAST(snap.stats_ftm AS SIGNED)                             AS ftm,
  CAST(snap.stats_fta AS SIGNED)                             AS fta,
  CAST(snap.stats_3gm AS SIGNED)                             AS tgm,
  CAST(snap.stats_3ga AS SIGNED)                             AS tga,
  CAST(snap.stats_orb AS SIGNED)                             AS orb,
  CAST(snap.stats_reb AS SIGNED)                             AS reb,
  CAST(snap.stats_ast AS SIGNED)                             AS ast,
  CAST(snap.stats_stl AS SIGNED)                             AS stl,
  CAST(snap.stats_blk AS SIGNED)                             AS blk,
  CAST(snap.stats_tvr AS SIGNED)                             AS tvr,
  CAST(snap.stats_pf  AS SIGNED)                             AS pf,
  CAST(snap.stats_pts AS SIGNED)                             AS pts,
  CAST(COALESCE(snap.r_fga, 0) AS SIGNED)                    AS r_2ga,
  CAST(COALESCE(snap.r_fgp, 0) AS SIGNED)                    AS r_2gp,
  CAST(COALESCE(snap.r_fta, 0) AS SIGNED)                    AS r_fta,
  CAST(COALESCE(snap.r_ftp, 0) AS SIGNED)                    AS r_ftp,
  CAST(COALESCE(snap.r_3ga, 0) AS SIGNED)                    AS r_3ga,
  CAST(COALESCE(snap.r_3gp, 0) AS SIGNED)                    AS r_3gp,
  CAST(COALESCE(snap.r_orb, 0) AS SIGNED)                    AS r_orb,
  CAST(COALESCE(snap.r_drb, 0) AS SIGNED)                    AS r_drb,
  CAST(COALESCE(snap.r_ast, 0) AS SIGNED)                    AS r_ast,
  CAST(COALESCE(snap.r_stl, 0) AS SIGNED)                    AS r_stl,
  CAST(COALESCE(snap.r_blk, 0) AS SIGNED)                    AS r_blk,
  CAST(COALESCE(snap.r_tvr,       0) AS SIGNED)              AS r_tvr,
  CAST(COALESCE(snap.oo,          0) AS SIGNED)              AS r_oo,
  CAST(COALESCE(snap.r_drive_off, 0) AS SIGNED)              AS r_drive_off,
  CAST(COALESCE(snap.po,          0) AS SIGNED)              AS r_po,
  CAST(COALESCE(snap.r_trans_off, 0) AS SIGNED)              AS r_trans_off,
  CAST(COALESCE(snap.od,    0) AS SIGNED)                    AS r_od,
  CAST(COALESCE(snap.dd,    0) AS SIGNED)                    AS r_dd,
  CAST(COALESCE(snap.pd,    0) AS SIGNED)                    AS r_pd,
  CAST(COALESCE(snap.td,    0) AS SIGNED)                    AS r_td,
  CAST(COALESCE(CASE snap.cy
    WHEN 1 THEN snap.salary_yr1  WHEN 2 THEN snap.salary_yr2
    WHEN 3 THEN snap.salary_yr3  WHEN 4 THEN snap.salary_yr4
    WHEN 5 THEN snap.salary_yr5  WHEN 6 THEN snap.salary_yr6
    ELSE 0 END, 0) AS SIGNED)                                AS salary,
  CAST(COALESCE(snap.talent, 0)                  AS SIGNED)  AS talent,
  CAST(COALESCE(snap.skill, 0)                   AS SIGNED)  AS skill,
  CAST(COALESCE(snap.intangibles, 0)             AS SIGNED)  AS intangibles,
  CAST(COALESCE(snap.talent + snap.skill + snap.intangibles, 0) AS SIGNED) AS tsi_sum,
  CAST(COALESCE(snap.clutch, 0)                  AS SIGNED)  AS clutch,
  CAST(COALESCE(snap.consistency, 0)             AS SIGNED)  AS consistency,
  CAST(COALESCE(snap.age, 0)                     AS SIGNED)  AS age,
  CAST(COALESCE(snap.peak, 0)                    AS SIGNED)  AS peak,
  CAST(COALESCE(snap.salary_yr1, 0)               AS SIGNED)  AS salary_yr1,
  CAST(COALESCE(snap.salary_yr2, 0)               AS SIGNED)  AS salary_yr2,
  CAST(COALESCE(snap.salary_yr3, 0)               AS SIGNED)  AS salary_yr3,
  CAST(COALESCE(snap.salary_yr4, 0)               AS SIGNED)  AS salary_yr4,
  CAST(COALESCE(snap.salary_yr5, 0)               AS SIGNED)  AS salary_yr5,
  CAST(COALESCE(snap.salary_yr6, 0)               AS SIGNED)  AS salary_yr6,
  CAST(snap.phantom_games AS SIGNED)                         AS phantom_games
FROM (
  SELECT
    s.*,
    ROW_NUMBER() OVER (
      PARTITION BY s.pid, s.season_year
      ORDER BY
        (s.snapshot_phase IN ('post-preseason', 'pre-preseason', 'training-camp', 'pre-training-camp', 'post-training-camp') OR s.snapshot_phase LIKE 'preseason-%') ASC,
        (s.snapshot_phase IN ('heat', 'pre-heat', 'post-heat') OR s.snapshot_phase LIKE 'heat-%') ASC,
        s.stats_gm DESC,
        CASE s.snapshot_phase
          WHEN 'playoffs'            THEN  0
          WHEN 'end-of-season'       THEN  1
          WHEN 'finals'              THEN  2
          WHEN 'post-heat'           THEN  3
          WHEN 'heat-finals'         THEN  4
          WHEN 'heat-end'            THEN  5
          WHEN 'conf-finals-gm4-7'   THEN  6
          WHEN 'conf-finals-gm1-3'   THEN  7
          WHEN 'playoffs-rd2-gm4-7'  THEN  8
          WHEN 'playoffs-rd2-gm1-3'  THEN  9
          WHEN 'playoffs-rd1-gm4-7'  THEN 10
          WHEN 'playoffs-rd1-gm1-3'  THEN 11
          WHEN 'heat-wb'             THEN 12
          WHEN 'heat-lb'             THEN 13
          ELSE 99
        END ASC,
        s.id DESC
    ) AS rn
  FROM `ibl_plr_snapshots` s
  WHERE s.stats_gm > 0 AND s.snapshot_phase <> 'preseason' AND s.snapshot_phase NOT LIKE 'offseason%'
) snap
LEFT JOIN `ibl_franchise_seasons` fs
  ON snap.teamid = fs.franchise_id
  AND snap.season_year = fs.season_ending_year
WHERE snap.rn = 1
SQL;
}
