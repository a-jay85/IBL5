<?php

declare(strict_types=1);

namespace Tests\Waivers;

use PHPUnit\Framework\TestCase;
use Season\Season;
use Waivers\Contracts\WaiversProcessorInterface;
use Waivers\Contracts\WaiversServiceInterface;
use Waivers\Contracts\WaiversViewInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Repositories\Contracts\SalaryCapRepositoryInterface;
use Auth\Contracts\AuthServiceInterface;
use Http\HttpRequest;
use Waivers\WaiversController;

/**
 * @phpstan-import-type UserRow from \Repositories\Contracts\TeamIdentityRepositoryInterface
 */
class WaiversControllerTest extends TestCase
{
    /**
     * Builds a controller whose collaborators all let handleWaiverRequest() reach the
     * AuthService lookup: NukeCompat reports a logged-in visitor and the injected Season
     * reports waivers open. Override only what a given test asserts on.
     */
    private function buildController(
        ?TeamIdentityRepositoryInterface $teamIdentityRepo = null,
        ?AuthServiceInterface $authService = null,
        ?\Utilities\NukeCompat $nukeCompat = null,
        ?HttpRequest $request = null,
        ?WaiversServiceInterface $service = null,
        ?WaiversViewInterface $view = null,
        ?\League\LeagueContext $leagueContext = null,
        bool $waiversAllowed = true,
    ): WaiversController {
        if ($nukeCompat === null) {
            $nukeCompatStub = self::createStub(\Utilities\NukeCompat::class);
            $nukeCompatStub->method('isUser')->willReturn(true);
            $nukeCompat = $nukeCompatStub;
        }

        $seasonStub = self::createStub(Season::class);
        $seasonStub->method('areWaiversAllowed')->willReturn($waiversAllowed);

        return new WaiversController(
            $service ?? self::createStub(WaiversServiceInterface::class),
            self::createStub(WaiversProcessorInterface::class),
            $view ?? self::createStub(WaiversViewInterface::class),
            $teamIdentityRepo ?? self::createStub(TeamIdentityRepositoryInterface::class),
            self::createStub(SalaryCapRepositoryInterface::class),
            $nukeCompat,
            self::createStub(\mysqli::class),
            $authService ?? self::createStub(AuthServiceInterface::class),
            $request ?? new HttpRequest(),
            $leagueContext ?? self::createStub(\League\LeagueContext::class),
            null,
            $seasonStub,
        );
    }

    /**
     * HtmxHelper::redirect() exits the process, so a behavioral test of this collapse is not buildable; pin the source instead.
     * WaiversSubmissionService::submit() refuses null and empty only, so this collapse is the sole barrier against a Free Agents session.
     */
    public function testExecuteWaiverOperationCollapsesTeamlessSessionToNullBeforeSubmit(): void
    {
        $src = file_get_contents(dirname(__DIR__, 2) . '/classes/Waivers/WaiversController.php');
        self::assertIsString($src);

        $guard = 'if ($verifiedTeamName === null || $verifiedTeamName === \'\' || $verifiedTeamName === \League\League::FREE_AGENTS_TEAM_NAME) {';
        $guardPos = strpos($src, $guard);
        self::assertIsInt($guardPos, 'Waivers FA/null/empty collapse removed or weakened: WaiversSubmissionService does not refuse Free Agents');

        self::assertMatchesRegularExpression(
            '/\{\s*\$verifiedTeamName = null;\s*\}/',
            substr($src, $guardPos, 200),
            'Waivers collapse guard no longer assigns null to $verifiedTeamName'
        );

        $submitPos = strpos($src, '->submit($postData, $verifiedTeamName)');
        self::assertIsInt($submitPos, 'Waivers submit($postData, $verifiedTeamName) call not found');
        self::assertLessThan($submitPos, $guardPos, 'Waivers collapse guard must precede the submit() call');
    }

