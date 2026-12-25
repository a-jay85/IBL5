<?php

declare(strict_types=1);

namespace JsbParser\Repositories;

use JsbParser\PlayerNameNormalizer;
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
     * ibl_hist holds only players with games, so the snapshots are read too: a namesake who
     * never played still makes the name ambiguous. The awards pid backfill migration uses the
     * same rules, and AwardsPidBackfillMigrationTest runs both on the same cases.
     *
     * @return list<int>
     */
    private function awardPids(int $year, string $name, string $team = ''): array
    {
        $key = PlayerNameNormalizer::matchKey($name);
        $rows = $this->fetchAll(
            'SELECT pid, team FROM `ibl_hist` WHERE year = ? AND ' . PlayerNameNormalizer::NAME_KEY_SQL . ' = ?',
            'is',
            $year,
            $key
        );
        $played = array_column($rows, 'pid');
        $snapshots = $this->fetchAll(
            'SELECT DISTINCT s.pid, t.team_name AS team FROM `ibl_plr_snapshots` s
             LEFT JOIN `ibl_team_info` t ON t.teamid = s.teamid
             WHERE s.season_year = ? AND ' . PlayerNameNormalizer::SNAPSHOT_NAME_KEY_SQL . ' = ?',
            'is',
            $year,
            $key
        );
        foreach ($snapshots as $snapshot) {
            // A player with games keeps his ibl_hist team, not every team he passed through.
            if (!in_array($snapshot['pid'], $played, true)) {
                $rows[] = $snapshot;
            }
        }
        if ($rows === []) {
            $rows = $this->fetchAll(
                'SELECT p.pid, t.team_name AS team FROM `ibl_plr` p
                 ' . $this->playerTeamLeftJoin() . '
                 WHERE ' . PlayerNameNormalizer::PLAYER_NAME_KEY_SQL . ' = ?',
                's',
                $key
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
