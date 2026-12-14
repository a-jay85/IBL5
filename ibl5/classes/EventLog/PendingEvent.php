<?php

declare(strict_types=1);

namespace EventLog;

/**
 * One request's analytics row, captured at bootstrap and written at shutdown.
 *
 * String fields are pre-truncated by the caller to the ibl_events column
 * widths. $requestTime is the request start in unix seconds; it becomes
 * created_at so a deferred write still carries the time the visitor asked.
 */
final readonly class PendingEvent
{
    public function __construct(
        public string $requestUri,
        public ?string $routeName,
        public string $httpMethod,
        public ?string $username,
        public ?int $teamId,
        public ?string $referer,
        public ?string $userAgent,
        public ?string $sessionId,
        public ?string $trafficClass,
        public int $requestTime,
    ) {
    }
}
