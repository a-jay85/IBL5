<?php

declare(strict_types=1);

namespace Tests\CollegeLookup;

use PHPUnit\Framework\TestCase;

final class QueueScriptGuardTest extends TestCase
{
    private const SCRIPT = __DIR__ . '/../../scripts/collegeLookupQueue.php';
    private const CLI = __DIR__ . '/../../classes/CollegeLookup/QueueCli.php';

    public function testSapiGuardIsFirstStatement(): void
    {
        $tokens = token_get_all($this->read(self::SCRIPT));
        $skip = [T_OPEN_TAG, T_WHITESPACE, T_COMMENT, T_DOC_COMMENT];

        $significant = [];
        $inDeclare = false;
        foreach ($tokens as $token) {
            if (is_array($token) && in_array($token[0], $skip, true)) {
                continue;
            }
            if (is_array($token) && $token[0] === T_DECLARE) {
                $inDeclare = true;
                continue;
            }
            if ($inDeclare) {
                if ($token === ';') {
                    $inDeclare = false;
                }
                continue;
            }
            $significant[] = $token;
        }

        self::assertArrayHasKey(0, $significant);
        $first = $significant[0];
        self::assertIsArray($first);
        self::assertSame(T_IF, $first[0], 'first statement must be the PHP_SAPI guard');

        $foundSapi = false;
        foreach (array_slice($significant, 1) as $token) {
            if ($token === '{') {
                break;
            }
            if (is_array($token) && $token[0] === T_STRING && $token[1] === 'PHP_SAPI') {
                $foundSapi = true;
            }
        }
        self::assertTrue($foundSapi, 'PHP_SAPI must appear in the first if condition');
    }

    public function testQueueScriptHoldsNoSql(): void
    {
        foreach ([self::SCRIPT, self::CLI] as $path) {
            $source = $this->read($path);
            foreach (token_get_all($source) as $token) {
                if (!is_array($token)) {
                    continue;
                }
                if ($token[0] === T_CONSTANT_ENCAPSED_STRING || $token[0] === T_ENCAPSED_AND_WHITESPACE) {
                    self::assertSame(
                        0,
                        preg_match('/\b(SELECT|INSERT|UPDATE|DELETE)\b/i', $token[1]),
                        basename($path) . ' holds SQL-looking string: ' . $token[1]
                    );
                }
            }
            self::assertStringNotContainsString('->query(', $source, basename($path));
            self::assertStringNotContainsString('->prepare(', $source, basename($path));
        }
    }

    private function read(string $path): string
    {
        $source = file_get_contents($path);
        self::assertIsString($source, $path);

        return $source;
    }
}
