<?php

declare(strict_types=1);

namespace JsbParser\Repositories;

use Repositories\PlayerTeamJoinQuery;

/** @phpstan-require-extends \Database\BaseMysqliRepository */
trait ResolvesAwardPid
{
    use PlayerTeamJoinQuery;

    /** The winner's pid for an award season, or null when the name is unknown or ambiguous. */
    private function resolveAwardPid(int $year, string $name): ?int
    {
        $pids = $this->awardPids($year, $name);

        return count($pids) === 1 ? $pids[0] : null;
    }

    /**
     * Every pid the name can mean in an award season. A team narrows a shared name when
     * exactly one of those players has a row on that team.
     *
     * @return list<int>
     */
    private function awardPids(int $year, string $name, string $team = ''): array
    {
        $rows = $this->fetchAll('SELECT pid, team FROM `ibl_hist` WHERE name = ? AND year = ?', 'si', $name, $year);
        if ($rows === []) {
            $rows = $this->fetchAll(
                'SELECT s.pid, t.team_name AS team FROM `ibl_plr_snapshots` s
                 LEFT JOIN `ibl_team_info` t ON t.teamid = s.teamid
                 WHERE s.name = ? AND s.season_year = ?',
                'si',
                $name,
                $year
            );
        }
        if ($rows === []) {
            $rows = $this->fetchAll(
                'SELECT p.pid, t.team_name AS team FROM `ibl_plr` p
                 ' . $this->playerTeamLeftJoin() . '
                 WHERE p.name = ?',
                's',
                $name
            );
        }

        $team = trim($team);
        $pids = [];
        $onTeam = [];
        foreach ($rows as $row) {
            $pid = self::scalarToInt($row['pid']);
            $pids[$pid] = $pid;
            $rowTeam = $row['team'] ?? null;
            if ($team !== '' && is_string($rowTeam) && strcasecmp(trim($rowTeam), $team) === 0) {
                $onTeam[$pid] = $pid;
            }
        }

        if (count($onTeam) === 1) {
            return array_values($onTeam);
        }

        return array_values($pids);
    }
}
