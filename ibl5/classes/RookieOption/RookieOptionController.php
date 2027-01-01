<?php

declare(strict_types=1);

namespace RookieOption;

use Player\Player;
use Player\PlayerNotFoundException;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use BasketballStats\SalaryConverter;
use RookieOption\Contracts\RookieOptionControllerInterface;
use RookieOption\Contracts\RookieOptionRepositoryInterface;
use RookieOption\Contracts\RookieOptionValidatorInterface;
use League\League;
use Season\Season;
use Discord\Discord;
use Topics\News\Contracts\NewsRepositoryInterface;

/**
 * @see RookieOptionControllerInterface
 */
class RookieOptionController implements RookieOptionControllerInterface
{
    // Configuration constants
    private const NOTIFICATION_EMAIL_RECIPIENT = 'ibldepthcharts@gmail.com';
    private const NOTIFICATION_EMAIL_SENDER = 'rookieoption@iblhoops.net';
    private const DISCORD_CHANNEL = '#rookie-options';
    private const ROOKIE_EXTENSION_CATEGORY = 'Rookie Extension';
    private const OWNERSHIP_ERROR_MESSAGE = 'You can only exercise options for your own team.';
    private const MISSING_PARAMS_MESSAGE = 'Invalid request. Missing required parameters.';
    private const PLAYER_NOT_FOUND_MESSAGE = 'Player not found.';
    private const CSRF_ERROR_MESSAGE = 'Invalid or expired form submission. Please reload and try again.';
    public const OLYMPICS_REFUSAL_MESSAGE = 'Rookie options are not available in the Olympics.';

    private \mysqli $db;
    private RookieOptionValidatorInterface $validator;
    private RookieOptionRepositoryInterface $repository;
    private NewsRepositoryInterface $newsService;
    private TeamIdentityRepositoryInterface $commonRepository;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('app'). */
    private \Psr\Log\LoggerInterface $appLogger;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('audit'). */
    private \Psr\Log\LoggerInterface $auditLogger;
    /**
     * Optional injected Season. When null, methods fall back to SharedSeason::get($db) (one shared instance per web request when armed).
     */
    private ?Season $season = null;
    private readonly \League\LeagueContext $leagueContext;

    public function __construct(
        \mysqli $db,
        TeamIdentityRepositoryInterface $commonRepository,
        RookieOptionRepositoryInterface $repository,
        NewsRepositoryInterface $newsService,
        ?\Psr\Log\LoggerInterface $appLogger = null,
        ?\Psr\Log\LoggerInterface $auditLogger = null,
        ?Season $season = null,
        ?\League\LeagueContext $leagueContext = null
    ) {
        $this->leagueContext = $leagueContext ?? new \League\LeagueContext();
        $this->db = $db;
        $this->season = $season;
        $this->repository = $repository;
        $this->newsService = $newsService;
        $this->commonRepository = $commonRepository;
        $this->validator = new RookieOptionValidator();
        $this->appLogger = $appLogger ?? \Logging\LoggerFactory::getChannel('app');
        $this->auditLogger = $auditLogger ?? \Logging\LoggerFactory::getChannel('audit');
    }

    /**
     * @see RookieOptionControllerInterface::handleSubmission()
     */
    public function handleSubmission(\Closure $isUser, \Closure $csrfValid, \Closure $resolveUsername, array $post): ?string
    {
        if (!$isUser()) {
            return null;
        }

        if (!$csrfValid()) {
            return 'modules.php?name=Player&error=' . rawurlencode(self::CSRF_ERROR_MESSAGE);
        }

        // backlog#2688: rookie options are IBL-only. Refuse before any read or write.
        if ($this->leagueContext->isOlympics()) {
            return 'modules.php?name=Player&pa=rookieoption&error=' . rawurlencode(self::OLYMPICS_REFUSAL_MESSAGE);
        }

        $username = $resolveUsername();

        $teamName = is_string($post['teamname'] ?? null) ? $post['teamname'] : '';
        $playerID = is_string($post['playerID'] ?? null) ? (int) $post['playerID'] : 0;
        $from = is_string($post['from'] ?? null) ? $post['from'] : '';

        $sessionTeam = $this->commonRepository->getTeamnameFromUsername($username);
        $sessionTeam = is_string($sessionTeam) ? $sessionTeam : null;

        $result = $this->processRookieOption($teamName, $playerID, $sessionTeam);

        if (!$result['success']) {
            return 'modules.php?name=Player&pa=rookieoption&pid=' . $playerID
                . '&from=' . rawurlencode($from) . '&error=' . rawurlencode($result['message']);
        }

        $resultParam = ($result['emailSuccess'] ?? true) ? 'rookie_option_success' : 'email_failed';

        if ($from === 'fa') {
            return 'modules.php?name=FreeAgency&result=' . $resultParam;
        }

        return 'modules.php?name=Player&pa=showpage&pid=' . $playerID . '&result=' . $resultParam;
    }

