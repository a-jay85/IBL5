<?php

declare(strict_types=1);

namespace Tests\PHPStanRules;

use PhpParser\NodeTraverser;
use PhpParser\NodeVisitor\NameResolver;
use PhpParser\ParserFactory;
use PHPStan\Analyser\DependencyTracker;
use PHPStan\Analyser\Scope;
use PHPStan\Node\FileNode;
use PHPStan\Rules\Rule;
use PHPStan\Testing\RuleTestCase;
use PHPUnit\Framework\MockObject\Stub;
use PHPStanRules\RequireMockSignatureMatchesRule;

/**
 * @extends RuleTestCase<RequireMockSignatureMatchesRule>
 */
final class RequireMockSignatureMatchesRuleTest extends RuleTestCase
{
    private const FIXTURES = __DIR__ . '/Fixtures/MockSignature';
    private const PRODUCTION_ROOT = self::FIXTURES . '/classes';
    private const TESTS_ROOT = self::FIXTURES . '/tests';

    private ?string $productionRoot = null;
    private ?string $testsRoot = null;

    protected function getRule(): Rule
    {
        return new RequireMockSignatureMatchesRule($this->createReflectionProvider(), $this->productionRoot, $this->testsRoot);
    }

    private function useFixtureRoots(): void
    {
        $this->productionRoot = self::PRODUCTION_ROOT;
        $this->testsRoot = self::TESTS_ROOT;
    }

    private static function nativeClassName(string $name): string
    {
        self::assertTrue(class_exists($name, false));

        return (new \ReflectionClass($name))->getName();
    }

    private function alias(string $name): string
    {
        return self::FIXTURES . '/aliases/' . $name . '.php';
    }

    private const STATIC_MISMATCH = 'Mock Tests\MockSigFixture\LedgerMock::find() does not match MockSigFixture\Ledger::find(): '
        . 'is static in the mock and an instance method in production.';

    public function testReportsEachSignatureDifferenceForAliasedMock(): void
    {
        $this->useFixtureRoots();
        $prefix = 'Mock Tests\MockSigFixture\WidgetMock::';
        $this->analyse([$this->alias('DriftAlias')], [
            [$prefix . '__construct() does not match MockSigFixture\Widget::__construct(): drops parameter $label.', 5],
            [$prefix . 'lookupName() does not match MockSigFixture\Widget::lookupName(): drops parameter $db.', 5],
            [$prefix . 'post() does not match MockSigFixture\Widget::post(): names parameter #1 $channel where production has $channelName.', 5],
            [$prefix . 'render() does not match MockSigFixture\Widget::render(): returns bool where production returns string.', 5],
            [$prefix . 'count() does not match MockSigFixture\Widget::count(): requires $limit, which production makes optional.', 5],
            [$prefix . 'seed() does not match MockSigFixture\Widget::seed(): types $value as string where production has int.', 5],
            ['Mock Tests\MockSigFixture\WidgetMock declares public method debugDump(), which MockSigFixture\Widget does not have.', 5],
        ]);
    }

