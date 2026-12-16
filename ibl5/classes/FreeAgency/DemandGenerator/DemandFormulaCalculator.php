<?php

declare(strict_types=1);

namespace FreeAgency\DemandGenerator;

use FreeAgency\DemandGenerator\Contracts\DemandFormulaCalculatorInterface;
use League\ContractRules;

/**
 * The commissioner's spreadsheet demand formula, in integer arithmetic.
 *
 * Every step stays an integer until one final division, so an exact half stays
 * exact and PHP round() (half away from zero) matches Excel ROUND.
 *
 * @see DemandFormulaCalculatorInterface
 *
 * @phpstan-import-type RatingRow from DemandFormulaCalculatorInterface
 * @phpstan-import-type YearDemands from DemandFormulaCalculatorInterface
 */
final class DemandFormulaCalculator implements DemandFormulaCalculatorInterface
{
    /**
     * @see DemandFormulaCalculatorInterface::calculateRaw()
     *
     * @param RatingRow $ratings
     */
    public function calculateRaw(array $ratings): int
    {
        $shooting = 2 * $ratings['r_fga'] * $ratings['r_fgp'] + $ratings['r_fta'] * $ratings['r_ftp']
            + $ratings['r_3ga'] * $ratings['r_3gp'] + $ratings['r_ast'] ** 2;
        $offense = $ratings['oo'] + $ratings['r_drive_off'] + $ratings['po'] + $ratings['r_trans_off'];
        $defense = $ratings['od'] + $ratings['dd'] + $ratings['pd'] + $ratings['td'];
        $squares = $ratings['r_orb'] ** 2 + $ratings['r_drb'] ** 2 + $ratings['r_stl'] ** 2
            + $ratings['r_tvr'] ** 2 + $ratings['r_blk'] ** 2;

        // 4 * inner = 4*shooting*offense + defense*squares (exact integer); raw = ROUND(37 * inner / 10000)
        $fourInner = 4 * $shooting * $offense + $defense * $squares;

        return (int) round(37 * $fourInner / 40000);
    }

    /**
     * Stamina minus 11, clamped to 0 through 28.
     */
    private function staminaSteps(int $stamina): int
    {
        return max(0, min($stamina - 11, 28));
    }

    /**
     * @see DemandFormulaCalculatorInterface::staminaFactor()
     */
    public function staminaFactor(int $stamina): float
    {
        return $this->staminaSteps($stamina) / 28;
    }

    /**
     * @see DemandFormulaCalculatorInterface::calculateFirstYear()
     */
    public function calculateFirstYear(int $raw, int $stamina, int $experience): int
    {
        $cap = ContractRules::getMaxContractSalary($experience);

        return (int) round(min($raw * $this->staminaSteps($stamina) / 28, $cap));
    }

    /**
     * demN = ROUND(dem1 * (1 + 0.1 * (N - 1))) = ROUND(dem1 * (9 + N) / 10).
     *
     * @see DemandFormulaCalculatorInterface::scaleYears()
     *
     * @return YearDemands
     */
    public function scaleYears(int $dem1): array
    {
        return [
            'dem1' => $dem1,
            'dem2' => (int) round($dem1 * 11 / 10),
            'dem3' => (int) round($dem1 * 12 / 10),
            'dem4' => (int) round($dem1 * 13 / 10),
            'dem5' => (int) round($dem1 * 14 / 10),
            'dem6' => (int) round($dem1 * 15 / 10),
        ];
    }

    /**
     * @see DemandFormulaCalculatorInterface::calculate()
     *
     * @param RatingRow $ratings
     * @return array{raw: int, staminaFactor: float, demands: YearDemands}
     */
    public function calculate(array $ratings, int $stamina, int $experience): array
    {
        $raw = $this->calculateRaw($ratings);

        return [
            'raw' => $raw,
            'staminaFactor' => $this->staminaFactor($stamina),
            'demands' => $this->scaleYears($this->calculateFirstYear($raw, $stamina, $experience)),
        ];
    }
}
