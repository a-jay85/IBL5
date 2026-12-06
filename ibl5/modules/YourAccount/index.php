<?php

declare(strict_types=1);

if (!defined('MODULE_FILE')) {
    die("You can't access this file directly...");
}

$module_name = basename(dirname(__FILE__));

global $authService, $user;
/** @var \Auth\Contracts\AuthServiceInterface $authService */
$nukeCompat = \Module\ModuleServices::current()->nukeCompat();

// Legacy globals previously populated by ConfigBootstrap::extractRequestToGlobals().
// PR2 narrowed that extraction to a 2-key allowlist (newlang, redirect), so module
// inputs are now read from $_REQUEST explicitly here.
$op            = is_string($_REQUEST['op']            ?? null) ? $_REQUEST['op']            : '';
$username      = is_string($_REQUEST['username']      ?? null) ? $_REQUEST['username']      : '';
$user_password = is_string($_REQUEST['user_password'] ?? null) ? $_REQUEST['user_password'] : '';
$stop          = is_string($_REQUEST['stop']          ?? null) ? $_REQUEST['stop']          : '';

if ($username !== '' && preg_match('/[^a-zA-Z0-9_-]/', $username) === 1) {
    die("Illegal username...");
}

$siteUrl = is_string($nukeurl ?? null) ? $nukeurl : '';
$siteName = is_string($sitename ?? null) ? $sitename : '';
$adminMail = is_string($adminmail ?? null) ? $adminmail : '';
$minPasswordLength = is_numeric($minpass ?? null) ? (int) $minpass : 5;

// Wire dependencies
$factory = \Module\ModuleServices::current()->factory(\Module\Factories\YourAccountFactory::class);
$service = $factory->service(
    $siteUrl,
    $siteName,
    $adminMail,
    $minPasswordLength,
);
$accountView = $factory->view();

