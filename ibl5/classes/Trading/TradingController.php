<?php

declare(strict_types=1);

namespace Trading;

use Trading\Contracts\TradeAutoRejectServiceInterface;
use Trading\Contracts\TradingControllerInterface;
use Trading\Contracts\TradingServiceInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradeOfferInterface;
use Trading\Contracts\TradingViewInterface;
use Trading\Contracts\TradeDecisionServiceInterface;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\Contracts\TradeProcessorInterface;
use Auth\Contracts\AuthServiceInterface;
use EventLog\EventLogger;

/**
 * @see TradingControllerInterface
 */
class TradingController implements TradingControllerInterface
{
    /**
     * Highest row counter (players plus picks, both teams) a posted trade offer may send.
     *
     * The form has no fixed row count. The two largest real teams draw 66 rows, and every draft
     * pick in the league plus two full rosters is under 400, so a real form never reaches this.
     */
    private const MAX_TRADE_FORM_ROWS = 500;

    private TradingServiceInterface $service;
    private TradeOfferRepositoryInterface $offerRepository;
    private TradeOfferInterface $tradeOffer;
    private TradingViewInterface $view;
    private \Repositories\Contracts\TeamIdentityRepositoryInterface $teamIdentityRepo;
    private \Utilities\NukeCompat $nukeCompat;
    private \mysqli $db;
    private TradeExecutionServiceInterface $executionService;
    private AuthServiceInterface $authService;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('audit'). */
    private \Psr\Log\LoggerInterface $auditLogger;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('trade'). */
    private \Psr\Log\LoggerInterface $tradeLogger;
    /** Optional. When null, self-wired from the collaborators above. */
    private TradeDecisionServiceInterface $decisionService;
    /** Optional. When null, built from the database connection. */
    private TradeAutoRejectServiceInterface $autoReject;

    public function __construct(
        TradingServiceInterface $service,
        TradeOfferRepositoryInterface $offerRepository,
        TradeOfferInterface $tradeOffer,
        TradingViewInterface $view,
        \Repositories\Contracts\TeamIdentityRepositoryInterface $teamIdentityRepo,
        \Utilities\NukeCompat $nukeCompat,
        \mysqli $db,
        TradeExecutionServiceInterface $executionService,
        AuthServiceInterface $authService,
        ?\Psr\Log\LoggerInterface $auditLogger = null,
        ?\Psr\Log\LoggerInterface $tradeLogger = null,
        ?TradeDecisionServiceInterface $decisionService = null,
        ?TradeAutoRejectServiceInterface $autoReject = null
    ) {
        $this->service = $service;
        $this->offerRepository = $offerRepository;
        $this->tradeOffer = $tradeOffer;
        $this->view = $view;
        $this->teamIdentityRepo = $teamIdentityRepo;
        $this->nukeCompat = $nukeCompat;
        $this->db = $db;
        $this->executionService = $executionService;
        $this->authService = $authService;
        $this->auditLogger = $auditLogger ?? \Logging\LoggerFactory::getChannel('audit');
        $this->tradeLogger = $tradeLogger ?? \Logging\LoggerFactory::getChannel('trade');
        $this->autoReject = $autoReject ?? TradeAutoRejectService::fromDb($db, $teamIdentityRepo);
        $this->decisionService = $decisionService ?? new TradeDecisionService(
            $this->offerRepository,
            $this->executionService,
            $this->teamIdentityRepo,
            $this->auditLogger,
            $this->tradeLogger,
            $this->autoReject
        );
    }

    /**
     * Resolve the acting GM's team name from the authenticated session.
     *
     * This is the authoritative authz identity — read from the session via
     * AuthService, never from POST. Mirrors handleRosterPreviewApi()'s identity lookup.
     */
    private function resolveActingTeam(): string
    {
        $username = $this->authService->getUsername() ?? '';

        if ($username === '') {
            return '';
        }

        return $this->teamIdentityRepo->getTeamnameFromUsername($username) ?? '';
    }