    /**
     * @see RookieOptionControllerInterface::processRookieOption()
     */
    public function processRookieOption(string $teamName, int $playerID, ?string $sessionTeam): array
    {
        // Ownership gate. Runs before any DB read so a teamless (null) or Free Agents
        // session, or a POSTed team that is not the caller's, never reaches a query.
        if ($sessionTeam === null
            || $sessionTeam === League::FREE_AGENTS_TEAM_NAME
            || $sessionTeam !== $teamName) {
            return ['success' => false, 'type' => 'ownership_error', 'message' => self::OWNERSHIP_ERROR_MESSAGE, 'playerID' => $playerID];
        }

        // Input validation. Moved from the module; stays after the ownership gate to keep
        // the module's original precedence (ownership refusal wins on a malformed teamless POST).
        if ($teamName === '' || $playerID === 0) {
            return ['success' => false, 'type' => 'validation_error', 'message' => self::MISSING_PARAMS_MESSAGE, 'playerID' => $playerID];
        }

        $season = $this->season ?? \Season\SharedSeason::get($this->db);
        try {
            $player = Player::withPlayerID($this->db, $playerID);
        } catch (PlayerNotFoundException) {
            $this->appLogger->warning('RookieOption player not found', ['player_id' => $playerID]);
            return ['success' => false, 'type' => 'validation_error', 'message' => self::PLAYER_NOT_FOUND_MESSAGE, 'playerID' => $playerID];
        }

        // Ownership: the player must be on the session team (the posted team was already matched to it).
        $ownership = $this->validator->validatePlayerOwnership($player, $sessionTeam);
        if (!$ownership->isValid()) {
            $message = $player->getTeamName() === $sessionTeam
                ? ($ownership->getError() ?? self::OWNERSHIP_ERROR_MESSAGE)
                : self::OWNERSHIP_ERROR_MESSAGE;
            $this->auditLogger->warning('RookieOption refused: ownership check failed', ['player_id' => $playerID, 'team' => $sessionTeam, 'reason' => $ownership->getError()]);
            return ['success' => false, 'type' => 'ownership_error', 'message' => $message, 'playerID' => $playerID];
        }

        // Eligibility and amount: same validator and value the rookie option page renders.
        $eligibility = $this->validator->validateEligibilityAndGetSalary($player, $season->phase);
        if (!$eligibility['valid']) {
            $errorMessage = "This player's experience doesn't match their rookie status; please let the commish know about this error.";
            $this->appLogger->warning('RookieOption validation error', ['player_id' => $playerID, 'error' => $errorMessage]);
            return ['success' => false, 'type' => 'validation_error', 'message' => $errorMessage, 'playerID' => $playerID];
        }
        $extensionAmount = $eligibility['optionValue'];

        // Determine which contract year to update based on draft round
        if ($player->getDraftRound() !== 1 && $player->getDraftRound() !== 2) {
            $errorMessage = "This player's experience doesn't match their rookie status; please let the commish know about this error.";
            $this->appLogger->warning('RookieOption draft round validation error', ['player_id' => $playerID, 'draft_round' => $player->getDraftRound()]);
            return ['success' => false, 'type' => 'validation_error', 'message' => $errorMessage, 'playerID' => $playerID];
        }

        // Update player's contract
        if (!$this->repository->updatePlayerRookieOption($playerID, $player->getDraftRound(), $extensionAmount)) {
            $errorMessage = "Failed to update player contract. Please contact the commissioner.";
            $this->appLogger->error('RookieOption database update failed', ['player_id' => $playerID, 'draft_round' => $player->getDraftRound(), 'extension_amount' => $extensionAmount]);
            return ['success' => false, 'type' => 'database_error', 'message' => $errorMessage, 'playerID' => $playerID];
        }

        // Get team ID for redirect link
        $teamid = $this->commonRepository->getTidFromTeamname($teamName) ?? 0;

        // Send Discord notification
        $playerName = $player->getName() ?? 'Unknown';
        $discordMessage = $teamName . " exercise the rookie extension option on " . $playerName . " in the amount of " . $extensionAmount . ".";
        try {
            Discord::postToChannel(self::DISCORD_CHANNEL, $discordMessage);
        } catch (\Exception $e) {
            $this->appLogger->warning('RookieOption Discord notification failed', ['error' => $e->getMessage()]);
        }

        // Send email notification
        $emailSubject = "Rookie Extension Option - " . $playerName;
        $emailBody = $discordMessage;
        $emailSuccess = \Mail\MailService::fromConfig()->send(self::NOTIFICATION_EMAIL_RECIPIENT, $emailSubject, $emailBody, self::NOTIFICATION_EMAIL_SENDER);

        // Create news story if email succeeded
        if ($emailSuccess) {
            $this->createRookieOptionNewsStory($teamName, $playerName, $extensionAmount);
        }

        $this->auditLogger->info('rookie_option_exercised', [
            'action' => 'rookie_option_exercised',
            'player_id' => $playerID,
            'player_name' => $playerName,
            'team_name' => $teamName,
            'extension_amount' => $extensionAmount,
            'draft_round' => $player->getDraftRound(),
        ]);

        return [
            'success' => true,
            'type' => 'rookie_option_success',
            'message' => 'Rookie option exercised successfully.',
            'playerID' => $playerID,
            'teamid' => $teamid,
            'emailSuccess' => $emailSuccess,
        ];
    }

    private function createRookieOptionNewsStory(string $teamName, string $playerName, int $extensionAmount): void
    {
        $rookieOptionInMillions = SalaryConverter::convertToMillions($extensionAmount);

        $storytitle = $playerName . " extends their contract with the " . $teamName;
        $hometext = $teamName . " exercise the rookie extension option on " . $playerName . " in the amount of " . $rookieOptionInMillions . " million dollars.";

        // Get topic ID for the team
        $topicID = $this->newsService->getTopicIDByTeamName($teamName);
        if ($topicID === null) {
            // If no topic found, skip news story creation
            return;
        }

        // Get category ID for rookie extensions
        $categoryID = $this->newsService->getCategoryIDByTitle(self::ROOKIE_EXTENSION_CATEGORY);
        if ($categoryID === null) {
            // If no category found, skip news story creation
            return;
        }

        // Increment counter
        $this->newsService->incrementCategoryCounter(self::ROOKIE_EXTENSION_CATEGORY);

        // Create the news story
        $this->newsService->createNewsStory($categoryID, $topicID, $storytitle, $hometext);
    }
}
