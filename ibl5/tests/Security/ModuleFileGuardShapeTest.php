<?php

declare(strict_types=1);

namespace Tests\Security;

use PHPUnit\Framework\TestCase;

/**
 * Source scan of the direct-access guard that opens every modules/<dir>/index.php.
 *
 * The first `if` must be `if (!defined('MODULE_FILE')) {` and its block must die or exit.
 * A condition that mixes MODULE_FILE with a PHP_SELF check lets either one pass, and a
 * PHP_SELF-only guard can be forged through PATH_INFO (a-jay85/IBL5-backlog#1633).
 * Modules that still use a PHP_SELF-only guard sit on a shrink-only allowlist.
 */
final class ModuleFileGuardShapeTest extends TestCase
{
    private const CANONICAL = 'canonical';
    private const ALLOWLISTED = 'allowlisted-php-self';
    private const COMBINED = 'guard combines MODULE_FILE with a PHP_SELF check, so either one passes';
    private const NOT_CANONICAL = 'first if is not the MODULE_FILE guard';
    private const NO_EXIT = 'MODULE_FILE guard block never calls die or exit';
    private const NO_IF = 'no if statement, so the direct-access guard is missing';
    private const CANONICAL_CONDITION = "!defined('MODULE_FILE')";

    /** Shrink-only. Convert a module to the MODULE_FILE guard, then delete its entry. */
    private const PHP_SELF_ALLOWLIST = [
        'ActivityTracker',
        'ApiKeys',
        'ComparePlayers',
        'DebugMenu',
        'DepthChartEntry',
        'Draft',
        'FreeAgency',
        'HeadToHeadRecords',
        'Player',
        'Rivalries',
        'Standings',
        'Team',
        'Trading',
        'Voting',
    ];

    public function testEveryModuleEntryPointUsesTheModuleFileGuard(): void
    {
        $violations = [];
        foreach (self::verdictsByModule() as $module => $verdict) {
            if ($verdict !== self::CANONICAL && $verdict !== self::ALLOWLISTED) {
                $violations[] = $module . ': ' . $verdict;
            }
        }

        $this->assertSame(
            [],
            $violations,
            "Open each modules/<dir>/index.php with if (!defined('MODULE_FILE')) { die(...); } and no PHP_SELF check."
        );
    }

    public function testAllowlistHasNoStaleEntries(): void
    {
        $this->assertSame(
            [],
            self::staleAllowlistEntries(self::PHP_SELF_ALLOWLIST, self::verdictsByModule()),
            'Remove these entries from ModuleFileGuardShapeTest::PHP_SELF_ALLOWLIST; the list can only shrink.'
        );
    }

    private const CANONICAL_LINE = "if (!defined('MODULE_FILE')) {";
    /** PR #156 shape, Franchise_History and Cap_Info. */
    private const MB_EREGI_AND_GUARD = "if (!defined('MODULE_FILE') && !mb_eregi('modules.php', \$_SERVER['PHP_SELF'])) {";
    private const MB_EREGI_OR_GUARD = "if (!defined('MODULE_FILE') || !mb_eregi('modules.php', \$_SERVER['PHP_SELF'])) {";
    /** PR #2361 shape, AllStarAppearances. */
    private const PHP_SELF_ONLY_GUARD = "if (stripos(\$_SERVER['PHP_SELF'], \"modules.php\") === false) {";
    private const ALLOWLISTED_STYLE_GUARD = "if (stripos(is_string(\$phpSelf) ? \$phpSelf : '', \"modules.php\") === false) {";
    private const COMBINED_ALLOWLISTED_STYLE_GUARD = "if (!defined('MODULE_FILE') && stripos(is_string(\$phpSelf) ? \$phpSelf : '', \"modules.php\") === false) {";
    private const DIE_BODY = "die(\"You can't access this file directly...\");";

    public function testDetectorFlagsCombinedMbEregiGuardForFranchiseHistory(): void
    {
        $verdict = self::guardVerdict('Franchise_History', self::fixture(self::MB_EREGI_AND_GUARD, self::DIE_BODY));
        $this->assertStringStartsWith(self::COMBINED, $verdict);
    }

    public function testDetectorFlagsCombinedMbEregiGuardForCapInfo(): void
    {
        $verdict = self::guardVerdict('Cap_Info', self::fixture(self::MB_EREGI_AND_GUARD, self::DIE_BODY));
        $this->assertStringStartsWith(self::COMBINED, $verdict);
    }

