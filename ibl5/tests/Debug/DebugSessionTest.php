<?php

declare(strict_types=1);

namespace Tests\Debug;

use Debug\DebugSession;
use PHPUnit\Framework\TestCase;
use Tests\Clock\FixedClock;

class DebugSessionTest extends TestCase
{
    protected function setUp(): void
    {
        $_SESSION = [];
    }

    protected function tearDown(): void
    {
        $_SESSION = [];
    }

    public function testForRequestBuildsSessionWithSameAdminRule(): void
    {
        $this->assertTrue(DebugSession::forRequest('A-Jay', true)->isDebugAdmin());
        $this->assertFalse(DebugSession::forRequest('A-Jay', false)->isDebugAdmin());
        $this->assertFalse(DebugSession::forRequest('someone', true)->isDebugAdmin());
    }

    public function testIsDebugAdminReturnsTrueForAJayOnLocalhost(): void
    {
        $session = new DebugSession('A-Jay', true);
        $this->assertTrue($session->isDebugAdmin());
    }

    public function testIsDebugAdminReturnsTrueForPlainLocalhost(): void
    {
        $session = new DebugSession('A-Jay', true);
        $this->assertTrue($session->isDebugAdmin());
    }

    public function testIsDebugAdminReturnsFalseForNonAJayUser(): void
    {
        $session = new DebugSession('SomeUser', true);
        $this->assertFalse($session->isDebugAdmin());
    }

    public function testIsDebugAdminReturnsFalseOffADevelopmentServer(): void
    {
        $session = new DebugSession('A-Jay', false);
        $this->assertFalse($session->isDebugAdmin());
    }

    public function testIsDebugAdminReturnsFalseForNullUsername(): void
    {
        $session = new DebugSession(null, true);
        $this->assertFalse($session->isDebugAdmin());
    }

    public function testDebugAdminNeedsBothTheUserAndADevelopmentServer(): void
    {
        $this->assertTrue((new DebugSession('A-Jay', true))->isDebugAdmin());
        $this->assertFalse((new DebugSession('A-Jay', false))->isDebugAdmin());
        $this->assertFalse((new DebugSession('someone', true))->isDebugAdmin());
        $this->assertFalse((new DebugSession(null, true))->isDebugAdmin());
    }

    public function testIsDebugAdminReturnsFalseWhenSessionHasKeyButUserIsWrong(): void
    {
        $_SESSION['debug_view_all_extensions'] = true;
        $session = new DebugSession('OtherUser', true);
        $this->assertFalse($session->isDebugAdmin());
        $this->assertFalse($session->isViewAllExtensionsEnabled());
    }

    public function testViewAllExtensionsDefaultsToFalse(): void
    {
        $session = new DebugSession('A-Jay', true);
        $this->assertFalse($session->isViewAllExtensionsEnabled());
    }

    public function testToggleEnablesViewAllExtensions(): void
    {
        $session = new DebugSession('A-Jay', true);
        $this->assertFalse($session->isViewAllExtensionsEnabled());

        @$session->toggleViewAllExtensions();
        $this->assertTrue($session->isViewAllExtensionsEnabled());
    }

    public function testToggleDisablesViewAllExtensions(): void
    {
        $_SESSION['debug_view_all_extensions'] = true;
        $session = new DebugSession('A-Jay', true);
        $this->assertTrue($session->isViewAllExtensionsEnabled());

        @$session->toggleViewAllExtensions();
        $this->assertFalse($session->isViewAllExtensionsEnabled());
    }

    public function testToggleDoesNothingForNonAdmin(): void
    {
        $session = new DebugSession('SomeUser', true);
        @$session->toggleViewAllExtensions();
        $this->assertFalse($session->isViewAllExtensionsEnabled());
        $this->assertArrayNotHasKey('debug_view_all_extensions', $_SESSION);
    }

    public function testHydratesSessionFromCookieValue(): void
    {
        $session = new DebugSession('A-Jay', true, '1');
        $this->assertTrue($session->isViewAllExtensionsEnabled());
    }

    public function testDoesNotHydrateFromCookieIfAlreadyInSession(): void
    {
        $_SESSION['debug_view_all_extensions'] = true;
        $session = new DebugSession('A-Jay', true, '0');
        $this->assertTrue($session->isViewAllExtensionsEnabled());
    }

    public function testDoesNotHydrateFromCookieForNonAdmin(): void
    {
        $session = new DebugSession('Other', true, '1');
        $this->assertFalse($session->isViewAllExtensionsEnabled());
    }

    public function testIsDebugAdminReturnsTrueForAJayWithE2ETesting(): void
    {
        $session = new DebugSession('A-Jay', true);
        $this->assertTrue($session->isDebugAdmin());
    }

    public function testIsDebugAdminReturnsFalseForNonAJayWithE2ETesting(): void
    {
        $session = new DebugSession('SomeUser', true);
        $this->assertFalse($session->isDebugAdmin());
    }

    public function testViewAllExtensionsReturnsFalseOnProductionEvenWithSession(): void
    {
        $_SESSION['debug_view_all_extensions'] = true;
        $session = new DebugSession('A-Jay', false);
        $this->assertFalse($session->isViewAllExtensionsEnabled());
    }

    public function testCookieExpiryWhenEnablingIsThirtyDaysAhead(): void
    {
        $session = new DebugSession('A-Jay', true, null, new FixedClock(1791549296));
        $this->assertSame(1794141296, $session->cookieExpiry(true));
    }

    public function testCookieExpiryWhenDisablingIsOneHourInPast(): void
    {
        $session = new DebugSession('A-Jay', true, null, new FixedClock(1791549296));
        $this->assertSame(1791545696, $session->cookieExpiry(false));
    }

    public function testToggleOnRequestsEnableExpiry(): void
    {
        $mock = $this->getMockBuilder(DebugSession::class)
            ->setConstructorArgs(['A-Jay', true, null, new FixedClock(1791549296)])
            ->onlyMethods(['cookieExpiry'])
            ->getMock();
        $mock->expects($this->once())->method('cookieExpiry')->with(true)->willReturn(1794141296);

        $this->assertArrayNotHasKey('debug_view_all_extensions', $_SESSION);
        @$mock->toggleViewAllExtensions();
        $this->assertTrue($mock->isViewAllExtensionsEnabled());
    }

    public function testToggleOffRequestsDeleteExpiry(): void
    {
        $_SESSION['debug_view_all_extensions'] = true;
        $mock = $this->getMockBuilder(DebugSession::class)
            ->setConstructorArgs(['A-Jay', true, null, new FixedClock(1791549296)])
            ->onlyMethods(['cookieExpiry'])
            ->getMock();
        $mock->expects($this->once())->method('cookieExpiry')->with(false)->willReturn(1791545696);

        $this->assertTrue($mock->isViewAllExtensionsEnabled());
        @$mock->toggleViewAllExtensions();
        $this->assertFalse($mock->isViewAllExtensionsEnabled());
    }

    public function testToggleForNonAdminNeverComputesExpiry(): void
    {
        $mock = $this->getMockBuilder(DebugSession::class)
            ->setConstructorArgs(['SomeoneElse', true, null, new FixedClock(1791549296)])
            ->onlyMethods(['cookieExpiry'])
            ->getMock();
        $mock->expects($this->never())->method('cookieExpiry');

        @$mock->toggleViewAllExtensions();
        $this->assertFalse($mock->isViewAllExtensionsEnabled());
    }
}
