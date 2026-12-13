<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\Attributes\DataProvider;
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
            'ordinal' => $overrides['ordinal'] ?? 1,
            'droptime' => $overrides['droptime'] ?? 0,
        ];
    }

    /**
     * @param array<string, int> $overrides
     * @return array{player: ExportPlayer, released: bool, warnings: list<string>}
     */
    private static function applyOne(array $overrides): array
    {
        $result = PlrOffseasonContractPolicy::apply([self::PID => self::player($overrides)], 0);

        return [
            'player' => $result['players'][self::PID],
            'released' => ($result['releasePids'][self::PID] ?? false) === true,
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
        ], 0);

        self::assertSame([self::PID => true], $result['releasePids']);
        self::assertSame(2, $result['players'][self::PID + 1]['cy']);
    }

    public function testKeepsGoingAfterASiteRelease(): void
    {
        $result = PlrOffseasonContractPolicy::apply([
            self::PID => self::player(['teamid' => 5, 'ordinal' => 1000, 'droptime' => 1700000000]),
            self::PID + 1 => self::player(['pid' => self::PID + 1, 'cy' => 1, 'cyt' => 2, 'salary_yr1' => 300, 'salary_yr2' => 310]),
        ], 0);

        self::assertSame([self::PID => true], $result['releasePids']);
        self::assertSame(2, $result['players'][self::PID + 1]['cy']);
    }

    /**
     * @return array<string, array{int}>
     */
    public static function teamEdgeProvider(): array
    {
        return ['first team' => [1], 'last team' => [32]];
    }

    #[DataProvider('teamEdgeProvider')]
    public function testReleasesExpiredVeteranOnEdgeTeams(int $teamid): void
    {
        $result = self::applyOne(['teamid' => $teamid, 'cy' => 1, 'cyt' => 1, 'salary_yr1' => 300]);

        self::assertTrue($result['released']);
    }

    #[DataProvider('teamEdgeProvider')]
    public function testSiteReleaseOnEdgeTeamsHasNoWarning(int $teamid): void
    {
        $result = self::applyOne(['teamid' => $teamid, 'ordinal' => 1000, 'droptime' => 1700000000]);

        self::assertTrue($result['released']);
        self::assertSame([], $result['warnings']);
    }

    public function testSetsContractTotalToYearOneWhenOnlyYearOneIsPaid(): void
    {
        $result = self::applyOne(['cy' => 0, 'cyt' => 3, 'salary_yr1' => 500]);

        self::assertSame(1, $result['player']['cyt']);
        self::assertSame(1, $result['player']['cy']);
    }

    public function testSetsContractTotalToYearFive(): void
    {
        $result = self::applyOne([
            'cy' => 4, 'cyt' => 0,
            'salary_yr1' => 100, 'salary_yr2' => 110, 'salary_yr3' => 120,
            'salary_yr4' => 130, 'salary_yr5' => 140,
        ]);

        self::assertSame(5, $result['player']['cyt']);
        self::assertSame(5, $result['player']['cy']);
        self::assertFalse($result['released']);
    }

    public function testPaidRookieInYearSixStaysInYearSix(): void
    {
        $result = self::applyOne([
            'exp' => 0, 'draftround' => 1, 'draftpickno' => 4, 'cy' => 6, 'cyt' => 6,
            'salary_yr1' => 100, 'salary_yr2' => 110, 'salary_yr3' => 120,
            'salary_yr4' => 130, 'salary_yr5' => 140, 'salary_yr6' => 150,
        ]);

        self::assertSame(6, $result['player']['cy']);
    }

    public function testPaidRookieAdvancesIntoYearSix(): void
    {
        $result = self::applyOne([
            'exp' => 0, 'draftround' => 1, 'draftpickno' => 4, 'cy' => 5, 'cyt' => 6,
            'salary_yr1' => 100, 'salary_yr2' => 110, 'salary_yr3' => 120,
            'salary_yr4' => 130, 'salary_yr5' => 140, 'salary_yr6' => 150,
        ]);

        self::assertSame(6, $result['player']['cy']);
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
        self::assertSame([], $first['warnings']);
        self::assertSame([], $last['warnings']);
    }

    public function testFillsRoundTwoRookieScale(): void
    {
        $result = self::applyOne(['exp' => 0, 'draftround' => 2, 'draftpickno' => 17]);

        self::assertSame([35, 51, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertSame(1, $result['player']['cy']);
        self::assertSame(2, $result['player']['cyt']);
        self::assertSame(1, $result['player']['fa_signing_flag']);
        self::assertSame([], $result['warnings']);
    }

    /**
     * @return array<string, array{int}>
     */
    public static function roundTwoEdgePickProvider(): array
    {
        return ['first pick' => [1], 'last pick' => [28]];
    }

    #[DataProvider('roundTwoEdgePickProvider')]
    public function testFillsRoundTwoRookieScaleAtEdgePicks(int $pick): void
    {
        $result = self::applyOne(['exp' => 0, 'draftround' => 2, 'draftpickno' => $pick]);

        self::assertSame([35, 51, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertSame([], $result['warnings']);
    }

    /**
     * @return array<string, array{int, int}>
     */
    public static function noPayEntryProvider(): array
    {
        return ['round two pick 29' => [2, 29], 'round three pick 5' => [3, 5]];
    }

    #[DataProvider('noPayEntryProvider')]
    public function testPickWithNoPayEntryGetsZerosAndWarning(int $round, int $pick): void
    {
        $result = self::applyOne(['exp' => 0, 'draftround' => $round, 'draftpickno' => $pick]);

        self::assertSame([0, 0, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertSame(
            ['WARNING: pid ' . self::PID . ' (Test Player) round ' . $round . ' pick ' . $pick . ' has no JSB rookie pay entry; contract left at zero'],
            $result['warnings'],
        );
    }

    public function testKeepsNonZeroRookieSalary(): void
    {
        $drafted = self::applyOne(['exp' => 0, 'draftround' => 1, 'draftpickno' => 4, 'cy' => 0, 'cyt' => 1, 'salary_yr1' => 400]);
        $undrafted = self::applyOne(['exp' => 0, 'draftround' => 0, 'cy' => 0, 'cyt' => 1, 'salary_yr1' => 300, 'fa_signing_flag' => 1]);

        self::assertSame([400, 0, 0, 0, 0, 0], self::salaries($drafted['player']));
        self::assertSame(1, $drafted['player']['cy']);
        self::assertSame(1, $drafted['player']['fa_signing_flag']);
        self::assertSame(0, $drafted['player']['bird']);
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

    public function testPreviousTeamIsMinusOneForExpiringBaseContract(): void
    {
        self::assertSame(-1, PlrOffseasonContractPolicy::previousTeamIndex(3, 3, 5, 130));
        self::assertSame(-1, PlrOffseasonContractPolicy::previousTeamIndex(4, 3, 5, 130));
    }

    public function testPreviousTeamIsSnapshotTeamIndex(): void
    {
        self::assertSame(4, PlrOffseasonContractPolicy::previousTeamIndex(1, 3, 5, 130));
        self::assertSame(27, PlrOffseasonContractPolicy::previousTeamIndex(1, 3, 28, 960));
    }

    public function testPreviousTeamIsMinusOneInSnapshotFreeAgentArea(): void
    {
        self::assertSame(-1, PlrOffseasonContractPolicy::previousTeamIndex(1, 3, 5, 961));
        self::assertSame(-1, PlrOffseasonContractPolicy::previousTeamIndex(1, 3, 0, 130));
    }

    public function testPreviousTeamIgnoresZeroContractTotal(): void
    {
        // JSB row: pid 183 shape, cy 6 with cyt 0 never counts as a last contract year.
        self::assertSame(4, PlrOffseasonContractPolicy::previousTeamIndex(6, 0, 5, 130));
        self::assertSame(4, PlrOffseasonContractPolicy::previousTeamIndex(0, 0, 5, 130));
    }

    public function testSetsContractTotalToLastPaidYear(): void
    {
        // JSB row: pid 1486, s03 cy 2 cyt 3 salaries 160/172/184 + option 368 -> a04 cy 3 cyt 4
        $result = self::applyOne(['exp' => 2, 'cy' => 2, 'cyt' => 3, 'salary_yr1' => 160, 'salary_yr2' => 172, 'salary_yr3' => 184, 'salary_yr4' => 368]);

        self::assertSame(3, $result['player']['cy']);
        self::assertSame(4, $result['player']['cyt']);
        self::assertSame([160, 172, 184, 368, 0, 0], self::salaries($result['player']));
        self::assertFalse($result['released']);
    }

    public function testAdvancesContractYearWhenTotalIsZero(): void
    {
        // JSB row: pid 183, s03 cy 6 cyt 0 no salary -> a04 cy 7 cyt 0
        $result = self::applyOne(['exp' => 10, 'teamid' => 0, 'cy' => 6, 'cyt' => 0]);

        self::assertSame(7, $result['player']['cy']);
        self::assertSame(0, $result['player']['cyt']);
        self::assertFalse($result['released']);
    }

    public function testClearsContractWhenYearReachesTotal(): void
    {
        $result = self::applyOne(['cy' => 3, 'cyt' => 3, 'salary_yr1' => 300, 'salary_yr2' => 310, 'salary_yr3' => 320, 'salary_yr4' => 330]);

        // salary_yr4 makes R2 set cyt 4, so the year-4 row advances; a 3-year deal clears.
        self::assertSame(4, $result['player']['cy']);

        $cleared = self::applyOne(['cy' => 3, 'cyt' => 3, 'salary_yr1' => 300, 'salary_yr2' => 310, 'salary_yr3' => 320]);
        self::assertSame(0, $cleared['player']['cy']);
        self::assertSame(0, $cleared['player']['cyt']);
        self::assertSame([0, 0, 0, 0, 0, 0], self::salaries($cleared['player']));
        self::assertTrue($cleared['released']);
    }

    public function testLeavesNoContractRowAtZero(): void
    {
        $result = self::applyOne(['cy' => 0, 'cyt' => 0]);

        self::assertSame(0, $result['player']['cy']);
        self::assertSame(0, $result['player']['cyt']);
    }

    public function testReleasedPlayerWithoutSalaryGetsYearOneTotalZero(): void
    {
        // JSB row: pid 31 Grant Long, released with salaries zeroed -> a04 ordinal 1266, cy 1, cyt 0, owner 28
        $result = self::applyOne(['exp' => 6, 'teamid' => 28, 'bird' => 3, 'cy' => 3, 'cyt' => 6, 'ordinal' => 1000, 'droptime' => 1700000000]);

        self::assertSame(0, $result['player']['bird']);
        self::assertSame(1, $result['player']['cy']);
        self::assertSame(0, $result['player']['cyt']);
        self::assertSame(0, $result['player']['fa_signing_flag']);
        self::assertSame(28, $result['player']['teamid']);
        self::assertTrue($result['released']);
    }

    public function testReleasedRookieWithoutSalaryGetsYearOneTotalZero(): void
    {
        // JSB row: pid 2055 Kevin Pritchard, signed and released before his first season (R4).
        $result = self::applyOne(['exp' => 0, 'teamid' => 27, 'ordinal' => 1000, 'droptime' => 1700000000]);

        self::assertTrue($result['released']);
        self::assertSame(1, $result['player']['cy']);
        self::assertSame(0, $result['player']['cyt']);
    }

    public function testReleasedPlayerWithSalaryKeepsContract(): void
    {
        // pid 1270 shape: a release with salary keeps the contract and moves to the FA area (R5).
        $result = self::applyOne(['bird' => 6, 'cy' => 1, 'cyt' => 2, 'salary_yr1' => 51, 'salary_yr2' => 60, 'ordinal' => 1000, 'droptime' => 1700000000]);

        // pid 156: a04 keeps bird 6 after a release with salary.
        self::assertSame(6, $result['player']['bird']);
        self::assertSame(2, $result['player']['cy']);
        self::assertSame(2, $result['player']['cyt']);
        self::assertSame([51, 60, 0, 0, 0, 0], self::salaries($result['player']));
        self::assertTrue($result['released']);
    }

    public function testJsbReleasedPlayerUnderContractStaysInFreeAgentArea(): void
    {
        // pid 1529 shape: JSB released him before the 03 import, so the row has no droptime (R6).
        $result = self::applyOne(['cy' => 2, 'cyt' => 3, 'salary_yr1' => 35, 'salary_yr2' => 51, 'salary_yr3' => 102, 'ordinal' => 1190]);

        self::assertTrue($result['released']);
        self::assertSame(3, $result['player']['cy']);
        self::assertSame([35, 51, 102, 0, 0, 0], self::salaries($result['player']));
    }

    public function testFreeAgentAreaSigningUnderContractIsNotHeld(): void
    {
        $result = self::applyOne(['cy' => 0, 'cyt' => 2, 'salary_yr1' => 35, 'salary_yr2' => 51, 'ordinal' => 1190, 'fa_signing_flag' => 1]);

        self::assertFalse($result['released']);
    }

    public function testTeamSlotPlayerUnderContractIsNotHeld(): void
    {
        $result = self::applyOne(['cy' => 1, 'cyt' => 2, 'salary_yr1' => 35, 'salary_yr2' => 51, 'ordinal' => 960]);

        self::assertFalse($result['released']);
    }

    public function testClaimedPlayerIsNotReleased(): void
    {
        $result = self::applyOne(['cy' => 1, 'cyt' => 2, 'salary_yr1' => 51, 'salary_yr2' => 60, 'ordinal' => 800, 'droptime' => 0]);

        self::assertFalse(PlrOffseasonContractPolicy::isSiteRelease(self::player(['ordinal' => 800, 'droptime' => 1700000000]), 0));
        self::assertFalse($result['released']);
        self::assertSame(2, $result['player']['cy']);
    }

    public function testFreeAgentSignedPlayerIsNotReleased(): void
    {
        $player = self::player(['ordinal' => 1000, 'droptime' => 1700000000, 'fa_signing_flag' => 1]);

        self::assertFalse(PlrOffseasonContractPolicy::isSiteRelease($player, 0));
    }

    public function testZeroDroptimeIsNotReleased(): void
    {
        self::assertFalse(PlrOffseasonContractPolicy::isSiteRelease(self::player(['ordinal' => 1000, 'droptime' => 0]), 0));
        self::assertTrue(PlrOffseasonContractPolicy::isSiteRelease(self::player(['ordinal' => 1000, 'droptime' => 1]), 0));
    }

    public function testOrdinal960IsNotReleased(): void
    {
        self::assertFalse(PlrOffseasonContractPolicy::isSiteRelease(self::player(['ordinal' => 960, 'droptime' => 1700000000]), 0));
        self::assertTrue(PlrOffseasonContractPolicy::isSiteRelease(self::player(['ordinal' => 961, 'droptime' => 1700000000]), 0));
    }

    public function testReleasedPlayerWithoutTeamWarns(): void
    {
        $result = self::applyOne(['teamid' => 0, 'ordinal' => 1000, 'droptime' => 1700000000]);

        self::assertFalse($result['released']);
        self::assertSame(
            ['WARNING: pid ' . self::PID . ' (Test Player) is marked released but has teamid 0; export before Set Waivers To Free Agents'],
            $result['warnings'],
        );
    }

    public function testDropBeforeTheSeasonIsNotARelease(): void
    {
        $since = 1_782_864_000;
        $player = self::player(['teamid' => 0, 'ordinal' => 1000, 'droptime' => $since - 1, 'bird' => 3]);

        self::assertFalse(PlrOffseasonContractPolicy::isSiteRelease($player, $since));
        self::assertTrue(PlrOffseasonContractPolicy::isSiteRelease(self::player(['ordinal' => 1000, 'droptime' => $since]), $since));

        $result = PlrOffseasonContractPolicy::apply([self::PID => $player], $since);
        self::assertSame([], $result['warnings']);
        self::assertSame(3, $result['players'][self::PID]['bird']);
    }
}
