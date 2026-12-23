<?php

declare(strict_types=1);

namespace Tests\OffseasonChecklist;

use OffseasonChecklist\OffseasonStep;
use OffseasonChecklist\OffseasonStepRegistry;
use PHPUnit\Framework\TestCase;

class OffseasonStepRegistryTest extends TestCase
{
    public function testStepKeysAreUnique(): void
    {
        $keys = array_map(static fn (OffseasonStep $step): string => $step->key, OffseasonStepRegistry::steps());

        self::assertCount(16, $keys);
        self::assertSame($keys, array_values(array_unique($keys)));
    }

    public function testStepOrderIsTheRunBook(): void
    {
        $keys = array_map(static fn (OffseasonStep $step): string => $step->key, OffseasonStepRegistry::steps());

        self::assertSame([
            'end_of_season_save',
            'division_champions',
            'playoff_series_results',
            'end_of_season_import',
            'ibl_hist_refresh',
            'champion_award',
            'season_awards',
            'finals_mvp',
            'draft_class_upload',
            'college_lookup_review',
            'draft_pick_rollover',
            'fa_demands',
            'season_phase',
            'update_tradition',
            'fa_factors_pfw',
            'jsb_export',
        ], $keys);
    }

    public function testSaveStepIsFirstAndPhaseStepPrecedesFreeAgencyOnlySteps(): void
    {
        $keys = array_map(static fn (OffseasonStep $step): string => $step->key, OffseasonStepRegistry::steps());

        self::assertSame('end_of_season_save', $keys[0]);
        $phase = array_search('season_phase', $keys, true);
        self::assertIsInt($phase);
        self::assertLessThan(array_search('update_tradition', $keys, true), $phase);
        self::assertLessThan(array_search('fa_factors_pfw', $keys, true), $phase);
    }

    public function testJsbExportStepOpensAnExistingScript(): void
    {
        $targets = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $targets[$step->key] = $step->target;
        }

        self::assertSame('/ibl5/scripts/jsbExport.php', $targets['jsb_export']);
        self::assertFileExists(__DIR__ . '/../../scripts/jsbExport.php');
    }

    public function testChampionAwardFollowsIblHistRefresh(): void
    {
        $keys = array_map(static fn (OffseasonStep $step): string => $step->key, OffseasonStepRegistry::steps());

        $histPosition = array_search('ibl_hist_refresh', $keys, true);
        $awardPosition = array_search('champion_award', $keys, true);

        self::assertIsInt($histPosition);
        self::assertSame($histPosition + 1, $awardPosition);
    }

    public function testActionStepsAreChampionAwardAndPickRollover(): void
    {
        $actions = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            if ($step->kind === 'action') {
                $actions[] = $step->key;
            }
        }

        self::assertSame(['champion_award', 'draft_pick_rollover'], $actions);
    }

    public function testDemandsStepOpensTheGenerator(): void
    {
        $targets = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $targets[$step->key] = $step->target;
        }

        self::assertSame('/ibl5/fa-demands.php', $targets['fa_demands']);
        self::assertFileExists(__DIR__ . '/../../fa-demands.php');
    }

    public function testCollegeLookupStepOpensTheReviewPage(): void
    {
        $targets = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $targets[$step->key] = $step->target;
        }

        self::assertSame('/ibl5/collegeLookupReview.php', $targets['college_lookup_review']);
        self::assertSame('/ibl5/uploadDraftClass.php', $targets['draft_class_upload']);
        self::assertFileExists(__DIR__ . '/../../collegeLookupReview.php');
    }

    public function testStepsOnlyOfferedInFreeAgencySaySo(): void
    {
        $labels = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $labels[$step->key] = $step->label;
        }

        self::assertStringContainsString('in the Free Agency phase', $labels['update_tradition']);
        self::assertStringContainsString('in the Free Agency phase', $labels['fa_factors_pfw']);
    }

    public function testEndOfSeasonImportSaysNextSeasonStoresTheRetirees(): void
    {
        $labels = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $labels[$step->key] = $step->label;
        }

        self::assertStringContainsString('first sim updater run of next season', $labels['end_of_season_import']);
        self::assertStringContainsString('the save uploaded in the last step', $labels['end_of_season_import']);
        self::assertSame('jsb_export', array_key_last($labels));
    }

    public function testUpdaterOnlyRunsOnTheSaveFromBeforeEndSeason(): void
    {
        $labels = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $labels[$step->key] = $step->label;
        }

        self::assertStringContainsString('before End Season in JSB, then run the sim updater', $labels['end_of_season_save']);
        self::assertStringContainsString('upload that save without running the sim updater', $labels['jsb_export']);
    }

    public function testEveryKindIsKnownAndLinksCarryATarget(): void
    {
        foreach (OffseasonStepRegistry::steps() as $step) {
            self::assertContains($step->kind, ['automatic', 'link', 'action'], $step->key);
            if ($step->kind === 'link') {
                self::assertNotNull($step->target, $step->key);
            } else {
                self::assertNull($step->target, $step->key);
            }
        }
    }
}
