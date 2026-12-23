<?php

declare(strict_types=1);

namespace Trading;

use League\JsbConstants;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\DeadTradeOfferFinderInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;

/**
 * DeadTradeOfferFinder - The one place that decides whether an offer is dead or live
 *
 * An offer is dead when a player or pick in it can no longer be sent by the team
 * named as its sender, or the offer form would no longer list it. The page, the
 * stored note, the Discord message and the API reason all take their text from
 * here. Cash, salary cap and roster size never make an offer dead.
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
     * @param \Closure(): bool $contractYearsAdvanced True when a trade counts in next season
     */
    public function __construct(
        private readonly TradeAssetRepositoryInterface $assetRepository,
        private readonly TeamIdentityRepositoryInterface $teamIdentityRepository,
        private readonly \Closure $contractYearsAdvanced,
    ) {
    }

    /**
     * @see DeadTradeOfferFinderInterface::findDead()
     */
    public function findDead(array $rows): array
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

        $dead = [];
        foreach ($offers as $offerId => $offerRows) {
            $reasons = [];
            foreach ($offerRows as $row) {
                $reason = $this->reasonFor($row, $players, $picks, $advanced);
                if ($reason !== null) {
                    $reasons[$reason] = $reason;
                }
            }

            if ($reasons !== []) {
                $reasons = array_values($reasons);
                $dead[$offerId] = [
                    'reasons' => $reasons,
                    'notes' => $this->buildNotes($offerId, $offerRows, $reasons, $players, $picks),
                ];
            }
        }

        return $dead;
    }

    /**
     * @param TradeInfoRow $row
     * @param array<int, PlayerRow> $players
     * @param array<int, DraftPickRow> $picks
     * @return string|null Null when this row is live
     */
    private function reasonFor(array $row, array $players, array $picks, bool $advanced): ?string
    {
        $type = TradeItemType::tryFrom($row['itemtype']);
        if ($type !== TradeItemType::Player && $type !== TradeItemType::DraftPick) {
            return null;
        }

        $from = $row['trade_from'];
        $fromId = $this->teamIdentityRepository->getTidFromTeamname($from);
        if ($fromId === null) {
            return "The league has no team named {$from}.";
        }

        return $type === TradeItemType::Player
            ? $this->playerReason($from, $fromId, $players[$row['itemid']] ?? null, $advanced)
            : $this->pickReason($from, $fromId, $picks[$row['itemid']] ?? null);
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
     * @param array<int, PlayerRow> $players
     * @param array<int, DraftPickRow> $picks
     * @return array<int, string> Note text keyed by team id
     */
    private function buildNotes(int $offerId, array $rows, array $reasons, array $players, array $picks): array
    {
        $teams = [];
        $offerLines = [];
        foreach ($rows as $row) {
            $teams[$row['trade_from']] = $row['trade_from'];
            $teams[$row['trade_to']] = $row['trade_to'];
            $offerLines[] = "The {$row['trade_from']} send {$this->itemLabel($row, $players, $picks)} to the {$row['trade_to']}.";
        }

        $notes = [];
        foreach ($teams as $team) {
            $teamId = $this->teamIdentityRepository->getTidFromTeamname($team);
            if ($teamId === null) {
                continue;
            }

            $others = array_filter($teams, static fn (string $other): bool => $other !== $team);
            $notes[$teamId] = implode("\n", [
                "Trade offer #{$offerId} with {$this->teamList($others)} was called off.",
                ...$reasons,
                'The offer was:',
                ...$offerLines,
            ]);
        }

        return $notes;
    }

    /**
     * @param TradeInfoRow $row
     * @param array<int, PlayerRow> $players
     * @param array<int, DraftPickRow> $picks
     */
    private function itemLabel(array $row, array $players, array $picks): string
    {
        if ($row['itemtype'] === TradeItemType::Player->value) {
            $player = $players[$row['itemid']] ?? null;

            return $player === null ? 'a player' : $player['name'];
        }

        if ($row['itemtype'] === TradeItemType::DraftPick->value) {
            $pick = $picks[$row['itemid']] ?? null;

            return $pick === null ? 'a draft pick' : 'the ' . $this->pickLabel($pick);
        }

        return 'cash';
    }

    /**
     * @param DraftPickRow $pick
     */
    private function pickLabel(array $pick): string
    {
        return "{$pick['year']} {$pick['teampick']} round {$pick['round']} pick";
    }

    /**
     * @param array<string> $teams
     */
    private function teamList(array $teams): string
    {
        $named = array_map(static fn (string $team): string => "the {$team}", $teams);
        $last = array_pop($named) ?? 'no other team';

        return $named === [] ? $last : implode(', ', $named) . ' and ' . $last;
    }

    private function teamName(int $teamId): string
    {
        return $this->teamIdentityRepository->getTeamnameFromTeamID($teamId) ?? 'another team';
    }
}
