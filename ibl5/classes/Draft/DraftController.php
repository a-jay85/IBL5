<?php

declare(strict_types=1);

namespace Draft;

use Draft\Contracts\DraftControllerInterface;
use Draft\Contracts\DraftProcessorInterface;
use Draft\Contracts\DraftRepositoryInterface;
use Draft\Contracts\DraftServiceInterface;
use Draft\Contracts\DraftValidatorInterface;
use Draft\Contracts\DraftViewInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Discord\Discord;
use EventLog\EventLogger;

/**
 * @see DraftControllerInterface
 */
class DraftController implements DraftControllerInterface
{
    private \mysqli $db;
    private DraftValidatorInterface $validator;
    private DraftRepositoryInterface $repository;
    private TeamIdentityRepositoryInterface $commonRepository;
    private DraftProcessorInterface $processor;
    private DraftViewInterface $view;
    private Season $season;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('audit'). */
    private \Psr\Log\LoggerInterface $auditLogger;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('draft'). */
    private \Psr\Log\LoggerInterface $draftLogger;
    private DraftServiceInterface $service;
    private \Utilities\NukeCompat $nukeCompat;
    private \Clock\ClockInterface $clock;

    public function __construct(
        \mysqli $db,
        TeamIdentityRepositoryInterface $commonRepository,
        Season $season,
        DraftValidatorInterface $validator,
        DraftRepositoryInterface $repository,
        DraftProcessorInterface $processor,
        DraftViewInterface $view,
        DraftServiceInterface $service,
        ?\Psr\Log\LoggerInterface $auditLogger = null,
        ?\Psr\Log\LoggerInterface $draftLogger = null,
        ?\Utilities\NukeCompat $nukeCompat = null,
        ?\Clock\ClockInterface $clock = null
    ) {
        $this->db = $db;
        $this->commonRepository = $commonRepository;
        $this->season = $season;
        $this->validator = $validator;
        $this->repository = $repository;
        $this->processor = $processor;
        $this->view = $view;
        $this->service = $service;
        $this->auditLogger = $auditLogger ?? \Logging\LoggerFactory::getChannel('audit');
        $this->draftLogger = $draftLogger ?? \Logging\LoggerFactory::getChannel('draft');
        $this->nukeCompat = $nukeCompat ?? new \Utilities\NukeCompat();
        $this->clock = $clock ?? new \Clock\SystemClock();
    }

    public function main(mixed $user): void
    {
        if (!$this->nukeCompat->isUser($user)) {
            $this->nukeCompat->loginBox();
            return;
        }
        $decoded = $this->nukeCompat->cookieDecode($user);
        $username = $decoded[1] ?? '';
        $this->displayDraftBoard($username);
    }

    public function displayDraftBoard(string $username): void
    {
        \PageLayout\PageLayout::header();
        $data = $this->service->getDraftBoardData($username);
        (new \Api\Response\HtmlResponder())->html($this->view->renderDraftInterface(
            $data->players, $data->teamLogo, $data->pickOwner,
            $data->draftRound, $data->draftPick, $data->seasonYear, $data->teamId));
        \PageLayout\PageLayout::footer();
    }

