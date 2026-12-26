<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Trading\TradeItemType;

class TradeItemTypeTest extends TestCase
{
    #[DataProvider('backedValueProvider')]
    public function testBackedValue(string $expected, TradeItemType $type): void
    {
        $this->assertSame($expected, $type->value);
    }

    /**
     * @return array<string, array{string, TradeItemType}>
     */
    public static function backedValueProvider(): array
    {
        return [
            'draft pick' => ['0', TradeItemType::DraftPick],
            'player' => ['1', TradeItemType::Player],
            'cash' => ['cash', TradeItemType::Cash],
        ];
    }

    public function testFromFormIntPick(): void
    {
        $this->assertSame(TradeItemType::DraftPick, TradeItemType::fromFormInt(0));
    }

    public function testFromFormIntPlayer(): void
    {
        $this->assertSame(TradeItemType::Player, TradeItemType::fromFormInt(1));
    }

    public function testFromFormIntInvalidThrows(): void
    {
        $this->expectException(\ValueError::class);
        TradeItemType::fromFormInt(99);
    }

    public function testFromDatabaseString(): void
    {
        $this->assertSame(TradeItemType::Cash, TradeItemType::from('cash'));
        $this->assertSame(TradeItemType::Player, TradeItemType::from('1'));
        $this->assertSame(TradeItemType::DraftPick, TradeItemType::from('0'));
    }
}
