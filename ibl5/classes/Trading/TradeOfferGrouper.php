<?php

declare(strict_types=1);

namespace Trading;

use Season\Season;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\TradeOfferGrouperInterface;

/**
 * Groups and enriches trade offers for display.
 *
 * @see TradeOfferGrouperInterface
 *
 * @phpstan-import-type TradeInfoRow from \Trading\Contracts\TradeOfferRepositoryInterface
 * @phpstan-import-type TeamWithCityRow from \Trading\Contracts\TradeFormRepositoryInterface
 * @phpstan-import-type TradeCashRow from \Trading\Contracts\TradeCashRepositoryInterface
 * @phpstan-import-type DraftPickRow from \Trading\Contracts\TradeAssetRepositoryInterface
 * @phpstan-import-type TradeItemLine from TradeOfferGrouperInterface
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 */
final class TradeOfferGrouper implements TradeOfferGrouperInterface
{
    private TradeAssetRepositoryInterface $assetRepository;
    private TradeCashRepositoryInterface $cashRepository;

    public function __construct(
        TradeAssetRepositoryInterface $assetRepository,
        TradeCashRepositoryInterface $cashRepository
    ) {
        $this->assetRepository = $assetRepository;
        $this->cashRepository = $cashRepository;
    }

    /**
     * Group trade offer rows by offer ID and resolve item details
     *
     * @param list<TradeInfoRow> $allTradeRows Raw trade info rows
     * @param string $userTeam Current user's team name
     * @param int $seasonEndingYear Season ending year for cash season labels
     * @return array<int, array{from: string, to: string, approval: string, oppositeTeam: string, hasHammer: bool, items: list<array{type: string, description: string, notes: string|null, from: string, to: string}>, previewData: array{fromPids: list<int>, toPids: list<int>}}> Grouped trade offers with resolved item descriptions
     */
    public function groupOffers(array $allTradeRows, string $userTeam, int $seasonEndingYear): array
    {
        // Pre-load all players, picks, and cash in batch to avoid N+1 queries
        $batchIds = $this->collectBatchIds($allTradeRows, $userTeam);
        $playersMap = $this->assetRepository->getPlayersByIds($batchIds['players']);
        $picksMap = $this->assetRepository->getDraftPicksByIds($batchIds['picks']);
        $cashMap = $this->cashRepository->getCashTransactionsByOfferIds($batchIds['offers']);

        $tradeOffers = [];

        foreach ($allTradeRows as $row) {
            $offerId = $row['tradeofferid'];
            $from = $row['trade_from'];
            $to = $row['trade_to'];
            $itemId = $row['itemid'];
            $itemType = $row['itemtype'];

            if (!$this->isInvolved($row, $userTeam)) {
                continue;
            }

            if (!isset($tradeOffers[$offerId])) {
                $tradeOffers[$offerId] = $this->openGroup($row, $userTeam);
            }

            if ($itemType === TradeItemType::Cash->value) {
                $cashItems = $this->resolveCashItemsFromMap($from, $to, $offerId, $seasonEndingYear, $cashMap);
                array_push($tradeOffers[$offerId]['items'], ...$cashItems);
            } else {
                $tradeOffers[$offerId]['items'][] = $this->resolveTradeItemFromMaps(
                    $itemId,
                    $itemType,
                    $from,
                    $to,
                    $playersMap,
                    $picksMap
                );

                // Collect player PIDs for roster preview (classify by sending team)
                if ($itemType === TradeItemType::Player->value) {
                    if ($from === $tradeOffers[$offerId]['from']) {
                        $tradeOffers[$offerId]['previewData']['fromPids'][] = $itemId;
                    } else {
                        $tradeOffers[$offerId]['previewData']['toPids'][] = $itemId;
                    }
                }
            }
        }

        return $tradeOffers;
    }

    /**
     * @see TradeOfferGrouperInterface::describeItems()
     *
     * @param list<TradeInfoRow> $rows
     * @return array<int, list<TradeItemLine>>
     */
    public function describeItems(array $rows, int $seasonEndingYear): array
    {
        $batchIds = $this->collectBatchIds($rows, null);
        $playersMap = $this->assetRepository->getPlayersByIds($batchIds['players']);
        $picksMap = $this->assetRepository->getDraftPicksByIds($batchIds['picks']);
        $cashMap = $this->cashRepository->getCashTransactionsByOfferIds($batchIds['offers']);

        $offers = [];
        foreach ($rows as $row) {
            $from = $row['trade_from'];
            $to = $row['trade_to'];
            $type = TradeItemType::tryFrom($row['itemtype']);

            $items = $type === TradeItemType::Cash
                ? $this->resolveCashItemsFromMap($from, $to, $row['tradeofferid'], $seasonEndingYear, $cashMap)
                : [$this->resolveTradeItemFromMaps($row['itemid'], $row['itemtype'], $from, $to, $playersMap, $picksMap)];

            $missing = match (true) {
                $type === null => ['unknown', "The {$from} send an item the site does not recognize to the {$to}."],
                $type === TradeItemType::Player && !isset($playersMap[$row['itemid']]) => ['player', "The {$from} send a player who has left the league to the {$to}."],
                $type === TradeItemType::DraftPick && !isset($picksMap[$row['itemid']]) => ['pick', "The {$from} send a draft pick that was used or replaced to the {$to}."],
                $items === [] => ['cash', "The {$from} send cash to the {$to}, but the site has no record of the amount."],
                default => null,
            };
            if ($missing !== null) {
                $items = [['type' => $missing[0], 'description' => $missing[1], 'notes' => null, 'from' => $from, 'to' => $to]];
            }

            $offers[$row['tradeofferid']] = [...($offers[$row['tradeofferid']] ?? []), ...$items];
        }

        return $offers;
    }

