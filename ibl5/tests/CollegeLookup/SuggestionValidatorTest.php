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

    public function testRejectsNonHttpSourceUrl(): void
    {
        $ok = SuggestionValidator::validate([
            'college' => 'Duke',
            'confidence' => 'high',
            'source_url' => 'https://example.com/x',
        ]);
        self::assertSame('https://example.com/x', $ok['source_url']);

        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => 'javascript:alert(1)']);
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

    public function testRejectsNonStringSourceUrl(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => 5]);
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

        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => $atLimit . 'a']);
    }

    public function testRejectsHttpUrlThatFailsUrlValidation(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => 'http://exa mple.com/']);
    }

    public function testAcceptsUppercaseScheme(): void
    {
        $ok = SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => 'HTTPS://example.com/x']);
        self::assertSame('HTTPS://example.com/x', $ok['source_url']);
    }

    public function testRejectsFtpUrl(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        SuggestionValidator::validate(['college' => 'Duke', 'confidence' => 'high', 'source_url' => 'ftp://example.com/x']);
    }
}
