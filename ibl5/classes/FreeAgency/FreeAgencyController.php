<?php

declare(strict_types=1);

namespace FreeAgency;

use Auth\Contracts\AuthServiceInterface;
use FreeAgency\Contracts\FreeAgencyProcessorInterface;
use FreeAgency\Contracts\FreeAgencyServiceInterface;
use Http\HttpRequest;
use Team\Team;
use Season\Season;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use EventLog\EventLogger;

class FreeAgencyController
{
    private \mysqli $db;
    private FreeAgencyServiceInterface $service;
    private FreeAgencyView $view;
    private FreeAgencyProcessorInterface $processor;
    private TeamIdentityRepositoryInterface $commonRepository;
    private \Utilities\NukeCompat $nukeCompat;
    private AuthServiceInterface $authService;
    private HttpRequest $request;

    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('audit').
     */
    private \Psr\Log\LoggerInterface $logger;
    /**
     * Optional injected Season. When null, methods fall back to SharedSeason::get($db) (one shared instance per web request when armed).
     */
    private ?Season $season = null;
    private \League\IblOnlyActionGuard $iblOnlyGuard;

    public function __construct(
        \mysqli $db,
        TeamIdentityRepositoryInterface $commonRepository,
        AuthServiceInterface $authService,
        FreeAgencyServiceInterface $service,
        FreeAgencyView $view,
        FreeAgencyProcessorInterface $processor,
        HttpRequest $request,
        ?\Utilities\NukeCompat $nukeCompat = null,
        ?\Psr\Log\LoggerInterface $logger = null,
        ?Season $season = null,
        ?\League\IblOnlyActionGuard $iblOnlyGuard = null
    ) {
        $this->db = $db;
        $this->season = $season;
        $this->commonRepository = $commonRepository;
        $this->authService = $authService;
        $this->service = $service;
        $this->view = $view;
        $this->processor = $processor;
        $this->request = $request;
        $this->nukeCompat = $nukeCompat ?? new \Utilities\NukeCompat();
        $this->logger = $logger ?? \Logging\LoggerFactory::getChannel('audit');
        $this->iblOnlyGuard = $iblOnlyGuard ?? new \League\IblOnlyActionGuard();
    }

    /**
     */
    public function handleRequest(mixed $user, string $action, int $pid): void
    {
        if (!$this->nukeCompat->isUser($user)) {
            $this->nukeCompat->loginBox();
            return;
        }

        // Backlog #2713 and #2710: offers live in IBL-only tables, and an IBL
        // team has no Olympics row, so Team::initialize() would throw.
        if ($this->iblOnlyGuard->isRefused()) {
            $this->iblOnlyGuard->renderPage();
            return;
        }

        match ($action) {
            'negotiate' => $this->negotiate($pid),
            'processoffer' => $this->processOffer(),
            'deleteoffer' => $this->deleteOffer(),
            default => $this->display(),
        };
    }

    private function display(): void
    {
        \PageLayout\PageLayout::header();

        $username = $this->authService->getUsername() ?? '';
        $teamName = $this->commonRepository->getTeamnameFromUsername($username) ?? '';
        $team = Team::initialize($this->db, $teamName);
        $season = $this->season ?? \Season\SharedSeason::get($this->db);

        $mainPageData = $this->service->getMainPageData($team, $season);
        $rawResult = $this->request->get('result');
        $result = is_string($rawResult) ? $rawResult : null;
        $responder = new \Api\Response\HtmlResponder();
        $responder->html($this->view->render($mainPageData, $result));
        $responder->html('<script src="jslib/contract-hint.js"></script>');

        \PageLayout\PageLayout::footer();
    }

