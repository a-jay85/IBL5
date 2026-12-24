<?php

declare(strict_types=1);

namespace JsbParser\Repositories;

use JsbParser\PlayerNameNormalizer;
use League\LeagueContext;

class AswRepository extends \Database\BaseMysqliRepository
{
    use ResolvesAwardPid;

    public function __construct(\mysqli $db, ?LeagueContext $leagueContext = null)
    {
        parent::__construct($db, $leagueContext);
    }

    /**
     * @param array{season_year: int, event_type: string, roster_slot: int, pid: int|null, player_name: string|null} $record
     */
    public function upsertAllStarRoster(array $record): int
    {
        return $this->execute(
            'INSERT INTO `ibl_jsb_allstar_rosters`
                (season_year, event_type, roster_slot, pid, player_name)
            VALUES (?, ?, ?, ?, ?)
            ON DUPLICATE KEY UPDATE
                pid = VALUES(pid),
                player_name = VALUES(player_name)',
            'isiis',
            $record['season_year'],
            $record['event_type'],
            $record['roster_slot'],
            $record['pid'],
            $record['player_name']
        );
    }

    /**
     * @param array{season_year: int, contest_type: string, round: int, participant_slot: int, pid: int|null, score: int} $record
     */
    public function upsertAllStarScore(array $record): int
    {
        return $this->execute(
            'INSERT INTO `ibl_jsb_allstar_scores`
                (season_year, contest_type, round, participant_slot, pid, score)
            VALUES (?, ?, ?, ?, ?, ?)
            ON DUPLICATE KEY UPDATE
                pid = VALUES(pid),
                score = VALUES(score)',
            'isiiii',
            $record['season_year'],
            $record['contest_type'],
            $record['round'],
            $record['participant_slot'],
            $record['pid'],
            $record['score']
        );
    }

    private const EVENT_TYPES = ['allstar_1', 'allstar_2', 'rookie_1', 'rookie_2', 'three_point', 'dunk_contest'];

    /**
     * Return another season whose six stored roster lists equal $rosters, or null.
     *
     * @param array<string, list<int>> $rosters event_type => pids in slot order
     */
    public function findOtherSeasonWithIdenticalRosters(int $seasonYear, array $rosters): ?int
    {
        /** @var list<array{season_year: int, event_type: string, roster_slot: int, pid: int|null}> $rows */
        $rows = $this->fetchAll(
            'SELECT season_year, event_type, roster_slot, pid
               FROM `ibl_jsb_allstar_rosters`
              WHERE season_year <> ?
              ORDER BY season_year, event_type, roster_slot',
            'i',
            $seasonYear
        );
        /** @var array<int, array<string, list<int|null>>> $stored */
        $stored = [];
        foreach ($rows as $row) {
            $stored[$row['season_year']][$row['event_type']][] = $row['pid'];
        }
        $target = self::normalizeRosters($rosters);
        foreach ($stored as $year => $byEvent) {
            if (self::normalizeRosters($byEvent) === $target) {
                return $year;
            }
        }
        return null;
    }

    /**
     * @param array<string, list<int|null>> $byEvent
     * @return list<list<int|null>>
     */
    private static function normalizeRosters(array $byEvent): array
    {
        $out = [];
        foreach (self::EVENT_TYPES as $type) {
            $out[] = array_values($byEvent[$type] ?? []);
        }
        return $out;
    }

    /** Conference ('Eastern'|'Western') of the player's team that season: ibl_hist first, ibl_plr fallback. */
    public function findAllStarConference(int $pid, int $seasonYear): ?string
    {
        /** @var array{conference: string}|null $row */
        $row = $this->fetchOne(
            'SELECT lc.conference
               FROM `ibl_league_config` lc
              WHERE lc.season_ending_year = ?
                AND lc.teamid = COALESCE(
                    (SELECT h.teamid FROM `ibl_hist` h WHERE h.pid = ? AND h.year = ? LIMIT 1),
                    (SELECT p.teamid FROM `ibl_plr` p WHERE p.pid = ?)
                )
              LIMIT 1',
            'iiii',
            $seasonYear,
            $pid,
            $seasonYear,
            $pid
        );
        return $row === null ? null : $row['conference'];
    }

    /**
     * Give a player an award unless he already holds it or its family sibling.
     *
     * With a pid, only that player's own rows count, so two players who share a name each get one.
     * A row stored under his name with no pid is taken over instead of copied. $nameIsShared means
     * another player of that name was in the same event: then a no-pid sibling row could be the
     * other player's, so only a row for this exact award is taken over.
     *
     * @return int 1 inserted, 2 took over a row with no pid, 0 skipped
     */
    public function insertAwardUnlessFamilyExists(int $year, string $award, string $name, string $siblingAward, ?int $pid = null, bool $nameIsShared = false): int
    {
        $storedName = PlayerNameNormalizer::normalize($name);
        $nameKey = PlayerNameNormalizer::NAME_KEY_SQL;

        if ($pid === null) {
            return $this->execute(
                'INSERT INTO `ibl_awards` (year, award, name, pid)
                 SELECT ?, ?, ?, ? FROM DUAL
                  WHERE NOT EXISTS (
                      SELECT 1 FROM `ibl_awards`
                       WHERE year = ? AND ' . $nameKey . ' = ? AND award IN (?, ?)
                  )',
                'issiisss',
                $year,
                $award,
                $storedName,
                $this->resolveAwardPid($year, $storedName),
                $year,
                PlayerNameNormalizer::matchKey($name),
                $award,
                $siblingAward
            );
        }

        $held = $this->fetchOne(
            'SELECT 1 FROM `ibl_awards` WHERE year = ? AND pid = ? AND award IN (?, ?) LIMIT 1',
            'iiss',
            $year,
            $pid,
            $award,
            $siblingAward
        );
        if ($held !== null) {
            return 0;
        }

        $claimed = $this->execute(
            'UPDATE `ibl_awards` SET pid = ?
              WHERE year = ? AND ' . $nameKey . ' = ? AND pid IS NULL AND award IN (?, ?)
              ORDER BY award = ? DESC, name = ? DESC, table_id
              LIMIT 1',
            'iisssss',
            $pid,
            $year,
            PlayerNameNormalizer::matchKey($name),
            $award,
            $nameIsShared ? $award : $siblingAward,
            $award,
            $storedName
        );
        if ($claimed > 0) {
            return 2;
        }

        return $this->execute(
            'INSERT INTO `ibl_awards` (year, award, name, pid)
             VALUES (?, ?, ?, ?)
             ON DUPLICATE KEY UPDATE table_id = table_id',
            'issi',
            $year,
            $award,
            $storedName,
            $pid
        );
    }
}
