<?php

declare(strict_types=1);

namespace Tests\FreeAgency;

use FreeAgency\Contracts\FreeAgencyProcessorInterface;
use FreeAgency\Contracts\FreeAgencyServiceInterface;
use FreeAgency\FreeAgencyController;
use FreeAgency\FreeAgencyView;
use Http\HttpRequest;
use League\IblOnlyActionGuard;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\RunInSeparateProcess;
use PHPUnit\Framework\TestCase;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Tests\WideUnit\Mocks\MockDatabase;

/**
 * Tests for FreeAgencyController
 *
 * Tests authentication gating and controller instantiation.
 * The POST handlers' redirect dispatch remains E2E/CLI-covered because it
 * relies on static methods (CsrfGuard, HtmxHelper::redirect) that cannot be
 * mocked, but the authz verdict — the security-critical "non-party refused +
 * no mutation" property — is now unit-tested in FreeAgencyProcessorTest.
 */
class FreeAgencyControllerTest extends TestCase
{
    public function testUnauthenticatedUserRendersLoginBox(): void
    {
        $mockDb = new MockDatabase();

        $loginBoxCalled = false;
        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(false);
        $nukeCompat->method('loginBox')->willReturnCallback(function () use (&$loginBoxCalled): void {
            $loginBoxCalled = true;
        });

        $commonRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $authService = self::createStub(\Auth\AuthService::class);
        $service = self::createStub(FreeAgencyServiceInterface::class);
        $view = self::createStub(FreeAgencyView::class);
        $processor = self::createStub(FreeAgencyProcessorInterface::class);
        $controller = new FreeAgencyController($mockDb, $commonRepo, $authService, $service, $view, $processor, new HttpRequest(), $nukeCompat);
        $controller->handleRequest(null, '', 0);

        $this->assertTrue($loginBoxCalled);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function freeAgencyActionProvider(): array
    {
        return [
            'default page' => [''],
            'negotiate' => ['negotiate'],
            'process offer' => ['processoffer'],
            'delete offer' => ['deleteoffer'],
        ];
    }

    // Separate process: without the guard the POST handlers reach exit().
    #[RunInSeparateProcess]
    #[DataProvider('freeAgencyActionProvider')]
    public function testOlympicsContextRefusesEveryAction(string $action): void
    {
        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(true);

        $guard = $this->createMock(IblOnlyActionGuard::class);
        $guard->method('isRefused')->willReturn(true);
        $guard->expects($this->once())->method('renderPage');

        $processor = $this->createMock(FreeAgencyProcessorInterface::class);
        $processor->expects($this->never())->method('processOfferSubmission');
        $processor->expects($this->never())->method('deleteOffers');

        $controller = new FreeAgencyController(
            new MockDatabase(),
            self::createStub(TeamIdentityRepositoryInterface::class),
            self::createStub(\Auth\AuthService::class),
            self::createStub(FreeAgencyServiceInterface::class),
            self::createStub(FreeAgencyView::class),
            $processor,
            new HttpRequest(),
            $nukeCompat,
            null,
            null,
            $guard,
        );
        $controller->handleRequest(null, $action, 0);
    }

    public function testOlympicsContextStillAsksAnonymousUserToLogIn(): void
    {
        $nukeCompat = $this->createMock(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(false);
        $nukeCompat->expects($this->once())->method('loginBox');

        $guard = $this->createMock(IblOnlyActionGuard::class);
        $guard->method('isRefused')->willReturn(true);
        $guard->expects($this->never())->method('renderPage');

        $controller = new FreeAgencyController(
            new MockDatabase(),
            self::createStub(TeamIdentityRepositoryInterface::class),
            self::createStub(\Auth\AuthService::class),
            self::createStub(FreeAgencyServiceInterface::class),
            self::createStub(FreeAgencyView::class),
            self::createStub(FreeAgencyProcessorInterface::class),
            new HttpRequest(),
            $nukeCompat,
            null,
            null,
            $guard,
        );
        $controller->handleRequest(null, '', 0);
    }

    public function testExtractSubmittedOfferFromQueryReturnsNullWhenFirstOfferAbsent(): void
    {
        $method = new \ReflectionMethod(FreeAgencyController::class, 'extractSubmittedOfferFromQuery');

        $this->assertNull($method->invoke($this->buildStubController(new HttpRequest(get: []))));
    }

    public function testExtractSubmittedOfferFromQueryCoercesNumericOfferValues(): void
    {
        $method = new \ReflectionMethod(FreeAgencyController::class, 'extractSubmittedOfferFromQuery');
        $result = $method->invoke($this->buildStubController(new HttpRequest(get: ['offer1' => '5', 'offer2' => 'abc'])));

        $this->assertIsArray($result);
        $this->assertSame(['offer1' => 5, 'offer2' => 0, 'offer3' => 0, 'offer4' => 0, 'offer5' => 0, 'offer6' => 0], $result);
    }

    public function testExtractSubmittedOfferFromQueryZeroesNonNumericOfferValues(): void
    {
        $method = new \ReflectionMethod(FreeAgencyController::class, 'extractSubmittedOfferFromQuery');
        $result = $method->invoke($this->buildStubController(new HttpRequest(get: ['offer1' => '5', 'offer2' => 'abc'])));

        $this->assertIsArray($result);
        $this->assertSame(0, $result['offer2']);
    }

    public function testExtractSubmittedOfferFromQueryReturnsZeroedOfferForArrayValuedFirstOffer(): void
    {
        $method = new \ReflectionMethod(FreeAgencyController::class, 'extractSubmittedOfferFromQuery');
        $result = $method->invoke($this->buildStubController(new HttpRequest(get: ['offer1' => ['5']])));

        $this->assertIsArray($result);
        $this->assertSame(0, $result['offer1']);
    }

    private function buildStubController(HttpRequest $request): FreeAgencyController
    {
        return new FreeAgencyController(
            new MockDatabase(),
            self::createStub(TeamIdentityRepositoryInterface::class),
            self::createStub(\Auth\AuthService::class),
            self::createStub(FreeAgencyServiceInterface::class),
            self::createStub(FreeAgencyView::class),
            self::createStub(FreeAgencyProcessorInterface::class),
            $request,
            self::createStub(\Utilities\NukeCompat::class),
        );
    }

}
