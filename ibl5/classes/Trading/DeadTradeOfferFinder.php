<?php

declare(strict_types=1);

namespace Trading;

use League\JsbConstants;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\DeadTradeOfferFinderInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\TradeOfferGrouperInterface;

/**
 * DeadTradeOfferFinder - The one place that decides whether an offer is dead or live
 *
 * An offer is dead when a player or pick in it can no longer be sent by the team
 * named as its sender, when the offer form would no longer list it, or when it names
 * a team the league does not have. The page, the stored note, the Discord message and
 * the API reason all take their text from here. Salary cap and roster size never make
 * an offer dead. Missing cash and an unknown item type do, but only after an accept
 * has failed on them.
 *
 * @see DeadTradeOfferFinderInterface For method contracts
 *
 * @phpstan-import-type TradeInfoRow from \Trading\Contracts\TradeOfferRepositoryInterface
 * @phpstan-import-type DeadOffer from DeadTradeOfferFinderInterface
 * @phpstan-import-type DraftPickRow from TradeAssetRepositoryInterface
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 */
class DeadTradeOfferFinder implements DeadTradeOfferFinderInterface
{
    /**
     * @param \Closure(): int $seasonEndingYear Read only when an offer is dead, to label its cash by season
     * @param \Closure(): bool $contractYearsAdvanced True when a trade counts in next season
     */
    public function __construct(
        private readonly TradeAssetRepositoryInterface $assetRepository,
        private readonly TeamIdentityRepositoryInterface $teamIdentityRepository,
        private readonly TradeCashRepositoryInterface $cashRepository,
        private readonly TradeOfferGrouperInterface $offerGrouper,
        private readonly \Closure $seasonEndingYear,
        private readonly \Closure $contractYearsAdvanced,
    ) {
    }

    /**
     * @see DeadTradeOfferFinderInterface::findDead()
     */
    public function findDead(array $rows): array
    {
        return $this->find($rows, false);
    }

    /**
     * @see DeadTradeOfferFinderInterface::findUnprocessable()
     */
    public function findUnprocessable(array $rows): array
    {
        return $this->find($rows, true);
    }

    /**
     * @param list<TradeInfoRow> $rows
     * @return array<int, DeadOffer>
     */
    private function find(array $rows, bool $afterFailedAccept): array
    {
        $rows = array_filter(
            $rows,
            static fn (array $row): bool => $row['approval'] !== 'completed'
        );

        $playerIds = [];
        $pickIds = [];
        foreach ($rows as $row) {
            if ($row['itemtype'] === TradeItemType::Player->value) {
                $playerIds[] = $row['itemid'];
            } elseif ($row['itemtype'] === TradeItemType::DraftPick->value) {
                $pickIds[] = $row['itemid'];
            }
        }
        $players = $playerIds === [] ? [] : $this->assetRepository->getPlayersByIds(array_values(array_unique($playerIds)));
        $picks = $pickIds === [] ? [] : $this->assetRepository->getDraftPicksByIds(array_values(array_unique($pickIds)));
        $advanced = $playerIds !== [] && ($this->contractYearsAdvanced)();

        $offers = [];
        foreach ($rows as $row) {
            $offers[$row['tradeofferid']][] = $row;
        }

        $reasonsByOffer = [];
        foreach ($rows as $row) {
            $reason = $this->reasonFor($row, $players, $picks, $advanced)
                ?? ($afterFailedAccept ? $this->unprocessableReason($row) : null);
            if ($reason !== null) {
                $reasonsByOffer[$row['tradeofferid']][$reason] = $reason;
            }
        }
        if ($reasonsByOffer === []) {
            return [];
        }

        $deadRows = array_merge(...array_intersect_key($offers, $reasonsByOffer));
        $items = $this->offerGrouper->describeItems($deadRows, ($this->seasonEndingYear)());

        $dead = [];
        foreach ($reasonsByOffer as $offerId => $reasons) {
            $reasons = array_values($reasons);
            $dead[$offerId] = [
                'reasons' => $reasons,
                'notes' => $this->buildNotes($offers[$offerId], $reasons),
                'items' => $items[$offerId] ?? [],
            ];
        }

        return $dead;
    }

