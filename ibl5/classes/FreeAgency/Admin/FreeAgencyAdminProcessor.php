<?php

declare(strict_types=1);

namespace FreeAgency\Admin;

use FreeAgency\Admin\Contracts\FreeAgencyAdminProcessorInterface;
use FreeAgency\Admin\Contracts\FreeAgencyAdminRepositoryInterface;
use FreeAgency\Contracts\FreeAgencyDiscordDispatcherInterface;
use FreeAgency\DayAlreadyProcessedException;
use FreeAgency\FreeAgencyDiscordDispatcher;
use FreeAgency\OfferType;
use Player\Player;
use Team\Team;
use Trading\TradingService;

/**
 * Processes admin free agency operations
 *
 * Handles the administrative workflow for processing free agency day results.
 * Database operations are delegated to FreeAgencyAdminRepository.
 *
 * @see FreeAgencyAdminProcessorInterface
 *
 * @phpstan-import-type OfferRow from FreeAgencyAdminRepositoryInterface
 * @phpstan-import-type DemandRow from FreeAgencyAdminRepositoryInterface
 * @phpstan-type DayState array{
 *     signings: list<array{
 *         playerName: string,
 *         playerId: int,
 *         teamName: string,
 *         teamId: int,
 *         offers: array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int},
 *         offerYears: int,
 *         offerTotal: float|int,
 *         usedMle: bool,
 *         usedLle: bool
 *     }>,
 *     rejections: list<array{playerName: string, reason: string}>,
 *     autoRejections: list<array{
 *         playerName: string,
 *         teamName: string,
 *         offers: array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int},
 *         reason: string
 *     }>,
 *     allOffers: list<array{
 *         playerName: string,
 *         teamName: string,
 *         offers: array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int},
 *         birdYears: int,
 *         mle: int,
 *         lle: int,
 *         random: int,
 *         perceivedValue: float
 *     }>,
 *     newsHomeText: string,
 *     newsBodyText: string,
 *     discordText: string,
 *     processedPlayers: array<string, true>,
 *     pendingHeader: string,
 *     pendingAcceptanceLine: string,
 *     pendingOfferLines: array<int, array{teamName: string, line: string}>
 * }
 */
class FreeAgencyAdminProcessor implements FreeAgencyAdminProcessorInterface
{
    private FreeAgencyAdminRepositoryInterface $repository;
    private \mysqli $db;

    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('audit').
     */
    private \Psr\Log\LoggerInterface $logger;

    private FreeAgencyDiscordDispatcherInterface $discordDispatcher;

    /** Dedicated channel for Discord delivery failures, separate from the audit log. */
    private \Psr\Log\LoggerInterface $discordLogger;

    private readonly \League\LeagueContext $leagueContext;

    public function __construct(
        FreeAgencyAdminRepositoryInterface $repository,
        \mysqli $db,
        ?\Psr\Log\LoggerInterface $logger = null,
        ?FreeAgencyDiscordDispatcherInterface $discordDispatcher = null,
        ?\League\LeagueContext $leagueContext = null
    ) {
        $this->leagueContext = $leagueContext ?? new \League\LeagueContext();
        $this->repository = $repository;
        $this->db = $db;
        $this->logger = $logger ?? \Logging\LoggerFactory::getChannel('audit');
        $this->discordDispatcher = $discordDispatcher ?? new FreeAgencyDiscordDispatcher();
        $this->discordLogger = \Logging\LoggerFactory::getChannel('discord');
    }

    /**
     * @see FreeAgencyAdminProcessorInterface::processDay()
     */
    public function processDay(int $day): array
    {
        // Get all offers with bird years, ordered by player then perceived value
        $offers = $this->repository->getAllOffersWithBirdYears();

        $state = self::newDayState();

        $demandsMap = $this->loadDemandsForOffers($offers);

        foreach ($offers as $row) {
            /** @var OfferRow $row */
            $this->processOffer($row, $demandsMap, $day, $state);
        }

        return $this->finishDay($state, $day);
    }

    /**
     * Pre-load all demands in a single batch query to avoid N+1.
     *
     * @param list<OfferRow> $offers
     * @return array<int, DemandRow>
     */
    private function loadDemandsForOffers(array $offers): array
    {
        $playerIds = array_values(array_unique(array_map(
            static fn (array $row): int => $row['pid'],
            $offers
        )));

        return $this->repository->getPlayerDemandsBatch($playerIds);
    }

