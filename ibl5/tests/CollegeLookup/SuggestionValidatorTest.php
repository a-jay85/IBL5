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
}
