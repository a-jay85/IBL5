<?php

declare(strict_types=1);

namespace Tests\PHPStanRules;

use PHPStan\Rules\Rule;
use PHPStan\Testing\RuleTestCase;
use PHPStanRules\BanConcreteRepositoryTypeHintRule;

/**
 * @extends RuleTestCase<BanConcreteRepositoryTypeHintRule>
 */
final class BanConcreteRepositoryTypeHintRuleTest extends RuleTestCase
{
    private const DIR = __DIR__ . '/Fixtures/classes/ConcreteRepoTypeHint';
    // Matches the fixture directory so the composer PSR-4 map can reflect the classes.
    private const NS = 'Tests\\PHPStanRules\\Fixtures\\classes\\ConcreteRepoTypeHint';

    protected function getRule(): Rule
    {
        return new BanConcreteRepositoryTypeHintRule(self::createReflectionProvider());
    }

    public function testFlagsEveryConcreteRepositoryParameterShape(): void
    {
        $this->analyse([...$this->typeFiles(), self::DIR . '/FlaggedConsumers.php'], [
            [$this->message('widgets', '__construct'), 11],
            [$this->message('widgets', '__construct'), 21],
            [$this->message('widgets', 'wrap'), 29],
            [$this->message('first', '__construct'), 37],
            [$this->message('second', '__construct'), 38],
        ]);
    }

    public function testAllowsInterfaceDecoratorUnmatchedAndNonRepositoryTypes(): void
    {
        $this->analyse([...$this->typeFiles(), self::DIR . '/AllowedConsumer.php'], []);
    }

    /** @return list<string> */
    private function typeFiles(): array
    {
        $names = ['WidgetRepositoryInterface', 'WidgetRepository', 'CachedWidgetRepository',
            'LooseRepository', 'WidgetFormatterInterface', 'WidgetFormatter'];

        return array_map(static fn (string $n): string => self::DIR . '/' . $n . '.php', $names);
    }

    private function message(string $param, string $method): string
    {
        return sprintf(
            'Parameter $%s of %s() is typed as concrete repository %s\\WidgetRepository. '
            . 'Per ADR-0001, type it as %s\\WidgetRepositoryInterface instead.',
            $param,
            $method,
            self::NS,
            self::NS,
        );
    }
}
