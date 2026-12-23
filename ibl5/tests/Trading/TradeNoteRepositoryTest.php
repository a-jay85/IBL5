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
            ['tradeofferid' => 12, 'note' => 'newer'],
            ['tradeofferid' => 7, 'note' => 'older'],
        ]);

        $notes = (new TradeNoteRepository($this->mockDb))->getNotesForTeam(1);

        $this->assertSame([12 => 'newer', 7 => 'older'], $notes);
    }
}
