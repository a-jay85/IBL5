<?php

declare(strict_types=1);

namespace Trading;

use League\JsbConstants;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;

/**
 * UnsendableTradeOfferFinder - Finds pending offers whose sender can no longer send them
 *
 * Read only. The ownership rule mirrors TradeProcessor: a player must still be on
 * the sending team and off waivers, and a pick must still be owned by it. Change
 * one side and UnsendableTradeOfferAgreementTest fails.
 *
 * @phpstan-import-type TradeInfoRow from \Trading\Contracts\TradeOfferRepositoryInterface
 * @phpstan-import-type DraftPickRow from \Trading\Contracts\TradeAssetRepositoryInterface
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 *
 * @phpstan-type DeadOffer array{offerId: int, rows: list<TradeInfoRow>, reasons: list<string>, items: list<string>}
 */
class UnsendableTradeOfferFinder
{
    public function __construct(
        private readonly TradeOfferRepositoryInterface $offerRepository,
        private readonly TradeAssetRepositoryInterface $assetRepository,
        private readonly TeamIdentityRepositoryInterface $teamRepository,
    ) {
    }

    /**
     * @return array{pending: int, dead: list<DeadOffer>}
     */
    public function find(): array
    {
        /** @var array<int, list<TradeInfoRow>> $offers */
        $offers = [];
        $playerIds = [];
        $pickIds = [];

        foreach ($this->offerRepository->getAllTradeOffers() as $row) {
            // An accepted trade keeps its rows as 'completed' and must never be declined.
            if ($row['approval'] === 'completed') {
                continue;
            }

            $offers[$row['tradeofferid']][] = $row;

            $type = TradeItemType::tryFrom($row['itemtype']);
            if ($type === TradeItemType::Player) {
                $playerIds[] = $row['itemid'];
            } elseif ($type === TradeItemType::DraftPick) {
                $pickIds[] = $row['itemid'];
            }
        }

        $players = $playerIds === [] ? [] : $this->assetRepository->getPlayersByIds($playerIds);
        $picks = $pickIds === [] ? [] : $this->assetRepository->getDraftPicksByIds($pickIds);

        $dead = [];
        foreach ($offers as $offerId => $rows) {
            $reasons = [];
            $items = [];

            foreach ($rows as $row) {
                $type = TradeItemType::tryFrom($row['itemtype']);
                $player = $type === TradeItemType::Player ? ($players[$row['itemid']] ?? null) : null;
                $pick = $type === TradeItemType::DraftPick ? ($picks[$row['itemid']] ?? null) : null;

                $reason = match ($type) {
                    TradeItemType::Player => $this->playerReason($row['trade_from'], $player),
                    TradeItemType::DraftPick => $this->pickReason($row['trade_from'], $pick),
                    // The site keeps no cash balance, so cash never makes an offer dead.
                    default => null,
                };
                if ($reason !== null) {
                    $reasons[] = $reason;
                }

                $item = match ($type) {
                    TradeItemType::Player => $player === null ? 'a player' : $player['name'],
                    TradeItemType::DraftPick => $pick === null
                        ? 'a draft pick'
                        : "the {$pick['year']} {$pick['teampick']} round {$pick['round']} pick",
                    TradeItemType::Cash => 'cash',
                    null => 'an item',
                };
                $items[] = "The {$row['trade_from']} send {$item} to the {$row['trade_to']}.";
            }

            if ($reasons !== []) {
                $dead[] = [
                    'offerId' => $offerId,
                    'rows' => $rows,
                    // Two rows with the same problem (an unknown sender) read as one.
                    'reasons' => array_values(array_unique($reasons)),
                    'items' => $items,
                ];
            }
        }

        return ['pending' => count($offers), 'dead' => $dead];
    }

    /**
     * @param PlayerRow|null $player
     */
    private function playerReason(string $from, ?array $player): ?string
    {
        $fromTeamId = $this->teamRepository->getTidFromTeamname($from);
        if ($fromTeamId === null) {
            return "The league has no team named {$from}.";
        }
        if ($player === null) {
            return "The {$from} no longer have a player in this offer, who has left the league.";
        }

        $name = $player['name'];
        $teamId = $player['teamid'];
        if ($teamId !== $fromTeamId) {
            if ($teamId === 0) {
                return "The {$from} no longer have {$name}, who is now a free agent.";
            }
            $holder = $this->teamRepository->getTeamnameFromTeamID($teamId) ?? 'another team';

            return "The {$from} no longer have {$name}, who is now on the {$holder}.";
        }

        // Accept refuses a waived player too, although he still carries the sender's teamid.
        if ($player['ordinal'] === null || $player['ordinal'] > JsbConstants::WAIVERS_ORDINAL) {
            return "The {$from} have put {$name} on waivers.";
        }

        return null;
    }

    /**
     * @param DraftPickRow|null $pick
     */
    private function pickReason(string $from, ?array $pick): ?string
    {
        $fromTeamId = $this->teamRepository->getTidFromTeamname($from);
        if ($fromTeamId === null) {
            return "The league has no team named {$from}.";
        }
        if ($pick === null) {
            return "The {$from} no longer have a draft pick in this offer, because it was used or replaced.";
        }
        if ($pick['owner_teamid'] === $fromTeamId) {
            return null;
        }

        $label = "the {$pick['year']} {$pick['teampick']} round {$pick['round']} pick";
        if ($pick['owner_teamid'] === 0) {
            return "The {$from} no longer have {$label}, which no team owns now.";
        }

        return "The {$from} no longer have {$label}, which the {$pick['ownerofpick']} now own.";
    }
}
