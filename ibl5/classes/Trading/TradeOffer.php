<?php

declare(strict_types=1);

namespace Trading;

use Trading\Contracts\TradeOfferInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Trading\Contracts\BuyoutLedgerRepositoryInterface;
use Trading\Contracts\TradeCapCalculatorInterface;
use Repositories\Contracts\SalaryCapRepositoryInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Discord\Discord;

/**
 * TradeOffer - Creates and manages trade offers
 *
 * Handles the creation of trade offers, validation of trade terms,
 * and notification of trade proposals to receiving teams.
 *
 * @see TradeOfferInterface
 *
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 * @phpstan-import-type DraftPickRow from \Trading\Contracts\TradeAssetRepositoryInterface
 *
 * @phpstan-type TradeFormData array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, check: array<int, string|null>, index: array<int, string>, type: array<int, string>, contract: array<int, string>, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>}
 */
class TradeOffer implements TradeOfferInterface
{
    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('trade').
     */
    protected \Psr\Log\LoggerInterface $logger;

    /** What the sender sees when any part of the offer fails to save. */
    public const SAVE_FAILED_ERROR = 'Your trade offer was not sent because it could not be saved. Your selections are still on the form, so please try again.';

    /** What the sender sees when the offer has no player, pick or cash on either side. */
    public const EMPTY_OFFER_ERROR = 'Your trade offer was not sent because it is empty. Add at least one player, draft pick or cash amount, then try again.';

    /** What the sender sees when a checked row does not name a real player or draft pick. */
    public const MISSING_ASSET_ERROR = "Your trade offer was not sent because one of the checked items is not a real player or draft pick.\nCheck your players and picks, then send the offer again.";

    /** What the sender sees when a checked row is not on the team that would send it. */
    public const UNOWNED_ASSET_ERROR = "Your trade offer was not sent because one of the checked items no longer belongs to the team sending it, or the player is on waivers or has retired.\nCheck your players and picks, then send the offer again.";

    /** Shown when the same player or draft pick is checked twice for one team. */
    public const REPEATED_ASSET_ERROR = "Your trade offer was not sent because the same player or draft pick is checked more than once.\nCheck your players and picks, then send the offer again.";

    protected \mysqli $db;
    protected TradeOfferRepositoryInterface $offerRepository;
    protected TradeAssetRepositoryInterface $assetRepository;
    protected TradeCashRepositoryInterface $cashRepository;
    protected BuyoutLedgerRepositoryInterface $cashConsiderationRepository;
    protected TeamIdentityRepositoryInterface $commonRepository;
    protected Season $season;
    protected CashTransactionHandler $cashHandler;
    protected TradeValidator $validator;
    protected ?TradeCapCalculatorInterface $tradeCapCalculator = null;
    /** Required unless a calculator is injected. */
    protected ?SalaryCapRepositoryInterface $salaryCapRepository = null;
    /** Null only in test doubles that skip the constructor. */
    protected ?TradeOfferTransaction $offerTransaction = null;
    protected ?Discord $discord;

    public function __construct(
        \mysqli $db,
        TeamIdentityRepositoryInterface $commonRepository,
        ?TradeOfferRepositoryInterface $offerRepository = null,
        ?TradeAssetRepositoryInterface $assetRepository = null,
        ?TradeCashRepositoryInterface $cashRepository = null,
        ?BuyoutLedgerRepositoryInterface $cashConsiderationRepository = null,
        ?Season $season = null,
        ?TradeValidator $validator = null,
        ?\Psr\Log\LoggerInterface $logger = null,
        ?TradeCapCalculatorInterface $tradeCapCalculator = null,
        ?SalaryCapRepositoryInterface $salaryCapRepository = null
    ) {
        $this->db = $db;
        $this->offerTransaction = new TradeOfferTransaction($db);
        $this->commonRepository = $commonRepository;
        $this->offerRepository = $offerRepository ?? new TradeOfferRepository($db);
        $this->assetRepository = $assetRepository ?? new TradeAssetRepository($db);
        $this->cashRepository = $cashRepository ?? new TradeCashRepository($db);
        $this->cashConsiderationRepository = $cashConsiderationRepository ?? new BuyoutLedgerRepository($db);
        $this->season = $season ?? \Season\SharedSeason::get($db);
        $this->cashHandler = new CashTransactionHandler($db, $this->commonRepository, $this->cashConsiderationRepository, $this->cashRepository);
        $this->validator = $validator ?? new TradeValidator($db);
        $this->logger = $logger ?? \Logging\LoggerFactory::getChannel('trade');
        $this->tradeCapCalculator = $tradeCapCalculator;
        $this->salaryCapRepository = $salaryCapRepository;

        // Initialize Discord with error handling (may fail if column doesn't exist)
        try {
            $this->discord = new Discord($this->commonRepository);
        } catch (\Exception $e) {
            // Discord unavailable - will skip notifications
            $this->logger->warning('Discord initialization failed in TradeOffer', ['error' => $e->getMessage()]);
            $this->discord = null;
        }
    }

