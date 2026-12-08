<?php

declare(strict_types=1);

namespace Tests\YourAccount;

use PHPUnit\Framework\TestCase;
use YourAccount\RegistrationView;
use YourAccount\SignupBotGuard;

/**
 * @covers \YourAccount\RegistrationView
 */
final class RegistrationViewTest extends TestCase
{
    private RegistrationView $view;

    protected function setUp(): void
    {
        $this->view = new RegistrationView();
        if (session_status() === PHP_SESSION_NONE) {
            session_start();
        }
    }

    public function testRegistrationCompletePageEscapesSiteName(): void
    {
        $payload = '<script>alert(1)</script>';

        $html = $this->view->renderRegistrationCompletePage($payload);

        self::assertStringContainsString('&lt;script&gt;', $html);
        self::assertStringNotContainsString('<script>alert(1)</script>', $html);
        self::assertStringContainsString('Account Created', $html);
    }

    public function testRegistrationCompletePageContainsSiteName(): void
    {
        $html = $this->view->renderRegistrationCompletePage('MyLeague');

        self::assertStringContainsString('MyLeague', $html);
        self::assertStringContainsString('Account Created', $html);
    }

    public function testRegistrationErrorPageEscapesError(): void
    {
        $payload = '<script>alert(1)</script>';

        $html = $this->view->renderRegistrationErrorPage($payload);

        self::assertStringContainsString('&lt;script&gt;', $html);
        self::assertStringNotContainsString('<script>alert(1)</script>', $html);
        self::assertStringContainsString('d-alert-error', $html);
    }

    public function testRegistrationErrorPageAttributeBreakoutPrevented(): void
    {
        $payload = '"onload="alert(1)';

        $html = $this->view->renderRegistrationErrorPage($payload);

        self::assertStringNotContainsString('"onload="alert(1)', $html);
    }

    public function testRegisterPageContainsFormFields(): void
    {
        $html = $this->view->renderRegisterPage();

        self::assertStringContainsString('name="username"', $html);
        self::assertStringContainsString('name="user_email"', $html);
    }

    public function testRegisterPageIncludesCsrfTokenAndFinishOp(): void
    {
        $html = $this->view->renderRegisterPage();

        self::assertStringContainsString('name="_csrf_token"', $html);
        self::assertStringContainsString('name="op" value="finish"', $html);
    }

    public function testRegisterPageRendersHoneypotField(): void
    {
        $html = $this->view->renderRegisterPage();

        $previous = libxml_use_internal_errors(true);
        $doc = new \DOMDocument();
        $doc->loadHTML($html);
        libxml_clear_errors();
        libxml_use_internal_errors($previous);

        $xpath = new \DOMXPath($doc);
        $nodes = $xpath->query('//input[@name="' . SignupBotGuard::HONEYPOT_FIELD . '"]');
        self::assertInstanceOf(\DOMNodeList::class, $nodes);
        self::assertSame(1, $nodes->length);

        $input = $nodes->item(0);
        self::assertInstanceOf(\DOMElement::class, $input);
        self::assertSame('register-website', $input->getAttribute('id'));
        self::assertSame('text', $input->getAttribute('type'));
        self::assertSame('-1', $input->getAttribute('tabindex'));
        self::assertSame('off', $input->getAttribute('autocomplete'));
        self::assertSame('', $input->getAttribute('value'));

        $wrapper = $input->parentNode;
        self::assertInstanceOf(\DOMElement::class, $wrapper);
        self::assertSame('div', $wrapper->tagName);
        self::assertSame('sr-only', $wrapper->getAttribute('class'));
        self::assertSame('true', $wrapper->getAttribute('aria-hidden'));
    }

    public function testHoneypotSitsBetweenLastPasswordFieldAndSubmit(): void
    {
        $html = $this->view->renderRegisterPage();

        $password2 = strpos($html, 'id="register-password2"');
        $honeypot = strpos($html, 'id="register-website"');
        $submit = strpos($html, 'type="submit"');

        self::assertIsInt($password2);
        self::assertIsInt($honeypot);
        self::assertIsInt($submit);
        self::assertLessThan($honeypot, $password2);
        self::assertLessThan($submit, $honeypot);
    }
}
