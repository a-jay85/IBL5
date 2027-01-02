<?php

declare(strict_types=1);

namespace Tests\League;

use PHPUnit\Framework\TestCase;

/**
 * The trade scripts load mainfile.php, so PHPUnit cannot run them. This reads
 * their source and fails when a script writes a trade without the league check
 * (a-jay85/IBL5-backlog#2713).
 */
class TradeEntryPointLeagueGuardTest extends TestCase
{
    private const WRITE_CALL_PATTERN = '/->(?:(?:submit|accept|reject)TradeOffer|dismissTradeNote)\(/';
    /** The whole refusal block. Without its return, a refused request would still write the trade. */
    private const GUARD_BLOCK_PATTERN = '/^if \(\$iblOnlyGuard->isRefused\(\)\) \{\n    \$iblOnlyGuard->renderNotice\(\);\n    return;\n\}$/m';

    public function testKnownTradeWriteScriptsAreFound(): void
    {
        $names = array_map(basename(...), array_keys($this->tradeWriteScripts()));

        foreach (['maketradeoffer.php', 'accepttradeoffer.php', 'rejecttradeoffer.php', 'dismisstradenote.php'] as $expected) {
            $this->assertContains($expected, $names);
        }
    }

    public function testTradeWriteScriptsCheckLeagueBeforeCallingTheController(): void
    {
        foreach ($this->tradeWriteScripts() as $path => $source) {
            preg_match(self::GUARD_BLOCK_PATTERN, $source, $guard, PREG_OFFSET_CAPTURE);
            $this->assertArrayHasKey(0, $guard, basename($path) . ' does not show the league notice and stop');

            preg_match(self::WRITE_CALL_PATTERN, $source, $matches, PREG_OFFSET_CAPTURE);
            $this->assertArrayHasKey(0, $matches);
            $this->assertLessThan(
                $matches[0][1],
                $guard[0][1],
                basename($path) . ' checks the league after it writes the trade'
            );
        }
    }

    /**
     * @return array<string, string> Script path => source
     */
    private function tradeWriteScripts(): array
    {
        $paths = glob(__DIR__ . '/../../modules/Trading/*.php');
        $this->assertIsArray($paths);

        $scripts = [];
        foreach ($paths as $path) {
            $source = file_get_contents($path);
            $this->assertIsString($source);
            if (preg_match(self::WRITE_CALL_PATTERN, $source) === 1) {
                $scripts[$path] = $source;
            }
        }

        return $scripts;
    }
}
