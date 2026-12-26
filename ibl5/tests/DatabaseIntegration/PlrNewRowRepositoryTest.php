<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use Draft\DraftRepository;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use PlrParser\PlrNewRowRepository;
use Repositories\TeamIdentityRepository;

/**
 * Tests PlrNewRowRepository against real MariaDB: the ibl_plr to ibl_draft_class join
 * the offseason export uses to build new rookie rows.
 */
#[Group('database')]
class PlrNewRowRepositoryTest extends DatabaseTestCase
{
    private const ROOKIE_PID = 200000501;
    private const VETERAN_PID = 200000502;

    private const SHARED_NAME = 'Integration Rookie Namesake';

    /** Columns the draft copies from ibl_draft_class to ibl_plr, for two different prospects. */
    private const GUARD = [
        'age' => 20, 'oo' => 7, 'od' => 3, 'r_drive_off' => 6, 'dd' => 4, 'po' => 1, 'pd' => 2,
        'r_trans_off' => 8, 'td' => 5, 'talent' => 4, 'skill' => 5, 'intangibles' => 3,
    ];
    private const CENTER = [
        'age' => 22, 'oo' => 2, 'od' => 4, 'r_drive_off' => 1, 'dd' => 3, 'po' => 8, 'pd' => 7,
        'r_trans_off' => 3, 'td' => 4, 'talent' => 3, 'skill' => 2, 'intangibles' => 5,
    ];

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

