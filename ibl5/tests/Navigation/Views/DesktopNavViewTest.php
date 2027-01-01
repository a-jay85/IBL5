<?php

declare(strict_types=1);

namespace Tests\Navigation\Views;

use Navigation\Contracts\DesktopNavViewInterface;
use Navigation\NavigationConfig;
use Navigation\Views\DesktopNavView;
use Navigation\Views\LoginFormView;
use Navigation\Views\TeamsDropdownView;
use PHPUnit\Framework\TestCase;

class DesktopNavViewTest extends TestCase
{
    public function testImplementsDesktopNavViewInterface(): void
    {
        $this->assertTrue(
            (new \ReflectionClass(DesktopNavView::class))->implementsInterface(DesktopNavViewInterface::class),
        );
    }

    private function createView(
        bool $isLoggedIn = true,
        ?string $username = 'TestUser',
        string $currentLeague = 'ibl',
        bool $isDevelopment = false,
    ): DesktopNavView {
        $config = new NavigationConfig(
            isLoggedIn: $isLoggedIn,
            username: $username,
            currentLeague: $currentLeague,
            isDevelopment: $isDevelopment,
            requestUri: '/ibl5/index.php',
        );

        return new DesktopNavView($config, new LoginFormView(), new TeamsDropdownView());
    }

    /**
     * @return array{links: list<array{label: string, url: string}>, icon: string}
     */
    private function sampleMenuData(): array
    {
        return [
            'icon' => '<svg class="w-6 h-6"></svg>',
            'links' => [
                ['label' => 'Standings', 'url' => 'modules.php?name=Standings'],
                ['label' => 'Schedule', 'url' => 'modules.php?name=Schedule'],
            ],
        ];
    }

    public function testRenderDropdownWithTitleAndLinks(): void
    {
        $view = $this->createView();
        $html = $view->render(
            ['Season' => $this->sampleMenuData()],
            null,
            [['label' => 'Logout', 'url' => 'modules.php?name=YourAccount&op=logout']],
        );

        $this->assertStringContainsString('Season', $html);
        $this->assertStringContainsString('Standings', $html);
        $this->assertStringContainsString('Schedule', $html);
    }

    public function testBadgeRendering(): void
    {
        $view = $this->createView();
        $menuData = [
            'icon' => '',
            'links' => [
                ['label' => 'Draft', 'url' => 'modules.php?name=Draft', 'badge' => 'LIVE'],
            ],
        ];
        $html = $view->render(
            ['My Team' => $menuData],
            null,
            [['label' => 'Logout', 'url' => 'modules.php?name=YourAccount&op=logout']],
        );

        $this->assertStringContainsString('LIVE', $html);
        $this->assertStringContainsString('nav-badge', $html);
        $this->assertStringContainsString('<span class="ibl-chip nav-badge">LIVE</span>', $html);
    }

    public function testExternalLinkIcon(): void
    {
        $view = $this->createView();
        $menuData = [
            'icon' => '',
            'links' => [
                ['label' => 'Discord', 'url' => 'https://discord.com', 'external' => true],
            ],
        ];
        $html = $view->render(
            ['Community' => $menuData],
            null,
            [['label' => 'Logout', 'url' => 'modules.php?name=YourAccount&op=logout']],
        );

        $this->assertStringContainsString('target="_blank"', $html);
        $this->assertStringContainsString('noopener noreferrer', $html);
    }

    public function testRawHtmlLinks(): void
    {
        $view = $this->createView();
        $menuData = [
            'icon' => '',
            'links' => [
                ['rawHtml' => 'Waivers: <a href="modules.php?name=Waivers">Add</a>'],
            ],
        ];
        $html = $view->render(
            ['My Team' => $menuData],
            null,
            [['label' => 'Logout', 'url' => 'modules.php?name=YourAccount&op=logout']],
        );

        $this->assertStringContainsString('Waivers:', $html);
        $this->assertStringContainsString('span class="nav-dropdown-item"', $html);
    }

    public function testDevSwitchHiddenForNonAdmin(): void
    {
        $view = $this->createView(username: 'RegularUser', isDevelopment: true);
        $html = $view->renderDevSwitch();

        $this->assertSame('', $html);
    }

