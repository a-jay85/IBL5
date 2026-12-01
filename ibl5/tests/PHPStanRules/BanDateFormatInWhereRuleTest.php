<?php

declare(strict_types=1);

namespace Tests\PHPStanRules;

use PHPStan\Rules\Rule;
use PHPStan\Testing\RuleTestCase;
use PHPStanRules\BanDateFormatInWhereRule;

/**
 * @extends RuleTestCase<BanDateFormatInWhereRule>
 */
final class BanDateFormatInWhereRuleTest extends RuleTestCase
{
    private const FIXTURE_DIR = __DIR__ . '/Fixtures/classes/DateFormatInWhere';

    protected function getRule(): Rule
    {
        return new BanDateFormatInWhereRule();
    }

    public function testFlagsOccurrenceOneShapes(): void
    {
        $this->analyse(
            [self::FIXTURE_DIR . '/OccurrenceOne.php'],
            [
                [self::msg('b.game_date'), 13],
                [self::msg('r.game_date'), 19],
                [self::msg('c.clinch_date'), 24],
            ],
        );
    }

    public function testFlagsPredicateVariants(): void
    {
        $this->analyse(
            [self::FIXTURE_DIR . '/FlaggedVariants.php'],
            [
                [self::msg('t.d'), 12],
                [self::msg('`game_date`'), 13],
                [self::msg('t.d'), 14],
                [self::msg('u.d'), 15],
                [self::msg('t.d'), 16],
                [self::msg('t.d'), 18],
                [self::msg('t.d'), 19],
                [self::msg('t.e'), 19],
                [self::msg('t.d'), 22],
                [self::msg('t.f'), 23],
                [self::msg('t.g'), 24],
            ],
        );
    }

    public function testAllowsNonPredicateAndNonColumnShapes(): void
    {
        $this->analyse([self::FIXTURE_DIR . '/AllowedQueries.php'], []);
    }

    private static function msg(string $column): string
    {
        return sprintf(
            'DATE_FORMAT() wraps column %s in a WHERE/HAVING predicate, which prevents index use on that column. Compare the raw column against a range, or filter on a generated column.',
            $column,
        );
    }
}
