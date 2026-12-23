<?php

declare(strict_types=1);

namespace Trading;

/**
 * TradePlayerContract - The contract amount a trade counts for one player
 *
 * The offer form, the dead-offer check and the Accept guard (in SQL) must agree:
 * a player whose amount is zero cannot be traded.
 */
final class TradePlayerContract
{
    /**
     * @param array{cy: ?int, salary_yr1: ?int, salary_yr2: ?int, salary_yr3: ?int, salary_yr4: ?int, salary_yr5: ?int, salary_yr6: ?int, ...} $player
     * @param bool $contractYearsAdvanced True when the trade counts in next season
     */
    public static function amount(array $player, bool $contractYearsAdvanced): int
    {
        $year = $player['cy'] ?? 0;
        if ($contractYearsAdvanced) {
            $year++;
        }

        return match (max($year, 1)) {
            1 => $player['salary_yr1'] ?? 0,
            2 => $player['salary_yr2'] ?? 0,
            3 => $player['salary_yr3'] ?? 0,
            4 => $player['salary_yr4'] ?? 0,
            5 => $player['salary_yr5'] ?? 0,
            6 => $player['salary_yr6'] ?? 0,
            default => 0,
        };
    }
}
