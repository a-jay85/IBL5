<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;

use ComparePlayers\ComparePlayersRepository;
use ComparePlayers\ComparePlayersService;
use ComparePlayers\ComparePlayersView;
use Database\BaseMysqliRepository;
use League\LeagueContext;

/**
 * Tests ComparePlayersRepository against real MariaDB — player name listings
 * with pipe/no-starter filtering, and player lookups with team color JOINs.
 */
#[Group('database')]
class ComparePlayersRepositoryTest extends DatabaseTestCase
{
    private const SEASON_2007 = [
        'games' => 70, 'minutes' => 2400, 'fgm' => 500, 'fga' => 1100, 'ftm' => 200, 'fta' => 250,
        'tgm' => 90, 'tga' => 240, 'orb' => 60, 'reb' => 310, 'ast' => 410, 'stl' => 110,
        'tvr' => 150, 'blk' => 30, 'pf' => 170, 'pts' => 1290,
    ];
    private const SEASON_2008 = [
        'games' => 80, 'minutes' => 2800, 'fgm' => 600, 'fga' => 1300, 'ftm' => 300, 'fta' => 360,
        'tgm' => 100, 'tga' => 270, 'orb' => 75, 'reb' => 365, 'ast' => 480, 'stl' => 125,
        'tvr' => 175, 'blk' => 45, 'pf' => 190, 'pts' => 1600,
    ];
    private const TWO_SEASON_TOTALS = [
        'car_gm' => 150, 'car_min' => 5200, 'car_fgm' => 1100, 'car_fga' => 2400, 'car_ftm' => 500,
        'car_fta' => 610, 'car_3gm' => 190, 'car_3ga' => 510, 'car_orb' => 135, 'car_drb' => 540,
        'car_reb' => 675, 'car_ast' => 890, 'car_stl' => 235, 'car_tvr' => 325, 'car_blk' => 75,
        'car_pf' => 360, 'car_pts' => 2890,
    ];
    private const CORRUPT_CAREER = [
        'car_gm' => 83, 'car_min' => 1, 'car_fgm' => 81532, 'car_fga' => 1700, 'car_ftm' => 444,
        'car_fta' => 394, 'car_3gm' => 716, 'car_3ga' => 859, 'car_pts' => 164224,
    ];

