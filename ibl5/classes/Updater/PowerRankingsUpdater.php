<?php

declare(strict_types=1);

namespace Updater;

use League\LeagueContext;
use BasketballStats\TeamStatsCalculator;
use BasketballStats\StrengthOfScheduleCalculator;
use Season\Season;

/**
 * @phpstan-import-type TeamStats from TeamStatsCalculator
 */
class PowerRankingsUpdater extends \Database\BaseMysqliRepository {
    private Season $season;
    private TeamStatsCalculator $statsCalculator;

    public function __construct(\mysqli $db, Season $season, ?TeamStatsCalculator $statsCalculator = null, ?LeagueContext $leagueContext = null) {
        parent::__construct($db, $leagueContext);
        $this->season = $season;
        $this->statsCalculator = $statsCalculator ?? new TeamStatsCalculator($db, $leagueContext);
    }

    public function update(): void {
        $isOlympics = $this->leagueContext !== null && $this->leagueContext->isOlympics();

        echo "<p>Updating the `ibl_power` database table...<p>";

        $log = '';

        $teams = $this->fetchAll(
            "SELECT teamid, streak_type, streak
            FROM `ibl_power`
            ORDER BY teamid ASC",
            ""
        );

        // Load team names for log messages
        /** @var list<array{teamid: int, team_name: string}> $teamInfoRows */
        $teamInfoRows = $this->fetchAll(
            "SELECT teamid, team_name FROM `ibl_team_info`",
            ""
        );
        /** @var array<int, string> $teamNames */
        $teamNames = [];
        foreach ($teamInfoRows as $infoRow) {
            $teamNames[$infoRow['teamid']] = $infoRow['team_name'];
        }

        // Pre-load all team records to avoid N+1 queries in opponent record lookups
        $this->statsCalculator->preloadTeamRecords();

        // Fetch ALL played games once and partition by team
        $allPlayedGames = $this->fetchAllPlayedGames();
        $gamesByTeam = $this->partitionGamesByTeam($allPlayedGames);

        for ($i = 0; $i < count($teams); $i++) {
            /** @var array{teamid: int, streak_type: string, streak: int} $teamRow */
            $teamRow = $teams[$i];
            $teamid = $teamRow['teamid'];
            $teamName = $teamNames[$teamid] ?? 'Unknown';

            $games = $gamesByTeam[$teamid] ?? [];

            $stats = $this->calculateTeamStats($games, $teamid);
            $log .= $this->updateTeamStats($teamid, $teamName, $stats);
        }

        \UI\DebugOutput::display($log, 'Power Rankings Update Log');

        // Calculate and store Strength of Schedule
        $this->calculateAndStoreSos($allPlayedGames);

        // Reset the sim's Depth Chart sent status (IBL-only — Olympics doesn't have sim depth)
        if (!$isOlympics) {
            $this->execute(
                "UPDATE `ibl_team_info` SET sim_depth = 'No Depth Chart'",
                ""
            );
        }

        echo "<p>The `ibl_power` table has been updated.<p>";
    }

    /**
     * Fetch all played games for the season in a single query
     *
     * @return list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}>
     */
    private function fetchAllPlayedGames(): array
    {
        [$startDate, $endDate] = SeasonPhaseHelper::getGameDateWindow(
            $this->season->phase,
            $this->season->beginningYear,
            $this->season->endingYear,
            $this->leagueContext !== null && $this->leagueContext->isOlympics(),
        );

        /** @var list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> */
        return $this->fetchAll(
            "SELECT visitor_teamid, visitor_score, home_teamid, home_score
            FROM `ibl_schedule`
            WHERE visitor_score > 0 AND home_score > 0
            AND game_date BETWEEN ? AND ?
            ORDER BY game_date ASC, id ASC",
            "ss",
            $startDate,
            $endDate
        );
    }

