<?php

declare(strict_types=1);

namespace Tests\RookieOption;

use League\League;
use League\LeagueContext;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use RookieOption\RookieOptionController;
use RookieOption\Contracts\RookieOptionControllerInterface;
use RookieOption\Contracts\RookieOptionRepositoryInterface;
use Season\Season;
use Tests\WideUnit\Mocks\MockDatabase;
use Tests\WideUnit\Mocks\TestDataFactory;
use Topics\News\Contracts\NewsRepositoryInterface;

/**
 * RookieOptionControllerTest - Tests for RookieOptionController
 */
class RookieOptionControllerTest extends TestCase
{
    private const ELIGIBILITY_MESSAGE = "This player's experience doesn't match their rookie status; please let the commish know about this error.";

    private MockDatabase $mockDb;

    private function makeController(
        RookieOptionRepositoryInterface $repository,
        ?TeamIdentityRepositoryInterface $teams = null,
        ?LeagueContext $leagueContext = null,
    ): RookieOptionController {
        $this->mockDb = new MockDatabase();
        $player = TestDataFactory::createPlayer(['pid' => 1, 'exp' => 10, 'draftround' => 3]);
        $this->mockDb->setMockData([$player]);
        $this->mockDb->onQuery('FROM ibl_plr', [$player]);

        $season = self::createStub(Season::class);
        $season->phase = 'Regular Season';

        return new RookieOptionController(
            $this->mockDb,
            $teams ?? self::createStub(TeamIdentityRepositoryInterface::class),
            $repository,
            self::createStub(NewsRepositoryInterface::class),
            self::createStub(LoggerInterface::class),
            self::createStub(LoggerInterface::class),
            $season,
            $leagueContext,
        );
    }

    // ============================================
    // INSTANTIATION TESTS
    // ============================================

    public function testImplementsInterface(): void
    {
        self::assertContains(RookieOptionControllerInterface::class, (array) class_implements(RookieOptionController::class));
    }

    public function testIneligiblePlayerOnOwnTeamReturnsEligibilityValidationError(): void
    {
        $repository = $this->createMock(RookieOptionRepositoryInterface::class);
        $repository->expects(self::never())->method('updatePlayerRookieOption');

        $result = $this->makeController($repository)->processRookieOption('Test Team', 1, 'Test Team');

        self::assertFalse($result['success']);
        self::assertSame('validation_error', $result['type']);
        self::assertSame(self::ELIGIBILITY_MESSAGE, $result['message']);
    }

    // ============================================
    // OWNERSHIP GATE TESTS
    // ============================================

    public function testNullSessionTeamIsRefusedWithoutWrite(): void
    {
        $repository = $this->createMock(RookieOptionRepositoryInterface::class);
        $repository->expects(self::never())->method('updatePlayerRookieOption');

        $teams = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teams->expects(self::never())->method('getTidFromTeamname');

        $result = $this->makeController($repository, $teams)->processRookieOption('Test Team', 1, null);

        self::assertFalse($result['success']);
        self::assertSame('ownership_error', $result['type']);
        self::assertSame('You can only exercise options for your own team.', $result['message']);
        self::assertSame(1, $result['playerID']);
        self::assertCount(0, $this->mockDb->getExecutedQueries());
    }

    public function testFreeAgentsSessionTeamIsRefusedWithoutWrite(): void
    {
        $repository = $this->createMock(RookieOptionRepositoryInterface::class);
        $repository->expects(self::never())->method('updatePlayerRookieOption');

        $teams = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teams->expects(self::never())->method('getTidFromTeamname');

        $result = $this->makeController($repository, $teams)->processRookieOption(
            League::FREE_AGENTS_TEAM_NAME,
            1,
            League::FREE_AGENTS_TEAM_NAME,
        );

        self::assertFalse($result['success']);
        self::assertSame('ownership_error', $result['type']);
        self::assertSame('You can only exercise options for your own team.', $result['message']);
        self::assertSame(1, $result['playerID']);
        self::assertCount(0, $this->mockDb->getExecutedQueries());
    }

    /**
     * Pins today's behavior: the ownership gate has no `''` clause, so a `''` session
     * with a `''` posted team is refused by the validation block, before any query.
     */
    public function testEmptySessionTeamWithEmptyPostedTeamIsRefusedWithoutWrite(): void
    {
        $repository = $this->createMock(RookieOptionRepositoryInterface::class);
        $repository->expects(self::never())->method('updatePlayerRookieOption');

        $teams = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teams->expects(self::never())->method('getTidFromTeamname');

        $result = $this->makeController($repository, $teams)->processRookieOption('', 1, '');

        self::assertFalse($result['success']);
        self::assertSame('validation_error', $result['type']);
        self::assertSame(1, $result['playerID']);
        self::assertCount(0, $this->mockDb->getExecutedQueries());
    }

