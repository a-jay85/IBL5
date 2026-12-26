<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use Auth\Contracts\AuthServiceInterface;
use League\League;
use PHPUnit\Framework\Attributes\Group;
use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Security\CsrfGuard;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\Contracts\TradeOfferInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradingServiceInterface;
use Trading\Contracts\TradingViewInterface;
use Trading\TradingController;

/**
 * Runs the submit-offer partner check against the real ibl_team_info rows. Read-only.
 */
#[Group('database')]
class TradePartnerNameCheckTest extends DatabaseTestCase
{
    protected function tearDown(): void
    {
        $_SESSION = [];
        $_POST = [];

        parent::tearDown();
    }

    public function testEveryStoredTeamNameGetsItsFranchiseVerdict(): void
    {
        $result = $this->db->query('SELECT teamid, team_name FROM ibl_team_info');
        self::assertInstanceOf(\mysqli_result::class, $result);

        $expected = [];
        $actual = [];
        while (($row = $result->fetch_assoc()) !== null && $row !== false) {
            $teamid = $row['teamid'];
            $name = $row['team_name'];
            self::assertIsInt($teamid);
            self::assertIsString($name);

            $expected[$name] = League::isRealFranchise($teamid) ? 'accept' : 'refuse';
            $actual[$name] = $this->verdictFor($name);
        }

        self::assertSame($expected, $actual);
        // Literal rows, so an empty table cannot pass.
        self::assertSame('accept', $this->verdictFor('Stars'));
        self::assertSame('refuse', $this->verdictFor('Free Agents'));
    }

    public function testNamesTheColumnCollationMatchesAreStillRefused(): void
    {
        $repo = new \Repositories\TeamIdentityRepository($this->db);

        foreach (['stars', 'STARS', 'Stars '] as $name) {
            // The lookup finds a row for each, which is why the exact compare is needed.
            self::assertNotNull($repo->getTeamByName($name), "'{$name}' should match a row");
            self::assertSame('refuse', $this->verdictFor($name), "'{$name}' must be refused");
        }
    }

    private function verdictFor(string $partner): string
    {
        $_SESSION = [];
        $token = CsrfGuard::generateRawToken('trade_offer');
        $_POST = ['_csrf_token' => $token];

        $nukeCompat = self::createStub(\Utilities\NukeCompat::class);
        $nukeCompat->method('isUser')->willReturn(true);

        // Only the session-team lookup is faked; the partner lookup hits the real table.
        $realRepo = new \Repositories\TeamIdentityRepository($this->db);
        $repo = self::createStub(TeamIdentityRepositoryInterface::class);
        $repo->method('getTeamnameFromUsername')->willReturn('Metros');
        $repo->method('getTeamByName')->willReturnCallback($realRepo->getTeamByName(...));

        $tradeOffer = self::createStub(TradeOfferInterface::class);
        $tradeOffer->method('createTradeOffer')->willThrowException(new \Error('accept'));
        $auditLogger = self::createStub(LoggerInterface::class);
        $auditLogger->method('warning')->willThrowException(new \Error('refuse'));

        $controller = new TradingController(
            self::createStub(TradingServiceInterface::class),
            self::createStub(TradeOfferRepositoryInterface::class),
            $tradeOffer,
            self::createStub(TradingViewInterface::class),
            $repo,
            $nukeCompat,
            $this->db,
            self::createStub(TradeExecutionServiceInterface::class),
            self::createStub(AuthServiceInterface::class),
            $auditLogger,
        );

        try {
            $controller->submitTradeOffer(null, ['listeningTeam' => $partner, '_csrf_token' => $token]);
        } catch (\Error $e) {
            return $e->getMessage();
        }

        return 'returned';
    }
}
