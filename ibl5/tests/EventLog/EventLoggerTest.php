<?php

declare(strict_types=1);

namespace Tests\EventLog;

use EventLog\EventLogger;
use EventLog\EventLogRepository;
use Monolog\Handler\TestHandler;
use Monolog\Level;
use Monolog\Logger;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\DoesNotPerformAssertions;
use PHPUnit\Framework\TestCase;

require_once __DIR__ . '/litespeed-finish-stub.php';

final class EventLoggerTest extends TestCase
{
    private \mysqli $fakeMysqli;

    protected function setUp(): void
    {
        EventLogger::reset();
        // A stub mysqli — arm() stores the reference; flush() with injected repo never uses it.
        $this->fakeMysqli = self::createStub(\mysqli::class);
    }

    protected function tearDown(): void
    {
        EventLogger::reset();
    }

    public function testFlushWithoutArmDoesNothing(): void
    {
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->never())->method('insert');

        EventLogger::flush($repo);
    }

    public function testFlushPassesArmedEventAndAction(): void
    {
        $repo = $this->createMock(EventLogRepository::class);
        $event = PendingEventFactory::make('/ibl5/trade.php', 'testgm', 1_700_000_123);
        $repo->expects($this->once())
             ->method('insert')
             ->with($event, self::anything(), 'trade_submitted');

        EventLogger::arm($event, $this->fakeMysqli);
        EventLogger::setAction('trade_submitted');
        EventLogger::flush($repo);
    }

    public function testSecondFlushIsNoOp(): void
    {
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->once())->method('insert');

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo);
        EventLogger::flush($repo);
    }

    #[DoesNotPerformAssertions]
    public function testFlushWithUnavailableConnectionIsSilent(): void
    {
        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        // reset to simulate the "connection gone" path (pendingDb will be nulled).
        EventLogger::reset();
        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);

        // Provide a repo that throws to simulate a closed-connection scenario.
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willThrowException(new \Exception('Connection closed'));

        // Must not throw.
        EventLogger::flush($repo);
    }

    public function testFlushSwallowsRepositoryException(): void
    {
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willThrowException(new \RuntimeException('DB error'));

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo);  // must not throw

        // State is reset in finally — a second flush must be a no-op.
        $repo2 = $this->createMock(EventLogRepository::class);
        $repo2->expects($this->never())->method('insert');
        EventLogger::flush($repo2);
    }

    public function testFlushResetsStateWhenConnectionIsMissing(): void
    {
        // flush() returns early when it has no repo and no stored connection.
        // The finally block must still clear the pending row, or a later
        // flush would write it.
        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        (new \ReflectionProperty(EventLogger::class, 'pendingDb'))->setValue(null, null);

        EventLogger::flush();

        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->never())->method('insert');
        EventLogger::flush($repo);
    }

    public function testFlushMutesRepositoryLoggerBeforeInsert(): void
    {
        // A failed query makes the repository log at error level, which posts
        // to Discord, before it throws. flush() must swap in a silent logger
        // before it runs the update.
        $calls = [];
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->once())
             ->method('setLogger')
             ->with(self::isInstanceOf(\Psr\Log\NullLogger::class))
             ->willReturnCallback(static function () use (&$calls): void {
                 $calls[] = 'setLogger';
             });
        $repo->expects($this->once())
             ->method('insert')
             ->willReturnCallback(static function () use (&$calls): int {
                 $calls[] = 'insert';
                 return 1;
             });

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo);

        self::assertSame(['setLogger', 'insert'], $calls);
    }

    public function testSetActionTruncatesToColumnWidth(): void
    {
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->once())
             ->method('insert')
             ->with(self::anything(), self::anything(), self::callback(
                 static fn (mixed $action): bool => is_string($action) && strlen($action) === 64
             ));

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::setAction(str_repeat('a', 100));
        EventLogger::flush($repo);
    }

    public function testSetActionLastWriteWins(): void
    {
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->once())
             ->method('insert')
             ->with(self::anything(), self::anything(), 'second');

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::setAction('first');
        EventLogger::setAction('second');
        EventLogger::flush($repo);
    }

    public function testFinishRequestRunsBeforeInsert(): void
    {
        $calls = [];
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->once())
             ->method('insert')
             ->willReturnCallback(static function () use (&$calls): int {
                 $calls[] = 'insert';
                 return 1;
             });

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, static function () use (&$calls): void {
            $calls[] = 'finish';
        });

        self::assertSame(['finish', 'insert'], $calls);
    }

    public function testFlushDefaultsToLitespeedFinishRequest(): void
    {
        $repo = self::createStub(EventLogRepository::class);
        $before = LitespeedFinishSpy::$calls;

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo);

        self::assertSame($before + 1, LitespeedFinishSpy::$calls);
    }

    public function testInjectedFinisherReplacesLitespeedFinishRequest(): void
    {
        // The stub makes litespeed_finish_request() exist, so this pins that
        // an injected finisher wins over the SAPI default.
        $repo = self::createStub(EventLogRepository::class);
        $before = LitespeedFinishSpy::$calls;
        $injected = 0;

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, static function () use (&$injected): void {
            $injected++;
        });

        self::assertSame(1, $injected);
        self::assertSame($before, LitespeedFinishSpy::$calls);
    }

    public function testFlushPassesNormalizedStatusToInsert(): void
    {
        // http_response_code() is process-global, and earlier tests in the
        // suite set it, so inject the reader. false (no response) -> null.
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->once())
             ->method('insert')
             ->with(self::anything(), null, null);

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, null, null, static fn (): bool => false);
    }

    public function testFlushPassesReadStatusCodeToInsert(): void
    {
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->once())
             ->method('insert')
             ->with(self::anything(), 302, null);

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, null, null, static fn (): int => 302);
    }

    public function testThrowingRepositoryLogsExactlyOnePerfWarning(): void
    {
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willThrowException(new \RuntimeException('Query execution was interrupted'));

        $handler = new TestHandler();
        $logger = new Logger('perf', [$handler]);

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, null, $logger);

        $records = $handler->getRecords();
        self::assertCount(1, $records);
        self::assertSame('Request event logging failed', $records[0]->message);
        self::assertSame(Level::Warning, $records[0]->level);
        self::assertSame('Query execution was interrupted', $records[0]->context['exception'] ?? null);
    }

    public function testFailedFlushLogsClassCodeAndConnectionErrno(): void
    {
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willThrowException(
            new \mysqli_sql_exception("Commands out of sync; you can't run this command now", 2014)
        );
        $handler = new TestHandler();

        EventLogger::arm(PendingEventFactory::make(), new \mysqli());
        EventLogger::flush($repo, null, new Logger('perf', [$handler]));

        $records = $handler->getRecords();
        self::assertCount(1, $records);
        self::assertSame('mysqli_sql_exception', $records[0]->context['exception_class'] ?? null);
        self::assertSame(2014, $records[0]->context['exception_code'] ?? null);
        self::assertSame(0, $records[0]->context['connection_errno'] ?? null);
    }

    public function testFailedFlushLogsNullErrnoWhenConnectionIsUnreadable(): void
    {
        // The stub's constructor never ran, so reading errno throws.
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willThrowException(new \RuntimeException('Connection closed'));
        $handler = new TestHandler();

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, null, new Logger('perf', [$handler]));

        $records = $handler->getRecords();
        self::assertCount(1, $records);
        self::assertArrayHasKey('connection_errno', $records[0]->context);
        self::assertNull($records[0]->context['connection_errno']);
    }

    public function testFailedFlushAfterResetLogsNullErrnoWithoutPhpWarning(): void
    {
        // reset() drops the connection mid-flush. Reading errno must not raise
        // a PHP warning, because at shutdown it would land in the error log.
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willReturnCallback(static function (): never {
            EventLogger::reset();
            throw new \RuntimeException('Connection dropped');
        });
        $handler = new TestHandler();
        /** @var list<string> $phpWarnings */
        $phpWarnings = [];

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        set_error_handler(static function (int $errno, string $errstr) use (&$phpWarnings): bool {
            $phpWarnings[] = $errstr;

            return true;
        });
        try {
            EventLogger::flush($repo, null, new Logger('perf', [$handler]));
        } finally {
            restore_error_handler();
        }

        self::assertSame([], $phpWarnings);
        $records = $handler->getRecords();
        self::assertCount(1, $records);
        self::assertArrayHasKey('connection_errno', $records[0]->context);
        self::assertNull($records[0]->context['connection_errno']);
    }

    public function testFailedFlushLogsNoBoundValues(): void
    {
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willThrowException(
            new \mysqli_sql_exception("Duplicate entry 'gm-name-marker' for key 'PRIMARY'", 1062)
        );
        $handler = new TestHandler();

        EventLogger::arm(
            PendingEventFactory::make('/ibl5/index.php?probe=uri-marker', 'gm-name-marker'),
            $this->fakeMysqli
        );
        EventLogger::flush($repo, null, new Logger('perf', [$handler]));

        $records = $handler->getRecords();
        self::assertCount(1, $records);
        self::assertSame("Duplicate entry '?'", $records[0]->context['exception'] ?? null);
        $context = json_encode($records[0]->context, JSON_THROW_ON_ERROR);
        self::assertStringNotContainsString('gm-name-marker', $context);
        self::assertStringNotContainsString('uri-marker', $context);
    }

    public function testFailedFlushKeepsMessageWithSingleApostrophe(): void
    {
        $message = "Commands out of sync; you can't run this command now";
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willThrowException(new \mysqli_sql_exception($message, 2014));
        $handler = new TestHandler();

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, null, new Logger('perf', [$handler]));

        $records = $handler->getRecords();
        self::assertCount(1, $records);
        self::assertSame($message, $records[0]->context['exception'] ?? null);
    }

    public function testThrowingFinishRequestIsSwallowedAndLogged(): void
    {
        $repo = $this->createMock(EventLogRepository::class);
        $repo->expects($this->never())->method('insert');

        $handler = new TestHandler();
        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, static function (): void {
            throw new \RuntimeException('finish failed');
        }, new Logger('perf', [$handler]));

        self::assertCount(1, $handler->getRecords());
    }

    public function testThrowingLoggerDoesNotEscapeFlush(): void
    {
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willThrowException(new \RuntimeException('boom'));
        $logger = self::createStub(\Psr\Log\LoggerInterface::class);
        $logger->method('warning')->willThrowException(new \RuntimeException('logger down'));

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, null, $logger);  // must not throw

        $repo2 = $this->createMock(EventLogRepository::class);
        $repo2->expects($this->never())->method('insert');
        EventLogger::flush($repo2);
    }

    public function testSuccessfulFlushLogsNothing(): void
    {
        $repo = self::createStub(EventLogRepository::class);
        $repo->method('insert')->willReturn(1);
        $handler = new TestHandler();

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, null, new Logger('perf', [$handler]));

        self::assertSame([], $handler->getRecords());
    }

    public function testFlushWithoutArmDoesNotCallFinishRequest(): void
    {
        $finished = false;
        EventLogger::flush(null, static function () use (&$finished): void {
            $finished = true;
        });

        self::assertFalse($finished);
    }

    public function testSecondFlushDoesNotCallFinishRequestAgain(): void
    {
        $count = 0;
        $finish = static function () use (&$count): void {
            $count++;
        };
        $repo = self::createStub(EventLogRepository::class);

        EventLogger::arm(PendingEventFactory::make(), $this->fakeMysqli);
        EventLogger::flush($repo, $finish);
        EventLogger::flush($repo, $finish);

        self::assertSame(1, $count);
    }

    /** @return array<string, array{int|bool, int|null}> */
    public static function normalizeStatusProvider(): array
    {
        return [
            '200 passes through'    => [200, 200],
            '100 inclusive low'     => [100, 100],
            '599 inclusive high'    => [599, 599],
            '99 below range → null' => [99, null],
            '600 above range → null'=> [600, null],
            '0 → null'              => [0, null],
            '-1 → null'             => [-1, null],
            'false (CLI) → null'    => [false, null],
        ];
    }

    #[DataProvider('normalizeStatusProvider')]
    public function testNormalizeStatusBoundaries(int|bool $input, ?int $expected): void
    {
        self::assertSame($expected, EventLogger::normalizeStatus($input));
    }
}