    /**
     * @see TradeOfferInterface::createTradeOffer()
     *
     * @param TradeFormData $tradeData
     * @return array{success: bool, error?: string, errors?: array<string>, capData?: array{valid: bool, errors: array<string>, userPostTradeCapTotal: int, partnerPostTradeCapTotal: int}, tradeText?: string, tradeOfferId?: int}
     */
    public function createTradeOffer(array $tradeData): array
    {
        // Validate cash amounts
        $cashValidation = $this->validator->validateMinimumCashAmounts(
            $tradeData['userSendsCash'], 
            $tradeData['partnerSendsCash']
        );
        
        if (!$cashValidation->isValid()) {
            return ['success' => false, 'error' => $cashValidation->getError() ?? 'Cash validation failed'];
        }

        // Calculate and validate salary caps
        $capData = $this->calculateSalaryCapData($tradeData);
        $capValidation = $this->validator->validateSalaryCaps($capData);
        
        if (!$capValidation->isValid()) {
            $totals = $capValidation->getContext();
            $capErrors = $capValidation->getErrorMessages();
            return [
                'success' => false,
                'errors' => $capErrors,
                'capData' => [
                    'valid' => false,
                    'errors' => $capErrors,
                    'userPostTradeCapTotal' => $totals['userPostTradeCapTotal'],
                    'partnerPostTradeCapTotal' => $totals['partnerPostTradeCapTotal'],
                ],
            ];
        }

        // Count players being sent by each side
        $userPlayersSent = 0;
        $partnerPlayersSent = 0;
        $switchCounter = $tradeData['switchCounter'];
        $fieldsCounter = $tradeData['fieldsCounter'];

        for ($i = 0; $i < $switchCounter; $i++) {
            if (($tradeData['check'][$i] ?? null) === 'on' && ($tradeData['type'][$i] ?? '') === '1') {
                $userPlayersSent++;
            }
        }

        for ($i = $switchCounter; $i < $fieldsCounter; $i++) {
            if (($tradeData['check'][$i] ?? null) === 'on' && ($tradeData['type'][$i] ?? '') === '1') {
                $partnerPlayersSent++;
            }
        }

        // Validate roster limits (resolve team IDs for the teamid-based query)
        $userTeamId = $this->commonRepository->getTidFromTeamname($tradeData['offeringTeam']) ?? 0;
        $partnerTeamId = $this->commonRepository->getTidFromTeamname($tradeData['listeningTeam']) ?? 0;

        $rosterValidation = $this->validator->validateRosterLimits(
            $userTeamId,
            $partnerTeamId,
            $userPlayersSent,
            $partnerPlayersSent
        );

        if (!$rosterValidation->isValid()) {
            return [
                'success' => false,
                'errors' => $rosterValidation->getErrors(),
            ];
        }

        if (!$this->hasSomethingToSave($tradeData)) {
            return ['success' => false, 'error' => self::EMPTY_OFFER_ERROR];
        }

        if (!$this->everyCheckedRowIsARealAsset($tradeData)) {
            return ['success' => false, 'error' => self::MISSING_ASSET_ERROR];
        }

        if (!$this->everyCheckedRowBelongsToItsSender($tradeData, $userTeamId, $partnerTeamId)) {
            return ['success' => false, 'error' => self::UNOWNED_ASSET_ERROR];
        }

        if ($this->hasRepeatedAsset($tradeData)) {
            return ['success' => false, 'error' => self::REPEATED_ASSET_ERROR];
        }

        try {
            $result = $this->saveOffer($tradeData);
        } catch (\Exception $e) {
            $this->logger->error('Trade offer was not saved and was rolled back', [
                'offering_team' => $tradeData['offeringTeam'],
                'listening_team' => $tradeData['listeningTeam'],
                'error' => $e->getMessage(),
            ]);
            return ['success' => false, 'error' => self::SAVE_FAILED_ERROR];
        }

        // Sent after the commit, so the other GM never hears about an offer that was rolled back.
        if ($result['success']) {
            $this->sendTradeNotification($tradeData, $result['tradeText'], $result['tradeOfferId']);
        }

        return $result;
    }

