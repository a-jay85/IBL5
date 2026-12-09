<?php

declare(strict_types=1);

namespace JsbParser;

/**
 * Which export the admin asked for on scripts/jsbExport.php.
 *
 * Standard is the in-season export. Offseason also writes new rookie rows, moves
 * free-agency signings and releases, and writes a pre-camp .lge.
 */
enum JsbExportMode: string
{
    case Standard = 'standard';
    case Offseason = 'offseason';

    /**
     * @param mixed $raw the raw `mode` POST value; null (no such field) means Standard
     * @throws \InvalidArgumentException when the value is not exactly a known mode
     */
    public static function fromPost(mixed $raw): self
    {
        if ($raw === null) {
            return self::Standard;
        }

        $mode = is_string($raw) ? self::tryFrom($raw) : null;
        if ($mode === null) {
            throw new \InvalidArgumentException('Unknown export mode');
        }

        return $mode;
    }
}
