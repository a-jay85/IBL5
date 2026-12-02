<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\DateFormatInWhere;

final class OccurrenceOne
{
    private const GUARDED_SELECT = "SELECT b.pid, COUNT(*) AS games FROM ibl_box_scores b WHERE b.pid = ?";
    private const MONTH_DAY_LIST = "'01-01', '01-02'";
    private const GUARDED_GROUP_BY = " GROUP BY b.pid";
    private const GUARDED_WINDOWED_PLAYER_GAMES = self::GUARDED_SELECT
        . " AND b.season_year < ? AND DATE_FORMAT(b.game_date, '%m-%d') IN ("
        . self::MONTH_DAY_LIST . ")" . self::GUARDED_GROUP_BY;

    public function recaps(): string
    {
        return "SELECT r.pid FROM ibl_recaps r WHERE r.season_year = ?"
            . " AND DATE_FORMAT(r.game_date, '%m-%d') IN (?, ?)";
    }

    public function clinches(int $year): void
    {
        $this->run("SELECT c.tid FROM ibl_clinches c WHERE c.season_year = ? AND DATE_FORMAT(c.clinch_date, '%m-%d') = ?", $year);
    }

    private function run(string $sql, int $year): void
    {
    }
}
