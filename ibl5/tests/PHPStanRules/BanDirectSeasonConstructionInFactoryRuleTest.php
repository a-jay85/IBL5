<?php

declare(strict_types=1);

namespace Tests\PHPStanRules;

use PHPStan\Rules\Rule;
use PHPStan\Testing\RuleTestCase;
use PHPStanRules\BanDirectSeasonConstructionInFactoryRule;

/**
 * Rule tests for the direct-Season-construction ban in module factories (ADR-0295).
 *
 * @extends RuleTestCase<BanDirectSeasonConstructionInFactoryRule>
 */
final class BanDirectSeasonConstructionInFactoryRuleTest extends RuleTestCase
{
    private const MESSAGE = 'Module factory builds Season\Season directly. Use $this->services->season() for the IBL Season, '
        . 'or \Season\SharedSeason::get($db, $leagueContext) when the Season must follow the current league '
        . '(ADR-0295).';

    private const FACTORIES = __DIR__ . '/../../phpstan-rules/Fixtures/classes/Module/Factories/';

    protected function getRule(): Rule
    {
        return new BanDirectSeasonConstructionInFactoryRule();
    }

    public function testFlagsFullyQualifiedConstructionInFactory(): void
    {
        $this->analyse(
            [self::FACTORIES . 'DirectSeasonFullyQualifiedFactory.php'],
            [
                [self::MESSAGE, 19],
                [self::MESSAGE, 26],
                [self::MESSAGE, 31],
            ],
        );
    }

    public function testFlagsImportedAndAliasedConstructionInFactory(): void
    {
        $this->analyse(
            [self::FACTORIES . 'DirectSeasonImportedFactory.php'],
            [
                [self::MESSAGE, 14],
                [self::MESSAGE, 19],
            ],
        );
    }

    public function testAllowsSharedSeasonAndModuleServicesInFactory(): void
    {
        $this->analyse(
            [self::FACTORIES . 'SharedSeasonFactory.php'],
            [],
        );
    }

    public function testIgnoresAnotherClassNamedSeason(): void
    {
        $this->analyse(
            [self::FACTORIES . 'LookalikeSeasonFactory.php'],
            [],
        );
    }

    public function testIgnoresConstructionOutsideFactoriesDirectory(): void
    {
        $this->analyse(
            [__DIR__ . '/../../phpstan-rules/Fixtures/DirectSeasonOutsideFactories.php'],
            [],
        );
    }
}