    /**
     * @param TradeInfoRow $row
     */
    private function unprocessableReason(array $row): ?string
    {
        $from = $row['trade_from'];
        $to = $row['trade_to'];
        $type = TradeItemType::tryFrom($row['itemtype']);

        if ($type === null) {
            return "An item from the {$from} to the {$to} could not be moved, because the site does not recognize its type.";
        }
        if ($type === TradeItemType::Cash
            && $this->cashRepository->getCashTransactionByOffer($row['tradeofferid'], $from) === null
        ) {
            return "The cash from the {$from} to the {$to} could not be paid, because the site has no saved amount for it.";
        }

        return null;
    }

    /**
     * @param TradeInfoRow $row
     * @param array<int, PlayerRow> $players
     * @param array<int, DraftPickRow> $picks
     * @return string|null Null when this row is live
     */
    private function reasonFor(array $row, array $players, array $picks, bool $advanced): ?string
    {
        $from = $row['trade_from'];
        $fromId = $this->teamIdentityRepository->getTidFromTeamname($from);
        foreach ([$from => $fromId, $row['trade_to'] => $this->teamIdentityRepository->getTidFromTeamname($row['trade_to'])] as $team => $teamId) {
            if ($teamId === null) {
                return "The league has no team named {$team}. The team may have been renamed after the offer was made.";
            }
        }

        return match (TradeItemType::tryFrom($row['itemtype'])) {
            TradeItemType::Player => $this->playerReason($from, (int) $fromId, $players[$row['itemid']] ?? null, $advanced),
            TradeItemType::DraftPick => $this->pickReason($from, (int) $fromId, $picks[$row['itemid']] ?? null),
            default => null,
        };
    }

    /**
     * @param PlayerRow|null $player
     */
    private function playerReason(string $from, int $fromId, ?array $player, bool $advanced): ?string
    {
        if ($player === null) {
            return "The {$from} no longer have a player in this offer, who has left the league.";
        }

        $name = $player['name'];
        // A retired player keeps his teamid, so this comes before the team checks.
        if ($player['retired'] !== 0) {
            return "The {$from} can no longer send {$name}, who has retired.";
        }

        $holderId = $player['teamid'];
        if ($holderId === 0) {
            return "The {$from} no longer have {$name}, who is now a free agent.";
        }
        if ($holderId !== $fromId) {
            return "The {$from} no longer have {$name}, who is now on the {$this->teamName($holderId)}.";
        }

        // NULL counts as active.
        $ordinal = $player['ordinal'];
        if ($ordinal !== null && $ordinal > JsbConstants::WAIVERS_ORDINAL) {
            return "The {$from} put {$name} on waivers.";
        }

        if (TradePlayerContract::amount($player, $advanced) === 0) {
            return "The {$from} can no longer send {$name}, whose contract is up.";
        }

        return null;
    }

    /**
     * @param DraftPickRow|null $pick
     */
    private function pickReason(string $from, int $fromId, ?array $pick): ?string
    {
        if ($pick === null) {
            return "The {$from} no longer have a draft pick in this offer, because it was used or replaced.";
        }

        $ownerId = $pick['owner_teamid'];
        if ($ownerId === $fromId) {
            return null;
        }

        $label = $this->pickLabel($pick);

        return $ownerId === 0
            ? "The {$from} no longer have the {$label}, which no team owns now."
            : "The {$from} no longer have the {$label}, which the {$this->teamName($ownerId)} now own.";
    }

    /**
     * @param non-empty-list<TradeInfoRow> $rows Rows of one offer
     * @param list<string> $reasons
     * @return array<int, string> Note text keyed by team id
     */
    private function buildNotes(array $rows, array $reasons): array
    {
        $note = implode("\n", [TradeDiscordText::NO_LONGER_VALID . ':', ...$reasons]);

        $teams = [];
        foreach ($rows as $row) {
            $teams[$row['trade_from']] = $row['trade_from'];
            $teams[$row['trade_to']] = $row['trade_to'];
        }

        $notes = [];
        foreach ($teams as $team) {
            $teamId = $this->teamIdentityRepository->getTidFromTeamname($team);
            if ($teamId === null) {
                continue;
            }

            $notes[$teamId] = $note;
        }

        return $notes;
    }

    /**
     * @param DraftPickRow $pick
     */
    private function pickLabel(array $pick): string
    {
        return "{$pick['year']} {$pick['teampick']} round {$pick['round']} pick";
    }

    private function teamName(int $teamId): string
    {
        return $this->teamIdentityRepository->getTeamnameFromTeamID($teamId) ?? 'another team';
    }
}
