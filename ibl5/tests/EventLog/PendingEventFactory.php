<?php

declare(strict_types=1);

namespace Tests\EventLog;

use EventLog\PendingEvent;

/** Test helper: a PendingEvent with sensible defaults. */
final class PendingEventFactory
{
    public static function make(
        string $requestUri = '/ibl5/index.php',
        ?string $username = null,
        int $requestTime = 1_700_000_000
    ): PendingEvent {
        return new PendingEvent(
            $requestUri,
            null,
            'GET',
            $username,
            null,
            null,
            null,
            null,
            null,
            $requestTime
        );
    }
}
