<?php

declare(strict_types=1);

namespace Extension;

use Player\Player;
use BasketballStats\SalaryConverter;
use Extension\Contracts\ExtensionProcessorInterface;
use Extension\Contracts\ExtensionRepositoryInterface;
use Extension\Contracts\ExtensionValidatorInterface;
use Extension\Contracts\ExtensionOfferEvaluatorInterface;
use FreeAgency\CommonContractValidator;
use Team\Contracts\TeamCapCalculatorInterface;
use Team\Contracts\TeamQueryRepositoryInterface;
use Team\Team;
use Discord\Discord;

/**
 * ExtensionService - Processes contract extension offers
 *
 * Orchestrates the complete extension offer lifecycle: validation, evaluation,
 * database updates, and notifications.
 *
 * @phpstan-import-type ExtensionOffer from Contracts\ExtensionRepositoryInterface
 * @phpstan-import-type ExtensionData from Contracts\ExtensionProcessorInterface
 * @phpstan-import-type ExtensionResult from Contracts\ExtensionProcessorInterface
 * @phpstan-import-type TraditionData from Contracts\ExtensionRepositoryInterface
 *
 * @phpstan-type EvaluationContext array{teamFactors: array{wins: int, losses: int, tradition_wins: int, tradition_losses: int, money_committed_at_position: int}, playerPreferences: array{winner: int, tradition: int, loyalty: int, playing_time: int}, demands: ExtensionOffer}
 *
 * @see ExtensionProcessorInterface
 */
class ExtensionService implements ExtensionProcessorInterface
{
    private const DEMANDS_UNAVAILABLE_MESSAGE = 'Unable to calculate this player\'s demands. No changes were made.';
    private const EXTENSION_ALREADY_USED_MESSAGE = 'Your team has already used its contract extension. No changes were made.';
    private const EXTENSION_SAVE_FAILED_MESSAGE = 'The extension could not be saved. No changes were made.';

    private \mysqli $db;
    private ExtensionRepositoryInterface $repository;
    private ExtensionValidatorInterface $validator;
    private ExtensionOfferEvaluatorInterface $evaluator;
    private CommonContractValidator $contractValidator;
    private TeamQueryRepositoryInterface $teamQueryRepo;
    private TeamCapCalculatorInterface $teamCapCalculator;
    private string $serverName;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('audit'). */
    private \Psr\Log\LoggerInterface $auditLogger;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('db'). */
    private \Psr\Log\LoggerInterface $dbLogger;
    /** Computes the player's extension demands. When null, every extension is refused. */
    private ?\Negotiation\Contracts\NegotiationServiceInterface $negotiationService;

    /**
     * @param \mysqli $db mysqli connection
     * @param ExtensionRepositoryInterface|null $repository Optional repository injection
     * @param ExtensionValidatorInterface|null $validator Optional validator injection
     * @param ExtensionOfferEvaluatorInterface|null $evaluator Optional evaluator injection
     * @param TeamQueryRepositoryInterface|null $teamQueryRepo Optional team query repo injection
     * @param TeamCapCalculatorInterface|null $teamCapCalculator Optional team cap calculator injection
     * @param \Negotiation\Contracts\NegotiationServiceInterface|null $negotiationService Demand source; required to accept a submit
     */
    public function __construct(
        \mysqli $db,
        string $serverName = '',
        ?ExtensionRepositoryInterface $repository = null,
        ?ExtensionValidatorInterface $validator = null,
        ?ExtensionOfferEvaluatorInterface $evaluator = null,
        ?TeamQueryRepositoryInterface $teamQueryRepo = null,
        ?TeamCapCalculatorInterface $teamCapCalculator = null,
        ?\Psr\Log\LoggerInterface $auditLogger = null,
        ?\Psr\Log\LoggerInterface $dbLogger = null,
        ?\Negotiation\Contracts\NegotiationServiceInterface $negotiationService = null
    ) {
        $this->db = $db;
        $this->serverName = $serverName;
        $this->repository = $repository ?? new ExtensionRepository($db);
        $this->validator = $validator ?? new ExtensionValidator();
        $this->evaluator = $evaluator ?? new ExtensionOfferEvaluator();
        $this->contractValidator = new CommonContractValidator();
        $this->teamQueryRepo = $teamQueryRepo ?? new \Team\TeamQueryRepository($db);
        $this->teamCapCalculator = $teamCapCalculator ?? new \Team\TeamCapCalculator($db, $this->teamQueryRepo);
        $this->auditLogger = $auditLogger ?? \Logging\LoggerFactory::getChannel('audit');
        $this->dbLogger = $dbLogger ?? \Logging\LoggerFactory::getChannel('db');
        $this->negotiationService = $negotiationService;
    }

