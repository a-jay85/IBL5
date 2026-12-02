<?php

declare(strict_types=1);

namespace PHPStanRules;

/**
 * Finds DATE_FORMAT(<column>, ...) calls that sit in a WHERE or HAVING predicate.
 *
 * Pure string logic with no PHPStan or php-parser types. The caller flattens a
 * PHP concat chain into one string and puts DYNAMIC where a PHP expression stood.
 *
 * Quoted SQL text is masked first, so DATE_FORMAT inside a string literal never
 * matches. Each call whose first argument is a bare column is walked leftward at
 * paren depth 0 to the nearest clause keyword. WHERE or HAVING reports the call;
 * any other clause keyword clears it. With no keyword at all the text is a
 * fragment (a WHERE continuation split across PHP constants), and the call is
 * reported only when the word before it is AND, OR, NOT or XOR.
 *
 * The bias is toward false negatives, as in OrderBySqlShape: a column wrapped in
 * another function, a placeholder or a dynamic first argument is never reported.
 *
 * Used by BanDateFormatInWhereRule.
 */
final class DateFormatPredicateScanner
{
    public const DYNAMIC = "\x1A";
    private const DATE_FORMAT_CALL = '/\bDATE_FORMAT\s*\(/i';
    private const PREDICATE_KEYWORDS = ['WHERE', 'HAVING'];
    private const CLAUSE_KEYWORDS = ['WHERE', 'HAVING', 'SELECT', 'FROM', 'JOIN', 'ON', 'SET', 'VALUES', 'VALUE', 'GROUP', 'ORDER', 'LIMIT', 'UPDATE', 'INTO', 'UNION'];
    private const CONNECTORS = ['AND', 'OR', 'NOT', 'XOR'];
    private const NON_COLUMN_KEYWORDS = ['CURRENT_DATE', 'CURRENT_TIME', 'CURRENT_TIMESTAMP', 'LOCALTIME', 'LOCALTIMESTAMP', 'UTC_DATE', 'UTC_TIME', 'UTC_TIMESTAMP', 'NULL', 'TRUE', 'FALSE'];
    private const COLUMN_PATTERN = '/^(?:(?:`[^`]+`|[A-Za-z_][A-Za-z0-9_]*)\.)?(?:`[^`]+`|[A-Za-z_][A-Za-z0-9_]*)$/';

    /**
     * @return list<array{offset: int, column: string}>
     */
    public static function scan(string $sql): array
    {
        $masked = self::mask($sql);
        if (preg_match_all(self::DATE_FORMAT_CALL, $masked, $matches, PREG_OFFSET_CAPTURE) === 0) {
            return [];
        }

        $hits = [];
        foreach ($matches[0] as [$matched, $position]) {
            $argumentStart = $position + strlen($matched);
            $argumentEnd = self::firstArgumentEnd($masked, $argumentStart);
            if ($argumentEnd === null) {
                continue;
            }
            $argument = trim(substr($masked, $argumentStart, $argumentEnd - $argumentStart));
            if (!self::isColumnReference($argument)) {
                continue;
            }
            if (!self::isInPredicate($masked, $position)) {
                continue;
            }
            $hits[] = [
                'offset' => $position,
                'column' => trim(substr($sql, $argumentStart, $argumentEnd - $argumentStart)),
            ];
        }

        return $hits;
    }

    /**
     * Same byte length as the input. Bytes inside quotes become 'x'; the quote
     * delimiters stay. A doubled delimiter or a backslash escape stays inside.
     */
    private static function mask(string $sql): string
    {
        $length = strlen($sql);
        $masked = $sql;
        $delimiter = '';
        for ($i = 0; $i < $length; $i++) {
            $byte = $sql[$i];
            if ($delimiter === '') {
                if ($byte === "'" || $byte === '"' || $byte === '`') {
                    $delimiter = $byte;
                }
                continue;
            }
            if ($delimiter !== '`' && $byte === '\\') {
                $masked[$i] = 'x';
                if ($i + 1 < $length) {
                    $masked[$i + 1] = 'x';
                }
                $i++;
                continue;
            }
            if ($byte === $delimiter) {
                if ($delimiter !== '`' && $i + 1 < $length && $sql[$i + 1] === $delimiter) {
                    $masked[$i] = 'x';
                    $masked[$i + 1] = 'x';
                    $i++;
                    continue;
                }
                $delimiter = '';
                continue;
            }
            $masked[$i] = 'x';
        }

        return $masked;
    }

    /**
     * Offset of the byte that ends the first argument, or null when the call is unterminated.
     */
    private static function firstArgumentEnd(string $masked, int $start): ?int
    {
        $length = strlen($masked);
        $depth = 0;
        for ($i = $start; $i < $length; $i++) {
            $byte = $masked[$i];
            if ($byte === '(') {
                $depth++;
            } elseif ($byte === ')') {
                if ($depth === 0) {
                    return $i;
                }
                $depth--;
            } elseif ($byte === ',' && $depth === 0) {
                return $i;
            }
        }

        return null;
    }

    private static function isColumnReference(string $argument): bool
    {
        if (preg_match(self::COLUMN_PATTERN, $argument) !== 1) {
            return false;
        }

        return !in_array(strtoupper($argument), self::NON_COLUMN_KEYWORDS, true);
    }

    private static function isInPredicate(string $masked, int $position): bool
    {
        $keyword = self::nearestClauseKeyword($masked, $position);
        if ($keyword !== null) {
            return in_array($keyword, self::PREDICATE_KEYWORDS, true);
        }

        // Fragment mode: the text holds no clause keyword before the call.
        $i = $position - 1;
        while ($i >= 0 && (ctype_space($masked[$i]) || $masked[$i] === '(')) {
            $i--;
        }
        $end = $i;
        while ($i >= 0 && self::isWordByte($masked[$i])) {
            $i--;
        }
        if ($end === $i) {
            return false;
        }

        return in_array(strtoupper(substr($masked, $i + 1, $end - $i)), self::CONNECTORS, true);
    }

    /**
     * Walks left at paren depth 0 and returns the nearest clause keyword, uppercased.
     */
    private static function nearestClauseKeyword(string $masked, int $position): ?string
    {
        $depth = 0;
        for ($i = $position - 1; $i >= 0; $i--) {
            $byte = $masked[$i];
            if ($byte === ')') {
                $depth++;
                continue;
            }
            if ($byte === '(') {
                if ($depth > 0) {
                    $depth--;
                }
                continue;
            }
            if ($depth > 0) {
                continue;
            }
            $startsWord = (ctype_alpha($byte) || $byte === '_')
                && ($i === 0 || (!self::isWordByte($masked[$i - 1]) && $masked[$i - 1] !== '.'));
            if (!$startsWord) {
                continue;
            }
            if (preg_match('/\G\w+/', $masked, $word, 0, $i) !== 1) {
                continue;
            }
            $upper = strtoupper($word[0]);
            if (in_array($upper, self::CLAUSE_KEYWORDS, true)) {
                return $upper;
            }
        }

        return null;
    }

    private static function isWordByte(string $byte): bool
    {
        return ctype_alnum($byte) || $byte === '_';
    }
}