    /**
     * Enrich trade offers with preview data (team IDs, colors, cash amounts)
     *
     * @param array<int, array{from: string, to: string, approval: string, oppositeTeam: string, hasHammer: bool, items: list<array{type: string, description: string, notes: string|null, from: string, to: string}>, previewData: array{fromPids: list<int>, toPids: list<int>}}> $tradeOffers
     * @param list<TeamWithCityRow> $allTeams
     * @return array<int, array{from: string, to: string, approval: string, oppositeTeam: string, hasHammer: bool, items: list<array{type: string, description: string, notes: string|null, from: string, to: string}>, previewData: array{fromPids: list<int>, toPids: list<int>, fromTeamId: int, toTeamId: int, fromColor1: string, fromColor2: string, toColor1: string, toColor2: string, fromCash: array<int, int>, toCash: array<int, int>, cashStartYear: int, cashEndYear: int, seasonEndingYear: int}}>
     */
    public function enrichWithPreviewData(array $tradeOffers, array $allTeams, Season $season): array
    {
        // Build team lookup map: team_name => {teamid, color1, color2}
        $teamLookup = [];
        foreach ($allTeams as $row) {
            $teamLookup[$row['team_name']] = [
                'teamid' => $row['teamid'],
                'color1' => $row['color1'],
                'color2' => $row['color2'],
            ];
        }

        $cashStartYear = 1;
        if ($season->advancesContractYears()) {
            $cashStartYear = 2;
        }

        // Batch-load all cash transactions for preview data
        $offerIds = array_values(array_unique(array_map(
            static fn (int $id): int => $id,
            array_keys($tradeOffers)
        )));
        $cashMap = $this->cashRepository->getCashTransactionsByOfferIds($offerIds);

        /** @var array<int, array{from: string, to: string, approval: string, oppositeTeam: string, hasHammer: bool, items: list<array{type: string, description: string, notes: string|null, from: string, to: string}>, previewData: array{fromPids: list<int>, toPids: list<int>, fromTeamId: int, toTeamId: int, fromColor1: string, fromColor2: string, toColor1: string, toColor2: string, fromCash: array<int, int>, toCash: array<int, int>, cashStartYear: int, cashEndYear: int, seasonEndingYear: int}}> $enriched */
        $enriched = [];

        foreach ($tradeOffers as $offerId => $offer) {
            $fromTeam = $offer['from'];
            $toTeam = $offer['to'];

            $fromTeamData = $teamLookup[$fromTeam] ?? ['teamid' => 0, 'color1' => '000000', 'color2' => 'ffffff'];
            $toTeamData = $teamLookup[$toTeam] ?? ['teamid' => 0, 'color1' => '000000', 'color2' => 'ffffff'];

            // Look up cash from pre-loaded batch map
            $fromCashRow = $cashMap[$offerId . ':' . $fromTeam] ?? null;
            $toCashRow = $cashMap[$offerId . ':' . $toTeam] ?? null;

            $fromCash = [];
            $toCash = [];
            for ($y = 1; $y <= 6; $y++) {
                $fromCash[$y] = ($fromCashRow !== null && $fromCashRow["salary_yr{$y}"] !== null) ? $fromCashRow["salary_yr{$y}"] : 0;
                $toCash[$y] = ($toCashRow !== null && $toCashRow["salary_yr{$y}"] !== null) ? $toCashRow["salary_yr{$y}"] : 0;
            }

            $offer['previewData'] = [
                'fromPids' => $offer['previewData']['fromPids'],
                'toPids' => $offer['previewData']['toPids'],
                'fromTeamId' => $fromTeamData['teamid'],
                'toTeamId' => $toTeamData['teamid'],
                'fromColor1' => $fromTeamData['color1'],
                'fromColor2' => $fromTeamData['color2'],
                'toColor1' => $toTeamData['color1'],
                'toColor2' => $toTeamData['color2'],
                'fromCash' => $fromCash,
                'toCash' => $toCash,
                'cashStartYear' => $cashStartYear,
                'cashEndYear' => 6,
                'seasonEndingYear' => $season->endingYear,
            ];

            $enriched[$offerId] = $offer;
        }

        return $enriched;
    }

    /**
     * Whether the user's team is the sending or receiving side of the row
     *
     * @param TradeInfoRow $row
     */
    private function isInvolved(array $row, string $userTeam): bool
    {
        return $row['trade_from'] === $userTeam || $row['trade_to'] === $userTeam;
    }

