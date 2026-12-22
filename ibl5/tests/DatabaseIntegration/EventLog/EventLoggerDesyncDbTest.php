<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\EventLog;

use EventLog\EventLogger;
use Monolog\Handler\TestHandler;
use Monolog\Logger;
use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Tests\EventLog\PendingEventFactory;

/**
 * Runs the shutdown flush on a real connection that still holds an unread reply.
 *
 * Every test opens its own connection inside a transaction. tearDown() closes
 * it, which rolls the row back, so ibl_events is left as it was.
 */
#[Group('database')]
#[Group('mutation-unsafe')]
class EventLoggerDesyncDbTest extends DatabaseTestCase
{
    /** @var list<\mysqli> */
    private array $openMysqli = [];

    protected function setUp(): void
    {
        parent::setUp();
        EventLogger::reset();
    }

    protected function tearDown(): void
    {
        EventLogger::reset();
        foreach ($this->openMysqli as $conn) {
            try {
                $conn->close();
            } catch (\Throwable) {
                // Already closed
            }
        }
        $this->openMysqli = [];

        parent::tearDown();
    }

    public function testUnreadReplyLosesRowAndNamesTheError(): void
    {
        $conn = $this->openMysqli();
        $conn->begin_transaction();
        $before = $this->eventCount($conn);
        $handler = new TestHandler();

        $pending = $this->leaveReplyUnread($conn);
        EventLogger::arm(PendingEventFactory::make(), $conn);
        EventLogger::flush(null, static function (): void {}, new Logger('perf', [$handler]));

        $records = $handler->getRecords();
        self::assertCount(1, $records);
        self::assertSame('mysqli_sql_exception', $records[0]->context['exception_class'] ?? null);
        self::assertSame(2014, $records[0]->context['exception_code'] ?? null);
        self::assertSame(2014, $records[0]->context['connection_errno'] ?? null);

        $pending->free();
        self::assertSame($before, $this->eventCount($conn));
    }

    public function testFlushSavesRowOnceReplyIsRead(): void
    {
        $conn = $this->openMysqli();
        $conn->begin_transaction();
        $before = $this->eventCount($conn);
        $handler = new TestHandler();

        $pending = $this->leaveReplyUnread($conn);
        $pending->free();
        EventLogger::arm(PendingEventFactory::make(), $conn);
        EventLogger::flush(null, static function (): void {}, new Logger('perf', [$handler]));

        self::assertSame([], $handler->getRecords());
        self::assertSame($before + 1, $this->eventCount($conn));
    }

    private function leaveReplyUnread(\mysqli $conn): \mysqli_result
    {
        $pending = $conn->query('SELECT 1 UNION ALL SELECT 2', MYSQLI_USE_RESULT);
        self::assertInstanceOf(\mysqli_result::class, $pending);

        return $pending;
    }

    private function eventCount(\mysqli $conn): int
    {
        $result = $conn->query('SELECT COUNT(*) AS total FROM ibl_events');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);
        self::assertIsInt($row['total']);

        return $row['total'];
    }

    private function openMysqli(): \mysqli
    {
        $conn = new \mysqli();
        $conn->options(MYSQLI_OPT_INT_AND_FLOAT_NATIVE, 1);
        $conn->real_connect(
            self::env('DB_HOST'),
            self::env('DB_USER'),
            self::env('DB_PASS'),
            self::env('DB_NAME')
        );
        if ($conn->connect_errno !== 0) {
            self::fail('Database connection failed: ' . $conn->connect_error);
        }
        $this->openMysqli[] = $conn;

        return $conn;
    }

    private static function env(string $name): string
    {
        $value = getenv($name);
        if ($value === false || $value === '') {
            self::fail("Environment variable $name is not set; database integration tests need a real MariaDB connection.");
        }

        return $value;
    }
}