    /**
     * @param OfferRow $row
     * @return array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int}
     */
    private static function offerAmounts(array $row): array
    {
        return [
            'offer1' => $row['offer1'],
            'offer2' => $row['offer2'],
            'offer3' => $row['offer3'],
            'offer4' => $row['offer4'],
            'offer5' => $row['offer5'],
            'offer6' => $row['offer6'],
        ];
    }

    /**
     * @return DayState
     */
    private static function newDayState(): array
    {
        return [
            'signings' => [],
            'rejections' => [],
            'autoRejections' => [],
            'allOffers' => [],
            'newsHomeText' => '',
            'newsBodyText' => '',
            'discordText' => '',
            'processedPlayers' => [],
            'pendingHeader' => '',
            'pendingAcceptanceLine' => '',
            'pendingOfferLines' => [],
        ];
    }

    /**
     * Record one offer: store it for display, auto-reject it, or hand it to the
     * first-offer or extra-offer step.
     *
     * @param OfferRow $row
     * @param array<int, DemandRow> $demandsMap
     * @param DayState $state
     * @param-out DayState $state
     */
    private function processOffer(array $row, array $demandsMap, int $day, array &$state): void
    {
        $playerName = $row['name'];
        $playerId = $row['pid'];
        $offeringTeamName = $row['team'];
        $perceivedValue = $row['perceivedvalue'];
        $amounts = self::offerAmounts($row);

        $offer1 = $row['offer1'];
        $offer2 = $row['offer2'];
        $offer3 = $row['offer3'];
        $offer4 = $row['offer4'];
        $offer5 = $row['offer5'];
        $offer6 = $row['offer6'];

        $birdYears = $row['bird'];
        $mle = $row['mle'];
        $lle = $row['lle'];
        $random = $row['random'];

        // Calculate offer years and total
        $offerYears = OfferType::calculateYears([
            'offer1' => $offer1, 'offer2' => $offer2, 'offer3' => $offer3,
            'offer4' => $offer4, 'offer5' => $offer5, 'offer6' => $offer6,
        ]);
        $offerTotal = ($offer1 + $offer2 + $offer3 + $offer4 + $offer5 + $offer6) / 100;

        // Store all offers for display
        $state['allOffers'][] = [
            'playerName' => $playerName,
            'teamName' => $offeringTeamName,
            'offers' => $amounts,
            'birdYears' => $birdYears,
            'mle' => $mle,
            'lle' => $lle,
            'random' => $random,
            'perceivedValue' => $perceivedValue,
        ];

        // Build extended news text for all offers
        $state['newsBodyText'] .= "The {$offeringTeamName} offered {$playerName} a {$offerYears}-year deal worth a total of {$offerTotal} million dollars.\n";

        // Get demands for this player (from pre-loaded batch)
        $demands = $this->calculateDemandValue($demandsMap[$playerId] ?? null, $day);

        // Check if offer is auto-rejected (under half of demands)
        if ($perceivedValue <= $demands / 2) {
            $state['autoRejections'][] = [
                'playerName' => $playerName,
                'teamName' => $offeringTeamName,
                'offers' => $amounts,
                'reason' => 'Offer under half of player demands',
            ];
            return;
        }

        // Only process first (highest value) offer per player
        if (!isset($state['processedPlayers'][$playerName])) {
            $this->processFirstOfferForPlayer($row, $offerYears, $offerTotal, $demands, $state);
        } else {
            $this->bufferExtraOffer($row, $state);
        }
    }

