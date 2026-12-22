<?php

declare(strict_types=1);

namespace Trading;

/**
 * Decides whether a stored approval='test' trade offer skips the GM check.
 *
 * Only the server environment turns this on (E2E_TESTING=1, set by
 * docker-compose.ci.yml and the CI E2E jobs). Unset, empty, or any other
 * value means production: a 'test' row is treated like any other team name.
 * Never read SERVER_NAME or the Host header here (backlog#2547).
 */
final class TestApproval
{
    public const VALUE = 'test';
    public const ENV_VAR = 'E2E_TESTING';

    public static function isHonored(string $approval): bool
    {
        if ($approval !== self::VALUE) {
            return false;
        }

        return getenv(self::ENV_VAR) === '1';
    }
}
