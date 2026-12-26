<?php

declare(strict_types=1);

namespace Utilities;

use Trading\TestApproval;

/**
 * Says where this code runs, from server-side facts only.
 *
 * Never read SERVER_NAME or the Host header here: a client picks both
 * (backlog#2603, backlog#2608). An unrecognised web server counts as live, so
 * production needs no setting. The staging install is recognised by its
 * directory name, so renaming that directory means editing STAGING_DIRECTORY.
 */
final class ServerEnvironment
{
    public const CONTAINER_MARKER = '/.dockerenv';
    public const STAGING_DIRECTORY = 'www-pre';

    public function __construct(
        private readonly bool $inContainer,
        private readonly bool $e2eTesting,
        private readonly string $sapi,
        private readonly string $installPath,
    ) {
    }

    public static function detect(string $containerMarker = self::CONTAINER_MARKER): self
    {
        return new self(
            // is_file() warns on a path outside open_basedir, so skip it there.
            ini_get('open_basedir') === '' && is_file($containerMarker),
            getenv(TestApproval::ENV_VAR) === '1',
            PHP_SAPI,
            __DIR__,
        );
    }

    /** Docker stack, CI E2E run, or PHP's built-in web server. */
    public function isDevelopment(): bool
    {
        return $this->inContainer || $this->e2eTesting || $this->sapi === 'cli-server';
    }

    /**
     * The live web site. CLI is never live by default, because scripts that
     * load mainfile.php have always run as non-production.
     */
    public function isLiveSite(): bool
    {
        return !$this->isDevelopment()
            && $this->sapi !== 'cli'
            && !in_array(self::STAGING_DIRECTORY, explode('/', $this->installPath), true);
    }
}