    /**
     * @param array<string, mixed> $post
     * @param mixed $user The PHP-Nuke $user cookie variable
     */
    public function submitSelection(array $post, mixed $user): string
    {
        // (1) Auth gate — op=select bypasses main()'s isUser() check, so guard here.
        if (!$this->nukeCompat->isUser($user)) {
            $this->nukeCompat->loginBox();
            return '';
        }

        // (2) CSRF — validate before any DB mutation.
        if (!\Security\CsrfGuard::validateSubmittedToken('draft_selection')) {
            return $this->view->renderValidationError('Invalid or expired form submission. Please reload and try again.');
        }

        $teamName = is_string($post['teamname'] ?? null) ? $post['teamname'] : '';

        // (3) Ownership — POST team must equal the session user's team.
        // Reject null / Free Agents so a teamless session cannot draft.
        $decoded = $this->nukeCompat->cookieDecode($user);
        $username = is_string($decoded[1] ?? null) ? $decoded[1] : '';
        $sessionTeam = $this->commonRepository->getTeamnameFromUsername($username);
        if ($sessionTeam === null
            || $sessionTeam === \League\League::FREE_AGENTS_TEAM_NAME
            || $sessionTeam !== $teamName) {
            return $this->view->renderValidationError('You can only make selections for your own team.');
        }

        // The radio posts an ibl_draft_class id. Any other value, such as the player
        // name from a page opened before this form changed, becomes id 0, which no row has.
        $rawPlayer = $post['player'] ?? null;
        $draftClassId = null;
        if ($rawPlayer !== null && $rawPlayer !== '') {
            $parsed = filter_var($rawPlayer, FILTER_VALIDATE_INT);
            $draftClassId = is_int($parsed) ? max($parsed, 0) : 0;
        }
        $rawRound   = $post['draft_round'] ?? null;
        $rawPick    = $post['draft_pick'] ?? null;
        $draftRound = is_numeric($rawRound) ? (int) $rawRound : 0;
        $draftPick  = is_numeric($rawPick) ? (int) $rawPick : 0;

        // (4) Pick-slot ownership — the session team must currently own this slot.
        // Slot -> origin team (ibl_draft.teamid) -> current owner (ibl_draft_picks.ownerofpick),
        // so a traded pick is checked against the team holding it today.
        $originTeamId = $this->repository->getOriginTeamIdForPick($this->season->endingYear, $draftRound, $draftPick);
        if ($originTeamId === null) {
            return $this->view->renderValidationError('That draft slot does not exist.');
        }
        $currentOwner = $this->repository->getCurrentOwnerOfDraftPick($this->season->endingYear, $draftRound, $originTeamId);
        if ($currentOwner !== $sessionTeam) {
            return $this->view->renderValidationError('You do not own this draft pick.');
        }

        // (5) On the clock — the posted slot must be the first empty slot this year.
        // Read from ibl_draft every time; no POST field names the on-the-clock slot.
        $onTheClock = $this->repository->getCurrentDraftPick($this->season->endingYear);
        if ($onTheClock === null) {
            return $this->view->renderValidationError('The draft is complete. No picks remain.');
        }
        $clockRound = is_numeric($onTheClock['round'] ?? null) ? (int) $onTheClock['round'] : 0;
        $clockPick = is_numeric($onTheClock['pick'] ?? null) ? (int) $onTheClock['pick'] : 0;
        if ($clockRound !== $draftRound || $clockPick !== $draftPick) {
            return $this->view->renderValidationError('That pick is not on the clock yet. Wait for your turn.');
        }

        return $this->handleDraftSelection($teamName, $draftClassId, $draftRound, $draftPick);
    }

    /**
     * @see DraftControllerInterface::handleDraftSelection()
     */
    public function handleDraftSelection(string $teamName, ?int $draftClassId, int $draftRound, int $draftPick): string
    {
        $currentDraftSelection = $this->repository->getCurrentDraftSelection($this->season->endingYear, $draftRound, $draftPick);
        $prospect = $draftClassId === null ? null : $this->repository->getDraftClassPlayerById($draftClassId);
        if ($draftClassId !== null && $prospect === null) {
            return $this->view->renderValidationError('That prospect is no longer in the draft class. Reload the draft page and pick again.');
        }
        $selectionValidation = $this->validator->validateDraftSelection(
            $prospect['name'] ?? null,
            $currentDraftSelection,
            $prospect !== null && $prospect['drafted']
        );
        if ($prospect === null || !$selectionValidation->isValid()) {
            $errors = $selectionValidation->getErrors();
            return $this->view->renderValidationError($errors[0]);
        }

        // Process the draft selection
        return $this->processDraftSelection($teamName, $prospect['id'], $prospect['name'], $draftRound, $draftPick);
    }

