<?php

declare(strict_types=1);

namespace PHPStanRules;

use PhpParser\Node;
use PhpParser\Node\Expr;
use PhpParser\Node\Identifier;
use PhpParser\Node\Stmt;
use PhpParser\NodeTraverser;
use PhpParser\NodeVisitor;
use PhpParser\NodeVisitorAbstract;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * Flags an export build or a base-repository fetch that runs once per loop
 * iteration (a-jay85/IBL5-backlog#1641). Lexical only: a call that reaches a
 * query through another method is not seen.
 *
 * @implements Rule<Stmt>
 */
final class BanQueryCallInLoopRule implements Rule
{
    public const MESSAGE = '%s() runs once per loop iteration. Hoist the call above the loop and reuse its result, or add an inline ignore that says why each iteration needs a fresh call.';
    private const EXPORT_NAME_PATTERN = '/^(?:buildRows|export[A-Z]\w*|\w+ForExport)$/';
    private const REPOSITORY_FETCH_METHODS = ['fetchall', 'fetchone'];
    private const REPOSITORY_BASE = 'Database\\BaseMysqliRepository';

    public function getNodeType(): string
    {
        return Stmt::class;
    }

    /**
     * @param Stmt $node
     * @return list<\PHPStan\Rules\IdentifierRuleError>
     */
    public function processNode(Node $node, Scope $scope): array
    {
        if (!self::isLoop($node)) {
            return [];
        }

        $classReflection = $scope->getClassReflection();
        $inRepository = $classReflection !== null
            && in_array(self::REPOSITORY_BASE, $classReflection->getParentClassesNames(), true);

        $errors = [];
        foreach (self::collectCalls(self::perIterationRegions($node)) as $call) {
            if (!$call->name instanceof Identifier) {
                continue;
            }
            $name = $call->name->toString();
            $isExport = preg_match(self::EXPORT_NAME_PATTERN, $name) === 1;
            $isFetch = $inRepository
                && $call instanceof Expr\MethodCall
                && $call->var instanceof Expr\Variable
                && $call->var->name === 'this'
                && in_array(strtolower($name), self::REPOSITORY_FETCH_METHODS, true);
            if (!$isExport && !$isFetch) {
                continue;
            }
            $errors[] = RuleErrorBuilder::message(sprintf(self::MESSAGE, $name))
                ->identifier('ibl.queryCallInLoop')
                ->line($call->getStartLine())
                ->build();
        }

        return $errors;
    }

    private static function isLoop(Node $node): bool
    {
        return $node instanceof Stmt\Foreach_
            || $node instanceof Stmt\For_
            || $node instanceof Stmt\While_
            || $node instanceof Stmt\Do_;
    }

    /**
     * The parts of a loop that run on every iteration.
     *
     * @return list<Node>
     */
    private static function perIterationRegions(Stmt $loop): array
    {
        if ($loop instanceof Stmt\Foreach_) {
            return array_values($loop->stmts);
        }
        if ($loop instanceof Stmt\For_) {
            return array_values([...$loop->cond, ...$loop->loop, ...$loop->stmts]);
        }
        if ($loop instanceof Stmt\While_ || $loop instanceof Stmt\Do_) {
            return array_values([$loop->cond, ...$loop->stmts]);
        }

        return [];
    }

    /**
     * Method and static calls reached from the given nodes, stopping at
     * function boundaries. A nested loop contributes only its run-once parts;
     * its own processNode call reports the rest.
     *
     * @param array<Node> $nodes
     * @return list<Expr\MethodCall|Expr\NullsafeMethodCall|Expr\StaticCall>
     */
    private static function collectCalls(array $nodes): array
    {
        $visitor = new class (self::collectCalls(...)) extends NodeVisitorAbstract {
            /** @var list<Expr\MethodCall|Expr\NullsafeMethodCall|Expr\StaticCall> */
            public array $calls = [];

            /** @param \Closure(array<Node>): list<Expr\MethodCall|Expr\NullsafeMethodCall|Expr\StaticCall> $collect */
            public function __construct(private \Closure $collect)
            {
            }

            public function enterNode(Node $node): ?int
            {
                if (
                    $node instanceof Expr\Closure
                    || $node instanceof Expr\ArrowFunction
                    || $node instanceof Stmt\Function_
                    || $node instanceof Stmt\ClassLike
                ) {
                    return NodeVisitor::DONT_TRAVERSE_CHILDREN;
                }
                if ($node instanceof Stmt\Foreach_) {
                    $this->calls = [...$this->calls, ...($this->collect)([$node->expr])];
                    return NodeVisitor::DONT_TRAVERSE_CHILDREN;
                }
                if ($node instanceof Stmt\For_) {
                    $this->calls = [...$this->calls, ...($this->collect)($node->init)];
                    return NodeVisitor::DONT_TRAVERSE_CHILDREN;
                }
                if ($node instanceof Stmt\While_ || $node instanceof Stmt\Do_) {
                    return NodeVisitor::DONT_TRAVERSE_CHILDREN;
                }
                if (
                    $node instanceof Expr\MethodCall
                    || $node instanceof Expr\NullsafeMethodCall
                    || $node instanceof Expr\StaticCall
                ) {
                    $this->calls[] = $node;
                }

                return null;
            }
        };

        $traverser = new NodeTraverser();
        $traverser->addVisitor($visitor);
        $traverser->traverse($nodes);

        return $visitor->calls;
    }
}
