<?php

declare(strict_types=1);

namespace Tests\Trading;

use League\JsbConstants;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\TradeOfferGrouperInterface;
use Trading\DeadTradeOfferFinder;

/**
 * @covers \Trading\DeadTradeOfferFinder
 */
class DeadTradeOfferFinderTest extends TestCase
{
    private const TEAMS = [1 => 'Metros', 2 => 'Stars', 3 => 'Bulls'];

    /**
     * @param array<int, array<string, mixed>> $players
     * @param array<int, array<string, mixed>> $picks
     * @param list<string> $paidBy Teams whose cash row exists
     */
    private function finder(array $players = [], array $picks = [], array $paidBy = [], bool $contractYearsAdvanced = false): DeadTradeOfferFinder
    {
        $assets = self::createStub(TradeAssetRepositoryInterface::class);
        $assets->method('getPlayersByIds')->willReturn($players);
        $assets->method('getDraftPicksByIds')->willReturn($picks);

        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturnCallback(
            static function (string $name): ?int {
                $id = array_search($name, self::TEAMS, true);

                return $id === false ? null : $id;
            }
        );
        $teams->method('getTeamnameFromTeamID')->willReturnCallback(
            static fn (int $id): ?string => self::TEAMS[$id] ?? null
        );

        $cash = self::createStub(TradeCashRepositoryInterface::class);
        $cash->method('getCashTransactionByOffer')->willReturnCallback(
            static fn (int $offerId, string $team): ?array => in_array($team, $paidBy, true) ? ['salary_yr1' => 100] : null
        );

        return new DeadTradeOfferFinder($assets, $teams, $cash, $this->grouper(), static fn (): int => 2026, static fn (): bool => $contractYearsAdvanced);
    }

    /** One line per row, so a test can count what the finder saved. */
    private function grouper(): TradeOfferGrouperInterface
    {
        $grouper = self::createStub(TradeOfferGrouperInterface::class);
        $grouper->method('describeItems')->willReturnCallback(static function (array $rows, int $year): array {
            $items = [];
            foreach ($rows as $row) {
                $items[$row['tradeofferid']][] = self::item($row['itemtype'] . ':' . $row['itemid'] . ':' . $year, $row['trade_from'], $row['trade_to']);
            }

            return $items;
        });

        return $grouper;
    }

    /** @return array{type: string, description: string, notes: null, from: string, to: string} */
    private static function item(string $description, string $from, string $to): array
    {
        return ['type' => 'x', 'description' => $description, 'notes' => null, 'from' => $from, 'to' => $to];
    }

    /**
     * A rostered player on the Stars, in the first year of a one-year contract.
     *
     * @param array<string, mixed> $overrides
     * @return array<string, mixed>
     */
    private static function player(array $overrides = []): array
    {
        return $overrides + [
            'name' => 'Al Ash', 'teamid' => 2, 'ordinal' => 1, 'retired' => 0, 'cy' => 1,
            'salary_yr1' => 100, 'salary_yr2' => 0, 'salary_yr3' => 0, 'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0,
        ];
    }

    /**
     * @return array{tradeofferid: int, itemid: int, itemtype: string, trade_from: string, trade_to: string, approval: string, created_at: string, updated_at: string}
     */
    private static function row(string $type, string $from = 'Stars', string $to = 'Metros', string $approval = 'Metros', int $itemId = 10, int $offerId = 7): array
    {
        return [
            'tradeofferid' => $offerId,
            'itemid' => $itemId,
            'itemtype' => $type,
            'trade_from' => $from,
            'trade_to' => $to,
            'approval' => $approval, 'created_at' => '', 'updated_at' => '',
        ];
    }

