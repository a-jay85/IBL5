<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use JsbParser\JsbExportRepository;

/**
 * Tests JsbExportRepository against real MariaDB —
 * player changeable fields, depth charts, and completed trade items for JSB file export.
 */
#[Group('database')]
class JsbExportRepositoryTest extends DatabaseTestCase
{
    private JsbExportRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new JsbExportRepository($this->db);
    }

    // ── getAllPlayerChangeableFields ─────────────────────────────

    public function testGetAllPlayerChangeableFieldsReturnsKeyedByPid(): void
    {
        $this->insertTestPlayer(200000060, 'DB Test Export Player', [
            'teamid' => 1,
            'bird' => 3,
            'cy' => 2,
            'cyt' => 4,
            'salary_yr1' => 1500,
            'salary_yr2' => 1700,
            'salary_yr3' => 1900,
            'salary_yr4' => 0,
            'salary_yr5' => 0,
            'salary_yr6' => 0,
            'ordinal' => 100,
            'fa_signing_flag' => 0,
        ]);

        $result = $this->repo->getAllPlayerChangeableFields();

        self::assertArrayHasKey(200000060, $result);
        $player = $result[200000060];

        self::assertSame(200000060, $player['pid']);
        self::assertSame('DB Test Export Player', $player['name']);
        self::assertSame(1, $player['teamid']);
        // CAST(... AS SIGNED) makes every contract column come back as a native int.
        self::assertSame(3, $player['bird']);
        self::assertSame(2, $player['cy']);
        self::assertSame(4, $player['cyt']);
        self::assertSame(1500, $player['salary_yr1']);         // int → int through COALESCE
        self::assertSame(1700, $player['salary_yr2']);         // int → int through COALESCE
        self::assertSame(1900, $player['salary_yr3']);         // int → int through COALESCE
        self::assertSame(0, $player['fa_signing_flag']); // tinyint(1) → int through COALESCE
    }

    public function testChangeableFieldsReturnContractColumnsAsIntegers(): void
    {
        $this->insertTestPlayer(200000063, 'DB Test Int Contract', [
            'cy' => 2,
            'cyt' => 3,
            'bird' => 4,
            'fa_signing_flag' => 1,
            'salary_yr3' => 500,
            'exp' => 5,
            'draftround' => 2,
            'draftpickno' => 28,
            'ordinal' => 101,
        ]);

        $player = $this->repo->getAllPlayerChangeableFields()[200000063];

        self::assertSame(2, $player['cy']);
        self::assertSame(3, $player['cyt']);
        self::assertSame(4, $player['bird']);
        self::assertSame(1, $player['fa_signing_flag']);
        self::assertSame(500, $player['salary_yr3']);
        self::assertSame(5, $player['exp']);
        self::assertSame(2, $player['draftround']);
        self::assertSame(28, $player['draftpickno']);
    }

    public function testChangeableFieldsReturnTopContractYear(): void
    {
        $this->insertTestPlayer(200000064, 'DB Test Top Contract Year', [
            'cy' => 6,
            'cyt' => 6,
            'salary_yr6' => 900,
            'ordinal' => 102,
        ]);

        $player = $this->repo->getAllPlayerChangeableFields()[200000064];

        self::assertSame(6, $player['cy']);
        self::assertSame(6, $player['cyt']);
    }

    public function testGetAllPlayerChangeableFieldsExcludesHighOrdinals(): void
    {
        // ordinal > 1440 should be excluded
        $this->insertTestPlayer(200000061, 'DB Test High Ordinal', [
            'ordinal' => 1500,
        ]);

        $result = $this->repo->getAllPlayerChangeableFields();

        self::assertArrayNotHasKey(200000061, $result);
    }

    public function testGetAllPlayerChangeableFieldsExcludesPidZero(): void
    {
        // pid = 0 should be excluded by "pid <> 0" filter
        $result = $this->repo->getAllPlayerChangeableFields();

        self::assertArrayNotHasKey(0, $result);
    }

    public function testGetAllPlayerChangeableFieldsHandlesNullContractFields(): void
    {
        // COALESCE should convert NULLs to 0
        $this->insertRow('ibl_plr', [
            'pid' => 200000062,
            'name' => 'DB Test Null Contract',
            'age' => 25,
            'teamid' => 1,
            'pos' => 'SF',
            'stamina' => 80,
            'exp' => 3,
            'retired' => 0,
            'ordinal' => 200,
            'droptime' => 0,
            'uuid' => 'test-200000062-0000-000000000001',
        ]);

        $result = $this->repo->getAllPlayerChangeableFields();

        self::assertArrayHasKey(200000062, $result);
        $player = $result[200000062];

        // COALESCE should have turned NULLs into 0
        self::assertSame(0, $player['bird']);
        self::assertSame(0, $player['cy']);
        self::assertSame(0, $player['fa_signing_flag']);
    }

    // ── getCompletedTradeItems ──────────────────────────────────

    public function testGetCompletedTradeItemsReturnsMatchingTrades(): void
    {
        $offerId = $this->insertTradeOfferRow();

        $this->insertTradeInfoRow($offerId, 200000060, 'player', 'Team A', 'Team B', 'completed', 2008);

        $result = $this->repo->getCompletedTradeItems(2008);

        $matching = array_filter(
            $result,
            static fn (array $row): bool => $row['tradeofferid'] === $offerId,
        );

        self::assertNotSame([], $matching);
        $item = array_values($matching)[0];
        self::assertSame($offerId, $item['tradeofferid']);
        self::assertSame(200000060, $item['itemid']);
        self::assertSame('player', $item['itemtype']);
        self::assertSame('Team A', $item['trade_from']);
        self::assertSame('Team B', $item['trade_to']);
    }

    public function testGetCompletedTradeItemsExcludesNonCompleted(): void
    {
        $offerId = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($offerId, 200000063, 'player', 'Team C', 'Team D', 'pending', 2008);

        $result = $this->repo->getCompletedTradeItems(2008);

        $matching = array_filter(
            $result,
            static fn (array $row): bool => $row['tradeofferid'] === $offerId,
        );

        self::assertSame([], $matching);
    }

    public function testGetCompletedTradeItemsFiltersBySeasonEndingYear(): void
    {
        $offerId = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($offerId, 200000064, 'player', 'Team E', 'Team F', 'completed', 2008);

        self::assertNotContains($offerId, array_column($this->repo->getCompletedTradeItems(2009), 'tradeofferid'));
        self::assertContains($offerId, array_column($this->repo->getCompletedTradeItems(2008), 'tradeofferid'));
    }

    public function testGetCompletedTradeItemsExcludesRowsWithNoSeason(): void
    {
        $offerId = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($offerId, 200000068, 'player', 'Team E', 'Team F', 'completed');

        self::assertNotContains($offerId, array_column($this->repo->getCompletedTradeItems(2008), 'tradeofferid'));
    }

    public function testTradeAcceptedLastSeasonIsNotExportedNextSeason(): void
    {
        $setting = $this->db->query("SELECT setting_value FROM `ibl_settings` WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'");
        self::assertInstanceOf(\mysqli_result::class, $setting);
        $settingRow = $setting->fetch_assoc();
        self::assertIsArray($settingRow);
        $year = (int) $settingRow['setting_value'];

        $offerId = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($offerId, 200000069, 'player', 'Team E', 'Team F', 'Team F');
        self::assertSame(1, (new \Trading\TradeOfferRepository($this->db))->markTradeInfoCompleted($offerId));

        $nextYear = (string) ($year + 1);
        $stmt = $this->db->prepare("UPDATE `ibl_settings` SET setting_value = ? WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'");
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $nextYear);
        $stmt->execute();
        $stmt->close();

        self::assertNotContains($offerId, array_column($this->repo->getCompletedTradeItems($year + 1), 'tradeofferid'));
        self::assertContains($offerId, array_column($this->repo->getCompletedTradeItems($year), 'tradeofferid'));
    }

    public function testGetCompletedTradeItemsOrdersByOfferAndId(): void
    {
        $offerId1 = $this->insertTradeOfferRow();
        $offerId2 = $this->insertTradeOfferRow();

        $this->insertTradeInfoRow($offerId2, 200000065, 'player', 'Team G', 'Team H', 'completed', 2008);
        $this->insertTradeInfoRow($offerId1, 200000066, 'player', 'Team I', 'Team J', 'completed', 2008);
        $this->insertTradeInfoRow($offerId1, 200000067, 'draftpick', 'Team J', 'Team I', 'completed', 2008);

        $result = $this->repo->getCompletedTradeItems(2008);

        $offerIds = [];
        foreach ($result as $row) {
            if ($row['tradeofferid'] === $offerId1 || $row['tradeofferid'] === $offerId2) {
                $offerIds[] = $row['tradeofferid'];
            }
        }

        // Should be ordered by tradeofferid, then by id
        // offerId1 < offerId2, so offerId1 items first
        self::assertNotSame([], $offerIds);
        if (count($offerIds) >= 2) {
            self::assertLessThanOrEqual($offerIds[1], $offerIds[0]);
        }
    }

    public function testGetCompletedTradeItemsJoinsDraftPickYearRoundAndOriginalTeam(): void
    {
        $pickId = $this->insertDraftPickRow(2, 1, 2031, 2);
        $offerId = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($offerId, $pickId, \Trading\TradeItemType::DraftPick->value, 'Team K', 'Team L', 'completed', 2008);
        $this->insertTradeInfoRow($offerId, $pickId, \Trading\TradeItemType::Player->value, 'Team L', 'Team K', 'completed', 2008);

        $rows = array_values(array_filter(
            $this->repo->getCompletedTradeItems(2008),
            static fn (array $row): bool => $row['tradeofferid'] === $offerId,
        ));

        self::assertCount(2, $rows);
        self::assertSame(2031, $rows[0]['pick_year']);
        self::assertSame(2, $rows[0]['pick_round']);
        self::assertSame(1, $rows[0]['pick_teamid']);
        // A player item whose pid happens to equal a pickid must not pick up the pick's columns
        self::assertNull($rows[1]['pick_year']);
        self::assertNull($rows[1]['pick_round']);
        self::assertNull($rows[1]['pick_teamid']);
    }

    public function testGetCompletedTradeItemsFallsBackToPickHistoryRow(): void
    {
        $historyPickId = 990000001;
        $this->insertRow('ibl_draft_picks_history', [
            'pickid' => $historyPickId,
            'ownerofpick' => 'Team K',
            'owner_teamid' => 2,
            'teampick' => 'Team M',
            'teampick_teamid' => 5,
            'year' => 2009,
            'round' => 2,
        ]);
        $offerId = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($offerId, $historyPickId, \Trading\TradeItemType::DraftPick->value, 'Team K', 'Team L', 'completed', 2008);

        $rows = array_values(array_filter(
            $this->repo->getCompletedTradeItems(2008),
            static fn (array $row): bool => $row['tradeofferid'] === $offerId,
        ));

        self::assertCount(1, $rows);
        self::assertSame(2009, $rows[0]['pick_year']);
        self::assertSame(2, $rows[0]['pick_round']);
        self::assertSame(5, $rows[0]['pick_teamid']);
    }

    public function testGetCompletedTradeItemsReturnsNullPickFieldsWhenPickInNeitherTable(): void
    {
        $missingPickId = 990000002;
        $offerId = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($offerId, $missingPickId, \Trading\TradeItemType::DraftPick->value, 'Team K', 'Team L', 'completed', 2008);

        $rows = array_values(array_filter(
            $this->repo->getCompletedTradeItems(2008),
            static fn (array $row): bool => $row['tradeofferid'] === $offerId,
        ));

        self::assertCount(1, $rows);
        self::assertNull($rows[0]['pick_year']);
        self::assertNull($rows[0]['pick_round']);
        self::assertNull($rows[0]['pick_teamid']);
    }

    // ── getAllPlayerDepthCharts ──────────────────────────────────

    public function testGetAllPlayerDepthChartsReturnsDcColumnsKeyedByPid(): void
    {
        $this->insertTestPlayer(200000070, 'DB Test Depth Chart', [
            'teamid' => 20,
            'ordinal' => 579,
            'dc_pg_depth' => 0,
            'dc_sg_depth' => 0,
            'dc_sf_depth' => 0,
            'dc_pf_depth' => 0,
            'dc_c_depth' => 1,
            'dc_can_play_in_game' => 1,
            'dc_minutes' => 40,
            'dc_of' => 0,
            'dc_df' => 0,
            'dc_oi' => 2,
            'dc_di' => 0,
            'dc_bh' => 0,
        ]);

        $result = $this->repo->getAllPlayerDepthCharts();

        self::assertArrayHasKey(200000070, $result);
        self::assertSame([
            'pid' => 200000070,
            'teamid' => 20,
            'ordinal' => 579,
            'dc_teamid' => null,
            'dc_pg_depth' => 0,
            'dc_sg_depth' => 0,
            'dc_sf_depth' => 0,
            'dc_pf_depth' => 0,
            'dc_c_depth' => 1,
            'dc_can_play_in_game' => 1,
            'dc_minutes' => 40,
            'dc_of' => 0,
            'dc_df' => 0,
            'dc_oi' => 2,
            'dc_di' => 0,
            'dc_bh' => 0,
        ], $result[200000070]);
    }

    public function testGetAllPlayerDepthChartsExcludesZeroPidRows(): void
    {
        $existing = $this->db->query('SELECT COUNT(*) AS n FROM ibl_plr WHERE pid = 0');
        self::assertInstanceOf(\mysqli_result::class, $existing);
        $row = $existing->fetch_assoc();
        if (!is_array($row) || (int) $row['n'] === 0) {
            $this->insertTestPlayer(0, 'DB Test Empty Slot', [
                'teamid' => 20,
                'ordinal' => 583,
                'dc_minutes' => 30,
                'uuid' => 'test-000000000-0000-000000000099',
            ]);
        }
        $this->insertTestPlayer(200000071, 'DB Test Real Player', ['teamid' => 20, 'ordinal' => 580]);

        $result = $this->repo->getAllPlayerDepthCharts();

        self::assertArrayNotHasKey(0, $result);
        self::assertArrayHasKey(200000071, $result);
    }

    // ── ordinal / droptime and the pre-FA snapshot ──────────────

    private function currentSeasonEndingYear(): int
    {
        $stmt = $this->db->prepare("SELECT setting_value FROM `ibl_settings` WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'");
        self::assertNotFalse($stmt);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();
        self::assertIsArray($row);

        return (int) $row['setting_value'];
    }

    private function insertSnapshotRow(int $pid, int $year, string $phase, int $teamid, int $ordinal, ?string $createdAt = null): void
    {
        $row = [
            'pid' => $pid,
            'name' => 'Snapshot Player',
            'season_year' => $year,
            'snapshot_phase' => $phase,
            'source_archive' => $phase,
            'teamid' => $teamid,
            'ordinal' => $ordinal,
        ];
        if ($createdAt !== null) {
            $row['created_at'] = $createdAt;
        }
        $this->insertRow('ibl_plr_snapshots', $row);
    }

    /** The DB's own reading of a timestamp literal, so the session time zone cannot skew the test. */
    private function unixTime(string $timestamp): int
    {
        $stmt = $this->db->prepare('SELECT UNIX_TIMESTAMP(?) AS t');
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $timestamp);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();
        self::assertIsArray($row);

        return (int) $row['t'];
    }

    public function testSeasonStartIsTheFirstSnapshotOfTheSeason(): void
    {
        $year = $this->currentSeasonEndingYear();
        $this->insertTestPlayer(200000077, 'DB Test Season Start', ['teamid' => 9, 'ordinal' => 400]);
        $this->insertSnapshotRow(200000077, $year, 'preseason', 9, 400, '2001-02-03 04:05:06');
        $this->insertSnapshotRow(200000077, $year, 'mid-season', 9, 400, '2001-03-03 04:05:06');

        self::assertSame($this->unixTime('2001-02-03 04:05:06'), $this->repo->getSeasonStartTimestamp());
    }

    public function testSeasonStartSkipsThePreFaSnapshotAndOtherSeasons(): void
    {
        $year = $this->currentSeasonEndingYear();
        $this->insertTestPlayer(200000078, 'DB Test Season Start Skip', ['teamid' => 9, 'ordinal' => 400]);
        $this->insertSnapshotRow(200000078, $year, 'offseason-prefa', 9, 400, '2000-01-01 00:00:00');
        $this->insertSnapshotRow(200000078, $year - 1, 'preseason', 9, 400, '2000-01-02 00:00:00');
        $this->insertSnapshotRow(200000078, $year, 'preseason', 9, 400, '2000-06-01 00:00:00');

        self::assertSame($this->unixTime('2000-06-01 00:00:00'), $this->repo->getSeasonStartTimestamp());
    }

    public function testSeasonStartIsZeroWhenTheSeasonHasNoSnapshot(): void
    {
        $stmt = $this->db->prepare("DELETE FROM `ibl_settings` WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'");
        self::assertNotFalse($stmt);
        $stmt->execute();
        $stmt->close();
        $this->insertTestPlayer(200000079, 'DB Test Season Start None', ['teamid' => 9, 'ordinal' => 400]);
        $this->insertSnapshotRow(200000079, 0, 'offseason-prefa', 9, 400, '2000-01-01 00:00:00');

        self::assertSame(0, $this->repo->getSeasonStartTimestamp());
    }

    public function testGetAllPlayerChangeableFieldsIncludesOrdinalAndDroptime(): void
    {
        $this->insertTestPlayer(200000071, 'DB Test Released Player', ['teamid' => 4, 'ordinal' => 1000, 'droptime' => 12345]);

        $player = $this->repo->getAllPlayerChangeableFields()[200000071];

        self::assertSame(1000, $player['ordinal']);
        self::assertSame(12345, $player['droptime']);
    }

    public function testGetPreFaSnapshotReturnsTeamAndOrdinalByPid(): void
    {
        $this->insertTestPlayer(200000072, 'DB Test PreFa Player', ['teamid' => 9, 'ordinal' => 400]);
        $this->insertSnapshotRow(200000072, $this->currentSeasonEndingYear(), 'offseason-prefa', 5, 130);

        $snapshot = $this->repo->getPreFaSnapshot();

        self::assertSame(['teamid' => 5, 'ordinal' => 130], $snapshot[200000072]);
    }

    public function testGetPreFaSnapshotIgnoresOtherPhasesAndYears(): void
    {
        $year = $this->currentSeasonEndingYear();
        $this->insertTestPlayer(200000073, 'DB Test Other Snapshot', ['teamid' => 9, 'ordinal' => 400]);
        $this->insertSnapshotRow(200000073, $year, 'end-of-season', 5, 130);
        $this->insertSnapshotRow(200000073, $year - 1, 'offseason-prefa', 6, 160);

        self::assertSame([], $this->repo->getPreFaSnapshot());
    }

    public function testGetPreFaSnapshotReturnsEveryRowForTheSeason(): void
    {
        $year = $this->currentSeasonEndingYear();
        $this->insertTestPlayer(200000074, 'DB Test PreFa First', ['teamid' => 9, 'ordinal' => 400]);
        $this->insertTestPlayer(200000075, 'DB Test PreFa Second', ['teamid' => 9, 'ordinal' => 401]);
        $this->insertSnapshotRow(200000074, $year, 'offseason-prefa', 5, 130);
        $this->insertSnapshotRow(200000075, $year, 'offseason-prefa', 7, 190);

        $snapshot = $this->repo->getPreFaSnapshot();

        self::assertSame(['teamid' => 5, 'ordinal' => 130], $snapshot[200000074]);
        self::assertSame(['teamid' => 7, 'ordinal' => 190], $snapshot[200000075]);
    }

    public function testGetPreFaSnapshotUsesSeasonZeroWhenSettingIsMissing(): void
    {
        $stmt = $this->db->prepare("DELETE FROM `ibl_settings` WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'");
        self::assertNotFalse($stmt);
        $stmt->execute();
        $stmt->close();
        $this->insertTestPlayer(200000076, 'DB Test PreFa No Setting', ['teamid' => 9, 'ordinal' => 400]);
        $this->insertSnapshotRow(200000076, 0, 'offseason-prefa', 5, 130);

        self::assertSame([200000076 => ['teamid' => 5, 'ordinal' => 130]], $this->repo->getPreFaSnapshot());
    }
}
