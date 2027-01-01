<?php

declare(strict_types=1);

namespace Bootstrap;

use Bootstrap\Contracts\BootstrapStepInterface;
use Bootstrap\Contracts\ContainerInterface;
use Utilities\ServerEnvironment;

/**
 * HTTP security headers: CSP, HSTS, X-Frame-Options, X-Content-Type-Options.
 *
 * Extracted from mainfile.php lines 128-148.
 */
class HeadersBootstrap implements BootstrapStepInterface
{
    /**
     * Content-Security-Policy value that boot() sends. Public so tests can pin it,
     * because header() output is not observable under the PHPUnit CLI.
     */
    public const CONTENT_SECURITY_POLICY = "default-src 'self'; "
        . "script-src 'self' 'unsafe-inline' https://www.google.com https://www.gstatic.com; "
        . "style-src 'self' 'unsafe-inline'; "
        . "font-src 'self'; "
        . "img-src 'self' data: https:; "
        . "frame-src https://www.google.com; "
        . "connect-src 'self'";

    public static function contentSecurityPolicy(): string
    {
        return self::CONTENT_SECURITY_POLICY;
    }

    /**
     * Whether boot() sends HSTS. Public for the same reason as contentSecurityPolicy().
     */
    public static function shouldSendHsts(ServerEnvironment $environment, ?string $https): bool
    {
        return !$environment->isDevelopment() && $https !== null && $https !== 'off';
    }

    /**
     * @see BootstrapStepInterface::boot()
     */
    public function boot(ContainerInterface $container): void
    {
        if (headers_sent()) {
            return;
        }

        header('X-Content-Type-Options: nosniff');
        header('X-Frame-Options: SAMEORIGIN');
        header('Referrer-Policy: strict-origin-when-cross-origin');

        header('Content-Security-Policy: ' . self::contentSecurityPolicy());

        $https = $_SERVER['HTTPS'] ?? null;
        if (self::shouldSendHsts(ServerEnvironment::detect(), is_string($https) ? $https : null)) {
            header('Strict-Transport-Security: max-age=31536000; includeSubDomains');
        }
    }
}
