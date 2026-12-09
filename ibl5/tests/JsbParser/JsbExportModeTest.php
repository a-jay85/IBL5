<?php

declare(strict_types=1);

namespace Tests\JsbParser;

use JsbParser\JsbExportMode;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * @covers \JsbParser\JsbExportMode
 */
final class JsbExportModeTest extends TestCase
{
    public function testMissingModeIsStandard(): void
    {
        self::assertSame(JsbExportMode::Standard, JsbExportMode::fromPost(null));
    }

    public function testStandardModeParsed(): void
    {
        self::assertSame(JsbExportMode::Standard, JsbExportMode::fromPost('standard'));
    }

    public function testOffseasonModeParsed(): void
    {
        self::assertSame(JsbExportMode::Offseason, JsbExportMode::fromPost('offseason'));
    }

    #[DataProvider('nearMissProvider')]
    public function testNearMissModeRejected(mixed $raw): void
    {
        $this->expectException(\InvalidArgumentException::class);
        JsbExportMode::fromPost($raw);
    }

    /**
     * @return array<string, array{mixed}>
     */
    public static function nearMissProvider(): array
    {
        return [
            'capitalised' => ['Offseason'],
            'trailing space' => ['offseason '],
            'number string' => ['1'],
            'empty string' => [''],
            'array' => [['offseason']],
            'int' => [1],
        ];
    }
}
