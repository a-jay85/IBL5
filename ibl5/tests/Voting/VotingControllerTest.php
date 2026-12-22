<?php

declare(strict_types=1);

namespace Tests\Voting;

use Tests\Module\EntryPoints\ModuleEntryPointTestCase;

/**
 * Unit coverage for the admin gate around the Voting Results expander.
 *
 * Extends ModuleEntryPointTestCase for the theme stubs, the boosted PageLayout
 * and $this->mockDb; showBallot() constructs Season and League from the
 * connection, so the ibl_settings / ibl_sim_dates arrangement is copied from
 * VotingResultsEntryPointTest.
 */
class VotingControllerTest extends ModuleEntryPointTestCase
{
    /** The boosted PageLayout::header() emits exactly one <title>. */
    private const string HEADER_MARKER = '<title>';

    /** Number of buffers PageLayout::footer() popped during the last runAction(). */
    private int $footerCount = 0;

    /** @var list<string> Undefined-array-key warnings raised by the last captureSubmission(). */
    private array $undefinedKeyWarnings = [];

    public function testMainRendersResultsExpanderForAdmin(): void
    {
        $this->arrangeSeason();

        $ballotView = self::createMock(\Voting\Contracts\VotingBallotViewInterface::class);
        $ballotView->method('renderBallotForm')->willReturn('<form></form>');
        $ballotView->expects($this->once())
            ->method('renderResultsExpander')
            ->with('<p>RESULTS</p>')
            ->willReturn('<div id="Results"></div>');

        $results = self::createMock(\Voting\Contracts\VotingResultsControllerInterface::class);
        $results->expects($this->once())->method('render')->willReturn('<p>RESULTS</p>');

        $controller = $this->makeController($ballotView, isAdmin: true, results: $results);

        $this->assertStringContainsString('<div id="Results"></div>', $this->runMain($controller, 'testadmin'));
    }

    public function testMainSkipsResultsForNonAdminEvenWhenResultsControllerInjected(): void
    {
        $this->arrangeSeason();

        $ballotView = self::createMock(\Voting\Contracts\VotingBallotViewInterface::class);
        $ballotView->method('renderBallotForm')->willReturn('<form></form>');
        $ballotView->expects($this->never())->method('renderResultsExpander');

        $results = self::createMock(\Voting\Contracts\VotingResultsControllerInterface::class);
        $results->expects($this->never())->method('render');

        $controller = $this->makeController($ballotView, isAdmin: false, results: $results);

        $this->assertStringNotContainsString('id="Results"', $this->runMain($controller, 'testgm'));
    }

    public function testMainSkipsResultsWhenNoResultsControllerInjected(): void
    {
        $this->arrangeSeason();

        $ballotView = self::createMock(\Voting\Contracts\VotingBallotViewInterface::class);
        $ballotView->method('renderBallotForm')->willReturn('<form></form>');
        $ballotView->expects($this->never())->method('renderResultsExpander');

        // Ninth argument omitted: an admin still gets no expander and no error.
        $controller = $this->makeController($ballotView, isAdmin: true, results: null);

        $this->assertStringNotContainsString('id="Results"', $this->runMain($controller, 'testadmin'));
    }

    public function testMainEmitsExactlyOneHeaderAndFooter(): void
    {
        $this->arrangeSeason();
        $ballotView = self::createStub(\Voting\Contracts\VotingBallotViewInterface::class);
        $ballotView->method('renderBallotForm')->willReturn('<form id="ballot"></form>');
        $controller = $this->makeController($ballotView, isAdmin: false, results: null);

        $out = $this->runMain($controller, 'testgm');

        $this->assertSame(1, substr_count($out, '<form id="ballot"></form>'));
        $this->assertSame(1, substr_count($out, self::HEADER_MARKER));
        $this->assertSame(1, $this->footerCount);
    }