    /**
     * Fetch all unplayed games for the season
     *
     * @return list<array{visitor_teamid: int, home_teamid: int}>
     */
    private function fetchAllUnplayedGames(): array
    {
        [$startDate, $endDate] = SeasonPhaseHelper::getGameDateWindow(
            $this->season->phase,
            $this->season->beginningYear,
            $this->season->endingYear,
            $this->leagueContext !== null && $this->leagueContext->isOlympics(),
        );

        /** @var list<array{visitor_teamid: int, home_teamid: int}> */
        return $this->fetchAll(
            "SELECT visitor_teamid, home_teamid
            FROM `ibl_schedule`
            WHERE visitor_score = 0 AND home_score = 0
            AND game_date BETWEEN ? AND ?
            ORDER BY game_date ASC, id ASC",
            "ss",
            $startDate,
            $endDate
        );
    }

    /**
     * Partition games by team ID (each game appears under both participating teams)
     *
     * @param list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> $allGames
     * @return array<int, list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}>>
     */
    private function partitionGamesByTeam(array $allGames): array
    {
        /** @var array<int, list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}>> $byTeam */
        $byTeam = [];

        foreach ($allGames as $game) {
            $byTeam[$game['visitor_teamid']][] = $game;
            $byTeam[$game['home_teamid']][] = $game;
        }

        return $byTeam;
    }

    /**
     * Partition unplayed games by team ID
     *
     * @param list<array{visitor_teamid: int, home_teamid: int}> $allGames
     * @return array<int, list<array{visitor_teamid: int, home_teamid: int}>>
     */
    private function partitionUnplayedGamesByTeam(array $allGames): array
    {
        /** @var array<int, list<array{visitor_teamid: int, home_teamid: int}>> $byTeam */
        $byTeam = [];

        foreach ($allGames as $game) {
            $byTeam[$game['visitor_teamid']][] = $game;
            $byTeam[$game['home_teamid']][] = $game;
        }

        return $byTeam;
    }

    /**
     * @param list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> $games
     * @return TeamStats
     */
    protected function calculateTeamStats(array $games, int $teamid): array {
        return $this->statsCalculator->calculate($games, $teamid);
    }

    /**
     * @param TeamStats $stats
     */
    private function updateTeamStats(int $teamid, string $teamName, array $stats): string {
        $log = '';

        $winPoints = $stats['winPoints'] + $stats['wins'];
        $lossPoints = $stats['lossPoints'] + $stats['losses'];
        $totalPoints = $winPoints + $lossPoints;
        $ranking = ($totalPoints > 0)
            ? round(($winPoints / $totalPoints) * 100, 1)
            : 0;

        // Update power table (slim schema: only ranking, last 10, streak)
        $this->execute(
            "UPDATE `ibl_power` SET
            last_win = ?,
            last_loss = ?,
            streak_type = ?,
            streak = ?,
            ranking = ?
            WHERE teamid = ?",
            "iisidi",
            $stats['winsInLast10Games'],
            $stats['lossesInLast10Games'],
            $stats['streakType'],
            $stats['streak'],
            $ranking,
            $teamid
        );

        $log .= "Updating {$teamName}: ranking={$ranking}, "
            . "streak={$stats['streakType']}{$stats['streak']}, "
            . "last 10={$stats['winsInLast10Games']}-{$stats['lossesInLast10Games']}<br>";

        return $log;
    }

    /**
     * Calculate and store SOS and remaining SOS for all teams
     *
     * @param list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> $allPlayedGames
     */
    private function calculateAndStoreSos(array $allPlayedGames): void
    {
        echo '<p>Calculating Strength of Schedule...<p>';

        $teamWinPcts = $this->loadTeamWinPcts();
        $playedByTeam = $this->partitionPlayedByTeam($allPlayedGames);

        $allUnplayedGames = $this->fetchAllUnplayedGames();
        $unplayedByTeam = $this->partitionUnplayedGamesByTeam($allUnplayedGames);

        $teamIds = array_keys($teamWinPcts);
        ['sos' => $sosValues, 'remaining' => $remainingSosValues] =
            $this->computeSosAndRemaining($teamIds, $teamWinPcts, $playedByTeam, $unplayedByTeam);

        $sosRanks = StrengthOfScheduleCalculator::rankTeams($sosValues);
        $remainingSosRanks = StrengthOfScheduleCalculator::rankTeams($remainingSosValues);

        $sosLog = '';
        foreach ($teamIds as $teamid) {
            $sosLog .= $this->storeSosRow(
                $teamid,
                $sosValues[$teamid] ?? 0.0,
                $remainingSosValues[$teamid] ?? 0.0,
                $sosRanks[$teamid] ?? 0,
                $remainingSosRanks[$teamid] ?? 0
            );
        }

        \UI\DebugOutput::display($sosLog, 'Strength of Schedule Update Log');
        echo '<p>Strength of Schedule values have been calculated and stored.<p>';
    }

