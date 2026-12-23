<?php

declare(strict_types=1);

namespace Updater;
use Season\Season;


/**
 * SeasonPhaseHelper - Season phase logic utilities
 * 
 * Determines months and settings based on the current season phase.
 */
class SeasonPhaseHelper
{
    /**
     * Get the starting month for a given season phase
     */
    public static function getMonthForPhase(string $phase): int
    {
        if ($phase === "HEAT") {
            return Season::IBL_HEAT_MONTH;
        }
        if ($phase === "Preseason") {
            return Season::IBL_PRESEASON_MONTH;
        }
        return Season::IBL_REGULAR_SEASON_STARTING_MONTH;
    }

    /**
     * First and last game date that count toward the current standings.
     *
     * DateParser and Boxscore stamp every Olympics game in August of the ending
     * year, so the Olympics window is that month in every phase.
     *
     * @return array{0: string, 1: string}
     */
    public static function getGameDateWindow(string $phase, int $beginningYear, int $endingYear, bool $isOlympics): array
    {
        if ($isOlympics) {
            $month = sprintf('%02d', Season::IBL_OLYMPICS_MONTH);
            return ["{$endingYear}-{$month}-01", "{$endingYear}-{$month}-31"];
        }

        $month = self::getMonthForPhase($phase);
        return ["{$beginningYear}-{$month}-01", "{$endingYear}-05-30"];
    }
}