    /**
     * Flipped in the POST-redisplay change: a failed submission now re-renders the ballot.
     */
    public function testSubmitAsgVoteOnValidationFailureRendersErrorsNotBallot(): void
    {
        $this->arrangeSeason();
        $ballotView = self::createMock(\Voting\Contracts\VotingBallotViewInterface::class);
        $ballotView->expects($this->once())->method('renderBallotForm')
            ->with(
                'modules.php?name=Voting&op=submit_asg',
                'Test Team',
                1,
                'Regular Season',
                self::anything(),
                ['ECF' => ['Only One, Boston Celtics'], 'ECB' => [], 'WCF' => [], 'WCB' => []],
            )
            ->willReturn('<form id="ballot"></form>');

        $result = \Voting\SubmissionResult::withErrors(['You cannot select less than FOUR frontcourt players from the Eastern Conference.']);
        $svc = self::createStub(\Voting\Contracts\VotingSubmissionServiceInterface::class);
        $svc->method('submitAsgVote')->willReturn($result);

        $view = self::createMock(\Voting\Contracts\VotingSubmissionViewInterface::class);
        $view->expects($this->never())->method('renderErrors');

        $controller = $this->makeController($ballotView, isAdmin: false, results: null, submissionService: $svc, submissionView: $view);
        $this->stubCsrfToken('asg_vote');
        $_POST['ECF'] = ['Only One, Boston Celtics'];

        $out = $this->runAction($controller, static fn (\Voting\VotingController $c) => $c->submitAsgVote('testgm'));

        $this->assertStringContainsString('voting-submission-error', $out);
        $this->assertSame(1, substr_count($out, self::HEADER_MARKER));
        $this->assertSame(1, $this->footerCount);
        $this->assertStringContainsString('<form id="ballot"></form>', $out);
    }

    /**
     * Flipped in the POST-redisplay change: a failed submission now re-renders the ballot.
     */
    public function testSubmitEoyVoteOnValidationFailureRendersErrorsNotBallot(): void
    {
        $this->arrangeSeason();
        $ballotView = self::createMock(\Voting\Contracts\VotingBallotViewInterface::class);
        // Season class-alias pins phase to 'Regular Season', so form action and phase cannot be asserted.
        $ballotView->expects($this->once())->method('renderBallotForm')
            ->with(
                self::anything(),
                'Test Team',
                1,
                self::anything(),
                self::anything(),
                ['MVP' => [1 => 'Only One, Boston Celtics', 2 => '', 3 => ''], 'Six' => [1 => '', 2 => '', 3 => ''], 'ROY' => [1 => '', 2 => '', 3 => ''], 'GM' => [1 => '', 2 => '', 3 => '']],
            )
            ->willReturn('<form id="ballot"></form>');

        $result = \Voting\SubmissionResult::withErrors(['Sorry, you must vote for three different players for MVP.']);
        $svc = self::createStub(\Voting\Contracts\VotingSubmissionServiceInterface::class);
        $svc->method('submitEoyVote')->willReturn($result);

        $view = self::createMock(\Voting\Contracts\VotingSubmissionViewInterface::class);
        $view->expects($this->never())->method('renderErrors');

        $controller = $this->makeController($ballotView, isAdmin: false, results: null, submissionService: $svc, submissionView: $view);
        $this->stubCsrfToken('eoy_vote');
        $_POST['MVP'] = [1 => 'Only One, Boston Celtics'];

        $out = $this->runAction($controller, static fn (\Voting\VotingController $c) => $c->submitEoyVote('testgm'));

        $this->assertStringContainsString('voting-submission-error', $out);
        $this->assertSame(1, substr_count($out, self::HEADER_MARKER));
        $this->assertSame(1, $this->footerCount);
        $this->assertStringContainsString('<form id="ballot"></form>', $out);
    }

