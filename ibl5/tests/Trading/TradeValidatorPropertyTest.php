<?php

declare(strict_types=1);

namespace Tests\Trading;

use Eris\Generators;
use PHPUnit\Framework\Attributes\CoversClass;
use PHPUnit\Framework\TestCase;
use Random\Engine\Mt19937;
use Random\Randomizer;
use Tests\Support\PinnedErisSeed;
use Tests\WideUnit\Mocks\MockDatabase;
use Trading\TradeValidator;

/**
 * Property tests for the trade money rules in docs/LEAGUE_RULES.md § Trades:
 * every team ends at or under the hard cap (7000) and at or under 15 players;
 * any cash amount in a season is at least 100.
 */
#[CoversClass(TradeValidator::class)]
final class TradeValidatorPropertyTest extends TestCase
{
    use PinnedErisSeed;

    private const HARD_CAP = 7000;
    private const ROSTER_MAX = 15;

    /**
     * Builds a balanced multi-party cap trade from one scalar seed. Total cap
     * sent equals total cap received. Post-trade totals often land on 6999 to
     * 7002 so the cap edge is hit.
     *
     * @return list<array{teamName: string, currentSeasonCapTotal: int, capSent: int, capReceived: int}>
     */
    private static function buildBalancedParties(int $partyCount, int $seed): array
    {
        $random = new Randomizer(new Mt19937($seed));
        $sent = [];
        $pool = 0;
        for ($i = 0; $i < $partyCount; $i++) {
            $sent[$i] = $random->getInt(0, 900);
            $pool += $sent[$i];
        }
        // Split the pool of sent money across the parties.
        $received = array_fill(0, $partyCount, 0);
        for ($unit = $pool; $unit > 0;) {
            $chunk = min($unit, $random->getInt(1, 300));
            $received[$random->getInt(0, $partyCount - 1)] += $chunk;
            $unit -= $chunk;
        }
        $edge = [6999, 7000, 7001, 7002];
        $parties = [];
        for ($i = 0; $i < $partyCount; $i++) {
            $post = $random->getInt(0, 2) === 0
                ? $random->getInt(5500, 8500)
                : $edge[$random->getInt(0, 3)];
            $parties[] = [
                'teamName' => 'team' . $i,
                'currentSeasonCapTotal' => $post + $sent[$i] - $received[$i],
                'capSent' => $sent[$i],
                'capReceived' => $received[$i],
            ];
        }
        return $parties;
    }

    private function newValidator(?MockDatabase $db = null): TradeValidator
    {
        return new TradeValidator($db ?? new MockDatabase());
    }

