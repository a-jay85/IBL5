<?php

declare(strict_types=1);

namespace Tests\LastSimRecap;

use LastSimRecap\RecapPlayerName;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

final class RecapPlayerNameTest extends TestCase
{
    #[DataProvider('wholeSurnameProvider')]
    public function testShortenKeepsWholeSurname(string $full, string $expected): void
    {
        self::assertSame($expected, RecapPlayerName::shorten($full));
    }

    /** @return array<string, array{string, string}> */
    public static function wholeSurnameProvider(): array
    {
        return [
            'jr' => ['Kevin Porter Jr', 'K. Porter Jr'],
            'jr with period' => ['Larry Nance Jr.', 'L. Nance Jr.'],
            'sr' => ['Ronald Harper Sr', 'R. Harper Sr'],
            'second' => ['Rickey Green II', 'R. Green II'],
            'first' => ['Robert Woodard I', 'R. Woodard I'],
            'van' => ['Nick Van Exel', 'N. Van Exel'],
            'del' => ['Vinny Del Negro', 'V. Del Negro'],
            'lowercase de' => ['Nando de Colo', 'N. de Colo'],
            'san' => ['Juan Antonio San Epifanio', 'J. San Epifanio'],
            'two particles and suffix' => ['Jan van der Berg Jr', 'J. van der Berg Jr'],
        ];
    }

    #[DataProvider('playerTagProvider')]
    public function testShortenDropsTrailingPlayerTag(string $full, string $expected): void
    {
        self::assertSame($expected, RecapPlayerName::shorten($full));
    }

    /** @return array<string, array{string, string}> */
    public static function playerTagProvider(): array
    {
        return [
            'two words' => ['Dell Curry (I)', 'D. Curry'],
            'initials' => ['T.R. Dunn (I)', 'T. Dunn'],
            'one word' => ['Nene (I)', 'Nene'],
        ];
    }

    #[DataProvider('nearMissProvider')]
    public function testShortenLeavesNearMissesAlone(string $full, string $expected): void
    {
        self::assertSame($expected, RecapPlayerName::shorten($full));
    }

    /** @return array<string, array{string, string}> */
    public static function nearMissProvider(): array
    {
        return [
            'first name like a suffix' => ['Jrue Holiday', 'J. Holiday'],
            'first name Junior' => ['Junior Bridgeman', 'J. Bridgeman'],
            'surname starting with Iv' => ['Victor Ivey', 'V. Ivey'],
            'middle name like a suffix' => ['Joe Jrue Holiday', 'J. Holiday'],
            'middle name Junior' => ['Victor Junior Bridgeman', 'V. Bridgeman'],
            'word that starts like a particle' => ['Nick Vanden Berg', 'N. Berg'],
            'suffix as only surname' => ['Kevin Jr', 'K. Jr'],
            'particle as first name' => ['Van Exel', 'V. Exel'],
            'tag only' => ['(I)', '(I)'],
            'nickname' => ['Hot Rod Williams', 'H. Williams'],
            'empty' => ['', ''],
            'extra spaces' => ['  Bob   Cousy ', 'B. Cousy'],
            'accented initial' => ['álex Smith', 'Á. Smith'],
        ];
    }

    #[DataProvider('labelProvider')]
    public function testLabelDropsOnlyTheInitial(string $short, string $expected): void
    {
        self::assertSame($expected, RecapPlayerName::label($short));
    }

    /** @return array<string, array{string, string}> */
    public static function labelProvider(): array
    {
        return [
            'suffix' => ['K. Porter Jr', 'Porter Jr'],
            'particle' => ['N. Van Exel', 'Van Exel'],
            'two words' => ['D. Garland', 'Garland'],
            'one word' => ['Nene', 'Nene'],
            'empty' => ['', ''],
        ];
    }
}
