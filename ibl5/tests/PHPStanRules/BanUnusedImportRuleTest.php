<?php

declare(strict_types=1);

namespace Tests\PHPStanRules;

use PHPStan\Rules\Rule;
use PHPStan\Testing\RuleTestCase;
use PHPStanRules\BanUnusedImportRule;

/**
 * @extends RuleTestCase<BanUnusedImportRule>
 */
final class BanUnusedImportRuleTest extends RuleTestCase
{
    protected function getRule(): Rule
    {
        return new BanUnusedImportRule();
    }

    public function testReportsUnusedSanitizerImport(): void
    {
        $this->analyse(
            [__DIR__ . '/Fixtures/UnusedImportSanitizer.php'],
            [['Unused import Utilities\HtmlSanitizer.', 7]],
        );
    }

    public function testAcceptsEveryUsedImportForm(): void
    {
        $this->analyse([__DIR__ . '/Fixtures/UnusedImportUsedForms.php'], []);
    }

    public function testReportsNearMissImports(): void
    {
        $this->analyse(
            [__DIR__ . '/Fixtures/UnusedImportNearMisses.php'],
            [
                ['Unused import Q\Widget.', 7],
                ['Unused import Q\Gadget.', 8],
                ['Unused import const I\MAX.', 9],
                ['Unused import N\Unused.', 10],
                ['Unused import function O\neverCalled.', 11],
            ],
        );
    }

    public function testReportsUnusedImportInBracedNamespace(): void
    {
        $this->analyse(
            [__DIR__ . '/Fixtures/UnusedImportBracedNamespace.php'],
            [['Unused import Q\R.', 6]],
        );
    }
}