    /**
     * backlog#1538 row 13: the controller accepts the injected submission service and
     * roster-query repo in their constructor slots, and a GET render neither submits nor
     * recounts the roster. The POST path ends in HtmxHelper::redirect(), which exits.
     */
    public function testGetRequestWithInjectedRosterRepoNeitherSubmitsNorRecounts(): void
    {
        $seasonStub = self::createStub(Season::class);
        $seasonStub->method('areWaiversAllowed')->willReturn(true);

        $nukeCompatStub = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompatStub->method('isUser')->willReturn(true);

        $teamIdentityRepoStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepoStub->method('getUserByUsername')->willReturn($this->userRow('gm'));

        $authServiceStub = self::createStub(AuthServiceInterface::class);
        $authServiceStub->method('getUsername')->willReturn('gm');

        $serviceMock = $this->createMock(WaiversServiceInterface::class);
        $serviceMock->expects($this->once())
            ->method('getWaiverFormData')
            ->with('gm', 'add')
            ->willThrowException(new \RuntimeException('halt-before-render'));

        $submissionServiceMock = $this->createMock(\Waivers\Contracts\WaiversSubmissionServiceInterface::class);
        $submissionServiceMock->expects($this->never())->method('submit');

        $teamQueryRepoMock = $this->createMock(\Team\Contracts\TeamQueryRepositoryInterface::class);
        $teamQueryRepoMock->expects($this->never())->method('getHealthyAndInjuredPlayersOrderedByName');
        $teamQueryRepoMock->expects($this->never())->method('getHealthyPlayersOrderedByName');

        $controller = new WaiversController(
            $serviceMock,
            self::createStub(WaiversProcessorInterface::class),
            self::createStub(WaiversViewInterface::class),
            $teamIdentityRepoStub,
            self::createStub(SalaryCapRepositoryInterface::class),
            $nukeCompatStub,
            self::createStub(\mysqli::class),
            $authServiceStub,
            new HttpRequest(),
            self::createStub(\League\LeagueContext::class),
            null,
            $seasonStub,
            $submissionServiceMock,
            $teamQueryRepoMock,
        );

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageMatches('/halt-before-render/');
        $controller->handleWaiverRequest('gm');
    }

    /**
     * Returns its argument typed as mixed so PHPStan does not constant-fold an
     * assertion that compares class constants.
     */
    private static function unfoldedConstant(mixed $value): mixed
    {
        return $value;
    }

    public function testWaiverPoolMovesCategoryIdIsPositive(): void
    {
        $this->assertGreaterThan(0, self::unfoldedConstant(WaiversController::WAIVER_POOL_MOVES_CATEGORY_ID));
    }

    public function testHandleWaiverRequestForwardsAuthServiceUsername(): void
    {
        $teamIdentityRepoMock = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepoMock->expects($this->once())
            ->method('getUserByUsername')
            ->with('gm')
            ->willReturn(null);

        $authServiceStub = self::createStub(AuthServiceInterface::class);
        $authServiceStub->method('getUsername')->willReturn('gm');

        $controller = $this->buildController(
            teamIdentityRepo: $teamIdentityRepoMock,
            authService: $authServiceStub,
        );

        $controller->handleWaiverRequest('gm');
    }

    public function testHandleWaiverRequestForwardsEmptyStringWhenAuthServiceHasNoUsername(): void
    {
        $teamIdentityRepoMock = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepoMock->expects($this->once())
            ->method('getUserByUsername')
            ->with('')
            ->willReturn(null);

        $authServiceStub = self::createStub(AuthServiceInterface::class);
        $authServiceStub->method('getUsername')->willReturn(null);

        $controller = $this->buildController(
            teamIdentityRepo: $teamIdentityRepoMock,
            authService: $authServiceStub,
        );

        $controller->handleWaiverRequest('gm');
    }

    public function testUnknownUsernameFallsBackToLoginBox(): void
    {
        $nukeCompatMock = $this->createMock(\Utilities\NukeCompat::class);
        $nukeCompatMock->method('isUser')->willReturn(true);
        $nukeCompatMock->expects($this->once())->method('loginBox');

        $teamIdentityRepoStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepoStub->method('getUserByUsername')->willReturn(null);

        $controller = $this->buildController(
            teamIdentityRepo: $teamIdentityRepoStub,
            nukeCompat: $nukeCompatMock,
        );

        $controller->handleWaiverRequest('gm');
    }

    /**
     * @return UserRow
     */
    private function userRow(string $username): array
    {
        return [
            'user_id' => 0,
            'username' => $username,
            'user_email' => '',
        ];
    }

    public function testHandleWaiverRequestPassesActionToWaiverFormData(): void
    {
        $teamIdentityRepoStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepoStub->method('getUserByUsername')->willReturn($this->userRow('gm'));

        $authServiceStub = self::createStub(AuthServiceInterface::class);
        $authServiceStub->method('getUsername')->willReturn('gm');

        $serviceMock = $this->createMock(WaiversServiceInterface::class);
        $serviceMock->expects($this->once())
            ->method('getWaiverFormData')
            ->with('gm', 'view')
            ->willThrowException(new \RuntimeException('halt-before-render'));

        $controller = $this->buildController(
            teamIdentityRepo: $teamIdentityRepoStub,
            authService: $authServiceStub,
            request: new HttpRequest(request: ['action' => 'view']),
            service: $serviceMock,
        );

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageMatches('/halt-before-render/');
        $controller->handleWaiverRequest('gm');
    }

