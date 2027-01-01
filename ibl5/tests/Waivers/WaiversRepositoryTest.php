<?php

declare(strict_types=1);

namespace Tests\Waivers;

use League\JsbConstants;
use PHPUnit\Framework\TestCase;
use Waivers\WaiversRepository;
use Waivers\WaiverSignOutcome;
use Tests\WideUnit\Mocks\MockDatabase;

class WaiversRepositoryTest extends TestCase
{
    private MockDatabase $mockDb;
    private WaiversRepository $repository;

    protected function setUp(): void
    {
        // Create MockDatabase that duck-types mysqli for testing
        $this->mockDb = new MockDatabase();
        $this->repository = new WaiversRepository($this->mockDb);
    }

    // Tests for getUserByUsername, getTeamByName, getTeamTotalSalary, and getPlayerByID
    // have been moved to CommonRepositoryTest as these methods now delegate to CommonRepository

    public function testDropPlayerToWaiversExecutesCorrectQuery(): void
    {
        $this->mockDb->setReturnTrue(true);
        
        $result = $this->repository->dropPlayerToWaivers(123, 1, $this->seasonStub(), 1234567890);
        
        $this->assertTrue($result);
        
        $queries = $this->mockDb->getExecutedQueries();
        $this->assertCount(1, $queries);
        $this->assertStringContainsString('UPDATE ibl_plr', $queries[0]);
        $this->assertStringContainsString('ordinal', $queries[0]);
        $this->assertStringContainsString('1000', $queries[0]);
        $this->assertStringContainsString('droptime', $queries[0]);
        $this->assertStringContainsString('1234567890', $queries[0]);
        $this->assertStringContainsString('WHERE pid = 123', $queries[0]);
    }
    
    public function testSignPlayerFromWaiversWithNewContract(): void
    {
        $this->mockDb->setReturnTrue(true);
        
        $team = [
            'team_name' => 'Boston Celtics',
            'teamid' => 2
        ];

        $contractData = [
            'hasExistingContract' => false,
            'salary' => 103
        ];
        
        $result = $this->repository->signPlayerFromWaivers(
            123,
            $team,
            $contractData,
            $this->seasonStub()
        );
        
        $this->assertSame(WaiverSignOutcome::Signed, $result);
        
        $queries = $this->mockDb->getExecutedQueries();
        $this->assertCount(1, $queries);
        $this->assertStringContainsString('UPDATE ibl_plr', $queries[0]);
        $this->assertStringContainsString('ordinal', $queries[0]);
        $this->assertStringContainsString('800', $queries[0]);
        $this->assertStringContainsString('salary_yr1', $queries[0]);
        $this->assertStringContainsString('103', $queries[0]);
        $this->assertStringContainsString('cy = 0', $queries[0]);
        $this->assertStringContainsString('cyt = 1', $queries[0]);
        $this->assertStringContainsString('droptime', $queries[0]);
        $this->assertStringContainsString('= 0', $queries[0]);
    }
    
    public function testSignPlayerFromWaiversWithExistingContract(): void
    {
        $this->mockDb->setReturnTrue(true);
        
        $team = [
            'team_name' => 'Boston Celtics',
            'teamid' => 2
        ];

        $contractData = [
            'hasExistingContract' => true,
            'salary' => 500
        ];
        
        $result = $this->repository->signPlayerFromWaivers(
            123,
            $team,
            $contractData,
            $this->seasonStub()
        );
        
        $this->assertSame(WaiverSignOutcome::Signed, $result);
        
        $queries = $this->mockDb->getExecutedQueries();
        $this->assertCount(1, $queries);
        $this->assertStringContainsString('UPDATE ibl_plr', $queries[0]);
        $this->assertStringContainsString('ordinal', $queries[0]);
        $this->assertStringContainsString('800', $queries[0]);
        $this->assertStringNotContainsString('salary_yr1', $queries[0]);
    }
    
    public function testSignPlayerFromWaiversWithNewContractDuringFreeAgency(): void
    {
        $this->mockDb->setReturnTrue(true);

        $team = [
            'team_name' => 'Los Angeles Lakers',
            'teamid' => 14
        ];

        $contractData = [
            'hasExistingContract' => false,
            'salary' => 76
        ];

        $result = $this->repository->signPlayerFromWaivers(
            456,
            $team,
            $contractData,
            $this->seasonStub()
        );

        $this->assertSame(WaiverSignOutcome::Signed, $result);

        $queries = $this->mockDb->getExecutedQueries();
        $this->assertCount(1, $queries);
        $this->assertStringContainsString('UPDATE ibl_plr', $queries[0]);
        $this->assertStringContainsString('ordinal', $queries[0]);
        $this->assertStringContainsString('800', $queries[0]);
        $this->assertStringContainsString('salary_yr1 = 76', $queries[0]);
        $this->assertStringContainsString('cy = 0', $queries[0]);
        $this->assertStringContainsString('cyt = 1', $queries[0]);
        $this->assertStringContainsString('droptime', $queries[0]);
        $this->assertStringContainsString('= 0', $queries[0]);
    }

    // ==================== Single-row guard ====================