    /**
     * @param ExtensionData $extensionData
     * @return ExtensionResult
     *
     * @see ExtensionProcessorInterface::processExtension()
     */
    public function processExtension(array $extensionData): array
    {
        // Phase 1: Resolve entities
        $offer = $extensionData['offer'];
        $player = $this->getPlayerObject($extensionData);
        if ($player === null) {
            return ['success' => false, 'error' => 'Player not found in database.'];
        }
        $contractPlayerID = $player->getPlayerID();
        if ($contractPlayerID === null || $contractPlayerID <= 0) {
            return ['success' => false, 'error' => 'Player not found in database.'];
        }

        $team = $this->getTeamObject($extensionData);
        if ($team === null) {
            return ['success' => false, 'error' => 'Team not found in database.'];
        }

        // Phase 1b: ownership, renegotiation eligibility and demands, computed on the server
        $demandsResult = $this->resolveServerDemands($player, $team);
        if (!$demandsResult['valid']) {
            return ['success' => false, 'error' => $demandsResult['error']];
        }

        // Phase 2: Validate offer
        $validationError = $this->validateExtensionOffer($offer, $player, $team);
        if ($validationError !== null) {
            return $validationError;
        }

        // Claim this sim's extension. The conditional UPDATE serializes concurrent submits.
        if (!$this->repository->markExtensionUsedThisSim($team->name)) {
            return ['success' => false, 'error' => self::EXTENSION_ALREADY_USED_MESSAGE];
        }

        // Phase 3: Build evaluation context
        $context = $this->buildEvaluationContext($team, $player, $demandsResult['demands']);

        // Phase 4: Evaluate offer and prepare result data
        $evaluation = $this->evaluator->evaluateOffer($offer, $context['demands'], $context['teamFactors'], $context['playerPreferences']);

        $offerData = $this->contractValidator->calculateOfferValue($offer);
        $offerTotal = $offerData['total'];
        $offerYears = $offerData['years'];
        $offerInMillions = SalaryConverter::convertToMillions($offerTotal);
        $offerDetails = $offer['year1'] . " " . $offer['year2'] . " " . $offer['year3'] . " " . $offer['year4'] . " " . $offer['year5'];

        $playerName = $player->getName() ?? '';
        $teamName = $team->name;

        // Phase 5: Handle acceptance or rejection
        if ($evaluation['accepted']) {
            try {
                return $this->handleAcceptedExtension(
                    $contractPlayerID, $player, $team, $offer, $evaluation,
                    $offerTotal, $offerInMillions, $offerYears, $offerDetails
                );
            } catch (\RuntimeException $e) {
                $this->dbLogger->error('saveAcceptedExtension failed', ['exception' => $e]);
                return ['success' => false, 'error' => self::EXTENSION_SAVE_FAILED_MESSAGE];
            }
        }

        return $this->handleRejectedExtension(
            $playerName, $teamName, $evaluation,
            $offerTotal, $offerInMillions, $offerYears, $offerDetails
        );
    }

    /**
     * Validate extension offer amounts, eligibility, contract rules
     *
     * @param ExtensionOffer $offer
     * @return array{success: false, error: string}|null Error result or null on success
     */
    private function validateExtensionOffer(array $offer, Player $player, Team $team): ?array
    {
        $amountValidation = $this->validator->validateOfferAmounts($offer);
        if ($amountValidation['valid'] !== true) {
            return ['success' => false, 'error' => (string) $amountValidation['error']];
        }

        $eligibilityValidation = $this->validator->validateExtensionEligibility($team);
        if ($eligibilityValidation['valid'] !== true) {
            return ['success' => false, 'error' => (string) $eligibilityValidation['error']];
        }

        $maxOfferValidation = $this->contractValidator->validateMaximumYearOne($offer, $player->getYearsOfExperience() ?? 0);
        if ($maxOfferValidation['valid'] !== true) {
            return ['success' => false, 'error' => (string) $maxOfferValidation['error']];
        }

        $raisesValidation = $this->contractValidator->validateRaises($offer, $player->getBirdYears() ?? 0);
        if ($raisesValidation['valid'] !== true) {
            return ['success' => false, 'error' => (string) $raisesValidation['error']];
        }

        $decreasesValidation = $this->contractValidator->validateSalaryDecreases($offer);
        if ($decreasesValidation['valid'] !== true) {
            return ['success' => false, 'error' => (string) $decreasesValidation['error']];
        }

        return null;
    }

