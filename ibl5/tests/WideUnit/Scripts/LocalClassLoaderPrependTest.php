<?php

declare(strict_types=1);

namespace Tests\WideUnit\Scripts;

use PHPUnit\Framework\TestCase;

/**
 * A worktree's vendor/ is a symlink to the main checkout, so Composer's loader
 * resolves classes there. A script's local classes loader only wins over it when
 * it is registered with prepend = true (backlog #2607).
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

    /**
     * Every file under the script directories. Only files that call
     * spl_autoload_register contribute, whatever path they build for classes/.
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
