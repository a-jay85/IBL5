<?php

declare(strict_types=1);

namespace OffseasonChecklist;

use JsbParser\PlayerNameNormalizer;

/**
 * Owns every SQL statement the offseason checklist runs.
 *
 * Not final: DraftPickRolloverServiceTest mocks it, and PHPUnit cannot double a final class.
 */
class OffseasonRepository extends \Database\BaseMysqliRepository
{
    /**
     * How many ibl_draft rows exist for a draft year (0 means the draft has not run).
     */
    public function countDraftSlots(int $year): int
    {
        $row = $this->fetchOne(
            "SELECT COUNT(*) AS n FROM `ibl_draft` WHERE `year` = ?",
            "i",
            $year
        );

        if ($row === null) {
            return 0;
        }

        return self::scalarToInt($row['n']);
    }

    /**
     * True once the Finals (round 4) have a winner. findFinalsWinner() owns the round-4 rule.
     */
    public function hasFinalsResult(int $year): bool
    {
        return $this->findFinalsWinner($year) !== null;
    }

    /**
     * True once ibl_hist holds the finished season. ibl_hist fills on every sim, so its rows
     * alone prove nothing. The run that imports the last Finals game also writes the 'playoffs'
     * snapshot (SnapshotPlrStep) and then refreshes ibl_hist, so a clinched Finals plus that
     * snapshot marks the season's last save as loaded. JSB names the champion only after End
     * Season, so 'end-of-season' rows show up later: they cover seasons with no 'playoffs' rows.
     */
    public function hasCompletedIblHistRefresh(int $year): bool
    {
        return $this->hasFinalsResult($year) && $this->fetchOne(
            "SELECT 1 FROM `ibl_hist` h
             WHERE h.`year` = ?
               AND EXISTS (
                   SELECT 1 FROM `ibl_plr_snapshots` s
                   WHERE s.season_year = h.`year` AND s.snapshot_phase IN ('playoffs', 'end-of-season')
               )
             LIMIT 1",
            "i",
            $year
        ) !== null;
    }

