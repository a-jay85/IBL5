<?php

declare(strict_types=1);

namespace FreeAgency;

use FreeAgency\Contracts\FreeAgencyCapCalculatorFactoryInterface;
use FreeAgency\Contracts\FreeAgencyEntityLoaderInterface;
use FreeAgency\Contracts\FreeAgencyMarketDemandCalculatorInterface;
use FreeAgency\Contracts\FreeAgencyProcessorInterface;
use FreeAgency\Contracts\FreeAgencyRepositoryInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Team\Team;
use Season\Season;
use Discord\Discord;
use Trading\TradingService;

/**
 * @see FreeAgencyProcessorInterface
 */
class FreeAgencyProcessor implements FreeAgencyProcessorInterface
{
    /** Out of range on purpose so FreeAgencyOfferValidator rejects it. Never saved. */
    private const UNRECOGNIZED_OFFER_TYPE = -1;

    private FreeAgencyEntityLoaderInterface $entityLoader;
    private FreeAgencyCapCalculatorFactoryInterface $capCalculatorFactory;
    private FreeAgencyMarketDemandCalculatorInterface $calculator;
    private FreeAgencyRepositoryInterface $repository;
    private Season $season;
    private TeamIdentityRepositoryInterface $commonRepo;

    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('audit').
     */
    private \Psr\Log\LoggerInterface $logger;

    public function __construct(
        \mysqli $mysqli_db,
        TeamIdentityRepositoryInterface $commonRepo,
        FreeAgencyMarketDemandCalculatorInterface $calculator,
        ?FreeAgencyRepositoryInterface $repository = null,
        ?\Psr\Log\LoggerInterface $logger = null,
        ?Season $season = null,
        ?FreeAgencyEntityLoaderInterface $entityLoader = null,
        ?FreeAgencyCapCalculatorFactoryInterface $capCalculatorFactory = null
    ) {
        $this->season = $season ?? \Season\SharedSeason::get($mysqli_db);

        $this->commonRepo = $commonRepo;
        $this->calculator = $calculator;
        $this->repository = $repository ?? new FreeAgencyRepository($mysqli_db);
        $this->entityLoader = $entityLoader ?? new FreeAgencyEntityLoader($mysqli_db);
        $this->capCalculatorFactory = $capCalculatorFactory ?? new FreeAgencyCapCalculatorFactory($mysqli_db);
        $this->logger = $logger ?? \Logging\LoggerFactory::getChannel('audit');
    }

    /**
     * @see FreeAgencyProcessorInterface::processOfferSubmission()
     */
    public function processOfferSubmission(array $postData, ?string $verifiedTeamName): array
    {
        // Acting team is the verified session team — never read from POST (IDOR fix D-07).
        // Refuse before touching any collaborator when the caller could not establish an
        // acting team (null/empty/free-agent pseudo-team). This is the authz verdict the
        // controller previously enforced via an inline redirect.
        if ($verifiedTeamName === null || $verifiedTeamName === '' || $verifiedTeamName === \League\League::FREE_AGENTS_TEAM_NAME) {
            return ['success' => false, 'type' => 'unauthorized', 'message' => 'Unable to determine your team.', 'playerID' => 0];
        }
        $teamName = $verifiedTeamName;
        $rawPlayerID = $postData['playerID'] ?? 0;
        $playerID = is_numeric($rawPlayerID) ? (int) $rawPlayerID : 0;

        // Load player object
        $player = $this->entityLoader->loadPlayer($playerID);

        // Load team object for validation
        $team = $this->entityLoader->loadTeam($teamName);

        // Check if player already signed
        if ($this->repository->isPlayerAlreadySigned($playerID)) {
            return [
                'success' => false,
                'type' => 'already_signed',
                'message' => 'This player was previously signed to a team this Free Agency period.',
                'playerID' => $playerID,
            ];
        }

        // Parse offer data (reuse team object to avoid duplicate DB query)
        $offerData = $this->parseOfferData($player, $postData, $team);

        // Create validator with team + repository for MLE/LLE checks.
        // Repository + playerID are used to enforce the "one pending MLE/LLE
        // offer at a time" rule — pending offers to the current player are
        // excluded so overwriting your own existing offer remains legal.
        $validator = new FreeAgencyOfferValidator($team, $this->repository, $playerID);

        // Validate the offer
        $validationResult = $validator->validateOffer($offerData);

        if (!$validationResult['valid']) {
            return [
                'success' => false,
                'type' => 'validation_error',
                'message' => $validationResult['error'] ?? 'Validation failed.',
                'playerID' => $playerID,
            ];
        }

        // Save the offer
        $saveResult = $this->saveOffer($team, $player, $offerData);

        if (!$saveResult) {
            return [
                'success' => false,
                'type' => 'save_error',
                'message' => 'Failed to save your offer. Please try again.',
                'playerID' => $playerID,
            ];
        }

        return [
            'success' => true,
            'type' => 'offer_success',
            'message' => 'Your offer is legal and has been saved.',
            'playerID' => $playerID,
        ];
    }

