<?php

declare(strict_types=1);

namespace Tests\Cli;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * Proves that no page code loads a class from ibl5/classes/Cli/.
 *
 * bin/lib/ui-change-classifier.sh leaves that folder out of the human-signoff
 * path rule (UI_EXCLUDE_RE) because of this test. If a page needs one of these
 * classes, move the class out of Cli/. Do not widen the allowance below.
 *
 * Not covered: a class name assembled at run time from separate strings.
 */
final class CliNamespacePageIsolationTest extends TestCase
{
    /** Paths relative to ibl5/ that never serve a page. */
    private const SKIP_PATHS = ['tests', 'phpstan-rules', 'phpstan-stubs', 'classes/Cli'];

    private const SKIP_NAMES = ['vendor', 'node_modules'];

    /** 1407 files on 2026-12-22. A scan far below that has lost its root. */
    private const MIN_FILES = 1000;

    public function testNoPageCodeReferencesTheCliNamespace(): void
    {
        $violations = [];
        foreach (self::collectFiles() as $path) {
            foreach (self::findReferences(self::read($path)) as [$line, $text]) {
                if (!self::isAllowed($path, $text)) {
                    $violations[] = $path . ':' . $line . ': ' . $text;
                }
            }
        }

        self::assertSame([], $violations, implode("\n", $violations));
    }

    public function testScanCoversPageCodeAndSeesRealReferences(): void
    {
        $files = self::collectFiles();

        self::assertGreaterThan(self::MIN_FILES, count($files));
        foreach (['index.php', 'modules.php', 'classes/Bootstrap/LegacyFunctions.php', 'scripts/bulkJsbImport.php'] as $path) {
            self::assertContains($path, $files);
        }
        // Positive control: the require_once string and the \Cli\CliFlagGuard name.
        self::assertCount(2, self::findReferences(self::read('scripts/bulkJsbImport.php')));
    }

    #[DataProvider('loadShapes')]
    public function testScannerFlagsEachLoadShape(string $code): void
    {
        self::assertCount(1, self::findReferences("<?php\n" . $code), $code);
    }

    /** @return array<string, array{string}> */
    public static function loadShapes(): array
    {
        return [
            'use' => ['use Cli\Foo;'],
            'group use' => ['use Cli\{Foo, Bar};'],
            'namespace alias' => ['use Cli as C;'],
            'namespace import' => ['use Cli;'],
            'later in a use list' => ['use Foo\Bar, Cli as C;'],
            'fully qualified' => ['new \Cli\Foo();'],
            'relative' => ['new namespace\Cli\Foo();'],
            'lower case' => ['new \cli\Foo();'],
            'class string' => ['$c = \'Cli\\\\Foo\';'],
            'double-quoted class string' => ['$c = "\\\\Cli\\\\Foo";'],
            'include path' => ['require __DIR__ . \'/../Cli/Foo.php\';'],
            'include path split after folder' => ['require __DIR__ . \'/../classes/Cli\' . \'/Foo.php\';'],
            'folder path in a variable' => ['$d = __DIR__ . \'/../Cli\';'],
            'same namespace elsewhere' => ['namespace Cli;'],
            'function import' => ['use function Cli\foo;'],
            'const import' => ['use const Cli\FOO;'],
            'function group use' => ['use function Cli\{foo, bar};'],
            'root import' => ['use \Cli;'],
            'comment inside use' => ['use /* a; */ Cli;'],
            'import after closure use' => ['$f = function () use ($a) {}; use Cli;'],
            'braced namespace' => ['namespace Cli {}'],
            'class constant' => ['$c = \Cli\Foo::class;'],
            'class string beside url' => ['$j = \'{"u":"https://a.test/","c":"Cli\\\\Foo"}\';'],
            'include path beside url' => ['$h = \'https://a.test/ /../Cli/Foo.php\';'],
        ];
    }

    #[DataProvider('nearMisses')]
    public function testScannerIgnoresNearMisses(string $code): void
    {
        self::assertSame([], self::findReferences("<?php\n" . $code), $code);
    }

    /** @return array<string, array{string}> */
    public static function nearMisses(): array
    {
        return [
            'sapi check' => ['$x = PHP_SAPI === \'cli\';'],
            'longer namespace' => ['new CliTools\Foo();'],
            'nested namespace' => ['new \Foo\Cli\Bar();'],
            'comment' => ['// new \Cli\Foo();'],
            'prose string' => ['$m = \'Cli only\';'],
            'method name' => ['class A { public function cli() {} }'],
            'enum case' => ['enum A { case Cli; }'],
            'constant fetch' => ['$x = self::CLI;'],
            'named argument' => ['f(cli: true);'],
            'closure use' => ['$f = function () use ($a) { return CLI; };'],
            'url string' => ['$u = \'https://github.com/cli/cli\';'],
            'trait alias' => ['class A { use B, C { B::x as cli; } }'],
            'nested group member' => ['use Foo\{Bar, Cli};'],
        ];
    }