    /**
     * Whether insertTradeOfferData() would save at least one item or cash row.
     *
     * @param TradeFormData $tradeData Trade data from form submission
     */
    private function hasSomethingToSave(array $tradeData): bool
    {
        if ($this->checkedRows($tradeData) !== []) {
            return true;
        }

        return $this->cashHandler->hasCashInTrade($tradeData['userSendsCash'])
            || $this->cashHandler->hasCashInTrade($tradeData['partnerSendsCash']);
    }

    /**
     * The row numbers insertTradeOfferData() saves as items.
     *
     * Reads the same rows as its two loops: a checked row counts when it sits below
     * switchCounter (offering side) or below fieldsCounter (listening side).
     *
     * @param TradeFormData $tradeData Trade data from form submission
     * @return list<int>
     */
    private function checkedRows(array $tradeData): array
    {
        $rowCount = max($tradeData['switchCounter'], $tradeData['fieldsCounter']);
        $rows = [];
        foreach ($tradeData['check'] as $row => $state) {
            if ($state === 'on' && $row >= 0 && $row < $rowCount) {
                $rows[] = $row;
            }
        }

        return $rows;
    }

    /**
     * @param TradeFormData $tradeData Trade data from form submission
     */
    private function everyCheckedRowIsARealAsset(array $tradeData): bool
    {
        foreach ($this->checkedRows($tradeData) as $row) {
            if (!$this->isRealAsset($tradeData['type'][$row] ?? '0', (int) ($tradeData['index'][$row] ?? '0'))) {
                return false;
            }
        }

        return true;
    }

    /**
     * Whether one side lists the same player or pick on two checked rows.
     *
     * The trade form never posts this. The roster count would count the player twice, and the
     * offer could never be accepted because the second move finds nothing to move.
     *
     * @param TradeFormData $tradeData Trade data from form submission
     */
    private function hasRepeatedAsset(array $tradeData): bool
    {
        $seen = [];
        foreach ($this->checkedRows($tradeData) as $row) {
            /** @infection-ignore-all Equivalent: `>=` only swaps the two side labels, and the sides stay apart. */
            $isOfferingSide = $row < $tradeData['switchCounter'];
            $type = $tradeData['type'][$row] ?? '0';
            $itemId = (int) ($tradeData['index'][$row] ?? '0');
            $key = "{$isOfferingSide}:{$type}:{$itemId}";
            if (isset($seen[$key])) {
                return true;
            }
            $seen[$key] = $row;
        }

        return false;
    }

    /**
     * Whether a posted type and id name a row in ibl_plr or ibl_draft_picks.
     *
     * The type must be exactly '0' (pick) or '1' (player). Casting it would let '01' save a
     * player that the roster count in createTradeOffer() skipped.
     */
    private function isRealAsset(string $type, int $itemId): bool
    {
        return match (TradeItemType::tryFrom($type)) {
            TradeItemType::DraftPick => $this->assetRepository->getDraftPickById($itemId) !== null,
            TradeItemType::Player => $this->assetRepository->getPlayerById($itemId) !== null,
            default => false,
        };
    }

