<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use Database\BaseMysqliRepository;
use League\LeagueContext;
use PHPUnit\Framework\Attributes\Group;
use Psr\Log\NullLogger;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\TradeAssetRepository;
use Trading\TradeItemType;
use Trading\TradeOfferRepository;
use Trading\UnsendableTradeOfferFinder;
use Trading\UnsendableTradeOfferSweeper;

/** The delete nests under DatabaseTestCase's transaction, so rollback restores everything the sweep removes. */
#[Group('database')]
class UnsendableTradeOfferSweeperIntegrationTest extends DatabaseTestCase
{
    /** @var list<array{team: string, message: string}> */
    private array $sent = [];

    public function testSweepRemovesOnlyTheDeadOffer(): void
    {
        [$dead, $live, $completed] = $this->seedThreeOffers();

        $result = $this->sweeper()->sweep(false, static function (string $line): void {
        });

        self::assertSame(0, $result['failed']);
        self::assertSame([0, 0, 0], $this->rowCounts($dead));
        self::assertSame([1, 2, 1], $this->rowCounts($live));
        self::assertSame([1, 1, 0], $this->rowCounts($completed));
        self::assertSame(['Metros', 'Stars'], array_column($this->sentAbout($dead), 'team'));
        self::assertStringContainsString('who is now on the Cougars.', $this->sentAbout($dead)[0]['message']);
        self::assertSame([], $this->sentAbout($live));
        self::assertSame([], $this->sentAbout($completed));
    }

    public function testSecondSweepSendsNothing(): void
    {
        [$dead] = $this->seedThreeOffers();
        $sweeper = $this->sweeper();
        $quiet = static function (string $line): void {
        };
        $sweeper->sweep(false, $quiet);
        self::assertNotSame([], $this->sentAbout($dead));
        $this->sent = [];

        $second = $sweeper->sweep(false, $quiet);

        self::assertSame(0, $second['declined']);
        self::assertSame([], $this->sent);
    }

    public function testFromDbReadsIblTablesUnderAnOlympicsContext(): void
    {
        [$dead, $live] = $this->seedThreeOffers();
        $olympics = new LeagueContext();
        $olympics->setLeague(LeagueContext::LEAGUE_OLYMPICS);
        BaseMysqliRepository::setSharedLeagueContext($olympics);
        // A new LeagueContext reads the cookie, so an unpinned one would follow it too.
        $previousCookie = $_COOKIE[LeagueContext::COOKIE_NAME] ?? null;
        $_COOKIE[LeagueContext::COOKIE_NAME] = LeagueContext::LEAGUE_OLYMPICS;
        $lines = '';

        try {
            // Dry run: fromDb wires the real Discord sender, which must not fire here.
            UnsendableTradeOfferSweeper::fromDb(
                $this->db,
                new \Repositories\TeamIdentityRepository($this->db),
            )->sweep(true, static function (string $line) use (&$lines): void {
                $lines .= $line . "\n";
            });
        } finally {
            BaseMysqliRepository::clearSharedLeagueContext();
            if ($previousCookie === null) {
                unset($_COOKIE[LeagueContext::COOKIE_NAME]);
            } else {
                $_COOKIE[LeagueContext::COOKIE_NAME] = $previousCookie;
            }
        }

        self::assertStringContainsString("offer {$dead}: ", $lines);
        self::assertStringContainsString('who is now on the Cougars.', $lines);
        self::assertStringNotContainsString("offer {$live}: ", $lines);
    }

    /**
     * @return array{int, int, int} dead, live and completed offer ids
     */
    private function seedThreeOffers(): array
    {
        $this->insertTestPlayer(200040711, 'Sweep Moved', ['teamid' => 3]);
        $this->insertTestPlayer(200040712, 'Sweep Stayed', ['teamid' => 1]);

        $dead = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($dead, 200040711, TradeItemType::Player->value, 'Metros', 'Stars');
        $this->insertTradeInfoRow($dead, 0, TradeItemType::Cash->value, 'Metros', 'Stars');
        $this->insertTradeCashRow($dead, 'Metros', 'Stars', ['salary_yr1' => 200]);

        $live = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($live, 200040712, TradeItemType::Player->value, 'Metros', 'Stars');
        $this->insertTradeInfoRow($live, 0, TradeItemType::Cash->value, 'Metros', 'Stars');
        $this->insertTradeCashRow($live, 'Metros', 'Stars', ['salary_yr1' => 200]);

        $completed = $this->insertTradeOfferRow();
        $this->insertTradeInfoRow($completed, 200040711, TradeItemType::Player->value, 'Metros', 'Cougars', 'completed');

        return [$dead, $live, $completed];
    }

    private function sweeper(): UnsendableTradeOfferSweeper
    {
        $offers = new TradeOfferRepository($this->db);

        return new UnsendableTradeOfferSweeper(
            new UnsendableTradeOfferFinder(
                $offers,
                new TradeAssetRepository($this->db),
                new \Repositories\TeamIdentityRepository($this->db),
            ),
            $offers,
            function (string $team, string $message): void {
                $this->sent[] = ['team' => $team, 'message' => $message];
            },
            new NullLogger(),
        );
    }

    /**
     * @return list<array{team: string, message: string}>
     */
    private function sentAbout(int $offerId): array
    {
        return array_values(array_filter(
            $this->sent,
            static fn (array $sent): bool => str_contains($sent['message'], "offer #{$offerId} "),
        ));
    }

    /**
     * @return array{int, int, int} rows in the offer, info and cash tables
     */
    private function rowCounts(int $offerId): array
    {
        return [
            $this->countRows('SELECT COUNT(*) FROM ibl_trade_offers WHERE id = ' . $offerId),
            $this->countRows('SELECT COUNT(*) FROM ibl_trade_info WHERE tradeofferid = ' . $offerId),
            $this->countRows('SELECT COUNT(*) FROM ibl_trade_cash WHERE trade_offer_id = ' . $offerId),
        ];
    }

    private function countRows(string $sql): int
    {
        $result = $this->db->query($sql);
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_row();

        return (int) ($row[0] ?? 0);
    }
}