    /**
     * @see TradingControllerInterface::handleTradeReview()
     */
    public function handleTradeReview(mixed $user): void
    {
        if (!$this->nukeCompat->isUser($user)) {
            $this->nukeCompat->loginBox();
            return;
        }

        $season = \Season\SharedSeason::get($this->db);

        if (!$season->areTradesAllowed()) {
            // Notes stay readable and dismissable while trades are closed.
            $notes = $this->autoReject->reviewNotes($this->offerRepository->getAllTradeOffers(), $this->resolveActingTeam())['notes'];
            \PageLayout\PageLayout::header();
            $responder = new \Api\Response\HtmlResponder();
            $responder->html($this->view->renderTradesClosed($season, $notes, $this->queryString('result'), $this->queryString('error')));
            \PageLayout\PageLayout::footer();
            return;
        }

        $username = $this->authService->getUsername() ?? '';
        $this->renderTradeReview($username);
    }

    /**
     * @see TradingControllerInterface::handleTradeOffer()
     */
    public function handleTradeOffer(mixed $user, ?string $partner): void
    {
        if (!$this->nukeCompat->isUser($user)) {
            $this->nukeCompat->loginBox();
            return;
        }

        $username = $this->authService->getUsername() ?? '';
        $this->renderTradeOffer($username, $partner);
    }

    /**
     * @see TradingControllerInterface::handleRosterPreviewApi()
     */
    public function handleRosterPreviewApi(mixed $user): void
    {
        if (!$this->nukeCompat->isUser($user)) {
            header('Content-Type: application/json; charset=utf-8');
            $responder = new \Api\Response\HtmlResponder();
            $responder->json(['html' => '']);
            return;
        }

        $loggedInUsername = $this->authService->getUsername() ?? '';
        $loggedInTeamID = 0;

        if ($loggedInUsername !== '') {
            $loggedInTeamName = $this->teamIdentityRepo->getTeamnameFromUsername($loggedInUsername);
            if ($loggedInTeamName !== null) {
                $loggedInTeamID = $this->teamIdentityRepo->getTidFromTeamname($loggedInTeamName) ?? 0;
            }
        }

        $tradeAssetRepo = new TradeAssetRepository($this->db);
        $paramValidator = new TradeRosterPreviewParamValidator();
        $cashRowBuilder = new TradeRosterPreviewCashRowBuilder($paramValidator);
        $handler = new TradeRosterPreviewApiHandler($this->db, $tradeAssetRepo, $loggedInTeamID, null, $paramValidator, $cashRowBuilder);
        $handler->handle();
    }

    /**
     * @see TradingControllerInterface::submitTradeOffer()
     *
     * @param array<string, mixed> $post
     */
    public function submitTradeOffer(mixed $user, array $post): void
    {
        $this->requireValidTradeOfferCsrf();

        $sessionTeam = $this->resolveSubmittingTeam($user);
        if ($sessionTeam === null) {
            return;
        }

        $this->refuseOutOfRangeCounters($post, $sessionTeam);
        $tradeData = $this->buildTradeData($post, $sessionTeam);
        $this->requireKnownPartner($tradeData['listeningTeam'], $sessionTeam);

        try {
            $result = $this->tradeOffer->createTradeOffer($tradeData);
        } catch (\Exception $e) {
            $this->tradeLogger->error('Failed to create trade offer', ['error' => $e->getMessage()]);
            $result = ['success' => false, 'error' => $e->getMessage()];
        }

        if ($result['success']) {
            $this->finishSubmittedOffer($tradeData);
        }

        $this->redirectFailedOffer($tradeData, $result);
    }

    private function requireValidTradeOfferCsrf(): void
    {
        if (!\Security\CsrfGuard::validateSubmittedToken('trade_offer')) {
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&error=' . rawurlencode('Invalid or expired form submission. Please try again.'));
        }
    }

