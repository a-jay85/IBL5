<?php

declare(strict_types=1);

namespace Tests\WideUnit\Scripts;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * Runs the CLI scripts in a temp tree, so none reaches a config file or a
 * database (backlog #2792).
 */
final class LocalClassLoaderScriptsTest extends TestCase
{
    private string $tmp = '';

    protected function setUp(): void
    {
        $this->tmp = sys_get_temp_dir() . '/lcl-scripts-' . bin2hex(random_bytes(6));
        mkdir($this->tmp . '/ibl5', 0700, true);
    }

    protected function tearDown(): void
    {
        $this->deleteTree($this->tmp);
    }

    /**
     * @param list<string> $arguments
     */
    #[DataProvider('scriptProvider')]
    public function testScriptRegistersItsOwnClassesDirectory(string $script, array $arguments): void
    {
        $this->copyIntoTree($script);
        $this->writeTreeFile('vendor/autoload.php', "<?php\n");
        $this->writeTreeFile('classes/Bootstrap/LocalClassLoader.php', <<<'PHP'
            <?php
            namespace Bootstrap;
            final class LocalClassLoader
            {
                public static function register(string $classesDir): void
                {
                    echo 'LOCAL-LOADER:' . realpath($classesDir);
                    exit(0);
                }
            }
            PHP);

        [$code, $output] = $this->runTreeScript($script, $arguments);

        self::assertSame(0, $code, $output);
        self::assertStringContainsString('LOCAL-LOADER:' . realpath($this->tmp . '/ibl5/classes'), $output);
    }

    /**
     * @return array<string, array{string, list<string>}>
     */
    public static function scriptProvider(): array
    {
        $scripts = [
            'bin/check-coverage',
            'bin/migrate',
            'bin/migrate-seed',
            'bin/purge-page-cache',
            'bin/rebuild-h2h-records-cache',
            'bin/rebuild-record-holders-cache',
            'bin/refresh-team-season-records',
            'bin/warm-cache',
            'migrations/migrate_gm_awards.php',
            'migrations/migrate_team_awards.php',
            'scripts/engParser.php',
            'scripts/generate_api_key.php',
            'scripts/list-retirement-candidates.php',
            'scripts/plrAdvanceBirdYears.php',
            'scripts/plrAdvanceYearsOfExperience.php',
            'scripts/plrDropUnsignedFreeAgentsToWaivers.php',
        ];

        $cases = [];
        foreach ($scripts as $script) {
            // generate_api_key.php checks its arguments before the autoload line.
            $arguments = $script === 'scripts/generate_api_key.php' ? ['Owner Name'] : [];
            $cases[$script] = [$script, $arguments];
        }

        return $cases;
    }

    public function testVendorSymlinkScriptLoadsItsOwnTreesClass(): void
    {
        $script = 'scripts/plrAdvanceBirdYears.php';
        $this->copyIntoTree($script);
        $this->copyIntoTree('classes/Bootstrap/LocalClassLoader.php');
        $vendor = realpath(dirname(__DIR__, 3) . '/vendor');
        self::assertIsString($vendor);
        self::assertTrue(symlink($vendor, $this->tmp . '/ibl5/vendor'));
        $this->writeTreeFile('classes/PlrParser/PlrBulkEditSession.php', <<<'PHP'
            <?php
            namespace PlrParser;
            final class PlrBulkEditSession
            {
                public static function fromCliArgs(string $mode, array $args): never
                {
                    echo 'LOCAL-TREE-CLASS';
                    exit(0);
                }
            }
            PHP);

        [$code, $output] = $this->runTreeScript($script, []);

        self::assertSame(0, $code, $output);
        self::assertSame('LOCAL-TREE-CLASS', $output);
    }

    private function copyIntoTree(string $relative): void
    {
        $this->writeTreeFile($relative, (string) file_get_contents(dirname(__DIR__, 3) . '/' . $relative));
    }

    private function writeTreeFile(string $relative, string $contents): void
    {
        $path = $this->tmp . '/ibl5/' . $relative;
        if (!is_dir(dirname($path))) {
            mkdir(dirname($path), 0700, true);
        }
        file_put_contents($path, $contents);
    }

    /**
     * @param list<string> $arguments
     * @return array{int, string}
     */
    private function runTreeScript(string $script, array $arguments): array
    {
        $command = escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($this->tmp . '/ibl5/' . $script);
        foreach ($arguments as $argument) {
            $command .= ' ' . escapeshellarg($argument);
        }
        exec($command . ' 2>&1', $lines, $code);

        return [$code, implode("\n", $lines)];
    }

    /**
     * Removes a symlink itself and never its target, so the real vendor/ is safe.
     */
    private function deleteTree(string $path): void
    {
        if (is_link($path) || is_file($path)) {
            unlink($path);

            return;
        }
        foreach (new \FilesystemIterator($path, \FilesystemIterator::SKIP_DOTS) as $entry) {
            self::assertInstanceOf(\SplFileInfo::class, $entry);
            $this->deleteTree($entry->getPathname());
        }
        rmdir($path);
    }
}
