<?php

declare(strict_types=1);

namespace Tests\CollegeLookup;

use CollegeLookup\SuggestionValidator;
use PHPUnit\Framework\TestCase;

/**
 * @covers \CollegeLookup\SuggestionValidator
 */
final class SuggestionValidatorTest extends TestCase
{
    public function testAcceptsRealCollegeNames(): void
    {
        foreach (['Texas A&M', "St. John's", 'Serbia', 'Université Laval'] as $name) {
            self::assertTrue(SuggestionValidator::isValidCollege($name), $name);
        }
    }

    public function testRejectsMarkupAndControlChars(): void
    {
        self::assertFalse(SuggestionValidator::isValidCollege('Duke<script>'));
        self::assertFalse(SuggestionValidator::isValidCollege("Duke\nState"));
        self::assertFalse(SuggestionValidator::isValidCollege('Duke; --'));

        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => 'Duke<script>', 'confidence' => 'high', 'source_url' => null]);
    }

    public function testDropsNonHttpSourceUrl(): void
    {
        self::assertSame('https://example.com/x', self::sourceUrlOf('https://example.com/x'));
        self::assertNull(self::sourceUrlOf('javascript:alert(1)'));
    }

    public function testRejectsUppercaseConfidence(): void
    {
        $ok = SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => null]);
        self::assertSame('high', $ok['confidence']);

        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'High', 'source_url' => null]);
    }

    public function testRejectsEmptyCollegeWithHighConfidence(): void
    {
        $ok = SuggestionValidator::validate(['college' => '', 'confidence' => 'low', 'source_url' => null]);
        self::assertSame('', $ok['college']);
        self::assertSame('low', $ok['confidence']);

        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => '', 'confidence' => 'high', 'source_url' => null]);
    }


    public function testIsValidCollegeTrimsBeforeMeasuring(): void
    {
        self::assertFalse(SuggestionValidator::isValidCollege('   '));
        self::assertTrue(SuggestionValidator::isValidCollege('  ' . str_repeat('a', 40) . '  '));
    }

    public function testIsValidCollegeCountsCharactersNotBytes(): void
    {
        self::assertTrue(SuggestionValidator::isValidCollege(str_repeat('é', 40)));
        self::assertFalse(SuggestionValidator::isValidCollege(str_repeat('é', 41)));
    }

    public function testIsValidCollegeAcceptsOneCharacter(): void
    {
        self::assertTrue(SuggestionValidator::isValidCollege('A'));
    }

    public function testRejectsUnknownKey(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => null, 'extra' => 1]);
    }

    public function testRejectsNonStringCollegeWithAStringConfidence(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => 5, 'confidence' => 'high', 'source_url' => null]);
    }

    public function testDropsNonStringSourceUrl(): void
    {
        self::assertNull(self::sourceUrlOf(5));
        self::assertNull(self::sourceUrlOf(['https://example.com']));
    }

    public function testAcceptsMediumConfidence(): void
    {
        $ok = SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'medium', 'source_url' => null]);
        self::assertSame('medium', $ok['confidence']);
    }

    public function testValidateReturnsTrimmedCollege(): void
    {
        $ok = SuggestionValidator::validate(['college' => '  Duke  ', 'confidence' => 'high', 'source_url' => null]);
        self::assertSame('Duke', $ok['college']);
    }

    public function testSourceUrlLengthLimitIsInclusive(): void
    {
        $prefix = 'https://example.com/';
        $atLimit = $prefix . str_repeat('a', SuggestionValidator::MAX_SOURCE_URL_LENGTH - strlen($prefix));
        $ok = SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => $atLimit]);
        self::assertSame($atLimit, $ok['source_url']);

        self::assertNull(self::sourceUrlOf($atLimit . 'a'));
    }

    public function testNonAsciiSourceUrlKeepsTheCollege(): void
    {
        $ok = SuggestionValidator::validate([
            'college' => 'Croatia',
            'confidence' => 'high',
            'source_url' => 'https://en.wikipedia.org/wiki/Žan_Tabak',
        ]);
        self::assertSame(['college' => 'Croatia', 'confidence' => 'high', 'source_url' => null], $ok);
    }

    public function testDropsHttpUrlThatFailsUrlValidation(): void
    {
        self::assertNull(self::sourceUrlOf('http://exa mple.com/'));
        self::assertNull(self::sourceUrlOf(''));
    }

    public function testAcceptsUppercaseScheme(): void
    {
        $ok = SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => 'HTTPS://example.com/x']);
        self::assertSame('HTTPS://example.com/x', $ok['source_url']);
    }

    public function testDropsFtpUrl(): void
    {
        self::assertNull(self::sourceUrlOf('ftp://example.com/x'));
    }

    public function testRejectsNonHttpSourceUrl(): void
    {
        // These are well-formed URLs, so only the scheme check can refuse them.
        // The validator drops the link and keeps the college.
        self::assertNull(self::sourceUrlOf('javascript://example.com/%0Aalert(1)'));
        self::assertNull(self::sourceUrlOf('file:///etc/passwd'));
        self::assertNull(self::sourceUrlOf('ftp://example.com/roster'));
        self::assertSame('http://example.com/roster', self::sourceUrlOf('http://example.com/roster'));
    }

    private static function sourceUrlOf(mixed $url): ?string
    {
        $ok = SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => $url]);
        self::assertSame('Duke', $ok['college']);

        return $ok['source_url'];
    }
}