    /**
     * Returns null after showing the login box; redirects (never returns) on an unresolvable team.
     */
    private function resolveSubmittingTeam(mixed $user): ?string
    {
        // Identity is derived from the authenticated session, never from form input —
        // the IDOR check below must trust who the user actually is, not who they claim.
        if (!$this->nukeCompat->isUser($user)) { // submitTradeOffer session gate
            $this->nukeCompat->loginBox();
            return null;
        }

        $username = $this->authService->getUsername() ?? '';
        $sessionTeam = $this->teamIdentityRepo->getTeamnameFromUsername($username);

        if ($sessionTeam === null || $sessionTeam === '' || $sessionTeam === \League\League::FREE_AGENTS_TEAM_NAME) {
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=reviewtrade&error=' . rawurlencode('Could not resolve your team.'));
        }

        return $sessionTeam;
    }

    /**
     * Redirects (never returns) when a posted row counter could not come from the trade form.
     *
     * Both counters bound loops here and in TradeOffer. A negative switchCounter is as costly
     * as a huge one, because the partner-side loops start from it.
     * The range is checked as a float so a value too big for an int is refused before any cast.
     *
     * @param array<string, mixed> $post
     */
    private function refuseOutOfRangeCounters(array $post, string $sessionTeam): void
    {
        foreach (['fieldsCounter', 'switchCounter'] as $field) {
            $raw = $post[$field] ?? null;
            if (!is_numeric($raw)) {
                continue; // buildTradeData() reads these as 0
            }

            /** @infection-ignore-all Equivalent: PHP compares a numeric string as a number, so the bounds below read the same without the cast. */
            $count = (float) $raw;
            if ($count > -1.0 && $count < self::MAX_TRADE_FORM_ROWS + 1) {
                continue;
            }

            $this->auditLogger->warning('trade_offer_counter_out_of_range', [
                'team' => $sessionTeam,
                'field' => $field,
            ]);
            $listeningTeam = is_string($post['listeningTeam'] ?? null) ? $post['listeningTeam'] : '';
            // The partner goes into the redirect address, so it must be a real team first.
            $this->requireKnownPartner($listeningTeam, $sessionTeam);
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=offertrade&partner=' . rawurlencode($listeningTeam) . '&error=' . rawurlencode("Your trade offer was not sent because the form data was not valid.\nPick your players and picks again, then send the offer."));
        }
    }

    /**
     * @param array<string, mixed> $post
     * @return array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>, check: array<int, string|null>, contract: array<int, string>, index: array<int, string>, type: array<int, string>}
     */
    private function buildTradeData(array $post, string $sessionTeam): array
    {
        $rawFieldsCounter = $post['fieldsCounter'] ?? 0;
        $fieldsCounter = (is_numeric($rawFieldsCounter) ? (int) $rawFieldsCounter : 0) + 1;
        // IDOR (D-03): the offering team is bound to the session, never the POST body.
        // We read the posted value only to audit-log a tamper attempt, then discard it.
        $postOfferingTeam = is_string($post['offeringTeam'] ?? null) ? $post['offeringTeam'] : '';
        if ($postOfferingTeam !== '' && $postOfferingTeam !== $sessionTeam) {
            $this->auditLogger->warning('trade_offer_team_mismatch', [
                'post' => $postOfferingTeam,
                'session' => $sessionTeam,
            ]);
        }
        $offeringTeam = $sessionTeam;
        $listeningTeam = is_string($post['listeningTeam'] ?? null) ? $post['listeningTeam'] : '';
        $rawSwitch = $post['switchCounter'] ?? 0;
        $switchCounter = is_numeric($rawSwitch) ? (int) $rawSwitch : 0;

        /** @var array<int, int> $userSendsCash */
        $userSendsCash = [];
        /** @var array<int, int> $partnerSendsCash */
        $partnerSendsCash = [];
        /** @var array<int, string|null> $check */
        $check = [];
        /** @var array<int, string> $contract */
        $contract = [];
        /** @var array<int, string> $index */
        $index = [];
        /** @var array<int, string> $type */
        $type = [];

        $i = 0;
        while ($i < 7) {
            $cashUser = $post['userSendsCash' . $i] ?? 0;
            $cashPartner = $post['partnerSendsCash' . $i] ?? 0;
            $userSendsCash[$i] = is_numeric($cashUser) ? (int) $cashUser : 0;
            $partnerSendsCash[$i] = is_numeric($cashPartner) ? (int) $cashPartner : 0;
            $i++;
        }

        for ($j = 0; $j < $fieldsCounter; $j++) {
            $rawCheck = $post['check' . $j] ?? null;
            $check[$j] = is_string($rawCheck) ? $rawCheck : null;
            $rawContract = $post['contract' . $j] ?? '0';
            $contract[$j] = is_string($rawContract) || is_int($rawContract) ? (string) $rawContract : '0';
            $rawIndex = $post['index' . $j] ?? '0';
            $index[$j] = is_string($rawIndex) || is_int($rawIndex) ? (string) $rawIndex : '0';
            $rawType = $post['type' . $j] ?? '0';
            $type[$j] = is_string($rawType) || is_int($rawType) ? (string) $rawType : '0';
        }

        return [
            'offeringTeam' => $offeringTeam,
            'listeningTeam' => $listeningTeam,
            'switchCounter' => $switchCounter,
            'fieldsCounter' => $fieldsCounter,
            'userSendsCash' => $userSendsCash,
            'partnerSendsCash' => $partnerSendsCash,
            'check' => $check,
            'contract' => $contract,
            'index' => $index,
            'type' => $type,
        ];
    }

