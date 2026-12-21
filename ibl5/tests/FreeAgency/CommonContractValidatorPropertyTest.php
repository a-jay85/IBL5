<?php

declare(strict_types=1);

namespace Tests\FreeAgency;

use Eris\Generators;
use FreeAgency\CommonContractValidator;
use PHPUnit\Framework\Attributes\CoversClass;
use PHPUnit\Framework\TestCase;
use Random\Engine\Mt19937;
use Random\Randomizer;
use Tests\Support\PinnedErisSeed;

/**
 * Property tests for the contract shape rules in docs/LEAGUE_RULES.md § Contracts:
 * raises are capped at 10% of year 1 (12.5% with 3+ Bird years), no gaps,
 * no salary decrease in later years.
 */
#[CoversClass(CommonContractValidator::class)]
final class CommonContractValidatorPropertyTest extends TestCase
{
    use PinnedErisSeed;

    /**
     * @param list<int> $v six yearly amounts
     * @return array{year1: int, year2: int, year3: int, year4: int, year5: int, year6: int}
     */
    private static function toOffer(array $v): array
    {
        return ['year1' => $v[0], 'year2' => $v[1], 'year3' => $v[2], 'year4' => $v[3], 'year5' => $v[4], 'year6' => $v[5]];
    }

    /**
     * Largest whole raise allowed by the rule: 10% of year 1, or 12.5% (1/8)
     * with 3+ Bird years. Integer arithmetic, independent of ContractRules.
     */
    private static function maxRaise(int $yearOne, int $birdYears): int
    {
        return intdiv($yearOne, $birdYears >= 3 ? 8 : 10);
    }

    /**
     * Legal offer: year 1 random, each raise 0..max, then zeros.
     *
     * @return array{values: list<int>, length: int, maxRaise: int, birdYears: int}
     */
    private static function buildLegalOffer(int $seed, int $minLength = 1, int $maxLength = 6): array
    {
        $random = new Randomizer(new Mt19937($seed));
        $birdYears = $random->getInt(0, 6);
        $yearOne = $random->getInt(2, 1451);
        $length = $random->getInt($minLength, $maxLength);
        $max = self::maxRaise($yearOne, $birdYears);
        $values = [];
        $value = $yearOne;
        for ($index = 0; $index < 6; $index++) {
            if ($index >= $length) {
                $values[] = 0;
                continue;
            }
            if ($index > 0) {
                // Bias towards the boundary so max and max-0 raises are hit.
                $value += $random->getInt(0, 2) === 0 ? $max : $random->getInt(0, $max);
            }
            $values[] = $value;
        }
        return ['values' => $values, 'length' => $length, 'maxRaise' => $max, 'birdYears' => $birdYears];
    }

    public function testLegalOfferPassesRaisesDecreasesAndGaps(): void
    {
        $validator = new CommonContractValidator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647))
            ->then(function (int $seed) use ($validator): void {
                $built = self::buildLegalOffer($seed);
                $offer = self::toOffer($built['values']);
                self::assertTrue($validator->validateRaises($offer, $built['birdYears'])['valid'], json_encode($built, JSON_THROW_ON_ERROR));
                self::assertTrue($validator->validateSalaryDecreases($offer)['valid'], json_encode($built, JSON_THROW_ON_ERROR));
                self::assertTrue($validator->validateNoGaps($offer)['valid'], json_encode($built, JSON_THROW_ON_ERROR));
            });
    }

    public function testRaiseOneAboveMaximumFailsValidateRaises(): void
    {
        $validator = new CommonContractValidator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647))
            ->then(function (int $seed) use ($validator): void {
                $built = self::buildLegalOffer($seed, 2);
                $random = new Randomizer(new Mt19937($seed + 1));
                $index = $random->getInt(1, $built['length'] - 1);
                $values = $built['values'];
                $values[$index] = $values[$index - 1] + $built['maxRaise'] + 1;
                $offer = self::toOffer($values);
                self::assertFalse($validator->validateRaises($offer, $built['birdYears'])['valid'], json_encode([$built, $index], JSON_THROW_ON_ERROR));
            });
    }

    public function testNonzeroYearAfterZeroFailsValidateNoGaps(): void
    {
        $validator = new CommonContractValidator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647))
            ->then(function (int $seed) use ($validator): void {
                $built = self::buildLegalOffer($seed, 1, 4);
                $random = new Randomizer(new Mt19937($seed + 1));
                $gapIndex = $random->getInt($built['length'] + 1, 5);
                $values = $built['values'];
                $values[$gapIndex] = $random->getInt(1, 1451);
                $offer = self::toOffer($values);
                self::assertFalse($validator->validateNoGaps($offer)['valid'], json_encode([$built, $gapIndex], JSON_THROW_ON_ERROR));
            });
    }

    /**
     * validateSalaryDecreases() covers years 2 to 5 by contract (see its interface).
     * FreeAgencyOfferValidator checks year 6 itself.
     */
    public function testCutBelowPreviousYearFailsValidateSalaryDecreasesForYears2To5(): void
    {
        $validator = new CommonContractValidator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647))
            ->then(function (int $seed) use ($validator): void {
                $built = self::buildLegalOffer($seed, 2);
                $lastCheckable = min($built['length'], 5);
                $random = new Randomizer(new Mt19937($seed + 1));
                $index = $random->getInt(1, $lastCheckable - 1);
                $values = $built['values'];
                $previous = $values[$index - 1];
                // Nonzero cut: between 1 and previous - 1, half the time exactly 1 below.
                $values[$index] = $random->getInt(0, 1) === 0 ? $previous - 1 : $random->getInt(1, $previous - 1);
                $offer = self::toOffer($values);
                self::assertFalse($validator->validateSalaryDecreases($offer)['valid'], json_encode([$built, $index], JSON_THROW_ON_ERROR));
            });
    }

    public function testOfferValueTotalIsSumAndYearsIsContractLength(): void
    {
        $validator = new CommonContractValidator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647))
            ->then(function (int $seed) use ($validator): void {
                $built = self::buildLegalOffer($seed);
                $value = $validator->calculateOfferValue(self::toOffer($built['values']));
                self::assertSame(array_sum($built['values']), $value['total']);
                self::assertSame($built['length'], $value['years']);
                self::assertEqualsWithDelta(array_sum($built['values']) / $built['length'], $value['averagePerYear'], 1e-9);
            });
    }
}