    /**
     * @return array<string, array{bool}>
     */
    public static function waiversAllowedProvider(): array
    {
        return [
            'waivers open'   => [true],
            'waivers closed' => [false],
        ];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('waiversAllowedProvider')]
    public function testOlympicsGetRendersRefusalWithoutLoadingFormData(bool $waiversAllowed): void
    {
        $teamIdentityRepoStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepoStub->method('getUserByUsername')->willReturn($this->userRow('gm'));

        $authServiceStub = self::createStub(AuthServiceInterface::class);
        $authServiceStub->method('getUsername')->willReturn('gm');

        $leagueContextStub = self::createStub(\League\LeagueContext::class);
        $leagueContextStub->method('isOlympics')->willReturn(true);

        $serviceMock = $this->createMock(WaiversServiceInterface::class);
        $serviceMock->expects($this->never())->method('getWaiverFormData');

        $viewMock = $this->createMock(WaiversViewInterface::class);
        $viewMock->expects($this->never())->method('renderWaiversClosed');
        $viewMock->expects($this->once())
            ->method('renderOlympicsRefusal')
            ->willThrowException(new \RuntimeException('halt-before-render'));

        $controller = $this->buildController(
            teamIdentityRepo: $teamIdentityRepoStub,
            authService: $authServiceStub,
            request: new HttpRequest(request: ['action' => 'waive']),
            service: $serviceMock,
            view: $viewMock,
            leagueContext: $leagueContextStub,
            waiversAllowed: $waiversAllowed,
        );

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageMatches('/halt-before-render/');
        $controller->handleWaiverRequest('gm');
    }

    public function testIblGetLoadsFormDataAndNeverRendersOlympicsRefusal(): void
    {
        $teamIdentityRepoStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepoStub->method('getUserByUsername')->willReturn($this->userRow('gm'));

        $authServiceStub = self::createStub(AuthServiceInterface::class);
        $authServiceStub->method('getUsername')->willReturn('gm');

        $leagueContextStub = self::createStub(\League\LeagueContext::class);
        $leagueContextStub->method('isOlympics')->willReturn(false);

        $serviceMock = $this->createMock(WaiversServiceInterface::class);
        $serviceMock->expects($this->once())
            ->method('getWaiverFormData')
            ->with('gm', 'add')
            ->willThrowException(new \RuntimeException('halt-before-render'));

        $viewMock = $this->createMock(WaiversViewInterface::class);
        $viewMock->expects($this->never())->method('renderOlympicsRefusal');

        $controller = $this->buildController(
            teamIdentityRepo: $teamIdentityRepoStub,
            authService: $authServiceStub,
            service: $serviceMock,
            view: $viewMock,
            leagueContext: $leagueContextStub,
        );

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageMatches('/halt-before-render/');
        $controller->handleWaiverRequest('gm');
    }

    /**
     * @return array<string, array{mixed, string}>
     */
    public static function actionResolutionProvider(): array
    {
        return [
            'missing action defaults to add'    => [null, 'add'],
            'waive passes through'              => ['waive', 'waive'],
            'empty string defaults to add'      => ['', 'add'],
            'non-string (array) defaults to add' => [['waive'], 'add'],
        ];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('actionResolutionProvider')]
    public function testHandleWaiverRequestResolvesActionFromHttpRequest(mixed $rawAction, string $expected): void
    {
        $teamIdentityRepoStub = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepoStub->method('getUserByUsername')->willReturn($this->userRow('gm'));

        $authServiceStub = self::createStub(AuthServiceInterface::class);
        $authServiceStub->method('getUsername')->willReturn('gm');

        $serviceMock = $this->createMock(WaiversServiceInterface::class);
        $serviceMock->expects($this->once())
            ->method('getWaiverFormData')
            ->with('gm', $expected)
            ->willThrowException(new \RuntimeException('halt-before-render'));

        $requestData = $rawAction === null ? [] : ['action' => $rawAction];
        $controller = $this->buildController(
            teamIdentityRepo: $teamIdentityRepoStub,
            authService: $authServiceStub,
            request: new HttpRequest(request: $requestData),
            service: $serviceMock,
        );

        $this->expectException(\RuntimeException::class);
        $controller->handleWaiverRequest('gm');
    }
}
