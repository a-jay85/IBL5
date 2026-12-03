<?php

declare(strict_types=1);

namespace Tests\YourAccount;

use Navigation\Views\LoginFormView;
use PHPUnit\Framework\TestCase;
use YourAccount\LoginView;
use YourAccount\PasswordResetView;
use YourAccount\RegistrationView;

/**
 * Login password inputs must accept every password that the registration and
 * password-reset forms let a GM set (a-jay85/IBL5-backlog#2115). The limits are
 * read from the rendered forms, so this test still holds when a limit changes.
 */
final class PasswordInputMaxlengthParityTest extends TestCase
{
    public function testEveryPasswordFormRendersItsPasswordInputs(): void
    {
        self::assertCount(1, $this->passwordInputs((new LoginView())->renderLoginPage(null)));
        self::assertCount(1, $this->passwordInputs((new LoginFormView())->render('desktop', '/ibl5/index.php')));
        self::assertCount(1, $this->passwordInputs((new LoginFormView())->render('mobile', '/ibl5/index.php')));
        self::assertCount(2, $this->passwordInputs((new RegistrationView())->renderRegisterPage()));
        self::assertCount(2, $this->passwordInputs((new PasswordResetView())->renderResetPasswordPage('sel123', 'tok123')));
    }

    public function testLoginPagePasswordAcceptsLongestNewPassword(): void
    {
        $this->assertAcceptsLongestNewPassword((new LoginView())->renderLoginPage(null), 'login page');
    }

    public function testNavLoginFormPasswordAcceptsLongestNewPassword(): void
    {
        foreach (['desktop', 'mobile'] as $variant) {
            $this->assertAcceptsLongestNewPassword(
                (new LoginFormView())->render($variant, '/ibl5/index.php'),
                'nav login form (' . $variant . ')'
            );
        }
    }

    private function assertAcceptsLongestNewPassword(string $loginHtml, string $label): void
    {
        $required = $this->longestNewPasswordLimit();
        $loginInputs = $this->passwordInputs($loginHtml);
        self::assertNotSame([], $loginInputs, $label . ' renders no password input');

        foreach ($loginInputs as $maxlength) {
            if ($maxlength === null) {
                continue; // no maxlength attribute: the browser accepts any length
            }
            self::assertNotNull(
                $required,
                $label . ' caps passwords at ' . $maxlength . ' but a new-password input has no cap'
            );
            self::assertGreaterThanOrEqual(
                $required,
                $maxlength,
                $label . ' caps passwords at ' . $maxlength . ', below the ' . $required
                . ' characters that registration or reset allows'
            );
        }
    }

    /**
     * @return int|null the largest new-password maxlength, or null when any new-password input has none
     */
    private function longestNewPasswordLimit(): ?int
    {
        $limits = array_merge(
            $this->passwordInputs((new RegistrationView())->renderRegisterPage()),
            $this->passwordInputs((new PasswordResetView())->renderResetPasswordPage('sel123', 'tok123'))
        );
        self::assertNotSame([], $limits, 'no new-password inputs rendered');

        $longest = 0;
        foreach ($limits as $limit) {
            if ($limit === null) {
                return null;
            }
            $longest = max($longest, $limit);
        }

        return $longest;
    }

    /**
     * @return list<int|null> one entry per type="password" input: its maxlength, or null when absent
     */
    private function passwordInputs(string $html): array
    {
        $doc = new \DOMDocument();
        $previous = libxml_use_internal_errors(true);
        $doc->loadHTML('<?xml encoding="UTF-8">' . $html);
        libxml_clear_errors();
        libxml_use_internal_errors($previous);

        $nodes = (new \DOMXPath($doc))->query('//input[@type="password"]');
        self::assertNotFalse($nodes);

        $result = [];
        foreach ($nodes as $node) {
            self::assertInstanceOf(\DOMElement::class, $node);
            if (!$node->hasAttribute('maxlength')) {
                $result[] = null;
                continue;
            }
            $raw = $node->getAttribute('maxlength');
            self::assertMatchesRegularExpression('/^\d+$/', $raw);
            $result[] = (int) $raw;
        }

        return $result;
    }
}
