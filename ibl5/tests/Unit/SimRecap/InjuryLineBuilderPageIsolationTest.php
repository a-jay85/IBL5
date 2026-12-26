<?php

declare(strict_types=1);

namespace Tests\Unit\SimRecap;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * Proves that only PublishScriptBuilder names SimRecap\InjuryLineBuilder.
 *
 * The class builds Discord text, so its name stays outside the human-signoff
 * path rule in bin/lib/ui-change-classifier.sh. If a page needs these lines,
 * give the page its own View class. Do not add the page to ALLOWED.
 *
 * Not covered: a class name assembled at run time from separate strings, and
 * a page that prints the output of PublishScriptBuilder.
 */
final class InjuryLineBuilderPageIsolationTest extends TestCase
{
    private const CALLER = 'classes/SimRecap/PublishScriptBuilder.php';

    private const ALLOWED = [self::CALLER, 'classes/SimRecap/InjuryLineBuilder.php'];

    /** Paths relative to ibl5/ that never serve a page. tmp* hold PHPStan's cache. */
    private const SKIP_PATHS = ['tests', 'phpstan-rules', 'phpstan-stubs', 'tmp', 'tmp-tests'];

    private const SKIP_NAMES = ['vendor', 'node_modules'];

    /** A scan far below the 1407 files of 2026-12-22 has lost its root. */
    private const MIN_FILES = 1000;

    public function testOnlyThePublishScriptBuilderNamesTheClass(): void
    {
        $violations = [];
        foreach (self::collectFiles() as $path) {
            if (in_array($path, self::ALLOWED, true)) {
                continue;
            }
            foreach (self::findReferences(self::read($path)) as $line) {
                $violations[] = $path . ':' . $line;
            }
        }

        self::assertSame([], $violations, implode("\n", $violations));
    }

    public function testScanSeesPageFilesAndBothRealCalls(): void
    {
        $files = self::collectFiles();

        self::assertGreaterThan(self::MIN_FILES, count($files));
        foreach (['index.php', 'modules.php', 'api.php', self::CALLER] as $path) {
            self::assertContains($path, $files);
        }
        // Positive control: the formatHeader and formatLine calls.
        self::assertCount(2, self::findReferences(self::read(self::CALLER)));
    }

    #[DataProvider('namingShapes')]
    public function testScannerFlagsEachNamingShape(string $code): void
    {
        self::assertCount(1, self::findReferences("<?php\n" . $code), $code);
    }

    /** @return array<string, array{string}> */
    public static function namingShapes(): array
    {
        return [
            'static call' => ['InjuryLineBuilder::formatHeader($d);'],
            'fully qualified' => ['\SimRecap\InjuryLineBuilder::formatHeader($d);'],
            'import' => ['use SimRecap\InjuryLineBuilder;'],
            'group import' => ['use SimRecap\{InjuryLineBuilder, MentionMapBuilder};'],
            'lower case' => ['\simrecap\injurylinebuilder::formatHeader($d);'],
            'class string' => ['$c = \'SimRecap\\\\InjuryLineBuilder\';'],
            'include path' => ['require __DIR__ . \'/classes/SimRecap/InjuryLineBuilder.php\';'],
        ];
    }

    #[DataProvider('otherNames')]
    public function testScannerIgnoresOtherNames(string $code): void
    {
        self::assertSame([], self::findReferences("<?php\n" . $code), $code);
    }

    /** @return array<string, array{string}> */
    public static function otherNames(): array
    {
        return [
            'comment' => ['// see InjuryLineBuilder'],
            'longer name' => ['InjuryLineBuilderFactory::make();'],
            'prefixed name' => ['MyInjuryLineBuilder::make();'],
            'sibling class' => ['MentionMapBuilder::build();'],
            'prose string' => ['$m = \'injury line builder\';'],
        ];
    }

    /** @return list<int> line of each token that names the class */
    private static function findReferences(string $source): array
    {
        if (stripos($source, 'InjuryLineBuilder') === false) {
            return [];
        }
        $lines = [];
        foreach (\PhpToken::tokenize($source) as $token) {
            if (!$token->isIgnorable()
                && preg_match('~(?<![A-Za-z0-9_])InjuryLineBuilder(?![A-Za-z0-9_])~i', $token->text) === 1) {
                $lines[] = $token->line;
            }
        }

        return $lines;
    }

    /** @return list<string> paths relative to ibl5/ */
    private static function collectFiles(): array
    {
        $root = dirname(__DIR__, 3);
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
        // phpunit-hygiene-allow: the property is which files name the class, and no runtime seam reports that
        $source = file_get_contents(dirname(__DIR__, 3) . '/' . $path);
        self::assertNotFalse($source, $path . ' is unreadable');

        return $source;
    }
}
