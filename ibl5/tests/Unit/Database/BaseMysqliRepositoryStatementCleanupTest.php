<?php

declare(strict_types=1);

namespace Tests\Unit\Database;

use Database\StatementTimeout;
use Monolog\Handler\TestHandler;
use Monolog\Logger;
use PHPUnit\Framework\MockObject\MockObject;
use PHPUnit\Framework\TestCase;

/**
 * A repository method that throws must close its prepared statement first,
 * whatever the database error code is.
 */
class BaseMysqliRepositoryStatementCleanupTest extends TestCase
{
    private TestHandler $logs;

    protected function setUp(): void
    {
        \Database\BaseMysqliRepository::clearSharedLeagueContext();
        $this->logs = new TestHandler();
    }

    public function testExecuteClosesStatementOnceWhenExecuteThrowsDuplicateKey(): void
    {
        $thrown = new \mysqli_sql_exception('Duplicate entry', 1062);
        $stmt = $this->statementExpectingOneClose();
        $stmt->method('execute')->willThrowException($thrown);
        $repo = $this->repository($stmt);

        $caught = null;
        try {
            $repo->callExecute('SELECT 1');
        } catch (\mysqli_sql_exception $e) {
            $caught = $e;
        }

        self::assertSame($thrown, $caught);
        self::assertSame([], $this->logs->getRecords());
    }

    public function testExecuteClosesStatementOnceAndLogsWhenExecuteTimesOut(): void
    {
        $thrown = new \mysqli_sql_exception('Query execution was interrupted', StatementTimeout::ER_STATEMENT_TIMEOUT);
        $stmt = $this->statementExpectingOneClose();
        $stmt->method('execute')->willThrowException($thrown);
        $repo = $this->repository($stmt);

        $caught = null;
        try {
            $repo->callExecute('SELECT 1');
        } catch (\mysqli_sql_exception $e) {
            $caught = $e;
        }

        self::assertSame($thrown, $caught);
        $this->assertOneTimeoutRecord();
    }

    public function testFetchAllClosesStatementOnceWhenGetResultThrows(): void
    {
        $thrown = new \mysqli_sql_exception('Subquery returns more than 1 row', 1242);
        $stmt = $this->statementExpectingOneClose();
        $stmt->method('execute')->willReturn(true);
        $stmt->method('get_result')->willThrowException($thrown);
        $repo = $this->repository($stmt);

        $caught = null;
        try {
            $repo->callFetchAll('SELECT 1');
        } catch (\mysqli_sql_exception $e) {
            $caught = $e;
        }

        self::assertSame($thrown, $caught);
        self::assertSame([], $this->logs->getRecords());
    }

    public function testFetchOneClosesStatementOnceWhenGetResultThrows(): void
    {
        $thrown = new \mysqli_sql_exception('Subquery returns more than 1 row', 1242);
        $stmt = $this->statementExpectingOneClose();
        $stmt->method('execute')->willReturn(true);
        $stmt->method('get_result')->willThrowException($thrown);
        $repo = $this->repository($stmt);

        $caught = null;
        try {
            $repo->callFetchOne('SELECT 1');
        } catch (\mysqli_sql_exception $e) {
            $caught = $e;
        }

        self::assertSame($thrown, $caught);
        self::assertSame([], $this->logs->getRecords());
    }

    public function testFetchAllClosesStatementOnceAndLogsWhenGetResultTimesOut(): void
    {
        $thrown = new \mysqli_sql_exception('Query execution was interrupted', StatementTimeout::ER_STATEMENT_TIMEOUT);
        $stmt = $this->statementExpectingOneClose();
        $stmt->method('execute')->willReturn(true);
        $stmt->method('get_result')->willThrowException($thrown);
        $repo = $this->repository($stmt);

        $caught = null;
        try {
            $repo->callFetchAll('SELECT 1');
        } catch (\mysqli_sql_exception $e) {
            $caught = $e;
        }

        self::assertSame($thrown, $caught);
        $this->assertOneTimeoutRecord();
    }

    private function statementExpectingOneClose(): \mysqli_stmt&MockObject
    {
        $stmt = $this->createMock(\mysqli_stmt::class);
        $stmt->expects($this->once())->method('close')->willReturn(true);

        return $stmt;
    }

    private function assertOneTimeoutRecord(): void
    {
        $records = $this->logs->getRecords();

        self::assertCount(1, $records);
        self::assertStringStartsWith('Statement timed out (max_statement_time): ', $records[0]->message);
    }

    private function repository(\mysqli_stmt $stmt): StatementCleanupRepository
    {
        $db = self::createStub(\mysqli::class);
        $db->method('prepare')->willReturn($stmt);

        $repo = new StatementCleanupRepository($db);
        $repo->setLogger(new Logger('test', [$this->logs]));

        return $repo;
    }
}

/** Exposes the protected query helpers so the tests can call them. */
class StatementCleanupRepository extends \Database\BaseMysqliRepository
{
    public function callExecute(string $query): int
    {
        return $this->execute($query);
    }

    /** @return array<string, mixed>|null */
    public function callFetchOne(string $query): ?array
    {
        return $this->fetchOne($query);
    }

    /** @return array<int, array<string, mixed>> */
    public function callFetchAll(string $query): array
    {
        return $this->fetchAll($query);
    }
}