    public function testSubmitAsgVoteOnValidationFailureRedisplaysBallotWithPicksChecked(): void
    {
        $this->arrangeSeason();
        // Season class-alias pins phase to 'Regular Season'; ECF category is used because
        // submitAsgVote() only reads ECF/ECB/WCF/WCB from $_POST — $_POST['GM'] is dropped.
        $stats1 = \Player\Stats\PlayerStats::withPlrRow(
            $GLOBALS['mysqli_db'],
            ['pid' => 1, 'name' => 'Ann Lee', 'pos' => 'F'],
        );
        $stats2 = \Player\Stats\PlayerStats::withPlrRow(
            $GLOBALS['mysqli_db'],
            ['pid' => 2, 'name' => 'Bob Ray', 'pos' => 'F'],
        );
        $ecfCategories = [[
            'code' => 'ECF',
            'title' => 'Eastern Conference Frontcourt',
            'instruction' => 'Select FOUR.',
            'candidates' => [
                ['name' => 'Ann Lee', 'teamName' => 'Team A', 'stats' => $stats1, 'playerID' => 1],
                ['name' => 'Bob Ray', 'teamName' => 'Team B', 'stats' => $stats2, 'playerID' => 2],
            ],
        ]];

        $ballotSvc = self::createStub(\Voting\Contracts\VotingBallotServiceInterface::class);
        $ballotSvc->method('getBallotData')->willReturn($ecfCategories);

        $result = \Voting\SubmissionResult::withErrors(['You cannot select less than FOUR frontcourt players from the Eastern Conference.']);
        $svc = self::createStub(\Voting\Contracts\VotingSubmissionServiceInterface::class);
        $svc->method('submitAsgVote')->willReturn($result);

        $controller = $this->makeController(
            $this->realBallotView(),
            isAdmin: false,
            results: null,
            submissionService: $svc,
            ballotService: $ballotSvc,
        );
        $this->stubCsrfToken('asg_vote');
        $_POST['ECF'] = ['Ann Lee, Team A'];

        $out = $this->runAction($controller, static fn (\Voting\VotingController $c) => $c->submitAsgVote('testgm'));

        $this->assertStringContainsString('voting-submission-error', $out);
        $this->assertSame(1, substr_count($out, 'name="_csrf_token"'));
        $this->assertStringContainsString('value="Ann Lee, Team A" checked', $out);
        $this->assertStringContainsString('value="Bob Ray, Team B">', $out);
        $this->assertLessThan(strpos($out, '<form'), strpos($out, 'voting-submission-error'));
        $this->assertLessThan(strpos($out, 'voting-submission-error'), strpos($out, '</h1>'));
        $this->assertSame(1, substr_count($out, self::HEADER_MARKER));
        $this->assertSame(1, $this->footerCount);
    }

    public function testSubmitEoyVoteOnValidationFailureRedisplaysBallotWithPicksChecked(): void
    {
        $this->arrangeSeason();
        // Season class-alias pins phase to 'Regular Season'; override view to force EOY ('Playoffs') rendering.
        $ballotView = new class extends \Voting\VotingBallotView {
            /**
             * @param string $formAction
             * @param string $voterTeamName
             * @param int $teamid
             * @param string $phase
             * @param list<array{code: string, title: string, instruction: string, candidates: list<array<string, mixed>>}> $categories
             * @param array<string, array<int, string>> $selections
             */
            public function renderBallotForm(string $formAction, string $voterTeamName, int $teamid, string $phase, array $categories, array $selections = []): string
            {
                return parent::renderBallotForm($formAction, $voterTeamName, $teamid, 'Playoffs', $categories, $selections);
            }
        };

        $ballotSvc = self::createStub(\Voting\Contracts\VotingBallotServiceInterface::class);
        $ballotSvc->method('getBallotData')->willReturn($this->twoGmCandidates());

        $result = \Voting\SubmissionResult::withErrors(['Sorry, you must vote for three different players for MVP.']);
        $svc = self::createStub(\Voting\Contracts\VotingSubmissionServiceInterface::class);
        $svc->method('submitEoyVote')->willReturn($result);

        $controller = $this->makeController(
            $ballotView,
            isAdmin: false,
            results: null,
            submissionService: $svc,
            ballotService: $ballotSvc,
        );
        $this->stubCsrfToken('eoy_vote');
        $_POST['GM'] = [2 => 'Ann Lee, Team A'];

        $out = $this->runAction($controller, static fn (\Voting\VotingController $c) => $c->submitEoyVote('testgm'));

        $this->assertStringContainsString('voting-submission-error', $out);
        $this->assertSame(1, substr_count($out, 'name="_csrf_token"'));
        $this->assertStringContainsString('name="GM[2]" value="Ann Lee, Team A" checked', $out);
        $this->assertStringContainsString('name="GM[1]" value="Ann Lee, Team A">', $out);
        $this->assertSame(1, substr_count($out, self::HEADER_MARKER));
        $this->assertSame(1, $this->footerCount);
    }