    /**
     * Parse offer data from POST array
     *
     * Reconstructs all derived values (vetmin, max, cap space) from playerID and team.
     * Only user input (offer amounts, offerType) comes from POST data.
     *
     * @param \Player\Player $player Player object
     * @param array<string, mixed> $postData POST data from offer form
     * @param Team $team Team object (provides team name and cap data)
     * @return array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int, birdYears: int, offerType: int, vetmin: int, year1Max: int, amendedCapSpaceYear1: int, nonNumericYear: int} Parsed offer data
     */
    private function parseOfferData(\Player\Player $player, array $postData, Team $team): array
    {
        // Reconstruct derived values from player object
        $birdYears = $player->getTeamName() === $team->name ? ($player->getBirdYears() ?? 0) : 0;
        $veteranMinimum = \League\ContractRules::getVeteranMinimumSalary($player->getYearsOfExperience() ?? 0);
        $maxContractYear1 = \League\ContractRules::getMaxContractSalary($player->getYearsOfExperience() ?? 0);

        // Reconstruct cap space data using provided team object
        $capCalculator = $this->capCalculatorFactory->forTeam($team, $this->season);
        $capMetrics = $capCalculator->calculateTeamCapMetrics($player->getPlayerID());

        // calculateTeamCapMetrics() already excludes this player's existing offer,
        // so softCapSpace[0] is the true available cap space for a new/replacement offer.
        /** @var array{softCapSpace: array<int, int>, hardCapSpace: array<int, int>, totalSalaries: array<int, int>, rosterSpots: array<int, int>} $capMetrics */
        $amendedCapSpaceYear1 = $capMetrics['softCapSpace'][0];

        $offerType = self::toOfferType($postData['offerType'] ?? 0);
        $nonNumericYear = 0;

        // Each branch builds the six-year ladder as a list; one destructure feeds the return shape.
        if (OfferType::isVeteranMinimum($offerType)) {
            $offers = [$veteranMinimum, 0, 0, 0, 0, 0];
        } elseif (OfferType::isLLE($offerType)) {
            $offers = [\League\ContractRules::LLE_OFFER, 0, 0, 0, 0, 0];
        } elseif (OfferType::isMLE($offerType)) {
            // getMLEOffers() yields keys 0..offerType-1; the keyed pad fills the remaining years 2..6.
            // Key 0 is always present from the ladder, so the pad starts at key 1 on purpose.
            $offers = \League\ContractRules::getMLEOffers($offerType) + [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0];
        } else {
            $rawAmounts = [
                $postData['offeryear1'] ?? 0,
                $postData['offeryear2'] ?? 0,
                $postData['offeryear3'] ?? 0,
                $postData['offeryear4'] ?? 0,
                $postData['offeryear5'] ?? 0,
                $postData['offeryear6'] ?? 0,
            ];
            foreach ($rawAmounts as $index => $raw) {
                if (self::isNonNumericAmount($raw) && $nonNumericYear === 0) {
                    $nonNumericYear = $index + 1;
                }
            }
            $offers = array_map(self::toOfferAmount(...), $rawAmounts);
        }
        [$offer1, $offer2, $offer3, $offer4, $offer5, $offer6] = $offers;

        return [
            'offer1' => $offer1,
            'offer2' => $offer2,
            'offer3' => $offer3,
            'offer4' => $offer4,
            'offer5' => $offer5,
            'offer6' => $offer6,
            'birdYears' => $birdYears,
            'offerType' => $offerType,
            'vetmin' => $veteranMinimum,
            'year1Max' => $maxContractYear1,
            'amendedCapSpaceYear1' => $amendedCapSpaceYear1,
            'nonNumericYear' => $nonNumericYear,
        ];
    }

