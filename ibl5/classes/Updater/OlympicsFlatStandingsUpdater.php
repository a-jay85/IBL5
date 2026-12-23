<?php

declare(strict_types=1);

namespace Updater;

class OlympicsFlatStandingsUpdater extends StandingsUpdater
{
    public function update(): void
    {
        $this->appendOutput("<p>Updating the Olympics standings database table...<p>");
        $this->computeAndInsertStandings();
        $this->appendOutput("<p>The Olympics standings table has been updated.<p>");
    }

    protected function computeAndInsertAll(array $standings, array $teamMap): void
    {
        $month = SeasonPhaseHelper::getMonthForPhase($this->season->phase);
        $startDate = $this->season->beginningYear . "-{$month}-01";
        $endDate = $this->season->endingYear . "-05-30";
        $scheduledCounts = $this->repository->fetchScheduledGameCountsPerTeam($startDate, $endDate);

        // Best record first, so an equal-pct tie resolves to the team the Standings page lists first.
        $ranked = $standings;
        usort($ranked, static fn (array $a, array $b): int =>
            [$b['wins'], $a['losses'], $a['teamid']] <=> [$a['wins'], $b['losses'], $b['teamid']]);

        $byConference = [];
        $byDivision = [];
        foreach ($ranked as $team) {
            $byConference[$team['conference']][] = $team;
            if ($team['division'] !== '') {
                $byDivision[$team['division']][] = $team;
            }
        }

        $confLeaderGB = self::leaderGamesBackByGroup($byConference);
        $divLeaderGB = self::leaderGamesBackByGroup($byDivision);

        foreach ($standings as $team) {
            $totalGames = $team['wins'] + $team['losses'];
            $pct = $totalGames > 0 ? round($team['wins'] / $totalGames, 3) : 0.000;

            $totalScheduled = $scheduledCounts[$team['teamid']] ?? 0;
            $gamesUnplayed = $totalScheduled - $totalGames;

            $leagueRecord = $team['wins'] . '-' . $team['losses'];
            $confRecord = $team['conf_wins'] . '-' . $team['conf_losses'];
            $divRecord = $team['div_wins'] . '-' . $team['div_losses'];
            $homeRecord = $team['home_wins'] . '-' . $team['home_losses'];
            $awayRecord = $team['away_wins'] . '-' . $team['away_losses'];

            // Most Olympics teams have no division. Their card reads div_gb, so it carries the group value.
            $teamGB = ($team['wins'] - $team['losses']) / 2.0;
            $confGb = $confLeaderGB[$team['conference']] - $teamGB;
            $divGb = $team['division'] !== '' ? $divLeaderGB[$team['division']] - $teamGB : $confGb;

            $this->repository->upsertStandings([
                'teamid' => $team['teamid'],
                'teamName' => $team['teamName'],
                'leagueRecord' => $leagueRecord,
                'wins' => $team['wins'],
                'losses' => $team['losses'],
                'pct' => $pct,
                'gamesUnplayed' => $gamesUnplayed,
                'conference' => $team['conference'],
                'confGb' => $confGb,
                'confRecord' => $confRecord,
                'division' => $team['division'],
                'divGb' => $divGb,
                'divRecord' => $divRecord,
                'homeRecord' => $homeRecord,
                'awayRecord' => $awayRecord,
                'confWins' => $team['conf_wins'],
                'confLosses' => $team['conf_losses'],
                'divWins' => $team['div_wins'],
                'divLosses' => $team['div_losses'],
                'homeWins' => $team['home_wins'],
                'homeLosses' => $team['home_losses'],
                'awayWins' => $team['away_wins'],
                'awayLosses' => $team['away_losses'],
            ]);
        }
    }
}