    /**
     * Redirects (never returns) unless the posted partner is the exact stored name of a real franchise.
     */
    private function requireKnownPartner(string $listeningTeam, string $sessionTeam): void
    {
        // The posted text is saved on the offer as typed. The lookup ignores case and
        // trailing spaces, so finding a row is not enough: the spelling must match too.
        $partner = $this->teamIdentityRepo->getTeamByName($listeningTeam);
        if ($partner === null
            || $partner['team_name'] !== $listeningTeam
            || !\League\League::isRealFranchise($partner['teamid'])
        ) {
            $this->auditLogger->warning('trade_offer_unknown_partner', [
                'post' => $listeningTeam,
                'session' => $sessionTeam,
            ]);
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=reviewtrade&error=' . rawurlencode('That trade partner does not exist. Pick a team from the list.'));
        }
    }

    /**
     * @param array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>, check: array<int, string|null>, contract: array<int, string>, index: array<int, string>, type: array<int, string>} $tradeData
     */
    private function finishSubmittedOffer(array $tradeData): never
    {
        $this->auditLogger->info('trade_offer_created', [
            'offering_team' => $tradeData['offeringTeam'],
            'listening_team' => $tradeData['listeningTeam'],
        ]);
        EventLogger::setAction('trade_offer_submitted');
        \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=reviewtrade&result=offer_sent');
    }

    /**
     * @param array{offeringTeam: string, listeningTeam: string, switchCounter: int, fieldsCounter: int, userSendsCash: array<int, int>, partnerSendsCash: array<int, int>, check: array<int, string|null>, contract: array<int, string>, index: array<int, string>, type: array<int, string>} $tradeData
     * @param array{success: false, error?: string, errors?: array<string>, capData?: array{valid: bool, errors: array<string>, userPostTradeCapTotal: int, partnerPostTradeCapTotal: int}, tradeText?: string, tradeOfferId?: int} $result
     */
    private function redirectFailedOffer(array $tradeData, array $result): never
    {
        $fieldsCounter = $tradeData['fieldsCounter'];
        $check = $tradeData['check'];
        $type = $tradeData['type'];
        $index = $tradeData['index'];
        $userSendsCash = $tradeData['userSendsCash'];
        $partnerSendsCash = $tradeData['partnerSendsCash'];

        $checkedItems = [];
        for ($j = 0; $j < $fieldsCounter; $j++) {
            if (($check[$j] ?? null) === 'on') {
                $itemKey = ($type[$j] ?? '0') . ':' . ($index[$j] ?? '0');
                $checkedItems[$itemKey] = true;
            }
        }
        $_SESSION['tradeFormData'] = [
            'checkedItems' => $checkedItems,
            'userSendsCash' => $userSendsCash,
            'partnerSendsCash' => $partnerSendsCash,
        ];

        $errors = isset($result['errors']) && is_array($result['errors']) ? $result['errors'] : [];
        $error = is_string($result['error'] ?? null)
            ? $result['error']
            : ($errors !== [] ? implode('; ', $errors) : 'Unknown error');
        \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=offertrade&partner=' . rawurlencode($tradeData['listeningTeam']) . '&error=' . rawurlencode($error));
    }

