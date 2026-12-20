<?php

declare(strict_types=1);

namespace Standings;

/**
 * StandingsTiebreakerResolver - H2H tiebreaker logic for standings groups
 *
 * Resolves groups of teams tied on GB, win%, clinch tier, and wins by sorting each
 * group by aggregate head-to-head win percentage.
 *
 * @phpstan-import-type StandingsRow from \Standings\Contracts\StandingsRepositoryInterface
 * @phpstan-import-type SeriesRecordRow from \Standings\Contracts\StandingsRepositoryInterface
 * @phpstan-import-type BulkStandingsRow from Contracts\StandingsRepositoryInterface
 */
final class StandingsTiebreakerResolver
{
    /**
     * Build an H2H series matrix from raw series record rows.
     *
     * @param list<SeriesRecordRow> $records
     * @return array<int, array<int, array{wins: int, losses: int}>>
     */
    public function buildSeriesMatrix(array $records): array
    {
        $matrix = [];

        foreach ($records as $record) {
            $self = $record['self'];
            $opponent = $record['opponent'];

            if (!isset($matrix[$self])) {
                $matrix[$self] = [];
            }

            $matrix[$self][$opponent] = [
                'wins' => $record['wins'],
                'losses' => $record['losses'],
            ];
        }

        return $matrix;
    }

    /**
     * One region's rows, ordered as TeamRepository's removed region queries ordered them:
     * games back ASC, win % DESC, clinch tier DESC, wins DESC, teamid ASC. No head-to-head
     * step. Serves regions outside League::CONFERENCE_NAMES / League::DIVISION_NAMES
     * (Olympics groups). A NULL games back or win % sorts as 0.
     *
     * @param list<BulkStandingsRow> $rows
     * @return list<BulkStandingsRow>
     */
    public function rankRegionWithoutHeadToHead(array $rows, string $region, bool $isConference): array
    {
        $regionColumn = $isConference ? 'conference' : 'division';
        $gbColumn = $isConference ? 'conf_gb' : 'div_gb';
        $regionRows = array_values(array_filter(
            $rows,
            static fn (array $row): bool => $row[$regionColumn] === $region,
        ));
        usort(
            $regionRows,
            static fn (array $a, array $b): int =>
                [(float) $a[$gbColumn], (float) $b['pct'], self::clinchTier($b), $b['wins'], $a['teamid']]
                <=> [(float) $b[$gbColumn], (float) $a['pct'], self::clinchTier($a), $a['wins'], $b['teamid']],
        );
        return $regionRows;
    }

    /**
     * @param BulkStandingsRow $row
     */
    private static function clinchTier(array $row): int
    {
        return $row['clinched_league'] * 4
            + $row['clinched_conference'] * 3
            + $row['clinched_division'] * 2
            + $row['clinched_playoffs'];
    }

    /**
     * Resolve H2H tie-breaking for groups of teams tied on GB, win%, clinch tier, and wins
     *
     * Walks the sorted standings list, identifies groups of teams with the same
     * games-back, win%, clinch tier, and wins, then sorts each group by aggregate H2H
     * win percentage (best H2H first for standings).
     *
     * @param list<StandingsRow> $teams Standings sorted by SQL (GB, win%, clinch, wins)
     * @param array<int, array<int, array{wins: int, losses: int}>>|null $seriesMatrix Pre-loaded H2H series matrix
     * @return list<StandingsRow> Re-sorted standings with H2H tie-breaking applied
     */
    public function resolveH2HTiedGroups(array $teams, ?array $seriesMatrix): array
    {
        if (count($teams) <= 1 || $seriesMatrix === null || $seriesMatrix === []) {
            return $teams;
        }

        /** @var list<StandingsRow> $result */
        $result = [];
        $count = count($teams);
        $groupStart = 0;

        for ($i = 1; $i <= $count; $i++) {
            if ($i < $count
                && $teams[$i]['gamesBack'] === $teams[$groupStart]['gamesBack']
                && (float) $teams[$i]['pct'] === (float) $teams[$groupStart]['pct']
                && StandingsRowView::getClinchTierScore($teams[$i]) === StandingsRowView::getClinchTierScore($teams[$groupStart])
                && $teams[$i]['wins'] === $teams[$groupStart]['wins']
            ) {
                continue;
            }

            $group = array_slice($teams, $groupStart, $i - $groupStart);

            if (count($group) > 1) {
                $group = $this->sortTiedGroup($group, $seriesMatrix);
            }

            array_push($result, ...$group);
            $groupStart = $i;
        }

        return $result;
    }

    /**
     * Sort a tied group by aggregate H2H win percentage (best first for standings)
     *
     * For each team, computes aggregate H2H record against all other teams in the
     * group, then sorts descending by H2H win pct.
     *
     * @param list<StandingsRow> $group Teams tied on GB/win%/clinch/wins
     * @param array<int, array<int, array{wins: int, losses: int}>> $seriesMatrix Pre-loaded H2H series matrix
     * @return list<StandingsRow> Sorted group (best H2H first)
     */
    private function sortTiedGroup(array $group, array $seriesMatrix): array
    {
        $tids = array_map(static fn (array $t): int => $t['teamid'], $group);
        $matrix = $seriesMatrix;

        $aggregateH2HPct = AggregateTiebreaker::computeAggregateH2HPcts(
            $tids,
            /** @return array{wins: int, losses: int} */
            static fn (int $tid, int $oppTid): array => [
                'wins' => $matrix[$tid][$oppTid]['wins'] ?? 0,
                'losses' => $matrix[$tid][$oppTid]['losses'] ?? 0,
            ],
        );

        usort($group, static function (array $a, array $b) use ($aggregateH2HPct): int {
            return $aggregateH2HPct[$b['teamid']] <=> $aggregateH2HPct[$a['teamid']];
        });

        return $group;
    }
}
