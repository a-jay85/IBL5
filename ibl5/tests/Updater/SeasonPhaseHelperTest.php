<?php

declare(strict_types=1);

namespace Tests\Updater;

use PHPUnit\Framework\TestCase;
use Updater\SeasonPhaseHelper;
use Season\Season;
use Updater\DateParser;
use PHPUnit\Framework\Attributes\DataProvider;

/**
 * SeasonPhaseHelperTest - Tests for season phase utilities
 */
class SeasonPhaseHelperTest extends TestCase
{
    public function testGetMonthForHEATPhase(): void
    {
        $result = SeasonPhaseHelper::getMonthForPhase('HEAT');
        $this->assertSame(Season::IBL_HEAT_MONTH, $result);
    }

    public function testGetMonthForRegularSeasonPhase(): void
    {
        $result = SeasonPhaseHelper::getMonthForPhase('Regular Season');
        $this->assertSame(Season::IBL_REGULAR_SEASON_STARTING_MONTH, $result);
    }

    public function testGetMonthForPreseasonPhase(): void
    {
        $result = SeasonPhaseHelper::getMonthForPhase('Preseason');
        $this->assertSame(Season::IBL_PRESEASON_MONTH, $result);
    }

    public function testGetMonthForFreeAgencyPhase(): void
    {
        $result = SeasonPhaseHelper::getMonthForPhase('Free Agency');
        $this->assertSame(Season::IBL_REGULAR_SEASON_STARTING_MONTH, $result);
    }

    /** @var list<string> */
    private const OLYMPICS_SOURCE_DATES = ['November 1, 2025', 'November 30, 2025', 'January 31, 2026', 'April 30, 2026'];

    public function testOlympicsParserStampsAugustOfTheEndingYear(): void
    {
        foreach (self::OLYMPICS_SOURCE_DATES as $raw) {
            $parsed = DateParser::extractDate($raw, 'Preseason', 2025, 2026, 'olympics');

            $this->assertNotNull($parsed, $raw);
            $this->assertSame(2026, $parsed['year'], $raw);
            $this->assertSame(8, $parsed['month'], $raw);
        }
    }

    /**
     * @return array<string, array{0: string, 1: string, 2: string}>
     */
    public static function iblWindowProvider(): array
    {
        return [
            'Preseason' => ['Preseason', '2025-9-01', '2026-05-30'],
            'HEAT' => ['HEAT', '2025-10-01', '2026-05-30'],
            'Regular Season' => ['Regular Season', '2025-11-01', '2026-05-30'],
            'Playoffs' => ['Playoffs', '2025-11-01', '2026-05-30'],
            'Draft' => ['Draft', '2025-11-01', '2026-05-30'],
            'Free Agency' => ['Free Agency', '2025-11-01', '2026-05-30'],
            'empty phase' => ['', '2025-11-01', '2026-05-30'],
        ];
    }

    #[DataProvider('iblWindowProvider')]
    public function testIblWindowIsUnchangedForEveryPhase(string $phase, string $start, string $end): void
    {
        $this->assertSame([$start, $end], SeasonPhaseHelper::getGameDateWindow($phase, 2025, 2026, false));
    }

    public function testOlympicsWindowCoversAugustOfTheEndingYear(): void
    {
        foreach (['Preseason', 'HEAT', 'Regular Season', 'Playoffs', 'Draft', 'Free Agency', ''] as $phase) {
            $this->assertSame(
                ['2026-08-01', '2026-08-31'],
                SeasonPhaseHelper::getGameDateWindow($phase, 2025, 2026, true),
                $phase
            );
        }
    }

    public function testEveryOlympicsParserDateFallsInsideTheOlympicsWindow(): void
    {
        [$start, $end] = SeasonPhaseHelper::getGameDateWindow('Preseason', 2025, 2026, true);
        $first = new \DateTimeImmutable($start);
        $last = new \DateTimeImmutable($end);

        foreach (self::OLYMPICS_SOURCE_DATES as $raw) {
            $parsed = DateParser::extractDate($raw, 'Preseason', 2025, 2026, 'olympics');
            $this->assertNotNull($parsed, $raw);

            $date = new \DateTimeImmutable($parsed['date']);
            $this->assertGreaterThanOrEqual($first, $date, $raw);
            $this->assertLessThanOrEqual($last, $date, $raw);
        }

        $this->assertLessThan($first, new \DateTimeImmutable('2026-07-31'));
        $this->assertGreaterThan($last, new \DateTimeImmutable('2026-09-01'));
    }
}