    /**
     * @see TradingControllerInterface::acceptTradeOffer()
     *
     * @param array<string, mixed> $post
     */
    public function acceptTradeOffer(mixed $user, array $post): void
    {
        if (!$this->nukeCompat->isUser($user)) {
            $this->nukeCompat->loginBox();
            return;
        }

        if (!\Security\CsrfGuard::validateSubmittedToken('trade_accept')) {
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&error=' . rawurlencode('Invalid or expired form submission. Please try again.'));
        }

        $offerRaw = $post['offer'] ?? null;

        if (!is_numeric($offerRaw)) {
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=reviewtrade');
        }

        $offerId = (int) $offerRaw;

        $tradeRows = $this->offerRepository->getTradesByOfferId($offerId);

        if ($tradeRows === []) {
            \Utilities\HtmxHelper::redirect($this->missingOfferRedirectUrl($offerId, $this->resolveActingTeam()));
        }

        // Authz identity comes from the authenticated session, never POST. The execution
        // service enforces that this team is a party (IDOR gate) and runs N-party
        // cap/roster validation before any write.
        $actingTeam = $this->resolveActingTeam();

        try {
            $result = $this->executionService->validateAndExecute($offerId, $actingTeam);

            if ($result['success']) {
                EventLogger::setAction('trade_offer_accepted');
                \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=reviewtrade&result=trade_accepted');
            } else {
                \Utilities\HtmxHelper::redirect($this->acceptFailureUrl($result, $offerId, $actingTeam));
            }
        } catch (\Exception $e) {
            $this->tradeLogger->error('Failed to process trade', ['error' => $e->getMessage()]);
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=reviewtrade&result=accept_error&error=' . rawurlencode(TradeExecutionServiceInterface::TRY_AGAIN_ERROR));
        }
    }

    /**
     * Redirect URL for an accept of an offer with no rows. A sweep may have removed it, in
     * which case the acting team has a note explaining why.
     */
    public function missingOfferRedirectUrl(int $offerId, string $actingTeam): string
    {
        $result = $this->autoReject->hasNote($offerId, $actingTeam) ? 'auto_rejected' : 'already_processed';

        return '/ibl5/modules.php?name=Trading&op=reviewtrade&result=' . $result;
    }

    /**
     * A failed accept of an offer that is already gone goes where a missing offer goes, so the
     * GM lands on the note when they have one. Other failures use acceptFailureRedirectUrl().
     *
     * @param array{success: bool, error?: string, errors?: list<string>, notice?: string, storytext?: string, storytitle?: string} $result
     */
    public function acceptFailureUrl(array $result, int $offerId, string $actingTeam): string
    {
        if (($result['error'] ?? null) === TradeProcessorInterface::NO_TRADE_DATA_ERROR) {
            return $this->missingOfferRedirectUrl($offerId, $actingTeam);
        }

        return self::acceptFailureRedirectUrl($result);
    }

    /**
     * Redirect URL for a failed accept. The empty-pending-rows error (the trade was
     * already processed, declined, or withdrawn) maps to the already_processed
     * alert; every other failure keeps the generic accept_error alert plus message.
     *
     * @param array{success: bool, error?: string, errors?: list<string>, notice?: string, storytext?: string, storytitle?: string} $result
     */
    public static function acceptFailureRedirectUrl(array $result): string
    {
        if (($result['error'] ?? null) === TradeExecutionServiceInterface::OFFER_AUTO_REJECTED_ERROR) {
            return '/ibl5/modules.php?name=Trading&op=reviewtrade&result=auto_rejected';
        }

        if (($result['error'] ?? null) === TradeProcessorInterface::NO_TRADE_DATA_ERROR) {
            return '/ibl5/modules.php?name=Trading&op=reviewtrade&result=already_processed';
        }

        $errors = isset($result['errors']) && is_array($result['errors']) ? $result['errors'] : [];
        $errorMsg = is_string($result['error'] ?? null)
            ? ($result['error'] ?? '')
            : ($errors !== [] ? implode('; ', $errors) : 'Unknown error');

        return '/ibl5/modules.php?name=Trading&op=reviewtrade&result=accept_error&error=' . rawurlencode($errorMsg);
    }