    /**
     * Every eligibility read and guarded write ends in LIMIT 1, in both phases.
     *
     * @return iterable<string, array{bool}>
     */
    public static function phaseProvider(): iterable
    {
        yield 'in-season' => [false];
        yield 'offseason' => [true];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('phaseProvider')]
    public function testEligibilityReadsAndWritesEndWithLimitOne(bool $offseason): void
    {
        $this->mockDb->onQuery('SELECT 1 FROM ibl_plr WHERE pid', [['found' => 1]]);
        $season = $this->seasonStub($offseason);

        $this->assertTrue($this->repository->isPlayerDroppableByTeam(123, 1, $season));
        $this->assertTrue($this->repository->isPlayerSignable(123, $season));
        $this->mockDb->setReturnTrue(true);
        $this->repository->dropPlayerToWaivers(123, 1, $season, 1234567890);
        $this->repository->signPlayerFromWaivers(123, ['teamid' => 2, 'team_name' => 'T'], ['hasExistingContract' => false, 'salary' => 103], $season);
        $this->repository->signPlayerFromWaivers(123, ['teamid' => 2, 'team_name' => 'T'], ['hasExistingContract' => true, 'salary' => 500], $season);

        $prepared = $this->mockDb->getPreparedQueries();
        $this->assertCount(5, $prepared);
        foreach ($prepared as $sql) {
            $this->assertMatchesRegularExpression('/\sLIMIT 1\s*$/', $sql);
        }
    }

    public function testOffseasonSignRuleRequiresNoTeamOrWaivedOrdinal(): void
    {
        $this->mockDb->onQuery('SELECT 1 FROM ibl_plr WHERE pid', [['found' => 1]]);
        $season = $this->seasonStub(true);

        $this->repository->isPlayerSignable(123, $season);
        $this->mockDb->setReturnTrue(true);
        $this->repository->signPlayerFromWaivers(123, ['teamid' => 2, 'team_name' => 'T'], ['hasExistingContract' => false, 'salary' => 103], $season);
        $this->repository->signPlayerFromWaivers(123, ['teamid' => 2, 'team_name' => 'T'], ['hasExistingContract' => true, 'salary' => 500], $season);

        $prepared = $this->mockDb->getPreparedQueries();
        $this->assertCount(3, $prepared);
        foreach ($prepared as $sql) {
            $plain = str_replace('`', '', $sql);
            $this->assertStringContainsString('pid = ?', $plain);
            $this->assertStringContainsString('(teamid = 0 OR ordinal > ' . JsbConstants::WAIVERS_ORDINAL . ')', $plain);
        }
    }

    // ==================== DI Seam ====================

    public function testInjectedChannelLoggerReceivesCallOnDbError(): void
    {
        $mockDb = new MockDatabase();
        $mockDb->setReturnTrue(false); // make the UPDATE fail → RuntimeException → logger path

        $logger = $this->createMock(\Psr\Log\LoggerInterface::class);
        $logger->expects($this->once())->method('error')
            ->with('Failed to sign player from waivers', self::arrayHasKey('error'));

        $repo = new WaiversRepository($mockDb, $logger);
        $result = $repo->signPlayerFromWaivers(
            123,
            ['teamid' => 1, 'team_name' => 'Test'],
            ['hasExistingContract' => false, 'salary' => 100],
            $this->seasonStub()
        );

        $this->assertSame(WaiverSignOutcome::DatabaseError, $result);
    }

    public function testDropPlayerToWaiversLogsChannelErrorOnDbError(): void
    {
        $mockDb = new MockDatabase();
        $mockDb->setReturnTrue(false); // make the UPDATE fail → RuntimeException → logger path

        $logger = $this->createMock(\Psr\Log\LoggerInterface::class);
        $logger->expects($this->once())->method('error')
            ->with('Failed to drop player to waivers', self::arrayHasKey('error'));

        $repo = new WaiversRepository($mockDb, $logger);
        $result = $repo->dropPlayerToWaivers(1, 1, $this->seasonStub(), 1700000000);

        $this->assertFalse($result);
    }

    public function testDropPlayerToWaiversDoesNotLogOnSuccess(): void
    {
        $mockDb = new MockDatabase();
        $mockDb->setReturnTrue(true);

        $logger = $this->createMock(\Psr\Log\LoggerInterface::class);
        $logger->expects($this->never())->method('error');

        $repo = new WaiversRepository($mockDb, $logger);
        $result = $repo->dropPlayerToWaivers(1, 1, $this->seasonStub(), 1700000000);

        $this->assertTrue($result);
    }

    public function testConstructsWithoutLoggerArgAndFallbackFires(): void
    {
        // no logger arg → fallback fires; prove the repo is usable (no TypeError)
        $mockDb = new MockDatabase();
        $repo = new WaiversRepository($mockDb);
        $mockDb->setReturnTrue(true);
        $result = $repo->dropPlayerToWaivers(1, 1, $this->seasonStub(), time());
        $this->assertTrue($result);
    }

    private function seasonStub(bool $offseason = false): \Season\Season
    {
        $season = self::createStub(\Season\Season::class);
        $season->method('isOffseasonPhase')->willReturn($offseason);

        return $season;
    }
}