    /**
     * Whether each checked row is an asset its own side can send.
     *
     * Applies the ownership rule TradeProcessor applies at accept. Rows split between the two
     * teams at switchCounter, as in insertTradeOfferData(). A team id of 0 means the name is
     * unknown or is the free agent pool, and neither can trade.
     *
     * @param TradeFormData $tradeData Trade data from form submission
     */
    private function everyCheckedRowBelongsToItsSender(array $tradeData, int $offeringTeamId, int $listeningTeamId): bool
    {
        $bothTeamsCanTrade = $offeringTeamId > 0 && $listeningTeamId > 0;

        foreach ($this->checkedRows($tradeData) as $row) {
            $senderTeamId = $row < $tradeData['switchCounter'] ? $offeringTeamId : $listeningTeamId;
            $type = $tradeData['type'][$row] ?? '0';
            $itemId = (int) ($tradeData['index'][$row] ?? '0');
            if (!$bothTeamsCanTrade || !$this->canSend($senderTeamId, $type, $itemId)) {
                return false;
            }
        }

        return true;
    }

    /**
     * Mirrors the conditions of the accept-time updates in TradeAssetRepository. A NULL
     * ordinal counts as active there, so it does here.
     */
    private function canSend(int $senderTeamId, string $type, int $itemId): bool
    {
        if (TradeItemType::tryFrom($type) === TradeItemType::DraftPick) {
            $pick = $this->assetRepository->getDraftPickById($itemId);

            return $pick !== null && $pick['owner_teamid'] === $senderTeamId;
        }

        $player = $this->assetRepository->getPlayerById($itemId);

        return $player !== null
            && $player['teamid'] === $senderTeamId
            && $player['retired'] === 0
            && ($player['ordinal'] === null || $player['ordinal'] <= \League\JsbConstants::WAIVERS_ORDINAL);
    }

    /**
     * Save the offer row, its items and its cash rows together, or none of them.
     *
     * @param TradeFormData $tradeData Trade data from form submission
     * @return array{success: bool, tradeText: string, tradeOfferId: int}
     */
    private function saveOffer(array $tradeData): array
    {
        $write = fn (): array => $this->insertTradeOfferData($this->generateTradeOfferId(), $tradeData);

        return $this->offerTransaction === null ? $write() : $this->offerTransaction->run($write);
    }

    /**
     * Generate a new unique trade offer ID
     *
     * Delegates to repository which uses AUTO_INCREMENT for atomic ID generation.
     *
     * @return int New trade offer ID
     */
    protected function generateTradeOfferId(): int
    {
        return $this->offerRepository->generateNextTradeOfferId();
    }

    /**
     * Calculate salary cap data for both teams
     *
     * Computes current cap totals and amounts being sent/received for both teams,
     * including existing cash transaction records and new cash considerations.
     *
     * For self-trades (same team on both sides), sent/received amounts are zeroed
     * because all players remain on the same roster.
     *
     * @param TradeFormData $tradeData Trade data from form submission
     * @return array{userCurrentSeasonCapTotal: int, partnerCurrentSeasonCapTotal: int, userCapSentToPartner: int, partnerCapSentToUser: int}
     */
    protected function calculateSalaryCapData(array $tradeData): array
    {
        // Fallback-safe: constructor-skipping test doubles never set $tradeCapCalculator,
        // so we guard with isset-safe ?? rather than accessing the typed property directly.
        return ($this->tradeCapCalculator ?? new TradeCapCalculator(
            $this->salaryCapRepository ?? throw new \LogicException('TradeOffer needs a salary cap repository or a cap calculator'),
            $this->season,
            $this->validator
        ))->calculateSalaryCapData($tradeData);
    }