    /**
     * Ask the negotiate page's own method whether this team may extend this player,
     * and for what amount. No posted value is read.
     *
     * @return array{valid: true, demands: array{total: int, years: int}}|array{valid: false, error: string}
     */
    private function resolveServerDemands(Player $player, Team $team): array
    {
        if ($this->negotiationService === null) {
            $this->dbLogger->error('ExtensionService has no NegotiationService; refusing extension', ['team' => $team->name]);
            return ['valid' => false, 'error' => self::DEMANDS_UNAVAILABLE_MESSAGE];
        }
        $result = $this->negotiationService->resolveExtensionDemands($player, $team->name);
        if (!$result['valid']) {
            return ['valid' => false, 'error' => $result['error']];
        }
        // Same (int) cast the submit path applied to the posted form values. The
        // demand total can be a float; the year count is already an int.
        $total = (int) $result['demands']['total'];
        $years = $result['demands']['years'];
        if ($total <= 0 || $years <= 0) {
            return ['valid' => false, 'error' => self::DEMANDS_UNAVAILABLE_MESSAGE];
        }
        return ['valid' => true, 'demands' => ['total' => $total, 'years' => $years]];
    }

    /**
     * Build evaluation context: calculate factors, normalize demands
     *
     * @param array{total: int, years: int} $demands
     * @return EvaluationContext
     */
    private function buildEvaluationContext(Team $team, Player $player, array $demands): array
    {
        $posResult = $this->teamQueryRepo->getPlayersUnderContractByPosition($team->teamid, $player->getPosition() ?? '');
        $filteredResult = array_filter(
            $posResult,
            static fn(array $row): bool => $row['pid'] !== $player->getPlayerID()
        );
        $moneyCommitted = $this->teamCapCalculator->getTotalNextSeasonSalaries(array_values($filteredResult));

        $traditionData = $this->repository->getTeamTraditionData($team->name);

        $teamFactors = [
            'wins' => $traditionData['currentSeasonWins'],
            'losses' => $traditionData['currentSeasonLosses'],
            'tradition_wins' => $traditionData['tradition_wins'],
            'tradition_losses' => $traditionData['tradition_losses'],
            'money_committed_at_position' => $moneyCommitted,
        ];

        $playerPreferences = [
            'winner' => $player->getFreeAgencyPlayForWinner() ?? 3,
            'tradition' => $player->getFreeAgencyTradition() ?? 3,
            'loyalty' => $player->getFreeAgencyLoyalty() ?? 3,
            'playing_time' => $player->getFreeAgencyPlayingTime() ?? 3,
        ];

        $demandAvg = $demands['total'] / $demands['years'];
        $demands = [
            'year1' => (int) $demandAvg,
            'year2' => (int) $demandAvg,
            'year3' => (int) $demandAvg,
            'year4' => $demands['years'] > 3 ? (int) $demandAvg : 0,
            'year5' => $demands['years'] > 4 ? (int) $demandAvg : 0,
        ];

        return [
            'teamFactors' => $teamFactors,
            'playerPreferences' => $playerPreferences,
            'demands' => $demands,
        ];
    }

    /**
     * Handle accepted extension: DB transaction, audit log, Discord, email
     *
     * @param ExtensionOffer $offer
     * @param array{accepted: bool, offerValue: float, demandValue: float, modifier: float, offerYears: int} $evaluation
     * @return array{success: true, accepted: true, message: string, offerValue: float, demandValue: float, modifier: float, extensionYears: int, offerInMillions: float, offerDetails: string, discordNotificationSent: bool, discordChannel: string}
     */
    private function handleAcceptedExtension(
        int $playerID,
        Player $player,
        Team $team,
        array $offer,
        array $evaluation,
        int $offerTotal,
        float $offerInMillions,
        int $offerYears,
        string $offerDetails
    ): array {
        $playerName = $player->getName() ?? '';
        $teamName = $team->name;
        $currentSalary = $player->getCurrentSeasonSalary();

        $this->repository->saveAcceptedExtension(
            $playerID,
            $playerName,
            $teamName,
            $offer,
            $currentSalary,
            $offerInMillions,
            $offerYears,
            $offerDetails
        );

        $this->auditLogger->info('extension_accepted', [
            'action' => 'extension_accepted',
            'player_name' => $playerName,
            'team_name' => $teamName,
            'years' => $offerYears,
            'total_millions' => $offerInMillions,
            'details' => $offerDetails,
        ]);

        $hometext = "{$playerName} today accepted a contract extension offer from the {$teamName} worth $offerInMillions million dollars over $offerYears years:<br>" . $offerDetails;
        Discord::postToChannel('#extensions', $hometext);

        if ($this->serverName !== 'localhost' && $this->serverName !== '127.0.0.1') {
            Discord::postToChannel('#general-chat', $hometext);
        }

        $emailsubject = "Successful Extension - " . $playerName;
        $filetext = "{$playerName} accepts an extension offer from the {$teamName} of $offerTotal for $offerYears years.\n";
        $filetext .= "For reference purposes: the offer was " . $offerDetails;
        $filetext .= " and the offer value was thus considered to be " . $evaluation['offerValue'];
        $filetext .= "; the player wanted an offer with a value of " . $evaluation['demandValue'];
        \Mail\MailService::fromConfig()->send('ibldepthcharts@gmail.com', $emailsubject, $filetext, 'accepted-extensions@iblhoops.net');

        return [
            'success' => true,
            'accepted' => true,
            'message' => "{$playerName} accepts your extension offer of $offerInMillions million dollars over $offerYears years. Thank you! (Can't believe you gave me that much... sucker!)",
            'offerValue' => $evaluation['offerValue'],
            'demandValue' => $evaluation['demandValue'],
            'modifier' => $evaluation['modifier'],
            'extensionYears' => $offerYears,
            'offerInMillions' => $offerInMillions,
            'offerDetails' => $offerDetails,
            'discordNotificationSent' => true,
            'discordChannel' => '#extensions',
        ];
    }

