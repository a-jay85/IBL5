<?php

declare(strict_types=1);

namespace OffseasonChecklist;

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

        $count = $row['n'];

        return is_numeric($count) ? (int) $count : 0;
    }

    /**
     * True once the Finals (round 4) have a winner. findFinalsWinner() owns the round-4 rule.
     */
    public function hasFinalsResult(int $year): bool
    {
        return $this->findFinalsWinner($year) !== null;
    }

    /**
     * True once ibl_hist holds at least one row for the season.
     */
    public function hasIblHistRows(int $year): bool
    {
        return $this->fetchOne("SELECT 1 FROM `ibl_hist` WHERE `year` = ? LIMIT 1", "i", $year) !== null;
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
     * True once any FA demand row exists.
     */
    public function hasDemands(): bool
    {
        return $this->fetchOne("SELECT 1 FROM `ibl_demands` LIMIT 1") !== null;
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
                'ran_at' => is_string($ranAt) ? $ranAt : '',
                'season_year' => is_numeric($seasonYear) ? (int) $seasonYear : 0,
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

        $count = $row['n'];

        return is_numeric($count) ? (int) $count : 0;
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
                'teamid' => is_numeric($teamId) ? (int) $teamId : 0,
                'name' => is_string($name) ? $name : '',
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
     * Winner of the Finals (round 4) for a season, or null while the bracket is unfinished.
     * Same round-4 rule migration 055 applied to vw_team_awards.
     */
    public function findFinalsWinner(int $year): ?int
    {
        $row = $this->fetchOne(
            "SELECT winner_tid FROM `ibl_playoff_series_results` WHERE `year` = ? AND `round` = 4 LIMIT 1",
            "i",
            $year
        );

        if ($row === null) {
            return null;
        }

        $tid = $row['winner_tid'];

        return is_numeric($tid) ? (int) $tid : null;
    }

    /**
     * How many ibl_hist rows a team has for a season.
     */
    public function countHistRows(int $year, int $teamid): int
    {
        $row = $this->fetchOne(
            "SELECT COUNT(*) AS n FROM `ibl_hist` WHERE `year` = ? AND `teamid` = ?",
            "ii",
            $year,
            $teamid
        );

        if ($row === null) {
            return 0;
        }

        $count = $row['n'];

        return is_numeric($count) ? (int) $count : 0;
    }

    /**
     * Write one ibl_awards row per ibl_hist row of the team and season. Names longer than
     * ibl_awards.name (varchar(32)) are reported in `skipped`, never truncated.
     * Runs in one transaction. The unique key (year, award, name) makes a repeat a no-op.
     *
     * @return array{inserted: int, skipped: list<string>}
     */
    public function insertChampionAwards(int $year, int $teamid, string $award): array
    {
        return $this->transactional(function () use ($year, $teamid, $award): array {
            $skipped = [];
            $rows = $this->fetchAll(
                "SELECT name FROM `ibl_hist` WHERE `year` = ? AND `teamid` = ? AND CHAR_LENGTH(name) > 32",
                "ii",
                $year,
                $teamid
            );
            foreach ($rows as $row) {
                $name = $row['name'];
                if (is_string($name)) {
                    $skipped[] = $name;
                }
            }

            $inserted = $this->execute(
                "INSERT INTO `ibl_awards` (year, award, name)
                 SELECT ?, ?, h.name FROM `ibl_hist` h
                 WHERE h.year = ? AND h.teamid = ? AND CHAR_LENGTH(h.name) <= 32
                 ON DUPLICATE KEY UPDATE table_id = table_id",
                "isii",
                $year,
                $award,
                $year,
                $teamid
            );

            return ['inserted' => $inserted, 'skipped' => $skipped];
        });
    }
}
