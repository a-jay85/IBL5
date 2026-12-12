<?php

declare(strict_types=1);

namespace ProjectedDraftOrder;

use League\League;
use ProjectedDraftOrder\Contracts\ProjectedDraftOrderRepositoryInterface;
use Season\Season;

/**
 * @see ProjectedDraftOrderRepositoryInterface
 * @see \Database\BaseMysqliRepository
 */
class ProjectedDraftOrderRepository extends \Database\BaseMysqliRepository implements ProjectedDraftOrderRepositoryInterface
{
    /** @return list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}> */
    public function getAllTeamsWithStandings(): array
    {
        /** @var list<array{teamid: int, team_name: string, wins: int, losses: int, pct: float, conference: string, division: string, conf_wins: int|null, conf_losses: int|null, div_wins: int|null, div_losses: int|null, clinched_division: int|null, color1: string, color2: string}> */
        return $this->fetchAll(
            "SELECT s.teamid, s.team_name, s.wins, s.losses, s.pct, s.conference, s.division,
                    s.conf_wins, s.conf_losses, s.div_wins, s.div_losses, s.clinched_division,
                    t.color1, t.color2
             FROM `ibl_standings` s
             JOIN `ibl_team_info` t ON s.teamid = t.teamid
             WHERE s.teamid BETWEEN 1 AND ?",
            "i",
            League::MAX_REAL_TEAMID
        );
    }

    /** @return list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> */
    public function getPlayedGames(int $seasonYear): array
    {
        /** @var list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> */
        // Season::IBL_PLAYOFF_MONTH holds playoff games; tiebreakers use regular-season games only.
        return $this->fetchAll(
            "SELECT visitor_teamid, visitor_score, home_teamid, home_score
             FROM `ibl_schedule`
             WHERE season_year = ? AND MONTH(game_date) <> ? AND visitor_score > 0 AND home_score > 0",
            "ii",
            $seasonYear,
            Season::IBL_PLAYOFF_MONTH
        );
    }

    /**
     * Pick owners for one draft year. The offseason pick rollover moves a finished
     * draft's rows into ibl_draft_picks_history, so the history rows count too.
     * A pickid never sits in both tables at once.
     *
     * @return list<array{ownerofpick: string, teampick: string, round: int, notes: string|null}>
     */
    public function getPickOwnership(int $draftYear): array
    {
        /** @var list<array{ownerofpick: string, teampick: string, round: int, notes: string|null}> */
        return $this->fetchAll(
            "SELECT ownerofpick, teampick, round, notes
             FROM `ibl_draft_picks`
             WHERE year = ? AND round IN (1, 2)
             UNION ALL
             SELECT ownerofpick, teampick, round, notes
             FROM `ibl_draft_picks_history`
             WHERE year = ? AND round IN (1, 2)",
            "ii",
            $draftYear,
            $draftYear
        );
    }

    /** @return list<array{teamid: int, pointsFor: float, pointsAgainst: float}> */
    public function getPointDifferentials(int $seasonYear): array
    {
        /** @var list<array{teamid: int, pointsFor: float, pointsAgainst: float}> */
        // Season::IBL_PLAYOFF_MONTH holds playoff games; tiebreakers use regular-season games only.
        return $this->fetchAll(
            "SELECT teamid, SUM(pf) AS pointsFor, SUM(pa) AS pointsAgainst FROM (
                SELECT visitor_teamid AS teamid, visitor_score AS pf, home_score AS pa
                FROM `ibl_schedule` WHERE season_year = ? AND MONTH(game_date) <> ? AND visitor_score > 0 AND home_score > 0
                UNION ALL
                SELECT home_teamid AS teamid, home_score AS pf, visitor_score AS pa
                FROM `ibl_schedule` WHERE season_year = ? AND MONTH(game_date) <> ? AND visitor_score > 0 AND home_score > 0
             ) AS g GROUP BY teamid",
            "iiii",
            $seasonYear,
            Season::IBL_PLAYOFF_MONTH,
            $seasonYear,
            Season::IBL_PLAYOFF_MONTH
        );
    }

    public function isDraftOrderFinalized(): bool
    {
        $row = $this->fetchOne(
            "SELECT setting_value FROM `ibl_settings` WHERE setting_key = 'Draft Order Finalized' AND league = 'ibl'",
        );

        return $row !== null && $row['setting_value'] === 'Yes';
    }

    /**
     * @param list<array{round: int, pick: int, team: string, teamid: int}> $picks
     */
    public function saveFinalDraftOrder(int $year, array $picks): void
    {
        $this->transactional(function () use ($year, $picks): void {
            // Delete all draft rows from previous years (out of date)
            $this->execute(
                "DELETE FROM `ibl_draft` WHERE year < ?",
                "i",
                $year,
            );

            // Delete unfilled slots for this year (both rounds) before inserting new ones
            $this->execute(
                "DELETE FROM `ibl_draft` WHERE year = ? AND player = ''",
                "i",
                $year,
            );

            foreach ($picks as $pick) {
                $this->execute(
                    "INSERT INTO `ibl_draft` (`year`, `round`, `pick`, `team`, `teamid`, `player`, `uuid`) VALUES (?, ?, ?, ?, ?, '', UUID())",
                    'iiisi',
                    $year,
                    $pick['round'],
                    $pick['pick'],
                    $pick['team'],
                    $pick['teamid'],
                );
            }

            $this->execute(
                "UPDATE `ibl_settings` SET setting_value = 'Yes' WHERE setting_key = 'Draft Order Finalized' AND league = 'ibl'",
            );
        });
    }

    /** @return list<array{pick: int, team: string, teamid: int, player: string}> */
    public function getFinalDraftOrder(int $year, int $round = 1): array
    {
        /** @var list<array{pick: int, team: string, teamid: int, player: string}> */
        return $this->fetchAll(
            "SELECT pick, team, teamid, player FROM `ibl_draft`
             WHERE year = ? AND round = ?
             ORDER BY pick, draft_id ASC",
            "ii",
            $year,
            $round,
        );
    }

    /** @see ProjectedDraftOrderRepositoryInterface::isDraftStarted() */
    public function isDraftStarted(int $year): bool
    {
        $row = $this->fetchOne(
            "SELECT 1 FROM `ibl_draft` WHERE year = ? AND player != '' LIMIT 1",
            "i",
            $year,
        );

        return $row !== null;
    }

    /** @see ProjectedDraftOrderRepositoryInterface::upsertLotteryWinnerAward() */
    public function upsertLotteryWinnerAward(int $year, string $teamName): void
    {
        $this->execute(
            "INSERT INTO `ibl_team_awards` (year, name, award)
             VALUES (?, ?, 'IBL Draft Lottery Winners')
             ON DUPLICATE KEY UPDATE name = VALUES(name)",
            "is",
            $year,
            $teamName,
        );
    }
}
