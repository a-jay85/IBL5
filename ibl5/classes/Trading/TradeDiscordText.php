<?php

declare(strict_types=1);

namespace Trading;

/**
 * TradeDiscordText - Shortens trade text to fit one Discord message
 */
final class TradeDiscordText
{
    /** Discord refuses over 2,000; the gap leaves room for text the caller adds. */
    public const LIMIT = 1900;

    /**
     * Join the parts, dropping whole trailing parts when the text is over LIMIT.
     *
     * @param list<string> $parts
     */
    public static function fit(array $parts, string $separator): string
    {
        $text = implode($separator, $parts);
        if (self::length($text) <= self::LIMIT) {
            return $text;
        }

        $total = count($parts);
        for ($kept = $total - 1; $kept > 0; $kept--) {
            $text = implode($separator, array_slice($parts, 0, $kept)) . $separator . 'and ' . ($total - $kept) . ' more';
            if (self::length($text) <= self::LIMIT) {
                return $text;
            }
        }

        $ending = '…' . ($total > 1 ? $separator . 'and ' . ($total - 1) . ' more' : '');

        return self::cut($parts[0] ?? '', self::LIMIT - self::length($ending)) . $ending;
    }

    /** UTF-16 units, so an emoji counts as 2. */
    private static function length(string $text): int
    {
        return intdiv(strlen((string) mb_convert_encoding($text, 'UTF-16LE', 'UTF-8')), 2);
    }

    private static function cut(string $text, int $max): string
    {
        $kept = '';
        $used = 0;
        foreach (mb_str_split($text, 1, 'UTF-8') as $character) {
            $used += self::length($character);
            if ($used > $max) {
                break;
            }
            $kept .= $character;
        }

        return $kept;
    }
}
