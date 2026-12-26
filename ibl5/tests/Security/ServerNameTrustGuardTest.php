<?php

declare(strict_types=1);

namespace Tests\Security;

use PHPUnit\Framework\TestCase;

/**
 * SERVER_NAME comes from the request, so no trust decision may read it (backlog#2603).
 */
class ServerNameTrustGuardTest extends TestCase
{
    /**
     * Reads that decide nothing about trust.
     */
    private const ALLOWED_READS = [
        // Fills in a missing value for CLI tests.
        'classes/Bootstrap/TestConfigBootstrap.php' => 2,
        // Picks a colour.
        'themes/IBL/theme.php' => 1,
    ];

    public function testOnlyAllowlistedFilesReadServerName(): void
    {
        $root = dirname(__DIR__, 2);
        $found = [];

        foreach (['classes', 'modules', 'themes'] as $tree) {
            $files = new \RecursiveIteratorIterator(
                new \RecursiveDirectoryIterator($root . '/' . $tree, \FilesystemIterator::SKIP_DOTS),
            );

            foreach ($files as $file) {
                if (!$file instanceof \SplFileInfo || $file->getExtension() !== 'php') {
                    continue;
                }

                // phpunit-hygiene-allow: the property is that no production file holds this literal
                $source = (string) file_get_contents($file->getPathname());
                $count = $this->countServerNameLiterals($source);
                if ($count > 0) {
                    $found[substr($file->getPathname(), strlen($root) + 1)] = $count;
                }
            }
        }

        ksort($found);

        self::assertSame(
            self::ALLOWED_READS,
            $found,
            'SERVER_NAME is client-controlled. Use Utilities\\ServerEnvironment for trust decisions.',
        );
    }

    public function testServerNameLiteralCounterIgnoresLookalikes(): void
    {
        self::assertSame(0, $this->countServerNameLiterals("<?php // \$_SERVER['SERVER_NAME']\n"));
        self::assertSame(0, $this->countServerNameLiterals('<?php $x = self::SERVER_NAME_FILES;'));
        self::assertSame(0, $this->countServerNameLiterals("<?php \$x = 'SERVER_NAME_RAW';"));
        self::assertSame(1, $this->countServerNameLiterals('<?php $x = $_SERVER["SERVER_NAME"];'));
        self::assertSame(1, $this->countServerNameLiterals("<?php \$x = \$r->server('SERVER_NAME');"));
    }

    private function countServerNameLiterals(string $source): int
    {
        $count = 0;

        foreach (token_get_all($source) as $token) {
            if (
                is_array($token)
                && $token[0] === T_CONSTANT_ENCAPSED_STRING
                && trim($token[1], '\'"') === 'SERVER_NAME'
            ) {
                $count++;
            }
        }

        return $count;
    }
}
