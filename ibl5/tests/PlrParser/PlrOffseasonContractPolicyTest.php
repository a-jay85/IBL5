<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\TestCase;
use PlrParser\PlrOffseasonContractPolicy;

/**
 * @phpstan-import-type ExportPlayer from PlrOffseasonContractPolicy
 *
 * @covers \PlrParser\PlrOffseasonContractPolicy
 */
final class PlrOffseasonContractPolicyTest extends TestCase
{
    private const PID = 4100;

    /**
     * @param array<string, int> $overrides
     * @return ExportPlayer
     */
    private static function player(array $overrides = []): array
    {
        return [
            'pid' => $overrides['pid'] ?? self::PID,
            'name' => 'Test Player',
            'teamid' => $overrides['teamid'] ?? 5,
            'bird' => $overrides['bird'] ?? 2,
            'cy' => $overrides['cy'] ?? 0,
            'cyt' => $overrides['cyt'] ?? 0,
            'salary_yr1' => $overrides['salary_yr1'] ?? 0,
            'salary_yr2' => $overrides['salary_yr2'] ?? 0,
            'salary_yr3' => $overrides['salary_yr3'] ?? 0,
            'salary_yr4' => $overrides['salary_yr4'] ?? 0,
            'salary_yr5' => $overrides['salary_yr5'] ?? 0,
            'salary_yr6' => $overrides['salary_yr6'] ?? 0,
            'fa_signing_flag' => $overrides['fa_signing_flag'] ?? 0,
            'exp' => $overrides['exp'] ?? 4,
            'draftround' => $overrides['draftround'] ?? 0,
            'draftpickno' => $overrides['draftpickno'] ?? 0,
        ];
    }

    /**
     * @param array<string, int> $overrides
     * @return array{player: ExportPlayer, released: bool, warnings: list<string>}
     */
    private static function applyOne(array $overrides): array
    {
        $result = PlrOffseasonContractPolicy::apply([self::PID => self::player($overrides)]);

        return [
            'player' => $result['players'][self::PID],
            'released' => isset($result['releasePids'][self::PID]),
            'warnings' => $result['warnings'],
        ];
    }

    /**
     * @param ExportPlayer $player
     * @return list<int>
     */
    private static function salaries(array $player): array
    {
        return [
            $player['salary_yr1'], $player['salary_yr2'], $player['salary_yr3'],
            $player['salary_yr4'], $player['salary_yr5'], $player['salary_yr6'],
        ];
    }

