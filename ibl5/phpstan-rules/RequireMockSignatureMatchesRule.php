<?php

declare(strict_types=1);

namespace PHPStanRules;

use PhpParser\Error;
use PhpParser\Node;
use PhpParser\Node\Arg;
use PhpParser\Node\Expr\ClassConstFetch;
use PhpParser\Node\Expr\FuncCall;
use PhpParser\Node\Identifier;
use PhpParser\Node\IntersectionType;
use PhpParser\Node\Name;
use PhpParser\Node\NullableType;
use PhpParser\Node\Scalar\String_;
use PhpParser\Node\Stmt;
use PhpParser\Node\Stmt\Class_;
use PhpParser\Node\Stmt\ClassLike;
use PhpParser\Node\Stmt\ClassMethod;
use PhpParser\Node\Stmt\TraitUse;
use PhpParser\Node\UnionType;
use PhpParser\NodeFinder;
use PhpParser\NodeTraverser;
use PhpParser\NodeVisitor\NameResolver;
use PhpParser\ParserFactory;
use PHPStan\Analyser\DependencyTracker;
use PHPStan\Analyser\Scope;
use PHPStan\Node\FileNode;
use PHPStan\Reflection\ReflectionProvider;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * Requires a test stand-in for a production class to keep the production signatures.
 *
 * A stand-in that drops a parameter, flips static/instance, or adds a public method
 * passes under PHPUnit while the same call fails in production. The rule pairs a
 * stand-in with its production class two ways: a `class_alias(<Tests\ class>, <production name>)`
 * call, and a class under `tests/` declared with a production FQCN. It reads both
 * classes by parsing their source at the composer PSR-4 paths, because PHPStan's
 * reflection resolves the production name to the stand-in under `phpstan-tests.neon`
 * and would compare the stand-in with itself.
 *
 * Every path the rule reads is declared through `DependencyTracker`, so a cached
 * run re-checks when a mock or production file changes.
 *
 * @phpstan-type ParamSig array{name: string, type: ?string, optional: bool, byRef: bool, variadic: bool}
 * @phpstan-type MethodSig array{name: string, static: bool, params: list<ParamSig>, return: ?string}
 *
 * @implements Rule<FileNode>
 */
final class RequireMockSignatureMatchesRule implements Rule
{
    private const IDENTIFIER = 'ibl.mockSignatureMismatch';
    private const TESTS_NAMESPACE = 'Tests\\';

    /** @var list<string> */
    private const BUILTIN_TYPES = [
        'int', 'float', 'string', 'bool', 'array', 'callable', 'iterable', 'object', 'mixed',
        'void', 'null', 'never', 'false', 'true', 'self', 'static', 'parent',
    ];

    private readonly string $productionRoot;
    private readonly string $testsRoot;

    /** @var array<string, list<Stmt>> */
    private array $parsed = [];

    public function __construct(
        private readonly ReflectionProvider $reflectionProvider,
        ?string $productionRoot = null,
        ?string $testsRoot = null,
    ) {
        $this->productionRoot = $productionRoot ?? dirname(__DIR__) . '/classes';
        $this->testsRoot = $testsRoot ?? dirname(__DIR__) . '/tests';
    }

    public function getNodeType(): string
    {
        return FileNode::class;
    }

    /**
     * @param FileNode $node
     * @param Scope&DependencyTracker $scope
     * @return list<\PHPStan\Rules\IdentifierRuleError>
     */
    public function processNode(Node $node, Scope $scope): array
    {
        $errors = [];
        $finder = new NodeFinder();

        foreach ($finder->findInstanceOf($node->getNodes(), FuncCall::class) as $call) {
            if (!$call->name instanceof Name || $call->name->toLowerString() !== 'class_alias') {
                continue;
            }
            array_push($errors, ...$this->checkAlias($call, $scope));
        }

        if (str_starts_with($scope->getFile(), $this->testsRoot . '/')) {
            foreach ($finder->findInstanceOf($node->getNodes(), Class_::class) as $class) {
                $name = $class->namespacedName ?? null;
                if ($name === null || $this->isTestsName($name->toString())) {
                    continue;
                }
                $production = $name->toString();
                if ($this->readSource($this->productionPath($production), $scope) === null) {
                    continue;
                }
                array_push($errors, ...$this->comparePair($production, $production, $class, $class->getStartLine(), $scope));
            }
        }

        return $errors;
    }

