<?php

declare(strict_types=1);

namespace Tests\Navigation\Views;

use Navigation\Contracts\LoginFormViewInterface;
use Navigation\Views\LoginFormView;
use PHPUnit\Framework\TestCase;

class LoginFormViewTest extends TestCase
{
    private LoginFormView $view;

    protected function setUp(): void
    {
        $this->view = new LoginFormView();
    }

    public function testImplementsLoginFormViewInterface(): void
    {
        $this->assertTrue(
            (new \ReflectionClass(LoginFormView::class))->implementsInterface(LoginFormViewInterface::class),
        );
    }

    public function testDesktopVariantHasDesktopSizingClasses(): void
    {
        $html = $this->view->render('desktop', '/ibl5/index.php');

        $this->assertStringContainsString('id="nav-username"', $html);
        $this->assertStringContainsString('id="nav-password"', $html);
        $this->assertStringContainsString('nav-login-input', $html);
        $this->assertStringContainsString('w-4 h-4', $html);
    }

    public function testMobileVariantHasMobileSizingClasses(): void
    {
        $html = $this->view->render('mobile', '/ibl5/index.php');

        $this->assertStringContainsString('id="mobile-nav-username"', $html);
        $this->assertStringContainsString('id="mobile-nav-password"', $html);
        $this->assertStringContainsString('nav-login-input', $html);
        $this->assertStringContainsString('w-5 h-5', $html);
    }

    public function testPasswordInputRequestsCurrentPasswordAutocomplete(): void
    {
        foreach (['desktop' => 'nav', 'mobile' => 'mobile-nav'] as $variant => $idPrefix) {
            $html = $this->view->render($variant, '/ibl5/index.php');

            $count = preg_match_all('/<input\b[^>]*\btype="password"[^>]*>/', $html, $matches);

            $this->assertSame(1, $count, $variant);
            $this->assertStringContainsString('id="' . $idPrefix . '-password"', $matches[0][0], $variant);
            $this->assertStringContainsString('autocomplete="current-password"', $matches[0][0], $variant);
        }
    }

    public function testCsrfTokenPresent(): void
    {
        $html = $this->view->render('desktop', '/ibl5/index.php');

        $this->assertStringContainsString('csrf', $html);
    }

    public function testRedirectQueryFieldPresent(): void
    {
        $html = $this->view->render('desktop', '/ibl5/index.php?name=Standings');

        $this->assertStringContainsString('name="redirect_query"', $html);
        $this->assertStringContainsString('name=Standings', $html);
    }

    public function testHostileRedirectQueryEscapedExactlyOnce(): void
    {
        $html = $this->view->render('desktop', '/x?a="><script>');

        $this->assertStringContainsString('name="redirect_query" value="a=&quot;&gt;&lt;script&gt;"', $html);
        $this->assertStringNotContainsString('<script>', $html);
        $this->assertStringNotContainsString('&amp;quot;', $html);
    }
}