switch ($op) {
    case 'logout':
        $service->logout();
        // Clear legacy cookie
        setcookie('user', '', [
            'expires' => 1,
            'path' => '/',
            'secure' => (isset($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off'),
            'httponly' => true,
            'samesite' => 'Strict',
        ]);
        $user = '';
        $cookie = '';
        $_SESSION['flash_success'] = 'You have successfully logged out.';
        header('Location: index.php');
        exit;

    case 'login':
        if (!\Security\CsrfGuard::validateSubmittedToken('login')) {
            header("Location: modules.php?name={$module_name}&stop=1");
            die();
        }
        $loginUsername = $username;
        $loginPassword = $user_password !== '' ? \Auth\SubmittedPassword::normalize($user_password) : '';
        $redirectQuery = $_POST['redirect_query'] ?? '';
        if (is_string($redirectQuery) && $redirectQuery !== '') {
            $_SESSION['redirect_after_login'] = $redirectQuery;
        }
        $rememberMe = isset($_POST['remember_me']) && $_POST['remember_me'] === '1';
        $clientIp = is_string($_SERVER['REMOTE_ADDR'] ?? null) ? $_SERVER['REMOTE_ADDR'] : '';
        $result = $service->attemptLogin($loginUsername, $loginPassword, $rememberMe, $clientIp);
        if ($result['success']) {
            $redirectUrl = buildRedirectUrl() ?? $service->getTeamRedirectUrl($loginUsername) ?? 'index.php';
            header('Location: ' . $redirectUrl);
        } else {
            if ($result['error'] !== null) {
                $_SESSION['login_error'] = $result['error'];
                header("Location: modules.php?name={$module_name}");
            } else {
                header("Location: modules.php?name={$module_name}&stop=1");
            }
        }
        exit;

    case 'finish':
        if (!\Security\CsrfGuard::validateSubmittedToken('register')) {
            header("Location: modules.php?name={$module_name}&op=new_user");
            die();
        }
        $signupGuard = new \YourAccount\SignupBotGuard(new \Clock\SystemClock());
        $signupRenderedAt = $_SESSION[\YourAccount\SignupBotGuard::SESSION_KEY] ?? null;
        unset($_SESSION[\YourAccount\SignupBotGuard::SESSION_KEY]);
        $signupBlockReason = $signupGuard->evaluate($signupRenderedAt, $_POST[\YourAccount\SignupBotGuard::HONEYPOT_FIELD] ?? null);
        if ($signupBlockReason !== null) {
            \EventLog\EventLogger::setAction($signupBlockReason);
            header("Location: modules.php?name={$module_name}&op=new_user");
            die();
        }
        $regUsername = isset($_POST['username']) && is_string($_POST['username']) ? $_POST['username'] : '';
        $regUsername = substr(htmlspecialchars(str_replace("\'", "'", trim($regUsername)), ENT_QUOTES, 'UTF-8'), 0, 25);
        $regUsername = rtrim($regUsername, '\\');
        $regEmail = isset($_POST['user_email']) && is_string($_POST['user_email']) ? trim($_POST['user_email']) : '';
        $regPw1 = isset($_POST['user_password']) && is_string($_POST['user_password']) ? \Auth\SubmittedPassword::normalize($_POST['user_password']) : '';
        $regPw2 = isset($_POST['user_password2']) && is_string($_POST['user_password2']) ? \Auth\SubmittedPassword::normalize($_POST['user_password2']) : '';
        $result = $service->registerUser($regUsername, $regEmail, $regPw1, $regPw2);
        PageLayout\PageLayout::header();
        if ($result['success']) {
            \EventLog\EventLogger::setAction('user_registered');
            echo $accountView->renderRegistrationCompletePage($siteName);
        } else {
            echo $accountView->renderRegistrationErrorPage((string) $result['error']);
        }
        PageLayout\PageLayout::footer();
        break;

    case 'mailpasswd':
        if (!\Security\CsrfGuard::validateSubmittedToken('forgot_password')) {
            header("Location: modules.php?name={$module_name}&op=pass_lost");
            die();
        }
        $resetEmail = isset($_POST['user_email']) && is_string($_POST['user_email']) ? trim($_POST['user_email']) : '';
        $result = $service->requestPasswordReset($resetEmail);
        PageLayout\PageLayout::header();
        if ($result['success']) {
            echo $accountView->renderResetEmailSentPage();
        } else {
            echo $accountView->renderPasswordResetErrorPage((string) $result['error']);
        }
        PageLayout\PageLayout::footer();
        break;

    case 'do_reset_password':
        if (!\Security\CsrfGuard::validateSubmittedToken('reset_password')) {
            header("Location: modules.php?name={$module_name}&op=pass_lost");
            die();
        }
        $rpSelector = isset($_POST['selector']) && is_string($_POST['selector']) ? trim($_POST['selector']) : '';
        $rpToken = isset($_POST['token']) && is_string($_POST['token']) ? trim($_POST['token']) : '';
        $rpPw1 = isset($_POST['new_password']) && is_string($_POST['new_password']) ? \Auth\SubmittedPassword::normalize($_POST['new_password']) : '';
        $rpPw2 = isset($_POST['new_password2']) && is_string($_POST['new_password2']) ? \Auth\SubmittedPassword::normalize($_POST['new_password2']) : '';
        $result = $service->resetPassword($rpSelector, $rpToken, $rpPw1, $rpPw2);
        PageLayout\PageLayout::header();
        if ($result['success']) {
            echo $accountView->renderPasswordResetSuccessPage();
        } else {
            echo $accountView->renderPasswordResetErrorPage((string) $result['error']);
        }
        PageLayout\PageLayout::footer();
        break;

    case 'pass_lost':
        if ($nukeCompat->isUser($user)) {
            $redirectUrl = $service->getTeamRedirectUrl($authService->getUsername() ?? '');
            header('Location: ' . ($redirectUrl ?? 'index.php'));
            exit;
        }
        PageLayout\PageLayout::header();
        echo $accountView->renderForgotPasswordPage();
        PageLayout\PageLayout::footer();
        break;

    case 'new_user':
        if ($nukeCompat->isUser($user)) {
            $redirectUrl = $service->getTeamRedirectUrl($authService->getUsername() ?? '');
            header('Location: ' . ($redirectUrl ?? 'index.php'));
            exit;
        }
        PageLayout\PageLayout::header();
        echo $accountView->renderRegisterPage();
        $_SESSION[\YourAccount\SignupBotGuard::SESSION_KEY] = (new \YourAccount\SignupBotGuard(new \Clock\SystemClock()))->renderStamp();
        PageLayout\PageLayout::footer();
        break;

    case 'activate':
        // Legacy activation route — redirect to confirm_email if selector/token present
        if (isset($_GET['selector']) && isset($_GET['token'])) {
            $ceSelector = is_string($_GET['selector']) ? trim($_GET['selector']) : '';
            $ceToken = is_string($_GET['token']) ? trim($_GET['token']) : '';
            $result = $service->confirmEmail($ceSelector, $ceToken);
            PageLayout\PageLayout::header();
            if ($result['success']) {
                echo $accountView->renderActivationSuccessPage((string) $result['username']);
            } else {
                echo $accountView->renderActivationErrorPage((string) $result['error']);
            }
            PageLayout\PageLayout::footer();
            die();
        }
        // Fallback for remaining legacy activation links
        PageLayout\PageLayout::header();
        echo $accountView->renderActivationErrorPage('expired');
        PageLayout\PageLayout::footer();
        break;

    case 'confirm_email':
        $ceSelector = isset($_GET['selector']) && is_string($_GET['selector']) ? trim($_GET['selector']) : '';
        $ceToken = isset($_GET['token']) && is_string($_GET['token']) ? trim($_GET['token']) : '';
        $result = $service->confirmEmail($ceSelector, $ceToken);
        PageLayout\PageLayout::header();
        if ($result['success']) {
            echo $accountView->renderActivationSuccessPage((string) $result['username']);
        } else {
            echo $accountView->renderActivationErrorPage((string) $result['error']);
        }
        PageLayout\PageLayout::footer();
        break;

    case 'reset_password':
        if ($nukeCompat->isUser($user)) {
            header("Location: modules.php?name={$module_name}");
            die();
        }
        $rpSelector = isset($_GET['selector']) && is_string($_GET['selector']) ? trim($_GET['selector']) : '';
        $rpToken = isset($_GET['token']) && is_string($_GET['token']) ? trim($_GET['token']) : '';
        if ($rpSelector === '' || $rpToken === '') {
            header("Location: modules.php?name={$module_name}&op=pass_lost");
            die();
        }
        PageLayout\PageLayout::header();
        echo $accountView->renderResetPasswordPage($rpSelector, $rpToken);
        PageLayout\PageLayout::footer();
        break;

    default:
        if (!$nukeCompat->isUser($user)) {
            PageLayout\PageLayout::header();
            $errorMessage = null;
            if (isset($_SESSION['login_error']) && is_string($_SESSION['login_error'])) {
                $errorMessage = $_SESSION['login_error'];
                unset($_SESSION['login_error']);
            } elseif ($stop !== '') {
                $errorMessage = 'Login was incorrect. Please try again.';
            }
            echo $accountView->renderLoginPage($errorMessage);
            PageLayout\PageLayout::footer();
        } else {
            $nukeCompat->cookieDecode($user);
            $redirectUrl = $service->getTeamRedirectUrl($authService->getUsername() ?? '');
            header('Location: ' . ($redirectUrl ?? 'index.php'));
            exit;
        }
        break;
}