    /**
     * @return array<string, array{string, string, array<int, array<string, mixed>>, array<int, array<string, mixed>>, string}>
     */
    public static function deadRowProvider(): array
    {
        $pick = ['year' => 2027, 'teampick' => 'Bulls', 'round' => 1];

        return [
            'unknown sending team' => ['1', 'Sonics', [], [], 'The league has no team named Sonics. The team may have been renamed after the offer was made.'],
            'player left the league' => ['1', 'Stars', [], [], 'The Stars no longer have a player in this offer, who has left the league.'],
            'free agent' => ['1', 'Stars', [10 => self::player(['teamid' => 0])], [], 'The Stars no longer have Al Ash, who is now a free agent.'],
            'moved player' => ['1', 'Stars', [10 => self::player(['teamid' => 3])], [], 'The Stars no longer have Al Ash, who is now on the Bulls.'],
            'waived player' => ['1', 'Stars', [10 => self::player(['ordinal' => JsbConstants::WAIVERS_ORDINAL + 1])], [], 'The Stars put Al Ash on waivers.'],
            'retired player' => ['1', 'Stars', [10 => self::player(['retired' => 1])], [], 'The Stars can no longer send Al Ash, who has retired.'],
            'retired beats free agent' => ['1', 'Stars', [10 => self::player(['retired' => 1, 'teamid' => 0])], [], 'The Stars can no longer send Al Ash, who has retired.'],
            'no contract amount' => ['1', 'Stars', [10 => self::player(['salary_yr1' => 0])], [], 'The Stars can no longer send Al Ash, whose contract is up.'],
            'missing pick' => ['0', 'Stars', [], [], 'The Stars no longer have a draft pick in this offer, because it was used or replaced.'],
            'pick with no owner' => ['0', 'Stars', [], [10 => $pick + ['owner_teamid' => 0]], 'The Stars no longer have the 2027 Bulls round 1 pick, which no team owns now.'],
            'moved pick' => ['0', 'Stars', [], [10 => $pick + ['owner_teamid' => 3]], 'The Stars no longer have the 2027 Bulls round 1 pick, which the Bulls now own.'],
        ];
    }

    /**
     * @param array<int, array<string, mixed>> $players
     * @param array<int, array<string, mixed>> $picks
     */
    #[DataProvider('deadRowProvider')]
    public function testDeadOfferReasonPerRowState(string $type, string $from, array $players, array $picks, string $expected): void
    {
        $dead = $this->finder($players, $picks)->findDead([self::row($type, $from)]);

        self::assertSame([$expected], $dead[7]['reasons'] ?? null);
    }

    public function testLiveOfferIsNotDead(): void
    {
        $finder = $this->finder(
            [10 => self::player(['ordinal' => JsbConstants::WAIVERS_ORDINAL])],
            [11 => ['year' => 2027, 'teampick' => 'Bulls', 'round' => 1, 'owner_teamid' => 2]],
        );

        self::assertSame([], $finder->findDead([
            self::row('1'),
            self::row('0', itemId: 11),
            self::row('cash'),
        ]));
        self::assertSame([], $finder->findDead([self::row('cash')]));
    }

    /** A renamed team can never receive anything, so no accept of this offer can work. */
    public function testUnknownReceivingTeamMakesTheOfferDead(): void
    {
        $reason = 'The league has no team named Sonics. The team may have been renamed after the offer was made.';
        $finder = $this->finder([10 => self::player()], paidBy: ['Stars']);

        self::assertSame([$reason], $finder->findDead([self::row('1', 'Stars', 'Sonics')])[7]['reasons'] ?? null);
        self::assertSame([$reason], $finder->findDead([self::row('cash', 'Stars', 'Sonics')])[7]['reasons'] ?? null);
        self::assertSame([$reason], $finder->findDead([self::row('cash', 'Sonics', 'Metros')])[7]['reasons'] ?? null);
    }

    public function testMissingCashRowIsUnprocessableAndNamesTheTeams(): void
    {
        $dead = $this->finder(paidBy: ['Stars'])->findUnprocessable([
            self::row('cash'),
            self::row('cash', 'Metros', 'Stars'),
        ]);

        self::assertSame(
            ['The cash from the Metros to the Stars could not be paid, because the site has no saved amount for it.'],
            $dead[7]['reasons'] ?? null
        );
        self::assertCount(2, $dead[7]['items'] ?? []);
        self::assertSame([1, 2], self::sortedKeys($dead[7]['notes'] ?? []));
    }

    public function testUnknownItemTypeIsUnprocessable(): void
    {
        self::assertSame(
            ['An item from the Stars to the Metros could not be moved, because the site does not recognize its type.'],
            $this->finder()->findUnprocessable([self::row('9')])[7]['reasons'] ?? null
        );
    }

