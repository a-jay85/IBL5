<?php

declare(strict_types=1);

namespace PHPStanRules;

use PhpParser\Node;
use PhpParser\Node\Stmt\ClassMethod;
use PHPStan\Analyser\Scope;
use PHPStan\Collectors\Collector;
use PHPStan\Reflection\ClassReflection;

/**
 * Collects non-private method declarations so BanUnusedCodeRule can check each
 * name against a disk scan of the whole tree.
 *
 * Skips private methods (PHPStan core reports those), magic methods and
 * constructors, methods marked @api, anonymous classes, and methods that
 * implement a vendor or built-in contract (only the framework calls those).
 *
 * @implements Collector<ClassMethod, array{string, string, int}>
 */
final class MethodDeclarationCollector implements Collector
{
    public function getNodeType(): string
    {
        return ClassMethod::class;
    }

    /**
     * @param ClassMethod $node
     * @return array{string, string, int}|null
     */
    public function processNode(Node $node, Scope $scope): ?array
    {
        if (!$scope->isInClass() || $node->isPrivate()) {
            return null;
        }

        $name = $node->name->toString();
        if (str_starts_with($name, '__')) {
            return null;
        }

        $docComment = $node->getDocComment();
        if ($docComment !== null && preg_match('/@api\b/', $docComment->getText()) === 1) {
            return null;
        }

        $classReflection = $scope->getClassReflection();
        if ($classReflection === null || $classReflection->isAnonymous()) {
            return null;
        }

        if ($this->implementsExternalContract($classReflection, $name)) {
            return null;
        }

        return [$classReflection->getName(), $name, $node->getStartLine()];
    }

    private function implementsExternalContract(ClassReflection $class, string $name): bool
    {
        $ancestors = [...$class->getParents(), ...array_values($class->getInterfaces())];
        foreach ($ancestors as $ancestor) {
            if (!$ancestor->hasNativeMethod($name)) {
                continue;
            }
            $file = $ancestor->getFileName();
            if ($file === null || str_contains($file, '/vendor/')) {
                return true;
            }
        }

        return false;
    }
}