    /**
     * @see TradingControllerInterface::rejectTradeOffer()
     *
     * @param array<string, mixed> $post
     */
    public function rejectTradeOffer(mixed $user, array $post): void
    {
        if (!$this->nukeCompat->isUser($user)) {
            $this->nukeCompat->loginBox();
            return;
        }

        if (!\Security\CsrfGuard::validateSubmittedToken('trade_reject')) {
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&error=' . rawurlencode('Invalid or expired form submission. Please try again.'));
        }

        $offerRaw = $post['offer'] ?? null;

        if (!is_numeric($offerRaw)) {
            $this->tradeLogger->warning('Missing offer ID in POST data');
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=reviewtrade');
        }

        $offerId = (int) $offerRaw;

        // Decision, mutation, audit and notification all live in the service, which
        // RETURNS its verdict instead of exiting — that is what makes the authz gate
        // (and its non-mutation guarantee) unit-assertable. See
        // Trading\Contracts\TradeDecisionServiceInterface.
        $verdict = $this->decisionService->reject($offerId, $this->resolveActingTeam());

        \Utilities\HtmxHelper::redirect($verdict['redirect']);
    }

    /**
     * @see TradingControllerInterface::dismissTradeNote()
     *
     * @param array<string, mixed> $post
     */
    public function dismissTradeNote(mixed $user, array $post): void
    {
        if (!$this->nukeCompat->isUser($user)) {
            $this->nukeCompat->loginBox();
            return;
        }

        if (!\Security\CsrfGuard::validateSubmittedToken('trade_dismiss')) {
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&error=' . rawurlencode('Invalid or expired form submission. Please try again.'));
        }

        $offerRaw = $post['offer'] ?? null;

        if (!is_numeric($offerRaw)) {
            \Utilities\HtmxHelper::redirect('/ibl5/modules.php?name=Trading&op=reviewtrade');
        }

        // The acting team comes from the session; no team name is read from the POST data.
        $dismissed = $this->autoReject->dismiss((int) $offerRaw, $this->resolveActingTeam());

        \Utilities\HtmxHelper::redirect(
            '/ibl5/modules.php?name=Trading&op=reviewtrade&result=' . ($dismissed ? 'note_dismissed' : 'note_missing')
        );
    }

    private function renderTradeReview(string $username): void
    {
        $pageData = $this->service->getTradeReviewPageData($username);
        $pageData['result'] = $this->queryString('result');
        $pageData['error'] = $this->queryString('error');
        \PageLayout\PageLayout::header();
        $responder = new \Api\Response\HtmlResponder();
        $responder->html($this->view->renderTradeReview($pageData));
        \PageLayout\PageLayout::footer();
    }

    private function queryString(string $key): ?string
    {
        return isset($_GET[$key]) && is_string($_GET[$key]) ? $_GET[$key] : null;
    }

    private function renderTradeOffer(string $username, ?string $partner): void
    {
        $pageData = $this->service->getTradeOfferPageData($username, $partner ?? '');
        $pageData['result'] = isset($_GET['result']) && is_string($_GET['result']) ? $_GET['result'] : null;
        $pageData['error'] = isset($_GET['error']) && is_string($_GET['error']) ? $_GET['error'] : null;
        $pageData['previousFormData'] = $_SESSION['tradeFormData'] ?? null;
        unset($_SESSION['tradeFormData']);
        \PageLayout\PageLayout::header();
        $responder = new \Api\Response\HtmlResponder();
        $responder->html($this->view->renderTradeOfferForm($pageData));
        \PageLayout\PageLayout::footer();
    }
}
