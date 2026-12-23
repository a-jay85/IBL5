<?php

declare(strict_types=1);

namespace Tests\Voting;

use PHPUnit\Framework\TestCase;
use Security\CsrfGuard;
use Voting\VotingBallotView;

/**
 * Binds the ballot's CSRF token to the form name VotingController validates in each phase.
 */
final class VotingBallotViewCsrfTest extends TestCase
{
    protected function setUp(): void
    {
        CsrfGuard::clearTokens();
    }

    protected function tearDown(): void
    {
        CsrfGuard::clearTokens();
    }

    private static function ballotToken(string $phase): string
    {
        $html = (new VotingBallotView())->renderBallotForm('action.php', 'Test Team', 1, $phase, []);
        $matched = preg_match('/name="_csrf_token" value="([0-9a-f]{64})"/', $html, $m);
        self::assertSame(1, $matched, $phase . ' ballot carries no 64-hex _csrf_token');

        return $m[1];
    }

    public function testRegularSeasonBallotTokenValidatesAsAsgVote(): void
    {
        self::assertTrue(CsrfGuard::validateToken(self::ballotToken('Regular Season'), 'asg_vote'));
    }

    public function testRegularSeasonBallotTokenRejectedAsEoyVote(): void
    {
        self::assertFalse(CsrfGuard::validateToken(self::ballotToken('Regular Season'), 'eoy_vote'));
    }

    public function testPlayoffsBallotTokenValidatesAsEoyVote(): void
    {
        self::assertTrue(CsrfGuard::validateToken(self::ballotToken('Playoffs'), 'eoy_vote'));
    }

    public function testPlayoffsBallotTokenRejectedAsAsgVote(): void
    {
        self::assertFalse(CsrfGuard::validateToken(self::ballotToken('Playoffs'), 'asg_vote'));
    }
}
