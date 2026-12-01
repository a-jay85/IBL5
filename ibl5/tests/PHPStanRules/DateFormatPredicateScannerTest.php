<?php

declare(strict_types=1);

namespace Tests\PHPStanRules;

use PHPStanRules\DateFormatPredicateScanner;
use PHPUnit\Framework\TestCase;

final class DateFormatPredicateScannerTest extends TestCase
{
    public function testFlagsColumnAfterWhereOrHaving(): void
    {
        self::assertSame(['t.d'], self::columns("SELECT * FROM t WHERE DATE_FORMAT(t.d, '%m') = ?"));
        self::assertSame(['t.d'], self::columns("SELECT t.k FROM t GROUP BY t.k, t.d HAVING DATE_FORMAT(t.d, '%Y') = ?"));
        self::assertOffsetsAtFirstCall("SELECT * FROM t WHERE DATE_FORMAT(t.d, '%m') = ?");
    }

    public function testFlagsFragmentAfterConnector(): void
    {
        $dynamic = DateFormatPredicateScanner::DYNAMIC;

        self::assertSame(['b.game_date'], self::columns(" AND DATE_FORMAT(b.game_date, '%m-%d') IN ("));
        self::assertSame(['t.d'], self::columns($dynamic . " OR (DATE_FORMAT(t.d, '%Y') = ?)"));
        self::assertSame(['t.d'], self::columns(" NOT DATE_FORMAT(t.d, '%Y') = ?"));
        self::assertOffsetsAtFirstCall(" AND DATE_FORMAT(b.game_date, '%m-%d') IN (");
    }

    public function testIgnoresFragmentWithoutConnector(): void
    {
        $dynamic = DateFormatPredicateScanner::DYNAMIC;

        self::assertSame([], self::columns(", DATE_FORMAT(t.d, '%Y') AS y"));
        self::assertSame([], self::columns('Use DATE_FORMAT(t.d) only in SELECT lists'));
        self::assertSame([], self::columns($dynamic . ' DATE_FORMAT(t.d) = ?'));
    }

    public function testIgnoresNonColumnFirstArgument(): void
    {
        $dynamic = DateFormatPredicateScanner::DYNAMIC;
        $calls = [
            "DATE_FORMAT(NOW(), '%Y')",
            "DATE_FORMAT(?, '%Y')",
            "DATE_FORMAT('2024-01-01', '%Y')",
            "DATE_FORMAT(CURRENT_DATE, '%Y')",
            'DATE_FORMAT(' . $dynamic . ", '%Y')",
            "DATE_FORMAT(DATE_ADD(t.d, INTERVAL 1 DAY), '%Y')",
            'DATE_FORMAT(t.d',
        ];

        foreach ($calls as $call) {
            self::assertSame([], self::columns('SELECT * FROM t WHERE x = ' . $call), $call);
        }
    }

    public function testIgnoresNonPredicateClauses(): void
    {
        $queries = [
            "SELECT DATE_FORMAT(t.d, '%Y') AS y FROM t WHERE t.id = ?",
            "SELECT t.id FROM t WHERE t.id IN (1) ORDER BY DATE_FORMAT(t.d, '%m')",
            "SELECT COUNT(*) FROM t WHERE t.a = 1 GROUP BY DATE_FORMAT(t.d, '%Y')",
            "SELECT * FROM t JOIN u ON DATE_FORMAT(u.d, '%Y') = t.y",
            "UPDATE t SET t.y = DATE_FORMAT(t.d, '%Y') WHERE t.id = ?",
            "INSERT INTO t (y) VALUES (DATE_FORMAT(t.d, '%Y'))",
        ];

        foreach ($queries as $query) {
            self::assertSame([], self::columns($query), $query);
        }
    }

    public function testSkipsKeywordsInsideClosedParentheses(): void
    {
        self::assertSame(
            [],
            self::columns("SELECT (SELECT MAX(u.x) FROM u WHERE u.k = t.k) AS m, DATE_FORMAT(t.d, '%Y') AS y FROM t"),
        );
    }

    public function testFlagsSubqueryWhereAndParenthesizedPredicate(): void
    {
        self::assertSame(
            ['u.d'],
            self::columns("SELECT id FROM t WHERE id IN (SELECT u.id FROM u WHERE DATE_FORMAT(u.d, '%Y') = ?)"),
        );
        self::assertSame(['t.d'], self::columns("SELECT * FROM t WHERE (DATE_FORMAT(t.d, '%m') = ?)"));
        self::assertSame(
            ['t.d'],
            self::columns("SELECT * FROM t WHERE t.id IN (SELECT u.id FROM u) AND DATE_FORMAT(t.d, '%m') = ?"),
        );
    }

    public function testIgnoresDateFormatInsideQuotedText(): void
    {
        $queries = [
            "SELECT * FROM t WHERE t.note = 'DATE_FORMAT(t.d, x)'",
            'SELECT * FROM t WHERE t.note = "DATE_FORMAT(t.d)"',
            "SELECT * FROM t WHERE t.note = 'it\\'s DATE_FORMAT(t.d)'",
        ];

        foreach ($queries as $query) {
            self::assertSame([], self::columns($query), $query);
        }
        self::assertSame(
            ['t.g'],
            self::columns("SELECT * FROM t WHERE t.note = 'it''s' AND DATE_FORMAT(t.g, '%Y,%m') = ?"),
        );
    }

    public function testIgnoresNearMissIdentifiers(): void
    {
        $queries = [
            'SELECT * FROM t WHERE my_date_format(t.d) = ?',
            'SELECT * FROM t WHERE DATE_FORMATTED(t.d) = ?',
            'SELECT * FROM t WHERE t.date_format_code = ?',
        ];

        foreach ($queries as $query) {
            self::assertSame([], self::columns($query), $query);
        }
    }

    public function testReportsEachOccurrenceAndColumnAsWritten(): void
    {
        self::assertSame(
            ['t.d', 't.e'],
            self::columns("SELECT * FROM t WHERE DATE_FORMAT(t.d, '%Y') = ? AND DATE_FORMAT(t.e, '%m') = ?"),
        );
        self::assertSame(
            ['`game_date`'],
            self::columns("select * from t where date_format(`game_date`, '%m') = ?"),
        );
        self::assertSame(
            ['`t`.`d`'],
            self::columns("SELECT * FROM t WHERE DATE_FORMAT(  `t`.`d`  , '%m') = ?"),
        );
    }

    /**
     * @return list<string>
     */
    private static function columns(string $sql): array
    {
        return array_column(DateFormatPredicateScanner::scan($sql), 'column');
    }

    private static function assertOffsetsAtFirstCall(string $sql): void
    {
        $hits = DateFormatPredicateScanner::scan($sql);

        self::assertNotSame([], $hits);
        self::assertSame(stripos($sql, 'DATE_FORMAT'), $hits[0]['offset']);
    }
}