    public function testMismatchedSessionTeamIsRefusedWithoutWrite(): void
    {
        $repository = $this->createMock(RookieOptionRepositoryInterface::class);
        $repository->expects(self::never())->method('updatePlayerRookieOption');

        $teams = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teams->expects(self::never())->method('getTidFromTeamname');

        $result = $this->makeController($repository, $teams)->processRookieOption('Test Team', 1, 'Other Team');

        self::assertFalse($result['success']);
        self::assertSame('ownership_error', $result['type']);
        self::assertSame('You can only exercise options for your own team.', $result['message']);
        self::assertSame(1, $result['playerID']);
        self::assertCount(0, $this->mockDb->getExecutedQueries());
    }

    public function testTeamlessSessionWithMissingParamsGetsOwnershipRefusal(): void
    {
        $repository = $this->createMock(RookieOptionRepositoryInterface::class);
        $repository->expects(self::never())->method('updatePlayerRookieOption');

        $teams = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teams->expects(self::never())->method('getTidFromTeamname');

        $result = $this->makeController($repository, $teams)->processRookieOption('', 0, null);

        self::assertFalse($result['success']);
        self::assertSame('ownership_error', $result['type']);
        self::assertSame('You can only exercise options for your own team.', $result['message']);
        self::assertSame(0, $result['playerID']);
        self::assertCount(0, $this->mockDb->getExecutedQueries());
    }

    /**
     * @return array<string, array{string, int, string}>
     */
    public static function missingParamsProvider(): array
    {
        return [
            'zero playerID'   => ['Test Team', 0, 'Test Team'],
            'empty team name' => ['', 1, ''],
        ];
    }

    #[DataProvider('missingParamsProvider')]
    public function testOwnTeamWithMissingParamsReturnsInvalidRequestWithoutQuery(
        string $teamName,
        int $playerID,
        string $sessionTeam,
    ): void {
        $repository = $this->createMock(RookieOptionRepositoryInterface::class);
        $repository->expects(self::never())->method('updatePlayerRookieOption');

        $teams = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teams->expects(self::never())->method('getTidFromTeamname');

        $result = $this->makeController($repository, $teams)->processRookieOption(
            $teamName,
            $playerID,
            $sessionTeam,
        );

        self::assertFalse($result['success']);
        self::assertSame('validation_error', $result['type']);
        self::assertSame('Invalid request. Missing required parameters.', $result['message']);
        self::assertSame($playerID, $result['playerID']);
        self::assertCount(0, $this->mockDb->getExecutedQueries());
    }

    public function testSessionTeamParameterIsRequiredNullableString(): void
    {
        foreach ([RookieOptionController::class, RookieOptionControllerInterface::class] as $class) {
            $params = (new \ReflectionMethod($class, 'processRookieOption'))->getParameters();
            self::assertCount(3, $params);
            $sessionTeam = $params[2];
            self::assertSame('sessionTeam', $sessionTeam->getName());
            $type = $sessionTeam->getType();
            self::assertInstanceOf(\ReflectionNamedType::class, $type);
            self::assertSame('string', $type->getName());
            self::assertTrue($type->allowsNull());
            self::assertFalse($sessionTeam->isOptional());
        }
    }

    // ============================================
    // handleSubmission() GATE + REDIRECT TESTS
    // ============================================

    /**
     * Partial mock: only processRookieOption() is replaced; handleSubmission() runs for real.
     *
     * @return RookieOptionController&\PHPUnit\Framework\MockObject\MockObject
     */
    private function buildSubmissionController(?TeamIdentityRepositoryInterface $teams = null): RookieOptionController
    {
        return $this->getMockBuilder(RookieOptionController::class)
            ->setConstructorArgs([
                new MockDatabase(),
                $teams ?? self::createStub(TeamIdentityRepositoryInterface::class),
                self::createStub(RookieOptionRepositoryInterface::class),
                self::createStub(NewsRepositoryInterface::class),
                self::createStub(LoggerInterface::class),
                self::createStub(LoggerInterface::class),
                self::createStub(Season::class),
            ])
            ->onlyMethods(['processRookieOption'])
            ->getMock();
    }