    /**
     * Handle a player's first (highest value) offer: flush the previous player's
     * buffered lines, then accept or reject.
     *
     * @param OfferRow $row
     * @param DayState $state
     * @param-out DayState $state
     */
    private function processFirstOfferForPlayer(array $row, int $offerYears, int|float $offerTotal, float $demands, array &$state): void
    {
        $playerName = $row['name'];
        $playerId = $row['pid'];
        $offeringTeamName = $row['team'];
        $perceivedValue = $row['perceivedvalue'];

        // Flush previous player's buffered offer lines (sorted by team name)
        $state['discordText'] .= $this->flushPlayerOfferLines($state['pendingHeader'], $state['pendingOfferLines'], $state['pendingAcceptanceLine']);
        $state['pendingOfferLines'] = [];

        $state['processedPlayers'][$playerName] = true;

        // Get team info for IDs
        $offeringTeam = Team::initialize($this->db, $offeringTeamName);
        $player = Player::withPlayerID($this->db, $playerId);
        $playerTeam = Team::initialize($this->db, $player->getTeamName() ?? '');

        // Buffer Discord header
        $state['pendingHeader'] = "**" . strtoupper("{$playerName}, {$playerTeam->city} {$player->getTeamName()}") . "**" . TradingService::spacedMention((string) ($playerTeam->discord_id ?? '')) . "\n";

        $offeringTeamDiscordId = (string) ($offeringTeam->discord_id ?? '');
        $state['pendingOfferLines'][] = [
            'teamName' => $offeringTeamName,
            'line' => $this->buildOfferLine($offeringTeamName, $row['offer1'], $row['offer2'], $row['offer3'], $row['offer4'], $row['offer5'], $row['offer6'], $offeringTeamDiscordId),
        ];

        if ($perceivedValue > $demands) {
            // Offer accepted
            $state['signings'][] = [
                'playerName' => $playerName,
                'playerId' => $playerId,
                'teamName' => $offeringTeamName,
                'teamId' => $offeringTeam->teamid,
                'offers' => self::offerAmounts($row),
                'offerYears' => $offerYears,
                'offerTotal' => $offerTotal,
                'usedMle' => $row['mle'] === 1,
                'usedLle' => $row['lle'] === 1,
            ];

            $outcomeText = "{$playerName} accepts the {$offeringTeamName} offer of a {$offerYears}-year deal worth a total of {$offerTotal} million dollars.";
            $state['newsHomeText'] .= $outcomeText . "\n";
            $state['pendingAcceptanceLine'] = $outcomeText . TradingService::spacedMention($offeringTeamDiscordId) . "\n\n";
        } else {
            // Offer rejected
            $state['rejections'][] = [
                'playerName' => $playerName,
                'reason' => 'Best offer did not meet player demands',
            ];
            $state['pendingAcceptanceLine'] = "**REJECTED**\n\n";
        }
    }

    /**
     * Additional offer for an already-processed player: buffer it for sorting.
     *
     * @param OfferRow $row
     * @param DayState $state
     * @param-out DayState $state
     */
    private function bufferExtraOffer(array $row, array &$state): void
    {
        $offeringTeamName = $row['team'];

        $offeringTeam = Team::initialize($this->db, $offeringTeamName);
        $offeringTeamDiscordId = (string) ($offeringTeam->discord_id ?? '');
        $state['pendingOfferLines'][] = [
            'teamName' => $offeringTeamName,
            'line' => $this->buildOfferLine($offeringTeamName, $row['offer1'], $row['offer2'], $row['offer3'], $row['offer4'], $row['offer5'], $row['offer6'], $offeringTeamDiscordId),
        ];
    }

    /**
     * Flush the last player's buffered offer lines and assemble the day result.
     * The day-processed marker is read last, after every Team/Player lookup.
     *
     * @param DayState $state
     * @return array{
     *     signings: list<array{
     *         playerName: string,
     *         playerId: int,
     *         teamName: string,
     *         teamId: int,
     *         offers: array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int},
     *         offerYears: int,
     *         offerTotal: float,
     *         usedMle: bool,
     *         usedLle: bool
     *     }>,
     *     rejections: list<array{
     *         playerName: string,
     *         reason: string
     *     }>,
     *     autoRejections: list<array{
     *         playerName: string,
     *         teamName: string,
     *         offers: array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int},
     *         reason: string
     *     }>,
     *     allOffers: list<array{
     *         playerName: string,
     *         teamName: string,
     *         offers: array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int},
     *         birdYears: int,
     *         mle: int,
     *         lle: int,
     *         random: int,
     *         perceivedValue: float
     *     }>,
     *     newsHomeText: string,
     *     newsBodyText: string,
     *     discordText: string,
     *     processed_at: ?string
     * }
     */
    private function finishDay(array $state, int $day): array
    {
        $state['discordText'] .= $this->flushPlayerOfferLines(
            $state['pendingHeader'],
            $state['pendingOfferLines'],
            $state['pendingAcceptanceLine']
        );

        return [
            'signings' => $state['signings'],
            'rejections' => $state['rejections'],
            'autoRejections' => $state['autoRejections'],
            'allOffers' => $state['allOffers'],
            'newsHomeText' => $state['newsHomeText'],
            'newsBodyText' => $state['newsBodyText'],
            'discordText' => $state['discordText'],
            'processed_at' => $this->repository->getDayProcessedMarker($day),
        ];
    }