    public function testOnlyScriptsMayUseOnlyTheFlagGuard(): void
    {
        self::assertTrue(self::isAllowed('scripts/a.php', '\Cli\CliFlagGuard'));
        self::assertTrue(self::isAllowed('scripts/a.php', "'/../classes/Cli/CliFlagGuard.php'"));

        self::assertFalse(self::isAllowed('scripts/a.php', '\Cli\LighthouseAuditReportFormatter'));
        self::assertFalse(self::isAllowed('scripts/a.php', '\Cli\CliFlagGuardFormatter'));
        self::assertFalse(self::isAllowed('modules/Foo/index.php', '\Cli\CliFlagGuard'));
    }

    /** Some scripts load CliFlagGuard, so it must not lead on to a class that builds output. */
    public function testFlagGuardNamesNoOutputClass(): void
    {
        $names = [];
        foreach (\PhpToken::tokenize(self::read('classes/Cli/CliFlagGuard.php')) as $token) {
            if ($token->is([T_STRING, T_NAME_QUALIFIED, T_NAME_FULLY_QUALIFIED])) {
                $names[] = $token->text;
            }
        }

        self::assertContains('CliFlagGuard', $names);
        self::assertSame([], preg_grep('/(View|Renderer|Formatter)$/', $names));
    }

    private static function isAllowed(string $path, string $text): bool
    {
        return str_starts_with($path, 'scripts/')
            && preg_match('~Cli[/\\\\]+CliFlagGuard(?:\.php)?["\']?$~', $text) === 1;
    }

    /** @return list<array{int, string}> line and token text of each reference */
    private static function findReferences(string $source): array
    {
        $references = [];
        $tokens = array_values(array_filter(
            \PhpToken::tokenize($source),
            static fn (\PhpToken $token): bool => !$token->isIgnorable(),
        ));
        $inUse = false;
        foreach ($tokens as $i => $token) {
            if ($token->is(T_USE)) {
                $inUse = true;
            } elseif ($token->is([';', '{', '('])) {
                $inUse = false;
            }
            // A bare word is also a method, constant or argument name. It names the namespace only here.
            $isBareName = $token->is(T_STRING)
                && strcasecmp($token->text, 'Cli') === 0
                && ($inUse
                    || (isset($tokens[$i - 1]) && $tokens[$i - 1]->is(T_NAMESPACE))
                    || (isset($tokens[$i + 1]) && $tokens[$i + 1]->is(T_NS_SEPARATOR)));
            $isName = $token->is([T_NAME_QUALIFIED, T_NAME_FULLY_QUALIFIED, T_NAME_RELATIVE])
                && preg_match('~^(?:namespace\\\\|\\\\)?Cli(?:\\\\|$)~i', $token->text) === 1;
            // Web addresses are dropped first: a URL can hold /cli/ and loads no class.
            // A string ending in /Cli is a folder path that a later piece can complete.
            $isString = $token->is([T_CONSTANT_ENCAPSED_STRING, T_ENCAPSED_AND_WHITESPACE])
                && preg_match('~(?:^|["\'/\\\\])Cli[/\\\\]|[/\\\\]Cli["\']?$~i', (string) preg_replace('~https?://[^\s"\']*~i', '', $token->text)) === 1;
            if ($isBareName || $isName || $isString) {
                $references[] = [$token->line, $token->text];
            }
        }

        return $references;
    }

    /** @return list<string> paths relative to ibl5/ */
    private static function collectFiles(): array
    {
        $root = dirname(__DIR__, 2);
        $filter = new \RecursiveCallbackFilterIterator(
            new \RecursiveDirectoryIterator($root, \FilesystemIterator::SKIP_DOTS),
            static function (\SplFileInfo $file) use ($root): bool {
                if (!$file->isDir()) {
                    return $file->getExtension() === 'php';
                }
                $relative = substr($file->getPathname(), strlen($root) + 1);

                return !in_array($file->getBasename(), self::SKIP_NAMES, true)
                    && !in_array($relative, self::SKIP_PATHS, true);
            },
        );

        $files = [];
        foreach (new \RecursiveIteratorIterator($filter) as $file) {
            $files[] = substr($file->getPathname(), strlen($root) + 1);
        }
        sort($files);

        return $files;
    }

    private static function read(string $path): string
    {
        $source = file_get_contents(dirname(__DIR__, 2) . '/' . $path);
        self::assertNotFalse($source, $path . ' is unreadable');

        return $source;
    }
}