    /**
     * Coerce one raw POST offer amount the way the custom branch always has:
     * numeric strings, floats and ints cast to int; anything else becomes 0.
     * Non-blank, non-numeric input is flagged separately by isNonNumericAmount().
     */
    private static function toOfferAmount(mixed $raw): int
    {
        return is_numeric($raw) ? (int) $raw : 0;
    }

    /**
     * True when a raw POST offer amount held letters or an array (crafted POST).
     * Blank input ('' or whitespace-only) counts as 0 and is not flagged. A missing or null
     * year never gets here, because parseOfferData() turns it into 0 first.
     */
    private static function isNonNumericAmount(mixed $raw): bool
    {
        if (is_string($raw) && trim($raw) === '') {
            return false;
        }
        return !is_numeric($raw);
    }

    /**
     * Parse the posted offer type. Ints and integer-shaped numeric strings
     * ('0'..'8' from the form, also ' 7', '+7', '07') cast to int exactly as before.
     * Other numeric input ('7.5', '7.0', '7e0') would truncate into an exception type,
     * so it maps to UNRECOGNIZED_OFFER_TYPE. Non-numeric input keeps the custom fallback.
     */
    private static function toOfferType(mixed $raw): int
    {
        if (!is_numeric($raw)) {
            return OfferType::CUSTOM;
        }
        return preg_match('/^\s*[+-]?[0-9]+\s*$/', (string) $raw) === 1 ? (int) $raw : self::UNRECOGNIZED_OFFER_TYPE;
    }

    /**
     * Save a validated offer to the database
     *
     * @param Team $team Offering team
     * @param \Player\Player $player Player object
     * @param array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int, birdYears: int, offerType: int, vetmin: int, year1Max: int, amendedCapSpaceYear1: int, nonNumericYear?: int} $offerData Offer details
     * @return bool True if saved successfully
     */
    private function saveOffer(Team $team, \Player\Player $player, array $offerData): bool
    {
        $teamName = $team->name;

        // Calculate perceived value
        $yearsInOffer = OfferType::calculateYears($offerData);
        $offerAverage = $this->calculateOfferAverage($offerData, $yearsInOffer);

        $calcResult = $this->calculator->calculatePerceivedValue(
            $offerAverage,
            $teamName,
            $player,
            $yearsInOffer
        );

        $modifier = $calcResult['modifier'];
        $random = $calcResult['random'];
        $perceivedValue = $calcResult['perceivedValue'];

        // Determine MLE/LLE flags
        $mle = OfferType::isMLE($offerData['offerType']) ? 1 : 0;
        $lle = OfferType::isLLE($offerData['offerType']) ? 1 : 0;

        $playerName = $player->getName() ?? '';

        $saved = $this->repository->saveOffer([
            'pid' => $player->getPlayerID() ?? 0,
            'teamid' => $team->teamid,
            'teamName' => $teamName,
            'playerName' => $playerName,
            'offer1' => $offerData['offer1'],
            'offer2' => $offerData['offer2'],
            'offer3' => $offerData['offer3'],
            'offer4' => $offerData['offer4'],
            'offer5' => $offerData['offer5'],
            'offer6' => $offerData['offer6'],
            'modifier' => $modifier,
            'random' => $random,
            'perceivedValue' => $perceivedValue,
            'mle' => $mle,
            'lle' => $lle,
            'offerType' => $offerData['offerType'],
        ]);

        // Post to Discord if significant offer
        if ($saved && $offerData['offer1'] > \League\ContractRules::LLE_OFFER) {
            $this->postOfferToDiscord($teamName, $player);
        }

        if ($saved) {
            $this->logger->info('fa_offer_submitted', [
                'action' => 'fa_offer_submitted',
                'player_id' => $player->getPlayerID() ?? 0,
                'player_name' => $playerName,
                'team_name' => $teamName,
                'offer1' => $offerData['offer1'],
                'offer_type' => $offerData['offerType'],
            ]);
        }

        return $saved;
    }

