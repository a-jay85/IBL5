<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\DateFormatInWhere;

final class FlaggedVariants
{
    /** @return list<string> */
    public function variants(string $month): array
    {
        $having = "SELECT t.tid FROM ibl_t t GROUP BY t.tid, t.d HAVING DATE_FORMAT(t.d, '%Y') = ?";
        $lower = "select * from ibl_t where date_format(`game_date`, '%m') = ?";
        $paren = "SELECT * FROM ibl_t t WHERE (t.a = 1 OR DATE_FORMAT(t.d, '%m') = ?)";
        $sub = "SELECT id FROM ibl_t WHERE id IN (SELECT u.id FROM ibl_u u WHERE DATE_FORMAT(u.d, '%Y') = ?)";
        $interp = "SELECT * FROM ibl_t t WHERE DATE_FORMAT(t.d, '%m') = '{$month}'";
        $sql = "SELECT * FROM ibl_t t WHERE t.a = 1";
        $sql .= " AND DATE_FORMAT(t.d, '%Y') = ?";
        $twice = "SELECT * FROM ibl_t t WHERE DATE_FORMAT(t.d, '%Y') = ? AND DATE_FORMAT(t.e, '%m') = ?";
        $multi = "SELECT * FROM ibl_t t
            WHERE t.a = 1
            AND DATE_FORMAT(t.d, '%Y') = ?";
        $nested = "SELECT * FROM ibl_t t WHERE t.a = ?" . (" AND t.b = ?" . " AND DATE_FORMAT(t.f, '%Y') = ?");
        $quoted = "SELECT * FROM ibl_t t WHERE t.note = 'it''s' AND DATE_FORMAT(t.g, '%Y,%m') = ?";
        return [$having, $lower, $paren, $sub, $interp, $sql, $twice, $multi, $nested, $quoted];
    }
}