    /**
     * @param Scope&DependencyTracker $scope
     * @return list<\PHPStan\Rules\IdentifierRuleError>
     */
    private function checkAlias(FuncCall $call, Scope $scope): array
    {
        $line = $call->getStartLine();
        $mock = $this->literalClassName($call->args[0] ?? null);
        $production = $this->literalClassName($call->args[1] ?? null);

        if ($mock === null || $production === null) {
            return [$this->error(
                'class_alias() needs literal class names (a string or ::class) so the mock signature check can pair the mock with its production class.',
                $line,
            )];
        }

        if (!$this->isTestsName($mock) || $this->isTestsName($production)) {
            return [];
        }

        return $this->comparePair($mock, $production, null, $line, $scope);
    }

    private function literalClassName(?Node $arg): ?string
    {
        if (!$arg instanceof Arg || $arg->unpack || $arg->name !== null) {
            return null;
        }

        $value = $arg->value;
        if ($value instanceof String_) {
            return ltrim($value->value, '\\');
        }

        if (
            $value instanceof ClassConstFetch
            && $value->class instanceof Name
            && $value->name instanceof Identifier
            && $value->name->toLowerString() === 'class'
        ) {
            $name = $value->class->toString();
            if (in_array(strtolower($name), ['self', 'static', 'parent'], true)) {
                return null;
            }

            return ltrim($name, '\\');
        }

        return null;
    }

    /**
     * @param Scope&DependencyTracker $scope
     * @return list<\PHPStan\Rules\IdentifierRuleError>
     */
    private function comparePair(string $mock, string $production, ?ClassLike $mockClass, int $line, Scope $scope): array
    {
        $productionPath = $this->productionPath($production);
        $productionStmts = $this->readSource($productionPath, $scope);

        if ($productionStmts === null) {
            if (!$this->reflectionProvider->hasClass($production)) {
                return [];
            }
            $reflection = $this->reflectionProvider->getClass($production);
            $file = $reflection->isBuiltin() ? null : $reflection->getFileName();
            if ($file !== null && str_starts_with($file, $this->testsRoot . '/')) {
                return [];
            }

            return [$this->error(sprintf(
                '%s exists outside %s (%s), so the mock signature check cannot read its real signatures.',
                $production,
                $this->productionRoot,
                $file ?? 'built in',
            ), $line)];
        }

        if ($mockClass === null) {
            $mockPath = $this->mockPath($mock);
            $mockStmts = $mockPath === null ? null : $this->readSource($mockPath, $scope);
            $mockClass = $mockStmts === null ? null : $this->findClass($mockStmts, $mock);
            if ($mockClass === null) {
                return [$this->error(sprintf(
                    'Cannot find the source of mock %s at %s.',
                    $mock,
                    $mockPath ?? $this->testsRoot,
                ), $line)];
            }
        }

        $productionClass = $this->findClass($productionStmts, $production);
        if ($productionClass === null) {
            return [$this->error(sprintf(
                '%s does not declare %s, so the mock signature check cannot compare %s with it.',
                $productionPath,
                $production,
                $mock,
            ), $line)];
        }

        if (
            $mockClass instanceof Class_
            && $mockClass->extends !== null
            && strcasecmp($mockClass->extends->toString(), $production) === 0
        ) {
            return [];
        }

        try {
            $productionMethods = $this->collectMethods($productionClass, $production, false, $scope, []);
            $mockMethods = $this->collectMethods($mockClass, $mock, true, $scope, []);
        } catch (\RuntimeException $e) {
            return [$this->error($e->getMessage(), $line)];
        }

        $errors = [];
        foreach ($mockMethods as $name => $mockMethod) {
            if (!isset($productionMethods[$name])) {
                $errors[] = $this->error(sprintf(
                    'Mock %s declares public method %s(), which %s does not have.',
                    $mock,
                    $mockMethod['name'],
                    $production,
                ), $line);
                continue;
            }

            $productionMethod = $productionMethods[$name];
            $fragments = $this->differences($productionMethod, $mockMethod);
            if ($fragments !== []) {
                $errors[] = $this->error(sprintf(
                    'Mock %s::%s() does not match %s::%s(): %s.',
                    $mock,
                    $mockMethod['name'],
                    $production,
                    $productionMethod['name'],
                    implode('; ', $fragments),
                ), $line);
            }
        }

        return $errors;
    }

