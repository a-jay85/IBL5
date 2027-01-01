<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;
use PlrParser\PlrNewRowRepository;

/**
 * Tests PlrNewRowRepository against real MariaDB: the ibl_plr to ibl_draft_class join
 * the offseason export uses to build new rookie rows.
 */
#[Group('database')]
class PlrNewRowRepositoryTest extends DatabaseTestCase
{
    private const ROOKIE_PID = 200000501;
    private const VETERAN_PID = 200000502;

    private PlrNewRowRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new PlrNewRowRepository($this->db);
    }

    /**
     * @return array<string, mixed>|null
     */
    private function candidateByPid(int $pid): ?array
    {
        foreach ($this->repo->getRookieCandidates() as $candidate) {
            if ($candidate['pid'] === $pid) {
                return $candidate;
            }
        }

        return null;
    }

    public function testGetRookieCandidatesJoinsDraftClassRow(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Alpha', ['exp' => 0, 'teamid' => 2, 'age' => 21]);
        $this->insertDraftClassRow('Integration Rookie Alpha', 'SG', [
            'fgp' => 45, 'height_in' => 79, 'weight_lb' => 215, 'peak_age' => 26, 'clutch' => 4,
            'consistency' => 3, 'games' => 70, 'avg_min' => 30, 'pf' => 150,
        ]);

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        self::assertSame('Integration Rookie Alpha', $candidate['dc_name']);
        self::assertSame(2, $candidate['teamid']);
        self::assertSame(50, $candidate['fga']);
        self::assertSame(45, $candidate['fgp']);
        self::assertSame(79, $candidate['height_in']);
        self::assertSame(215, $candidate['weight_lb']);
        self::assertSame(26, $candidate['peak_age']);
        self::assertSame(4, $candidate['clutch']);
        self::assertSame(3, $candidate['consistency']);
        self::assertSame(70, $candidate['games']);
        self::assertSame(30, $candidate['avg_min']);
        self::assertSame(150, $candidate['pf']);
    }

    public function testRookieCandidatesCarryDraftRoundAndPick(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Kappa', ['exp' => 0, 'draftround' => 1, 'draftpickno' => 20]);
        $this->insertDraftClassRow('Integration Rookie Kappa', 'SG');

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        self::assertSame(1, $candidate['draftround']);
        self::assertSame(20, $candidate['draftpickno']);
    }

    public function testNullOptionalColumnsRoundTripAsNull(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Beta', ['exp' => 0]);
        $this->insertDraftClassRow('Integration Rookie Beta', 'SG');

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        foreach (['height_in', 'weight_lb', 'peak_age', 'clutch', 'consistency', 'games', 'avg_min', 'pf'] as $column) {
            self::assertNull($candidate[$column], $column);
        }
    }

    public function testRookieWithoutDraftClassRowHasNullDraftClassName(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Gamma', ['exp' => 0]);

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        self::assertNull($candidate['dc_name']);
        self::assertNull($candidate['fga']);
    }

    public function testGetRookieCandidatesSkipsVeterans(): void
    {
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Veteran Delta', ['exp' => 1]);
        $this->insertDraftClassRow('Integration Veteran Delta', 'SG');

        self::assertNull($this->candidateByPid(self::VETERAN_PID));
    }

    public function testGetRookieCandidatesSkipsRetiredPlayers(): void
    {
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Retired Epsilon', ['exp' => 0, 'retired' => 1]);

        self::assertNull($this->candidateByPid(self::VETERAN_PID));
    }

    public function testGetRookieCandidatesReturnsEveryRookie(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Rookie Eta', ['exp' => 0]);
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Rookie Theta', ['exp' => 0]);

        self::assertNotNull($this->candidateByPid(self::ROOKIE_PID));
        self::assertNotNull($this->candidateByPid(self::VETERAN_PID));
    }

    public function testGetPositionBodyAveragesHasPerPositionRows(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Body Iota', ['pos' => 'PG', 'htft' => 6, 'htin' => 2, 'wt' => 185]);

        $averages = $this->repo->getPositionBodyAverages();

        self::assertArrayHasKey('PG', $averages);
        self::assertGreaterThan(0, $averages['PG']['height_in']);
        self::assertGreaterThan(0, $averages['PG']['weight_lb']);
    }

    public function testGetPositionBodyAveragesIncludesOverallRow(): void
    {
        $this->insertTestPlayer(self::ROOKIE_PID, 'Integration Body Zeta', ['htft' => 6, 'htin' => 8, 'wt' => 220]);

        $averages = $this->repo->getPositionBodyAverages();

        self::assertArrayHasKey('ALL', $averages);
        self::assertGreaterThan(0, $averages['ALL']['height_in']);
        self::assertGreaterThan(0, $averages['ALL']['weight_lb']);
    }

    public function testUndraftedCandidatesExcludeNamesWithPlrRow(): void
    {
        $this->clearDraftTables();
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Signed Lambda', ['exp' => 1]);
        $this->insertDraftClassRow('Integration Signed Lambda', 'SG');
        $this->insertDraftClassRow('Integration Unsigned Mu', 'SG');

        self::assertSame(['Integration Unsigned Mu'], array_column($this->repo->getUndraftedCandidates(90010), 'name'));
    }

    public function testUndraftedCandidatesMatchTruncatedName(): void
    {
        $this->clearDraftTables();
        $longName = 'Integration Longname Nu-Xi Omicron!';
        self::assertGreaterThan(32, strlen($longName));
        // Strict mode rejects the long name. Without it the column cuts it, as a loose import would.
        $this->db->query("SET SESSION sql_mode = REPLACE(@@sql_mode, 'STRICT_TRANS_TABLES', '')");
        $this->insertDraftClassRow($longName, 'SG');
        $this->insertTestPlayer(self::VETERAN_PID, substr($longName, 0, 32), ['exp' => 1]);

        self::assertSame([], $this->repo->getUndraftedCandidates(90010));
    }

    public function testUndraftedCandidatesTreatNullDraftedAsUndrafted(): void
    {
        $this->clearDraftTables();
        $nullId = $this->insertDraftClassRow('Integration Null Pi', 'SG');
        // insertRow() binds no NULLs, so set it after the insert.
        $this->db->query('UPDATE `ibl_draft_class` SET `drafted` = NULL WHERE `id` = ' . $nullId);
        $this->insertDraftClassRow('Integration Drafted Rho', 'SG', ['drafted' => 1]);

        self::assertSame(['Integration Null Pi'], array_column($this->repo->getUndraftedCandidates(90010), 'name'));
    }

    public function testUndraftedCandidatesNumberedFromFirstPid(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Undrafted Sigma', 'SG');
        $this->insertDraftClassRow('Integration Undrafted Alpha', 'PF');

        $candidates = $this->repo->getUndraftedCandidates(90010);

        self::assertSame(['Integration Undrafted Sigma', 'Integration Undrafted Alpha'], array_column($candidates, 'name'));
        self::assertSame(['Integration Undrafted Sigma', 'Integration Undrafted Alpha'], array_column($candidates, 'dc_name'));
        self::assertSame([90010, 90011], array_column($candidates, 'pid'));
        self::assertSame([0, 0], array_column($candidates, 'teamid'));
        self::assertSame([0, 0], array_column($candidates, 'draftround'));
        self::assertSame([0, 0], array_column($candidates, 'draftpickno'));
    }

    public function testOpenPickInLatestYearIsReported(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Picked Tau', 'SG', ['drafted' => 1]);
        $this->insertDraftBoardRow(2030, 1, 'Integration Picked Tau');
        $this->insertDraftBoardRow(2030, 2, '');

        self::assertTrue($this->repo->hasOpenDraftPicks());
        self::assertTrue($this->repo->hasDraftedClassPlayer());
    }

    public function testNoClassPlayerMarkedDraftedIsSeparateFromOpenPicks(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Waiting Upsilon', 'SG');
        $this->insertDraftBoardRow(2030, 1, 'Integration Gone Omega');

        self::assertFalse($this->repo->hasOpenDraftPicks());
        self::assertFalse($this->repo->hasDraftedClassPlayer());
    }

    public function testNoOpenPicksWhenLatestYearFilled(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Picked Phi', 'SG', ['drafted' => 1]);
        // MAX(year) must look only at years with a made pick. 2031 is all empty, so 2030 is the draft in play.
        $this->insertDraftBoardRow(2029, 1, '');
        $this->insertDraftBoardRow(2030, 1, 'Integration Picked Phi');
        $this->insertDraftBoardRow(2031, 1, '');

        self::assertFalse($this->repo->hasOpenDraftPicks());
        self::assertTrue($this->repo->hasDraftedClassPlayer());
    }

    public function testGetMaxPidReturnsHighestPlayerId(): void
    {
        $this->insertTestPlayer(999998, 'Integration Max Chi', ['exp' => 0]);
        $this->insertTestPlayer(999999, 'Integration Max Psi', ['exp' => 1]);

        self::assertSame(999999, $this->repo->getMaxPid());
    }

    public function testGetMaxPidIgnoresPidsTooWideForThePlrField(): void
    {
        $this->insertTestPlayer(999998, 'Integration Fits Chi', ['exp' => 0]);
        $this->insertTestPlayer(1000000, 'Integration Wide Psi', ['exp' => 1]);
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Wide Omega', ['exp' => 1]);

        self::assertSame(999998, $this->repo->getMaxPid());
    }

    public function testDraftIsNotFinishedWhileLatestYearHasOpenPickAmongMadePicks(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Made Pick Zeta', 'SG', ['drafted' => 1]);
        $this->insertDraftBoardRow(2032, 1, 'Integration Made Pick Zeta');
        $this->insertDraftBoardRow(2032, 2, '');

        // A pick was made, so the "picked" side holds. The open pick alone must keep the draft unfinished.
        self::assertTrue($this->repo->hasDraftedClassPlayer());
        self::assertTrue($this->repo->hasOpenDraftPicks());
    }

    public function testDraftIsNotFinishedWhenNoClassPlayerIsDrafted(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Undrafted Eta', 'SG');
        $this->insertDraftBoardRow(2032, 1, 'Integration Undrafted Eta');

        // No open pick, so only the missing drafted = 1 row keeps the draft unfinished.
        self::assertFalse($this->repo->hasOpenDraftPicks());
        self::assertFalse($this->repo->hasDraftedClassPlayer());
    }

    public function testNamesakeRookiesEachGetTheirOwnClassRow(): void
    {
        $name = 'Integration Namesake Twin';
        $this->insertTestPlayer(self::ROOKIE_PID, $name, ['exp' => 0, 'pos' => 'SG'] + self::profile(3));
        $this->insertTestPlayer(self::VETERAN_PID, $name, ['exp' => 0, 'pos' => 'SG'] + self::profile(7));
        $this->insertDraftClassRow($name, 'SG', ['fgp' => 41] + self::profile(3));
        $this->insertDraftClassRow($name, 'SG', ['fgp' => 62] + self::profile(7));

        $rookies = $this->rookiesNamed($name);

        self::assertCount(2, $rookies);
        self::assertSame(
            [self::ROOKIE_PID => 41, self::VETERAN_PID => 62],
            array_column($rookies, 'fgp', 'pid'),
        );
    }

    public function testNamesakeClassRowsWithNoProfileMatchGiveOneUnmatchedCandidate(): void
    {
        $name = 'Integration Namesake Nomatch';
        $classColumns = [
            'fga' => 50, 'fgp' => 45, 'fta' => 40, 'ftp' => 70, 'r_3ga' => 30, 'r_3gp' => 35,
            'orb' => 20, 'drb' => 31, 'ast' => 41, 'stl' => 25, 'tvr' => 32, 'blk' => 10,
            'height_in' => 77, 'weight_lb' => 200, 'peak_age' => 28, 'clutch' => 2,
            'consistency' => 3, 'games' => 60, 'avg_min' => 24, 'pf' => 5,
        ];
        $this->insertTestPlayer(self::ROOKIE_PID, $name, ['exp' => 0, 'pos' => 'SG'] + self::profile(1));
        $this->insertDraftClassRow($name, 'SG', $classColumns + self::profile(3));
        $this->insertDraftClassRow($name, 'SG', $classColumns + self::profile(7));

        $rookies = $this->rookiesNamed($name);

        self::assertCount(1, $rookies);
        self::assertSame(self::ROOKIE_PID, $rookies[0]['pid']);
        self::assertNull($rookies[0]['dc_name']);
        foreach (array_keys($classColumns) as $column) {
            self::assertNull($rookies[0][$column], $column);
        }
    }

    public function testNamesakeClassRowsWithTheSameProfileGiveOneUnmatchedCandidate(): void
    {
        $name = 'Integration Namesake Same';
        $this->insertTestPlayer(self::ROOKIE_PID, $name, ['exp' => 0, 'pos' => 'SG'] + self::profile(3));
        $this->insertDraftClassRow($name, 'SG', ['fgp' => 41] + self::profile(3));
        $this->insertDraftClassRow($name, 'SG', ['fgp' => 62] + self::profile(3));

        $rookies = $this->rookiesNamed($name);

        self::assertCount(1, $rookies);
        self::assertNull($rookies[0]['dc_name']);
    }

    public function testSingleClassRowStillMatchesWhenRatingsDiffer(): void
    {
        $name = 'Integration Lone Edited';
        $this->insertTestPlayer(self::ROOKIE_PID, $name, ['exp' => 0, 'pos' => 'SG'] + self::profile(1));
        $this->insertDraftClassRow($name, 'SG', self::profile(3));

        $rookies = $this->rookiesNamed($name);

        self::assertCount(1, $rookies);
        self::assertSame($name, $rookies[0]['dc_name']);
    }

    public function testUndraftedNamesakeOfDraftedPlayerIsExported(): void
    {
        $this->insertDraftedNamesakeSetup('Integration Namesake Undrafted');

        $candidates = $this->repo->getUndraftedCandidates(90010);

        self::assertCount(1, $candidates);
        self::assertSame(90010, $candidates[0]['pid']);
        self::assertSame(7, $candidates[0]['oo']);
    }

    public function testUndraftedNamesakeOfOlderDraftedPlayerIsExported(): void
    {
        $this->clearDraftTables();
        $name = 'Integration Namesake Elder';
        $this->insertDraftBoardRow(2030, 1, 'Integration Other Pick');
        $this->insertDraftClassRow($name, 'SG');
        $this->insertTestPlayer(self::VETERAN_PID, $name, ['exp' => 1, 'draftround' => 1, 'draftyear' => 2020]);

        self::assertCount(1, $this->repo->getUndraftedCandidates(90010));
    }

    public function testExportedUndraftedNamesakeIsNotExportedAgain(): void
    {
        $name = 'Integration Namesake Exported';
        $this->insertDraftedNamesakeSetup($name);
        $this->insertTestPlayer(self::ROOKIE_PID, $name, ['exp' => 1, 'draftround' => 0, 'draftyear' => 2030]);

        self::assertSame([], $this->repo->getUndraftedCandidates(90010));
    }

    public function testDraftedRowWithNoDraftedClassNamesakeStillBlocks(): void
    {
        $this->clearDraftTables();
        $name = 'Integration Hand Drafted';
        $this->insertDraftBoardRow(2030, 1, 'Integration Other Pick');
        $this->insertDraftClassRow($name, 'SG');
        $this->insertTestPlayer(self::VETERAN_PID, $name, ['exp' => 1, 'draftround' => 1, 'draftyear' => 2030]);

        self::assertSame([], $this->repo->getUndraftedCandidates(90010));
    }

    /** @return array<string, int> the columns a drafted player copies from his class row, except pos */
    private static function profile(int $oo): array
    {
        return [
            'age' => 21, 'oo' => $oo, 'od' => 4, 'r_drive_off' => 5, 'dd' => 4, 'po' => 3, 'pd' => 2,
            'r_trans_off' => 6, 'td' => 5, 'talent' => 3, 'skill' => 4, 'intangibles' => 5,
        ];
    }

    /** @return list<array<string, mixed>> */
    private function rookiesNamed(string $name): array
    {
        return array_values(array_filter(
            $this->repo->getRookieCandidates(),
            static fn (array $candidate): bool => $candidate['name'] === $name,
        ));
    }

    /** A drafted prospect already in ibl_plr, and an undrafted prospect with his name. */
    private function insertDraftedNamesakeSetup(string $name): void
    {
        $this->clearDraftTables();
        $this->insertDraftBoardRow(2030, 1, $name);
        $this->insertDraftClassRow($name, 'SG', ['drafted' => 1] + self::profile(3));
        $this->insertDraftClassRow($name, 'SG', ['drafted' => 0] + self::profile(7));
        $this->insertTestPlayer(self::VETERAN_PID, $name, ['exp' => 0, 'draftround' => 1, 'draftyear' => 2030]);
    }

    private function clearDraftTables(): void
    {
        $this->db->query('DELETE FROM `ibl_draft`');
        $this->db->query('DELETE FROM `ibl_draft_class`');
    }

    private function insertDraftBoardRow(int $year, int $pick, string $player): void
    {
        $this->insertRow('ibl_draft', [
            'year' => $year, 'team' => 'Metros', 'teamid' => 1, 'player' => $player, 'round' => 1, 'pick' => $pick,
        ]);
    }
}