    /**
     * Handle rejected extension: news story, audit log, Discord, email
     *
     * @param array{accepted: bool, offerValue: float, demandValue: float, modifier: float, offerYears: int} $evaluation
     * @return array{success: true, accepted: false, message: string, refusalMessage: string, offerValue: float, demandValue: float, modifier: float, extensionYears: int, offerInMillions: float, offerDetails: string, discordNotificationSent: bool, discordChannel: string}
     */
    private function handleRejectedExtension(
        string $playerName,
        string $teamName,
        array $evaluation,
        int $offerTotal,
        float $offerInMillions,
        int $offerYears,
        string $offerDetails
    ): array {
        $this->repository->createRejectedExtensionStory($playerName, $teamName, $offerInMillions, $offerYears);

        $this->auditLogger->info('extension_rejected', [
            'action' => 'extension_rejected',
            'player_name' => $playerName,
            'team_name' => $teamName,
            'years' => $offerYears,
            'total_millions' => $offerInMillions,
        ]);

        $hometext = "{$playerName} today rejected a contract extension offer from the {$teamName} worth $offerInMillions million dollars over $offerYears years.";
        Discord::postToChannel('#extensions', $hometext);

        $emailsubject = "Unsuccessful Extension - " . $playerName;
        $filetext = "{$playerName} refuses an extension offer from the {$teamName} of $offerTotal for $offerYears years.\n";
        $filetext .= "For reference purposes: the offer was " . $offerDetails;
        $filetext .= " and the offer value was thus considered to be " . $evaluation['offerValue'] . ".";
        \Mail\MailService::fromConfig()->send('ibldepthcharts@gmail.com', $emailsubject, $filetext, 'rejected-extensions@iblhoops.net');

        return [
            'success' => true,
            'accepted' => false,
            'message' => "While I appreciate your offer of $offerInMillions million dollars over $offerYears years, I refuse it as it kinda sucks, and isn't what I'm looking for. You're gonna have to try harder if you want me to stick around this dump!",
            'refusalMessage' => "refuses",
            'offerValue' => $evaluation['offerValue'],
            'demandValue' => $evaluation['demandValue'],
            'modifier' => $evaluation['modifier'],
            'extensionYears' => $offerYears,
            'offerInMillions' => $offerInMillions,
            'offerDetails' => $offerDetails,
            'discordNotificationSent' => true,
            'discordChannel' => '#extensions',
        ];
    }

    /**
     * @param ExtensionData $extensionData
     * @return Player|null
     */
    private function getPlayerObject(array $extensionData): ?Player
    {
        if (isset($extensionData['player']) && $extensionData['player'] instanceof Player) {
            return $extensionData['player'];
        }

        $playerID = $extensionData['playerID'] ?? null;
        if ($playerID !== null) {
            try {
                return Player::withPlayerID($this->db, $playerID);
            } catch (\Exception $e) {
                $this->dbLogger->error('getPlayerObject failed', [
                    'exception' => $e,
                    'context' => ['playerID' => $playerID],
                ]);
                return null;
            }
        }

        return null;
    }

    /**
     * @param ExtensionData $extensionData
     * @return Team|null
     */
    private function getTeamObject(array $extensionData): ?Team
    {
        if (isset($extensionData['team']) && $extensionData['team'] instanceof Team) {
            return $extensionData['team'];
        }

        // The team always comes from the caller's session value, never from the player row.
        $teamName = $extensionData['teamName'] ?? null;
        if ($teamName === null || $teamName === '') {
            return null;
        }

        try {
            return Team::initialize($this->db, $teamName);
        } catch (\Exception $e) {
            $this->dbLogger->error('getTeamObject failed', [
                'exception' => $e,
                'context' => ['teamName' => $teamName],
            ]);
            return null;
        }
    }
}
