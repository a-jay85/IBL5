<?php

declare(strict_types=1);

namespace Updater\SeasonRollover;

use LeagueControlPanel\Contracts\LeagueControlPanelRepositoryInterface;

/**
 * Writes an Advance decision to ibl_settings.
 *
 * Year and phase go through advanceSeason(), which commits both or neither, so
 * a failed write leaves the old season in place for the next run to detect.
 * It keeps setSeasonPhase()'s Show Draft Link side effect for Preseason/HEAT.
 * Any outcome other than Advance writes nothing at all.
 */
final class SeasonRolloverApplier
{
    public function __construct(
        private readonly LeagueControlPanelRepositoryInterface $repository,
    ) {
    }

    /**
     * @return bool true when settings were written, false when the decision was NoOp, Halt or Refused
     */
    public function apply(SeasonRolloverDecisionResult $result): bool
    {
        if (!$result->shouldWrite()) {
            return false;
        }

        // Non-null by SeasonRolloverDecisionResult's Advance invariant.
        $year = (int) $result->targetYear;
        $phase = (string) $result->targetPhase;

        $this->repository->advanceSeason($year, $phase);

        return true;
    }
}
