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

    private CollegeLookupRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new CollegeLookupRepository($this->db);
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

    public function testApproveDraftClassSkipsAmbiguousPlrName(): void
    {
        $this->insertTestPlayer(self::PID, 'Zz Twin Name', ['college' => '', 'draftyear' => 8888]);
        $this->insertTestPlayer(self::PID_B, 'Zz Twin Name', ['college' => '', 'draftyear' => 8888]);
        $id = $this->insertLookup('draft_class', 0, 'Zz Twin Name', 8888, 'suggested');

        self::assertSame('approved', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('', $this->plrCollege(self::PID));
        self::assertSame('', $this->plrCollege(self::PID_B));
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

        self::assertSame('approved', $this->repo->approve($id, 'Gonzaga'));
        self::assertSame('', $this->plrCollege(self::PID));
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

    public function testApproveWritesTrimmedCollegeToDraftClass(): void
    {
        $this->insertDraftClassRow('Zz Approve Prospect', 'PG', ['college' => '']);
        $id = $this->insertLookup('draft_class', 0, 'Zz Approve Prospect', 8888, 'suggested');

        self::assertSame('approved', $this->repo->approve($id, '  Gonzaga '));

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

        $this->repo->enqueueDraftClassMissingCollege(8888);

        $row = $this->one("SELECT `college` FROM `ibl_draft_class` WHERE `name` = 'Zz Test Prospect'");
        self::assertSame('Gonzaga', $row['college']);
        self::assertSame(0, $this->countLookups("`player_name` = 'Zz Test Prospect' AND `status` = 'pending'"));
    }

    // ── claim / park ───────────────────────────────────────────────────────────

    public function testParkUsageLimitSetsBlockedUntil(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Usage', 2006, 'generating', ['route' => 'actions', 'attempts' => 1]);

        $result = $this->repo->parkByCause($id, 'actions', 'usage_limit', time() + 1800);

        self::assertNotNull($result['blocked_until']);
        $row = $this->one('SELECT `blocked_until` > NOW() AS future, `status` FROM `ibl_college_lookups` WHERE `id` = ' . $id);
        self::assertSame(1, $row['future']);
        self::assertSame('pending', $row['status']);

        $claimed = $this->repo->claimNextPending('actions');
        self::assertTrue($claimed === null || $claimed['id'] !== $id);
    }

    public function testParkFailedOutcomeBecomesUnresolved(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Failed', 2006, 'generating', [
            'attempts' => 1,
            'created_at' => date('Y-m-d H:i:s', time() - 2 * 86400),
        ]);

        $result = $this->repo->parkByCause($id, 'actions', 'flaky', null);

        self::assertSame('failed', $result['outcome']);
        self::assertSame('unresolved', $this->lookup($id)['status']);
    }

    public function testClaimNextPendingSkipsForeignRoute(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Route Mac', 2006, 'pending', ['route' => 'mac']);
        $this->db->query('UPDATE `ibl_college_lookups` SET `routed_at` = NOW() WHERE `id` = ' . $id);

        $foreign = $this->repo->claimNextPending('actions');
        self::assertTrue($foreign === null || $foreign['id'] !== $id);
        self::assertSame('pending', $this->lookup($id)['status']);

        // Other pending rows may sort ahead of ours; drain until ours or none.
        $claimed = null;
        for ($i = 0; $i < 1000; $i++) {
            $claimed = $this->repo->claimNextPending('mac');
            if ($claimed === null || $claimed['id'] === $id) {
                break;
            }
        }
        self::assertNotNull($claimed);
        self::assertSame($id, $claimed['id']);
        self::assertSame('generating', $this->lookup($id)['status']);
    }

    /** Drop the seeded queue inside the rolled-back transaction, so ours are the only rows. */
    private function emptyQueue(): void
    {
        $this->db->query('DELETE FROM `ibl_college_lookups`');
    }

    public function testClaimReturnsTheOldestRowWithItsFields(): void
    {
        $this->emptyQueue();
        // The past blocked_until sorts the older row after the newer one in idx_claim.
        $older = $this->insertLookup('draft_class', 0, 'Zz Older', 8888, 'pending', [
            'pos' => 'PG',
            'age' => 22,
            'blocked_until' => '2001-01-01 00:00:00',
        ]);
        $newer = $this->insertLookup('plr', self::PID, 'Zz Newer', 2006, 'pending', ['pos' => 'C']);

        $expected = ['id' => $older, 'kind' => 'draft_class', 'name' => 'Zz Older', 'pos' => 'PG', 'age' => 22, 'draft_year' => 8888];
        self::assertSame($expected, $this->repo->peekNextPending('actions'));
        self::assertSame($expected, $this->repo->claimNextPending('actions'));
        $claimed = $this->lookup($older);
        self::assertSame('generating', $claimed['status']);
        self::assertSame(1, $claimed['attempts']);
        self::assertNull($claimed['blocked_until']);

        self::assertSame(
            ['id' => $newer, 'kind' => 'plr', 'name' => 'Zz Newer', 'pos' => 'C', 'age' => null, 'draft_year' => 2006],
            $this->repo->claimNextPending('actions')
        );
        self::assertNull($this->repo->claimNextPending('actions'));
    }

    public function testFreshActionsRowIsClaimedByActionsOnly(): void
    {
        $this->emptyQueue();
        $id = $this->insertLookup('plr', self::PID, 'Zz Route Actions', 2006, 'pending', ['route' => 'actions']);

        self::assertNull($this->repo->claimNextPending('mac'));
        self::assertSame($id, $this->repo->claimNextPending('actions')['id'] ?? null);
    }

    public function testBlockedRowIsNotClaimable(): void
    {
        $this->emptyQueue();
        $id = $this->insertLookup('plr', self::PID, 'Zz Blocked', 2006, 'pending', ['blocked_until' => '2099-01-01 00:00:00']);

        self::assertNull($this->repo->peekNextPending('actions'));
        self::assertNull($this->repo->claimNextPending('actions'));
        self::assertSame('pending', $this->lookup($id)['status']);
    }

    public function testPeekRefusesUnknownHost(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        $this->repo->peekNextPending('bogus');
    }

    public function testClaimRefusesUnknownHost(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        $this->repo->claimNextPending('bogus');
    }

    public function testParkRefusesUnknownHostBeforeReadingTheRow(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        $this->repo->parkByCause(0, 'bogus', 'flaky', null);
    }

    public function testParkRefusesUnknownCauseBeforeReadingTheRow(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        $this->repo->parkByCause(0, 'mac', 'bogus', null);
    }

    public function testParkIgnoresARowThatIsNotGenerating(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Pending', 2006, 'pending');

        self::assertSame(
            ['outcome' => 'none', 'route' => null, 'blocked_until' => null],
            $this->repo->parkByCause($id, 'actions', 'flaky', null)
        );
        self::assertNull($this->lookup($id)['last_cause']);
    }

    public function testParkKeepsStoredCountersAndRoute(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Counters', 2006, 'generating', [
            'route' => 'mac',
            'attempts' => 4,
            'flaky_failures' => 2,
            'transport_failures' => 3,
            'usage_waits' => 5,
            'auth_failed_hosts' => 'mac',
        ]);

        self::assertSame(
            ['outcome' => 'failed', 'route' => 'mac', 'blocked_until' => null],
            $this->repo->parkByCause($id, 'mac', 'prompt', null)
        );

        $row = $this->lookup($id);
        self::assertSame('mac', $row['route']);
        self::assertSame('prompt', $row['last_cause']);
        self::assertSame(4, $row['attempts']);
        self::assertSame(2, $row['flaky_failures']);
        self::assertSame(3, $row['transport_failures']);
        self::assertSame(5, $row['usage_waits']);
        self::assertSame('mac', $row['auth_failed_hosts']);
    }

    public function testParkFailsARowAtTheAttemptBackstop(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Backstop', 2006, 'generating', ['attempts' => 20]);

        self::assertSame('failed', $this->repo->parkByCause($id, 'actions', 'flaky', null)['outcome']);
    }

    public function testParkRetryNowLeavesTheRowUnblocked(): void
    {
        $id = $this->insertLookup('plr', self::PID, 'Zz Park Retry', 2006, 'generating', ['attempts' => 1]);

        self::assertSame(
            ['outcome' => 'retry_now', 'route' => 'actions', 'blocked_until' => null],
            $this->repo->parkByCause($id, 'actions', 'flaky', null)
        );
        $row = $this->lookup($id);
        self::assertSame('pending', $row['status']);
        self::assertSame(1, $row['flaky_failures']);
        self::assertNull($row['blocked_until']);
    }
}