    /**
     * @param MethodSig $productionMethod
     * @param MethodSig $mockMethod
     * @return list<string>
     */
    private function differences(array $productionMethod, array $mockMethod): array
    {
        $fragments = [];

        if ($productionMethod['static'] !== $mockMethod['static']) {
            $fragments[] = $mockMethod['static']
                ? 'is static in the mock and an instance method in production'
                : 'is an instance method in the mock and static in production';
        }

        $productionParams = $productionMethod['params'];
        $mockParams = $mockMethod['params'];

        foreach ($productionParams as $i => $productionParam) {
            if (!isset($mockParams[$i])) {
                $fragments[] = 'drops parameter $' . $productionParam['name'];
                continue;
            }
            $mockParam = $mockParams[$i];

            if ($mockParam['name'] !== $productionParam['name']) {
                $fragments[] = sprintf(
                    'names parameter #%d $%s where production has $%s',
                    $i + 1,
                    $mockParam['name'],
                    $productionParam['name'],
                );
            }
            if ($mockParam['byRef'] !== $productionParam['byRef'] || $mockParam['variadic'] !== $productionParam['variadic']) {
                $fragments[] = sprintf(
                    'passes $%s differently from production (by reference or variadic)',
                    $productionParam['name'],
                );
            }
            if (!$mockParam['optional'] && $productionParam['optional']) {
                $fragments[] = sprintf('requires $%s, which production makes optional', $productionParam['name']);
            }
            if (!$this->isTypeAllowed($mockParam['type'], $productionParam['type'])) {
                $fragments[] = sprintf(
                    'types $%s as %s where production has %s',
                    $productionParam['name'],
                    $mockParam['type'] ?? 'untyped',
                    $productionParam['type'] ?? 'untyped',
                );
            }
        }

        foreach (array_slice($mockParams, count($productionParams)) as $extra) {
            if (!$extra['optional']) {
                $fragments[] = 'adds required parameter $' . $extra['name'];
            }
        }

        $isConstructor = strtolower($mockMethod['name']) === '__construct';
        if (!$isConstructor && $productionMethod['return'] !== $mockMethod['return']) {
            $fragments[] = sprintf(
                'returns %s where production returns %s',
                $mockMethod['return'] ?? 'no declared type',
                $productionMethod['return'] ?? 'no declared type',
            );
        }

        return $fragments;
    }

    private function isTypeAllowed(?string $mockType, ?string $productionType): bool
    {
        if ($mockType === $productionType || $mockType === null || $mockType === 'mixed') {
            return true;
        }

        if ($productionType === null) {
            return false;
        }

        $productionMembers = explode('|', $productionType);
        $productionMembers[] = 'null';
        sort($productionMembers);
        if (implode('|', array_unique($productionMembers)) === $mockType) {
            return true;
        }

        if ($mockType === 'object' && $this->isSingleClassType($productionType)) {
            return true;
        }

        return false;
    }

    private function isSingleClassType(string $type): bool
    {
        return !str_contains($type, '|')
            && !str_contains($type, '&')
            && !in_array($type, self::BUILTIN_TYPES, true);
    }

    /**
     * Public methods of the class and everything it inherits, child entries winning.
     *
     * @param Scope&DependencyTracker $scope
     * @param array<string, true> $visited
     * @return array<string, MethodSig>
     * @throws \RuntimeException when a parent or trait cannot be read under the side's root
     */
    private function collectMethods(ClassLike $class, string $fqcn, bool $mockSide, Scope $scope, array $visited): array
    {
        $visited[strtolower($fqcn)] = true;

        $methods = [];
        foreach ($class->getMethods() as $method) {
            if ($method->isPublic()) {
                $methods[strtolower($method->name->toString())] = $this->signature($method);
            }
        }

        $inherited = [];
        foreach ($class->stmts as $stmt) {
            if ($stmt instanceof TraitUse) {
                foreach ($stmt->traits as $trait) {
                    $inherited[] = $trait->toString();
                }
            }
        }
        if ($class instanceof Class_ && $class->extends !== null) {
            $inherited[] = $class->extends->toString();
        }

        foreach ($inherited as $name) {
            if (isset($visited[strtolower($name)])) {
                continue;
            }
            $path = $mockSide ? $this->mockPath($name) : $this->productionPath($name);
            $stmts = $path === null ? null : $this->readSource($path, $scope);
            $ancestor = $stmts === null ? null : $this->findClass($stmts, $name);
            if ($ancestor === null) {
                throw new \RuntimeException(sprintf(
                    'Cannot read the inherited methods of %s: its parent or trait %s is not under %s.',
                    $fqcn,
                    $name,
                    $mockSide ? $this->testsRoot : $this->productionRoot,
                ));
            }
            $methods += $this->collectMethods($ancestor, $name, $mockSide, $scope, $visited);
        }

        return $methods;
    }

