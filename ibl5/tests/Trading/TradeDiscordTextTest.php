<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Trading\TradeDiscordText;

class TradeDiscordTextTest extends TestCase
{
    private static function units(string $text): int
    {
        return intdiv(strlen((string) mb_convert_encoding($text, 'UTF-16LE', 'UTF-8')), 2);
    }

    public function testCalledOffWithNoReasonsIsOneSentence(): void
    {
        self::assertSame('This trade is no longer valid.', TradeDiscordText::calledOff([]));
    }

    public function testCalledOffListsOneReasonPerLine(): void
    {
        self::assertSame(
            "This trade is no longer valid:\nFirst.\nSecond.",
            TradeDiscordText::calledOff(['First.', 'Second.'])
        );
    }

    public function testCalledOffOverTheLimitKeepsTheFirstLineAndCountsTheRest(): void
    {
        $text = TradeDiscordText::calledOff(array_fill(0, 100, str_repeat('a', 50)));

        self::assertStringStartsWith("This trade is no longer valid:\n", $text);
        self::assertMatchesRegularExpression('/\nand \d+ more$/', $text);
        self::assertLessThanOrEqual(TradeDiscordText::LIMIT, self::units($text));
    }

    /** @return array<string, array{int}> */
    public static function withinLimitProvider(): array
    {
        return [
            'just under' => [TradeDiscordText::LIMIT - 1],
            'exactly at' => [TradeDiscordText::LIMIT],
        ];
    }

    #[DataProvider('withinLimitProvider')]
    public function testTextWithinTheLimitIsUnchanged(int $length): void
    {
        $parts = ['head', str_repeat('a', $length - 5)];

        self::assertSame(implode("\n", $parts), TradeDiscordText::fit($parts, "\n"));
    }

    public function testOneOverTheLimitDropsWholePartsAndCountsThem(): void
    {
        $parts = ['head', str_repeat('a', TradeDiscordText::LIMIT - 4)];
        self::assertSame(TradeDiscordText::LIMIT + 1, self::units(implode("\n", $parts)));

        self::assertSame("head\nand 1 more", TradeDiscordText::fit($parts, "\n"));
    }

    public function testShortenedTextExactlyAtTheLimitKeepsThePart(): void
    {
        $first = str_repeat('a', TradeDiscordText::LIMIT - strlen("\nand 1 more"));

        $text = TradeDiscordText::fit([$first, str_repeat('b', 100)], "\n");

        self::assertSame($first . "\nand 1 more", $text);
        self::assertSame(TradeDiscordText::LIMIT, self::units($text));
    }

    /** @return array<string, array{string}> */
    public static function multibyteProvider(): array
    {
        return [
            'accent' => ['é'],
            'Japanese' => ['日本'],
            'emoji' => ['🏀'],
        ];
    }

    #[DataProvider('multibyteProvider')]
    public function testMultibyteNamesKeepWholePartsUpToTheLimit(string $name): void
    {
        $part = str_repeat($name, 100);
        $parts = array_fill(0, 30, $part);

        $text = TradeDiscordText::fit($parts, ' ');

        $kept = substr_count($text, $part);
        self::assertSame(str_repeat($part . ' ', $kept) . 'and ' . (30 - $kept) . ' more', $text);
        self::assertTrue(mb_check_encoding($text, 'UTF-8'));
        self::assertLessThanOrEqual(TradeDiscordText::LIMIT, self::units($text));
        self::assertGreaterThan(TradeDiscordText::LIMIT, self::units($text) + self::units($part . ' '));
    }

    public function testOverlongOnlyPartIsCutOnACharacterBoundary(): void
    {
        // An odd number of units is left for the emoji, so the last unit stays unused.
        $text = TradeDiscordText::fit(['ab' . str_repeat('🏀', 1000)], "\n");

        self::assertSame('ab' . str_repeat('🏀', 948) . '…', $text);
        self::assertSame(TradeDiscordText::LIMIT - 1, self::units($text));
    }

    public function testCutStopsAtTheFirstCharacterThatDoesNotFit(): void
    {
        // 1,895 units are left for emoji: 947 fit, and the spare unit must not go to the "z".
        $text = TradeDiscordText::fit(['abcd' . str_repeat('🏀', 1000) . 'z'], "\n");

        self::assertSame('abcd' . str_repeat('🏀', 947) . '…', $text);
    }

    public function testOverlongFirstPartIsCutAndTheRestAreCounted(): void
    {
        $text = TradeDiscordText::fit([str_repeat('é', 3000), 'second', 'third'], "\n");

        self::assertStringEndsWith("é…\nand 2 more", $text);
        self::assertTrue(mb_check_encoding($text, 'UTF-8'));
        self::assertSame(TradeDiscordText::LIMIT, self::units($text));
    }
}