    public function testSubmitAsgVoteRedisplayEscapesErrorText(): void
    {
        $this->arrangeSeason();
        $ballotView = self::createStub(\Voting\Contracts\VotingBallotViewInterface::class);
        $ballotView->method('renderBallotForm')->willReturn('<form></form>');

        $result = \Voting\SubmissionResult::withErrors(['Bad <b>pick</b>']);
        $svc = self::createStub(\Voting\Contracts\VotingSubmissionServiceInterface::class);
        $svc->method('submitAsgVote')->willReturn($result);

        $controller = $this->makeController($ballotView, isAdmin: false, results: null, submissionService: $svc);
        $this->stubCsrfToken('asg_vote');
        $_POST['ECF'] = ['Only One, Boston Celtics'];

        $out = $this->runAction($controller, static fn (\Voting\VotingController $c) => $c->submitAsgVote('testgm'));

        $this->assertStringContainsString('Bad &lt;b&gt;pick&lt;/b&gt;', $out);
        $this->assertStringNotContainsString('<b>pick</b>', $out);
    }

    public function testSubmitAsgVoteWithInvalidCsrfTokenDoesNotRedisplayBallot(): void
    {
        $this->arrangeSeason();
        $ballotView = self::createMock(\Voting\Contracts\VotingBallotViewInterface::class);
        $ballotView->expects($this->never())->method('renderBallotForm');

        $controller = $this->makeController($ballotView, isAdmin: false, results: null);
        // Do NOT call stubCsrfToken() — no valid token in $_POST
        $_POST['ECF'] = ['Only One, Boston Celtics'];

        $out = $this->runAction($controller, static fn (\Voting\VotingController $c) => $c->submitAsgVote('testgm'));

        $this->assertStringContainsString('Invalid or expired form submission', $out);
        $this->assertStringContainsString('Return to the ballot', $out);
        $this->assertStringNotContainsString('voting-submission-error', $out);
    }

    public function testSubmitAsgVoteOnSuccessDoesNotRedisplayBallot(): void
    {
        $this->arrangeSeason();
        $ballotView = self::createMock(\Voting\Contracts\VotingBallotViewInterface::class);
        $ballotView->expects($this->never())->method('renderBallotForm');

        $result = \Voting\SubmissionResult::success();
        $svc = self::createStub(\Voting\Contracts\VotingSubmissionServiceInterface::class);
        $svc->method('submitAsgVote')->willReturn($result);

        $submissionView = self::createStub(\Voting\Contracts\VotingSubmissionViewInterface::class);
        $submissionView->method('renderAsgConfirmation')->willReturn('<p class="voting-submission-success">ok</p>');

        $controller = $this->makeController($ballotView, isAdmin: false, results: null, submissionService: $svc, submissionView: $submissionView);
        $this->stubCsrfToken('asg_vote');
        $_POST['ECF'] = ['Only One, Boston Celtics'];

        $out = $this->runAction($controller, static fn (\Voting\VotingController $c) => $c->submitAsgVote('testgm'));

        $this->assertStringContainsString('voting-submission-success', $out);
        $this->assertStringNotContainsString('voting-submission-error', $out);
    }