    /**
     * @return MethodSig
     */
    private function signature(ClassMethod $method): array
    {
        $params = [];
        foreach ($method->params as $param) {
            $name = $param->var instanceof Node\Expr\Variable && is_string($param->var->name) ? $param->var->name : '';
            $params[] = [
                'name' => $name,
                'type' => $this->normalizeType($param->type),
                'optional' => $param->default !== null || $param->variadic,
                'byRef' => $param->byRef,
                'variadic' => $param->variadic,
            ];
        }

        return [
            'name' => $method->name->toString(),
            'static' => $method->isStatic(),
            'params' => $params,
            'return' => $this->normalizeType($method->returnType),
        ];
    }

    private function normalizeType(Node\Identifier|Name|Node\ComplexType|null $type): ?string
    {
        if ($type === null) {
            return null;
        }

        $members = array_values(array_unique($this->typeMembers($type)));
        sort($members);

        return implode('|', $members);
    }

    /**
     * @return list<string>
     */
    private function typeMembers(Node\Identifier|Name|Node\ComplexType $type): array
    {
        if ($type instanceof Identifier) {
            return [strtolower($type->name)];
        }
        if ($type instanceof Name) {
            return [strtolower(ltrim($type->toString(), '\\'))];
        }
        if ($type instanceof NullableType) {
            return [...$this->typeMembers($type->type), 'null'];
        }
        if ($type instanceof UnionType) {
            $members = [];
            foreach ($type->types as $member) {
                array_push($members, ...$this->typeMembers($member));
            }

            return $members;
        }
        if ($type instanceof IntersectionType) {
            $members = [];
            foreach ($type->types as $member) {
                array_push($members, ...$this->typeMembers($member));
            }
            sort($members);

            return [implode('&', $members)];
        }

        return [];
    }

    /**
     * @param list<Stmt> $stmts
     */
    private function findClass(array $stmts, string $fqcn): ?ClassLike
    {
        $found = (new NodeFinder())->findFirst(
            $stmts,
            static fn (Node $n): bool => $n instanceof ClassLike
                && ($n->namespacedName ?? null) !== null
                && strcasecmp($n->namespacedName->toString(), $fqcn) === 0,
        );

        return $found instanceof ClassLike ? $found : null;
    }

    private function productionPath(string $fqcn): string
    {
        $relative = str_replace('\\', '/', $fqcn);
        $path = $this->productionRoot . '/' . $relative . '.php';

        return $path;
    }

    private function mockPath(string $fqcn): ?string
    {
        if (!$this->isTestsName($fqcn)) {
            return null;
        }

        return $this->testsRoot . '/' . str_replace('\\', '/', substr($fqcn, strlen(self::TESTS_NAMESPACE))) . '.php';
    }

    private function isTestsName(string $fqcn): bool
    {
        return str_starts_with(strtolower($fqcn), strtolower(self::TESTS_NAMESPACE));
    }

    /**
     * The only place that touches a source path. Declares the path to PHPStan first,
     * so a missing file is watched until someone creates it, and a parse-cache hit
     * still declares its own dependency.
     *
     * @param Scope&DependencyTracker $scope
     * @return list<Stmt>|null null when the file is missing or unparsable
     */
    private function readSource(string $path, Scope $scope): ?array
    {
        $scope->trackFileDependency($path);

        if (isset($this->parsed[$path])) {
            return $this->parsed[$path];
        }
        if (!is_file($path)) {
            return null;
        }

        $code = file_get_contents($path);
        if ($code === false) {
            return null;
        }

        try {
            $stmts = (new ParserFactory())->createForHostVersion()->parse($code);
        } catch (Error) {
            return null;
        }
        if ($stmts === null) {
            return null;
        }

        $traverser = new NodeTraverser(new NameResolver());
        $resolved = [];
        foreach ($traverser->traverse($stmts) as $stmt) {
            if ($stmt instanceof Stmt) {
                $resolved[] = $stmt;
            }
        }
        $this->parsed[$path] = $resolved;

        return $resolved;
    }

    private function error(string $message, int $line): \PHPStan\Rules\IdentifierRuleError
    {
        return RuleErrorBuilder::message($message)
            ->identifier(self::IDENTIFIER)
            ->line($line)
            ->build();
    }
}