    private ComparePlayersRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new ComparePlayersRepository($this->db);
    }

    protected function tearDown(): void
    {
        BaseMysqliRepository::clearSharedLeagueContext();
        parent::tearDown();
    }

    // ── getListedPlayers / getPlayerByPid ───────────────────────

    public function testGetListedPlayersReturnsNonEmptyArray(): void
    {
        $this->insertTestPlayer(200090110, 'Compare Listed', ['ordinal' => 1, 'retired' => 0, 'age' => 27, 'draftyear' => 2004]);

        $rows = $this->listedRowsNamed('Compare Listed');

        self::assertSame(
            [['pid' => 200090110, 'name' => 'Compare Listed', 'retired' => 0, 'age' => 27, 'draftyear' => 2004, 'name_count' => 1]],
            $rows
        );
    }

    public function testGetListedPlayersExcludesNoStarterAndZeroOrdinal(): void
    {
        $this->insertTestPlayer(200090111, '(no starter)', ['ordinal' => 1]);
        $this->insertTestPlayer(200090112, 'Zero Ordinal', ['ordinal' => 0]);

        $names = array_column($this->repo->getListedPlayers(), 'name');

        self::assertNotContains('(no starter)', $names);
        self::assertNotContains('Zero Ordinal', $names);
    }

    public function testGetListedPlayersCountsNamesakesIgnoringCase(): void
    {
        $this->insertTestPlayer(200090113, 'Shared Plyr', ['ordinal' => 1, 'retired' => 1]);
        $this->insertTestPlayer(200090114, 'shared plyr', ['ordinal' => 1, 'retired' => 0]);
        $this->insertTestPlayer(200090115, 'Solo Plyr', ['ordinal' => 1]);

        $shared = $this->listedRowsNamed('Shared Plyr');
        $solo = $this->listedRowsNamed('Solo Plyr');

        self::assertSame([200090113, 200090114], array_column($shared, 'pid'));
        self::assertSame([2, 2], array_column($shared, 'name_count'));
        self::assertSame([1], array_column($solo, 'name_count'));
    }

    public function testGetListedPlayersCountsUnlistedNamesake(): void
    {
        $this->insertTestPlayer(200090116, 'Hidden Twin', ['ordinal' => 0]);
        $this->insertTestPlayer(200090117, 'Hidden Twin', ['ordinal' => 1]);

        $rows = $this->listedRowsNamed('Hidden Twin');

        self::assertSame([200090117], array_column($rows, 'pid'));
        self::assertSame([2], array_column($rows, 'name_count'));
    }

    public function testGetPlayerByPidReturnsRetiredNamesake(): void
    {
        $this->insertTestPlayer(200090118, 'Shared Plyr', ['retired' => 1]);
        $this->insertTestPlayer(200090119, 'Shared Plyr', ['retired' => 0]);

        $byPid = $this->repo->getPlayerByPid(200090118);
        $byName = $this->repo->getPlayerByName('Shared Plyr');

        self::assertNotNull($byPid);
        self::assertSame(200090118, $byPid['pid']);
        self::assertNotNull($byName);
        self::assertSame(200090119, $byName['pid']);
    }

    public function testComparePlayersResolvesEachNamesakeLabelToItsOwnPid(): void
    {
        $this->setSeasonEndingYear(2009);
        $pids = [200090120, 200090121, 200090122];
        $this->insertTestPlayer(200090120, 'Shared Plyr', ['ordinal' => 1, 'retired' => 0, 'age' => 27]);
        $this->insertTestPlayer(200090121, 'Shared Plyr', ['ordinal' => 1, 'retired' => 1, 'age' => 40, 'draftyear' => 1983]);
        $this->insertTestPlayer(200090122, 'Shared Plyr', ['ordinal' => 1, 'retired' => 1, 'age' => 40, 'draftyear' => 1985]);
        $service = new ComparePlayersService($this->repo);

        $labels = array_values(array_filter(
            $service->getPlayerLabels(),
            static fn (string $label): bool => str_starts_with($label, 'Shared Plyr (')
        ));

        self::assertSame([
            'Shared Plyr (active, age 27)',
            'Shared Plyr (retired, age 40, drafted 1983)',
            'Shared Plyr (retired, age 40, drafted 1985)',
        ], $labels);
        foreach ($labels as $index => $label) {
            $result = $service->comparePlayers($label, $label);
            self::assertNotNull($result, $label);
            self::assertSame($pids[$index], $result['player1']['pid'], $label);
        }
    }

    // ── getPlayerByName ─────────────────────────────────────────

    public function testGetPlayerByNameReturnsPlayerWithTeamColors(): void
    {
        $this->insertTestPlayer(200090005, 'Compare Lookup', ['teamid' => 1]);

        $result = $this->repo->getPlayerByName('Compare Lookup');

        self::assertNotNull($result);
        self::assertSame(200090005, $result['pid']);
        self::assertSame('Compare Lookup', $result['name']);
        self::assertArrayHasKey('team_city', $result);
        self::assertArrayHasKey('color1', $result);
        self::assertArrayHasKey('color2', $result);
    }

    public function testGetPlayerByNameIgnoresLetterCase(): void
    {
        $this->insertTestPlayer(200090101, 'Compare CaseTest');

        $result = $this->repo->getPlayerByName('compare casetest');

        self::assertNotNull($result);
        self::assertSame(200090101, $result['pid']);
    }

    public function testGetPlayerByNameMatchesNameWithApostrophe(): void
    {
        $this->insertTestPlayer(200090102, "O'Compare Lookup");

        $result = $this->repo->getPlayerByName("O'Compare Lookup");

        self::assertNotNull($result);
        self::assertSame(200090102, $result['pid']);
    }

    public function testGetPlayerByNameReturnsTeamname(): void
    {
        $this->insertTestPlayer(200090103, 'Compare TeamName', ['teamid' => 1]);

        $result = $this->repo->getPlayerByName('Compare TeamName');

        self::assertNotNull($result);
        self::assertSame('Metros', $result['teamname']);
    }

    public function testGetPlayerByNamePrefersActiveOverOlderRetiredNamesake(): void
    {
        $this->insertTestPlayer(200090104, 'Compare Namesake', ['retired' => 1]);
        $this->insertTestPlayer(200090105, 'Compare Namesake', ['retired' => 0]);

        $result = $this->repo->getPlayerByName('Compare Namesake');

        self::assertNotNull($result);
        self::assertSame(200090105, $result['pid']);
    }

    public function testGetPlayerByNamePrefersActiveOverNewerRetiredNamesake(): void
    {
        $this->insertTestPlayer(200090106, 'Compare Namesake', ['retired' => 0]);
        $this->insertTestPlayer(200090107, 'Compare Namesake', ['retired' => 1]);

        $result = $this->repo->getPlayerByName('Compare Namesake');

        self::assertNotNull($result);
        self::assertSame(200090106, $result['pid']);
    }

    public function testGetPlayerByNamePicksNewestPidWhenAllNamesakesRetired(): void
    {
        $this->insertTestPlayer(200090108, 'Compare Namesake', ['retired' => 1]);
        $this->insertTestPlayer(200090109, 'Compare Namesake', ['retired' => 1]);

        $result = $this->repo->getPlayerByName('Compare Namesake');

        self::assertNotNull($result);
        self::assertSame(200090109, $result['pid']);
    }

    public function testGetPlayerByNameReturnsNullForUnknown(): void
    {
        $result = $this->repo->getPlayerByName('NoSuchPlayer999999');

        self::assertNull($result);
    }

    // ── getPlayerByName career totals ───────────────────────────

    public function testGetPlayerByNameKeepsCareerTotalsThatAlreadyMatchHistory(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertPlayerWithTwoSeasons(200090006, 'Compare Matching', self::TWO_SEASON_TOTALS);

        $result = $this->repo->getPlayerByName('Compare Matching');

        $this->assertCareerTotals(self::TWO_SEASON_TOTALS, $result);
        self::assertNotNull($result);
        self::assertSame(200090006, $result['pid']);
        self::assertSame('Compare Matching', $result['name']);
        self::assertSame(1, $result['teamid']);
    }

    public function testGetPlayerByNameReplacesCorruptCareerColumnsWithHistoryTotals(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertPlayerWithTwoSeasons(200090007, 'Compare Corrupt', self::CORRUPT_CAREER);
        $this->insertTestPlayer(200090008, 'Compare Other');
        $this->insertPlayedSeason(200090008, 'Compare Other', 2008);

        $result = $this->repo->getPlayerByName('Compare Corrupt');

        $this->assertCareerTotals(self::TWO_SEASON_TOTALS, $result);
    }

    public function testGetPlayerByNameReturnsZeroCareerTotalsForPlayerWithoutHistory(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200090009, 'Compare Rookie', ['car_gm' => 39]);

        $result = $this->repo->getPlayerByName('Compare Rookie');

        $this->assertCareerTotals(array_fill_keys(array_keys(self::TWO_SEASON_TOTALS), 0), $result);
    }

    public function testGetPlayerByNameCountsTradedPlayerSeasonsOnce(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200090010, 'Compare Traded', ['teamid' => 3]);
        $this->insertPlayedSeason(200090010, 'Compare Traded', 2007, [...self::SEASON_2007, 'teamid' => 1]);
        $this->insertPlayedSeason(200090010, 'Compare Traded', 2008, [...self::SEASON_2008, 'teamid' => 2]);

        $result = $this->repo->getPlayerByName('Compare Traded');

        $this->assertCareerTotals(self::TWO_SEASON_TOTALS, $result);
    }

    public function testGetPlayerByNameLeavesOutSeasonInProgress(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertPlayerWithTwoSeasons(200090011, 'Compare Current', []);
        $this->insertPlayedSeason(200090011, 'Compare Current', 2009, ['games' => 20]);

        $result = $this->repo->getPlayerByName('Compare Current');

        $this->assertCareerTotals(self::TWO_SEASON_TOTALS, $result);
    }

    public function testGetPlayerByNameAddsFinishedSeasonOnceEndingYearAdvances(): void
    {
        $this->setSeasonEndingYear(2010);
        $this->insertPlayerWithTwoSeasons(200090012, 'Compare Advance', []);
        $this->insertPlayedSeason(200090012, 'Compare Advance', 2009, ['games' => 20]);

        $result = $this->repo->getPlayerByName('Compare Advance');

        self::assertNotNull($result);
        self::assertSame(170, $result['car_gm']);
        self::assertSame(3640, $result['car_pts']);
    }

    public function testGetPlayerByNameThrowsWhenSeasonEndingYearIsMissing(): void
    {
        $this->insertPlayerWithTwoSeasons(200090013, 'Compare NoSetting', []);
        $this->deleteSeasonEndingYear();

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIsOrContains('Current Season Ending Year');

        $this->repo->getPlayerByName('Compare NoSetting');
    }

    #[DataProvider('settingValuesThatAreNotAYear')]
    public function testGetPlayerByNameThrowsWhenSeasonEndingYearIsNotAYear(string $value): void
    {
        $this->insertPlayerWithTwoSeasons(200090025, 'Compare BadSetting', []);
        // trg_season_rollover rejects these values on UPDATE, so the row is deleted and inserted.
        $this->deleteSeasonEndingYear();
        $this->setSeasonEndingYearValue($value);

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIsOrContains('Current Season Ending Year');

        $this->repo->getPlayerByName('Compare BadSetting');
    }

    /**
     * @return array<string, array{string}>
     */
    public static function settingValuesThatAreNotAYear(): array
    {
        return [
            'empty' => [''],
            'text' => ['abc'],
            'zero' => ['0'],
            'year with text after it' => ['2009x'],
        ];
    }

    #[DataProvider('exhibitionPhases')]
    public function testGetPlayerByNameLeavesOutSeasonWithOnlyExhibitionGames(string $phase): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200090016, 'Compare Exhibition');
        $this->insertHistRow(200090016, 'Compare Exhibition', 2008, ['games' => 11]);
        $this->insertSnapshot(200090016, 'Compare Exhibition', 2008, $phase, 11);

        $result = $this->repo->getPlayerByName('Compare Exhibition');

        $this->assertCareerTotals(array_fill_keys(array_keys(self::TWO_SEASON_TOTALS), 0), $result);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function exhibitionPhases(): array
    {
        return [
            'HEAT' => ['heat'],
            'after HEAT' => ['post-heat'],
            'HEAT round' => ['heat-finals'],
            'camp' => ['pre-training-camp'],
            'after preseason' => ['post-preseason'],
            'preseason day' => ['preseason-1'],
            'preseason' => ['preseason'],
            'offseason' => ['offseason-postdraft'],
        ];
    }

    public function testGetPlayerByNameKeepsRealSeasonBesideHeatOnlySeason(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertPlayerWithTwoSeasons(200090017, 'Compare HeatFirst', []);
        $this->insertSnapshot(200090017, 'Compare HeatFirst', 2008, 'post-heat', 9);
        $this->insertHistRow(200090017, 'Compare HeatFirst', 2006, ['games' => 9]);
        $this->insertSnapshot(200090017, 'Compare HeatFirst', 2006, 'post-heat', 9);

        $result = $this->repo->getPlayerByName('Compare HeatFirst');

        $this->assertCareerTotals(self::TWO_SEASON_TOTALS, $result);
    }

    public function testGetPlayerByNameLeavesOutSeasonWhoseRealRowHasNoGames(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertTestPlayer(200090018, 'Compare Benched');
        $this->insertHistRow(200090018, 'Compare Benched', 2008, ['games' => 5]);
        $this->insertSnapshot(200090018, 'Compare Benched', 2008, 'post-heat', 5);
        $this->insertSnapshot(200090018, 'Compare Benched', 2008, 'finals', 0);

        $result = $this->repo->getPlayerByName('Compare Benched');

        self::assertNotNull($result);
        self::assertSame(0, $result['car_gm']);
    }

    public function testGetPlayerByNameKeepsStoredCareerTotalsInOlympics(): void
    {
        $this->insertRow('ibl_olympics_plr', [
            'pid' => 200090019,
            'name' => 'Compare Olympian',
            'uuid' => 'test-200090019-0000-000000000001',
            ...self::TWO_SEASON_TOTALS,
        ]);
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn(true);
        BaseMysqliRepository::setSharedLeagueContext($context);

        $result = $this->repo->getPlayerByName('Compare Olympian');

        $this->assertCareerTotals(self::TWO_SEASON_TOTALS, $result);
    }

    public function testComparisonRendersHistoryTotalsForCorruptCareerRow(): void
    {
        $this->setSeasonEndingYear(2009);
        $this->insertPlayerWithTwoSeasons(200090014, 'Compare Matching', self::TWO_SEASON_TOTALS);
        $this->insertPlayerWithTwoSeasons(200090015, 'Compare Corrupt', self::CORRUPT_CAREER);

        $comparison = (new ComparePlayersService($this->repo))
            ->comparePlayers('Compare Corrupt', 'Compare Matching');
        self::assertNotNull($comparison);
        $html = (new ComparePlayersView())->renderComparisonResults($comparison);

        self::assertStringContainsString('<td>2890</td>', $html);
        self::assertStringNotContainsString('164224', $html);
    }

    /**
     * @return list<array{pid: int, name: string, retired: int, age: int|null, draftyear: int|null, name_count: int}>
     */
    private function listedRowsNamed(string $name): array
    {
        return array_values(array_filter(
            $this->repo->getListedPlayers(),
            static fn (array $row): bool => strcasecmp($row['name'], $name) === 0
        ));
    }

    /**
     * @param array<string, int> $careerColumns Stored ibl_plr.car_* values
     */
    private function insertPlayerWithTwoSeasons(int $pid, string $name, array $careerColumns): void
    {
        $this->insertTestPlayer($pid, $name, $careerColumns);
        $this->insertPlayedSeason($pid, $name, 2007, self::SEASON_2007);
        $this->insertPlayedSeason($pid, $name, 2008, self::SEASON_2008);
    }

    /**
     * A history season backed by the regular-season snapshot the refresh would have read.
     *
     * @param array<string, int> $overrides ibl_hist column overrides
     */
    private function insertPlayedSeason(int $pid, string $name, int $year, array $overrides = []): void
    {
        $this->insertHistRow($pid, $name, $year, $overrides);
        $this->insertSnapshot($pid, $name, $year, 'reg-sim20', $overrides['games'] ?? 50);
    }

    private function insertSnapshot(int $pid, string $name, int $year, string $phase, int $games): void
    {
        $this->insertRow('ibl_plr_snapshots', [
            'pid' => $pid,
            'name' => $name,
            'season_year' => $year,
            'snapshot_phase' => $phase,
            'source_archive' => 'test',
            'teamid' => 1,
            'stats_gm' => $games,
        ]);
    }

    private function setSeasonEndingYear(int $year): void
    {
        $this->setSeasonEndingYearValue((string) $year);
    }

    private function deleteSeasonEndingYear(): void
    {
        $this->db->query(
            "DELETE FROM ibl_settings WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'"
        );
    }

    private function setSeasonEndingYearValue(string $value): void
    {
        $stmt = $this->db->prepare(
            "INSERT INTO ibl_settings (setting_key, setting_value, league)
            VALUES ('Current Season Ending Year', ?, 'ibl')
            ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)"
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $value);
        $stmt->execute();
        $stmt->close();
    }

    /**
     * @param array<string, int> $expected
     * @param array<string, mixed>|null $row
     */
    private function assertCareerTotals(array $expected, ?array $row): void
    {
        self::assertNotNull($row);
        foreach ($expected as $key => $value) {
            self::assertSame($value, $row[$key], $key);
        }
    }
}