    public function testPartyCapTotalsConserveMoneyAndOverCapMeansAboveHardCap(): void
    {
        $validator = $this->newValidator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(2, 5), Generators::choose(0, 2147483647))
            ->then(function (int $partyCount, int $seed) use ($validator): void {
                $parties = self::buildBalancedParties($partyCount, $seed);
                $result = $validator->validateSalaryCapsForParties($parties);
                /** @var list<array{teamName: string, postTradeCapTotal: int, overCap: bool}> $out */
                $out = $result->getContext();
                self::assertCount($partyCount, $out);

                $startSum = array_sum(array_column($parties, 'currentSeasonCapTotal'));
                $postSum = array_sum(array_column($out, 'postTradeCapTotal'));
                self::assertSame($startSum, $postSum, 'a balanced trade changed the combined cap total');

                $anyOver = false;
                foreach ($out as $i => $row) {
                    $expectedTotal = $parties[$i]['currentSeasonCapTotal'] - $parties[$i]['capSent'] + $parties[$i]['capReceived'];
                    self::assertSame($expectedTotal, $row['postTradeCapTotal']);
                    self::assertSame($expectedTotal > self::HARD_CAP, $row['overCap'], "total {$expectedTotal}");
                    $anyOver = $anyOver || $expectedTotal > self::HARD_CAP;
                }
                self::assertSame(!$anyOver, $result->isValid());
            });
    }

    public function testSwappingUserAndPartnerSwapsTotalsAndErrors(): void
    {
        $validator = $this->newValidator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647))
            ->then(function (int $seed) use ($validator): void {
                $parties = self::buildBalancedParties(2, $seed);
                [$u, $p] = $parties;
                $forward = $validator->validateSalaryCaps([
                    'userCurrentSeasonCapTotal' => $u['currentSeasonCapTotal'],
                    'partnerCurrentSeasonCapTotal' => $p['currentSeasonCapTotal'],
                    'userCapSentToPartner' => $u['capSent'],
                    'partnerCapSentToUser' => $p['capSent'],
                ]);
                $swapped = $validator->validateSalaryCaps([
                    'userCurrentSeasonCapTotal' => $p['currentSeasonCapTotal'],
                    'partnerCurrentSeasonCapTotal' => $u['currentSeasonCapTotal'],
                    'userCapSentToPartner' => $p['capSent'],
                    'partnerCapSentToUser' => $u['capSent'],
                ]);
                /** @var array{userPostTradeCapTotal: int, partnerPostTradeCapTotal: int} $f */
                $f = $forward->getContext();
                /** @var array{userPostTradeCapTotal: int, partnerPostTradeCapTotal: int} $s */
                $s = $swapped->getContext();
                self::assertSame($f['userPostTradeCapTotal'], $s['partnerPostTradeCapTotal']);
                self::assertSame($f['partnerPostTradeCapTotal'], $s['userPostTradeCapTotal']);

                $userOverForward = $f['userPostTradeCapTotal'] > self::HARD_CAP;
                $partnerOverForward = $f['partnerPostTradeCapTotal'] > self::HARD_CAP;
                self::assertSame($userOverForward || $partnerOverForward, !$forward->isValid());
                self::assertSame($forward->isValid(), $swapped->isValid());

                $forwardMessages = $forward->getErrorMessages();
                $swappedMessages = $swapped->getErrorMessages();
                self::assertCount(($userOverForward ? 1 : 0) + ($partnerOverForward ? 1 : 0), $forwardMessages);
                self::assertCount(count($forwardMessages), $swappedMessages);
                // The "you" error follows the user slot, the "other team" error the partner slot.
                self::assertSame($userOverForward, self::hasMessage($forwardMessages, 'puts you over'));
                self::assertSame($partnerOverForward, self::hasMessage($forwardMessages, 'puts other team over'));
                self::assertSame($partnerOverForward, self::hasMessage($swappedMessages, 'puts you over'));
                self::assertSame($userOverForward, self::hasMessage($swappedMessages, 'puts other team over'));
            });
    }

    /**
     * @param list<string> $messages
     */
    private static function hasMessage(array $messages, string $needle): bool
    {
        foreach ($messages as $message) {
            if (str_contains($message, $needle)) {
                return true;
            }
        }
        return false;
    }

    public function testMinimumCashIsValidExactlyWhenEveryNonzeroAmountIsAtLeast100(): void
    {
        $validator = $this->newValidator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647))
            ->then(function (int $seed) use ($validator): void {
                $random = new Randomizer(new Mt19937($seed));
                $edge = [0, 99, 100, 101];
                $build = static function () use ($random, $edge): array {
                    $amounts = [];
                    for ($year = 1; $year <= 6; $year++) {
                        $amounts[$year] = $random->getInt(0, 3) === 0
                            ? $random->getInt(0, 400)
                            : $edge[$random->getInt(0, 3)];
                    }
                    return $amounts;
                };
                $user = $build();
                $partner = $build();
                $expected = true;
                foreach ([...$user, ...$partner] as $amount) {
                    if ($amount !== 0 && $amount < 100) {
                        $expected = false;
                    }
                }
                self::assertSame($expected, $validator->validateMinimumCashAmounts($user, $partner)->isValid());
            });
    }

    public function testRosterIsOverLimitExactlyWhenPostTradeCountExceeds15(): void
    {
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(10, 17), Generators::choose(0, 4), Generators::choose(0, 4))
            ->then(function (int $current, int $sent, int $received): void {
                // MockDatabase returns the same count for every team.
                $db = new MockDatabase();
                $db->setMockData([['cnt' => $current]]);
                $validator = $this->newValidator($db);
                $result = $validator->validateRosterLimitsForParties([
                    ['teamId' => 1, 'teamName' => 'a', 'playersSent' => $sent, 'playersReceived' => $received],
                    ['teamId' => 2, 'teamName' => 'b', 'playersSent' => $received, 'playersReceived' => $sent],
                ]);
                /** @var list<array{teamName: string, postTradeRoster: int, overLimit: bool}> $rows */
                $rows = $result->getContext();
                $postA = $current - $sent + $received;
                $postB = $current - $received + $sent;
                self::assertSame($postA, $rows[0]['postTradeRoster']);
                self::assertSame($postB, $rows[1]['postTradeRoster']);
                self::assertSame($postA > self::ROSTER_MAX, $rows[0]['overLimit']);
                self::assertSame($postB > self::ROSTER_MAX, $rows[1]['overLimit']);
                self::assertSame($postA <= self::ROSTER_MAX && $postB <= self::ROSTER_MAX, $result->isValid());
            });
    }
}
