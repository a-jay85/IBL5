<?php

declare(strict_types=1);

namespace Tests\Auth;

use Auth\SubmittedPassword;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * SubmittedPasswordTest - the single submitted-password transform shared by
 * login, registration and reset on the YourAccount module.
 */
class SubmittedPasswordTest extends TestCase
{
    /**
     * Expected hex values come from the pre-change login path (stripslashes), measured
     * by running the legacy code on each typed value.
     *
     * @return array<string, array{string, string}>
     */
    public static function legacyCorpusProvider(): array
    {
        return [
            'plain' => ['plainPass1', '706c61696e5061737331'],
            'empty' => ['', '-'],
            'one-backslash' => ['abc\def123', '616263646566313233'],
            'escaped-backslash' => ['abc\\\\def123', '6162635c646566313233'],
            'trailing-backslash' => ['trail123\\', '747261696c313233'],
            'multi-backslash' => ['a\b\c\d', '61626364'],
            'escaped-quote' => ['it\\\'s12345', '697427733132333435'],
            'backslash-zero' => ['abc\0def123', '61626300646566313233'],
            'near-miss-escaped-zero' => ['abc\\\\0def123', '6162635c30646566313233'],
        ];
    }

    #[DataProvider('legacyCorpusProvider')]
    public function testNormalizeMatchesLegacyStripslashesCorpus(string $typed, string $expectedHex): void
    {
        $expected = $expectedHex === '-' ? '' : $expectedHex;

        self::assertSame($expected, bin2hex(SubmittedPassword::normalize($typed)));
    }

    public function testContainsNulDetectsOnlyARealNulByte(): void
    {
        self::assertTrue(SubmittedPassword::containsNul("abc\0def"));
        self::assertFalse(SubmittedPassword::containsNul('abc\0def'));
        self::assertFalse(SubmittedPassword::containsNul('abc\def'));
        self::assertFalse(SubmittedPassword::containsNul(''));
    }

    public function testIsStateFreeStaticHelper(): void
    {
        $reflection = new \ReflectionClass(SubmittedPassword::class);

        self::assertTrue($reflection->isFinal());
        self::assertSame([], $reflection->getProperties());
        self::assertNull($reflection->getConstructor());
        foreach ($reflection->getMethods() as $method) {
            self::assertTrue($method->isStatic(), $method->getName() . ' must be static');
        }
    }

    public function testYourAccountModuleRoutesEveryPasswordSiteThroughNormalize(): void
    {
        // phpunit-hygiene-allow: module entry point exits at top level, so the call count is the file's shape
        $src = file_get_contents(dirname(__DIR__, 2) . '/modules/YourAccount/index.php');
        self::assertIsString($src);

        // login 1, registration 2, reset 2
        self::assertSame(5, substr_count($src, 'SubmittedPassword::normalize('));
        self::assertSame(0, substr_count($src, 'stripslashes('));
    }
}
