<?php

declare(strict_types=1);

namespace Tests\Cli;

use Bootstrap\LocalClassLoader;
use PHPUnit\Framework\TestCase;

/**
 * Each test uses its own probe class name, because PHP cannot unload a class.
 */
final class LocalClassLoaderTest extends TestCase
{
    private string $tmp = '';

    /** @var list<callable> */
    private array $loadersBefore = [];

    protected function setUp(): void
    {
        $this->tmp = sys_get_temp_dir() . '/lcl-' . bin2hex(random_bytes(6));
        mkdir($this->tmp . '/main/LclProbe', 0700, true);
        mkdir($this->tmp . '/local/LclProbe', 0700, true);
        $this->loadersBefore = array_values(spl_autoload_functions());
    }

    protected function tearDown(): void
    {
        foreach (spl_autoload_functions() as $loader) {
            if (!in_array($loader, $this->loadersBefore, true)) {
                spl_autoload_unregister($loader);
            }
        }

        $entries = new \RecursiveIteratorIterator(
            new \RecursiveDirectoryIterator($this->tmp, \FilesystemIterator::SKIP_DOTS),
            \RecursiveIteratorIterator::CHILD_FIRST,
        );
        foreach ($entries as $entry) {
            self::assertInstanceOf(\SplFileInfo::class, $entry);
            $entry->isDir() ? rmdir($entry->getPathname()) : unlink($entry->getPathname());
        }
        rmdir($this->tmp);
    }

    public function testLocalClassWinsOverAnEarlierLoader(): void
    {
        $this->writeProbe('main', 'Winner');
        $this->writeProbe('local', 'Winner');
        $this->registerComposerStandIn();

        LocalClassLoader::register($this->tmp . '/local');

        self::assertSame('local', constant('LclProbe\Winner::ORIGIN'));
    }

    public function testFallsThroughWhenTheLocalFileIsMissing(): void
    {
        $this->writeProbe('main', 'OnlyInMain');
        $this->registerComposerStandIn();

        LocalClassLoader::register($this->tmp . '/local');

        self::assertSame('main', constant('LclProbe\OnlyInMain::ORIGIN'));
    }

    public function testRejectsAMissingClassesDirectory(): void
    {
        $absent = $this->tmp . '/absent';
        $countBefore = count(spl_autoload_functions());
        $message = '';

        try {
            LocalClassLoader::register($absent);
        } catch (\InvalidArgumentException $e) {
            $message = $e->getMessage();
        }

        self::assertStringContainsString($absent, $message);
        self::assertCount($countBefore, spl_autoload_functions());
    }

    private function writeProbe(string $tree, string $name): void
    {
        file_put_contents(
            "{$this->tmp}/{$tree}/LclProbe/{$name}.php",
            "<?php\nnamespace LclProbe;\nfinal class {$name} { public const ORIGIN = '{$tree}'; }\n",
        );
    }

    /**
     * Stands in for Composer's loader: prepended, and resolving from main/.
     */
    private function registerComposerStandIn(): void
    {
        $main = $this->tmp . '/main';
        spl_autoload_register(static function (string $class) use ($main): void {
            $path = $main . '/' . str_replace('\\', '/', $class) . '.php';
            if (is_file($path)) {
                require_once $path;
            }
        }, true, true);
    }
}
