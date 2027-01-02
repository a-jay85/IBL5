<?php

declare(strict_types=1);

namespace Tests\Trading;

use Tests\WideUnit\WideUnitTestCase;
use Trading\TradeNoteRepository;

/**
 * @covers \Trading\TradeNoteRepository
 */
class TradeNoteRepositoryTest extends WideUnitTestCase
{
    public function testNotesAreKeyedByOfferInQueryOrder(): void
    {
        $this->mockDb->onQuery('ibl_trade_notes', [
            ['tradeofferid' => 12, 'note' => 'newer', 'items' => null],
            ['tradeofferid' => 7, 'note' => 'older', 'items' => '[]'],
        ]);

        $notes = (new TradeNoteRepository($this->mockDb))->getNotesForTeam(1);

        $this->assertSame([12 => ['note' => 'newer', 'items' => null], 7 => ['note' => 'older', 'items' => []]], $notes);
    }

    /**
     * @param list<array<string, string|null>>|null $expected
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('savedItems')]
    public function testSavedItemsAreReadBackSafely(string $json, ?array $expected): void
    {
        $this->mockDb->onQuery('ibl_trade_notes', [['tradeofferid' => 7, 'note' => 'n', 'items' => $json]]);

        $this->assertSame($expected, (new TradeNoteRepository($this->mockDb))->getNotesForTeam(1)[7]['items']);
    }

    /** @return array<string, array{string, list<array<string, string|null>>|null}> */
    public static function savedItems(): array
    {
        $item = ['type' => 'pick', 'description' => "The 76'ers send a pick.", 'notes' => 'Top 3', 'from' => "76'ers", 'to' => 'Stars'];
        $blank = ['type' => '', 'description' => '', 'notes' => null, 'from' => '', 'to' => ''];

        return [
            'whole item' => [json_encode([$item], JSON_THROW_ON_ERROR), [$item]],
            'broken json' => ['{not json', null],
            'not a list' => ['"text"', null],
            'deepest nesting PHP reads by default' => [str_repeat('[', 511) . str_repeat(']', 511), [$blank]],
            'one level too deep' => [str_repeat('[', 512) . str_repeat(']', 512), null],
            'bad entry is dropped, missing keys are blank' => [
                '[5, {"description": "A line", "notes": 3}]',
                [['type' => '', 'description' => 'A line', 'notes' => null, 'from' => '', 'to' => '']],
            ],
        ];
    }

    public function testItemsWithABadByteAreSavedWithAReplacementCharacter(): void
    {
        $item = ['type' => 'player', 'description' => "Jos\u{E9} \xB1", 'notes' => null, 'from' => 'Stars', 'to' => 'Metros'];

        (new TradeNoteRepository($this->mockDb))->insertNote(7, 1, 'n', [$item]);

        $this->assertSame(
            "[{\"type\":\"player\",\"description\":\"Jos\u{E9} \u{FFFD}\",\"notes\":null,\"from\":\"Stars\",\"to\":\"Metros\"}]",
            $this->mockDb->getLastBoundParams()[3] ?? null
        );
    }
}
