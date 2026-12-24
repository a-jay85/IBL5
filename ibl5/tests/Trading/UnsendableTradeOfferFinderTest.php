<?php

declare(strict_types=1);

namespace Tests\Trading;

use League\JsbConstants;
use PHPUnit\Framework\TestCase;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\UnsendableTradeOfferFinder;

class UnsendableTradeOfferFinderTest extends TestCase
{
    private const TEAMS = [1 => 'Metros', 2 => 'Stars', 3 => 'Cougars'];

    public function testWaivedPlayerStillOnSenderMakesOfferDead(): void
    {
        $result = $this->find(
            [$this->row(7, 10, '1')],
            players: [10 => $this->player('Waived Guy', 1, JsbConstants::WAIVERS_ORDINAL + 1)],
        );

        self::assertSame(['The Metros have put Waived Guy on waivers.'], $result['dead'][0]['reasons']);
    }

    public function testPlayerAtTheLastActiveOrdinalKeepsOfferAlive(): void
    {
        $result = $this->find(
            [$this->row(7, 10, '1')],
            players: [10 => $this->player('Edge Guy', 1, JsbConstants::WAIVERS_ORDINAL)],
        );

        self::assertSame([], $result['dead']);
        self::assertSame(1, $result['pending']);
    }

    public function testCashAndUnknownItemTypesNeverMakeOfferDead(): void
    {
        $result = $this->find([
            $this->row(7, 0, 'cash'),
            $this->row(7, 5, 'mascot'),
            $this->row(8, 0, 'cash', from: 'Renamed Away'),
        ]);

        self::assertSame([], $result['dead']);
        self::assertSame(2, $result['pending']);
    }

    public function testCompletedOfferIsNeverReported(): void
    {
        $result = $this->find(
            [$this->row(7, 10, '1', approval: 'completed')],
            players: [10 => $this->player('Traded Guy', 2)],
        );

        self::assertSame(['pending' => 0, 'dead' => []], $result);
    }

    public function testCompletedOfferDoesNotHideLaterDeadOffer(): void
    {
        $result = $this->find(
            [$this->row(7, 10, '1', approval: 'completed'), $this->row(8, 10, '1')],
            players: [10 => $this->player('Moved Guy', 3)],
        );

        self::assertSame(1, $result['pending']);
        self::assertSame([8], array_column($result['dead'], 'offerId'));
    }

    public function testRepeatedReasonIsListedOnce(): void
    {
        $result = $this->find(
            [
                $this->row(7, 10, '1', from: 'Renamed Away'),
                $this->row(7, 11, '1', from: 'Renamed Away'),
                $this->row(7, 12, '1'),
            ],
            players: [12 => $this->player('Cut Guy', 0)],
        );

        self::assertSame([
            'The league has no team named Renamed Away.',
            'The Metros no longer have Cut Guy, who is now a free agent.',
        ], $result['dead'][0]['reasons']);
    }

    public function testReasonNamesAssetAndWhereItWent(): void
    {
        $result = $this->find(
            [
                $this->row(7, 10, '1'),
                $this->row(7, 11, '1'),
                $this->row(7, 12, '1'),
                $this->row(7, 20, '0'),
                $this->row(7, 21, '0'),
                $this->row(7, 22, '0'),
                $this->row(7, 0, 'cash'),
                $this->row(8, 10, '1', from: 'Renamed Away'),
            ],
            players: [10 => $this->player('Moved Guy', 3), 11 => $this->player('Cut Guy', 0)],
            picks: [20 => $this->pick(3, 'Cougars'), 21 => $this->pick(0, '')],
        );

        self::assertSame([
            'The Metros no longer have Moved Guy, who is now on the Cougars.',
            'The Metros no longer have Cut Guy, who is now a free agent.',
            'The Metros no longer have a player in this offer, who has left the league.',
            'The Metros no longer have the 2031 Stars round 2 pick, which the Cougars now own.',
            'The Metros no longer have the 2031 Stars round 2 pick, which no team owns now.',
            'The Metros no longer have a draft pick in this offer, because it was used or replaced.',
        ], $result['dead'][0]['reasons']);
        self::assertSame('The Metros send Moved Guy to the Stars.', $result['dead'][0]['items'][0]);
        self::assertSame('The Metros send the 2031 Stars round 2 pick to the Stars.', $result['dead'][0]['items'][3]);
        self::assertSame('The Metros send cash to the Stars.', $result['dead'][0]['items'][6]);
        self::assertSame(['The league has no team named Renamed Away.'], $result['dead'][1]['reasons']);
    }

    /**
     * @param list<array<string, int|string>> $rows
     * @param array<int, array<string, int|string>> $players
     * @param array<int, array<string, int|string>> $picks
     * @return array{pending: int, dead: list<array{offerId: int, rows: list<array<string, mixed>>, reasons: list<string>, items: list<string>}>}
     */
    private function find(array $rows, array $players = [], array $picks = []): array
    {
        $offers = self::createStub(TradeOfferRepositoryInterface::class);
        $offers->method('getAllTradeOffers')->willReturn($rows);
        $assets = self::createStub(TradeAssetRepositoryInterface::class);
        $assets->method('getPlayersByIds')->willReturnCallback(
            static fn (array $ids): array => array_intersect_key($players, array_flip($ids))
        );
        $assets->method('getDraftPicksByIds')->willReturnCallback(
            static fn (array $ids): array => array_intersect_key($picks, array_flip($ids))
        );
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturnCallback(
            static function (string $name): ?int {
                $teamId = array_search($name, self::TEAMS, true);

                return $teamId === false ? null : $teamId;
            }
        );
        $teams->method('getTeamnameFromTeamID')->willReturnCallback(
            static fn (int $teamId): ?string => self::TEAMS[$teamId] ?? null
        );

        return (new UnsendableTradeOfferFinder($offers, $assets, $teams))->find();
    }

    /**
     * @return array<string, int|string>
     */
    private function row(int $offerId, int $itemId, string $type, string $from = 'Metros', string $approval = 'Stars'): array
    {
        return [
            'tradeofferid' => $offerId,
            'itemid' => $itemId,
            'itemtype' => $type,
            'trade_from' => $from,
            'trade_to' => 'Stars',
            'approval' => $approval,
        ];
    }

    /**
     * @return array<string, int|string>
     */
    private function player(string $name, int $teamId, int $ordinal = 1): array
    {
        return ['name' => $name, 'teamid' => $teamId, 'ordinal' => $ordinal];
    }

    /**
     * @return array<string, int|string>
     */
    private function pick(int $ownerTeamId, string $ownerName): array
    {
        return ['owner_teamid' => $ownerTeamId, 'ownerofpick' => $ownerName, 'teampick' => 'Stars', 'year' => '2031', 'round' => '2'];
    }
}
