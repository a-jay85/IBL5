<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\TestCase;
use PlrParser\PlrDepthChartSelector;

/**
 * @covers \PlrParser\PlrDepthChartSelector
 */
class PlrDepthChartSelectorTest extends TestCase
{
    public function testTeamWithAnyNonZeroChartValueIsCharted(): void
    {
        $rows = [
            101 => JsbExportFixtures::chartRow(101, 3),
            102 => JsbExportFixtures::chartRow(102, 3, ['dc_sf_depth' => 2]),
            201 => JsbExportFixtures::chartRow(201, 4, ['dc_minutes' => 12]),
            202 => JsbExportFixtures::chartRow(202, 4),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows);

        self::assertSame([101, 102, 201, 202], array_keys($charted));
        self::assertSame(2, PlrDepthChartSelector::countTeams($charted));
    }

    public function testAllZeroTeamIsNotCharted(): void
    {
        $rows = [
            101 => JsbExportFixtures::chartRow(101, 3, ['dc_of' => 2, 'dc_can_play_in_game' => 1]),
            102 => JsbExportFixtures::chartRow(102, 3),
            301 => JsbExportFixtures::chartRow(301, 0, ['dc_minutes' => 30]),
            401 => JsbExportFixtures::chartRow(401, 33, ['dc_c_depth' => 1]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows);

        self::assertSame([], $charted);
        self::assertSame(0, PlrDepthChartSelector::countTeams($charted));
    }

    public function testTradedPlayerWithOldChartValuesDoesNotChartNewTeam(): void
    {
        $rows = [
            101 => JsbExportFixtures::chartRow(101, 3, ['dc_minutes' => 30]),
            102 => JsbExportFixtures::chartRow(102, 3),
            201 => JsbExportFixtures::chartRow(201, 4),
        ];
        // 101 was on team 5 in the source .plr and was traded to team 3.
        $sourceTeams = [101 => 5, 102 => 3, 201 => 4];

        $charted = PlrDepthChartSelector::chartedByPid($rows, $sourceTeams);

        self::assertSame([], $charted);
    }

    public function testTradedPlayerOnChartedTeamIsKeptAndDoesNotHideLaterChartedRows(): void
    {
        $rows = [
            101 => JsbExportFixtures::chartRow(101, 3, ['dc_minutes' => 30]),
            102 => JsbExportFixtures::chartRow(102, 3, ['dc_minutes' => 25]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows, [101 => 5, 102 => 3]);

        self::assertSame([101, 102], array_keys($charted));
    }

    public function testFirstAndLastTeamsCanBeCharted(): void
    {
        $rows = [
            11 => JsbExportFixtures::chartRow(11, 1, ['dc_minutes' => 30]),
            321 => JsbExportFixtures::chartRow(321, 32, ['dc_pg_depth' => 1]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows);

        self::assertSame([11, 321], array_keys($charted));
        self::assertSame(2, PlrDepthChartSelector::countTeams($charted));
    }

    public function testSourceTeamByPidMapsEveryRecord(): void
    {
        $lines = JsbExportFixtures::lines(2, [
            1 => ['pid' => 101, 'teamid' => 1],
            31 => ['pid' => 201, 'teamid' => 2],
        ]);

        self::assertSame([101 => 1, 201 => 2], PlrDepthChartSelector::sourceTeamByPid($lines));
    }

    public function testStaleRowWithMatchingSourceTeamDoesNotChartTeam(): void
    {
        // The second export after a sim: the source .plr already shows team 3, but no team 3 GM wrote the row.
        $rows = [
            101 => JsbExportFixtures::chartRow(101, 3, ['dc_teamid' => 5, 'dc_c_depth' => 1, 'dc_minutes' => 35]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows, [101 => 3]);

        self::assertSame([], $charted);
    }

    public function testNullDcTeamidRowIsTreatedAsStale(): void
    {
        $rows = [
            101 => JsbExportFixtures::chartRow(101, 3, ['dc_teamid' => null, 'dc_minutes' => 20]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows);

        self::assertSame([], $charted);
    }

    public function testWaivedRowOnChartedTeamIsReturnedZeroed(): void
    {
        // A site waiver now sets dc_teamid NULL. This row models an older or JSB-side waiver that kept teamid and dc_teamid on team 3, so only the ordinal marks it as waived.
        $rows = [
            101 => JsbExportFixtures::chartRow(101, 3, ['ordinal' => 1000, 'dc_pg_depth' => 1, 'dc_minutes' => 32]),
            102 => JsbExportFixtures::chartRow(102, 3, ['ordinal' => 2, 'dc_pg_depth' => 1, 'dc_minutes' => 30]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows);

        self::assertSame(
            [
                'pid' => 101,
                'teamid' => 3,
                'ordinal' => 1000,
                'dc_teamid' => 3,
                'dc_pg_depth' => 0,
                'dc_sg_depth' => 0,
                'dc_sf_depth' => 0,
                'dc_pf_depth' => 0,
                'dc_c_depth' => 0,
                'dc_can_play_in_game' => 1,
                'dc_minutes' => 0,
                'dc_of' => 0,
                'dc_df' => 0,
                'dc_oi' => 0,
                'dc_di' => 0,
                'dc_bh' => 0,
            ],
            $charted[101],
        );
        self::assertSame($rows[102], $charted[102]);
    }

    public function testWaivedRowDoesNotChartTeam(): void
    {
        $rows = [
            101 => JsbExportFixtures::chartRow(101, 3, ['ordinal' => 1000, 'dc_pg_depth' => 1, 'dc_minutes' => 32]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows);

        self::assertSame([], $charted);
    }

    public function testRowAtWaiversOrdinalBoundaryStaysFresh(): void
    {
        $rows = [
            101 => JsbExportFixtures::chartRow(101, 3, ['ordinal' => 960, 'dc_minutes' => 20]),
            201 => JsbExportFixtures::chartRow(201, 4, ['ordinal' => 961, 'dc_minutes' => 20]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows);

        self::assertArrayHasKey(101, $charted);
        self::assertSame($rows[101], $charted[101]);
        self::assertArrayNotHasKey(201, $charted);
    }

    public function testStaleRowOnChartedTeamIsReturnedZeroed(): void
    {
        $rows = [
            102 => JsbExportFixtures::chartRow(102, 3, ['dc_minutes' => 30]),
            101 => JsbExportFixtures::chartRow(101, 3, ['dc_teamid' => 5, 'dc_c_depth' => 1, 'dc_minutes' => 35, 'dc_can_play_in_game' => 0]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows, [101 => 5, 102 => 3]);

        self::assertSame(
            [
                'pid' => 101,
                'teamid' => 3,
                'ordinal' => 1,
                'dc_teamid' => 5,
                'dc_pg_depth' => 0,
                'dc_sg_depth' => 0,
                'dc_sf_depth' => 0,
                'dc_pf_depth' => 0,
                'dc_c_depth' => 0,
                'dc_can_play_in_game' => 1,
                'dc_minutes' => 0,
                'dc_of' => 0,
                'dc_df' => 0,
                'dc_oi' => 0,
                'dc_di' => 0,
                'dc_bh' => 0,
            ],
            $charted[101],
        );
        self::assertSame($rows[102], $charted[102]);
    }

    public function testResubmittedTradedPlayerRowIsReturnedUnchanged(): void
    {
        // 101 came from team 5 and the team 3 GM has since submitted, so dc_teamid is 3.
        $rows = [
            102 => JsbExportFixtures::chartRow(102, 3, ['dc_minutes' => 30]),
            101 => JsbExportFixtures::chartRow(101, 3, ['dc_c_depth' => 1, 'dc_minutes' => 35]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows, [101 => 5, 102 => 3]);

        self::assertSame($rows[101], $charted[101]);
    }

    public function testStaleRowDoesNotHideLaterTeamsChart(): void
    {
        $rows = [
            201 => JsbExportFixtures::chartRow(201, 4, ['dc_teamid' => 5, 'dc_minutes' => 30]),
            101 => JsbExportFixtures::chartRow(101, 3, ['dc_minutes' => 25]),
        ];

        $charted = PlrDepthChartSelector::chartedByPid($rows);

        self::assertSame([101], array_keys($charted));
    }
}