    /**
     * Collect de-duplicated batch-preload ids from rows that involve the user team
     *
     * @param list<TradeInfoRow> $rows
     * @param string|null $userTeam Null takes every row
     * @return array{players: list<int>, picks: list<int>, offers: list<int>}
     */
    private function collectBatchIds(array $rows, ?string $userTeam): array
    {
        $playerIds = [];
        $pickIds = [];
        $offerIds = [];
        foreach ($rows as $row) {
            if ($userTeam !== null && !$this->isInvolved($row, $userTeam)) {
                continue;
            }
            if ($row['itemtype'] === TradeItemType::Player->value) {
                $playerIds[] = $row['itemid'];
            } elseif ($row['itemtype'] === TradeItemType::DraftPick->value) {
                $pickIds[] = $row['itemid'];
            } elseif ($row['itemtype'] === TradeItemType::Cash->value) {
                $offerIds[] = $row['tradeofferid'];
            }
        }

        return [
            'players' => array_values(array_unique($playerIds)),
            'picks' => array_values(array_unique($pickIds)),
            'offers' => array_values(array_unique($offerIds)),
        ];
    }

    /**
     * The other party on a trade row, seen from $team.
     *
     * The offer grouper and the reject notice both use this rule.
     */
    public static function oppositeTeam(string $from, string $to, string $team): string
    {
        return ($from === $team) ? $to : $from;
    }

    /**
     * Build the header of a new offer group from its first involved row
     *
     * The `@return` shape must keep `previewData`; dropping it makes PHPStan report `return.type`.
     *
     * @param TradeInfoRow $row
     * @return array{from: string, to: string, approval: string, oppositeTeam: string, hasHammer: bool, items: list<array{type: string, description: string, notes: string|null, from: string, to: string}>, previewData: array{fromPids: list<int>, toPids: list<int>}}
     */
    private function openGroup(array $row, string $userTeam): array
    {
        $from = $row['trade_from'];
        $to = $row['trade_to'];
        $approval = $row['approval'];

        return [
            'from' => $from,
            'to' => $to,
            'approval' => $approval,
            'oppositeTeam' => self::oppositeTeam($from, $to, $userTeam),
            'hasHammer' => ($approval === $userTeam || TestApproval::isHonored($approval)),
            'items' => [],
            'previewData' => ['fromPids' => [], 'toPids' => []],
        ];
    }

    /**
     * Resolve a non-cash trade item from pre-loaded maps
     *
     * @param array<int, PlayerRow> $playersMap
     * @param array<int, DraftPickRow> $picksMap
     * @return array{type: string, description: string, notes: string|null, from: string, to: string}
     */
    private function resolveTradeItemFromMaps(int $itemId, string $itemType, string $from, string $to, array $playersMap, array $picksMap): array
    {
        if ($itemType === TradeItemType::DraftPick->value) {
            $pick = $picksMap[$itemId] ?? null;
            $notes = null;

            if ($pick !== null) {
                $notes = $pick['notes'] ?? null;
                if ($notes === '') {
                    $notes = null;
                }
                $description = "The {$from} send the {$pick['teampick']} {$pick['year']} Round {$pick['round']} draft pick to the {$to}.";
            } else {
                // The offseason rollover archives a drafted pick; accepting this offer will fail.
                $description = "The {$from} send a draft pick to the {$to} that is no longer available. This trade cannot be accepted.";
            }

            return ['type' => 'pick', 'description' => $description, 'notes' => $notes, 'from' => $from, 'to' => $to];
        }

        // itemtype === Player
        $player = $playersMap[$itemId] ?? null;
        $description = '';

        if ($player !== null) {
            $description = "The {$from} send {$player['pos']} {$player['name']} to the {$to}.";
        }

        return ['type' => 'player', 'description' => $description, 'notes' => null, 'from' => $from, 'to' => $to];
    }

    /**
     * Resolve cash items from a pre-loaded cash map
     *
     * @param array<string, TradeCashRow> $cashMap Keyed by "{offerId}:{sending_team}"
     * @return list<array{type: string, description: string, notes: string|null, from: string, to: string}>
     */
    private function resolveCashItemsFromMap(string $from, string $to, int $offerId, int $seasonEndingYear, array $cashMap): array
    {
        $cashDetails = $cashMap[$offerId . ':' . $from] ?? null;
        $items = [];

        if ($cashDetails !== null) {
            for ($y = 1; $y <= 6; $y++) {
                $cyKey = "salary_yr{$y}";
                $amount = $cashDetails[$cyKey];
                if ($amount === null || $amount <= 0) {
                    continue;
                }

                $startYear = $seasonEndingYear - 2 + $y;
                $endYear = $seasonEndingYear - 1 + $y;
                $yearLabel = "{$startYear}-{$endYear}";

                $items[] = [
                    'type' => 'cash',
                    'description' => "The {$from} send {$amount} in cash to the {$to} for {$yearLabel}.",
                    'notes' => null,
                    'from' => $from,
                    'to' => $to,
                ];
            }
        }

        return $items;
    }
}