    /**
     * Insert trade offer data into database
     *
     * Processes all checked items from both teams and inserts them into trade_info.
     * Handles players, picks, and cash considerations.
     *
     * @param int $tradeOfferId Trade offer ID
     * @param TradeFormData $tradeData Trade data from form submission
     * @return array{success: bool, tradeText: string, tradeOfferId: int}
     */
    protected function insertTradeOfferData(int $tradeOfferId, array $tradeData): array
    {
        $tradeText = '';
        $offeringTeamName = $tradeData['offeringTeam'];
        $listeningTeamName = $tradeData['listeningTeam'];

        // Process offering team items
        $switchCounter = $tradeData['switchCounter'];
        for ($k = 0; $k < $switchCounter; $k++) {
            if (($tradeData['check'][$k] ?? null) === "on") {
                $itemResult = $this->insertTradeItem(
                    $tradeOfferId,
                    (int) ($tradeData['index'][$k] ?? '0'),
                    (int) ($tradeData['type'][$k] ?? '0'),
                    $offeringTeamName,
                    $listeningTeamName,
                    $listeningTeamName
                );
                $tradeText .= $itemResult['tradeText'];
            }
        }

        // Process offering team cash
        if ($this->cashHandler->hasCashInTrade($tradeData['userSendsCash'])) {
            $cashResult = $this->insertCashTradeOffer(
                $tradeOfferId,
                $offeringTeamName,
                $listeningTeamName,
                $tradeData['userSendsCash'],
                $listeningTeamName  // Approval should always be the listening team
            );
            $tradeText .= $cashResult['tradeText'];
        }

        // Process receiving team items
        $fieldsCounter = $tradeData['fieldsCounter'];
        for ($k = $switchCounter; $k < $fieldsCounter; $k++) {
            if (($tradeData['check'][$k] ?? null) === "on") {
                $itemResult = $this->insertTradeItem(
                    $tradeOfferId,
                    (int) ($tradeData['index'][$k] ?? '0'),
                    (int) ($tradeData['type'][$k] ?? '0'),
                    $listeningTeamName,
                    $offeringTeamName,
                    $listeningTeamName
                );
                $tradeText .= $itemResult['tradeText'];
            }
        }

        // Process receiving team cash
        if ($this->cashHandler->hasCashInTrade($tradeData['partnerSendsCash'])) {
            $cashResult = $this->insertCashTradeOffer(
                $tradeOfferId,
                $listeningTeamName,
                $offeringTeamName,
                $tradeData['partnerSendsCash'],
                $listeningTeamName  // Approval should always be the listening team
            );
            $tradeText .= $cashResult['tradeText'];
        }

        return [
            'success' => true,
            'tradeText' => $tradeText,
            'tradeOfferId' => $tradeOfferId
        ];
    }

    /**
     * Insert a single trade item (player or pick)
     *
     * Inserts the trade item record and generates descriptive trade text.
     *
     * @param int $tradeOfferId Trade offer ID
     * @param int $itemId Item ID (player PID or pick ID)
     * @param int $assetType Asset type (0=pick, 1=player) from form data
     * @param string $offeringTeamName Offering team name
     * @param string $listeningTeamName Listening team name
     * @param string $approvalTeamName Name of team that needs to approve
     * @return array{tradeText: string}
     */
    protected function insertTradeItem(int $tradeOfferId, int $itemId, int $assetType, string $offeringTeamName, string $listeningTeamName, string $approvalTeamName): array
    {
        $itemType = TradeItemType::fromFormInt($assetType);

        // Use repository with prepared statements
        $this->offerRepository->insertTradeItem(
            $tradeOfferId,
            $itemId,
            $itemType,
            $offeringTeamName,
            $listeningTeamName,
            $approvalTeamName
        );

        if ($itemType === TradeItemType::DraftPick) {
            $tradeText = $this->getPickTradeText($itemId, $offeringTeamName, $listeningTeamName);
        } else {
            $tradeText = $this->getPlayerTradeText($itemId, $offeringTeamName, $listeningTeamName);
        }

        return ['tradeText' => $tradeText];
    }

    /**
     * Get trade text for a draft pick
     * 
     * Fetches pick details and formats a human-readable trade description.
     * 
     * @param int $pickId Pick ID
     * @param string $offeringTeamName Offering team name
     * @param string $listeningTeamName Listening team name
     * @return string Formatted trade text (e.g., "The Lakers send the Bulls 2024 Round 1 draft pick...")
     */
    protected function getPickTradeText(int $pickId, string $offeringTeamName, string $listeningTeamName): string
    {
        $pickData = $this->assetRepository->getDraftPickById($pickId);

        if ($pickData === null) {
            return '';
        }

        $pickTeam = $pickData['teampick'];
        $pickYear = $pickData['year'];
        $pickRound = $pickData['round'];
        $pickNotes = $pickData['notes'];

        $tradeText = "The $offeringTeamName send the $pickTeam $pickYear Round $pickRound draft pick to the $listeningTeamName.<br>";
        if ($pickNotes !== null) {
            $tradeText .= "<em>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;" . $pickNotes . "</em><br>";
        }

        return $tradeText;
    }