    private function processDraftSelection(string $teamName, int $draftClassId, string $playerName, int $draftRound, int $draftPick): string
    {
        $date = date('Y-m-d H:i:s', $this->clock->now());

        $this->db->begin_transaction();
        try {
            $draftTableUpdated = $this->repository->updateDraftTable($playerName, $date, $this->season->endingYear, $draftRound, $draftPick);
            $rookieTableUpdated = $this->repository->updateRookieTable($draftClassId, $teamName);
            $playerCreated = $this->repository->createPlayerFromDraftClass($draftClassId, $teamName, $this->season->endingYear, $draftRound, $draftPick);

            if (!$draftTableUpdated || !$rookieTableUpdated || !$playerCreated) {
                $this->db->rollback();
                return $this->processor->getDatabaseErrorMessage();
            }

            $this->db->commit();
        } catch (\Throwable $e) {
            $this->db->rollback();
            $this->draftLogger->error('Draft selection DB error', ['error' => $e->getMessage()]);
            return $this->processor->getDatabaseErrorMessage();
        }

        $this->auditLogger->info('player_drafted', [
            'action' => 'player_drafted',
            'player_name' => $playerName,
            'team_name' => $teamName,
            'round' => $draftRound,
            'pick' => $draftPick,
        ]);

        EventLogger::setAction('draft_pick_submitted');
        return $this->sendNotifications($teamName, $playerName, $draftRound, $draftPick);
    }

    private function sendNotifications(string $teamName, string $playerName, int $draftRound, int $draftPick): string
    {
        $message = $this->processor->createDraftAnnouncement(
            $draftPick,
            $draftRound,
            $this->season->endingYear,
            $teamName,
            $playerName
        );

        // Look up next team on the clock for the #draft-picks message.
        // Wrapped in try-catch so a lookup failure can't prevent webhooks from firing.
        // After a failure the post says nothing about the next pick or the draft ending.
        $messageWithNextTeam = $message;
        try {
            $messageWithNextTeam = $this->addNextPickStatus($message);
        } catch (\Throwable $e) {
            $this->draftLogger->warning('Draft next-pick lookup error', ['error' => $e->getMessage()]);
        }

        try {
            Discord::postToChannel('#general-chat', $message);
        } catch (\Throwable $e) {
            $this->draftLogger->error('Draft Discord #general-chat error', ['error' => $e->getMessage()]);
        }

        try {
            Discord::postToChannel('#draft-picks', $messageWithNextTeam);
        } catch (\Throwable $e) {
            $this->draftLogger->error('Draft Discord #draft-picks error', ['error' => $e->getMessage()]);
        }

        return $this->processor->getSuccessMessage($message);
    }

    /**
     * Add what is known about the next pick to the #draft-picks announcement.
     */
    private function addNextPickStatus(string $message): string
    {
        $seasonYear = $this->season->endingYear;
        $nextPick = $this->repository->getCurrentDraftPick($seasonYear);
        if ($nextPick === null) {
            // No empty slot remains. This is the only case that means the draft is over.
            return $this->processor->createNextTeamMessage($message, null, $seasonYear);
        }

        $teamOnTheClock = $this->repository->getCurrentOwnerOfDraftPick(
            $seasonYear,
            $nextPick['round'],
            $nextPick['teamid']
        );
        if ($teamOnTheClock === null) {
            $this->draftLogger->warning('Draft next-pick owner not found', [
                'round' => $nextPick['round'],
                'teamid' => $nextPick['teamid'],
            ]);
            return $message;
        }

        $discordId = $this->commonRepository->getTeamDiscordID($teamOnTheClock);
        if ($discordId === null) {
            return $this->processor->createTeamOnTheClockMessage($message, $teamOnTheClock);
        }

        return $this->processor->createNextTeamMessage($message, $discordId, $seasonYear);
    }
}