    public function testSubmitAsgVoteSavesEachPickInItsOwnSlot(): void
    {
        $captured = $this->captureSubmission('asg_vote', [
            'ECF' => ['ecf-0', 'ecf-1', 'ecf-2', 'ecf-3'],
            'ECB' => ['ecb-0', 'ecb-1', 'ecb-2', 'ecb-3'],
            'WCF' => ['wcf-0', 'wcf-1', 'wcf-2', 'wcf-3'],
            'WCB' => ['wcb-0', 'wcb-1', 'wcb-2', 'wcb-3'],
        ]);

        $ballot = [
            'east_f1' => 'ecf-0', 'east_f2' => 'ecf-1', 'east_f3' => 'ecf-2', 'east_f4' => 'ecf-3',
            'east_b1' => 'ecb-0', 'east_b2' => 'ecb-1', 'east_b3' => 'ecb-2', 'east_b4' => 'ecb-3',
            'west_f1' => 'wcf-0', 'west_f2' => 'wcf-1', 'west_f3' => 'wcf-2', 'west_f4' => 'wcf-3',
            'west_b1' => 'wcb-0', 'west_b2' => 'wcb-1', 'west_b3' => 'wcb-2', 'west_b4' => 'wcb-3',
        ];
        $raw = [
            'ECF' => ['ecf-0', 'ecf-1', 'ecf-2', 'ecf-3'],
            'ECB' => ['ecb-0', 'ecb-1', 'ecb-2', 'ecb-3'],
            'WCF' => ['wcf-0', 'wcf-1', 'wcf-2', 'wcf-3'],
            'WCB' => ['wcb-0', 'wcb-1', 'wcb-2', 'wcb-3'],
        ];
        $this->assertSame(['Test Team', $ballot, $raw], $captured);
    }

    /** @return array<string, array{array<int, mixed>, list<string>, list<string>}> posted group, four saved slots, raw list */
    public static function asgMixedSlotProvider(): array
    {
        return [
            'strings in slots 1 and 3' => [['first', ['nested'], 'third', 42], ['first', '', 'third', ''], ['first', 'third']],
            'strings in slots 2 and 4' => [[42, 'second', ['nested'], 'fourth'], ['', 'second', '', 'fourth'], ['second', 'fourth']],
        ];
    }

    /**
     * @param array<int, mixed> $group
     * @param list<string> $slots
     * @param list<string> $rawList
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('asgMixedSlotProvider')]
    public function testSubmitAsgVoteSavesOnlyStringPicksInTheirSlots(array $group, array $slots, array $rawList): void
    {
        $captured = $this->captureSubmission('asg_vote', ['ECF' => $group, 'ECB' => $group, 'WCF' => $group, 'WCB' => $group]);

        $ballot = [];
        foreach (['east_f', 'east_b', 'west_f', 'west_b'] as $prefix) {
            foreach ($slots as $index => $value) {
                $ballot[$prefix . ($index + 1)] = $value;
            }
        }
        $this->assertSame(['Test Team', $ballot, ['ECF' => $rawList, 'ECB' => $rawList, 'WCF' => $rawList, 'WCB' => $rawList]], $captured);
    }

    /** @return array<string, array{array<string, string>}> posted data with no usable All-Star group */
    public static function asgUnusableGroupProvider(): array
    {
        return [
            'no group posted' => [[]],
            'every group is a string' => [['ECF' => 'x', 'ECB' => 'x', 'WCF' => 'x', 'WCB' => 'x']],
        ];
    }

    /** @param array<string, string> $post */
    #[\PHPUnit\Framework\Attributes\DataProvider('asgUnusableGroupProvider')]
    public function testSubmitAsgVoteWithNoUsableGroupsSavesEmptySlots(array $post): void
    {
        $captured = $this->captureSubmission('asg_vote', $post);

        $ballot = [
            'east_f1' => '', 'east_f2' => '', 'east_f3' => '', 'east_f4' => '',
            'east_b1' => '', 'east_b2' => '', 'east_b3' => '', 'east_b4' => '',
            'west_f1' => '', 'west_f2' => '', 'west_f3' => '', 'west_f4' => '',
            'west_b1' => '', 'west_b2' => '', 'west_b3' => '', 'west_b4' => '',
        ];
        $this->assertSame(['Test Team', $ballot, ['ECF' => [], 'ECB' => [], 'WCF' => [], 'WCB' => []]], $captured);
        $this->assertSame([], $this->undefinedKeyWarnings);
    }