    /**
     * Get trade text for a player
     * 
     * Fetches player details and formats a human-readable trade description.
     * 
     * @param int $playerId Player ID
     * @param string $offeringTeamName Offering team name
     * @param string $listeningTeamName Listening team name
     * @return string Formatted trade text (e.g., "The Lakers send PG Michael Jordan...")
     */
    protected function getPlayerTradeText(int $playerId, string $offeringTeamName, string $listeningTeamName): string
    {
        $playerData = $this->assetRepository->getPlayerById($playerId);

        if ($playerData === null) {
            return '';
        }

        $playerName = $playerData['name'];
        $playerPosition = $playerData['pos'];

        return "The $offeringTeamName send $playerPosition $playerName to the $listeningTeamName.<br>";
    }

    /**
     * Insert cash trade offer
     *
     * Records cash consideration in trade_cash table and creates a trade_info record
     * with a composite item ID representing the cash transaction.
     *
     * @param int $tradeOfferId Trade offer ID
     * @param string $offeringTeamName Offering team name
     * @param string $listeningTeamName Listening team name
     * @param array<int, int> $cashAmounts Cash amounts indexed by year (1-6)
     * @param string $approvalTeamName Team that needs to approve (should be listening team)
     * @return array{tradeText: string}
     * @throws \RuntimeException If the cash row is not saved
     */
    protected function insertCashTradeOffer(int $tradeOfferId, string $offeringTeamName, string $listeningTeamName, array $cashAmounts, string $approvalTeamName): array
    {
        // The other GM can never accept a cash item without its cash row, so stop before writing the item.
        if (!$this->cashHandler->insertCashTradeData($tradeOfferId, $offeringTeamName, $listeningTeamName, $cashAmounts)) {
            throw new \RuntimeException('Trade cash row was not saved');
        }

        // Insert trade info record for cash
        $offeringTeamId = $this->commonRepository->getTidFromTeamname($offeringTeamName) ?? 0;
        $listeningTeamId = $this->commonRepository->getTidFromTeamname($listeningTeamName) ?? 0;

        $itemId = (int) ($offeringTeamId . '0' . $listeningTeamId . '0');

        $this->offerRepository->insertTradeItem(
            $tradeOfferId,
            $itemId,
            TradeItemType::Cash,
            $offeringTeamName,
            $listeningTeamName,
            $approvalTeamName
        );

        $tradeText = CashTransactionHandler::formatCashTradeText(
            $cashAmounts,
            $offeringTeamName,
            $listeningTeamName,
            $this->season->endingYear
        );

        return ['tradeText' => $tradeText];
    }

    /**
     * Send trade notification to receiving team
     *
     * Sends Discord DM to the listening team with trade proposal details,
     * including interactive Accept/Decline buttons when a trade offer ID is provided.
     *
     * @param TradeFormData $tradeData Trade data with offeringTeam and listeningTeam keys
     * @param string $tradeText Trade description text
     * @param int $tradeOfferId Trade offer ID for button interaction tracking
     */
    protected function sendTradeNotification(array $tradeData, string $tradeText, int $tradeOfferId): void
    {
        // Skip notification if Discord is not available
        if ($this->discord === null) {
            $this->logger->warning('Discord notification skipped: Discord class not initialized', ['trade_id' => $tradeOfferId]);
            return;
        }

        try {
            $offeringTeamName = $tradeData['offeringTeam'];
            $listeningTeamName = $tradeData['listeningTeam'];

            $receivingUserDiscordID = $this->discord->getDiscordIDFromTeamname($listeningTeamName);

            if ($receivingUserDiscordID === '' || $receivingUserDiscordID === '0') {
                $this->logger->warning('Discord notification skipped: no Discord ID for team', ['trade_id' => $tradeOfferId, 'team' => $listeningTeamName]);
                return;
            }

            $cleanTradeText = str_replace(['<br>', '&nbsp;', '<em>', '</em>'], ["\n", " ", "_", "_"], $tradeText);

            Discord::sendTradeDM($receivingUserDiscordID, $tradeOfferId, $offeringTeamName, $cleanTradeText);
        } catch (\Exception $e) {
            $this->logger->error('Discord notification failed', ['trade_id' => $tradeOfferId, 'error' => $e->getMessage()]);
        }
    }
}