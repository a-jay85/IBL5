<?php

declare(strict_types=1);

namespace JsbParser\Repositories;

use JsbParser\PlayerNameNormalizer;
use League\LeagueContext;

class AwaRepository extends \Database\BaseMysqliRepository
{
    use ResolvesAwardPid;

    /** Pid to pass when the source names a player the site does not have, so no namesake is looked up. */
    public const UNKNOWN_PLAYER = 0;

    public function __construct(\mysqli $db, ?LeagueContext $leagueContext = null)
    {
        parent::__construct($db, $leagueContext);
    }

    public function upsertAward(int $year, string $award, string $name, ?int $pid = null): int
    {
        $storedName = PlayerNameNormalizer::normalize($name);

        // A pid looked up by name is a guess, so it never adds a row beside one whose pid is stored.
        if ($pid === null && $this->awardHasKnownPid($year, $award, $storedName)) {
            return 0;
        }
        $pid ??= $this->resolveAwardPid($year, $storedName);
        if ($pid === null || $pid === self::UNKNOWN_PLAYER) {
            $pid = null;
            if ($this->awardHasNoPid($year, $award, $storedName)) {
                return 0;
            }
        } elseif ($this->playerHoldsAward($year, $award, $pid)) {
            return 0;
        } elseif ($this->claimUnresolvedAward($year, $award, $storedName, $pid)) {
            return 2;
        }

        return $this->execute(
            "INSERT INTO `ibl_awards` (year, award, name, pid)
            VALUES (?, ?, ?, ?)
            ON DUPLICATE KEY UPDATE name = VALUES(name)",
            'issi',
            $year,
            $award,
            $storedName,
            $pid
        );
    }

    /**
     * Every pid the name can mean for this season, narrowed by team when the name is shared.
     *
     * @return list<int>
     */
    public function findAwardPids(int $year, string $name, string $team): array
    {
        return $this->awardPids($year, $name, $team);
    }

    public function awardHasNoPid(int $year, string $award, string $name): bool
    {
        return $this->fetchOne(
            'SELECT 1 FROM `ibl_awards` WHERE year = ? AND award = ? AND pid IS NULL AND ' . PlayerNameNormalizer::NAME_KEY_SQL . ' = ? LIMIT 1',
            'iss',
            $year,
            $award,
            PlayerNameNormalizer::matchKey($name)
        ) !== null;
    }

    private function awardHasKnownPid(int $year, string $award, string $name): bool
    {
        return $this->fetchOne(
            'SELECT 1 FROM `ibl_awards` WHERE year = ? AND award = ? AND pid IS NOT NULL AND ' . PlayerNameNormalizer::NAME_KEY_SQL . ' = ? LIMIT 1',
            'iss',
            $year,
            $award,
            PlayerNameNormalizer::matchKey($name)
        ) !== null;
    }

    private function playerHoldsAward(int $year, string $award, int $pid): bool
    {
        return $this->fetchOne(
            'SELECT 1 FROM `ibl_awards` WHERE year = ? AND award = ? AND pid = ? LIMIT 1',
            'isi',
            $year,
            $award,
            $pid
        ) !== null;
    }

    /**
     * Give this player one row that holds the award under his name with no pid.
     */
    private function claimUnresolvedAward(int $year, string $award, string $name, int $pid): bool
    {
        return $this->claimLeaderSpot($year, $award, $name, $name, $pid);
    }

    /**
     * Check if the .awa stat-leader awards (e.g. "Scoring Leader (1st)") are
     * stored for a season. Other ibl_awards rows (All-Star, contests, Finals
     * MVP) come from other writers, so only the rows .awa writes count.
     */
    public function hasStatLeaderAwardsForYear(int $year): bool
    {
        $row = $this->fetchOne(
            "SELECT COUNT(*) AS cnt FROM `ibl_awards`
             WHERE year = ? AND award LIKE '% Leader (%)'",
            'i',
            $year,
        );

        if ($row === null) {
            return false;
        }

        $cnt = $row['cnt'];

        return is_int($cnt) && $cnt > 0;
    }

    /** One player holds each stat-leader spot, so any stored name fills it. */
    public function leaderSpotIsFilled(int $year, string $award): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_awards` WHERE year = ? AND award = ? LIMIT 1",
            'is',
            $year,
            $award,
        ) !== null;
    }

    public function leaderSpotHasPlayer(int $year, string $award, string $fullName, string $carName, ?int $pid): bool
    {
        if ($pid !== null) {
            return $this->playerHoldsAward($year, $award, $pid);
        }

        $row = $this->fetchOne(
            'SELECT 1 FROM `ibl_awards` WHERE year = ? AND award = ? AND ' . PlayerNameNormalizer::NAME_KEY_SQL . ' IN (?, ?) LIMIT 1',
            'isss',
            $year,
            $award,
            PlayerNameNormalizer::matchKey($fullName),
            PlayerNameNormalizer::matchKey($carName),
        );

        return $row !== null;
    }

    /**
     * Give this pid to a spot's row that has none, stored under either name. The full name
     * goes first and the stored name stays as it is.
     */
    public function claimLeaderSpot(int $year, string $award, string $fullName, string $carName, int $pid): bool
    {
        $nameKey = PlayerNameNormalizer::NAME_KEY_SQL;

        return $this->execute(
            'UPDATE IGNORE `ibl_awards` SET pid = ?
             WHERE year = ? AND award = ? AND ' . $nameKey . ' IN (?, ?) AND pid IS NULL
             ORDER BY ' . $nameKey . ' = ? DESC, name = ? DESC, table_id LIMIT 1',
            'iisssss',
            $pid,
            $year,
            $award,
            PlayerNameNormalizer::matchKey($fullName),
            PlayerNameNormalizer::matchKey($carName),
            PlayerNameNormalizer::matchKey($fullName),
            PlayerNameNormalizer::normalize($fullName)
        ) > 0;
    }

    /** True when a stored .awa stat-leader row for the season has no pid. */
    public function hasStatLeaderAwardsWithoutPid(int $year): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_awards`
             WHERE year = ? AND award LIKE '% Leader (%)' AND pid IS NULL LIMIT 1",
            'i',
            $year,
        ) !== null;
    }
}
