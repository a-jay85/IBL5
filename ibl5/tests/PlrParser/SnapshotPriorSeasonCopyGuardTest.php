<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use PlrParser\SnapshotPriorSeasonCopyGuard;
use Updater\Steps\IblHistPriorYearCopyCheck;

final class SnapshotPriorSeasonCopyGuardTest extends TestCase
{
    /** @var array<string, int> */
    private const array LINE = [
        'stats_gm' => 40,
        'stats_min' => 1200,
        'stats_pts' => 425,
        'stats_fgm' => 150,
        'stats_fga' => 300,
        'stats_reb' => 100,
        'stats_ast' => 150,
    ];

    #[DataProvider('phaseProvider')]
    public function testPhaseFeedsIblHist(string $phase, bool $expected): void
    {
        self::assertSame($expected, SnapshotPriorSeasonCopyGuard::phaseFeedsIblHist($phase));
    }

    /**
     * @return array<string, array{string, bool}>
     */
    public static function phaseProvider(): array
    {
        return [
            'preseason' => ['preseason', false],
            'offseason-postdraft' => ['offseason-postdraft', false],
            'offseason-postfa' => ['offseason-postfa', false],
            'playoffs-rd1-gm4-7' => ['playoffs-rd1-gm4-7', true],
            'end-of-season' => ['end-of-season', true],
            'mid-season' => ['mid-season', true],
            'near-miss pre-season' => ['pre-season', true],
            'near-miss regular-offseason' => ['regular-offseason', true],
        ];
    }

    public function testCountCopiesRequiresAllSevenColumns(): void
    {
        $prior = [7 => [self::LINE]];
        $offByOneAssist = ['pid' => 7, ...self::LINE, 'stats_ast' => self::LINE['stats_ast'] + 1];
        $equal = ['pid' => 7, ...self::LINE];

        self::assertSame(0, SnapshotPriorSeasonCopyGuard::countCopies([$offByOneAssist], $prior));
        self::assertSame(1, SnapshotPriorSeasonCopyGuard::countCopies([$equal], $prior));
    }

    public function testCountCopiesSkipsUnplayedRows(): void
    {
        $unplayed = array_map(static fn (int $value): int => 0, self::LINE);
        $row = ['pid' => 7, ...$unplayed];

        self::assertSame(0, SnapshotPriorSeasonCopyGuard::countCopies([$row], [7 => [$unplayed]]));
    }

    public function testCountCopiesCountsRowOnceAcrossPriorPhases(): void
    {
        $row = ['pid' => 7, ...self::LINE];
        $absent = ['pid' => 8, ...self::LINE];

        $copies = SnapshotPriorSeasonCopyGuard::countCopies(
            [$row, $absent],
            [7 => [self::LINE, self::LINE]],
        );

        self::assertSame(1, $copies);
    }

    public function testCountCopiesKeepsScanningAfterAnUnplayedRow(): void
    {
        $unplayed = ['pid' => 8, ...self::LINE, 'stats_gm' => 0];
        $copy = ['pid' => 7, ...self::LINE];

        self::assertSame(1, SnapshotPriorSeasonCopyGuard::countCopies([$unplayed, $copy], [7 => [self::LINE]]));
    }

    public function testCountCopiesCastsNumericStringPidToIntKey(): void
    {
        $row = ['pid' => '7.0', ...self::LINE];

        self::assertSame(1, SnapshotPriorSeasonCopyGuard::countCopies([$row], [7 => [self::LINE]]));
    }

    public function testCountCopiesMatchesNumericStringColumnsAgainstIntPriors(): void
    {
        $row = ['pid' => 7, ...array_map(static fn (int $value): string => (string) $value, self::LINE)];

        self::assertSame(1, SnapshotPriorSeasonCopyGuard::countCopies([$row], [7 => [self::LINE]]));
    }

    public function testRefusesOnlyAboveCopyLimit(): void
    {
        self::assertFalse(SnapshotPriorSeasonCopyGuard::refuses(IblHistPriorYearCopyCheck::MAX_COPIES_PER_YEAR));
        self::assertTrue(SnapshotPriorSeasonCopyGuard::refuses(IblHistPriorYearCopyCheck::MAX_COPIES_PER_YEAR + 1));
        self::assertFalse(SnapshotPriorSeasonCopyGuard::refuses(0));
    }

    /**
     * Groups from the 2026-12-02 main-DB premise scan. Of the stored groups only the stale 1998
     * archive refuses. 07-08_36_playoffs is stale too, but no 07-08 archive was loaded, so the
     * scan could not see it; KnownStaleSnapshotArchives lists both.
     */
    #[DataProvider('premiseScanProvider')]
    public function testPremiseScanGroupsRefuseOnlyTheStaleArchive(int $year, string $phase, int $copies, bool $expected): void
    {
        self::assertSame($expected, SnapshotPriorSeasonCopyGuard::wouldRefuse($phase, $copies), "year $year");
    }

    /**
     * @return array<string, array{int, string, int, bool}>
     */
    public static function premiseScanProvider(): array
    {
        return [
            '1998 playoffs-rd1-gm4-7' => [1998, 'playoffs-rd1-gm4-7', 346, true],
            '1990 offseason-postdraft' => [1990, 'offseason-postdraft', 297, false],
            '1990 offseason-postfa' => [1990, 'offseason-postfa', 297, false],
            '2008 end-of-season' => [2008, 'end-of-season', 4, false],
            '2008 mid-season' => [2008, 'mid-season', 4, false],
        ];
    }

    public function testRefusalMessageNamesArchiveSeasonPhaseAndLimit(): void
    {
        self::assertSame(
            "Refused snapshot archive 97-98_30 for 1998 phase playoffs-rd1-gm4-7: 346 played rows repeat the same player's 1997 line on games, minutes, points, FGM, FGA, rebounds and assists (limit 5). No row was written.",
            SnapshotPriorSeasonCopyGuard::refusalMessage('97-98_30', 1998, 'playoffs-rd1-gm4-7', 346),
        );
    }
}
