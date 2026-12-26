<?php

declare(strict_types=1);

global $authService, $prefix, $user;
/** @var \Auth\AuthService $authService */

$phpSelfGuard = $_SERVER['PHP_SELF'] ?? '';
if (stripos(is_string($phpSelfGuard) ? $phpSelfGuard : '', "modules.php") === false) {
    die("You can't access this file directly...");
}

$factory = \Module\ModuleServices::current()->factory(\Module\Factories\PlayerFactory::class);
$nukeCompat = \Module\ModuleServices::current()->nukeCompat();

$module_name = basename(dirname(__FILE__));

// Legacy globals previously populated by ConfigBootstrap::extractRequestToGlobals().
// PR2 narrowed that extraction to a 2-key allowlist (newlang, redirect), so module
// inputs are now read from $_REQUEST explicitly here.
$pa       = is_string($_REQUEST['pa']       ?? null) ? $_REQUEST['pa']       : '';
$pid      = is_string($_REQUEST['pid']      ?? null) ? $_REQUEST['pid']      : null;
$pageView = is_string($_REQUEST['pageView'] ?? null) ? $_REQUEST['pageView'] : null;

$pagetitle = "- Player Archives";

switch ($pa) {

    case "negotiate":
        // backlog#2688: extensions are IBL-only. The refusal redirect lands here.
        if (\Module\ModuleServices::current()->leagueContext()->isOlympics()) {
            PageLayout\PageLayout::header();
            echo '<div role="alert" class="d-alert d-alert-error mb-4">'
                . \Security\HtmlSanitizer::e(\Extension\ExtensionController::OLYMPICS_REFUSAL_MESSAGE)
                . '</div>';
            PageLayout\PageLayout::footer();
            break;
        }
        $actionController = $factory->actionController();
        $username = $authService->getUsername() ?? '';
        $serverName = $_SERVER['SERVER_NAME'] ?? null;
        $debugCookie = $_COOKIE[\Debug\DebugSession::COOKIE_NAME] ?? null;
        $debugSession = \Debug\DebugSession::forRequest(
            $username,
            is_string($serverName) ? $serverName : null,
            is_string($debugCookie) ? $debugCookie : null,
        );
        PageLayout\PageLayout::header();
        echo $actionController->renderNegotiation(
            intval($pid),
            $username,
            is_string($prefix) ? $prefix : '',
            $debugSession->isViewAllExtensionsEnabled(),
        );
        PageLayout\PageLayout::footer();
        break;

    case "rookieoption":
        // backlog#2688: rookie options are IBL-only. The refusal redirect lands here.
        if (\Module\ModuleServices::current()->leagueContext()->isOlympics()) {
            PageLayout\PageLayout::header();
            echo '<div role="alert" class="d-alert d-alert-error mb-4">'
                . \Security\HtmlSanitizer::e(\RookieOption\RookieOptionController::OLYMPICS_REFUSAL_MESSAGE)
                . '</div>';
            PageLayout\PageLayout::footer();
            break;
        }
        $actionController = $factory->actionController();
        $username = $authService->getUsername() ?? '';
        PageLayout\PageLayout::header();
        echo $actionController->renderRookieOption(
            (int) $pid,
            $username,
            is_string($_GET['error'] ?? null) ? $_GET['error'] : null,
            is_string($_GET['result'] ?? null) ? $_GET['result'] : null,
            is_string($_GET['from'] ?? null) ? $_GET['from'] : null,
        );
        PageLayout\PageLayout::footer();
        break;

    case "processrookieoption":
        $rookieController = $factory->rookieOptionController();
        $redirectUrl = $rookieController->handleSubmission(
            static fn (): bool => $nukeCompat->isUser($user),
            static fn (): bool => \Security\CsrfGuard::validateSubmittedToken('rookie_option'),
            static function () use ($user, $authService, $nukeCompat): string {
                $nukeCompat->cookieDecode($user);
                return $authService->getUsername() ?? '';
            },
            $_POST,
        );
        if ($redirectUrl === null) {
            $nukeCompat->loginBox();
        } else {
            \Utilities\HtmxHelper::redirect($redirectUrl);
        }
        break;

    case "showpage":
        $pageController = $factory->pageController();
        $username = $authService->getUsername() ?? '';
        $pageHtml = $pageController->showPage($pid, $pageView, $username);
        if ($pageController->responseStatus() !== 200) {
            http_response_code($pageController->responseStatus());
        }
        PageLayout\PageLayout::header();
        echo $pageHtml;
        PageLayout\PageLayout::footer();
        break;

    default:
        // No (or unrecognized) action: the Player module has no landing view, but
        // a bare `?name=Player` request must still paint content — a blank 200
        // body fails Lighthouse with NO_FCP. Render page chrome with a notice.
        PageLayout\PageLayout::header();
        echo '<div class="ibl-alert ibl-alert--info">No player selected. Choose a player from a roster, leaderboard, or search to view their archives.</div>';
        echo '<a href="index.php" class="ibl-btn ibl-btn--primary mt-2 inline-block">Return to Home</a>';
        PageLayout\PageLayout::footer();
        break;
}
