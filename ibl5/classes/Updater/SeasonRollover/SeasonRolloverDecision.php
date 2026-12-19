<?php

declare(strict_types=1);

namespace Updater\SeasonRollover;

/**
 * Pure decision function for automatic season rollover.
 *
 * Given the ending year currently stored in `ibl_settings` and the ending year
 * read from the uploaded archive's .lge file, decide whether to advance.
 * Only an exact +1 advances, and only from Free Agency, Preseason or HEAT. An exact +1
 * from any other site phase is Refused. Everything else is NoOp or Halt. Only Advance
 * writes settings.
 */
final class SeasonRolloverDecision
{
    /** Lowest plausible .lge ending year; anything below is corrupt data, not a rollover. */
    public const MIN_PLAUSIBLE_YEAR = 1901;

    /** Highest plausible .lge ending year. */
    public const MAX_PLAUSIBLE_YEAR = 2100;

    /**
     * Site phases from which a rollover may run. The League Control Panel shows
     * the Update button only in Preseason, HEAT, Regular Season and Playoffs.
     * A rollover that does run from Free Agency starts the new season in Preseason.
     */
    private const ROLLOVER_PHASES = ['Free Agency', 'Preseason', 'HEAT'];

    public static function decide(int $settingYear, int $lgeEndingYear, string $lgePhase, string $sitePhase): SeasonRolloverDecisionResult
    {
        if ($lgeEndingYear < self::MIN_PLAUSIBLE_YEAR || $lgeEndingYear > self::MAX_PLAUSIBLE_YEAR) {
            return SeasonRolloverDecisionResult::halt(sprintf(
                'Archive season ending year %d is outside the plausible range %d-%d; leaving settings unchanged.',
                $lgeEndingYear,
                self::MIN_PLAUSIBLE_YEAR,
                self::MAX_PLAUSIBLE_YEAR,
            ));
        }

        if ($lgeEndingYear === $settingYear) {
            return SeasonRolloverDecisionResult::noOp(sprintf(
                'Archive season %d matches the current season; no rollover needed.',
                $settingYear,
            ));
        }

        if ($lgeEndingYear === $settingYear + 1) {
            $phase = trim($lgePhase);
            if ($phase === '') {
                return SeasonRolloverDecisionResult::halt(sprintf(
                    'Archive season %d is one ahead of %d but carries no usable phase; leaving settings unchanged.',
                    $lgeEndingYear,
                    $settingYear,
                ));
            }

            if (!in_array($sitePhase, self::ROLLOVER_PHASES, true)) {
                return SeasonRolloverDecisionResult::refuse(self::refusalReason($lgeEndingYear, $settingYear, $sitePhase));
            }

            // Every real save holds season number 1, so the .lge phase cannot
            // tell the first save of a new season from a mid-season save. A site
            // in Preseason or HEAT keeps its phase. A Free Agency site starts the
            // new season in Preseason.
            $phase = ($sitePhase === 'Preseason' || $sitePhase === 'HEAT') ? $sitePhase : 'Preseason';

            return SeasonRolloverDecisionResult::advance($lgeEndingYear, $phase, sprintf(
                'Archive season %d is one ahead of %d; advancing to %d / %s.',
                $lgeEndingYear,
                $settingYear,
                $lgeEndingYear,
                $phase,
            ));
        }

        return SeasonRolloverDecisionResult::halt(sprintf(
            'Archive season %d is not exactly one ahead of the current season %d; leaving settings unchanged.',
            $lgeEndingYear,
            $settingYear,
        ));
    }

    private static function refusalReason(int $lgeEndingYear, int $settingYear, string $sitePhase): string
    {
        $remaining = match ($sitePhase) {
            'Regular Season' => 'finish the Regular Season, Playoffs, Draft and Free Agency',
            'Playoffs' => 'finish the Playoffs, Draft and Free Agency',
            'Draft' => 'finish the Draft and Free Agency',
            default => null,
        };

        $phaseLabel = trim($sitePhase) === '' ? 'no phase set' : 'phase ' . $sitePhase;

        $reason = sprintf(
            'The save is from season %d, but the site is in %s for season %d. The season was not changed.',
            $lgeEndingYear,
            $phaseLabel,
            $settingYear,
        );

        if ($remaining === null) {
            return $reason . ' To roll over, set the correct phase on the League Control Panel.';
        }

        return $reason . sprintf(
            ' To roll over, %s. After Free Agency closes, set the phase to Preseason and run the updater again.',
            $remaining,
        );
    }
}