    public function testAdvancesNewSigningFromYearZeroToOne(): void
    {
        $result = self::applyOne(['cy' => 0, 'cyt' => 2, 'salary_yr1' => 500, 'salary_yr2' => 550]);

        self::assertSame(1, $result['player']['cy']);
        self::assertSame(2, $result['player']['cyt']);
        self::assertSame([500, 550, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertFalse($result['released']);
    }

    public function testAdvancesMidContractVeteran(): void
    {
        $result = self::applyOne(['cy' => 2, 'cyt' => 4, 'salary_yr1' => 300, 'salary_yr2' => 320, 'salary_yr3' => 340, 'salary_yr4' => 360]);

        self::assertSame(3, $result['player']['cy']);
        self::assertFalse($result['released']);
    }

    public function testAdvancesIntoFinalContractYear(): void
    {
        $result = self::applyOne([
            'cy' => 5, 'cyt' => 6,
            'salary_yr1' => 100, 'salary_yr2' => 110, 'salary_yr3' => 120,
            'salary_yr4' => 130, 'salary_yr5' => 140, 'salary_yr6' => 150,
        ]);

        self::assertSame(6, $result['player']['cy']);
        self::assertSame(150, $result['player']['salary_yr6']);
        self::assertFalse($result['released']);
    }

    public function testTreatsContractYearSixAsExpired(): void
    {
        $result = self::applyOne([
            'cy' => 6, 'cyt' => 6,
            'salary_yr1' => 100, 'salary_yr2' => 110, 'salary_yr3' => 120,
            'salary_yr4' => 130, 'salary_yr5' => 140, 'salary_yr6' => 150,
        ]);

        self::assertSame(0, $result['player']['cy']);
        self::assertSame(0, $result['player']['cyt']);
        self::assertSame([0, 0, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertTrue($result['released']);
    }

    public function testTreatsZeroNextSalaryAsExpired(): void
    {
        $result = self::applyOne(['cy' => 2, 'cyt' => 2, 'salary_yr1' => 300, 'salary_yr2' => 320]);

        self::assertSame(0, $result['player']['cy']);
        self::assertSame([0, 0, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertSame(5, $result['player']['teamid']);
        self::assertSame(2, $result['player']['bird']);
    }

    public function testVeteranWritesSigningFlagZero(): void
    {
        $result = self::applyOne(['cy' => 0, 'cyt' => 1, 'salary_yr1' => 400, 'fa_signing_flag' => 1]);

        self::assertSame(1, $result['player']['cy']);
        self::assertSame(0, $result['player']['fa_signing_flag']);
    }

    public function testReleasesExpiredVeteranOnTeam(): void
    {
        $result = PlrOffseasonContractPolicy::apply([
            self::PID => self::player(['teamid' => 5, 'cy' => 1, 'cyt' => 1, 'salary_yr1' => 300]),
            self::PID + 1 => self::player(['pid' => self::PID + 1, 'teamid' => 5, 'cy' => 1, 'cyt' => 2, 'salary_yr1' => 300, 'salary_yr2' => 310]),
        ]);

        self::assertSame([self::PID => true], $result['releasePids']);
    }

    public function testDoesNotReleaseRookieWithZeroSalary(): void
    {
        $result = self::applyOne(['exp' => 0, 'teamid' => 5]);

        self::assertFalse($result['released']);
        self::assertSame(0, $result['player']['cy']);
        self::assertSame([], $result['warnings']);
    }

    public function testDoesNotReleaseTidZeroVeteran(): void
    {
        $result = self::applyOne(['teamid' => 0, 'cy' => 1, 'cyt' => 1, 'salary_yr1' => 300]);

        self::assertFalse($result['released']);
        self::assertSame([0, 0, 0, 0, 0, 0], self::salaries($result['player']));
    }

    public function testFillsRoundOneRookieScale(): void
    {
        $first = self::applyOne(['exp' => 0, 'bird' => 0, 'draftround' => 1, 'draftpickno' => 1]);
        $last = self::applyOne(['exp' => 0, 'bird' => 0, 'draftround' => 1, 'draftpickno' => 28]);

        self::assertSame([321, 345, 369, 0, 0, 0], self::salaries($first['player']));
        self::assertSame([64, 69, 74, 0, 0, 0], self::salaries($last['player']));
        self::assertSame(1, $first['player']['cy']);
        self::assertSame(3, $first['player']['cyt']);
        self::assertSame(1, $first['player']['fa_signing_flag']);
        self::assertSame(0, $first['player']['bird']);
        self::assertFalse($first['released']);
    }

    public function testFillsRoundTwoRookieScale(): void
    {
        $result = self::applyOne(['exp' => 0, 'draftround' => 2, 'draftpickno' => 17]);

        self::assertSame([35, 51, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertSame(1, $result['player']['cy']);
        self::assertSame(2, $result['player']['cyt']);
        self::assertSame(1, $result['player']['fa_signing_flag']);
    }

    public function testKeepsNonZeroRookieSalary(): void
    {
        $drafted = self::applyOne(['exp' => 0, 'draftround' => 1, 'draftpickno' => 4, 'cy' => 0, 'cyt' => 1, 'salary_yr1' => 400]);
        $undrafted = self::applyOne(['exp' => 0, 'draftround' => 0, 'cy' => 0, 'cyt' => 1, 'salary_yr1' => 300, 'fa_signing_flag' => 1]);

        self::assertSame([400, 0, 0, 0, 0, 0], self::salaries($drafted['player']));
        self::assertSame(1, $drafted['player']['cy']);
        self::assertSame(1, $drafted['player']['fa_signing_flag']);
        self::assertSame([300, 0, 0, 0, 0, 0], self::salaries($undrafted['player']));
        self::assertSame(1, $undrafted['player']['cy']);
        self::assertSame(0, $undrafted['player']['fa_signing_flag']);
    }

    public function testPickOutsideScaleGetsZerosAndWarning(): void
    {
        $result = self::applyOne(['exp' => 0, 'draftround' => 1, 'draftpickno' => 29]);

        self::assertSame([0, 0, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertSame(0, $result['player']['cy']);
        self::assertSame(
            ['WARNING: pid ' . self::PID . ' (Test Player) round 1 pick 29 has no JSB rookie pay entry; contract left at zero'],
            $result['warnings'],
        );
    }

    public function testUndraftedRookieGetsZerosWithoutWarning(): void
    {
        $result = self::applyOne(['exp' => 0, 'draftround' => 0, 'draftpickno' => 0]);

        self::assertSame([0, 0, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertSame(0, $result['player']['cy']);
        self::assertSame(0, $result['player']['fa_signing_flag']);
        self::assertSame([], $result['warnings']);
    }
}