    public function testDetectorFlagsCombinedGuardJoinedWithOr(): void
    {
        $verdict = self::guardVerdict('Cap_Info', self::fixture(self::MB_EREGI_OR_GUARD, self::DIE_BODY));
        $this->assertStringStartsWith(self::COMBINED, $verdict);
    }

    public function testDetectorFlagsCombinedGuardEvenForAllowlistedModule(): void
    {
        $verdict = self::guardVerdict('Trading', self::fixture(self::COMBINED_ALLOWLISTED_STYLE_GUARD, self::DIE_BODY));
        $this->assertStringStartsWith(self::COMBINED, $verdict);
    }

    public function testDetectorFlagsPhpSelfOnlyGuardOnNonAllowlistedModule(): void
    {
        $verdict = self::guardVerdict('AllStarAppearances', self::fixture(self::PHP_SELF_ONLY_GUARD, self::DIE_BODY));
        $this->assertStringStartsWith(self::NOT_CANONICAL, $verdict);
    }

    public function testDetectorAcceptsPhpSelfOnlyGuardOnAllowlistedModule(): void
    {
        $verdict = self::guardVerdict('Trading', self::fixture(self::ALLOWLISTED_STYLE_GUARD, self::DIE_BODY));
        $this->assertSame(self::ALLOWLISTED, $verdict);
    }

    public function testDetectorFlagsRealAllStarAppearancesSourceDowngradedToPhpSelf(): void
    {
        // phpunit-hygiene-allow: mutates the real AllStarAppearances entry point in memory to replay the PR #2361 guard downgrade; a page script has no in-process seam
        $source = file_get_contents(self::ibl5Root() . '/modules/AllStarAppearances/index.php');
        $this->assertIsString($source);
        $this->assertSame(self::CANONICAL, self::guardVerdict('AllStarAppearances', $source));

        $downgraded = str_replace(self::CANONICAL_LINE, self::PHP_SELF_ONLY_GUARD, $source, $replaced);
        $this->assertSame(1, $replaced);
        $this->assertStringStartsWith(self::NOT_CANONICAL, self::guardVerdict('AllStarAppearances', $downgraded));
    }

    public function testDetectorFlagsCanonicalGuardWithoutExit(): void
    {
        $verdict = self::guardVerdict('AllStarAppearances', self::fixture(self::CANONICAL_LINE, "echo 'blocked';"));
        $this->assertSame(self::NO_EXIT, $verdict);
    }

    public function testDetectorFlagsGuardMissingNegation(): void
    {
        $verdict = self::guardVerdict('AllStarAppearances', self::fixture("if (defined('MODULE_FILE')) {", self::DIE_BODY));
        $this->assertStringStartsWith(self::NOT_CANONICAL, $verdict);
    }

    public function testDetectorFlagsFileWithNoIfStatement(): void
    {
        $this->assertSame(self::NO_IF, self::guardVerdict('AllStarAppearances', "<?php\n\necho 'no guard';\n"));
    }

    public function testDetectorIgnoresIfInsideCommentsAndStrings(): void
    {
        // A filter that dropped only `[T_WHITESPACE]` would pick the commented if as the guard.
        // Locating the guard by regex over raw text would pick the if inside the string literal.
        $source = <<<'PHP'
            <?php
            // if (stripos($_SERVER['PHP_SELF'], 'modules.php') === false) {
            /* if ($phpSelf) { */
            $note = 'if ($phpSelf) {';
            if (!defined('MODULE_FILE') /* || PHP_SELF */) {
                die("You can't access this file directly...");
            }
            PHP;

        $this->assertSame(self::CANONICAL, self::guardVerdict('AllStarAppearances', $source));
    }

    public function testDetectorAcceptsExitAsTerminator(): void
    {
        // A terminator list of `['die']` alone would flag every guard that ends in exit.
        $this->assertSame(self::CANONICAL, self::guardVerdict('AllStarAppearances', self::fixture(self::CANONICAL_LINE, 'exit;')));
    }

    public function testStaleDetectorFlagsConvertedAndMissingModules(): void
    {
        $this->assertSame(
            ['Trading (guard is no longer PHP_SELF-only)', 'Voting (no modules/Voting/index.php)'],
            self::staleAllowlistEntries(
                ['Team', 'Trading', 'Voting'],
                ['Team' => self::ALLOWLISTED, 'Trading' => self::CANONICAL]
            )
        );
    }

    private static function fixture(string $ifLine, string $body): string
    {
        return "<?php\n\n" . $ifLine . "\n    " . $body . "\n}\n";
    }