    public function testDevSwitchTargetFollowsServerEnvironment(): void
    {
        $development = $this->createView(username: 'A-Jay', isDevelopment: true)->renderDevSwitch();
        $this->assertStringContainsString('title="Switch to production"', $development);
        $this->assertStringContainsString('href="https://www.iblhoops.net/ibl5/index.php"', $development);

        $server = $this->createView(username: 'A-Jay', isDevelopment: false)->renderDevSwitch();
        $this->assertStringContainsString('title="Switch to localhost"', $server);
        $this->assertStringContainsString('href="http://localhost/ibl5/index.php"', $server);
    }

    // --- Account Merge Tests ---

    public function testLogoutFooterAppearsInMyTeamDropdown(): void
    {
        $view = $this->createView(isLoggedIn: true, username: 'A-Jay');
        $html = $view->render(
            [],
            $this->sampleMenuData(),
            [['label' => 'Logout', 'url' => 'modules.php?name=YourAccount&op=logout', 'noBoost' => true]],
        );

        $this->assertStringContainsString('A-Jay', $html);
        // Logout link inside the footer
        $this->assertStringContainsString('modules.php?name=YourAccount&amp;op=logout', $html);
    }

    public function testSectionLabelsUseNavSectionLabelClass(): void
    {
        $view = $this->createView(isLoggedIn: true, username: 'A-Jay');
        $html = $view->render(
            ['Season' => $this->sampleMenuData()],
            $this->sampleMenuData(),
            [['label' => 'Logout', 'url' => 'modules.php?name=YourAccount&op=logout', 'noBoost' => true]],
        );

        $this->assertStringContainsString('<div class="nav-section-label">A-Jay</div>', $html);
        $this->assertStringContainsString('<label for="desktop-league-select" class="nav-section-label">League</label>', $html);
        $this->assertStringNotContainsString('tracking-widest uppercase text-gray-500', $html);
    }

    public function testAccountDropdownSuppressedWhenMyTeamMenuPresent(): void
    {
        $view = $this->createView(isLoggedIn: true, username: 'A-Jay');
        $html = $view->render(
            [],
            $this->sampleMenuData(),
            [['label' => 'Logout', 'url' => 'modules.php?name=YourAccount&op=logout', 'noBoost' => true]],
        );

        // Username must not appear as a standalone dropdown button label; it
        // should only appear inside the My Team dropdown logout footer.
        $this->assertSame(1, substr_count($html, 'A-Jay'));
        // No account-dropdown divider either
        $this->assertStringNotContainsString('w-px h-6 bg-white/10 mx-2', $html);
    }

    public function testAccountDropdownRenderedForGuest(): void
    {
        $view = $this->createView(isLoggedIn: false, username: null);
        $html = $view->render(
            [],
            null,
            [
                ['label' => 'Sign Up', 'url' => 'modules.php?name=YourAccount&op=new_user'],
                ['label' => 'Forgot Password', 'url' => 'modules.php?name=YourAccount&op=pass_lost'],
            ],
        );

        $this->assertStringContainsString('Login', $html);
        $this->assertStringContainsString('Sign Up', $html);
        $this->assertStringContainsString('Forgot Password', $html);
        // Guests never see the logout footer
        $this->assertStringNotContainsString('modules.php?name=YourAccount&amp;op=logout', $html);
    }

    public function testDevSwitchHostileRequestUriEscapedExactlyOnce(): void
    {
        $config = new NavigationConfig(
            isLoggedIn: true,
            username: 'A-Jay',
            currentLeague: 'ibl',
            isDevelopment: false,
            requestUri: '/ibl5/?q="><script>',
        );
        $html = (new DesktopNavView($config, new LoginFormView(), new TeamsDropdownView()))->renderDevSwitch();

        $this->assertStringContainsString('href="http://localhost/ibl5/?q=&quot;&gt;&lt;script&gt;"', $html);
        $this->assertStringContainsString('title="Switch to localhost"', $html);
        $this->assertStringNotContainsString('<script>', $html);
        $this->assertStringNotContainsString('&amp;quot;', $html);
    }
}
