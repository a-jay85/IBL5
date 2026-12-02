<?php

declare(strict_types=1);

namespace Tests\PHPStanRules;

use PHPStan\Collectors\Collector;
use PHPStan\Rules\Rule;
use PHPStan\Testing\RuleTestCase;
use PHPStanRules\BanUnusedCodeRule;
use PHPStanRules\MethodDeclarationCollector;

/**
 * @extends RuleTestCase<BanUnusedCodeRule>
 */
final class BanUnusedCodeRuleTest extends RuleTestCase
{
    protected function getRule(): Rule
    {
        $files = glob(__DIR__ . '/Fixtures/UnusedCode*.php');
        if ($files === false) {
            $files = [];
        }

        return new BanUnusedCodeRule($files);
    }

    /**
     * @return list<Collector<\PhpParser\Node, mixed>>
     */
    protected function getCollectors(): array
    {
        return [new MethodDeclarationCollector()];
    }

    public function testReportsUncalledPublicMethods(): void
    {
        $this->analyse(
            [__DIR__ . '/Fixtures/UnusedCodeUncalledMethods.php'],
            [
                [self::message('UnusedCodeUncalledMethods', 'toArray'), 9],
                [self::message('UnusedCodeUncalledMethods', 'reset'), 14],
            ],
        );
    }

    public function testReportsUnreferencedInterfaceMethodAndImplementation(): void
    {
        $this->analyse(
            [__DIR__ . '/Fixtures/UnusedCodeTitleCount.php'],
            [
                [self::message('TitleCountRepositoryInterface', 'getNumberOfTitles'), 9],
                [self::message('UnusedCodeTitleCount', 'getNumberOfTitles'), 14],
            ],
        );
    }

    public function testReportsUncalledStaticMethod(): void
    {
        $this->analyse(
            [__DIR__ . '/Fixtures/UnusedCodeStaticRedirect.php'],
            [[self::message('UnusedCodeStaticRedirect', 'sendWithPassthrough'), 9]],
        );
    }

    public function testSkipsVendorContractMagicApiAndPrivateMethods(): void
    {
        $this->analyse([__DIR__ . '/Fixtures/UnusedCodeExemptions.php'], []);
    }

    public function testCountsEveryReferenceForm(): void
    {
        $this->analyse(
            [
                __DIR__ . '/Fixtures/UnusedCodeReferenceForms.php',
                __DIR__ . '/Fixtures/UnusedCodeCaller.php',
            ],
            [],
        );
    }

    public function testNearMissesDoNotCountAsReferences(): void
    {
        $this->analyse(
            [__DIR__ . '/Fixtures/UnusedCodeNearMisses.php'],
            [
                [self::message('UnusedCodeNearMissesFirst', 'nearMissDeclared'), 9],
                [self::message('UnusedCodeNearMissesSecond', 'nearMissDeclared'), 16],
                [self::message('UnusedCodeNearMissesSecond', 'nearMissComment'), 21],
                [self::message('UnusedCodeNearMissesSecond', 'nearMissVariable'), 25],
            ],
        );
    }

    private static function message(string $class, string $method): string
    {
        return sprintf(
            'Method Tests\PHPStanRules\Fixtures\%s::%s() is never referenced in the code base. '
            . 'Delete it, or add @api with a line naming its caller.',
            $class,
            $method,
        );
    }
}