    public function testFlagsStaticInstanceMismatchFromStringLiteralAlias(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('StringLiteralAlias')], [[self::STATIC_MISMATCH, 5]]);
    }

    public function testFlagsDroppedParameterOnSameNameStandIn(): void
    {
        $this->useFixtureRoots();
        $this->analyse([self::TESTS_ROOT . '/SameNameStandIn.php'], [
            ['Mock MockSigFixture\Ledger::find() does not match MockSigFixture\Ledger::find(): drops parameter $db.', 7],
        ]);
    }

    public function testAllowsWiderMockTypesAndProductionOnlyMethods(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('CleanAlias')], []);
    }

    public function testSkipsAliasWithoutProductionSource(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('MockOnlyNameAlias')], []);
    }

    public function testFlagsAliasOverClassOutsideProductionRoot(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('OutsideRootAlias')], [
            [
                'ArrayObject exists outside ' . self::PRODUCTION_ROOT
                . ' (built in), so the mock signature check cannot read its real signatures.',
                5,
            ],
        ]);
    }

    public function testFlagsNonLiteralAliasArgument(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('DynamicAlias')], [
            [
                'class_alias() needs literal class names (a string or ::class) so the mock signature check can pair the mock with its production class.',
                6,
            ],
        ]);
    }

    public function testFlagsMissingMockSource(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('MissingMockAlias')], [
            ['Cannot find the source of mock Tests\MockSigFixture\NoSuchMock at ' . self::TESTS_ROOT . '/MockSigFixture/NoSuchMock.php.', 5],
        ]);
    }

    public function testFlagsProductionFileWithoutDeclaredClass(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('HollowAlias')], [
            [
                self::PRODUCTION_ROOT . '/MockSigFixture/Hollow.php does not declare MockSigFixture\Hollow, '
                . 'so the mock signature check cannot compare Tests\MockSigFixture\WidgetMock with it.',
                5,
            ],
        ]);
    }

    public function testFlagsAncestorOutsideProductionRoot(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('ExternalAncestorAlias')], [
            [
                'Cannot read the inherited methods of MockSigFixture\Derived: its parent or trait ArrayObject is not under '
                . self::PRODUCTION_ROOT . '.',
                5,
            ],
        ]);
    }

    public function testCountsInheritedProductionMethods(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('InheritedMethodAlias')], []);
    }

    public function testSkipsMockThatExtendsProductionClass(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('ExtendsProductionAlias')], []);
    }

    public function testIgnoresNearMissClassAliasCalls(): void
    {
        $this->useFixtureRoots();
        $this->analyse([$this->alias('NearMissAlias')], []);
    }

    public function testIgnoresShortNameMatchUnderTestsNamespace(): void
    {
        $this->useFixtureRoots();
        $this->analyse([self::TESTS_ROOT . '/ShortNameOnly.php'], []);
    }

    public function testReportsDriftWhileProductionNameIsAliasedToMock(): void
    {
        $this->useFixtureRoots();
        require_once self::TESTS_ROOT . '/MockSigFixture/LedgerMock.php';
        if (!class_exists('MockSigFixture\Ledger', false)) {
            class_alias('Tests\MockSigFixture\LedgerMock', 'MockSigFixture\Ledger');
        }
        self::assertSame('Tests\MockSigFixture\LedgerMock', self::nativeClassName('MockSigFixture\Ledger'));

        $this->analyse([$this->alias('StringLiteralAlias')], [[self::STATIC_MISMATCH, 5]]);
    }

    public function testRealSeasonPairIsCleanWhileAliasIsInForce(): void
    {
        if (!class_exists('Season\Season', false)) {
            class_alias('Tests\WideUnit\Mocks\Season', 'Season\Season');
        }
        self::assertSame('Tests\WideUnit\Mocks\Season', (new \ReflectionClass('Season\Season'))->getName());

        $this->analyse([$this->alias('RealSeasonAlias')], []);
    }

    public function testTracksEveryFileItReadsForTheResultCache(): void
    {
        $this->useFixtureRoots();
        $rule = $this->getRule();
        self::assertInstanceOf(RequireMockSignatureMatchesRule::class, $rule);

        $inherited = [
            self::PRODUCTION_ROOT . '/MockSigFixture/Child.php',
            self::PRODUCTION_ROOT . '/MockSigFixture/Base.php',
            self::TESTS_ROOT . '/MockSigFixture/ChildMock.php',
        ];

        foreach ([1, 2] as $_run) {
            $tracked = $this->runAndCollectTrackedPaths($rule, $this->alias('InheritedMethodAlias'));
            foreach ($inherited as $path) {
                self::assertContains($path, $tracked);
            }
        }

        $tracked = $this->runAndCollectTrackedPaths($rule, $this->alias('MockOnlyNameAlias'));
        self::assertContains(self::PRODUCTION_ROOT . '/MockOnlyName.php', $tracked);
        self::assertFileDoesNotExist(self::PRODUCTION_ROOT . '/MockOnlyName.php');
    }

    /**
     * @return list<string>
     */
    private function runAndCollectTrackedPaths(RequireMockSignatureMatchesRule $rule, string $file): array
    {
        $code = file_get_contents($file);
        self::assertIsString($code);
        $stmts = (new ParserFactory())->createForHostVersion()->parse($code);
        self::assertNotNull($stmts);
        $stmts = (new NodeTraverser(new NameResolver()))->traverse($stmts);

        $tracked = [];
        /** @var Scope&DependencyTracker&Stub $scope */
        $scope = self::createStubForIntersectionOfInterfaces([Scope::class, DependencyTracker::class]);
        $scope->method('getFile')->willReturn($file);
        $scope->method('trackFileDependency')->willReturnCallback(
            static function (string $path) use (&$tracked): void {
                $tracked[] = $path;
            },
        );

        // @phpstan-ignore phpstanApi.constructor (RuleTestCase::analyse() hides tracked files, so the rule input is built by hand)
        $rule->processNode(new FileNode($stmts), $scope);

        return $tracked;
    }
}
