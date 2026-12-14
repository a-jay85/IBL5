<?php

declare(strict_types=1);

namespace PlrParser;

/**
 * Constants for a drafted rookie's .plr record: the stat line the JSB editor's
 * "Calculate Stats" is run against, and the fixed attributes a new record carries.
 *
 * PEAK_AGE_OFFSET, CLUTCH, CONSISTENCY and PF_PER_1000_MIN are the medians of the
 * existing player population (rounded to integers).
 */
final class PlrRookieDefaults
{
    public const GAMES = 82;
    public const AVG_MIN = 34;
    /** Lowest AvgMin at which the editor's minutes-per-game factor is 1 (no scaling). */
    public const MIN_AVG_MIN = 24;
    public const MAX_AVG_MIN = 48;

    public const PEAK_AGE_OFFSET = 6;
    public const CLUTCH = 2;
    public const CONSISTENCY = 2;
    /** Personal fouls per 1000 minutes (median 74.4588). */
    public const PF_PER_1000_MIN = 74;

    public const FALLBACK_HEIGHT_IN = 72;
    public const FALLBACK_WEIGHT_LB = 188;

    private function __construct()
    {
    }
}