    /**
     * Calculate average salary per year
     *
     * @param array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int, birdYears: int, offerType: int, vetmin: int, year1Max: int, amendedCapSpaceYear1: int, nonNumericYear?: int} $offerData Offer data
     * @param int $yearsInOffer Years in offer
     * @return int Average salary
     */
    private function calculateOfferAverage(array $offerData, int $yearsInOffer): int
    {
        $total = $offerData['offer1'] + $offerData['offer2'] + $offerData['offer3']
               + $offerData['offer4'] + $offerData['offer5'] + $offerData['offer6'];

        return (int) ($total / $yearsInOffer);
    }

    /**
     * Post offer notification to Discord
     *
     * @param string $teamName Offering team
     * @param \Player\Player $player Player object
     * @return void
     */
    private function postOfferToDiscord(string $teamName, \Player\Player $player): void
    {
        $season = $this->season;

        if ($season->freeAgencyNotificationsState !== "On") {
            return;
        }

        $discord = new Discord($this->commonRepo);
        $playerTeamName = $player->getTeamName() ?? '';
        $gmMention = TradingService::spacedMention($discord->getDiscordIDFromTeamname($playerTeamName));

        if ($teamName === $player->getTeamName()) {
            $playerName = $player->getName();
            $playerTeam = $player->getTeamName();
            $message = "Free agent **{$playerName}** has been offered a contract to _stay_ with the **{$playerTeam}**.
_**{$playerTeam}** GM{$gmMention} could not be reached for comment._";
        } else {
            $playerName = $player->getName();
            $playerTeam = $player->getTeamName();
            $message = "Free agent **{$playerName}** has been offered a contract to _leave_ the **{$playerTeam}**.
_**{$playerTeam}** GM{$gmMention} could not be reached for comment._";
        }

        Discord::postToChannel('#free-agency', $message);
    }

    /**
     * @see FreeAgencyProcessorInterface::deleteOffers()
     */
    public function deleteOffers(?string $teamName, int $playerID): array
    {
        // Refuse before touching any collaborator when the caller could not establish an
        // acting team (null/empty/free-agent pseudo-team). This is the authz verdict the
        // controller previously enforced via an inline redirect.
        if ($teamName === null || $teamName === '' || $teamName === \League\League::FREE_AGENTS_TEAM_NAME) {
            return ['success' => false, 'error' => 'Unable to determine your team.'];
        }

        $teamid = $this->commonRepo->getTidFromTeamname($teamName) ?? 0;

        $this->repository->deleteOffer($teamid, $playerID);

        $this->logger->info('fa_offer_deleted', [
            'action' => 'fa_offer_deleted',
            'team_name' => $teamName,
            'player_id' => $playerID,
        ]);

        return ['success' => true];
    }
}