    private function negotiate(int $pid): void
    {
        \PageLayout\PageLayout::header();

        $username = $this->authService->getUsername() ?? '';
        $userTeamName = $this->commonRepository->getTeamnameFromUsername($username) ?? '';
        $teamid = $this->commonRepository->getTidFromTeamname($userTeamName) ?? 0;

        $team = Team::initialize($this->db, $teamid);
        $season = $this->season ?? \Season\SharedSeason::get($this->db);

        $negotiationData = $this->service->getNegotiationData($pid, $team, $season);
        $negotiationData['team'] = $team;

        $rawError = $this->request->get('error');
        $error = is_string($rawError) ? $rawError : null;

        // On validation error redirect, restore submitted offer values into form
        if ($error !== null) {
            $submittedOffer = $this->extractSubmittedOfferFromQuery();
            if ($submittedOffer !== null) {
                $negotiationData['existingOffer'] = $submittedOffer;
            }
        }

        $formView = new FreeAgencyFormView($team->name, $negotiationData['player']);
        $negotiationView = new FreeAgencyOfferView($formView);
        $responder = new \Api\Response\HtmlResponder();
        $responder->html($negotiationView->render($negotiationData, $error));
        $responder->html('<script src="jslib/offer-salary-hints.js"></script>');

        \PageLayout\PageLayout::footer();
    }

    private function processOffer(): void
    {
        if (!\Security\CsrfGuard::validateSubmittedToken('free_agency')) {
            \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&result=csrf_error');
        }

        $username = $this->authService->getUsername() ?? '';
        $verifiedTeamName = $this->commonRepository->getTeamnameFromUsername($username);

        try {
            $postData = $this->request->allPost();
            $result = $this->processor->processOfferSubmission($postData, $verifiedTeamName);
        } catch (\Throwable $e) {
            $this->logger->error('fa_offer_error', [
                'error' => $e->getMessage(),
                'file' => $e->getFile(),
                'line' => $e->getLine(),
            ]);
            \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&result=error');
        }

        $pid = $result['playerID'];

        if ($result['success']) {
            EventLogger::setAction('free_agent_offer_submitted');
            \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&result=offer_success');
        } elseif ($result['type'] === 'unauthorized') {
            \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&result=error');
        } elseif ($result['type'] === 'already_signed') {
            \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&result=already_signed');
        } else {
            $offerParams = '';
            for ($i = 1; $i <= 6; $i++) {
                $raw = $postData['offeryear' . $i] ?? '';
                $value = is_numeric($raw) ? (int) $raw : 0;
                $offerParams .= '&offer' . $i . '=' . $value;
            }
            \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&pa=negotiate&pid=' . $pid . '&error=' . rawurlencode($result['message']) . $offerParams);
        }
    }

    /**
     * Extract submitted offer values from GET parameters (PRG validation error redirect)
     *
     * @return array<string, int>|null Offer values keyed as offer1-offer6, or null if not present
     */
    private function extractSubmittedOfferFromQuery(): ?array
    {
        if ($this->request->get('offer1') === null) {
            return null;
        }

        $offer = [];
        for ($i = 1; $i <= 6; $i++) {
            $key = 'offer' . $i;
            $raw = $this->request->get($key);
            $offer[$key] = is_numeric($raw) ? (int) $raw : 0;
        }
        return $offer;
    }

    private function deleteOffer(): void
    {
        if (!\Security\CsrfGuard::validateSubmittedToken('free_agency')) {
            \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&result=csrf_error');
        }

        $username = $this->authService->getUsername() ?? '';
        $verifiedTeamName = $this->commonRepository->getTeamnameFromUsername($username);

        try {
            $rawPlayerId = $this->request->post('playerID');
            $playerID = is_numeric($rawPlayerId) ? (int) $rawPlayerId : 0;
            $result = $this->processor->deleteOffers($verifiedTeamName, $playerID);
        } catch (\Throwable $e) {
            $this->logger->error('fa_delete_error', [
                'error' => $e->getMessage(),
                'file' => $e->getFile(),
                'line' => $e->getLine(),
            ]);
            \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&result=error');
        }

        if ($result['success'] !== true) {
            \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&result=error');
        }

        EventLogger::setAction('free_agent_offer_deleted');
        \Utilities\HtmxHelper::redirect('modules.php?name=FreeAgency&result=deleted');
    }
}
