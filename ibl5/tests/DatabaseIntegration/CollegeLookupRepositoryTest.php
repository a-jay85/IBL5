<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use CollegeLookup\CollegeLookupRepository;
use PHPUnit\Framework\Attributes\Group;

/**
 * Rows are seeded inside the base class transaction, which rolls back in tearDown.
 */
#[Group('database')]
final class CollegeLookupRepositoryTest extends DatabaseTestCase
{
    private const PID = 200000001;
    private const PID_B = 200000002;

    /** Draft year of the rows these tests put in ibl_draft_class. */
    private const CLASS_YEAR = 8888;
    private const LONG_NAME = 'Zz Prospect With A Very Long Lookup Name';

    private CollegeLookupRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new CollegeLookupRepository($this->db);
        $this->setEndingYear(self::CLASS_YEAR);
    }

    // ── helpers ────────────────────────────────────────────────────────────────

    /**
     * @param array<string, int|string> $extra
     */
    private function insertLookup(string $kind, int $pid, string $name, int $year, string $status, array $extra = []): int
    {
        return $this->insertRow('ibl_college_lookups', array_merge([
            'target_kind' => $kind,
            'pid' => $pid,
            'player_name' => $name,
            'draft_year' => $year,
            'status' => $status,
        ], $extra));
    }

    private function plrCollege(int $pid): ?string
    {
        $row = $this->one('SELECT `college` FROM `ibl_plr` WHERE `pid` = ' . $pid);
        $value = $row['college'] ?? null;

        return is_string($value) ? $value : null;
    }

    /**
     * @return array<string, mixed>
     */
    private function lookup(int $id): array
    {
        return $this->one('SELECT * FROM `ibl_college_lookups` WHERE `id` = ' . $id);
    }

    /**
     * @return array<string, mixed>
     */
    private function one(string $sql): array
    {
        $result = $this->db->query($sql);
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        $result->free();
        self::assertIsArray($row, $sql);

        return $row;
    }

    private function countLookups(string $where): int
    {
        $row = $this->one('SELECT COUNT(*) AS n FROM `ibl_college_lookups` WHERE ' . $where);
        $n = $row['n'];
        self::assertIsInt($n);

        return $n;
    }

    // ── store / approve / reject ───────────────────────────────────────────────

    public function testStoreDoesNotWriteTargetUntilApproved(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Store Plr', ['college' => '', 'draftyear' => 2006]);
        $id = $this->insertLookup('plr', self::PID, 'Zz Store Plr', 2006, 'generating');

        self::assertTrue($this->repo->storeSuggestion($id, ['college' => 'Duke', 'confidence' => 'high', 'source_url' => null]));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame('suggested', $this->lookup($id)['status']);

        self::assertSame('approved', $this->repo->approve($id, 'Duke'));
        self::assertSame('Duke', $this->plrCollege(self::PID));
        self::assertSame('approved', $this->lookup($id)['status']);
    }

    public function testStoreDoesNotWriteDraftClassTarget(): void
    {
        $this->insertDraftClassRow('Zz Store Prospect', 'PG', ['college' => '']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Store Prospect', 8888, 'generating');

        self::assertTrue($this->repo->storeSuggestion($id, ['college' => 'Duke', 'confidence' => 'high', 'source_url' => null]));

        $row = $this->one("SELECT `college` FROM `ibl_draft_class` WHERE `name` = 'Zz Store Prospect'");
        self::assertSame('', $row['college'], 'storeSuggestion must leave ibl_draft_class.college blank until approve');
    }

    public function testApproveRejectsInvalidCollegeWithoutWrite(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Invalid Plr', ['college' => '', 'draftyear' => 2006]);
        $id = $this->insertLookup('plr', self::PID, 'Zz Invalid Plr', 2006, 'suggested');

        self::assertSame('invalid', $this->repo->approve($id, 'Duke; --'));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testRejectNeverWritesTarget(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Reject Plr', ['college' => '', 'draftyear' => 2006]);
        $id = $this->insertLookup('plr', self::PID, 'Zz Reject Plr', 2006, 'suggested', ['suggested_college' => 'Duke']);

        self::assertTrue($this->repo->reject($id));
        self::assertSame('rejected', $this->lookup($id)['status']);
        self::assertSame('', $this->plrCollege(self::PID));
    }

    public function testLowConfidenceStoresUnresolved(): void
    {
        $low = $this->insertLookup('plr', self::PID, 'Zz Low', 2006, 'generating');
        $high = $this->insertLookup('plr', self::PID_B, 'Zz High', 2006, 'generating');

        self::assertTrue($this->repo->storeSuggestion($low, ['college' => '', 'confidence' => 'low', 'source_url' => null]));
        self::assertTrue($this->repo->storeSuggestion($high, ['college' => 'Duke', 'confidence' => 'high', 'source_url' => null]));

        $lowRow = $this->lookup($low);
        $highRow = $this->lookup($high);
        self::assertSame('unresolved', $lowRow['status']);
        self::assertNull($lowRow['suggested_college']);
        self::assertSame('suggested', $highRow['status']);
        self::assertSame('Duke', $highRow['suggested_college']);
    }

    public function testApproveDraftClassRefusesTwoPlayersWithOneName(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Twin Name', ['college' => '', 'draftyear' => 8888]);
        $this->insertTestPlayer(self::PID_B, 'Zz Twin Name', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Twin Name', 8888, 'suggested');

        self::assertSame('shared', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame('', $this->plrCollege(self::PID_B));
        self::assertSame('suggested', $this->lookup($id)['status']);
        self::assertNull($this->lookup($id)['approved_college']);
    }

    public function testApproveDraftClassWritesUniquePlrName(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Unique Name', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Unique Name', 8888, 'suggested');

        self::assertSame('approved', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('Gonzaga', $this->plrCollege(self::PID));
    }

    public function testApproveDraftClassLeavesAnOlderSameNamePlayerBlank(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Old Namesake', ['college' => '', 'draftyear' => 8870]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Old Namesake', 8888, 'suggested');

        self::assertSame('approved_later', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame('approved', $this->lookup($id)['status']);
        self::assertSame('Gonzaga', $this->lookup($id)['approved_college']);
    }

    public function testApproveDraftClassFillsTheDraftedPlayerNotHisOlderNamesake(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Both Names', ['college' => '', 'draftyear' => 8870]);
        $this->insertTestPlayer(self::PID_B, 'Zz Both Names', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Both Names', 8888, 'suggested');

        self::assertSame('approved', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame('Gonzaga', $this->plrCollege(self::PID_B));
    }

    /**
     * A repository where another writer fills a college right after approve() reads the row.
     *
     * @param string $readMarker text only the SELECT to race holds
     */
    private function filledMidwayRepo(string $readMarker, string $table): CollegeLookupRepository
    {
        return new class ($this->db, $readMarker, $table) extends CollegeLookupRepository {
            public function __construct(\mysqli $db, private readonly string $readMarker, private readonly string $table)
            {
                parent::__construct($db);
            }

            protected function fetchOne(string $query, string $types = '', mixed ...$params): ?array
            {
                $row = parent::fetchOne($query, $types, ...$params);
                if (str_contains($query, $this->readMarker)) {
                    $this->execute("UPDATE `{$this->table}` SET `college` = 'Kansas' WHERE `name` = 'Zz Filled Midway'");
                }

                return $row;
            }
        };
    }

    public function testApproveDraftClassIsUnmatchedWhenThePlayerIsFilledMidway(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Filled Midway', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Filled Midway', 8888, 'suggested');
        $repo = $this->filledMidwayRepo('FROM `ibl_plr` WHERE', 'ibl_plr');

        self::assertSame('unmatched', $repo->approve($id, 'Gonzaga'));
        self::assertSame('Kansas', $this->plrCollege(self::PID));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testApproveDraftClassReportsTheProspectWhenThePlayerIsFilledMidway(): void
    {
        $this->insertDraftClassRow('Zz Filled Midway', 'PG', ['college' => '']);
        $this->insertTestPlayer(self::PID, 'Zz Filled Midway', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Filled Midway', 8888, 'suggested');
        $repo = $this->filledMidwayRepo('FROM `ibl_plr` WHERE', 'ibl_plr');

        self::assertSame('approved_prospect', $repo->approve($id, 'Gonzaga'));
        self::assertSame('Kansas', $this->plrCollege(self::PID));
        self::assertSame(['Gonzaga'], $this->classColleges('Zz Filled Midway'));
        self::assertSame('approved', $this->lookup($id)['status']);
    }

    public function testApproveDraftClassIsUnmatchedWhenTheProspectIsFilledMidway(): void
    {
        $this->insertDraftClassRow('Zz Filled Midway', 'PG', ['college' => '']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Filled Midway', 8888, 'suggested');
        $repo = $this->filledMidwayRepo('FROM `ibl_draft_class` WHERE', 'ibl_draft_class');

        self::assertSame('unmatched', $repo->approve($id, 'Gonzaga'));
        self::assertSame(['Kansas'], $this->classColleges('Zz Filled Midway'));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testApprovePlrWithMissingPidIsUnmatchedAndStaysSuggested(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Gone Player', 8888, 'suggested');

        self::assertSame('unmatched', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testApprovePlrNeverOverwritesAnExistingCollege(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Has College', ['college' => 'Kansas', 'draftyear' => 8888]);
        $id = $this->insertLookup('plr', self::PID, 'Zz Has College', 8888, 'suggested');

        self::assertSame('unmatched', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('Kansas', $this->plrCollege(self::PID));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testApproveDraftClassNeverOverwritesAnExistingCollege(): void
    {
        $this->insertDraftClassRow('Zz Has Draft College', 'PG', ['college' => 'Kansas']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Has Draft College', 8888, 'suggested');

        self::assertSame('unmatched', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('suggested', $this->lookup($id)['status']);

        $row = $this->one("SELECT `college` FROM `ibl_draft_class` WHERE `name` = 'Zz Has Draft College'");
        self::assertSame('Kansas', $row['college']);
    }

    public function testApproveDraftClassWithNoMatchIsKeptAndAppliedByTheNextUpload(): void
    {
        $id = $this->insertLookup('draft_class', 0, 'Zz Later Prospect', 8888, 'suggested');

        self::assertSame('approved_later', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('approved', $this->lookup($id)['status']);
        self::assertSame('Gonzaga', $this->lookup($id)['approved_college']);

        $this->insertDraftClassRow('Zz Later Prospect', 'PG', ['college' => '']);
        $this->repo->enqueueDraftClassMissingCollege();

        $row = $this->one("SELECT `college` FROM `ibl_draft_class` WHERE `name` = 'Zz Later Prospect'");
        self::assertSame('Gonzaga', $row['college']);
    }

    public function testApproveWritesTrimmedCollegeToDraftClass(): void
    {
        $this->insertDraftClassRow('Zz Approve Prospect', 'PG', ['college' => '']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Approve Prospect', 8888, 'suggested');

        self::assertSame('approved_prospect', $this->repo->approve($id, '  Gonzaga '));

        $row = $this->one("SELECT `college` FROM `ibl_draft_class` WHERE `name` = 'Zz Approve Prospect'");
        self::assertSame('Gonzaga', $row['college']);
        self::assertSame('Gonzaga', $this->lookup($id)['approved_college']);
    }

    // ── enqueue ────────────────────────────────────────────────────────────────

    public function testEnqueuePlrBackfillSelectsOnlyBlank2005To2008(): void
    {
        $pids = [2004 => 200000011, 2005 => 200000012, 2008 => 200000013, 2009 => 200000014, 2006 => 200000015];
        foreach ($pids as $year => $pid) {
            $this->insertTestPlayer($pid, 'Zz Backfill ' . $year, [
                'college' => $year === 2006 ? 'Kansas' : '',
                'draftyear' => $year,
            ]);
        }

        $this->repo->enqueuePlrBackfill(2005, 2008);

        $list = implode(',', $pids);
        $row = $this->one("SELECT GROUP_CONCAT(`pid` ORDER BY `pid`) AS pids FROM `ibl_college_lookups` WHERE `target_kind` = 'plr' AND `pid` IN ($list)");
        self::assertSame('200000012,200000013', $row['pids']);
    }

    public function testEnqueueIsIdempotent(): void
    {
        $this->insertTestPlayer(200000021, 'Zz Idem A', ['college' => '', 'draftyear' => 2005]);
        $this->insertTestPlayer(200000022, 'Zz Idem B', ['college' => '', 'draftyear' => 2007]);

        $first = $this->repo->enqueuePlrBackfill(2005, 2008);
        self::assertGreaterThanOrEqual(2, $first);
        $where = '`pid` IN (200000021, 200000022)';
        self::assertSame(2, $this->countLookups($where));

        self::assertSame(0, $this->repo->enqueuePlrBackfill(2005, 2008));
        self::assertSame(2, $this->countLookups($where));
    }

    public function testEnqueueDraftClassReappliesApprovedCollege(): void
    {
        $this->insertDraftClassRow('Zz Test Prospect', 'PG', ['college' => '']);
        $this->insertLookup('draft_class', 0, 'Zz Test Prospect', 8888, 'approved', ['approved_college' => 'Gonzaga']);

        $this->repo->enqueueDraftClassMissingCollege();

        $row = $this->one("SELECT `college` FROM `ibl_draft_class` WHERE `name` = 'Zz Test Prospect'");
        self::assertSame('Gonzaga', $row['college']);
        self::assertSame(0, $this->countLookups("`player_name` = 'Zz Test Prospect' AND `status` = 'pending'"));
    }

    // ── same-name prospects ────────────────────────────────────────────────────

    /**
     * @return list<string> the college of every class row with $name, in id order
     */
    private function classColleges(string $name): array
    {
        $stmt = $this->db->prepare('SELECT `college` FROM `ibl_draft_class` WHERE `name` = ? ORDER BY `id`');
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $name);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertInstanceOf(\mysqli_result::class, $result);
        $colleges = [];
        while (($row = $result->fetch_assoc()) !== null && $row !== false) {
            $college = $row['college'] ?? '';
            $colleges[] = is_string($college) ? $college : '';
        }
        $stmt->close();

        return $colleges;
    }

    public function testReapplyFillsSingleClassRow(): void
    {
        $this->insertDraftClassRow('Zz Solo Prospect', 'PG', ['college' => '']);
        $this->insertLookup('draft_class', 0, 'Zz Solo Prospect', 8888, 'approved', ['approved_college' => 'Gonzaga']);

        $this->repo->enqueueDraftClassMissingCollege();

        self::assertSame(['Gonzaga'], $this->classColleges('Zz Solo Prospect'));
    }

    public function testApproveRefusesTwoClassRowsWithSameName(): void
    {
        $this->insertDraftClassRow('Zz Class Twin', 'PG', ['college' => '']);
        $this->insertDraftClassRow('Zz Class Twin', 'C', ['college' => '']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Class Twin', 8888, 'suggested');

        self::assertSame('shared', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame(['', ''], $this->classColleges('Zz Class Twin'));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testApproveRefusesWhenOneClassTwinHasCollege(): void
    {
        $this->insertDraftClassRow('Zz Class Twin', 'PG', ['college' => 'Kansas']);
        $this->insertDraftClassRow('Zz Class Twin', 'C', ['college' => '']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Class Twin', 8888, 'suggested');

        self::assertSame('shared', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame(['Kansas', ''], $this->classColleges('Zz Class Twin'));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testApproveOldYearLookupLeavesNewSameNameProspectBlank(): void
    {
        $this->insertDraftClassRow('Zz Year Twin', 'PG', ['college' => '']);
        $this->insertTestPlayer(self::PID, 'Zz Year Twin', ['college' => '', 'draftyear' => 8870]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Year Twin', 8870, 'suggested');

        self::assertSame('approved', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame([''], $this->classColleges('Zz Year Twin'));
        self::assertSame('Gonzaga', $this->plrCollege(self::PID));
    }

    public function testApproveOldYearLookupIsNotRefusedByTwoNewSameNameProspects(): void
    {
        $this->insertDraftClassRow('Zz Year Twin', 'PG', ['college' => '']);
        $this->insertDraftClassRow('Zz Year Twin', 'C', ['college' => '']);
        $this->insertTestPlayer(self::PID, 'Zz Year Twin', ['college' => '', 'draftyear' => 8870]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Year Twin', 8870, 'suggested');

        self::assertSame('approved', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame(['', ''], $this->classColleges('Zz Year Twin'));
        self::assertSame('Gonzaga', $this->plrCollege(self::PID));
    }

    public function testApproveCurrentYearLookupFillsItsProspectNotAnOlderPlayer(): void
    {
        $this->insertDraftClassRow('Zz Year Twin', 'PG', ['college' => '']);
        $this->insertTestPlayer(self::PID, 'Zz Year Twin', ['college' => '', 'draftyear' => 8870]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Year Twin', self::CLASS_YEAR, 'suggested');

        self::assertSame('approved_prospect', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame(['Gonzaga'], $this->classColleges('Zz Year Twin'));
        self::assertSame('', $this->plrCollege(self::PID));
    }

    public function testApproveSkipsPlayerWhenNamesakeHasCollege(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Plr Twin', ['college' => 'Kansas', 'draftyear' => 8888]);
        $this->insertTestPlayer(self::PID_B, 'Zz Plr Twin', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Plr Twin', 8888, 'suggested');

        self::assertSame('shared', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('Kansas', $this->plrCollege(self::PID));
        self::assertSame('', $this->plrCollege(self::PID_B));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testReapplySkipsSameNameClassRows(): void
    {
        $this->insertDraftClassRow('Zz Class Twin', 'PG', ['college' => '']);
        $this->insertDraftClassRow('Zz Class Twin', 'C', ['college' => '']);
        $this->insertLookup('draft_class', 0, 'Zz Class Twin', 8888, 'approved', ['approved_college' => 'Gonzaga']);

        $this->repo->enqueueDraftClassMissingCollege();

        self::assertSame(['', ''], $this->classColleges('Zz Class Twin'));
    }

    public function testApproveDraftClassWritesThePlayerAndTheProspect(): void
    {
        $this->insertDraftClassRow('Zz Both Tables', 'PG', ['college' => '']);
        $this->insertTestPlayer(self::PID, 'Zz Both Tables', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Both Tables', 8888, 'suggested');

        self::assertSame('approved', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('Gonzaga', $this->plrCollege(self::PID));
        self::assertSame(['Gonzaga'], $this->classColleges('Zz Both Tables'));
        self::assertSame('approved', $this->lookup($id)['status']);
    }

    public function testApproveRefusesNameOnTwoDraftSlots(): void
    {
        $this->insertDraftClassRow('Zz Slot Twin', 'PG', ['college' => '']);
        $this->insertTestPlayer(self::PID, 'Zz Slot Twin', ['college' => '', 'draftyear' => 8888]);
        $this->insertDraftRow(8888, 1, 1, 1, 'Zz Slot Twin');
        $this->insertDraftRow(8888, 1, 2, 2, 'Zz Slot Twin');
        $id = $this->insertLookup('draft_class', 0, 'Zz Slot Twin', 8888, 'suggested');

        self::assertSame('shared', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame([''], $this->classColleges('Zz Slot Twin'));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testApproveIgnoresNamesakesOfAnotherDraftYear(): void
    {
        $this->insertDraftRow(8870, 1, 1, 1, 'Zz Other Year');
        $this->insertDraftRow(8870, 1, 2, 2, 'Zz Other Year');
        $this->insertDraftRow(8870, 1, 3, 3, 'Zz Old Pick One');
        $this->insertDraftRow(8870, 1, 4, 4, 'Zz Old Pick Two');
        $this->insertTestPlayer(self::PID, 'Zz Other Year', ['college' => '', 'draftyear' => 8870]);
        $this->insertTestPlayer(self::PID_B, 'Zz Other Year', ['college' => '', 'draftyear' => 8870]);
        $this->insertDraftClassRow('Zz Other Year', 'PG', ['college' => '']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Other Year', 8888, 'suggested');

        self::assertSame('approved_prospect', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame(['Gonzaga'], $this->classColleges('Zz Other Year'));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame('', $this->plrCollege(self::PID_B));
    }

    public function testApproveLeavesTheProspectBlankWhenThePlayerHasACollege(): void
    {
        $this->insertDraftClassRow('Zz Player Has One', 'PG', ['college' => '']);
        $this->insertTestPlayer(self::PID, 'Zz Player Has One', ['college' => 'Kansas', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Player Has One', 8888, 'suggested');

        self::assertSame('unmatched', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame([''], $this->classColleges('Zz Player Has One'));
        self::assertSame('Kansas', $this->plrCollege(self::PID));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testApproveLeavesThePlayerBlankWhenTheProspectHasACollege(): void
    {
        $this->insertDraftClassRow('Zz Prospect Has One', 'PG', ['college' => 'Kansas']);
        $this->insertTestPlayer(self::PID, 'Zz Prospect Has One', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Prospect Has One', 8888, 'suggested');

        self::assertSame('unmatched', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame(['Kansas'], $this->classColleges('Zz Prospect Has One'));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    /** ibl_college_lookups holds 64 characters of a name. ibl_draft_class and ibl_plr hold 32. */
    public function testApproveCutsALongLookupNameToFindTheProspectAndThePlayer(): void
    {
        $cut = mb_substr(self::LONG_NAME, 0, 32);
        $this->insertDraftClassRow($cut, 'PG', ['college' => '']);
        $this->insertTestPlayer(self::PID, $cut, ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, self::LONG_NAME, 8888, 'suggested');

        self::assertSame('approved', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame(['Gonzaga'], $this->classColleges($cut));
        self::assertSame('Gonzaga', $this->plrCollege(self::PID));
    }

    public function testReapplyCutsALongLookupNameToFindTheProspect(): void
    {
        $cut = mb_substr(self::LONG_NAME, 0, 32);
        $this->insertDraftClassRow($cut, 'PG', ['college' => '']);
        $this->insertLookup('draft_class', 0, self::LONG_NAME, 8888, 'approved', ['approved_college' => 'Gonzaga']);

        $this->repo->enqueueDraftClassMissingCollege();

        self::assertSame(['Gonzaga'], $this->classColleges($cut));
    }

    public function testReapplySkipsNameOnOneDraftedAndOneUndraftedClassRow(): void
    {
        $this->insertDraftClassRow('Zz Mixed Twin', 'PG', ['college' => '', 'drafted' => 1]);
        $this->insertDraftClassRow('Zz Mixed Twin', 'C', ['college' => '', 'drafted' => 0]);
        $this->insertLookup('draft_class', 0, 'Zz Mixed Twin', 8888, 'approved', ['approved_college' => 'Gonzaga']);

        $this->repo->enqueueDraftClassMissingCollege();

        self::assertSame(['', ''], $this->classColleges('Zz Mixed Twin'));
    }

    public function testReapplySkipsNameHeldByTwoPlayersOfThatYear(): void
    {
        $this->insertDraftClassRow('Zz Reapply Plr Twin', 'PG', ['college' => '']);
        $this->insertTestPlayer(self::PID, 'Zz Reapply Plr Twin', ['college' => '', 'draftyear' => 8888]);
        $this->insertTestPlayer(self::PID_B, 'Zz Reapply Plr Twin', ['college' => '', 'draftyear' => 8888]);
        $this->insertLookup('draft_class', 0, 'Zz Reapply Plr Twin', 8888, 'approved', ['approved_college' => 'Gonzaga']);

        $this->repo->enqueueDraftClassMissingCollege();

        self::assertSame([''], $this->classColleges('Zz Reapply Plr Twin'));
    }

    public function testReapplyIsNotBlockedByTwoPlayersOfAnotherYear(): void
    {
        $this->insertDraftClassRow('Zz Reapply Old Twin', 'PG', ['college' => '']);
        $this->insertTestPlayer(self::PID, 'Zz Reapply Old Twin', ['college' => '', 'draftyear' => 8870]);
        $this->insertTestPlayer(self::PID_B, 'Zz Reapply Old Twin', ['college' => '', 'draftyear' => 8870]);
        $this->insertLookup('draft_class', 0, 'Zz Reapply Old Twin', 8888, 'approved', ['approved_college' => 'Gonzaga']);

        $this->repo->enqueueDraftClassMissingCollege();

        self::assertSame(['Gonzaga'], $this->classColleges('Zz Reapply Old Twin'));
    }

    // ── which draft year the class belongs to ──────────────────────────────────

    private function setEndingYear(int $year): void
    {
        $this->db->query(
            "UPDATE `ibl_settings` SET `setting_value` = '$year'
             WHERE `setting_key` = 'Current Season Ending Year' AND `league` = 'ibl'"
        );
    }

    /** The season moved on to 8889, but the 8888 class is still loaded and only one twin was drafted. */
    public function testApproveRefusesClassTwinsAfterTheSeasonMovesOn(): void
    {
        $this->setEndingYear(8889);
        $this->insertDraftClassRow('Zz Rolled Twin', 'PG', ['college' => '', 'drafted' => 1]);
        $this->insertDraftClassRow('Zz Rolled Twin', 'C', ['college' => '', 'drafted' => 0]);
        $this->insertDraftRow(8888, 1, 1, 1, 'Zz Rolled Twin');
        $this->insertTestPlayer(self::PID, 'Zz Rolled Twin', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Rolled Twin', 8888, 'suggested');

        self::assertSame('shared', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame(['', ''], $this->classColleges('Zz Rolled Twin'));
        self::assertSame('suggested', $this->lookup($id)['status']);
    }

    public function testReuploadAfterTheSeasonMovesOnQueuesUnderTheOldDraftYear(): void
    {
        $this->setEndingYear(8889);
        $this->insertDraftClassRow('Zz Rolled Solo', 'PG', ['college' => '', 'drafted' => 0]);
        $this->insertDraftClassRow('Zz Rolled Known', 'PG', ['college' => '', 'drafted' => 0]);
        $this->insertDraftRow(8888, 1, 1, 1, 'Zz Rolled Solo');
        $this->insertLookup('draft_class', 0, 'Zz Rolled Known', 8888, 'approved', ['approved_college' => 'Gonzaga']);

        $this->repo->enqueueDraftClassMissingCollege();

        self::assertSame(1, $this->countLookups("`player_name` = 'Zz Rolled Solo' AND `draft_year` = 8888"));
        self::assertSame(0, $this->countLookups("`player_name` = 'Zz Rolled Solo' AND `draft_year` = 8889"));
        self::assertSame(['Gonzaga'], $this->classColleges('Zz Rolled Known'));
    }

    public function testApproveFillsANewProspectBeforeTheFirstPickOfHisDraft(): void
    {
        $this->insertDraftRow(8887, 1, 1, 1, 'Zz Last Year Pick');
        $this->insertDraftRow(8888, 1, 1, 1, '');
        $this->insertDraftClassRow('Zz Early Prospect', 'PG', ['college' => '']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Early Prospect', 8888, 'suggested');

        self::assertSame('approved_prospect', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame(['Gonzaga'], $this->classColleges('Zz Early Prospect'));
    }

    public function testApproveRefusesNewClassTwinsBeforeTheFirstPickOfTheirDraft(): void
    {
        $this->insertDraftRow(8887, 1, 1, 1, 'Zz Last Year Pick');
        $this->insertDraftClassRow('Zz Early Twin', 'PG', ['college' => '']);
        $this->insertDraftClassRow('Zz Early Twin', 'C', ['college' => '']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Early Twin', 8888, 'suggested');

        self::assertSame('shared', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame(['', ''], $this->classColleges('Zz Early Twin'));
    }

    /** One of last year's two picks has two namesakes in the new class. That is half, so the class is new. */
    public function testClassYearIsTheEndingYearWhenOnlyHalfTheNewestPicksAreInTheClass(): void
    {
        $this->insertDraftRow(8887, 1, 1, 1, 'Zz Half Pick');
        $this->insertDraftRow(8887, 1, 2, 2, 'Zz Other Pick');
        $this->insertDraftClassRow('Zz Half Pick', 'PG');
        $this->insertDraftClassRow('Zz Half Pick', 'C');

        self::assertSame(8888, $this->repo->classYear());
    }

    /** Two of three picks match. One of them matches only after both names are cut to 32 characters. */
    public function testClassYearIsTheNewestDraftWhenMostOfItsPicksAreInTheClass(): void
    {
        $this->setEndingYear(8889);
        $this->insertDraftRow(8887, 1, 1, 1, 'Zz Older Pick');
        $this->insertDraftRow(8888, 1, 1, 1, 'Zz Class Pick');
        $this->insertDraftRow(8888, 1, 2, 2, self::LONG_NAME);
        $this->insertDraftRow(8888, 1, 3, 3, 'Zz Not In Class');
        $this->insertDraftRow(8888, 1, 4, 4, '');
        $this->insertDraftRow(8888, 1, 5, 5, '');
        $this->insertDraftClassRow('Zz Class Pick', 'PG');
        $this->insertDraftClassRow(mb_substr(self::LONG_NAME, 0, 32), 'PG');

        self::assertSame(8888, $this->repo->classYear());
    }

    public function testClassYearThrowsWhenNoDraftAndNoSettingGiveIt(): void
    {
        $this->db->query("DELETE FROM `ibl_settings` WHERE `setting_key` = 'Current Season Ending Year' AND `league` = 'ibl'");

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIsOrContains('no draft pick matches the draft class');
        $this->repo->classYear();
    }

    // ── claim / park ───────────────────────────────────────────────────────────

    private const RUN = 171234567800042;
    private const OTHER_RUN = 171234567800099;

    /** Drop the seeded queue inside the rolled-back transaction, so ours are the only rows. */
    private function emptyQueue(): void
    {
        $this->db->query('DELETE FROM `ibl_college_lookups`');
    }

    public function testClaimNextOnlyTakesRequestedDraftYear(): void
    {
        $this->emptyQueue();
        $other = $this->insertLookup('plr', self::PID, 'Zz Year 8887', 8887, 'pending');
        $wanted = $this->insertLookup('plr', self::PID_B, 'Zz Year 8888', 8888, 'pending');

        $claimed = $this->repo->claimNextPending(8888, self::RUN);

        self::assertNotNull($claimed);
        self::assertSame($wanted, $claimed['id']);
        self::assertNull($this->repo->claimNextPending(8888, self::RUN));
        self::assertSame('pending', $this->lookup($other)['status']);
        self::assertSame(0, $this->lookup($other)['attempts']);
    }

    public function testClaimReturnsTheOldestRowWithItsFieldsAndCountsTheClaim(): void
    {
        $this->emptyQueue();
        $older = $this->insertLookup('draft_class', 0, 'Zz Older', 8888, 'pending', ['pos' => 'PG', 'age' => 22]);
        $newer = $this->insertLookup('plr', self::PID, 'Zz Newer', 8888, 'pending', ['pos' => 'C']);

        $expected = ['id' => $older, 'kind' => 'draft_class', 'name' => 'Zz Older', 'pos' => 'PG', 'age' => 22, 'draft_year' => 8888];
        self::assertSame($expected, $this->repo->claimNextPending(8888, self::RUN));
        $claimed = $this->lookup($older);
        self::assertSame('generating', $claimed['status']);
        self::assertSame(1, $claimed['attempts']);

        self::assertSame(
            ['id' => $newer, 'kind' => 'plr', 'name' => 'Zz Newer', 'pos' => 'C', 'age' => null, 'draft_year' => 8888],
            $this->repo->claimNextPending(8888, self::RUN)
        );
        self::assertNull($this->repo->claimNextPending(8888, self::RUN));
    }

    /**
     * A repository whose every peek lets a rival run claim the peeked row
     * before this run's UPDATE, as a manual tick beside an Actions tick would.
     *
     * @param \ArrayObject<int, int> $peeks one entry per peek
     */
    private function racedRepo(bool $everyPeek, \ArrayObject $peeks): CollegeLookupRepository
    {
        $rival = new CollegeLookupRepository($this->db);

        return new class ($this->db, $rival, $everyPeek, $peeks) extends CollegeLookupRepository {
            /**
             * @param \ArrayObject<int, int> $peeks
             */
            public function __construct(\mysqli $db, private readonly CollegeLookupRepository $rival, private readonly bool $everyPeek, private readonly \ArrayObject $peeks)
            {
                parent::__construct($db);
            }

            public function peekNextPending(int $draftYear, int $runToken): ?array
            {
                $this->peeks->append($runToken);
                $row = parent::peekNextPending($draftYear, $runToken);
                if ($row !== null && ($this->everyPeek || count($this->peeks) === 1)) {
                    $this->rival->claimNextPending($draftYear, 999999999999998);
                }

                return $row;
            }
        };
    }

    public function testClaimNextPeeksAgainAfterLosingTheRace(): void
    {
        $this->emptyQueue();
        $lost = $this->insertLookup('plr', self::PID, 'Zz Lost Race', 8888, 'pending');
        $next = $this->insertLookup('plr', self::PID_B, 'Zz Next Row', 8888, 'pending');
        $peeks = new \ArrayObject();
        $repo = $this->racedRepo(false, $peeks);

        $claimed = $repo->claimNextPending(8888, self::RUN);

        self::assertNotNull($claimed);
        self::assertSame($next, $claimed['id']);
        self::assertCount(2, $peeks);
        self::assertSame(1, $this->lookup($lost)['attempts']);
        self::assertSame('generating', $this->lookup($next)['status']);
    }

    public function testClaimNextPeeksAtMostTwice(): void
    {
        $this->emptyQueue();
        for ($i = 0; $i < 4; $i++) {
            $this->insertLookup('plr', self::PID + $i, 'Zz Race ' . $i, 8888, 'pending');
        }
        $peeks = new \ArrayObject();
        $repo = $this->racedRepo(true, $peeks);

        self::assertNull($repo->claimNextPending(8888, self::RUN));
        self::assertCount(2, $peeks);
    }

    public function testClaimNextSkipsRowParkedByThisRun(): void
    {
        $this->emptyQueue();
        $id = $this->insertLookup('plr', self::PID, 'Zz Parked Here', 8888, 'pending', ['parked_run' => self::RUN, 'attempts' => 1]);

        self::assertNull($this->repo->claimNextPending(8888, self::RUN));
        self::assertSame('pending', $this->lookup($id)['status']);
        self::assertSame(1, $this->lookup($id)['attempts']);
    }

    public function testClaimNextTakesRowParkedByEarlierRun(): void
    {
        $this->emptyQueue();
        $id = $this->insertLookup('plr', self::PID, 'Zz Parked Before', 8888, 'pending', ['parked_run' => self::OTHER_RUN, 'attempts' => 1]);

        $claimed = $this->repo->claimNextPending(8888, self::RUN);

        self::assertNotNull($claimed);
        self::assertSame($id, $claimed['id']);
        self::assertSame(2, $this->lookup($id)['attempts']);
    }

    public function testPeekNextHonorsYearAndRunWithoutClaiming(): void
    {
        $this->emptyQueue();
        $this->insertLookup('plr', self::PID, 'Zz Peek Other Year', 8887, 'pending');
        $this->insertLookup('plr', self::PID_B, 'Zz Peek Parked', 8888, 'pending', ['parked_run' => self::RUN]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Peek Target', 8888, 'pending', ['pos' => 'SF', 'age' => 20]);

        $peeked = $this->repo->peekNextPending(8888, self::RUN);

        self::assertSame(
            ['id' => $id, 'kind' => 'draft_class', 'name' => 'Zz Peek Target', 'pos' => 'SF', 'age' => 20, 'draft_year' => 8888],
            $peeked
        );
        self::assertSame('pending', $this->lookup($id)['status']);
        self::assertSame(0, $this->lookup($id)['attempts']);
    }

    public function testParkFlakyBelowCapReturnsToPending(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Flaky', 8888, 'generating', ['attempts' => 4]);

        self::assertSame(['outcome' => 'pending'], $this->repo->parkByCause($id, self::RUN, 'flaky'));

        $row = $this->lookup($id);
        self::assertSame('pending', $row['status']);
        self::assertSame(self::RUN, $row['parked_run']);
        self::assertSame('flaky', $row['last_cause']);
        self::assertSame(4, $row['attempts']);
        self::assertNull($row['claimed_at']);
    }

    public function testParkAtAttemptCapBecomesUnresolved(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Cap', 8888, 'generating', [
            'attempts' => CollegeLookupRepository::MAX_ATTEMPTS,
            'suggested_college' => 'Stale Guess',
        ]);

        self::assertSame(['outcome' => 'unresolved'], $this->repo->parkByCause($id, self::RUN, 'flaky'));

        $row = $this->lookup($id);
        self::assertSame('unresolved', $row['status']);
        self::assertNull($row['suggested_college']);
        self::assertSame(CollegeLookupRepository::MAX_ATTEMPTS, $row['attempts']);
    }

    public function testParkAuthRefundsAttemptAndStaysPending(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Auth', 8888, 'generating', ['attempts' => 2]);

        self::assertSame(['outcome' => 'pending'], $this->repo->parkByCause($id, self::RUN, 'auth'));

        $row = $this->lookup($id);
        self::assertSame('pending', $row['status']);
        self::assertSame(1, $row['attempts']);
        self::assertSame('auth', $row['last_cause']);
    }

    public function testParkUsageLimitAtCapStaysPending(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Usage', 8888, 'generating', [
            'attempts' => CollegeLookupRepository::MAX_ATTEMPTS,
        ]);

        self::assertSame(['outcome' => 'pending'], $this->repo->parkByCause($id, self::RUN, 'usage_limit'));

        $row = $this->lookup($id);
        self::assertSame('pending', $row['status']);
        self::assertSame(CollegeLookupRepository::MAX_ATTEMPTS - 1, $row['attempts']);
    }

    public function testParkRefusesUnknownCauseBeforeReadingTheRow(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        $this->repo->parkByCause(0, self::RUN, 'bogus');
    }

    public function testParkIgnoresRowThatIsNotGenerating(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Pending', 8888, 'pending', ['attempts' => 5]);

        self::assertSame(['outcome' => 'none'], $this->repo->parkByCause($id, self::RUN, 'flaky'));

        $row = $this->lookup($id);
        self::assertSame('pending', $row['status']);
        self::assertNull($row['last_cause']);
        self::assertNull($row['parked_run']);
        self::assertSame(5, $row['attempts']);
    }
}