    /**
     * Load each standings team's win percentage (0.0 when it has played no games)
     *
     * @return array<int, float>
     */
    private function loadTeamWinPcts(): array
    {
        /** @var list<array{teamid: int, wins: int, losses: int}> $standingsRows */
        $standingsRows = $this->fetchAll(
            "SELECT teamid, wins, losses FROM `ibl_standings`",
            ""
        );

        /** @var array<int, float> $teamWinPcts */
        $teamWinPcts = [];
        foreach ($standingsRows as $row) {
            $totalGames = $row['wins'] + $row['losses'];
            $teamWinPcts[$row['teamid']] = $totalGames > 0
                ? round($row['wins'] / $totalGames, 3)
                : 0.0;
        }

        return $teamWinPcts;
    }

    /**
     * Partition played games by team, keeping only the two team ids the SOS calculator reads
     *
     * @param list<array{visitor_teamid: int, visitor_score: int, home_teamid: int, home_score: int}> $allPlayedGames
     * @return array<int, list<array{visitor_teamid: int, home_teamid: int}>>
     */
    private function partitionPlayedByTeam(array $allPlayedGames): array
    {
        /** @var array<int, list<array{visitor_teamid: int, home_teamid: int}>> $playedByTeam */
        $playedByTeam = [];
        foreach ($allPlayedGames as $game) {
            $simplified = ['visitor_teamid' => $game['visitor_teamid'], 'home_teamid' => $game['home_teamid']];
            $playedByTeam[$game['visitor_teamid']][] = $simplified;
            $playedByTeam[$game['home_teamid']][] = $simplified;
        }

        return $playedByTeam;
    }

    /**
     * Compute SOS (played) and remaining SOS (unplayed) for every team in the pool
     *
     * @param list<int> $teamIds
     * @param array<int, float> $teamWinPcts
     * @param array<int, list<array{visitor_teamid: int, home_teamid: int}>> $playedByTeam
     * @param array<int, list<array{visitor_teamid: int, home_teamid: int}>> $unplayedByTeam
     * @return array{sos: array<int, float>, remaining: array<int, float>}
     */
    private function computeSosAndRemaining(
        array $teamIds,
        array $teamWinPcts,
        array $playedByTeam,
        array $unplayedByTeam
    ): array {
        /** @var array<int, float> $sosValues */
        $sosValues = [];
        /** @var array<int, float> $remainingSosValues */
        $remainingSosValues = [];

        foreach ($teamIds as $teamid) {
            $teamPlayedGames = $playedByTeam[$teamid] ?? [];
            $teamUnplayedGames = $unplayedByTeam[$teamid] ?? [];

            $sosValues[$teamid] = StrengthOfScheduleCalculator::calculateAverageOpponentWinPct(
                $teamPlayedGames,
                $teamid,
                $teamWinPcts
            );
            $remainingSosValues[$teamid] = StrengthOfScheduleCalculator::calculateAverageOpponentWinPct(
                $teamUnplayedGames,
                $teamid,
                $teamWinPcts
            );
        }

        return ['sos' => $sosValues, 'remaining' => $remainingSosValues];
    }

    /**
     * Write one team's SOS columns to ibl_power and return its debug log line
     */
    private function storeSosRow(
        int $teamid,
        float $sos,
        float $remainingSos,
        int $sosRank,
        int $remainingSosRank
    ): string {
        $this->execute(
            "UPDATE `ibl_power` SET
                sos = ?,
                remaining_sos = ?,
                sos_rank = ?,
                remaining_sos_rank = ?
                WHERE teamid = ?",
            "ddiii",
            $sos,
            $remainingSos,
            $sosRank,
            $remainingSosRank,
            $teamid
        );

        return "teamid {$teamid}: SOS={$sos} (rank {$sosRank}), "
            . "RSOS={$remainingSos} (rank {$remainingSosRank})<br>";
    }
}