    /**
     * @see FreeAgencyAdminProcessorInterface::executeSignings()
     */
    public function executeSignings(
        int $day,
        array $signings,
        string $newsTitle,
        string $newsHomeText,
        string $newsBodyText
    ): array {
        // backlog#2688: free agency is IBL-only, and the day marker is scoped by league, so an
        // Olympics-context run would not see that the IBL day was already executed.
        if ($this->leagueContext->isOlympics()) {
            return self::result(false, 0, 0, 'Free agency signings are not available in the Olympics.');
        }

        if ($signings === []) {
            return self::result(false, 0, 0, 'No operations were executed.');
        }

        try {
            $counts = $this->repository->executeSigningsTransactionally(
                $day,
                $signings,
                $newsTitle,
                $newsHomeText,
                $newsBodyText
            );
        } catch (DayAlreadyProcessedException $e) {
            $this->logger->warning('fa_signings_blocked_already_processed', [
                'action' => 'fa_signings_blocked_already_processed',
                'day' => $day,
                'signings_submitted' => count($signings),
            ]);

            return self::result(false, 0, 0, "Day {$day} has already been processed. Re-running it is blocked.");
        }

        $successCount = $counts['successCount'];
        $errorCount = $counts['errorCount'];
        $newsSid = $counts['newsSid'];

        $this->logger->info('fa_signings_executed', [
            'action' => 'fa_signings_executed',
            'day' => $day,
            'success_count' => $successCount,
            'error_count' => $errorCount,
        ]);

        if ($errorCount === 0 && $successCount > 0) {
            $message = "Successfully executed {$successCount} operations. Free agents have been assigned to teams.";

            if ($newsSid > 0) {
                $message .= $this->postSigningsToDiscord($day, $newsSid, $newsHomeText);
            }

            return self::result(true, $successCount, $errorCount, $message);
        }

        return self::result(
            false,
            $successCount,
            $errorCount,
            "Completed with errors: {$successCount} operations succeeded, {$errorCount} operations failed."
        );
    }

    /**
     * Post the signings story to #free-agency, one chunk per Discord message.
     *
     * A delivery failure is logged to the discord channel and never propagates.
     * An exception from buildDiscordChunks() is not caught and propagates as before.
     *
     * @return string Suffix for the operator message; '' when every chunk was delivered
     */
    private function postSigningsToDiscord(int $day, int $newsSid, string $newsHomeText): string
    {
        $chunks = $this->buildDiscordChunks($newsHomeText, $newsSid);
        $totalChunks = count($chunks);
        $deliveredChunks = 0;

        try {
            foreach ($chunks as $chunk) {
                $this->discordDispatcher->dispatch($chunk);
                $deliveredChunks++;
            }
        } catch (\Throwable $e) {
            $this->discordLogger->error('fa_signings_discord_post_failed', [
                'action' => 'fa_signings_discord_post_failed',
                'day' => $day,
                'news_sid' => $newsSid,
                'delivered_chunks' => $deliveredChunks,
                'total_chunks' => $totalChunks,
                'error' => $e->getMessage(),
            ]);
            // Parts already delivered are visible to the whole league, so the
            // operator must be told where to resume — reposting the whole story
            // would duplicate everything up to the failure point.
            return $deliveredChunks === 0
                ? ' (Discord post to #free-agency failed — nothing was posted; post manually.)'
                : " (Discord post to #free-agency failed after {$deliveredChunks} of {$totalChunks}"
                    . " parts — parts 1-{$deliveredChunks} are already in the channel; post manually"
                    . ' from part ' . ($deliveredChunks + 1) . '.)';
        }

        return '';
    }

    /**
     * @return array{success: bool, successCount: int, errorCount: int, message: string}
     */
    private static function result(bool $success, int $successCount, int $errorCount, string $message): array
    {
        return [
            'success' => $success,
            'successCount' => $successCount,
            'errorCount' => $errorCount,
            'message' => $message,
        ];
    }

    /**
     * @see FreeAgencyAdminProcessorInterface::clearOffers()
     */
    public function clearOffers(): array
    {
        // backlog#2688: free agency is IBL-only. Never clear IBL offers from the Olympics.
        if ($this->leagueContext->isOlympics()) {
            return [
                'success' => false,
                'message' => 'Free agency offers cannot be cleared in the Olympics.',
            ];
        }

        $this->repository->clearAllOffers();

        $this->logger->info('fa_offers_cleared', [
            'action' => 'fa_offers_cleared',
        ]);

        return [
            'success' => true,
            'message' => 'Successfully cleared all free agency offers from the database.',
        ];
    }

