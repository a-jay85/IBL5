<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\TestWith;
use PHPUnit\Framework\TestCase;
use Trading\TradePlayerContract;

/**
 * @covers \Trading\TradePlayerContract
 */
class TradePlayerContractTest extends TestCase
{
    /** @return array<string, array{?int, bool, int}> cy, contract years advanced, expected amount */
    public static function contractYearProvider(): array
    {
        return [
            'cy null' => [null, false, 10],
            'cy null, advanced' => [null, true, 10],
            'cy 0' => [0, false, 10],
            'cy 0, advanced' => [0, true, 10],
            'cy 1' => [1, false, 10],
            'cy 1, advanced' => [1, true, 20],
            'cy 2' => [2, false, 20],
            'cy 3' => [3, false, 30],
            'cy 4' => [4, false, 40],
            'cy 5' => [5, false, 50],
            'cy 5, advanced' => [5, true, 60],
            'cy 6' => [6, false, 60],
            'cy 6, advanced' => [6, true, 0],
        ];
    }

    #[DataProvider('contractYearProvider')]
    public function testAmountIsTheSalaryOfTheYearTheTradeCountsIn(?int $cy, bool $advanced, int $expected): void
    {
        $player = ['cy' => $cy, 'salary_yr1' => 10, 'salary_yr2' => 20, 'salary_yr3' => 30, 'salary_yr4' => 40, 'salary_yr5' => 50, 'salary_yr6' => 60];

        self::assertSame($expected, TradePlayerContract::amount($player, $advanced));
    }

    #[TestWith([1])]
    #[TestWith([2])]
    #[TestWith([3])]
    #[TestWith([4])]
    #[TestWith([5])]
    #[TestWith([6])]
    public function testNullSalaryCountsAsZero(int $cy): void
    {
        $player = ['cy' => $cy, 'salary_yr1' => null, 'salary_yr2' => null, 'salary_yr3' => null, 'salary_yr4' => null, 'salary_yr5' => null, 'salary_yr6' => null];

        self::assertSame(0, TradePlayerContract::amount($player, false));
    }
}
