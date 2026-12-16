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

        self::assertCount(14, $keys);
        self::assertSame($keys, array_values(array_unique($keys)));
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

    public function testStepsOnlyOfferedInFreeAgencySaySo(): void
    {
        $labels = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $labels[$step->key] = $step->label;
        }

        self::assertStringContainsString('in the Free Agency phase', $labels['update_tradition']);
        self::assertStringContainsString('in the Free Agency phase', $labels['fa_factors_pfw']);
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
