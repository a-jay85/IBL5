<?php

declare(strict_types=1);

namespace Tests\FreeAgency\DemandGenerator;

use FreeAgency\DemandGenerator\DemandFormulaCalculator;
use PHPUnit\Framework\TestCase;

/**
 * Characterization tests for the commissioner's demand formula.
 *
 * Vectors are computed by hand in the plan: Juan Antonio San Epifanio gives raw 2496.
 *
 * @phpstan-import-type RatingRow from \FreeAgency\DemandGenerator\Contracts\DemandFormulaCalculatorInterface
 */
final class DemandFormulaCalculatorTest extends TestCase
{
    private DemandFormulaCalculator $calculator;

    protected function setUp(): void
    {
        $this->calculator = new DemandFormulaCalculator();
    }

    /**
     * @return RatingRow
     */
    private function sanEpifanio(): array
    {
        return [
            'r_fga' => 91, 'r_fgp' => 52, 'r_fta' => 54, 'r_ftp' => 76,
            'r_3ga' => 55, 'r_3gp' => 41, 'r_orb' => 18, 'r_drb' => 45,
            'r_ast' => 96, 'r_stl' => 69, 'r_tvr' => 67, 'r_blk' => 14,
            'oo' => 6, 'r_drive_off' => 6, 'po' => 5, 'r_trans_off' => 7,
            'od' => 5, 'dd' => 7, 'pd' => 6, 'td' => 7,
        ];
    }

    /**
     * Every rating 0 except ast 50 and oo 10: raw is exactly 92.5.
     *
     * @return RatingRow
     */
    private function smallVector(): array
    {
        return [
            'r_fga' => 0, 'r_fgp' => 0, 'r_fta' => 0, 'r_ftp' => 0,
            'r_3ga' => 0, 'r_3gp' => 0, 'r_orb' => 0, 'r_drb' => 0,
            'r_ast' => 50, 'r_stl' => 0, 'r_tvr' => 0, 'r_blk' => 0,
            'oo' => 10, 'r_drive_off' => 0, 'po' => 0, 'r_trans_off' => 0,
            'od' => 0, 'dd' => 0, 'pd' => 0, 'td' => 0,
        ];
    }

    public function testRawMatchesHandComputedSanEpifanio(): void
    {
        $this->assertSame(2496, $this->calculator->calculateRaw($this->sanEpifanio()));
    }

    public function testSanEpifanioLowStaminaIsUncapped(): void
    {
        $result = $this->calculator->calculate($this->sanEpifanio(), 15, 3);

        $this->assertSame(2496, $result['raw']);
        $this->assertSame(
            ['dem1' => 357, 'dem2' => 393, 'dem3' => 428, 'dem4' => 464, 'dem5' => 500, 'dem6' => 536],
            $result['demands']
        );
        $this->assertEqualsWithDelta(4 / 28, $result['staminaFactor'], 1e-9);
        $this->assertEqualsWithDelta(4 / 28, $this->calculator->staminaFactor(15), 1e-9);
    }

    public function testCapAtExperienceSixIs1063(): void
    {
        $result = $this->calculator->calculate($this->sanEpifanio(), 39, 6);

        $this->assertSame(1063, $result['demands']['dem1']);
    }

    public function testCapAtExperienceSevenIs1275(): void
    {
        $result = $this->calculator->calculate($this->sanEpifanio(), 39, 7);

        $this->assertSame(1275, $result['demands']['dem1']);
    }

    public function testCapAtExperienceTenIs1451(): void
    {
        $result = $this->calculator->calculate($this->sanEpifanio(), 39, 10);

        $this->assertSame(
            ['dem1' => 1451, 'dem2' => 1596, 'dem3' => 1741, 'dem4' => 1886, 'dem5' => 2031, 'dem6' => 2177],
            $result['demands']
        );
    }

    public function testStaminaAtOrAbove39GivesFactorOne(): void
    {
        $small = $this->smallVector();

        $this->assertSame(93, $this->calculator->calculate($small, 39, 0)['demands']['dem1']);
        $this->assertSame(93, $this->calculator->calculate($small, 50, 0)['demands']['dem1']);
        $this->assertSame(90, $this->calculator->calculate($small, 38, 0)['demands']['dem1']);
        $this->assertEqualsWithDelta(1.0, $this->calculator->staminaFactor(50), 1e-9);
    }

    public function testStaminaBelow11ClampsToZero(): void
    {
        $san = $this->sanEpifanio();

        $this->assertSame(
            ['dem1' => 0, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
            $this->calculator->calculate($san, 10, 3)['demands']
        );
        $this->assertEqualsWithDelta(0.0, $this->calculator->staminaFactor(10), 1e-9);
        $this->assertSame(0, $this->calculator->calculate($san, 11, 3)['demands']['dem1']);
        $this->assertSame(89, $this->calculator->calculate($san, 12, 3)['demands']['dem1']);
    }

    public function testRawRoundsHalfAwayFromZero(): void
    {
        $this->assertSame(93, $this->calculator->calculateRaw($this->smallVector()));
    }

    public function testScaleYearsRoundsHalfAwayFromZero(): void
    {
        // Mutation guard: switching the dem6 round() to PHP_ROUND_HALF_EVEN makes the last value 10, so this test fails.
        $this->assertSame(
            ['dem1' => 7, 'dem2' => 8, 'dem3' => 8, 'dem4' => 9, 'dem5' => 10, 'dem6' => 11],
            $this->calculator->scaleYears(7)
        );
    }
}