    public function testSubmitAsgVoteKeepsFifthPickOutOfSlotsButInRawList(): void
    {
        $captured = $this->captureSubmission('asg_vote', ['ECF' => ['ecf-0', 'ecf-1', 'ecf-2', 'ecf-3', 'ecf-4']]);

        $ballot = [
            'east_f1' => 'ecf-0', 'east_f2' => 'ecf-1', 'east_f3' => 'ecf-2', 'east_f4' => 'ecf-3',
            'east_b1' => '', 'east_b2' => '', 'east_b3' => '', 'east_b4' => '',
            'west_f1' => '', 'west_f2' => '', 'west_f3' => '', 'west_f4' => '',
            'west_b1' => '', 'west_b2' => '', 'west_b3' => '', 'west_b4' => '',
        ];
        $raw = ['ECF' => ['ecf-0', 'ecf-1', 'ecf-2', 'ecf-3', 'ecf-4'], 'ECB' => [], 'WCF' => [], 'WCB' => []];
        $this->assertSame(['Test Team', $ballot, $raw], $captured);
    }

    public function testSubmitEoyVoteSavesEachPickInItsOwnSlot(): void
    {
        $captured = $this->captureSubmission('eoy_vote', [
            'MVP' => [1 => 'mvp-1', 2 => 'mvp-2', 3 => 'mvp-3'],
            'Six' => [1 => 'six-1', 2 => 'six-2', 3 => 'six-3'],
            'ROY' => [1 => 'roy-1', 2 => 'roy-2', 3 => 'roy-3'],
            'GM' => [1 => 'gm-1', 2 => 'gm-2', 3 => 'gm-3'],
        ]);

        $ballot = [
            'mvp_1' => 'mvp-1', 'mvp_2' => 'mvp-2', 'mvp_3' => 'mvp-3',
            'six_1' => 'six-1', 'six_2' => 'six-2', 'six_3' => 'six-3',
            'roy_1' => 'roy-1', 'roy_2' => 'roy-2', 'roy_3' => 'roy-3',
            'gm_1' => 'gm-1', 'gm_2' => 'gm-2', 'gm_3' => 'gm-3',
        ];
        $this->assertSame(['Test Team', $ballot], $captured);
    }

    /** @return array<string, array{array<int, mixed>, list<string>}> posted group, three saved slots */
    public static function eoyMixedSlotProvider(): array
    {
        return [
            'strings in picks 1 and 3' => [[1 => 'first', 2 => ['nested'], 3 => 'third'], ['first', '', 'third']],
            'string in pick 2' => [[1 => 42, 2 => 'second', 3 => ['nested']], ['', 'second', '']],
        ];
    }

    /**
     * @param array<int, mixed> $group
     * @param list<string> $slots
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('eoyMixedSlotProvider')]
    public function testSubmitEoyVoteSavesOnlyStringPicksInTheirSlots(array $group, array $slots): void
    {
        $captured = $this->captureSubmission('eoy_vote', ['MVP' => $group, 'Six' => $group, 'ROY' => $group, 'GM' => $group]);

        $ballot = [];
        foreach (['mvp_', 'six_', 'roy_', 'gm_'] as $prefix) {
            foreach ($slots as $index => $value) {
                $ballot[$prefix . ($index + 1)] = $value;
            }
        }
        $this->assertSame(['Test Team', $ballot], $captured);
    }

    /** @return array<string, array{array<string, string>}> posted data with no usable end-of-year group */
    public static function eoyUnusableGroupProvider(): array
    {
        return [
            'no group posted' => [[]],
            'every group is a string' => [['MVP' => 'abcd', 'Six' => 'abcd', 'ROY' => 'abcd', 'GM' => 'abcd']],
        ];
    }

    /** @param array<string, string> $post */
    #[\PHPUnit\Framework\Attributes\DataProvider('eoyUnusableGroupProvider')]
    public function testSubmitEoyVoteWithNoUsableGroupsSavesEmptySlots(array $post): void
    {
        $captured = $this->captureSubmission('eoy_vote', $post);

        $ballot = [
            'mvp_1' => '', 'mvp_2' => '', 'mvp_3' => '',
            'six_1' => '', 'six_2' => '', 'six_3' => '',
            'roy_1' => '', 'roy_2' => '', 'roy_3' => '',
            'gm_1' => '', 'gm_2' => '', 'gm_3' => '',
        ];
        $this->assertSame(['Test Team', $ballot], $captured);
        $this->assertSame([], $this->undefinedKeyWarnings);
    }

