<?php

declare(strict_types=1);

namespace Tests\Extension;

use Eris\Generators;
use Extension\ExtensionOfferEvaluator;
use PHPUnit\Framework\Attributes\CoversClass;
use PHPUnit\Framework\TestCase;
use Random\Engine\Mt19937;
use Random\Randomizer;
use Tests\Support\PinnedErisSeed;

#[CoversClass(ExtensionOfferEvaluator::class)]
final class ExtensionOfferEvaluatorPropertyTest extends TestCase
{
    use PinnedErisSeed;

    /**
     * @param list<int> $v at least five yearly amounts
     * @return array{year1: int, year2: int, year3: int, year4: int, year5: int}
     */
    private static function toOffer(array $v): array
    {
        return ['year1' => $v[0], 'year2' => $v[1], 'year3' => $v[2], 'year4' => $v[3], 'year5' => $v[4]];
    }

    /**
     * @return array{
     *     offer: list<int>,
     *     demands: list<int>,
     *     teamFactors: array{wins: int, losses: int, tradition_wins: int, tradition_losses: int, money_committed_at_position: int},
     *     prefs: array{winner: int, tradition: int, loyalty: int, playing_time: int},
     *     length: int
     * }
     */
    private static function buildCase(int $seed): array
    {
        $random = new Randomizer(new Mt19937($seed));
        $length = $random->getInt(1, 5);
        $offer = [];
        $demands = [];
        for ($index = 0; $index < 6; $index++) {
            $offer[] = $index < $length ? $random->getInt(1, 1451) : 0;
            $demands[] = $index < 5 ? $random->getInt(1, 1451) : 0;
        }
        $wins = $random->getInt(0, 82);
        // tradition_wins/losses come from per-season averages (contract_avg_w/l), so they sum to 82.
        $tradWins = $random->getInt(0, 82);
        return [
            'offer' => $offer,
            'demands' => $demands,
            'teamFactors' => [
                'wins' => $wins,
                'losses' => 82 - $wins,
                'tradition_wins' => $tradWins,
                'tradition_losses' => 82 - $tradWins,
                'money_committed_at_position' => $random->getInt(0, 3000),
            ],
            'prefs' => [
                'winner' => $random->getInt(1, 5),
                'tradition' => $random->getInt(1, 5),
                'loyalty' => $random->getInt(1, 5),
                'playing_time' => $random->getInt(1, 5),
            ],
            'length' => $length,
        ];
    }

    public function testRaisingTheOfferNeverTurnsAcceptIntoReject(): void
    {
        $evaluator = new ExtensionOfferEvaluator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647), Generators::choose(0, 4), Generators::choose(1, 500))
            ->then(function (int $seed, int $yearIndex, int $bump) use ($evaluator): void {
                $case = self::buildCase($seed);
                $demands = self::toOffer($case['demands']);
                $before = $evaluator->evaluateOffer(self::toOffer($case['offer']), $demands, $case['teamFactors'], $case['prefs']);
                $raisedValues = $case['offer'];
                $raisedValues[$yearIndex % $case['length']] += $bump;
                $after = $evaluator->evaluateOffer(self::toOffer($raisedValues), $demands, $case['teamFactors'], $case['prefs']);
                self::assertSame($before['offerYears'], $after['offerYears']);
                self::assertGreaterThanOrEqual($before['offerValue'], $after['offerValue']);
                if ($before['accepted']) {
                    self::assertTrue($after['accepted'], json_encode([$case, $yearIndex, $bump], JSON_THROW_ON_ERROR));
                }
            });
    }

    public function testAdjustedValueIsAveragePerYearTimesModifierAndAcceptMatchesComparison(): void
    {
        $evaluator = new ExtensionOfferEvaluator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647))
            ->then(function (int $seed) use ($evaluator): void {
                $case = self::buildCase($seed);
                $result = $evaluator->evaluateOffer(self::toOffer($case['offer']), self::toOffer($case['demands']), $case['teamFactors'], $case['prefs']);
                $average = array_sum($case['offer']) / $case['length'];
                self::assertSame($case['length'], $result['offerYears']);
                self::assertEqualsWithDelta($average * $result['modifier'], $result['offerValue'], 1e-9);
                self::assertEqualsWithDelta(array_sum($case['demands']) / 5, $result['demandValue'], 1e-9);
                self::assertSame($result['offerValue'] >= $result['demandValue'], $result['accepted']);
            });
    }

    public function testOfferEqualToDemandsIsAcceptedWhenPlayerHasNoPreferences(): void
    {
        $evaluator = new ExtensionOfferEvaluator();
        $this->pinErisSeed(200);
        $this->forAll(Generators::choose(0, 2147483647))
            ->then(function (int $seed) use ($evaluator): void {
                $case = self::buildCase($seed);
                // Every preference at 1 gives modifier exactly 1.0, so the tie
                // offerValue == demandValue must accept.
                $prefs = ['winner' => 1, 'tradition' => 1, 'loyalty' => 1, 'playing_time' => 1];
                $demands = self::toOffer($case['demands']);
                $result = $evaluator->evaluateOffer($demands, $demands, $case['teamFactors'], $prefs);
                self::assertSame(1.0, $result['modifier']);
                self::assertEqualsWithDelta($result['demandValue'], $result['offerValue'], 1e-9);
                self::assertTrue($result['accepted']);
            });
    }
}
