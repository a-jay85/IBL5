<?php

declare(strict_types=1);

namespace Tests\Bootstrap;

use Bootstrap\HeadersBootstrap;
use PHPUnit\Framework\TestCase;

final class HeadersBootstrapTest extends TestCase
{
    public function testNonScriptDirectivesArePinned(): void
    {
        $actual = self::directives();
        unset($actual['script-src']);

        self::assertSame(
            [
                'default-src' => ["'self'"],
                'style-src' => ["'self'", "'unsafe-inline'", 'https://fonts.googleapis.com'],
                'font-src' => ["'self'", 'https://fonts.gstatic.com'],
                'img-src' => ["'self'", 'data:', 'https:'],
                'frame-src' => ['https://www.google.com'],
                'connect-src' => ["'self'"],
            ],
            $actual,
        );
    }

    public function testScriptSrcAllowsSelf(): void
    {
        $directives = self::directives();

        self::assertArrayHasKey('script-src', $directives);
        self::assertContains("'self'", $directives['script-src']);
    }

    /**
     * Parses the policy into directive name => source list.
     *
     * @return array<string, list<string>>
     */
    private static function directives(): array
    {
        $directives = [];
        foreach (explode(';', HeadersBootstrap::CONTENT_SECURITY_POLICY) as $part) {
            $part = trim($part);
            if ($part === '') {
                continue;
            }
            $tokens = preg_split('/\s+/', $part);
            self::assertNotFalse($tokens);
            $name = array_shift($tokens);
            self::assertNotNull($name);
            $directives[$name] = $tokens;
        }

        return $directives;
    }
}