    private function teamsMapping(string $username, ?string $team): TeamIdentityRepositoryInterface
    {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTeamnameFromUsername')
            ->willReturnCallback(static fn (?string $name): ?string => $name === $username ? $team : null);

        return $teams;
    }

    public function testHandleSubmissionUnauthenticatedReturnsNullAndRunsNoLaterGate(): void
    {
        $controller = $this->buildSubmissionController();
        $controller->expects(self::never())->method('processRookieOption');
        /** @var list<string> $calls */
        $calls = [];

        $result = $controller->handleSubmission(
            static function () use (&$calls): bool {
                $calls[] = 'isUser';
                return false;
            },
            static function () use (&$calls): bool {
                $calls[] = 'csrf';
                return true;
            },
            static function () use (&$calls): string {
                $calls[] = 'username';
                return 'gm';
            },
            [],
        );

        self::assertNull($result);
        self::assertSame(['isUser'], $calls);
    }

    public function testHandleSubmissionInvalidCsrfReturnsExactErrorUrlAndRunsNoLaterGate(): void
    {
        $controller = $this->buildSubmissionController();
        $controller->expects(self::never())->method('processRookieOption');
        /** @var list<string> $calls */
        $calls = [];

        $result = $controller->handleSubmission(
            static function () use (&$calls): bool {
                $calls[] = 'isUser';
                return true;
            },
            static function () use (&$calls): bool {
                $calls[] = 'csrf';
                return false;
            },
            static function () use (&$calls): string {
                $calls[] = 'username';
                return 'gm';
            },
            [],
        );

        self::assertSame(
            'modules.php?name=Player&error=Invalid%20or%20expired%20form%20submission.%20Please%20reload%20and%20try%20again.',
            $result,
        );
        self::assertSame(['isUser', 'csrf'], $calls);
    }

    public function testHandleSubmissionPassesSessionTeamNotPostedTeamAsThirdArgument(): void
    {
        $controller = $this->buildSubmissionController($this->teamsMapping('gm', 'Session Team'));
        $controller->expects(self::once())
            ->method('processRookieOption')
            ->with('Posted Team', 5, 'Session Team')
            ->willReturn(['success' => false, 'type' => 'ownership_error', 'message' => 'x', 'playerID' => 5]);

        $controller->handleSubmission(
            static fn (): bool => true,
            static fn (): bool => true,
            static fn (): string => 'gm',
            ['teamname' => 'Posted Team', 'playerID' => '5'],
        );
    }

    public function testHandleSubmissionNullSessionTeamPassesNull(): void
    {
        $controller = $this->buildSubmissionController($this->teamsMapping('gm', null));
        $controller->expects(self::once())
            ->method('processRookieOption')
            ->with('Posted Team', 5, null)
            ->willReturn(['success' => false, 'type' => 'ownership_error', 'message' => 'x', 'playerID' => 5]);

        $controller->handleSubmission(
            static fn (): bool => true,
            static fn (): bool => true,
            static fn (): string => 'gm',
            ['teamname' => 'Posted Team', 'playerID' => '5'],
        );
    }

    public function testHandleSubmissionSuccessFromFaRedirectsToFreeAgency(): void
    {
        $controller = $this->buildSubmissionController($this->teamsMapping('gm', 'Heat'));
        $controller->expects(self::once())
            ->method('processRookieOption')
            ->willReturn(['success' => true, 'type' => 'success', 'message' => 'ok', 'playerID' => 5]);

        $result = $controller->handleSubmission(
            static fn (): bool => true,
            static fn (): bool => true,
            static fn (): string => 'gm',
            ['teamname' => 'Heat', 'playerID' => '5', 'from' => 'fa'],
        );

        self::assertSame('modules.php?name=FreeAgency&result=rookie_option_success', $result);
    }

    public function testHandleSubmissionSuccessDefaultRedirectsToPlayerPage(): void
    {
        $controller = $this->buildSubmissionController($this->teamsMapping('gm', 'Heat'));
        $controller->expects(self::once())
            ->method('processRookieOption')
            ->willReturn(['success' => true, 'type' => 'success', 'message' => 'ok', 'playerID' => 5]);

        $result = $controller->handleSubmission(
            static fn (): bool => true,
            static fn (): bool => true,
            static fn (): string => 'gm',
            ['teamname' => 'Heat', 'playerID' => '5', 'from' => ''],
        );

        self::assertSame('modules.php?name=Player&pa=showpage&pid=5&result=rookie_option_success', $result);
    }

