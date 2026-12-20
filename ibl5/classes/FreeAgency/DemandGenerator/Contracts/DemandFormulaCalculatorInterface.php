<?php

declare(strict_types=1);

namespace FreeAgency\DemandGenerator\Contracts;

/**
 * Computes a free agent's day-1 contract demands from ratings, stamina and experience.
 *
 * @phpstan-type RatingRow array{r_fga: int, r_fgp: int, r_fta: int, r_ftp: int, r_3ga: int, r_3gp: int,
 *   r_orb: int, r_drb: int, r_ast: int, r_stl: int, r_tvr: int, r_blk: int, oo: int, r_drive_off: int,
 *   po: int, r_trans_off: int, od: int, dd: int, pd: int, td: int}
 * @phpstan-type YearDemands array{dem1: int, dem2: int, dem3: int, dem4: int, dem5: int, dem6: int}
 */
interface DemandFormulaCalculatorInterface
{
    /**
     * Raw value from the ratings, before the stamina factor and the cap.
     *
     * @param RatingRow $ratings
     */
    public function calculateRaw(array $ratings): int;

    /**
     * Stamina factor from 0.0 to 1.0. Stamina 11 or lower gives 0.0, stamina 39 or higher gives 1.0.
     */
    public function staminaFactor(int $stamina): float;

    /**
     * First-year demand: raw times the stamina factor, capped by the experience-based max contract.
     */
    public function calculateFirstYear(int $raw, int $stamina, int $experience): int;

    /**
     * Years 2 to 6 rise 10% of the first year each.
     *
     * @return YearDemands
     */
    public function scaleYears(int $dem1): array;

    /**
     * @param RatingRow $ratings
     * @return array{raw: int, staminaFactor: float, demands: YearDemands}
     */
    public function calculate(array $ratings, int $stamina, int $experience): array;
}
