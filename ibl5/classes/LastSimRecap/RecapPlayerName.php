<?php

declare(strict_types=1);

namespace LastSimRecap;

/**
 * Owns the two short name forms the Recap card prints.
 */
final class RecapPlayerName
{
    private const GENERATIONAL_SUFFIX = '/^(?:Jr|Sr|I|II|III|IV|V)\.?$/i';

    /** Words that belong to the surname after them, as in "Van Exel". All ASCII, so strtolower() is enough. */
    private const SURNAME_PARTICLES = [
        'van', 'von', 'der', 'den', 'de', 'del', 'della', 'di', 'da', 'dos', 'la', 'san', 'santa', 'st', 'st.',
    ];

    /**
     * "Kevin Porter Jr" → "K. Porter Jr", "Nick Van Exel" → "N. Van Exel".
     * Middle names are dropped. A trailing "(I)" tag is dropped. One word is returned as is.
     */
    public static function shorten(string $full): string
    {
        $trim = trim($full);
        $base = preg_replace('/\s+\([^()]*\)$/', '', $trim) ?? $trim;
        $parts = preg_split('/\s+/', $base);
        if ($parts === false || count($parts) < 2) {
            return $base;
        }

        // Index 0 is the first name, so the surname never starts before index 1.
        $start = count($parts) - 1;
        if ($start > 1 && preg_match(self::GENERATIONAL_SUFFIX, $parts[$start]) === 1) {
            $start--;
        }
        while ($start > 1 && in_array(strtolower($parts[$start - 1]), self::SURNAME_PARTICLES, true)) {
            $start--;
        }

        return mb_strtoupper(mb_substr($parts[0], 0, 1)) . '. ' . implode(' ', array_slice($parts, $start));
    }

    /**
     * Starter label for a name that shorten() returned: everything after the initial.
     */
    public static function label(string $short): string
    {
        $space = strpos($short, ' ');

        return $space === false ? $short : substr($short, $space + 1);
    }
}