    public function testHandleSubmissionSuccessEmailFailedUsesEmailFailedParam(): void
    {
        $controller = $this->buildSubmissionController($this->teamsMapping('gm', 'Heat'));
        $controller->expects(self::once())
            ->method('processRookieOption')
            ->willReturn(['success' => true, 'type' => 'success', 'message' => 'ok', 'playerID' => 5, 'emailSuccess' => false]);

        $result = $controller->handleSubmission(
            static fn (): bool => true,
            static fn (): bool => true,
            static fn (): string => 'gm',
            ['teamname' => 'Heat', 'playerID' => '5'],
        );

        self::assertNotNull($result);
        self::assertStringEndsWith('&result=email_failed', $result);
    }

    public function testHandleSubmissionErrorRedirectsToFormWithEncodedFromAndMessage(): void
    {
        $controller = $this->buildSubmissionController($this->teamsMapping('gm', 'Heat'));
        $controller->expects(self::once())
            ->method('processRookieOption')
            ->willReturn(['success' => false, 'type' => 'validation_error', 'message' => 'Bad & wrong', 'playerID' => 5]);

        $result = $controller->handleSubmission(
            static fn (): bool => true,
            static fn (): bool => true,
            static fn (): string => 'gm',
            ['teamname' => 'Heat', 'playerID' => '5', 'from' => 'a b'],
        );

        self::assertSame(
            'modules.php?name=Player&pa=rookieoption&pid=5&from=a%20b&error=Bad%20%26%20wrong',
            $result,
        );
    }

    public function testHandleSubmissionNonStringFromTreatedAsEmpty(): void
    {
        $controller = $this->buildSubmissionController($this->teamsMapping('gm', 'Heat'));
        $controller->expects(self::once())
            ->method('processRookieOption')
            ->willReturn(['success' => false, 'type' => 'validation_error', 'message' => 'Bad', 'playerID' => 5]);

        $result = $controller->handleSubmission(
            static fn (): bool => true,
            static fn (): bool => true,
            static fn (): string => 'gm',
            ['teamname' => 'Heat', 'playerID' => '5', 'from' => ['x']],
        );

        self::assertNotNull($result);
        self::assertStringContainsString('&from=&error=', $result);
    }

    // ============================================
    // SERVER-SIDE OWNERSHIP, ELIGIBILITY AND AMOUNT (backlog#2585)
    // ============================================

    /**
     * @param array<string, mixed>|null $row Player row the database returns; null for an unknown pid
     */
    private function makeControllerForPlayer(
        ?array $row,
        RookieOptionRepositoryInterface $repository,
        ?TeamIdentityRepositoryInterface $teams = null,
        ?LoggerInterface $appLogger = null,
        ?LoggerInterface $auditLogger = null,
    ): RookieOptionController {
        $this->mockDb = new MockDatabase();
        $rows = $row === null ? [] : [$row];
        $this->mockDb->setMockData($rows);
        $this->mockDb->onQuery('FROM ibl_plr', $rows);

        $season = self::createStub(Season::class);
        $season->phase = 'Free Agency';

        return new RookieOptionController(
            $this->mockDb,
            $teams ?? self::createStub(TeamIdentityRepositoryInterface::class),
            $repository,
            self::createStub(NewsRepositoryInterface::class),
            $appLogger ?? self::createStub(LoggerInterface::class),
            $auditLogger ?? self::createStub(LoggerInterface::class),
            $season,
        );
    }

    /**
     * Round 1 player in the second year, rookie option not yet exercised.
     *
     * @return array<string, mixed>
     */
    private function eligibleRookie(string $teamName, int $finalYearSalary = 500): array
    {
        return TestDataFactory::createPlayer([
            'pid' => 1,
            'exp' => 2,
            'draftround' => 1,
            'salary_yr3' => $finalYearSalary,
            'salary_yr4' => 0,
            'teamname' => $teamName,
        ]);
    }

    private function repositoryExpectingNoWrite(): RookieOptionRepositoryInterface
    {
        $repository = $this->createMock(RookieOptionRepositoryInterface::class);
        $repository->expects(self::never())->method('updatePlayerRookieOption');

        return $repository;
    }

    public function testPlayerOnAnotherTeamIsRefusedWithoutWrite(): void
    {
        $auditLogger = $this->createMock(LoggerInterface::class);
        $auditLogger->expects(self::once())
            ->method('warning')
            ->with('RookieOption refused: ownership check failed', [
                'player_id' => 1,
                'team' => 'Test Team',
                'reason' => 'Sorry, G Test Player is not on your team.',
            ]);

        $result = $this->makeControllerForPlayer(
            $this->eligibleRookie('Other Team'),
            $this->repositoryExpectingNoWrite(),
            auditLogger: $auditLogger,
        )->processRookieOption('Test Team', 1, 'Test Team');

        self::assertFalse($result['success']);
        self::assertSame('ownership_error', $result['type']);
        self::assertSame('You can only exercise options for your own team.', $result['message']);
    }