    /**
     * @return list<array{int, string|null, int|null}> pid, class row name and fga of each candidate
     */
    private function sharedNameCandidates(): array
    {
        $found = [];
        foreach ($this->repo->getRookieCandidates() as $candidate) {
            if ($candidate['name'] === self::SHARED_NAME) {
                $found[] = [$candidate['pid'], $candidate['dc_name'], $candidate['fga']];
            }
        }

        return $found;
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
        self::assertFalse($candidate['dc_name_shared']);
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

    public function testTwoDraftedNamesakesEachGetTheirOwnClassRow(): void
    {
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 71]);
        $this->insertDraftClassRow(self::SHARED_NAME, 'C', self::CENTER + ['drafted' => 1, 'fga' => 22]);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG'] + self::GUARD);
        $this->insertTestPlayer(self::VETERAN_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'C'] + self::CENTER);

        self::assertSame(
            [[self::ROOKIE_PID, self::SHARED_NAME, 71], [self::VETERAN_PID, self::SHARED_NAME, 22]],
            $this->sharedNameCandidates(),
        );
    }

    public function testNamesakesDraftedThroughTheDraftCodeKeepTheirOwnClassRow(): void
    {
        $guardId = $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 71]);
        $centerId = $this->insertDraftClassRow(self::SHARED_NAME, 'C', self::CENTER + ['drafted' => 1, 'fga' => 22]);
        $draft = new DraftRepository($this->db, new TeamIdentityRepository($this->db));
        // Drafted in reverse id order, so pairing rows by position would swap them.
        self::assertTrue($draft->createPlayerFromDraftClass($centerId, 'Metros', 2090, 1, 1));
        self::assertTrue($draft->createPlayerFromDraftClass($guardId, 'Metros', 2090, 1, 2));

        self::assertSame([22, 71], array_column($this->sharedNameCandidates(), 2));
    }

    public function testDraftedRookieDoesNotGetUndraftedNamesakesClassRow(): void
    {
        $this->insertDraftClassRow(self::SHARED_NAME, 'C', self::CENTER + ['drafted' => 0, 'fga' => 22]);
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 71]);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG'] + self::GUARD);

        self::assertSame([[self::ROOKIE_PID, self::SHARED_NAME, 71]], $this->sharedNameCandidates());
    }

    public function testNamesakesWithTheSameRatingsComeBackOnceWithNoClassData(): void
    {
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 71]);
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 22]);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG'] + self::GUARD);
        $this->insertTestPlayer(self::VETERAN_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG'] + self::GUARD);

        self::assertSame(
            [[self::ROOKIE_PID, null, null], [self::VETERAN_PID, null, null]],
            $this->sharedNameCandidates(),
        );
        self::assertTrue($this->candidateByPid(self::ROOKIE_PID)['dc_name_shared'] ?? null);
    }

    public function testUncertainNamesakeGetsNoneOfTheClassColumns(): void
    {
        $classData = [
            'drafted' => 1, 'fga' => 71, 'fgp' => 45, 'fta' => 31, 'ftp' => 76, 'r_3ga' => 21, 'r_3gp' => 34,
            'orb' => 11, 'drb' => 12, 'ast' => 13, 'stl' => 14, 'tvr' => 15, 'blk' => 16,
            'height_in' => 79, 'weight_lb' => 215, 'peak_age' => 26, 'clutch' => 4,
            'consistency' => 3, 'games' => 70, 'avg_min' => 30, 'pf' => 150,
        ];
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + $classData);
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + $classData);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG'] + self::GUARD);

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        self::assertNull($candidate['dc_name']);
        unset($classData['drafted']);
        foreach (array_keys($classData) as $column) {
            self::assertNull($candidate[$column], $column);
        }
    }

    public function testOneClassRowIsNeverGivenToTwoRookies(): void
    {
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 71]);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG'] + self::GUARD);
        $this->insertTestPlayer(self::VETERAN_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG'] + self::GUARD);

        self::assertSame(
            [[self::ROOKIE_PID, null, null], [self::VETERAN_PID, null, null]],
            $this->sharedNameCandidates(),
        );
    }

    public function testOnlyTheMatchingRookieGetsTheOneClassRow(): void
    {
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 71]);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG'] + self::GUARD);
        $this->insertTestPlayer(self::VETERAN_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'C'] + self::CENTER);

        self::assertSame(
            [[self::ROOKIE_PID, self::SHARED_NAME, 71], [self::VETERAN_PID, null, null]],
            $this->sharedNameCandidates(),
        );
    }

    public function testTheOnlyRookieOnAClassRowKeepsItWhenHisRatingsDiffer(): void
    {
        $this->insertDraftClassRow(self::SHARED_NAME, 'C', self::CENTER + ['drafted' => 1, 'fga' => 22]);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG', 'draftyear' => 2090] + self::GUARD);

        self::assertSame([[self::ROOKIE_PID, self::SHARED_NAME, 22]], $this->sharedNameCandidates());
        self::assertFalse($this->candidateByPid(self::ROOKIE_PID)['dc_name_shared'] ?? null);
    }

    /** The draft years differ, so only the count of rookies on the class row shows the name is shared. */
    public function testTwoRookiesOfDifferentDraftYearsOnOneClassRowAreShared(): void
    {
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 71]);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG', 'draftyear' => 2090] + self::GUARD);
        $this->insertTestPlayer(self::VETERAN_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'C', 'draftyear' => 2089] + self::CENTER);

        self::assertSame(
            [[self::ROOKIE_PID, self::SHARED_NAME, 71], [self::VETERAN_PID, null, null]],
            $this->sharedNameCandidates(),
        );
        self::assertTrue($this->candidateByPid(self::VETERAN_PID)['dc_name_shared'] ?? null);
    }

    /** Every copied column must match. One that differs is enough to rule a namesake's class row out. */
    #[DataProvider('columnsThatTellNamesakesApart')]
    public function testOneDifferentColumnTellsNamesakesApart(string $column, int|string $other): void
    {
        $same = ['pos' => 'PG'] + self::GUARD;
        $different = [$column => $other] + $same;
        foreach ([[$same, 71], [$different, 22]] as [$row, $fga]) {
            $pos = $row['pos'];
            unset($row['pos']);
            $this->insertDraftClassRow(self::SHARED_NAME, $pos, $row + ['drafted' => 1, 'fga' => $fga]);
        }
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0] + $same);

        self::assertSame([[self::ROOKIE_PID, self::SHARED_NAME, 71]], $this->sharedNameCandidates());
    }

    /**
     * @return array<string, array{string, int|string}>
     */
    public static function columnsThatTellNamesakesApart(): array
    {
        $cases = ['pos' => ['pos', 'SG']];
        foreach (self::GUARD as $column => $value) {
            $cases[$column] = [$column, $value + 1];
        }

        return $cases;
    }

    public function testANameSharedInSeveralTablesStillGivesEachRookieHisOwnClassRow(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 71]);
        $this->insertDraftClassRow(self::SHARED_NAME, 'C', self::CENTER + ['drafted' => 1, 'fga' => 22]);
        $this->insertDraftBoardRow(2090, 1, self::SHARED_NAME);
        $this->insertDraftBoardRow(2090, 2, self::SHARED_NAME);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG', 'draftyear' => 2090] + self::GUARD);
        $this->insertTestPlayer(self::VETERAN_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'C', 'draftyear' => 2090] + self::CENTER);

        self::assertSame(
            [[self::ROOKIE_PID, self::SHARED_NAME, 71], [self::VETERAN_PID, self::SHARED_NAME, 22]],
            $this->sharedNameCandidates(),
        );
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

    public function testNameSharedOnlyByTwoDraftSlotsDropsClassDataWhenRatingsDiffer(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow(self::SHARED_NAME, 'C', self::CENTER + ['drafted' => 1, 'fga' => 22]);
        $this->insertDraftBoardRow(2090, 1, self::SHARED_NAME);
        $this->insertDraftBoardRow(2090, 2, self::SHARED_NAME);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG', 'draftyear' => 2090] + self::GUARD);

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        self::assertNull($candidate['dc_name']);
        self::assertNull($candidate['fga']);
        self::assertTrue($candidate['dc_name_shared']);
    }

    public function testNameSharedOnlyByTwoDraftSlotsKeepsClassDataWhenRatingsMatch(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow(self::SHARED_NAME, 'PG', self::GUARD + ['drafted' => 1, 'fga' => 71]);
        $this->insertDraftBoardRow(2090, 1, self::SHARED_NAME);
        $this->insertDraftBoardRow(2090, 2, self::SHARED_NAME);
        $this->insertTestPlayer(self::ROOKIE_PID, self::SHARED_NAME, ['exp' => 0, 'pos' => 'PG', 'draftyear' => 2090] + self::GUARD);

        self::assertSame([[self::ROOKIE_PID, self::SHARED_NAME, 71]], $this->sharedNameCandidates());
    }

    public function testRookieCandidateJoinsAThirtyTwoCharacterMultibyteName(): void
    {
        $name = str_repeat('a', 31) . 'é';
        $this->insertDraftClassRow($name, 'SG');
        $this->insertTestPlayer(self::ROOKIE_PID, $name, ['exp' => 0]);

        $candidate = $this->candidateByPid(self::ROOKIE_PID);

        self::assertNotNull($candidate);
        self::assertSame($name, $candidate['dc_name']);
        self::assertFalse($candidate['dc_name_shared']);
    }

    public function testHeldNamesListAProspectWhosePlayerHasOtherRatings(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Held Alpha', 'C', self::CENTER);
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Held Alpha', ['pos' => 'PG'] + self::GUARD);

        self::assertSame(['Integration Held Alpha'], $this->repo->getUndraftedNamesHeldByPlayers());
    }

    public function testHeldNamesLeaveOutTheSamePersonAndNamesNoPlayerHas(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Held Same', 'PG', self::GUARD);
        $this->insertDraftClassRow('Integration Held Nobody', 'PG', self::GUARD);
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Held Same', ['pos' => 'PG'] + self::GUARD);

        self::assertSame([], $this->repo->getUndraftedNamesHeldByPlayers());
    }

    public function testHeldNamesListBothClassTwinsWhenOnePlayerMatchesOne(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Held Twin', 'PG', self::GUARD);
        $this->insertDraftClassRow('Integration Held Twin', 'C', self::CENTER);
        $this->insertTestPlayer(self::VETERAN_PID, 'Integration Held Twin', ['pos' => 'PG'] + self::GUARD);

        self::assertSame(['Integration Held Twin', 'Integration Held Twin'], $this->repo->getUndraftedNamesHeldByPlayers());
    }

    public function testHeldNamesSkipDraftedRowsAndCountNullAsUndraftedInIdOrder(): void
    {
        $this->clearDraftTables();
        $this->insertDraftClassRow('Integration Held Zulu', 'C', self::CENTER);
        $this->insertDraftClassRow('Integration Held Drafted', 'C', self::CENTER + ['drafted' => 1]);
        $nullId = $this->insertDraftClassRow('Integration Held Alpha', 'C', self::CENTER);
        // insertRow() binds no NULLs, so set it after the insert.
        $this->db->query('UPDATE `ibl_draft_class` SET `drafted` = NULL WHERE `id` = ' . $nullId);
        foreach (['Zulu', 'Drafted', 'Alpha'] as $offset => $suffix) {
            $this->insertTestPlayer(self::ROOKIE_PID + $offset, 'Integration Held ' . $suffix, ['pos' => 'PG'] + self::GUARD);
        }

        self::assertSame(['Integration Held Zulu', 'Integration Held Alpha'], $this->repo->getUndraftedNamesHeldByPlayers());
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