    /**
     * @return array<string, string> module directory name => guardVerdict()
     */
    private static function verdictsByModule(): array
    {
        $files = glob(self::ibl5Root() . '/modules/*/index.php');
        self::assertNotFalse($files);
        self::assertNotSame([], $files, 'No module entry points found; the scan path is wrong');

        $verdicts = [];
        foreach ($files as $path) {
            $module = basename(dirname($path));
            // phpunit-hygiene-allow: reads each module entry point as tokens to check its direct-access guard; a page script cannot run in-process
            $source = file_get_contents($path);
            self::assertNotFalse($source, "Cannot read {$path}");
            $verdicts[$module] = self::guardVerdict($module, $source);
        }

        return $verdicts;
    }

    /**
     * @param list<string> $allowlist
     * @param array<string, string> $verdicts module directory name => guardVerdict()
     * @return list<string>
     */
    private static function staleAllowlistEntries(array $allowlist, array $verdicts): array
    {
        $stale = [];
        foreach ($allowlist as $module) {
            if (!array_key_exists($module, $verdicts)) {
                $stale[] = $module . ' (no modules/' . $module . '/index.php)';
            } elseif ($verdicts[$module] !== self::ALLOWLISTED) {
                $stale[] = $module . ' (guard is no longer PHP_SELF-only)';
            }
        }

        return $stale;
    }

    private static function guardVerdict(string $module, string $source): string
    {
        $tokens = self::codeTokens($source);
        $ifAt = null;
        foreach ($tokens as $i => $token) {
            if (is_array($token) && $token[0] === T_IF) {
                $ifAt = $i;
                break;
            }
        }
        if ($ifAt === null) {
            return self::NO_IF;
        }

        [$condition, $afterCondition] = self::condition($tokens, $ifAt);
        $hasModuleFile = str_contains($condition, 'MODULE_FILE');
        $hasPhpSelf = stripos($condition, 'PHP_SELF') !== false
            || stripos($condition, '$phpSelf') !== false
            || stripos($condition, 'eregi') !== false;

        if ($hasModuleFile && $hasPhpSelf) {
            return self::COMBINED . ': ' . $condition;
        }
        if ($condition === self::CANONICAL_CONDITION) {
            return self::blockExits($tokens, $afterCondition) ? self::CANONICAL : self::NO_EXIT;
        }
        if ($hasPhpSelf && in_array($module, self::PHP_SELF_ALLOWLIST, true)) {
            return self::ALLOWLISTED;
        }

        return self::NOT_CANONICAL . ': ' . $condition;
    }

    /**
     * Tokens without whitespace or comments, so an if inside a comment or a string
     * literal never counts as the guard.
     *
     * @return list<array{0: int, 1: string, 2: int}|string>
     */
    private static function codeTokens(string $source): array
    {
        $kept = [];
        foreach (token_get_all($source) as $token) {
            if (is_array($token) && in_array($token[0], [T_WHITESPACE, T_COMMENT, T_DOC_COMMENT], true)) {
                continue;
            }
            $kept[] = $token;
        }

        return $kept;
    }

    /**
     * @param list<array{0: int, 1: string, 2: int}|string> $tokens
     * @return array{0: string, 1: int} condition text inside the outer parens, index after the closing paren
     */
    private static function condition(array $tokens, int $ifAt): array
    {
        $depth = 0;
        $text = '';
        $count = count($tokens);
        for ($i = $ifAt + 1; $i < $count; $i++) {
            $piece = is_array($tokens[$i]) ? $tokens[$i][1] : $tokens[$i];
            if ($piece === ')' && $depth === 1) {
                return [$text, $i + 1];
            }
            if ($depth > 0) {
                $text .= $piece;
            }
            if ($piece === '(') {
                $depth++;
            } elseif ($piece === ')') {
                $depth--;
            }
        }

        return [$text, $count];
    }

    /**
     * @param list<array{0: int, 1: string, 2: int}|string> $tokens
     */
    private static function blockExits(array $tokens, int $at): bool
    {
        if (($tokens[$at] ?? null) !== '{') {
            return false;
        }
        $depth = 0;
        $count = count($tokens);
        for ($i = $at; $i < $count; $i++) {
            $token = $tokens[$i];
            if ($token === '{' || (is_array($token) && in_array($token[0], [T_CURLY_OPEN, T_DOLLAR_OPEN_CURLY_BRACES], true))) {
                $depth++;
            } elseif ($token === '}') {
                $depth--;
                if ($depth === 0) {
                    return false;
                }
            } elseif (is_array($token) && in_array(strtolower($token[1]), ['die', 'exit'], true)) {
                return true;
            }
        }

        return false;
    }

    private static function ibl5Root(): string
    {
        return dirname(__DIR__, 2);
    }
}
