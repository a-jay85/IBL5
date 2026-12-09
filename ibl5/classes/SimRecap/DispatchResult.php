<?php

declare(strict_types=1);

namespace SimRecap;

/**
 * Outcome of GitHubDispatchClient::dispatch(): whether GitHub accepted the request,
 * and the Actions run id when workflow_dispatch reported one.
 */
final class DispatchResult
{
    private function __construct(
        public readonly bool $ok,
        public readonly ?int $runId,
    ) {
    }

    /** GitHub accepted the request and reported the run it created. */
    public static function withRun(int $runId): self
    {
        return new self(true, $runId);
    }

    /** GitHub accepted the request but gave no run id. */
    public static function dispatched(): self
    {
        return new self(true, null);
    }

    /** No dispatch call succeeded. */
    public static function failed(): self
    {
        return new self(false, null);
    }
}
