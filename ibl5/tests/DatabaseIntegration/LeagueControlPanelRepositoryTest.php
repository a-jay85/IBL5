<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use JsbParser\JsbImportRepository;
use League\League;
use League\LeagueContext;
use PHPUnit\Framework\Attributes\Group;

use LeagueControlPanel\LeagueControlPanelRepository;

#[Group('database')]
class LeagueControlPanelRepositoryTest extends DatabaseTestCase
{
    private LeagueControlPanelRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new LeagueControlPanelRepository($this->db);
    }

    public function testGetSettingReturnsValue(): void
    {
        $value = $this->repo->getSetting('Phase');

        self::assertSame('Regular Season', $value);
    }

    public function testGetSettingReturnsNullForUnknown(): void
    {
        $value = $this->repo->getSetting('Nonexistent Setting');

        self::assertNull($value);
    }

    public function testGetBulkSettingsReturnsMultiple(): void
    {
        $settings = $this->repo->getBulkSettings(['Phase', 'Allow Trades']);

        self::assertCount(2, $settings);
        self::assertSame('Regular Season', $settings['Phase']);
        self::assertSame('Yes', $settings['Allow Trades']);
    }

    public function testGetBulkSettingsReturnsEmptyForEmptyInput(): void
    {
        $settings = $this->repo->getBulkSettings([]);

        self::assertSame([], $settings);
    }

    public function testGetSimLengthInDaysReturnsInt(): void
    {
        $days = $this->repo->getSimLengthInDays();

        self::assertSame(3, $days);
    }

    public function testUpdateSettingChangesValue(): void
    {
        $this->repo->updateSetting('Allow Trades', 'No');

        $value = $this->repo->getSetting('Allow Trades');
        self::assertSame('No', $value);
    }

    public function testSetSeasonPhaseUpdatesSetting(): void
    {
        $this->repo->setSeasonPhase('Playoffs');

        $value = $this->repo->getSetting('Current Season Phase');
        self::assertSame('Playoffs', $value);
    }

    public function testSetSeasonPhasePreseasonDisablesDraftLink(): void
    {
        $this->repo->setSeasonPhase('Preseason');

        $value = $this->repo->getSetting('Current Season Phase');
        self::assertSame('Preseason', $value);

        $draftLink = $this->repo->getSetting('Show Draft Link');
        self::assertSame('Off', $draftLink);
    }

    public function testSetSimLengthInDaysUpdatesValue(): void
    {
        $this->repo->setSimLengthInDays(5);

        $value = $this->repo->getSimLengthInDays();
        self::assertSame(5, $value);
    }

    public function testSetAllowTradesUpdatesValue(): void
    {
        $this->repo->setAllowTrades('No');

        $value = $this->repo->getSetting('Allow Trades');
        self::assertSame('No', $value);
    }

    public function testSetAllowWaiversUpdatesValue(): void
    {
        $this->repo->setAllowWaivers('No');

        $value = $this->repo->getSetting('Allow Waiver Moves');
        self::assertSame('No', $value);
    }

    public function testResetAllStarVotingClearsVotes(): void
    {
        $result = $this->repo->resetAllStarVoting();

        self::assertTrue($result);

        $asgVoting = $this->repo->getSetting('ASG Voting');
        self::assertSame('Yes', $asgVoting);
    }

    public function testResetEndOfYearVotingClearsVotes(): void
    {
        $result = $this->repo->resetEndOfYearVoting();

        self::assertTrue($result);

        $eoyVoting = $this->repo->getSetting('EOY Voting');
        self::assertSame('Yes', $eoyVoting);
    }

    public function testResetAllContractExtensionsZeroesFlags(): void
    {
        // Set a non-zero value first
        $this->db->query("UPDATE ibl_team_info SET used_extension_this_season = 1 WHERE teamid = 1");

        $result = $this->repo->resetAllContractExtensions();
        self::assertTrue($result);

        $stmt = $this->db->prepare("SELECT used_extension_this_season FROM ibl_team_info WHERE teamid = 1");
        self::assertNotFalse($stmt);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(0, $row['used_extension_this_season']);
    }

    public function testResetAllMlesAndLlesResetsFlags(): void
    {
        // Set to 0 first
        $this->db->query("UPDATE ibl_team_info SET has_mle = 0, has_lle = 0 WHERE teamid = 1");

        $result = $this->repo->resetAllMlesAndLles();
        self::assertTrue($result);

        $stmt = $this->db->prepare("SELECT has_mle, has_lle FROM ibl_team_info WHERE teamid = 1");
        self::assertNotFalse($stmt);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(1, $row['has_mle']);
        self::assertSame(1, $row['has_lle']);
    }

    public function testSetFreeAgencyNotificationsUpdatesValue(): void
    {
        $this->repo->setFreeAgencyNotifications('No');

        $value = $this->repo->getSetting('Free Agency Notifications');
        self::assertSame('No', $value);
    }

    public function testActivateTriviaModeUpdatesValue(): void
    {
        $this->repo->activateTriviaMode();

        $value = $this->repo->getSetting('Trivia Mode');
        self::assertSame('On', $value);
    }

    public function testDeactivateTriviaModeUpdatesValue(): void
    {
        $this->repo->activateTriviaMode();
        $this->repo->deactivateTriviaMode();

        $value = $this->repo->getSetting('Trivia Mode');
        self::assertSame('Off', $value);
    }

    // ── setShowDraftLink ────────────────────────────────────────

    public function testSetShowDraftLinkUpdatesSetting(): void
    {
        $this->repo->setShowDraftLink('On');

        $value = $this->repo->getSetting('Show Draft Link');
        self::assertSame('On', $value);
    }

    // ── setWaiversToFreeAgents ──────────────────────────────────

    public function testSetWaiversToFreeAgentsMovesPlayers(): void
    {
        $this->insertTestPlayer(200100030, 'Waiver Player B10', [
            'teamid' => 1,
            'ordinal' => 970,
            'retired' => 0,
            'bird' => 3,
        ]);

        $this->repo->setWaiversToFreeAgents();

        $stmt = $this->db->prepare("SELECT teamid, bird FROM ibl_plr WHERE pid = ?");
        self::assertNotFalse($stmt);
        $pid = 200100030;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(0, $row['teamid']);
        self::assertSame(0, $row['bird']);
    }

    public function testSetWaiversToFreeAgentsClearsDcTeamid(): void
    {
        $this->insertTestPlayer(200100038, 'Waived Stamped B10', ['teamid' => 4, 'ordinal' => 1000, 'dc_teamid' => 4]);

        $this->repo->setWaiversToFreeAgents();

        $stmt = $this->db->prepare('SELECT teamid, dc_teamid FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $pid = 200100038;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(League::FREE_AGENTS_TEAMID, $row['teamid']);
        self::assertNull($row['dc_teamid']);
    }

    public function testSetWaiversToFreeAgentsKeepsDcTeamidOnRosterRow(): void
    {
        $this->insertTestPlayer(200100039, 'Roster Stamped B10', ['teamid' => 4, 'ordinal' => 960, 'dc_teamid' => 4]);

        $this->repo->setWaiversToFreeAgents();

        $stmt = $this->db->prepare('SELECT teamid, dc_teamid FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $pid = 200100039;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(4, $row['teamid']);
        self::assertSame(4, $row['dc_teamid']);
    }

    // ── deleteOutdatedBuyoutsAndCash ─────────────────────────────

    public function testDeleteOutdatedBuyoutsAndCashDeletesFullyPaidBuyout(): void
    {
        // Buyout in final year with all future years zero — all obligations fulfilled, should be deleted
        $id = $this->insertCashConsideration(['cy' => 6, 'salary_yr1' => 500, 'salary_yr2' => 500]);

        $count = $this->repo->deleteOutdatedBuyoutsAndCash();

        self::assertSame(1, $count);
        self::assertNull($this->fetchCashConsiderationById($id));
    }

    public function testDeleteOutdatedBuyoutsAndCashDeletesAllZeroCash(): void
    {
        // Cash consideration with all salary years at zero — should be deleted
        $id = $this->insertCashConsideration(['cy' => 1, 'salary_yr1' => 0]);

        $count = $this->repo->deleteOutdatedBuyoutsAndCash();

        self::assertSame(1, $count);
        self::assertNull($this->fetchCashConsiderationById($id));
    }

    public function testDeleteOutdatedBuyoutsAndCashDeletesCurrentYearOnlyCash(): void
    {
        // Cash with money only in current year (salary_yr1) and no future years — should be deleted
        $id = $this->insertCashConsideration(['cy' => 1, 'salary_yr1' => -500, 'salary_yr2' => 0]);

        $count = $this->repo->deleteOutdatedBuyoutsAndCash();

        self::assertSame(1, $count);
        self::assertNull($this->fetchCashConsiderationById($id));
    }

    public function testDeleteOutdatedBuyoutsAndCashPreservesActiveBuyout(): void
    {
        // Buyout with money still owed in a future year — should NOT be deleted
        $id = $this->insertCashConsideration(['cy' => 2, 'salary_yr1' => 0, 'salary_yr2' => 300, 'salary_yr3' => 300]);

        $count = $this->repo->deleteOutdatedBuyoutsAndCash();

        self::assertSame(0, $count);
        self::assertNotNull($this->fetchCashConsiderationById($id));
    }

    public function testDeleteOutdatedBuyoutsAndCashPreservesActiveCashConsideration(): void
    {
        // Cash consideration with money owed in a future year — should NOT be deleted
        $id = $this->insertCashConsideration(['cy' => 1, 'salary_yr1' => 0, 'salary_yr2' => -500]);

        $count = $this->repo->deleteOutdatedBuyoutsAndCash();

        self::assertSame(0, $count);
        self::assertNotNull($this->fetchCashConsiderationById($id));
    }

    /**
     * Insert a row into ibl_cash_considerations (teamid=1, type='buyout') with given cy fields.
     * Returns the AUTO_INCREMENT id.
     *
     * @param array<string, int> $fields cy, salary_yr1..salary_yr6 overrides
     */
    private function insertCashConsideration(array $fields): int
    {
        $cy  = $fields['cy']  ?? 1;
        $salaryYr1 = $fields['salary_yr1'] ?? 0;
        $salaryYr2 = $fields['salary_yr2'] ?? 0;
        $salaryYr3 = $fields['salary_yr3'] ?? 0;
        $salaryYr4 = $fields['salary_yr4'] ?? 0;
        $salaryYr5 = $fields['salary_yr5'] ?? 0;
        $salaryYr6 = $fields['salary_yr6'] ?? 0;

        $stmt = $this->db->prepare(
            "INSERT INTO ibl_cash_considerations (teamid, type, label, cy, cyt, salary_yr1, salary_yr2, salary_yr3, salary_yr4, salary_yr5, salary_yr6)"
            . " VALUES (1, 'buyout', 'Test Buyout', ?, 6, ?, ?, ?, ?, ?, ?)"
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('iiiiiii', $cy, $salaryYr1, $salaryYr2, $salaryYr3, $salaryYr4, $salaryYr5, $salaryYr6);
        $stmt->execute();
        $id = (int) $this->db->insert_id;
        $stmt->close();

        return $id;
    }

    /**
     * @return array<string, mixed>|null
     */
    private function fetchCashConsiderationById(int $id): ?array
    {
        $stmt = $this->db->prepare("SELECT id FROM ibl_cash_considerations WHERE id = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        return is_array($row) ? $row : null;
    }

    // ── hasGeneratedAwardsForYear ──────────────────────────────────

    public function testHasGeneratedAwardsForYearReturnsTrueWhenMvpExists(): void
    {
        $this->insertRow('ibl_awards', [
            'year' => 2099,
            'award' => 'Most Valuable Player (1st)',
            'name' => 'Test Player',
        ]);

        self::assertTrue($this->repo->hasGeneratedAwardsForYear(2099));
    }

    public function testHasGeneratedAwardsForYearReturnsFalseWhenNoMvp(): void
    {
        self::assertFalse($this->repo->hasGeneratedAwardsForYear(2099));
    }

    // ── upsertAward ────────────────────────────────────────────────

    public function testUpsertAwardInsertsNewRow(): void
    {
        $affected = $this->repo->upsertAward(2098, 'LCP Pin Award', 'LCP Pin Player');

        self::assertSame(1, $affected);
        self::assertSame(1, $this->countAwardRows(2098, 'LCP Pin Award', 'LCP Pin Player'));
    }

    public function testUpsertAwardSameTripleDoesNotDuplicateRow(): void
    {
        $this->repo->upsertAward(2098, 'LCP Dup Award', 'LCP Dup Player');
        $this->repo->upsertAward(2098, 'LCP Dup Award', 'LCP Dup Player');

        self::assertSame(1, $this->countAwardRows(2098, 'LCP Dup Award', 'LCP Dup Player'));
    }

    public function testUpsertAwardDifferentNameSameYearAwardCreatesSecondRow(): void
    {
        $this->repo->upsertAward(2098, 'LCP Boundary Award', 'LCP Player One');
        $this->repo->upsertAward(2098, 'LCP Boundary Award', 'LCP Player Two');

        self::assertSame(2, $this->countAwardRows(2098, 'LCP Boundary Award'));
    }

    public function testUpsertAwardStoresApostropheNameVerbatim(): void
    {
        $this->repo->upsertAward(2098, 'LCP Quote Award', "D'Angelo Pin");

        self::assertSame(1, $this->countAwardRows(2098, 'LCP Quote Award', "D'Angelo Pin"));

        $year = 2098;
        $award = 'LCP Quote Award';
        $stmt = $this->db->prepare('SELECT name FROM ibl_awards WHERE year = ? AND award = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('is', $year, $award);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertIsArray($row);
        self::assertSame("D'Angelo Pin", $row['name']);
    }

    public function testUpsertAwardWritesSameRowAsJsbImportRepository(): void
    {
        $jsb = new JsbImportRepository($this->db);

        // Direction 1: LCP first, importer second. Same triple must collide on the award unique key.
        $this->repo->upsertAward(2098, 'Parity Award A', 'Parity Player');
        $jsb->upsertAward(2098, 'Parity Award A', 'Parity Player');
        self::assertSame(1, $this->countAwardRows(2098, 'Parity Award A', 'Parity Player'));

        // Direction 2: importer first, LCP second.
        $jsb->upsertAward(2098, 'Parity Award B', 'Parity Player');
        $this->repo->upsertAward(2098, 'Parity Award B', 'Parity Player');
        self::assertSame(1, $this->countAwardRows(2098, 'Parity Award B', 'Parity Player'));

        // Exact stored tuple for the LCP-written row.
        $year = 2098;
        $award = 'Parity Award A';
        $stmt = $this->db->prepare('SELECT year, award, name FROM ibl_awards WHERE year = ? AND award = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('is', $year, $award);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        self::assertSame(['year' => 2098, 'award' => 'Parity Award A', 'name' => 'Parity Player'], $row);
    }

    private function countAwardRows(int $year, string $award, ?string $name = null): int
    {
        if ($name === null) {
            $stmt = $this->db->prepare('SELECT COUNT(*) AS cnt FROM ibl_awards WHERE year = ? AND award = ?');
            self::assertNotFalse($stmt);
            $stmt->bind_param('is', $year, $award);
        } else {
            $stmt = $this->db->prepare('SELECT COUNT(*) AS cnt FROM ibl_awards WHERE year = ? AND award = ? AND name = ?');
            self::assertNotFalse($stmt);
            $stmt->bind_param('iss', $year, $award, $name);
        }
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertIsArray($row);

        return (int) $row['cnt'];
    }

    // ── getEoyVotesCastCount ───────────────────────────────────────

    public function testGetEoyVotesCastCountReturnsCorrectCount(): void
    {
        // CI seed has all 28 teams with eoy_vote = 'No Vote' by default
        // Set some votes to a non-default value
        $this->db->query("UPDATE ibl_team_info SET eoy_vote = '2026-01-15' WHERE teamid IN (1, 2, 3)");

        $count = $this->repo->getEoyVotesCastCount();

        self::assertSame(3, $count);
    }

    // ── setFreeAgencyFactorsForPfw ──────────────────────────────

    public function testSetFreeAgencyFactorsForPfwUpdatesTeamInfo(): void
    {
        $this->db->query("DELETE FROM ibl_standings WHERE teamid = 1");
        $this->insertRow('ibl_standings', [
            'teamid' => 1,
            'team_name' => 'Metros',
            'wins' => 42,
            'losses' => 8,
            'pct' => 0.840,
            'league_record' => '42-8',
            'conference' => 'East',
            'division' => 'Atlantic',
            'conf_record' => '25-5',
            'conf_gb' => 0.0,
            'div_record' => '12-0',
            'div_gb' => 0.0,
            'home_record' => '25-0',
            'away_record' => '17-8',
            'games_unplayed' => 0,
        ]);

        $this->repo->setFreeAgencyFactorsForPfw();

        $stmt = $this->db->prepare("SELECT contract_wins, contract_losses FROM ibl_team_info WHERE teamid = 1");
        self::assertNotFalse($stmt);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(42, $row['contract_wins']);
        self::assertSame(8, $row['contract_losses']);
    }

    // ── League-scoped (Olympics) tests ──────────────────────────

    public function testUpdateSettingOnlyUpdatesCorrectLeagueRow(): void
    {
        $olympicsContext = self::createStub(LeagueContext::class);
        $olympicsContext->method('getCurrentLeague')->willReturn(LeagueContext::LEAGUE_OLYMPICS);
        $olympicsRepo = new LeagueControlPanelRepository($this->db, $olympicsContext);

        $olympicsRepo->updateSetting('Sim Length in Days', '10');

        self::assertSame(10, $olympicsRepo->getSimLengthInDays());
        self::assertSame(3, $this->repo->getSimLengthInDays());
    }

    public function testSetSeasonPhaseOlympicsDoesNotResetIblShowDraftLink(): void
    {
        $this->repo->setShowDraftLink('On');
        self::assertSame('On', $this->repo->getSetting('Show Draft Link'));

        $olympicsContext = self::createStub(LeagueContext::class);
        $olympicsContext->method('getCurrentLeague')->willReturn(LeagueContext::LEAGUE_OLYMPICS);
        $olympicsRepo = new LeagueControlPanelRepository($this->db, $olympicsContext);

        $olympicsRepo->setSeasonPhase('Preseason');

        self::assertSame('On', $this->repo->getSetting('Show Draft Link'));
    }

    public function testGetActivePlayerNamesExcludesRetiredAndSortsAToZ(): void
    {
        $this->insertTestPlayer(200000901, 'ZZZ LCP Active', ['retired' => 0]);
        $this->insertTestPlayer(200000902, 'AAA LCP Active', ['retired' => 0]);
        $this->insertTestPlayer(200000903, 'MMM LCP Retired', ['retired' => 1]);

        $names = $this->repo->getActivePlayerNames();

        self::assertContains('AAA LCP Active', $names);
        self::assertContains('ZZZ LCP Active', $names);
        self::assertNotContains('MMM LCP Retired', $names);
        self::assertLessThan(
            array_search('ZZZ LCP Active', $names, true),
            array_search('AAA LCP Active', $names, true)
        );
    }

    // ── Pre-FA snapshot (offseason-prefa) ───────────────────────

    /**
     * @return list<array{pid: int, teamid: int, ordinal: int}>
     */
    private function preFaRows(int ...$pids): array
    {
        $year = (int) $this->repo->getSetting('Current Season Ending Year');
        $stmt = $this->db->prepare(
            "SELECT pid, teamid, ordinal FROM `ibl_plr_snapshots` WHERE season_year = ? AND snapshot_phase = 'offseason-prefa' ORDER BY pid"
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $rows = [];
        while (($row = $result->fetch_assoc()) !== null) {
            $pid = (int) $row['pid'];
            if ($pids === [] || in_array($pid, $pids, true)) {
                $rows[] = ['pid' => $pid, 'teamid' => (int) $row['teamid'], 'ordinal' => (int) $row['ordinal']];
            }
        }
        $stmt->close();

        return $rows;
    }

    private function seedPreFaPlayers(): void
    {
        $this->repo->updateSetting('Current Season Ending Year', '2027');
        $this->insertTestPlayer(200100701, 'PreFa Rostered', ['teamid' => 5, 'ordinal' => 130]);
        $this->insertTestPlayer(200100702, 'PreFa Waived', ['teamid' => 0, 'ordinal' => 1000]);
    }

    public function testSetSeasonPhaseFreeAgencyWritesPreFaSnapshot(): void
    {
        $this->seedPreFaPlayers();

        $this->repo->setSeasonPhase('Free Agency');

        self::assertSame([
            ['pid' => 200100701, 'teamid' => 5, 'ordinal' => 130],
            ['pid' => 200100702, 'teamid' => 0, 'ordinal' => 1000],
        ], $this->preFaRows(200100701, 200100702));
    }

    public function testSetSeasonPhaseFreeAgencyKeepsFirstSnapshot(): void
    {
        $this->seedPreFaPlayers();
        $this->repo->setSeasonPhase('Free Agency');

        $stmt = $this->db->prepare('UPDATE `ibl_plr` SET teamid = 9 WHERE pid = 200100701');
        self::assertNotFalse($stmt);
        $stmt->execute();
        $stmt->close();
        $this->repo->setSeasonPhase('Free Agency');

        self::assertSame([['pid' => 200100701, 'teamid' => 5, 'ordinal' => 130]], $this->preFaRows(200100701));
    }

    /**
     * A row another admin submit already wrote for the same (pid, season, phase) stays, and the
     * copy still writes every other player without a duplicate-key failure.
     */
    public function testSetSeasonPhaseFreeAgencyCopyToleratesRowWrittenByConcurrentSubmit(): void
    {
        $this->seedPreFaPlayers();
        $this->insertRow('ibl_plr_snapshots', [
            'pid' => 200100701,
            'name' => 'PreFa Rostered',
            'season_year' => 2027,
            'snapshot_phase' => 'offseason-prefa',
            'source_archive' => 'offseason-prefa',
            'teamid' => 9,
            'ordinal' => 250,
        ]);

        $this->repo->setSeasonPhase('Free Agency');

        self::assertSame([
            ['pid' => 200100701, 'teamid' => 9, 'ordinal' => 250],
            ['pid' => 200100702, 'teamid' => 0, 'ordinal' => 1000],
        ], $this->preFaRows(200100701, 200100702));
        self::assertSame('Free Agency', $this->repo->getSetting('Current Season Phase'));
    }

    public function testSetSeasonPhaseOtherPhaseWritesNoSnapshot(): void
    {
        $this->seedPreFaPlayers();

        $this->repo->setSeasonPhase('Draft');

        self::assertSame([], $this->preFaRows());
    }

    public function testSetSeasonPhaseFreeAgencyForOlympicsWritesNoSnapshot(): void
    {
        $this->seedPreFaPlayers();
        $olympicsContext = self::createStub(LeagueContext::class);
        $olympicsContext->method('getCurrentLeague')->willReturn(LeagueContext::LEAGUE_OLYMPICS);
        $olympicsRepo = new LeagueControlPanelRepository($this->db, $olympicsContext);

        $olympicsRepo->setSeasonPhase('Free Agency');

        self::assertSame([], $this->preFaRows());
    }

    public function testSetSeasonPhaseFreeAgencyFailsWithoutSeasonYear(): void
    {
        $this->seedPreFaPlayers();
        $this->repo->setSeasonPhase('Draft');
        $stmt = $this->db->prepare("DELETE FROM `ibl_settings` WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'");
        self::assertNotFalse($stmt);
        $stmt->execute();
        $stmt->close();

        try {
            $this->repo->setSeasonPhase('Free Agency');
            self::fail('Expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('Current Season Ending Year', $e->getMessage());
        }

        self::assertSame('Draft', $this->repo->getSetting('Current Season Phase'));
    }
}
