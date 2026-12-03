<?php

declare(strict_types=1);

namespace PHPStanRules;

use PhpParser\Node;
use PhpParser\Node\ComplexType;
use PhpParser\Node\Expr\Variable;
use PhpParser\Node\Identifier;
use PhpParser\Node\IntersectionType;
use PhpParser\Node\Name;
use PhpParser\Node\NullableType;
use PhpParser\Node\Stmt\ClassMethod;
use PhpParser\Node\UnionType;
use PHPStan\Analyser\Scope;
use PHPStan\Reflection\ClassReflection;
use PHPStan\Reflection\ReflectionProvider;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * Flags a method or constructor parameter natively typed as a concrete *Repository class
 * when that class implements its own matching <ShortName>Interface (ADR-0001: consumers
 * depend on repository interfaces). Property-only types are out of scope.
 *
 * @implements Rule<ClassMethod>
 */
final class BanConcreteRepositoryTypeHintRule implements Rule
{
    public function __construct(private readonly ReflectionProvider $reflectionProvider)
    {
    }

    public function getNodeType(): string
    {
        return ClassMethod::class;
    }

    /**
     * @param ClassMethod $node
     * @return list<\PHPStan\Rules\IdentifierRuleError>
     */
    public function processNode(Node $node, Scope $scope): array
    {
        $errors = [];
        foreach ($node->params as $param) {
            foreach ($this->classNames($param->type) as $name) {
                if ($name->isSpecialClassName()) {
                    continue;
                }
                $className = $scope->resolveName($name);
                if (!str_ends_with($className, 'Repository') || !$this->reflectionProvider->hasClass($className)) {
                    continue;
                }
                $class = $this->reflectionProvider->getClass($className);
                if ($class->isInterface() || $class->isTrait() || $class->isEnum()) {
                    continue;
                }
                $interface = $this->matchingInterface($class);
                if ($interface === null) {
                    continue;
                }
                $paramName = $param->var instanceof Variable && is_string($param->var->name) ? $param->var->name : '?';
                $errors[] = RuleErrorBuilder::message(sprintf(
                    'Parameter $%s of %s() is typed as concrete repository %s. Per ADR-0001, type it as %s instead.',
                    $paramName,
                    $node->name->toString(),
                    $class->getName(),
                    $interface,
                ))
                    ->identifier('ibl.concreteRepositoryTypeHint')
                    ->line($param->getStartLine())
                    ->build();
            }
        }

        return $errors;
    }

    /** @return list<Name> */
    private function classNames(Identifier|Name|ComplexType|null $type): array
    {
        if ($type instanceof Name) {
            return [$type];
        }
        if ($type instanceof NullableType) {
            return $this->classNames($type->type);
        }
        if ($type instanceof UnionType || $type instanceof IntersectionType) {
            $names = [];
            foreach ($type->types as $inner) {
                $names = [...$names, ...$this->classNames($inner)];
            }

            return $names;
        }

        return [];
    }

    private function matchingInterface(ClassReflection $class): ?string
    {
        $expected = basename(str_replace('\\', '/', $class->getName())) . 'Interface';
        foreach ($class->getInterfaces() as $interface) {
            if (basename(str_replace('\\', '/', $interface->getName())) === $expected) {
                return $interface->getName();
            }
        }

        return null;
    }
}