    /** Nothing is wrong with the offer, so a passing fault must leave it alone. */
    public function testWholeOfferWithItsCashRowIsProcessable(): void
    {
        $finder = $this->finder(
            [10 => self::player()],
            [11 => ['year' => 2027, 'teampick' => 'Bulls', 'round' => 1, 'owner_teamid' => 2]],
            ['Stars'],
        );

        self::assertSame([], $finder->findUnprocessable([self::row('1'), self::row('0', itemId: 11), self::row('cash')]));
    }

    public function testFailedAcceptReportsALostPlayerAndMissingCashTogether(): void
    {
        $dead = $this->finder([10 => self::player(['teamid' => 0])])->findUnprocessable([self::row('1'), self::row('cash')]);

        self::assertSame([
            'The Stars no longer have Al Ash, who is now a free agent.',
            'The cash from the Stars to the Metros could not be paid, because the site has no saved amount for it.',
        ], $dead[7]['reasons'] ?? null);
    }

    public function testOnlyTheDeadOffersAreDescribed(): void
    {
        $dead = $this->finder([12 => self::player()])->findDead([self::row('1'), self::row('1', itemId: 12, offerId: 8)]);

        self::assertSame([7], array_keys($dead));
        self::assertSame([self::item('1:10:2026', 'Stars', 'Metros')], $dead[7]['items']);
    }

    public function testFailedAcceptPrefersTheDeadReasonForARowWithBoth(): void
    {
        $dead = $this->finder()->findUnprocessable([self::row('9', 'Sonics', 'Metros')]);

        self::assertSame(
            ['The league has no team named Sonics. The team may have been renamed after the offer was made.'],
            $dead[7]['reasons'] ?? null
        );
    }

    public function testHealthyOffersAreNeverDescribed(): void
    {
        $assets = self::createStub(TradeAssetRepositoryInterface::class);
        $assets->method('getPlayersByIds')->willReturn([10 => self::player()]);
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturn(2);
        $grouper = $this->createMock(TradeOfferGrouperInterface::class);
        $grouper->expects($this->never())->method('describeItems');
        $finder = new DeadTradeOfferFinder(
            $assets,
            $teams,
            self::createStub(TradeCashRepositoryInterface::class),
            $grouper,
            static fn (): int => self::fail('The season year is read only for a dead offer'),
            static fn (): bool => false,
        );

        self::assertSame([], $finder->findDead([self::row('1')]));
    }

    public function testOnlyTheRowsOfDeadOffersReachTheGrouper(): void
    {
        $assets = self::createStub(TradeAssetRepositoryInterface::class);
        $assets->method('getPlayersByIds')->willReturn([12 => self::player()]);
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturn(2);
        $grouper = $this->createMock(TradeOfferGrouperInterface::class);
        $grouper->expects($this->once())->method('describeItems')->with([self::row('1')], 2026)->willReturn([]);
        $finder = new DeadTradeOfferFinder(
            $assets,
            $teams,
            self::createStub(TradeCashRepositoryInterface::class),
            $grouper,
            static fn (): int => 2026,
            static fn (): bool => false,
        );

        self::assertSame([7], array_keys($finder->findDead([self::row('1'), self::row('1', itemId: 12, offerId: 8)])));
    }

    public function testPlayerWithNoOrdinalIsLive(): void
    {
        $finder = $this->finder([10 => self::player(['ordinal' => null])]);

        self::assertSame([], $finder->findDead([self::row('1')]));
    }

    public function testContractIsUpOnlyWhenContractYearsHaveAdvanced(): void
    {
        $players = [10 => self::player()];

        self::assertSame([], $this->finder($players)->findDead([self::row('1')]));
        self::assertSame(
            ['The Stars can no longer send Al Ash, whose contract is up.'],
            $this->finder($players, contractYearsAdvanced: true)->findDead([self::row('1')])[7]['reasons'] ?? null
        );
    }

    public function testContractYearZeroWithAFirstYearSalaryIsLive(): void
    {
        $finder = $this->finder([10 => self::player(['cy' => 0])]);

        self::assertSame([], $finder->findDead([self::row('1')]));
    }

