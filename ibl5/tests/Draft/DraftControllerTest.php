<?php

declare(strict_types=1);

namespace Tests\Draft;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Draft\DraftController;
use Draft\DraftProcessor;
use Draft\DraftRepository;
use Draft\DraftValidator;
use Draft\DraftView;
use Draft\Contracts\DraftRepositoryInterface;
use Draft\Contracts\DraftServiceInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Security\CsrfGuard;
use Season\Season;
use Tests\WideUnit\Mocks\MockDatabase;

/**
 * DraftControllerTest - Tests for draft controller
 *
 * Tests:
 * - Controller instantiation
 * - Interface compliance
 * - Validation flow (handleDraftSelection and submitSelection)
 * - submitSelection() auth / CSRF / ownership guards (restored from #1107,
 *   adapted to the refactored controller)
 */
class DraftControllerTest extends TestCase
{
    private MockDatabase $mockDb;
    private TeamIdentityRepositoryInterface $mockCommonRepository;
    private Season $mockSeason;
    private DraftValidator $validator;
    private DraftRepository $repository;
    private DraftProcessor $processor;
    private DraftView $view;
    private DraftServiceInterface $stubService;

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();
        $GLOBALS['mysqli_db'] = $this->mockDb;
        $_SESSION = [];
        $_POST = [];
        $this->setupMockDependencies();
    }

    protected function tearDown(): void
    {
        unset($GLOBALS['mysqli_db']);
        $_SESSION = [];
        $_POST = [];
        CsrfGuard::setTestClock(null);
    }

    private function setupMockDependencies(): void
    {
        $this->mockCommonRepository = self::createStub(TeamIdentityRepositoryInterface::class);

        $this->mockSeason = self::createStub(Season::class);
        $this->mockSeason->beginningYear = 2024;
        $this->mockSeason->endingYear = 2025;
        $this->mockSeason->phase = 'Draft';

        $this->validator = new DraftValidator();
        $this->repository = new DraftRepository($this->mockDb, $this->mockCommonRepository);
        $this->processor = new DraftProcessor();
        $this->view = new DraftView();
        $this->stubService = self::createStub(DraftServiceInterface::class);
    }

    /**
     * A NukeCompat stub representing a logged-in user whose cookie decodes to
     * the given username.
     */
    private function authedNukeCompat(string $username = 'testuser'): \Utilities\NukeCompat
    {
        $nuke = self::createStub(\Utilities\NukeCompat::class);
        $nuke->method('isUser')->willReturn(true);
        $nuke->method('cookieDecode')->willReturn([0 => '', 1 => $username]);

        return $nuke;
    }

    /**
     * A TeamIdentityRepository stub whose getTeamnameFromUsername() resolves to
     * the given session team (null = teamless session).
     */
    private function repoWithSessionTeam(?string $teamName): TeamIdentityRepositoryInterface
    {
        $repo = self::createStub(TeamIdentityRepositoryInterface::class);
        $repo->method('getTeamnameFromUsername')->willReturn($teamName);

        return $repo;
    }

    /**
     * Mint a valid draft_selection CSRF token and place it in $_POST so
     * CsrfGuard::validateSubmittedToken() accepts the submission.
     */
    private function withValidCsrfToken(): void
    {
        CsrfGuard::clearTokens('draft_selection');
        $_POST['_csrf_token'] = CsrfGuard::generateRawToken('draft_selection');
    }

    /** Assert no draft-table query (read or write) was issued. */
    private function assertNoDraftQuery(): void
    {
        foreach ($this->mockDb->getExecutedQueries() as $query) {
            $this->assertStringNotContainsStringIgnoringCase('ibl_draft', $query);
        }
    }

    /**
     * Route the two ownership-lookup queries the controller issues at check (4):
     * the slot's origin teamid and that origin team's current pick owner for the
     * stub season's endingYear (2025).
     */
    private function routeOwnershipQueries(?int $originTeamId, ?string $ownerOfPick): void
    {
        $this->mockDb->onQuery('SELECT teamid FROM', $originTeamId === null ? [] : [['teamid' => $originTeamId]]);
        $this->mockDb->onQuery("SELECT ownerofpick.*year = '?2025'?", $ownerOfPick === null ? [] : [['ownerofpick' => $ownerOfPick]]);
    }

    /**
     * Route the on-the-clock lookup the controller issues at check (5): the first
     * empty ibl_draft slot for the stub season's endingYear (2025). null = draft complete.
     */
    private function routeOnTheClockQuery(?int $round, ?int $pick): void
    {
        $rows = ($round === null || $pick === null)
            ? []
            : [['year' => 2025, 'teamid' => 1, 'team' => 'Metros', 'player' => '', 'round' => $round, 'pick' => $pick]];
        $this->mockDb->onQuery("player = ''", $rows);
    }

    /** Assert no ibl_draft write (UPDATE or INSERT) was issued. */
    private function assertNoDraftWrite(): void
    {
        foreach ($this->mockDb->getExecutedQueries() as $query) {
            $this->assertStringNotContainsStringIgnoringCase('UPDATE', $query);
            $this->assertStringNotContainsStringIgnoringCase('INSERT', $query);
        }
    }

    /**
     * Assert the submission was refused at check (4): no draft-class lookup (the
     * first query handleDraftSelection() issues for a named player) and no write.
     */
    private function assertRejectedBeforeSelectionProcessing(): void
    {
        foreach ($this->mockDb->getExecutedQueries() as $query) {
            $this->assertStringNotContainsStringIgnoringCase('ibl_draft_class', $query);
            $this->assertStringNotContainsStringIgnoringCase('INSERT', $query);
            $this->assertStringNotContainsStringIgnoringCase('UPDATE', $query);
        }
    }

    /** Assert handleDraftSelection() was reached: the draft-class lookup was issued. */
    private function assertReachedSelectionProcessing(): void
    {
        $reached = false;
        foreach ($this->mockDb->getExecutedQueries() as $query) {
            if (stripos($query, 'ibl_draft_class') !== false) {
                $reached = true;
                break;
            }
        }
        $this->assertTrue($reached, 'Submission should pass the ownership check and reach the draft-class lookup.');
    }

    /** Build a controller for a logged-in GM whose session resolves to Metros. */
    private function metrosController(): DraftController
    {
        return new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam('Metros'),
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );
    }

    // ============================================
    // DRAFT SLOT PASSED TO PLAYER CREATION
    // ============================================

    /** The placeholder row gets the season's endingYear (2025), not beginningYear (2024), plus round and pick. */
    public function testProcessDraftSelectionPassesDraftSlotToPlayerCreation(): void
    {
        $mockRepository = $this->createMock(DraftRepositoryInterface::class);
        $mockRepository->method('getCurrentDraftSelection')->willReturn(null);
        $mockRepository->method('getDraftClassPlayerById')->willReturn(['id' => 42, 'name' => 'Some Prospect', 'drafted' => false]);
        $mockRepository->method('updateDraftTable')->willReturn(true);
        $mockRepository->method('updateRookieTable')->willReturn(true);
        $mockRepository->method('getCurrentDraftPick')->willReturn(null);
        $mockRepository->expects($this->once())
            ->method('createPlayerFromDraftClass')
            ->with(42, 'Metros', 2025, 2, 7)
            ->willReturn(true);

        $controller = new DraftController(
            $this->mockDb,
            $this->mockCommonRepository,
            $this->mockSeason,
            $this->validator,
            $mockRepository,
            $this->processor,
            $this->view,
            $this->stubService
        );

        $controller->handleDraftSelection('Metros', 42, 2, 7);
    }

    // ============================================
    // CONSTRUCTOR TESTS
    // ============================================

    public function testControllerCanBeInstantiated(): void
    {
        $controller = new DraftController(
            $this->mockDb,
            $this->mockCommonRepository,
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService
        );

        $this->assertIsObject($controller);
    }

    // ============================================
    // VALIDATION TESTS
    // ============================================

    public function testHandleDraftSelectionReturnsErrorForNullPlayerName(): void
    {
        $controller = new DraftController(
            $this->mockDb,
            $this->mockCommonRepository,
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService
        );

        $result = $controller->handleDraftSelection('Test Team', null, 1, 1);

        $this->assertIsString($result);
        $this->assertStringContainsString('select a player', $result);
    }

    public function testHandleDraftSelectionReturnsErrorForEmptyPlayerName(): void
    {
        $controller = new DraftController(
            $this->mockDb,
            $this->mockCommonRepository,
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService
        );

        $result = $controller->handleDraftSelection('Test Team', null, 1, 1);

        $this->assertIsString($result);
    }

    /**
     * Characterization (Matrix row 1): with auth + a valid CSRF token + an
     * owning session team, submitSelection() still reaches the post-authorization
     * validation path and returns the "select a player" error for a missing
     * player key. Proves the new guards are prepended without altering the
     * existing validation behavior under the 2-arg signature.
     */
    public function testSubmitSelectionWithoutPlayerKeyReturnsValidationError(): void
    {
        $this->withValidCsrfToken();
        $this->routeOwnershipQueries(1, 'Test Team');
        $this->routeOnTheClockQuery(1, 1);
        $controller = new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam('Test Team'),
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );

        $result = $controller->submitSelection(
            ['teamname' => 'Test Team', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('select a player', $result);
    }

    // ============================================
    // SECURITY GUARD TESTS (restored from #1107)
    // ============================================

    /**
     * Matrix row 2: a logged-out POST renders the login box and returns '' —
     * no draft query is issued.
     */
    public function testLoggedOutSubmissionInvokesLoginBoxAndWritesNothing(): void
    {
        $loginBoxCalled = false;
        $nuke = self::createStub(\Utilities\NukeCompat::class);
        $nuke->method('isUser')->willReturn(false);
        $nuke->method('loginBox')->willReturnCallback(function () use (&$loginBoxCalled): void {
            $loginBoxCalled = true;
        });

        $controller = new DraftController(
            $this->mockDb,
            $this->mockCommonRepository,
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $nuke
        );

        $result = $controller->submitSelection(
            ['teamname' => 'Test Team', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertTrue($loginBoxCalled);
        $this->assertSame('', $result);
        $this->assertNoDraftQuery();
    }

    /**
     * Matrix row 3: an authenticated submission with a missing/forged CSRF token
     * is rejected before any draft query.
     */
    public function testForgedCsrfTokenIsRejectedWithNoDraftQuery(): void
    {
        $_POST['_csrf_token'] = 'deadbeef';
        $controller = new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam('Test Team'),
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );

        $result = $controller->submitSelection(
            ['teamname' => 'Test Team', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('Invalid or expired form submission', $result);
        $this->assertNoDraftQuery();
    }

    /**
     * Matrix row 4: an authenticated submission for a team the session user does
     * not own is rejected before any draft query.
     */
    public function testWrongTeamIsRejectedWithNoDraftQuery(): void
    {
        $this->withValidCsrfToken();
        $controller = new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam('Metros'),
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );

        $result = $controller->submitSelection(
            ['teamname' => 'Stars', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('You can only make selections for your own team.', $result);
        $this->assertNoDraftQuery();
    }

    /**
     * Matrix row 5: a teamless session (getTeamnameFromUsername → null) is
     * rejected even when the POST carries a real team name.
     */
    public function testTeamlessSessionIsRejectedWithNoDraftQuery(): void
    {
        $this->withValidCsrfToken();
        $controller = new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam(null),
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );

        $result = $controller->submitSelection(
            ['teamname' => 'Metros', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('You can only make selections for your own team.', $result);
        $this->assertNoDraftQuery();
    }

    /**
     * A Free Agents session is rejected even when the POST names Free Agents too,
     * so the `!==` clause cannot mask the Free Agents clause.
     */
    public function testFreeAgentsSessionTeamIsRejectedWithNoDraftQuery(): void
    {
        $this->withValidCsrfToken();
        $controller = new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam(\League\League::FREE_AGENTS_TEAM_NAME),
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );

        $result = $controller->submitSelection(
            ['teamname' => \League\League::FREE_AGENTS_TEAM_NAME, 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('You can only make selections for your own team.', $result);
        $this->assertNoDraftQuery();
    }

    /**
     * An empty-string session with a real posted team is refused by the
     * session/POST mismatch clause at check (3).
     */
    public function testEmptySessionTeamWithRealPostedTeamIsRejectedWithNoDraftQuery(): void
    {
        $this->withValidCsrfToken();
        $controller = new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam(''),
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );

        $result = $controller->submitSelection(
            ['teamname' => 'Metros', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('You can only make selections for your own team.', $result);
        $this->assertNoDraftQuery();
    }

    /**
     * Session `''` with a `''` posted team passes check (3) and is refused by
     * check (4) pick-slot ownership, with no write.
     */
    public function testEmptySessionTeamWithEmptyPostedTeamIsRefusedAtPickOwnership(): void
    {
        $this->withValidCsrfToken();
        $this->routeOwnershipQueries(5, 'Metros');
        $controller = new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam(''),
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );

        $result = $controller->submitSelection(
            ['teamname' => '', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('You do not own this draft pick.', $result);
        foreach ($this->mockDb->getExecutedQueries() as $query) {
            $this->assertDoesNotMatchRegularExpression('/^\s*(INSERT|UPDATE|DELETE)\b/i', $query);
        }
    }

    /**
     * Matrix row 7: a fully-authorized submission (auth + valid token + owning
     * team) passes the guards and reaches the draft-processing path — the
     * draft-selection lookup query is issued.
     */
    public function testAuthorizedSubmissionReachesDraftProcessing(): void
    {
        $this->withValidCsrfToken();
        $this->mockDb->onQuery('FROM ibl_draft_class', [['id' => 42, 'name' => 'Some Prospect', 'drafted' => 0]]);
        $this->routeOwnershipQueries(1, 'Metros');
        $this->routeOnTheClockQuery(1, 1);
        $controller = new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam('Metros'),
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );

        $controller->submitSelection(
            ['teamname' => 'Metros', 'player' => '42', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertReachedSelectionProcessing();
    }

    // ============================================
    // PICK-SLOT OWNERSHIP (check 4)
    // ============================================

    /** Slot originated with team 2 and is still owned by another team: Metros is refused. */
    public function testAnotherTeamsSlotIsRejectedWithoutDraftMutation(): void
    {
        $this->withValidCsrfToken();
        $this->routeOwnershipQueries(2, 'Enforcers');

        $result = $this->metrosController()->submitSelection(
            ['teamname' => 'Metros', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '3'],
            'user-cookie'
        );

        $this->assertStringContainsString('You do not own this draft pick.', $result);
        $this->assertRejectedBeforeSelectionProcessing();
    }

    /** Traded pick: originated with team 2, current owner Metros. Metros is accepted. */
    public function testTradedPickCurrentOwnerIsAccepted(): void
    {
        $this->withValidCsrfToken();
        $this->mockDb->onQuery('FROM ibl_draft_class', [['id' => 42, 'name' => 'Some Prospect', 'drafted' => 0]]);
        $this->routeOwnershipQueries(2, 'Metros');
        $this->routeOnTheClockQuery(1, 3);

        $result = $this->metrosController()->submitSelection(
            ['teamname' => 'Metros', 'player' => '42', 'draft_round' => '1', 'draft_pick' => '3'],
            'user-cookie'
        );

        $this->assertStringNotContainsString('You do not own this draft pick.', $result);
        $this->assertReachedSelectionProcessing();
    }

    /** Traded pick: originated with Metros (team 1) but now owned elsewhere. Metros is refused. */
    public function testTradedPickOriginalTeamIsRejected(): void
    {
        $this->withValidCsrfToken();
        $this->routeOwnershipQueries(1, 'Enforcers');

        $result = $this->metrosController()->submitSelection(
            ['teamname' => 'Metros', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('You do not own this draft pick.', $result);
        $this->assertRejectedBeforeSelectionProcessing();
    }

    /** No ibl_draft row for the slot: refused before the owner lookup is even issued. */
    public function testUnknownSlotIsRejectedBeforeOwnerLookup(): void
    {
        $this->withValidCsrfToken();
        $this->routeOwnershipQueries(null, 'Metros');

        $result = $this->metrosController()->submitSelection(
            ['teamname' => 'Metros', 'player' => 'Some Prospect', 'draft_round' => '9', 'draft_pick' => '99'],
            'user-cookie'
        );

        $this->assertStringContainsString('That draft slot does not exist.', $result);
        foreach ($this->mockDb->getExecutedQueries() as $query) {
            $this->assertStringNotContainsStringIgnoringCase('ownerofpick', $query);
        }
        $this->assertRejectedBeforeSelectionProcessing();
    }

    /** Origin team known but no ibl_draft_picks row for this year: refused. */
    public function testMissingOwnerRowIsRejected(): void
    {
        $this->withValidCsrfToken();
        $this->routeOwnershipQueries(1, null);

        $result = $this->metrosController()->submitSelection(
            ['teamname' => 'Metros', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('You do not own this draft pick.', $result);
        $this->assertRejectedBeforeSelectionProcessing();
    }

    // ============================================
    // ON THE CLOCK (check 5)
    // ============================================

    /** Metros owns slot (1,1) and (1,1) is the first empty slot: accepted. */
    public function testOwnerOfOnTheClockSlotIsAccepted(): void
    {
        $this->withValidCsrfToken();
        $this->mockDb->onQuery('FROM ibl_draft_class', [['id' => 42, 'name' => 'Some Prospect', 'drafted' => 0]]);
        $this->routeOwnershipQueries(1, 'Metros');
        $this->routeOnTheClockQuery(1, 1);

        $result = $this->metrosController()->submitSelection(
            ['teamname' => 'Metros', 'player' => '42', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringNotContainsString('not on the clock', $result);
        $this->assertReachedSelectionProcessing();
    }

    /** Metros owns slot (1,3) but the clock is at (1,1): refused, nothing written. */
    public function testOwnerOfLaterSlotIsRejectedWithoutDraftMutation(): void
    {
        $this->withValidCsrfToken();
        $this->routeOwnershipQueries(1, 'Metros');
        $this->routeOnTheClockQuery(1, 1);

        $result = $this->metrosController()->submitSelection(
            ['teamname' => 'Metros', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '3'],
            'user-cookie'
        );

        $this->assertStringContainsString('That pick is not on the clock yet.', $result);
        $this->assertRejectedBeforeSelectionProcessing();
        $this->assertNoDraftWrite();
    }

    /** Every slot is filled: refused with the draft-complete message, nothing written. */
    public function testDraftCompleteRejectsSubmissionWithoutDraftMutation(): void
    {
        $this->withValidCsrfToken();
        $this->routeOwnershipQueries(1, 'Metros');
        $this->routeOnTheClockQuery(null, null);

        $result = $this->metrosController()->submitSelection(
            ['teamname' => 'Metros', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '1'],
            'user-cookie'
        );

        $this->assertStringContainsString('The draft is complete.', $result);
        $this->assertRejectedBeforeSelectionProcessing();
        $this->assertNoDraftWrite();
    }

    /** Gate 4 still fires first: a non-owner is refused before the on-the-clock lookup runs. */
    public function testNonOwnerIsRejectedBeforeOnTheClockLookup(): void
    {
        $this->withValidCsrfToken();
        $this->routeOwnershipQueries(2, 'Enforcers');
        $this->routeOnTheClockQuery(1, 3);

        $result = $this->metrosController()->submitSelection(
            ['teamname' => 'Metros', 'player' => 'Some Prospect', 'draft_round' => '1', 'draft_pick' => '3'],
            'user-cookie'
        );

        $this->assertStringContainsString('You do not own this draft pick.', $result);
        foreach ($this->mockDb->getExecutedQueries() as $query) {
            $this->assertStringNotContainsString("player = ''", $query);
        }
        $this->assertNoDraftWrite();
    }

    // ============================================
    // THE PICK CARRIES THE CLASS ROW ID
    // ============================================

    /**
     * A repository mock that lets a Metros submission for slot (1,1) through every
     * guard. Each test sets its own class lookup and write expectations.
     *
     * @return DraftRepositoryInterface&\PHPUnit\Framework\MockObject\MockObject
     */
    private function onTheClockRepository(): DraftRepositoryInterface
    {
        $repository = $this->createMock(DraftRepositoryInterface::class);
        $repository->method('getOriginTeamIdForPick')->willReturn(1);
        $repository->method('getCurrentOwnerOfDraftPick')->willReturn('Metros');
        $repository->method('getCurrentDraftPick')->willReturn(['year' => 2025, 'teamid' => 1, 'team' => 'Metros', 'player' => '', 'round' => 1, 'pick' => 1]);
        $repository->method('getCurrentDraftSelection')->willReturn(null);

        return $repository;
    }

    /**
     * Submit slot (1,1) as the Metros GM.
     *
     * @param array<string, mixed> $playerField The `player` POST field, or [] to leave it out
     */
    private function submitFirstPick(DraftRepositoryInterface $repository, array $playerField): string
    {
        $this->withValidCsrfToken();
        $controller = new DraftController(
            $this->mockDb,
            $this->repoWithSessionTeam('Metros'),
            $this->mockSeason,
            $this->validator,
            $repository,
            $this->processor,
            $this->view,
            $this->stubService,
            null,
            null,
            $this->authedNukeCompat()
        );

        return $controller->submitSelection(
            ['teamname' => 'Metros', 'draft_round' => '1', 'draft_pick' => '1'] + $playerField,
            'user-cookie'
        );
    }

    /** @param DraftRepositoryInterface&\PHPUnit\Framework\MockObject\MockObject $repository */
    private function expectNoPickWrites(DraftRepositoryInterface $repository): void
    {
        $repository->expects($this->never())->method('updateDraftTable');
        $repository->expects($this->never())->method('updateRookieTable');
        $repository->expects($this->never())->method('createPlayerFromDraftClass');
    }

    public function testSubmitSelectionWritesByClassRowId(): void
    {
        $repository = $this->onTheClockRepository();
        $repository->expects($this->once())
            ->method('getDraftClassPlayerById')
            ->with(42)
            ->willReturn(['id' => 42, 'name' => 'Stored Name', 'drafted' => false]);
        $repository->expects($this->once())
            ->method('updateDraftTable')
            ->with('Stored Name', self::anything(), 2025, 1, 1)
            ->willReturn(true);
        $repository->expects($this->once())
            ->method('updateRookieTable')
            ->with(42, 'Metros')
            ->willReturn(true);
        $repository->expects($this->once())
            ->method('createPlayerFromDraftClass')
            ->with(42, 'Metros', 2025, 1, 1)
            ->willReturn(true);

        $this->submitFirstPick($repository, ['player' => '42']);
    }

    public function testSubmitSelectionRejectsUnknownClassRowId(): void
    {
        $repository = $this->onTheClockRepository();
        $repository->expects($this->once())->method('getDraftClassPlayerById')->with(42)->willReturn(null);
        $this->expectNoPickWrites($repository);

        $result = $this->submitFirstPick($repository, ['player' => '42']);

        $this->assertStringContainsString('That prospect is no longer in the draft class.', $result);
    }

    #[DataProvider('malformedPlayerFieldProvider')]
    public function testSubmitSelectionRejectsMalformedIds(mixed $posted): void
    {
        $repository = $this->onTheClockRepository();
        $repository->expects($this->once())->method('getDraftClassPlayerById')->with(0)->willReturn(null);
        $this->expectNoPickWrites($repository);

        $result = $this->submitFirstPick($repository, ['player' => $posted]);

        $this->assertStringContainsString('That prospect is no longer in the draft class.', $result);
    }

    /** @return array<string, array{mixed}> */
    public static function malformedPlayerFieldProvider(): array
    {
        return [
            'player name from an old page' => ['Some Prospect'],
            'zero' => ['0'],
            'negative' => ['-5'],
            'trailing letters' => ['42abc'],
            'decimal' => ['4.2'],
            'overflow' => ['99999999999999999999'],
            'array' => [['42']],
        ];
    }

    public function testSubmitSelectionRejectsAlreadyDraftedClassRowId(): void
    {
        $repository = $this->onTheClockRepository();
        $repository->method('getDraftClassPlayerById')->willReturn(['id' => 42, 'name' => 'Stored Name', 'drafted' => true]);
        $this->expectNoPickWrites($repository);

        $result = $this->submitFirstPick($repository, ['player' => '42']);

        $this->assertStringContainsString('This player has already been drafted by another team.', $result);
    }

    public function testSubmitSelectionWithoutPlayerKeepsNoSelectionError(): void
    {
        $repository = $this->onTheClockRepository();
        $repository->expects($this->never())->method('getDraftClassPlayerById');
        $this->expectNoPickWrites($repository);

        $result = $this->submitFirstPick($repository, []);

        $this->assertStringContainsString('select a player', $result);
    }

    // ============================================
    // MULTIPLE INSTANCES TEST
    // ============================================

    public function testMultipleControllersCanBeInstantiated(): void
    {
        $controller1 = new DraftController(
            $this->mockDb,
            $this->mockCommonRepository,
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService
        );
        $controller2 = new DraftController(
            $this->mockDb,
            $this->mockCommonRepository,
            $this->mockSeason,
            $this->validator,
            $this->repository,
            $this->processor,
            $this->view,
            $this->stubService
        );

        $this->assertNotSame($controller1, $controller2);
    }
}
