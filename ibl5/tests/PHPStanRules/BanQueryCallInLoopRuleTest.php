<?php

declare(strict_types=1);

namespace Tests\PHPStanRules;

use PHPStan\Rules\Rule;
use PHPStan\Testing\RuleTestCase;
use PHPStanRules\BanQueryCallInLoopRule;

/**
 * @extends RuleTestCase<BanQueryCallInLoopRule>
 */
final class BanQueryCallInLoopRuleTest extends RuleTestCase
{
    private const MESSAGE = '%s() runs once per loop iteration. Hoist the call above the loop and reuse its result, or add an inline ignore that says why each iteration needs a fresh call.';

    protected function getRule(): Rule
    {
        return new BanQueryCallInLoopRule();
    }

    public function testFlagsExportAndFetchCallsInLoopBodies(): void
    {
        $this->analyse(
            [__DIR__ . '/Fixtures/QueryCallInLoopFlagged.php'],
            [
                [sprintf(self::MESSAGE, 'buildRows'), 44],
                [sprintf(self::MESSAGE, 'getAllPlayersForExport'), 51],
                [sprintf(self::MESSAGE, 'exportCount'), 54],
                [sprintf(self::MESSAGE, 'buildRows'), 55],
                [sprintf(self::MESSAGE, 'exportStatic'), 58],
                [sprintf(self::MESSAGE, 'fetchAll'), 73],
                [sprintf(self::MESSAGE, 'fetchOne'), 75],
                [sprintf(self::MESSAGE, 'fetchAll'), 79],
                [sprintf(self::MESSAGE, 'fetchOne'), 80],
            ],
        );
    }

    public function testIgnoresCallsThatRunOncePerLoop(): void
    {
        $this->analyse([__DIR__ . '/Fixtures/QueryCallInLoopNotFlagged.php'], []);
    }

    public function testDoesNotFlagCrossMethodQueryShapes(): void
    {
        $this->analyse([__DIR__ . '/Fixtures/QueryCallInLoopCrossMethod.php'], []);
    }
}
