<?php

declare(strict_types=1);

namespace Updater\Steps;

/**
 * Counts ibl_hist rows that repeat the same player's prior-season line
 * (games, pts, minutes all equal, games > 0). A stale ibl_plr_snapshots
 * phase that carries last season's stats produces these.
 */
final class IblHistPriorYearCopyCheck
{
    public const int MAX_COPIES_PER_YEAR = 5;

    private const string COPY_COUNT_SQL = <<<'SQL'
SELECT a.`year` AS `year`, COUNT(*) AS copies
FROM `ibl_hist` a
JOIN `ibl_hist` b
  ON b.pid = a.pid
  AND b.`year` = a.`year` - 1
  AND b.games = a.games
  AND b.pts = a.pts
  AND b.minutes = a.minutes
WHERE a.games > 0
GROUP BY a.`year`
ORDER BY a.`year`
SQL;

    public function __construct(
        private readonly \mysqli $db,
    ) {
    }

    /**
     * @return array<int, int> year => number of copied rows
     */
    public function countCopiesByYear(): array
    {
        $stmt = $this->db->prepare(self::COPY_COUNT_SQL);
        if ($stmt === false) {
            throw new \RuntimeException('prepare failed: ' . $this->db->error);
        }
        $stmt->execute();
        $result = $stmt->get_result();
        if ($result === false) {
            throw new \RuntimeException('get_result failed: ' . $stmt->error);
        }
        $counts = [];
        foreach ($result->fetch_all(MYSQLI_ASSOC) as $row) {
            $year = $row['year'] ?? null;
            $copies = $row['copies'] ?? null;
            if (is_int($year) && is_int($copies)) {
                $counts[$year] = $copies;
            }
        }
        $stmt->close();
        return $counts;
    }

    /**
     * @param array<int, int> $copiesByYear
     * @return array{messages: list<string>, errorCount: int}
     */
    public static function summarize(array $copiesByYear): array
    {
        $messages = [];
        $errorCount = 0;
        foreach ($copiesByYear as $year => $copies) {
            if ($copies > self::MAX_COPIES_PER_YEAR) {
                $errorCount++;
                $messages[] = 'ERROR: ibl_hist ' . $year . ': ' . $copies
                    . " rows repeat the prior season's games, points and minutes (limit "
                    . self::MAX_COPIES_PER_YEAR . '). A stale ibl_plr_snapshots phase is feeding this season.';
            } else {
                $messages[] = 'ibl_hist ' . $year . ': ' . $copies
                    . " rows repeat the prior season's games, points and minutes (within the limit of "
                    . self::MAX_COPIES_PER_YEAR . ').';
            }
        }
        return ['messages' => $messages, 'errorCount' => $errorCount];
    }
}
