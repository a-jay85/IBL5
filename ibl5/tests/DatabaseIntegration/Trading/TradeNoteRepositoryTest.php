<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\TradeNoteRepository;

/**
 * @covers \Trading\TradeNoteRepository
 */
#[Group('database')]
class TradeNoteRepositoryTest extends DatabaseTestCase
{
    private const OFFER_ID = 990001;

    public function testSecondNoteForSameOfferAndTeamIsRefused(): void
    {
        $repository = new TradeNoteRepository($this->db);
        $repository->insertNote(self::OFFER_ID, 1, 'first', []);

        try {
            $repository->insertNote(self::OFFER_ID, 1, 'second', []);
            self::fail('A second note for the same offer and team must be refused');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('Duplicate', $e->getMessage());
        }

        self::assertSame(['note' => 'first', 'items' => []], $repository->getNotesForTeam(1)[self::OFFER_ID] ?? null);
    }

    public function testDeleteNoteRemovesOnlyThatTeamsNote(): void
    {
        $repository = new TradeNoteRepository($this->db);
        $repository->insertNote(self::OFFER_ID, 1, 'metros', []);
        $repository->insertNote(self::OFFER_ID, 2, 'stars', []);

        self::assertSame(1, $repository->deleteNote(self::OFFER_ID, 1));

        self::assertFalse($repository->hasNote(self::OFFER_ID, 1));
        self::assertTrue($repository->hasNote(self::OFFER_ID, 2));
        self::assertSame(0, $repository->deleteNote(self::OFFER_ID, 1));
    }

    public function testTeamSeesAllItsNotesNewestFirst(): void
    {
        $repository = new TradeNoteRepository($this->db);
        $repository->insertNote(self::OFFER_ID, 1, 'older', []);
        $repository->insertNote(self::OFFER_ID + 1, 1, 'newer', []);

        self::assertSame(
            [self::OFFER_ID + 1 => ['note' => 'newer', 'items' => []], self::OFFER_ID => ['note' => 'older', 'items' => []]],
            array_intersect_key(
                $repository->getNotesForTeam(1),
                [self::OFFER_ID => true, self::OFFER_ID + 1 => true]
            )
        );
    }

    public function testSavedItemsComeBackUnchanged(): void
    {
        $items = [
            ['type' => 'player', 'description' => "The Metros send PG D'Angelo Dončić <b>Jr.</b> to the Stars.", 'notes' => null, 'from' => 'Metros', 'to' => 'Stars'],
            ['type' => 'pick', 'description' => 'The Stars send a pick.', 'notes' => 'Top 3 "protected"', 'from' => 'Stars', 'to' => 'Metros'],
        ];
        $repository = new TradeNoteRepository($this->db);
        $repository->insertNote(self::OFFER_ID, 1, "it's off", $items);

        self::assertSame(['note' => "it's off", 'items' => $items], $repository->getNotesForTeam(1)[self::OFFER_ID] ?? null);
    }

    public function testNoteSavedBeforeTheItemsColumnHasNoItems(): void
    {
        $this->db->query('INSERT INTO ibl_trade_notes (tradeofferid, teamid, note) VALUES (' . self::OFFER_ID . ", 1, 'text only')");

        self::assertSame(
            ['note' => 'text only', 'items' => null],
            (new TradeNoteRepository($this->db))->getNotesForTeam(1)[self::OFFER_ID] ?? null
        );
    }
}
