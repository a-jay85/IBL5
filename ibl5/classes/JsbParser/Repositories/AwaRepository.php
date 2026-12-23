<?php

declare(strict_types=1);

namespace JsbParser\Repositories;

use League\LeagueContext;

class AwaRepository extends \Database\BaseMysqliRepository
{
    use ResolvesAwardPid;

    public function __construct(\mysqli $db, ?LeagueContext $leagueContext = null)
    {
        parent::__construct($db, $leagueContext);
    }

    public function upsertAward(int $year, string $award, string $name, ?int $pid = null): int
    {
        $storedName = \JsbParser\PlayerNameNormalizer::normalize($name);

        // A pid looked up by name is a guess, so it never adds a row beside one whose pid is stored.
        if ($pid === null && $this->awardHasKnownPid($year, $award, $storedName)) {
            return 0;
        }
        $pid ??= $this->resolveAwardPid($year, $storedName);
        if ($pid !== null && $this->claimUnresolvedAward($year, $award, $storedName, $pid)) {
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
        return $this->awardPids($year, \JsbParser\PlayerNameNormalizer::normalize($name), $team);
    }

    public function awardHasNoPid(int $year, string $award, string $name): bool
    {
        return $this->fetchOne(
            'SELECT 1 FROM `ibl_awards` WHERE year = ? AND award = ? AND name = ? AND pid IS NULL LIMIT 1',
            'iss',
            $year,
            $award,
            \JsbParser\PlayerNameNormalizer::normalize($name)
        ) !== null;
    }

    private function awardHasKnownPid(int $year, string $award, string $name): bool
    {
        return $this->fetchOne(
            'SELECT 1 FROM `ibl_awards` WHERE year = ? AND award = ? AND name = ? AND pid IS NOT NULL LIMIT 1',
            'iss',
            $year,
            $award,
            $name
        ) !== null;
    }

    /**
     * Give this player the row that holds the award under his name with no pid. The unique key
     * makes IGNORE skip the change when he already has his own row.
     */
    private function claimUnresolvedAward(int $year, string $award, string $name, int $pid): bool
    {
        return $this->execute(
            'UPDATE IGNORE `ibl_awards` SET pid = ? WHERE year = ? AND award = ? AND name = ? AND pid IS NULL',
            'iiss',
            $pid,
            $year,
            $award,
            $name
        ) > 0;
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
            return $this->fetchOne(
                'SELECT 1 FROM `ibl_awards` WHERE year = ? AND award = ? AND pid = ? LIMIT 1',
                'isi',
                $year,
                $award,
                $pid
            ) !== null;
        }

        $row = $this->fetchOne(
            "SELECT 1 FROM `ibl_awards` WHERE year = ? AND award = ? AND name IN (?, ?) LIMIT 1",
            'isss',
            $year,
            $award,
            \JsbParser\PlayerNameNormalizer::normalize($fullName),
            \JsbParser\PlayerNameNormalizer::normalize($carName),
        );

        return $row !== null;
    }

    /**
     * Give this pid to a spot's row that has none, stored under either name. The full name
     * goes first and the stored name stays as it is.
     */
    public function claimLeaderSpot(int $year, string $award, string $fullName, string $carName, int $pid): bool
    {
        $storedFullName = \JsbParser\PlayerNameNormalizer::normalize($fullName);

        return $this->execute(
            'UPDATE IGNORE `ibl_awards` SET pid = ?
             WHERE year = ? AND award = ? AND name IN (?, ?) AND pid IS NULL
             ORDER BY name = ? DESC LIMIT 1',
            'iissss',
            $pid,
            $year,
            $award,
            $storedFullName,
            \JsbParser\PlayerNameNormalizer::normalize($carName),
            $storedFullName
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