    /**
     * Calculate day-adjusted demand value from pre-loaded demand data
     *
     * @param array{dem1: int, dem2: int, dem3: int, dem4: int, dem5: int, dem6: int}|null $demRow
     */
    private function calculateDemandValue(?array $demRow, int $day): float
    {
        if ($demRow === null) {
            return 0.0;
        }

        $demYears = OfferType::calculateYears([
            'offer1' => $demRow['dem1'], 'offer2' => $demRow['dem2'], 'offer3' => $demRow['dem3'],
            'offer4' => $demRow['dem4'], 'offer5' => $demRow['dem5'], 'offer6' => $demRow['dem6'],
        ]);

        // Calculate demands with day adjustment (demands decrease as days progress)
        $totalDemand = $demRow['dem1'] + $demRow['dem2'] + $demRow['dem3']
                     + $demRow['dem4'] + $demRow['dem5'] + $demRow['dem6'];
        return ($totalDemand / $demYears) * ((11 - $day) / 10);
    }

    private const DISCORD_MESSAGE_LIMIT = 2000;

    /**
     * Split the signings summary into Discord-sized messages.
     *
     * @return list<string> Each entry is at most self::DISCORD_MESSAGE_LIMIT characters.
     */
    private function buildDiscordChunks(string $text, int $newsSid): array
    {
        $normalized = str_replace(["\r\n", "\r"], "\n", $text);
        $normalized = str_replace('<br>', "\n", $normalized);
        $normalized = (string) preg_replace('/\n{2,}/', "\n", $normalized);
        $normalized = trim($normalized);

        if ($normalized === '') {
            return [];
        }

        $lines = [];
        foreach (explode("\n", $normalized) as $line) {
            if (mb_strlen($line) > self::DISCORD_MESSAGE_LIMIT) {
                foreach (mb_str_split($line, self::DISCORD_MESSAGE_LIMIT) as $piece) {
                    $lines[] = $piece;
                }
                continue;
            }
            $lines[] = $line;
        }

        $chunks = [];
        $current = '';
        foreach ($lines as $line) {
            $candidate = $current === '' ? $line : $current . "\n" . $line;
            if (mb_strlen($candidate) > self::DISCORD_MESSAGE_LIMIT) {
                $chunks[] = $current;
                $current = $line;
                continue;
            }
            $current = $candidate;
        }
        $chunks[] = $current;

        $link = 'https://iblhoops.net/ibl5/modules.php?name=News&file=article&sid=' . $newsSid;
        $lastIndex = count($chunks) - 1;
        if (mb_strlen($chunks[$lastIndex]) + mb_strlen($link) + 1 <= self::DISCORD_MESSAGE_LIMIT) {
            $chunks[$lastIndex] .= "\n" . $link;
        } else {
            $chunks[] = $link;
        }

        return $chunks;
    }

    /**
     * Flush buffered offer lines for a player, sorted by team name.
     *
     * @param array<int, array{teamName: string, line: string}> $offerLines
     */
    private function flushPlayerOfferLines(string $header, array $offerLines, string $acceptanceLine): string
    {
        if ($header === '') {
            return '';
        }

        usort($offerLines, static fn (array $a, array $b): int => strcasecmp($a['teamName'], $b['teamName']));

        $text = $header;
        foreach ($offerLines as $entry) {
            $text .= $entry['line'];
        }
        $text .= $acceptanceLine;

        return $text;
    }

    /**
     * Build offer line for Discord text
     */
    private function buildOfferLine(
        string $teamName,
        int $offer1,
        int $offer2,
        int $offer3,
        int $offer4,
        int $offer5,
        int $offer6,
        string $discordId
    ): string {
        $line = "{$teamName} - {$offer1}";
        if ($offer2 !== 0) {
            $line .= "/{$offer2}";
        }
        if ($offer3 !== 0) {
            $line .= "/{$offer3}";
        }
        if ($offer4 !== 0) {
            $line .= "/{$offer4}";
        }
        if ($offer5 !== 0) {
            $line .= "/{$offer5}";
        }
        if ($offer6 !== 0) {
            $line .= "/{$offer6}";
        }
        $line .= TradingService::spacedMention($discordId) . "\n";
        return $line;
    }
}
