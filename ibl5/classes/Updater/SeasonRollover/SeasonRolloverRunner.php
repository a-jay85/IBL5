<?php

declare(strict_types=1);

namespace Updater\SeasonRollover;

/**
 * Runs one season-rollover pass: detect from the uploaded archive, move the
 * current folder's new-season saves into the new season's folder, then advance
 * cash-consideration contract years, then write the new season.
 *
 * State-free by design: holds only its four collaborators, reads no request
 * or session data, renders nothing. The admin, POST and CSRF guards and all
 * output stay in scripts/updateAllTheThings.php.
 */
final class SeasonRolloverRunner
{
    public function __construct(
        private readonly SeasonRolloverDetector $detector,
        private readonly SeasonRolloverApplier $applier,
        private readonly CashConsiderationsYearAdvancer $cashAdvancer,
        private readonly SeasonRolloverArchiveRelocator $relocator,
    ) {
    }

    public function run(int $currentBeginningYear, int $currentEndingYear, string $sitePhase): SeasonRolloverRunResult
    {
        $decision = $this->detector->detect($currentBeginningYear, $currentEndingYear, $sitePhase);
        if (!$decision->shouldWrite()) {
            return new SeasonRolloverRunResult($decision, null);
        }

        // Before anything is written, move the triggering save (if it sits in
        // the current season's folder) and every other save there that declares
        // the target season into the target season's folder. A failed move
        // throws here. The applier commits year and phase together, so after a
        // later failure the old year is still stored: the next run finds the
        // save in the target folder, detects Advance again, and relocate()
        // returns null.
        $this->relocator->relocate($decision);

        // Advance cash first. A missing or bad marker throws here, before the
        // season year is written, so the next run still detects the rollover.
        // A retry after a later failure is safe: advance() returns 0 once the
        // marker equals the target year.
        $advanced = $this->cashAdvancer->advance((int) $decision->targetYear);
        $this->applier->apply($decision);

        return new SeasonRolloverRunResult($decision, $advanced);
    }
}
