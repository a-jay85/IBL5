<?php

declare(strict_types=1);

namespace Tests\Updater\Steps;

use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
use Updater\Steps\FillCollegeStep;

class FillCollegeStepTest extends TestCase
{
    public function testDatabaseErrorIsLoggedAndRethrown(): void
    {
        $db = self::createStub(\mysqli::class);
        $db->method('prepare')->willThrowException(new \RuntimeException('boom'));

        $message = 'Failed to fill college from the draft tables: boom';
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->once())
            ->method('error')
            ->with('FillCollegeStep database error', ['error' => $message]);

        try {
            (new FillCollegeStep($db, $logger))->execute();
            self::fail('Expected a RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertSame($message, $e->getMessage());
            self::assertSame(1002, $e->getCode());
        }
    }

    public function testUpdateScriptRunsTheStepAfterThePlayerFileImport(): void
    {
        // phpunit-hygiene-allow: step order is the property; updateAllTheThings.php requires mainfile.php at top level, so no seam exists
        $script = file_get_contents(__DIR__ . '/../../../scripts/updateAllTheThings.php');
        self::assertIsString($script);

        $import = strpos($script, 'addStep(new Updater\Steps\ParsePlayerFileStep(');
        $fill = strpos($script, 'addStep(new Updater\Steps\FillCollegeStep(');
        self::assertIsInt($import);
        self::assertIsInt($fill);
        self::assertGreaterThan($import, $fill);
    }
}