    public function testZeroFinalYearSalaryOnOwnTeamIsRefusedWithoutWrite(): void
    {
        $result = $this->makeControllerForPlayer($this->eligibleRookie('Test Team', 0), $this->repositoryExpectingNoWrite())
            ->processRookieOption('Test Team', 1, 'Test Team');

        self::assertFalse($result['success']);
        self::assertSame('validation_error', $result['type']);
        self::assertSame(self::ELIGIBILITY_MESSAGE, $result['message']);
    }

    public function testUnknownPlayerIsRefusedWithoutWrite(): void
    {
        $appLogger = $this->createMock(LoggerInterface::class);
        $appLogger->expects(self::once())
            ->method('warning')
            ->with('RookieOption player not found', ['player_id' => 999999]);

        $result = $this->makeControllerForPlayer(null, $this->repositoryExpectingNoWrite(), appLogger: $appLogger)
            ->processRookieOption('Test Team', 999999, 'Test Team');

        self::assertFalse($result['success']);
        self::assertSame('validation_error', $result['type']);
        self::assertSame('Player not found.', $result['message']);
    }

    public function testHandleSubmissionStoresServerOptionValueAndIgnoresPostedAmount(): void
    {
        $repository = $this->createMock(RookieOptionRepositoryInterface::class);
        $repository->expects(self::once())
            ->method('updatePlayerRookieOption')
            ->with(1, 1, 1000)
            ->willReturn(false); // stop at database_error, before Discord or email

        $controller = $this->makeControllerForPlayer(
            $this->eligibleRookie('Test Team'),
            $repository,
            $this->teamsMapping('gm', 'Test Team'),
        );

        $result = $controller->handleSubmission(
            static fn (): bool => true,
            static fn (): bool => true,
            static fn (): string => 'gm',
            ['teamname' => 'Test Team', 'playerID' => '1', 'rookieOptionValue' => '1'],
        );

        self::assertNotNull($result);
        self::assertStringContainsString('Failed%20to%20update%20player%20contract', $result);
    }

    // ============================================
    // OLYMPICS REFUSAL (backlog#2688)
    // ============================================

    private function leagueContextStub(bool $isOlympics): LeagueContext
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn($isOlympics);

        return $context;
    }

    public function testHandleSubmissionRefusedInOlympicsContext(): void
    {
        $teams = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teams->expects(self::never())->method('getTeamnameFromUsername');

        $result = $this->makeController($this->repositoryExpectingNoWrite(), $teams, $this->leagueContextStub(true))
            ->handleSubmission(
                static fn (): bool => true,
                static fn (): bool => true,
                static fn (): string => 'gm',
                ['teamname' => 'Test Team', 'playerID' => '1'],
            );

        self::assertSame(
            'modules.php?name=Player&pa=rookieoption&error=' . rawurlencode('Rookie options are not available in the Olympics.'),
            $result,
        );
        self::assertCount(0, $this->mockDb->getExecutedQueries());
    }

    public function testHandleSubmissionReachesOwnershipGateInIblContext(): void
    {
        $result = $this->makeController(
            $this->repositoryExpectingNoWrite(),
            $this->teamsMapping('gm', 'Test Team'),
            $this->leagueContextStub(false),
        )->handleSubmission(
            static fn (): bool => true,
            static fn (): bool => true,
            static fn (): string => 'gm',
            ['teamname' => 'Other Team', 'playerID' => '1'],
        );

        self::assertNotNull($result);
        self::assertStringContainsString(rawurlencode('You can only exercise options for your own team.'), $result);
    }

    public function testHandleSubmissionRejectsBadCsrfInOlympicsContext(): void
    {
        $result = $this->makeController($this->repositoryExpectingNoWrite(), leagueContext: $this->leagueContextStub(true))
            ->handleSubmission(
                static fn (): bool => true,
                static fn (): bool => false,
                static fn (): string => 'gm',
                ['teamname' => 'Test Team', 'playerID' => '1'],
            );

        self::assertSame(
            'modules.php?name=Player&error=' . rawurlencode('Invalid or expired form submission. Please reload and try again.'),
            $result,
        );
    }
}
