<?php

declare(strict_types=1);

namespace OffseasonChecklist;

final class OffseasonStepRegistry
{
    private const LCP = 'modules.php?name=LeagueControlPanel';

    /**
     * The offseason run-book, in order.
     *
     * A new offseason step is one entry here. Action steps also need a case in
     * OffseasonChecklistService::runAction().
     *
     * @return list<OffseasonStep>
     */
    public static function steps(): array
    {
        return [
            new OffseasonStep(
                'end_of_season_save',
                'Upload the save made after the last playoff game, before End Season in JSB, then run the sim updater (while the phase is Playoffs)',
                'link',
                self::LCP,
                static fn (OffseasonRepository $repo, int $year): bool => $repo->hasCompletedIblHistRefresh($year)
            ),
            new OffseasonStep(
                'division_champions',
                'Division champions set (sim updater)',
                'automatic',
                null,
                static fn (OffseasonRepository $repo, int $year): bool => $repo->hasDivisionChampions($year)
            ),
            new OffseasonStep(
                'playoff_series_results',
                'Playoff series results imported (sim updater)',
                'automatic',
                null,
                static fn (OffseasonRepository $repo, int $year): bool => $repo->hasFinalsResult($year)
            ),
            // Not tracked: this season's updater runs cannot store the retirees. EndOfSeasonImportStep waits
            // until the newest save's .his ends at this season, and only a save made after End Season does.
            // The last step uploads that save without running the updater, so
            // PriorSeasonEndOfSeasonImportStep stores the list when the updater first runs next season.
            new OffseasonStep(
                'end_of_season_import',
                'End-of-season import: retirements (stored by the first sim updater run of next season, from the save uploaded in the last step)',
                'automatic',
                null,
                null
            ),
            new OffseasonStep(
                'ibl_hist_refresh',
                'ibl_hist refreshed (sim updater)',
                'automatic',
                null,
                static fn (OffseasonRepository $repo, int $year): bool => $repo->hasCompletedIblHistRefresh($year)
            ),
            new OffseasonStep(
                'champion_award',
                'Award IBL Champion to the champion roster',
                'action',
                null,
                static fn (OffseasonRepository $repo, int $year): bool => $repo->hasChampionAwards($year)
            ),
            new OffseasonStep(
                'season_awards',
                'Generate season awards',
                'link',
                self::LCP,
                static fn (OffseasonRepository $repo, int $year): bool => $repo->hasSeasonAwards($year)
            ),
            new OffseasonStep(
                'finals_mvp',
                'Set Finals MVP',
                'link',
                self::LCP,
                static fn (OffseasonRepository $repo, int $year): bool => $repo->hasFinalsMvp($year)
            ),
            new OffseasonStep(
                'draft_class_upload',
                'Upload draft class CSV',
                'link',
                '/ibl5/uploadDraftClass.php',
                static fn (OffseasonRepository $repo, int $year): bool => $repo->hasDraftClass($year)
            ),
            new OffseasonStep('college_lookup_review', 'College lookup review', 'link', '/ibl5/collegeLookupReview.php', null),
            new OffseasonStep(
                'draft_pick_rollover',
                'Roll draft picks forward',
                'action',
                null,
                static fn (OffseasonRepository $repo, int $year): bool => $repo->isPickRolloverDone($year)
            ),
            new OffseasonStep(
                'fa_demands',
                'Generate FA demands',
                'link',
                '/ibl5/fa-demands.php',
                static fn (OffseasonRepository $repo, int $year): bool => $repo->hasDemands($year)
            ),
            new OffseasonStep(
                'season_phase',
                'Set the season phase to Free Agency (after the draft, before any signing)',
                'link',
                self::LCP,
                static fn (OffseasonRepository $repo, int $year): bool => $repo->isFreeAgencyPhase($year)
            ),
            new OffseasonStep('update_tradition', 'Update tradition (in the Free Agency phase)', 'link', self::LCP, null),
            new OffseasonStep('fa_factors_pfw', 'Set FA factors, PFW (in the Free Agency phase)', 'link', self::LCP, null),
            new OffseasonStep('jsb_export', 'After free agency closes: press End Season in JSB, upload that save without running the sim updater, then run the JSB offseason export (before Set Waivers To Free Agents)', 'link', '/ibl5/scripts/jsbExport.php', null),
        ];
    }
}
