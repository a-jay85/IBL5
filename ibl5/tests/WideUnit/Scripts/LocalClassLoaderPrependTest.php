<?php

declare(strict_types=1);

namespace Tests\WideUnit\Scripts;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * A worktree's vendor/ is a symlink to the main checkout, so Composer's loader
 * resolves classes there. A script's local classes loader only wins over it when
 * it is registered with prepend = true (backlog #2607).
 * A script that requires vendor/autoload.php must register one (backlog #2792).
 */
final class LocalClassLoaderPrependTest extends TestCase
{
    public function testLocalClassLoadersArePrepended(): void
    {
        $repoRoot = dirname(__DIR__, 4);
        $checked = [];
        $offenders = [];

        foreach ($this->candidateFiles($repoRoot) as $relative => $source) {
            foreach ($this->prependArguments($source) as $prepend) {
                $checked[] = $relative;
                if ($prepend !== 'true') {
                    $offenders[] = $relative;
                }
            }
        }

        self::assertContains('ibl5/scripts/bulkJsbImport.php', $checked);
        self::assertContains('ibl5/scripts/bug-pipeline/_bootstrap.php', $checked);
        self::assertContains('ibl5/bin/delete-account', $checked);
        self::assertContains('bin/test-sim-recap-tick', $checked);
        self::assertSame(
            [],
            $offenders,
            'Register these local class loaders with spl_autoload_register($loader, true, true).',
        );
    }

    public function testVendorAutoloadScriptsRegisterALocalLoader(): void
    {
        $callers = [];
        $offenders = [];

        foreach ($this->candidateFiles(dirname(__DIR__, 4)) as $relative => $source) {
            $verdict = $this->loaderVerdict($source);
            if ($verdict === 'not-a-caller') {
                continue;
            }
            $callers[] = $relative;
            if ($verdict !== 'ok') {
                $offenders[] = $relative;
            }
        }
        sort($offenders);

        // One caller per path form, so a detector that goes blind fails here.
        self::assertContains('ibl5/scripts/engParser.php', $callers);
        self::assertContains('ibl5/bin/migrate', $callers);
        self::assertContains('ibl5/bin/purge-page-cache', $callers);
        self::assertContains('bin/test-sim-recap-tick', $callers);
        self::assertSame(
            [],
            $offenders,
            'After vendor/autoload.php, require classes/Bootstrap/LocalClassLoader.php and call \Bootstrap\LocalClassLoader::register().',
        );
    }

    #[DataProvider('loaderVerdictProvider')]
    public function testLoaderVerdict(string $expected, string $source): void
    {
        self::assertSame($expected, $this->loaderVerdict($source));
    }

    /**
     * @return array<string, array{string, string}>
     */
    public static function loaderVerdictProvider(): array
    {
        $require = "<?php\nrequire_once __DIR__ . '/../vendor/autoload.php';\n";

        return [
            'require with no loader' => ['missing', $require],
            'loader named only in a comment' => ['missing', $require . '// spl_autoload_register($l, true, true)'],
            'helper class named but register not called' => ['missing', $require . '\Bootstrap\LocalClassLoader::class;'],
            'path held in a variable' => ['missing', "<?php\n\$a = \$d . '/vendor/autoload.php';\nrequire \$a;"],
            'path in an interpolated string' => ['missing', "<?php\nrequire \"\$d/vendor/autoload.php\";"],
            'raw loader after the require' => ['ok', $require . 'spl_autoload_register($l, true, true);'],
            'shared helper after the require' => ['ok', $require . "\\Bootstrap\\LocalClassLoader::register(__DIR__ . '/../classes');"],
            'loader before the require' => [
                'registered-before-autoload',
                "<?php\nspl_autoload_register(\$l, true, true);\nrequire __DIR__ . '/../vendor/autoload.php';",
            ],
            'path only tested, never required' => ['not-a-caller', "<?php\nis_file('/x/vendor/autoload.php');\nrequire 'config.php';"],
            'another vendor file' => ['not-a-caller', "<?php\nrequire 'vendor/autoload.php.bak';"],
            'shell script text' => ['not-a-caller', "#!/usr/bin/env bash\n[ -f vendor/autoload.php ] || exit 1\n"],
        ];
    }

    /**
     * Every file under the script directories, whatever path each one builds
     * for classes/. The callers decide which files count.
     *
     * @return iterable<string, string> repo-relative path => source
     */
    private function candidateFiles(string $repoRoot): iterable
    {
        foreach (['ibl5/scripts', 'ibl5/bin', 'ibl5/migrations', 'bin'] as $directory) {
            $files = new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator(
                $repoRoot . '/' . $directory,
                \FilesystemIterator::SKIP_DOTS,
            ));
            foreach ($files as $file) {
                self::assertInstanceOf(\SplFileInfo::class, $file);

                yield substr($file->getPathname(), strlen($repoRoot) + 1) => (string) file_get_contents($file->getPathname());
            }
        }
    }

    /**
     * Whether a source that requires vendor/autoload.php registers a local loader
     * after it. Composer prepends its own loader, so an earlier one loses.
     *
     * @return 'not-a-caller'|'missing'|'registered-before-autoload'|'ok'
     */
    private function loaderVerdict(string $source): string
    {
        $tokens = array_values(array_filter(
            \PhpToken::tokenize($source),
            static fn (\PhpToken $token): bool => !$token->isIgnorable(),
        ));
        $autoloadVariables = [];
        $requireAt = null;
        $loaderAt = null;

        foreach ($tokens as $index => $token) {
            $next = $tokens[$index + 1]->text ?? '';
            if ($token->is(T_VARIABLE) && $next === '='
                && $this->namesVendorAutoload($tokens, $index + 2, [])) {
                $autoloadVariables[] = $token->text;
            }
            if ($requireAt === null
                && $token->is([T_REQUIRE, T_REQUIRE_ONCE, T_INCLUDE, T_INCLUDE_ONCE])
                && $this->namesVendorAutoload($tokens, $index + 1, $autoloadVariables)) {
                $requireAt = $index;
            }
            $name = ltrim($token->text, '\\');
            if ($name === 'spl_autoload_register'
                || (in_array($name, ['Bootstrap\LocalClassLoader', 'LocalClassLoader'], true)
                    && $next === '::' && ($tokens[$index + 2]->text ?? '') === 'register')) {
                $loaderAt = $index;
            }
        }

        if ($requireAt === null) {
            return 'not-a-caller';
        }
        if ($loaderAt === null) {
            return 'missing';
        }

        return $loaderAt < $requireAt ? 'registered-before-autoload' : 'ok';
    }

    /**
     * Whether the expression from $start to its ';' names vendor/autoload.php.
     *
     * @param list<\PhpToken> $tokens
     * @param list<string> $autoloadVariables
     */
    private function namesVendorAutoload(array $tokens, int $start, array $autoloadVariables): bool
    {
        for ($i = $start; isset($tokens[$i]) && $tokens[$i]->text !== ';' && !$tokens[$i]->is(T_CLOSE_TAG); $i++) {
            if ($tokens[$i]->is([T_CONSTANT_ENCAPSED_STRING, T_ENCAPSED_AND_WHITESPACE])
                && str_ends_with(trim($tokens[$i]->text, '\'"'), 'vendor/autoload.php')) {
                return true;
            }
            if ($tokens[$i]->is(T_VARIABLE) && in_array($tokens[$i]->text, $autoloadVariables, true)) {
                return true;
            }
        }

        return false;
    }

    /**
     * The third argument of each spl_autoload_register() call, or '' when absent.
     *
     * @return list<string>
     */
    private function prependArguments(string $source): array
    {
        $tokens = array_values(array_filter(
            \PhpToken::tokenize($source),
            static fn (\PhpToken $token): bool => !$token->isIgnorable(),
        ));
        $results = [];

        foreach ($tokens as $index => $token) {
            if (ltrim($token->text, '\\') !== 'spl_autoload_register') {
                continue;
            }

            $depth = 0;
            $arguments = [''];
            for ($i = $index + 1; isset($tokens[$i]); $i++) {
                $text = $tokens[$i]->text;
                if (in_array($text, ['(', '[', '{', '{$', '${'], true)) {
                    if ($depth++ === 0) {
                        continue;
                    }
                } elseif (in_array($text, [')', ']', '}'], true)) {
                    if (--$depth === 0) {
                        break;
                    }
                } elseif ($depth === 1 && $text === ',') {
                    $arguments[] = '';
                    continue;
                }
                $arguments[count($arguments) - 1] .= $text;
            }

            $results[] = strtolower($arguments[2] ?? '');
        }

        return $results;
    }
}