    public function testSubmitEoyVoteOnFailureRedisplaysEachPickInItsOwnSlot(): void
    {
        $this->arrangeSeason();

        /** @var array<string, array<int, string>> $redisplayed */
        $redisplayed = [];
        $ballotView = self::createMock(\Voting\Contracts\VotingBallotViewInterface::class);
        $ballotView->expects($this->once())->method('renderBallotForm')->willReturnCallback(
            static function (string $formAction, string $voterTeamName, int $teamid, string $phase, array $categories, array $selections = []) use (&$redisplayed): string {
                $redisplayed = $selections;
                return '';
            },
        );

        $svc = self::createStub(\Voting\Contracts\VotingSubmissionServiceInterface::class);
        $svc->method('submitEoyVote')->willReturn(\Voting\SubmissionResult::withErrors(['Rejected.']));

        $picks = [
            'MVP' => [1 => 'mvp-1', 2 => 'mvp-2', 3 => 'mvp-3'],
            'Six' => [1 => 'six-1', 2 => 'six-2', 3 => 'six-3'],
            'ROY' => [1 => 'roy-1', 2 => 'roy-2', 3 => 'roy-3'],
            'GM' => [1 => 'gm-1', 2 => 'gm-2', 3 => 'gm-3'],
        ];
        $controller = $this->makeController($ballotView, isAdmin: false, results: null, submissionService: $svc);
        $_POST = $picks;
        $this->stubCsrfToken('eoy_vote');

        $this->runAction($controller, static fn (\Voting\VotingController $c) => $c->submitEoyVote('testgm'));

        $this->assertSame($picks, $redisplayed);
    }

    private function runMain(\Voting\VotingController $controller, string $user): string
    {
        return $this->runAction($controller, static fn (\Voting\VotingController $c) => $c->main($user));
    }

    /**
     * PageLayout::footer() calls ob_end_flush(), so the action needs the same
     * buffering ModuleEntryPointTestCase::runModule() uses: L1 is sacrificial.
     * A second sacrificial level (L0) lets a doubled footer pop a spare buffer
     * instead of the capture one, so footerCount can report it.
     *
     * @param callable(\Voting\VotingController): void $action
     */
    private function runAction(\Voting\VotingController $controller, callable $action): string
    {
        $baseLevel = ob_get_level();
        ob_start(); // L2 — capture
        ob_start(); // L1 — sacrificial
        ob_start(); // L0 — sacrificial spare

        try {
            $action($controller);
        } finally {
            $this->footerCount = $baseLevel + 3 - ob_get_level();
            while (ob_get_level() > $baseLevel + 1) {
                ob_end_flush();
            }
        }

        return (string) ob_get_clean();
    }

    /**
     * Posts one ballot and returns the arguments the submission service received.
     * The warning recorder catches a slot read that skips its `?? null` guard,
     * which changes no saved value and shows up only as a PHP warning.
     *
     * @param 'asg_vote'|'eoy_vote' $formName
     * @param array<string, mixed> $post
     * @return list<mixed>
     */
    private function captureSubmission(string $formName, array $post): array
    {
        $this->arrangeSeason();

        /** @var list<mixed> $captured */
        $captured = [];
        $record = static function (mixed ...$args) use (&$captured): \Voting\SubmissionResult {
            $captured = array_values($args);
            return \Voting\SubmissionResult::success();
        };

        $svc = self::createMock(\Voting\Contracts\VotingSubmissionServiceInterface::class);
        $svc->expects($this->once())
            ->method($formName === 'asg_vote' ? 'submitAsgVote' : 'submitEoyVote')
            ->willReturnCallback($record);

        $controller = $this->makeController(
            self::createStub(\Voting\Contracts\VotingBallotViewInterface::class),
            isAdmin: false,
            results: null,
            submissionService: $svc,
        );
        $_POST = $post;
        $this->stubCsrfToken($formName);

        $this->undefinedKeyWarnings = [];
        $previousHandler = null;
        $previousHandler = set_error_handler(function (int $severity, string $message, string $file = '', int $line = 0) use (&$previousHandler): bool {
            if (!str_starts_with($message, 'Undefined array key')) {
                // Other warnings go on to PHPUnit's handler so failOnWarning still sees them.
                return $previousHandler !== null && $previousHandler($severity, $message, $file, $line) !== false;
            }
            $this->undefinedKeyWarnings[] = $message;
            return true;
        }, E_WARNING);
        try {
            $this->runAction(
                $controller,
                static fn (\Voting\VotingController $c) => $formName === 'asg_vote'
                    ? $c->submitAsgVote('testgm')
                    : $c->submitEoyVote('testgm'),
            );
        } finally {
            restore_error_handler();
        }

        return $captured;
    }

