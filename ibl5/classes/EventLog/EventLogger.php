<?php

declare(strict_types=1);

namespace EventLog;

/**
 * Static holder for the pending analytics event and domain-event action.
 *
 * Lifecycle per request:
 *   1. RequestEventLoggingBootstrap::boot() builds a PendingEvent and calls
 *      arm($event, $db). Nothing touches the database yet.
 *   2. POST handlers call setAction('trade_submitted') on success paths.
 *   3. At shutdown, PHP invokes flush(), which captures the response status,
 *      finishes the response (litespeed_finish_request() when the SAPI has
 *      it), then runs ONE capped INSERT and resets.
 *
 * Finishing the response inside flush() is safe because
 * ErrorHandlerRegistrar registers its shutdown handler in an earlier
 * bootstrap step. It runs before flush(), so its output still reaches the
 * client. Shutdown functions run in registration order.
 *
 * A failed write logs exactly one perf-channel warning and never throws. The
 * warning carries the exception class, its code and the connection errno, and
 * masks quoted text in the message. The repository's own logger is muted so a
 * timeout does not also post a db-channel ERROR to Discord. If the PHP process is hard-killed before shutdown, no row
 * is written.
 *
 * Home page flushes sometimes fail with 'Commands out of sync' (2014). The
 * cause was not reproduced locally. The class, code and errno in the warning
 * are there to name it.
 *
 * flush() is public so it can be driven in unit tests without a real HTTP
 * response.
 */
final class EventLogger
{
    private static ?PendingEvent $pendingEvent = null;
    private static ?string $pendingAction = null;
    private static ?\mysqli $pendingDb = null;
    private static bool $registered = false;

    /**
     * Arm the shutdown flush for this request's event.
     * The $db is stored so flush() can build a repository without accessing $GLOBALS.
     * Registers the shutdown function only on the first call.
     */
    public static function arm(PendingEvent $event, \mysqli $db): void
    {
        self::$pendingEvent = $event;
        self::$pendingDb = $db;
        if (!self::$registered) {
            register_shutdown_function([self::class, 'flush']);
            self::$registered = true;
        }
    }

    /**
     * Record the domain event for the current request.
     * Last write wins (D11). Truncated to 64 chars (column width).
     */
    public static function setAction(string $action): void
    {
        self::$pendingAction = mb_strcut($action, 0, 64, 'UTF-8');
    }

    /**
     * Validate and clamp an http_response_code() return value.
     * Returns null for false (CLI/no response), 0, out-of-range, or non-int.
     */
    public static function normalizeStatus(int|bool $code): ?int
    {
        return is_int($code) && $code >= 100 && $code <= 599 ? $code : null;
    }

    /**
     * Send the response, then write the event row. Called by the shutdown
     * handler; the parameters let tests inject a repository, a response
     * finisher, and a logger.
     *
     * Silent: any error is swallowed after one perf warning. State is reset in
     * finally so a second invocation is always a no-op.
     *
     * @param callable|null $finishRequest Defaults to litespeed_finish_request() when it exists.
     * @param (callable(): (int|bool))|null $readStatus Defaults to http_response_code().
     */
    public static function flush(
        ?EventLogRepository $repo = null,
        ?callable $finishRequest = null,
        ?\Psr\Log\LoggerInterface $logger = null,
        ?callable $readStatus = null
    ): void {
        $event = self::$pendingEvent;
        if ($event === null) {
            return;
        }

        try {
            // Read the status before finishing the response.
            $status = self::normalizeStatus(
                $readStatus !== null ? $readStatus() : http_response_code()
            );

            $finish = $finishRequest
                ?? (function_exists('litespeed_finish_request') ? 'litespeed_finish_request' : null);
            if ($finish !== null) {
                $finish();
            }

            if ($repo === null) {
                if (self::$pendingDb === null) {
                    return;
                }
                $repo = new EventLogRepository(self::$pendingDb);
            }

            // The repository logs a failed query at error level before it
            // throws, and error level posts to Discord. Mute it; the catch
            // below logs one perf warning instead.
            $repo->setLogger(new \Psr\Log\NullLogger());

            $repo->insert($event, $status, self::$pendingAction);
        } catch (\Throwable $e) {
            try {
                ($logger ?? \Logging\LoggerFactory::getChannel('perf'))->warning(
                    'Request event logging failed',
                    [
                        'exception' => self::withoutQuotedValues($e->getMessage()),
                        'exception_class' => $e::class,
                        'exception_code' => $e->getCode(),
                        'connection_errno' => self::connectionErrno(self::$pendingDb),
                    ]
                );
            } catch (\Throwable) {
                // Nothing may escape at shutdown.
            }
        } finally {
            self::reset();
        }
    }

    /**
     * Read the connection's last error number. An uninitialised or closed
     * mysqli throws on property access, and that must not cost us the warning.
     */
    private static function connectionErrno(?\mysqli $db): ?int
    {
        try {
            return $db?->errno;
        } catch (\Throwable) {
            return null;
        }
    }

    /**
     * MariaDB quotes row data in some errors ("Duplicate entry 'x' for key 'y'").
     * Mask from the first quote to the last, so a value holding a quote is
     * masked whole. A single apostrophe ("you can't run") has no pair and stays.
     */
    private static function withoutQuotedValues(string $message): string
    {
        return preg_replace("/'.*'/s", "'?'", $message) ?? 'message withheld';
    }

    /**
     * Reset state. Call in test setUp()/tearDown() for isolation.
     * Does NOT clear $registered (shutdown functions cannot be unregistered).
     */
    public static function reset(): void
    {
        self::$pendingEvent = null;
        self::$pendingAction = null;
        self::$pendingDb = null;
    }
}
