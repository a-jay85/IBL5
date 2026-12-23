<?php

declare(strict_types=1);

namespace Tests\Draft;

use Draft\ProspectName;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

class ProspectNameTest extends TestCase
{
    /**
     * @return array<string, array{string, string}>
     */
    public static function names(): array
    {
        return [
            'shorter' => ['Short Name', 'Short Name'],
            'exact' => [str_repeat('a', 32), str_repeat('a', 32)],
            'longer' => [str_repeat('a', 32) . 'b', str_repeat('a', 32)],
            'multibyte last letter' => [str_repeat('a', 31) . 'é', str_repeat('a', 31) . 'é'],
            'multibyte cut' => [str_repeat('é', 33), str_repeat('é', 32)],
        ];
    }

    #[DataProvider('names')]
    public function testCutKeepsThirtyTwoCharacters(string $name, string $expected): void
    {
        self::assertSame($expected, ProspectName::cut($name));
    }
}