    private function stubCsrfToken(string $formName): void
    {
        $_POST['_csrf_token'] = \Security\CsrfGuard::generateRawToken($formName);
    }

    private function makeController(
        \Voting\Contracts\VotingBallotViewInterface $ballotView,
        bool $isAdmin,
        ?\Voting\Contracts\VotingResultsControllerInterface $results,
        ?\Voting\Contracts\VotingSubmissionServiceInterface $submissionService = null,
        ?\Voting\Contracts\VotingSubmissionViewInterface $submissionView = null,
        ?\Voting\Contracts\VotingBallotServiceInterface $ballotService = null,
    ): \Voting\VotingController {
        if ($ballotService === null) {
            $ballotService = self::createStub(\Voting\Contracts\VotingBallotServiceInterface::class);
            $ballotService->method('getBallotData')->willReturn([]);
        }

        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(true);

        $authService = self::createStub(\Auth\Contracts\AuthServiceInterface::class);
        $authService->method('isAdmin')->willReturn($isAdmin);
        $authService->method('getUsername')->willReturn('tester');

        $teamIdentity = self::createStub(\Repositories\Contracts\TeamIdentityRepositoryInterface::class);
        $teamIdentity->method('getTeamnameFromUsername')->willReturn('Test Team');
        $teamIdentity->method('getTidFromTeamname')->willReturn(1);

        return new \Voting\VotingController(
            $GLOBALS['mysqli_db'],
            $ballotService,
            $ballotView,
            $submissionService ?? self::createStub(\Voting\Contracts\VotingSubmissionServiceInterface::class),
            $submissionView ?? self::createStub(\Voting\Contracts\VotingSubmissionViewInterface::class),
            $nukeCompat,
            $authService,
            $teamIdentity,
            $results,
        );
    }

    /**
     * Two GM candidates on non-voter teams (Ann Lee/Team A, Bob Ray/Team B).
     * GM rows need no PlayerStats, so the fixture stays free of Player\Stats construction.
     *
     * @return list<array{code: string, title: string, instruction: string, candidates: list<array<string, mixed>>}>
     */
    private function twoGmCandidates(): array
    {
        return [[
            'code' => 'GM',
            'title' => 'GM of the Year',
            'instruction' => 'Select THREE.',
            'candidates' => [
                ['type' => 'gm', 'name' => 'Ann Lee', 'teamName' => 'Team A'],
                ['type' => 'gm', 'name' => 'Bob Ray', 'teamName' => 'Team B'],
            ],
        ]];
    }

    private function realBallotView(): \Voting\VotingBallotView
    {
        return new \Voting\VotingBallotView();
    }

    private function arrangeSeason(): void
    {
        $this->mockDb->onQuery('ibl_settings', [
            ['name' => 'Current Season Phase', 'setting_value' => 'Regular Season'],
            ['name' => 'Current Season Ending Year', 'setting_value' => '2026'],
            ['name' => 'Allow Trades', 'setting_value' => 'Yes'],
            ['name' => 'Allow Waiver Moves', 'setting_value' => 'Yes'],
        ]);
        $this->mockDb->onQuery('ibl_sim_dates', [
            ['sim' => 1, 'start_date' => '2025-11-01', 'end_date' => '2025-11-07'],
        ]);
        $this->mockDb->setMockData([]);
    }
}