    public function testContractPhaseIsNotReadWhenNoOfferHoldsAPlayer(): void
    {
        $finder = new DeadTradeOfferFinder(
            self::createStub(TradeAssetRepositoryInterface::class),
            self::createStub(TeamIdentityRepositoryInterface::class),
            self::createStub(TradeCashRepositoryInterface::class),
            self::createStub(TradeOfferGrouperInterface::class),
            static fn (): int => 2026,
            static fn (): bool => throw new \LogicException('contract phase read'),
        );

        $dead = $finder->findDead([self::row('0'), self::row('cash')]);

        self::assertSame([7], array_keys($dead));
    }

    public function testEachPlayerAndPickIsLookedUpOnce(): void
    {
        $assets = $this->createMock(TradeAssetRepositoryInterface::class);
        $assets->expects($this->once())->method('getPlayersByIds')->with([10, 12])->willReturn([]);
        $assets->expects($this->once())->method('getDraftPicksByIds')->with([20, 22])->willReturn([]);
        $finder = new DeadTradeOfferFinder(
            $assets,
            self::createStub(TeamIdentityRepositoryInterface::class),
            self::createStub(TradeCashRepositoryInterface::class),
            self::createStub(TradeOfferGrouperInterface::class),
            static fn (): int => 2026,
            static fn (): bool => false,
        );

        $dead = $finder->findDead([
            self::row('1', itemId: 10),
            self::row('1', itemId: 10, offerId: 8),
            self::row('1', itemId: 12, offerId: 8),
            self::row('0', itemId: 20),
            self::row('0', itemId: 20, offerId: 8),
            self::row('0', itemId: 22, offerId: 8),
        ]);

        self::assertSame([7, 8], array_keys($dead));
    }

    public function testNoteListsEveryReasonAndTheItemsAreSavedBesideIt(): void
    {
        $finder = $this->finder(
            [10 => self::player(['teamid' => 0])],
            [11 => ['year' => 2027, 'teampick' => 'Bulls', 'round' => 1, 'owner_teamid' => 3]],
        );

        $dead = $finder->findDead([
            self::row('1'),
            self::row('0', itemId: 11),
            self::row('1', 'Metros', 'Stars', itemId: 99),
            self::row('0', 'Metros', 'Stars', itemId: 98),
        ]);

        self::assertSame(implode("\n", [
            'This trade is no longer valid:',
            'The Stars no longer have Al Ash, who is now a free agent.',
            'The Stars no longer have the 2027 Bulls round 1 pick, which the Bulls now own.',
            'The Metros no longer have a player in this offer, who has left the league.',
            'The Metros no longer have a draft pick in this offer, because it was used or replaced.',
        ]), $dead[7]['notes'][1] ?? null);
        self::assertCount(4, $dead[7]['items']);
    }

    public function testTeamsAfterAnUnknownTeamStillGetTheirNote(): void
    {
        $dead = $this->finder()->findDead([self::row('1', 'Sonics', 'Metros')]);

        self::assertSame([1], array_keys($dead[7]['notes'] ?? []));
    }

    public function testCompletedTradeIsNeverDead(): void
    {
        self::assertSame([], $this->finder()->findDead([self::row('1', approval: 'completed')]));
    }

    public function testEveryTeamGetsTheSameNoteAndItNeverSaysReject(): void
    {
        $finder = $this->finder([
            10 => self::player(['teamid' => 0]),
            12 => self::player(['name' => 'Bo Birch', 'teamid' => 3]),
        ]);

        $notes = $finder->findDead([
            self::row('1'),
            self::row('1', 'Bulls', 'Stars', itemId: 12),
            self::row('cash', 'Metros', 'Bulls'),
        ])[7]['notes'];

        self::assertSame([1, 2, 3], self::sortedKeys($notes));
        self::assertStringStartsWith("This trade is no longer valid:\n", $notes[1]);
        self::assertSame($notes[1], $notes[2]);
        self::assertSame($notes[1], $notes[3]);
        foreach ($notes as $note) {
            self::assertStringNotContainsString('Nothing in this offer', $note);
            self::assertStringNotContainsString('#7', $note);
            self::assertStringContainsString('The Stars no longer have Al Ash, who is now a free agent.', $note);
            self::assertStringNotContainsStringIgnoringCase('reject', $note);
            self::assertStringNotContainsStringIgnoringCase('decline', $note);
        }
    }

    /**
     * @param array<int, string> $notes
     * @return list<int>
     */
    private static function sortedKeys(array $notes): array
    {
        $keys = array_keys($notes);
        sort($keys);

        return $keys;
    }
}
