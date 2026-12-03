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
                'style-src' => ["'self'", "'unsafe-inline'"],
                'font-src' => ["'self'"],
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

    public function testContentSecurityPolicyOmitsUnsafeEval(): void
    {
        self::assertStringNotContainsString("'unsafe-eval'", HeadersBootstrap::CONTENT_SECURITY_POLICY);
        self::assertNotContains("'unsafe-eval'", self::directives()['script-src']);
    }

    public function testScriptSrcSourcesAreAllowListed(): void
    {
        $allowed = ["'self'", "'unsafe-inline'", 'https://www.google.com', 'https://www.gstatic.com'];

        $sources = self::directives()['script-src'];

        self::assertNotContains("'wasm-unsafe-eval'", $sources);
        foreach ($sources as $token) {
            self::assertContains($token, $allowed);
        }
    }

    public function testScriptSrcAllowsSelfInlineAndGoogleHosts(): void
    {
        $sources = array_values(array_diff(self::directives()['script-src'], ["'unsafe-eval'"]));

        self::assertSame(
            ["'self'", "'unsafe-inline'", 'https://www.google.com', 'https://www.gstatic.com'],
            $sources,
        );
    }

    public function testPolicyAllowsNoGoogleFontHosts(): void
    {
        self::assertStringNotContainsString('fonts.googleapis.com', HeadersBootstrap::CONTENT_SECURITY_POLICY);
        self::assertStringNotContainsString('fonts.gstatic.com', HeadersBootstrap::CONTENT_SECURITY_POLICY);
    }

    public function testPolicyDeclaresNoScriptSrcAttrOrElemDirective(): void
    {
        $directives = self::directives();

        self::assertArrayNotHasKey('script-src-attr', $directives);
        self::assertArrayNotHasKey('script-src-elem', $directives);
    }

    /**
     * Parses the policy into directive name => source list.
     *
     * @return array<string, list<string>>
     */
    private static function directives(): array
    {
        $directives = [];
        foreach (explode(';', HeadersBootstrap::contentSecurityPolicy()) as $part) {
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