    /**
     * True once the champion award exists for the season. Matches the exact award name,
     * so the plural team award 'IBL Champions' does not count.
     */
    public function hasChampionAwards(int $year): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_awards` WHERE `year` = ? AND `award` = ? LIMIT 1",
            "is",
            $year,
            ChampionAwardService::AWARD
        ) !== null;
    }

    /**
     * True when no live picks remain for the year and the year six years out holds
     * a full set (two rounds for every real team).
     */
    public function isPickRolloverDone(int $year): bool
    {
        $current = $this->countPicksForYear($year);
        $future = $this->countPicksForYear($year + 6);

        return $current === 0 && $future >= 2 * \League\League::MAX_REAL_TEAMID;
    }

    /**
     * True once all four division champion awards exist for the year. ibl_team_awards also
     * holds other awards for the year (such as the draft lottery winner), which do not count.
     */
    public function hasDivisionChampions(int $year): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_team_awards`
             WHERE `year` = ?
               AND `award` IN ('Atlantic Division Champions', 'Central Division Champions', 'Midwest Division Champions', 'Pacific Division Champions')
             HAVING COUNT(DISTINCT `award`) = 4
             LIMIT 1",
            "i",
            $year
        ) !== null;
    }

    /**
     * True once season awards generation finished. It writes the MVP first and the
     * third All-Defensive Team last, so both rows prove the run completed.
     */
    public function hasSeasonAwards(int $year): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_awards`
             WHERE `year` = ? AND `award` IN ('Most Valuable Player (1st)', 'All-Defensive Team (3rd)')
             HAVING COUNT(DISTINCT `award`) = 2
             LIMIT 1",
            "i",
            $year
        ) !== null;
    }

    /**
     * True once the Finals MVP award exists for the year.
     */
    public function hasFinalsMvp(int $year): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_awards` WHERE `year` = ? AND `award` = 'IBL Finals MVP' LIMIT 1",
            "i",
            $year
        ) !== null;
    }

    /**
     * True once this year's draft class is uploaded. ibl_draft_class has no year, so last
     * year's class (drafted players, this year's draft not begun) must read as not done.
     * An upload resets `drafted` to 0; drafted players count only once this year's draft
     * has named a player.
     */
    public function hasDraftClass(int $year): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_draft_class`
             WHERE NOT EXISTS (SELECT 1 FROM `ibl_draft_class` WHERE `drafted` <> 0)
                OR EXISTS (SELECT 1 FROM `ibl_draft` WHERE `year` = ? AND `player` <> '')
             LIMIT 1",
            "i",
            $year
        ) !== null;
    }

    /**
     * True while the IBL league's season phase is Free Agency. The phase is league-wide, so
     * $year only keeps the signature the step closures share.
     */
    public function isFreeAgencyPhase(int $year): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_settings` WHERE `setting_key` = 'Current Season Phase' AND `setting_value` = 'Free Agency' AND `league` = ? LIMIT 1",
            "s",
            \League\LeagueContext::LEAGUE_IBL
        ) !== null;
    }

    /**
     * True once ibl_demands holds rows made after the year's draft slots. ibl_demands has no
     * year and keeps last offseason's rows until the next run replaces them all, so a row
     * alone does not mean this offseason's demands exist.
     */
    public function hasDemands(int $year): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_demands` d
             WHERE d.created_at >= (SELECT MIN(dr.created_at) FROM `ibl_draft` dr WHERE dr.`year` = ?)
             LIMIT 1",
            "i",
            $year
        ) !== null;
    }

    /**
     * Log one successful step run. The summary is cut to the 255-character column width.
     */
    public function recordStepRun(string $stepKey, int $seasonYear, ?string $actor, string $summary): void
    {
        $this->execute(
            "INSERT INTO `ibl_offseason_step_log` (step_key, season_year, actor, summary) VALUES (?, ?, ?, ?)",
            "siss",
            $stepKey,
            $seasonYear,
            $actor,
            mb_substr($summary, 0, 255)
        );
    }

    /**
     * Newest log row per step key.
     *
     * @return array<string, array{ran_at: string, season_year: int, actor: ?string, summary: string}>
     */
    public function lastStepRuns(): array
    {
        $rows = $this->fetchAll(
            "SELECT l.step_key, l.ran_at, l.season_year, l.actor, l.summary
             FROM `ibl_offseason_step_log` l
             JOIN (SELECT step_key, MAX(id) AS id FROM `ibl_offseason_step_log` GROUP BY step_key) m ON m.id = l.id"
        );

        $runs = [];
        foreach ($rows as $row) {
            $stepKey = $row['step_key'];
            $ranAt = $row['ran_at'];
            $seasonYear = $row['season_year'];
            $actor = $row['actor'];
            $summary = $row['summary'];
            if (!is_string($stepKey)) {
                continue;
            }
            $runs[$stepKey] = [
                'ran_at' => self::scalarToString($ranAt),
                'season_year' => self::scalarToInt($seasonYear),
                'actor' => is_string($actor) ? $actor : null,
                'summary' => is_string($summary) ? $summary : '',
            ];
        }

        return $runs;
    }

    private function countPicksForYear(int $year): int
    {
        $row = $this->fetchOne("SELECT COUNT(*) AS n FROM `ibl_draft_picks` WHERE `year` = ?", "i", $year);
        if ($row === null) {
            return 0;
        }

        return self::scalarToInt($row['n']);
    }

    /**
     * Real teams (teamid 1..MAX_REAL_TEAMID) with the name stored in ibl_draft_picks.teampick.
     *
     * @return list<array{teamid: int, name: string}>
     */
    public function realTeams(): array
    {
        $teams = [];
        foreach ($this->fetchAllRealTeams() as $row) {
            $teamId = $row['teamid'];
            $name = $row['team_name'];
            $teams[] = [
                'teamid' => self::scalarToInt($teamId),
                'name' => self::scalarToString($name),
            ];
        }

        return $teams;
    }

    /**
     * Move one draft year of picks into history, then add the year six years out
     * for every team and round. Runs in one transaction. Re-running changes nothing.
     *
     * @param list<array{teamid: int, name: string}> $teams
     * @return array{moved: int, inserted: int}
     */
    public function rolloverDraftPicks(int $year, array $teams): array
    {
        return $this->transactional(function () use ($year, $teams): array {
            $moved = $this->execute(
                "INSERT INTO `ibl_draft_picks_history`
                    (pickid, ownerofpick, owner_teamid, teampick, teampick_teamid, year, round, notes, created_at, updated_at)
                 SELECT pickid, ownerofpick, owner_teamid, teampick, teampick_teamid, year, round, notes, created_at, updated_at
                 FROM `ibl_draft_picks` WHERE year = ?",
                "i",
                $year
            );

            $deleted = $this->execute(
                "DELETE FROM `ibl_draft_picks` WHERE year = ?",
                "i",
                $year
            );

            if ($deleted !== $moved) {
                throw new \RuntimeException("pick rollover moved {$moved} rows but deleted {$deleted}");
            }

            $futureYear = $year + 6;
            $inserted = 0;
            foreach ($teams as $team) {
                foreach ([1, 2] as $round) {
                    $inserted += $this->execute(
                        "INSERT INTO `ibl_draft_picks` (ownerofpick, owner_teamid, teampick, teampick_teamid, year, round)
                         SELECT ?, ?, ?, ?, ?, ? FROM DUAL
                         WHERE NOT EXISTS (
                             SELECT 1 FROM `ibl_draft_picks` WHERE year = ? AND round = ? AND teampick_teamid = ?
                         )",
                        "sisiiiiii",
                        $team['name'],
                        $team['teamid'],
                        $team['name'],
                        $team['teamid'],
                        $futureYear,
                        $round,
                        $futureYear,
                        $round,
                        $team['teamid']
                    );
                }
            }

            return ['moved' => $moved, 'inserted' => $inserted];
        });
    }

    /**
     * Winner of the Finals (round 4) for a season, or null while the Finals are unfinished.
     *
     * RefreshPlayoffSeriesResultsStep writes the round-4 row after Finals Game 1, with the
     * series leader as winner_tid. The row counts only once winner_games reaches the win
     * count in the season's playoff_round4_format ('4 of 7' means 4). A missing or
     * unreadable format gives null.
     */
    public function findFinalsWinner(int $year): ?int
    {
        $row = $this->fetchOne(
            "SELECT psr.winner_tid
             FROM `ibl_playoff_series_results` psr
             WHERE psr.`year` = ?
               AND psr.`round` = 4
               AND psr.winner_games >= (
                   SELECT NULLIF(CAST(SUBSTRING_INDEX(MAX(lc.playoff_round4_format), ' ', 1) AS UNSIGNED), 0)
                   FROM `ibl_league_config` lc
                   WHERE lc.season_ending_year = psr.`year`
               )
             LIMIT 1",
            "i",
            $year
        );

        if ($row === null) {
            return null;
        }

        $tid = $row['winner_tid'];

        return $tid === null ? null : self::scalarToInt($tid);
    }

    /**
     * The one snapshot phase that holds a season's title roster. 'playoffs' wins because later
     * saves never overwrite it; older seasons have only 'end-of-season'. Never mix the two: a
     * player who changed teams between them would count for both.
     */
    private function titleRosterPhase(int $year): string
    {
        $hasPlayoffs = $this->fetchOne(
            "SELECT 1 FROM `ibl_plr_snapshots` WHERE `season_year` = ? AND `snapshot_phase` = 'playoffs' LIMIT 1",
            "i",
            $year
        ) !== null;

        return $hasPlayoffs ? 'playoffs' : 'end-of-season';
    }

    /**
     * How many players a team has on its title roster for a season, read from the snapshot
     * titleRosterPhase() picks. Ordinals above PlrOffseasonContractPolicy::LAST_TEAM_ORDINAL
     * are the free-agent area of the JSB file: a cut player keeps his old teamid there, so he
     * must not count as on the roster.
     */
    public function countTitleRoster(int $year, int $teamid): int
    {
        $lastTeamOrdinal = \PlrParser\PlrOffseasonContractPolicy::LAST_TEAM_ORDINAL;
        $row = $this->fetchOne(
            "SELECT COUNT(*) AS n FROM `ibl_plr_snapshots`
             WHERE `season_year` = ? AND `teamid` = ? AND `snapshot_phase` = ? AND `ordinal` <= ?",
            "iisi",
            $year,
            $teamid,
            $this->titleRosterPhase($year),
            $lastTeamOrdinal
        );

        if ($row === null) {
            return 0;
        }

        return self::scalarToInt($row['n']);
    }

    /**
     * Write one ibl_awards row per player on the team's title roster (same rule as
     * countTitleRoster, so a cut player in the free-agent area gets none). Returns the number of
     * rows inserted. The unique key counts the pid, so two players who share a name each get a
     * row and a repeat is a no-op. A row stored earlier with no pid under any spelling of the name
     * is given to the lowest pid of that name that has no row yet, so it is not copied. A player
     * who already holds the award under another spelling gets no second row.
     */
    public function insertChampionAwards(int $year, int $teamid, string $award): int
    {
        $phase = $this->titleRosterPhase($year);
        $lastTeamOrdinal = \PlrParser\PlrOffseasonContractPolicy::LAST_TEAM_ORDINAL;

        $snapshotKey = PlayerNameNormalizer::SNAPSHOT_NAME_KEY_SQL;
        $awardKey = PlayerNameNormalizer::NAME_KEY_SQL;

        return $this->transactional(function () use ($year, $teamid, $award, $phase, $lastTeamOrdinal, $snapshotKey, $awardKey): int {
            $this->execute(
                "UPDATE `ibl_awards` a
                 JOIN (
                     SELECT " . $snapshotKey . " AS name_key, MIN(s.pid) AS pid
                     FROM `ibl_plr_snapshots` s
                     LEFT JOIN `ibl_awards` own ON own.year = ? AND own.award = ? AND own.pid = s.pid
                     WHERE s.season_year = ? AND s.teamid = ? AND s.snapshot_phase = ? AND s.ordinal <= ?
                       AND own.table_id IS NULL
                     GROUP BY name_key
                 ) w
                 JOIN (
                     SELECT MIN(table_id) AS table_id, " . $awardKey . " AS name_key FROM `ibl_awards`
                     WHERE year = ? AND award = ? AND pid IS NULL
                     GROUP BY name_key
                 ) free ON free.table_id = a.table_id AND free.name_key = w.name_key
                 SET a.pid = w.pid
                 WHERE a.year = ? AND a.award = ? AND a.pid IS NULL",
                "isiisiisis",
                $year,
                $award,
                $year,
                $teamid,
                $phase,
                $lastTeamOrdinal,
                $year,
                $award,
                $year,
                $award
            );

            return $this->execute(
                "INSERT INTO `ibl_awards` (year, award, name, pid)
                 SELECT ?, ?, s.name, s.pid FROM `ibl_plr_snapshots` s
                 LEFT JOIN `ibl_awards` own ON own.year = ? AND own.award = ? AND own.pid = s.pid
                 WHERE s.season_year = ? AND s.teamid = ? AND s.snapshot_phase = ? AND s.ordinal <= ?
                   AND own.table_id IS NULL
                 ON DUPLICATE KEY UPDATE table_id = `ibl_awards`.table_id",
                "isisiisi",
                $year,
                $award,
                $year,
                $award,
                $year,
                $teamid,
                $phase,
                $lastTeamOrdinal
            );
        });
    }
}
