<?php

declare(strict_types=1);

namespace PHPStanRules;

use PhpParser\Node;
use PhpParser\Node\Expr\New_;
use PhpParser\Node\Name;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * Bans `new Season\Season(...)` in module factories (ADR-0295).
 *
 * Applies only to files under classes/Module/Factories/. A factory takes its Season
 * from ModuleServices::season() or from Season\SharedSeason::get().
 *
 * @implements Rule<New_>
 */
final class BanDirectSeasonConstructionInFactoryRule implements Rule
{
    private const FACTORY_PATH_FRAGMENT = '/classes/Module/Factories/';

    private const SEASON_CLASS = 'Season\\Season';

    public function getNodeType(): string
    {
        return New_::class;
    }

    /**
     * @param New_ $node
     * @return list<\PHPStan\Rules\IdentifierRuleError>
     */
    public function processNode(Node $node, Scope $scope): array
    {
        if (!str_contains(str_replace('\\', '/', $scope->getFile()), self::FACTORY_PATH_FRAGMENT)) {
            return [];
        }
        if (!$node->class instanceof Name) {
            return [];
        }
        // PHP class names are case-insensitive.
        if (strcasecmp($scope->resolveName($node->class), self::SEASON_CLASS) !== 0) {
            return [];
        }

        return [
            RuleErrorBuilder::message(
                'Module factory builds Season\Season directly. Use $this->services->season() for the IBL Season, '
                . 'or \Season\SharedSeason::get($db, $leagueContext) when the Season must follow the current league '
                . '(ADR-0295).'
            )
                ->identifier('ibl.factoryDirectSeasonConstruction')
                ->build(),
        ];
    }
}
