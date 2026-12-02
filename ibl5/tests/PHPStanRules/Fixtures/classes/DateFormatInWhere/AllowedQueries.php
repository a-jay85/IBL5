<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\DateFormatInWhere;

final class AllowedQueries
{
    private const TRANSACTION_DATE_SQL = "STR_TO_DATE(CONCAT(CASE WHEN t.transaction_month >= 9 THEN t.season_year - 1 ELSE t.season_year END, '-', t.transaction_month, '-', t.transaction_day), '%Y-%c-%e')";

    public function shapes(string $dateExpr, string $col): void
    {
        $this->q("INSERT INTO ibl_api_rate_limits (api_key_hash, window_start, request_count) VALUES (?, DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:00'), 1)");
        $this->q("SELECT request_count FROM ibl_api_rate_limits WHERE api_key_hash = ? AND window_start = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:00')");
        $this->q("SELECT DATE_FORMAT(DATE_ADD(" . $dateExpr . ", INTERVAL t.injury_games_missed DAY), '%Y-%m-%d') AS return_date FROM ibl_t t WHERE t.pid = ?");
        $this->q("SELECT DATE_FORMAT(t.d, '%Y') AS y FROM ibl_t t WHERE t.id = ?");
        $this->q("SELECT (SELECT MAX(u.x) FROM ibl_u u WHERE u.k = t.k) AS m, DATE_FORMAT(t.d, '%Y') AS y FROM ibl_t t");
        $this->q("SELECT t.id FROM ibl_t t WHERE t.id IN (1) ORDER BY DATE_FORMAT(t.d, '%m')");
        $this->q("SELECT COUNT(*) FROM ibl_t t GROUP BY DATE_FORMAT(t.d, '%Y')");
        $this->q("SELECT * FROM ibl_t t JOIN ibl_u u ON DATE_FORMAT(u.d, '%Y') = t.y");
        $this->q("SELECT * FROM ibl_t t WHERE DATE_FORMAT(" . $col . ", '%m') = ?");
        $this->q("SELECT * FROM ibl_t t WHERE DATE_FORMAT({$col}, '%m') = ?");
        $this->q("SELECT * FROM ibl_t t WHERE DATE_FORMAT(?, '%m') = t.m");
        $this->q("SELECT * FROM ibl_t t WHERE t.m = DATE_FORMAT('2024-01-01', '%m')");
        $this->q("SELECT * FROM ibl_t t WHERE t.d >= DATE_FORMAT(CURRENT_DATE, '%Y-01-01')");
        $this->q("SELECT * FROM ibl_t t WHERE t.date_format_code = ? AND my_date_format(t.d) = ? AND DATE_FORMATTED(t.d) = ?");
        $this->q("SELECT * FROM ibl_t t WHERE t.note = 'DATE_FORMAT(t.d, x)'");
        $this->q(", DATE_FORMAT(t.d, '%Y') AS y");
        $this->q("Use DATE_FORMAT(t.d) only in SELECT lists");
        $this->q(" AND " . self::TRANSACTION_DATE_SQL . " BETWEEN ? AND ?");
    }

    private function q(string $sql): void
    {
    }
}
