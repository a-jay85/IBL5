<?php

declare(strict_types=1);

namespace Tests\Updater\SeasonRollover;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Updater\SeasonRollover\RolloverOutcome;
use Updater\SeasonRollover\SeasonRolloverDecision;

final class SeasonRolloverDecisionTest extends TestCase
{
    public function testNoOpWhenArchiveMatchesCurrentSeason(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2025, 'Regular Season', 'Free Agency');

        self::assertSame(RolloverOutcome::NoOp, $result->outcome);
        self::assertNull($result->targetYear);
        self::assertNull($result->targetPhase);
    }

    public function testAdvanceWhenArchiveIsOneAhead(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2026, 'Preseason', 'Free Agency');

        self::assertSame(RolloverOutcome::Advance, $result->outcome);
        self::assertSame(2026, $result->targetYear);
        self::assertSame('Preseason', $result->targetPhase);
        self::assertTrue($result->shouldWrite());
    }

    public function testHaltWhenArchiveIsOneBehind(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2024, 'Playoffs', 'Free Agency');

        self::assertSame(RolloverOutcome::Halt, $result->outcome);
        self::assertNull($result->targetYear);
        self::assertFalse($result->shouldWrite());
    }

    public function testHaltWhenGapIsTwo(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2027, 'Preseason', 'Free Agency');

        self::assertSame(RolloverOutcome::Halt, $result->outcome);
        self::assertNull($result->targetYear);
    }

    public function testHaltWhenYearBelowPlausibleRange(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 0, 'Preseason', 'Free Agency');

        self::assertSame(RolloverOutcome::Halt, $result->outcome);
        self::assertStringContainsString('plausible range', $result->reason);
    }

    public function testHaltWhenYearAbovePlausibleRange(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2101, 'Preseason', 'Free Agency');

        self::assertSame(RolloverOutcome::Halt, $result->outcome);
        self::assertStringContainsString('plausible range', $result->reason);
    }

    public function testHaltWhenPhaseIsWhitespaceOnly(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2026, '   ', 'Free Agency');

        self::assertSame(RolloverOutcome::Halt, $result->outcome);
        self::assertNull($result->targetYear);
    }

    public function testAdvanceAcceptsPaddedArchivePhase(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2026, '  Playoffs  ', 'Free Agency');

        self::assertSame(RolloverOutcome::Advance, $result->outcome);
        self::assertSame(2026, $result->targetYear);
        self::assertSame('Preseason', $result->targetPhase);
    }

    public function testHaltForDegenerateEmptySettingsCase(): void
    {
        // settingYear=0 + 1 = 1; year 1 is below MIN_PLAUSIBLE_YEAR so this halts on range check
        $result = SeasonRolloverDecision::decide(0, 1, 'Preseason', 'Free Agency');

        self::assertSame(RolloverOutcome::Halt, $result->outcome);
    }

    /**
     * @return array<string, array{string, RolloverOutcome}>
     */
    public static function plusOnePhaseProvider(): array
    {
        return [
            'Free Agency'    => ['Free Agency', RolloverOutcome::Advance],
            'Preseason'      => ['Preseason', RolloverOutcome::Advance],
            'HEAT'           => ['HEAT', RolloverOutcome::Advance],
            'Regular Season' => ['Regular Season', RolloverOutcome::Refused],
            'Playoffs'       => ['Playoffs', RolloverOutcome::Refused],
            'Draft'          => ['Draft', RolloverOutcome::Refused],
            'blank'          => ['', RolloverOutcome::Refused],
            'unknown'        => ['Lottery', RolloverOutcome::Refused],
        ];
    }

    #[DataProvider('plusOnePhaseProvider')]
    public function testPlusOneSaveDependsOnSitePhase(string $sitePhase, RolloverOutcome $expected): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2026, 'Preseason', $sitePhase);

        self::assertSame($expected, $result->outcome);
        self::assertSame($expected === RolloverOutcome::Advance, $result->shouldWrite());
        self::assertFalse($result->stopsRun);
    }

    /**
     * @return array<string, array{string, string}>
     */
    public static function targetPhaseProvider(): array
    {
        return [
            'Preseason site keeps its phase' => ['Preseason', 'Preseason'],
            'HEAT site keeps its phase'      => ['HEAT', 'HEAT'],
            'Free Agency starts in Preseason' => ['Free Agency', 'Preseason'],
        ];
    }

    #[DataProvider('targetPhaseProvider')]
    public function testAdvanceTargetPhaseDependsOnSitePhase(string $sitePhase, string $expectedPhase): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2026, 'Regular Season', $sitePhase);

        self::assertSame($expectedPhase, $result->targetPhase);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function freeAgencyArchivePhaseProvider(): array
    {
        return [
            'Regular Season' => ['Regular Season'],
            'Playoffs'       => ['Playoffs'],
            'Unknown'        => ['Unknown'],
            'Free Agency'    => ['Free Agency'],
        ];
    }

    #[DataProvider('freeAgencyArchivePhaseProvider')]
    public function testFreeAgencyAdvanceIgnoresArchivePhase(string $archivePhase): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2026, $archivePhase, 'Free Agency');

        self::assertSame(RolloverOutcome::Advance, $result->outcome);
        self::assertSame(2026, $result->targetYear);
        self::assertSame('Preseason', $result->targetPhase);
    }

    public function testSameYearSaveInPlayoffsIsNoOp(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2025, 'Playoffs', 'Playoffs');

        self::assertSame(RolloverOutcome::NoOp, $result->outcome);
    }

    public function testGapOfTwoInPlayoffsIsHaltNotRefused(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2027, 'Preseason', 'Playoffs');

        self::assertSame(RolloverOutcome::Halt, $result->outcome);
    }

    public function testBlankArchivePhaseHaltsBeforePhaseCheck(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2026, '  ', 'Playoffs');

        self::assertSame(RolloverOutcome::Halt, $result->outcome);
    }

    public function testRefusalInPlayoffsNamesPhaseAndRemainingWork(): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2026, 'Preseason', 'Playoffs');

        self::assertStringContainsString('2026', $result->reason);
        self::assertStringContainsString('Playoffs', $result->reason);
        self::assertStringContainsString('2025', $result->reason);
        self::assertStringContainsString('not changed', $result->reason);
        self::assertStringContainsString('finish the Playoffs, Draft and Free Agency', $result->reason);
        self::assertStringContainsString('set the phase to Preseason and run the updater again', $result->reason);
    }

    public function testRefusalRemainingWorkPerPhase(): void
    {
        self::assertStringContainsString(
            'finish the Regular Season, Playoffs, Draft and Free Agency',
            SeasonRolloverDecision::decide(2025, 2026, 'Preseason', 'Regular Season')->reason,
        );
        self::assertStringContainsString(
            'finish the Draft and Free Agency',
            SeasonRolloverDecision::decide(2025, 2026, 'Preseason', 'Draft')->reason,
        );
    }

    public function testRefusalWithBlankPhaseSaysNoPhaseSet(): void
    {
        $reason = SeasonRolloverDecision::decide(2025, 2026, 'Preseason', '')->reason;

        self::assertStringContainsString('no phase set', $reason);
        self::assertStringContainsString('set the correct phase on the League Control Panel', $reason);
        self::assertStringNotContainsString('run the updater again', $reason);
    }

    /**
     * @return array<string, array{string, string}>
     */
    public static function refusalMessageProvider(): array
    {
        $noPhaseMessage = 'The save is from season 2026, but the site is in no phase set for season 2025. The season was not changed.'
            . ' To roll over, set the correct phase on the League Control Panel.';

        return [
            'known phase lists the remaining work' => [
                'Playoffs',
                'The save is from season 2026, but the site is in phase Playoffs for season 2025. The season was not changed.'
                    . ' To roll over, finish the Playoffs, Draft and Free Agency.'
                    . ' After Free Agency closes, set the phase to Preseason and run the updater again.',
            ],
            'unknown phase is named' => [
                'Lottery',
                'The save is from season 2026, but the site is in phase Lottery for season 2025. The season was not changed.'
                    . ' To roll over, set the correct phase on the League Control Panel.',
            ],
            'empty phase' => ['', $noPhaseMessage],
            'whitespace-only phase reads as unset' => ['   ', $noPhaseMessage],
        ];
    }

    #[DataProvider('refusalMessageProvider')]
    public function testRefusalMessageReadsInOrder(string $sitePhase, string $expectedReason): void
    {
        $result = SeasonRolloverDecision::decide(2025, 2026, 'Preseason', $sitePhase);

        self::assertSame($expectedReason, $result->reason);
    }
}
