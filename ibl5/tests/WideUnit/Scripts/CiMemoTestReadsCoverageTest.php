<?php

declare(strict_types=1);

namespace Tests\WideUnit\Scripts;

use PHPUnit\Framework\TestCase;

/**
 * Fails when a PHPUnit test reads a tracked file that .github/ci-memo/tests.paths does not cover.
 * The `test` job is skipped on a memo hit (ADR-0131), so an uncovered read never reruns its test.
 *
 * The scan follows paths built from `__DIR__`, `dirname()` of it, and variables, properties or
 * constants assigned from those. A `foreach` variable over a literal list of strings is expanded,
 * so `$root . '/' . $directory` checks each listed directory. It does not see interpolated strings,
 * `sprintf`, files that a script run by a test reads on its own, or a repo or `ibl5` root joined
 * to any other computed value, such as `$root . substr($href, 1)` or a function parameter.
 *
 * @phpstan-type Token array{int|string, string, int}
 * @phpstan-type Hit array{file: string, line: int, path: string, suffix: string}
 * @phpstan-type StringList array{keys: list<string>, values: list<string>}
 */
final class CiMemoTestReadsCoverageTest extends TestCase
{
    private const ANCHOR_TOKEN = T_DIR;
    private const DIRNAME_FN = 'dirname';
    private const ALWAYS_COVERED_PREFIX = 'ibl5/tests/';
    private const WILDCARD = '/[*?\[{]/';
    /** @var array<string, string> "<test file>|<repo path>" => reason, at least 15 chars */
    private const EXEMPT = [];

    private const TEST_FILE = 'ibl5/tests/Foo/BarTest.php';

    public function testDetectorFlagsDirAnchoredLiteral(): void
    {
        $source = <<<'PHP'
<?php file_get_contents(__DIR__ . '/../../jslib/ui-actions.js'); // phpunit-hygiene-allow: sample source fed to the detector, never read
PHP;

        self::assertSame(
            [self::hit(1, 'ibl5/jslib/ui-actions.js')],
            self::scanSource($source, self::TEST_FILE),
        );
    }

    public function testDetectorFlagsDirnameDepthAnchor(): void
    {
        $source = <<<'PHP'
<?php
$css = file_get_contents(dirname(__DIR__, 2) . '/design/base.css'); // phpunit-hygiene-allow: sample source fed to the detector, never read
PHP;

        self::assertSame(
            [self::hit(2, 'ibl5/design/base.css')],
            self::scanSource($source, self::TEST_FILE),
        );

        // Only `dirname` itself walks up from the anchor. A lookalike name resolves to nothing.
        foreach (['dirnamex', 'basename'] as $function) {
            // phpunit-hygiene-allow: sample source fed to the detector, never read
            $lookalike = "<?php file_get_contents({$function}(__DIR__, 2) . '/design/base.css');";

            self::assertSame([], self::scanSource($lookalike, self::TEST_FILE), $function);
        }
    }

    public function testDetectorResolvesConstAndVariableBases(): void
    {
        $source = <<<'PHP'
<?php
class BarTest
{
    private const ROOT = __DIR__ . '/../../..';

    public function testRead(): void
    {
        $p = __DIR__ . '/../../jslib/local-time.js';
        file_get_contents($p);
        file_get_contents(self::ROOT . '/ibl5/themes/IBL/fonts/barlow-400-basic.woff2');
    }
}
PHP;

        self::assertSame(
            [
                self::hit(9, 'ibl5/jslib/local-time.js'),
                self::hit(10, 'ibl5/themes/IBL/fonts/barlow-400-basic.woff2'),
            ],
            self::scanSource($source, self::TEST_FILE),
        );
    }

    public function testDetectorFollowsRealpathAndStringCast(): void
    {
        $source = <<<'PHP'
<?php
$tpl = (string) realpath(__DIR__ . '/../../docs/decisions/0000-template.md');
copy($tpl, $target);
file_get_contents((string) realpath(__DIR__ . '/../../IBL5.sch'));
PHP;

        self::assertSame(
            [
                self::hit(3, 'ibl5/docs/decisions/0000-template.md'),
                self::hit(4, 'ibl5/IBL5.sch'),
            ],
            self::scanSource($source, self::TEST_FILE),
        );
    }

    public function testDetectorTreatsFurtherConcatAsDirectoryPrefix(): void
    {
        $source = <<<'PHP'
<?php
$a = file_get_contents(__DIR__ . '/../../images/player/' . $id . '.jpg');
$b = glob(__DIR__ . '/../../images/logo-' . $id);
PHP;

        self::assertSame(
            [
                self::hit(2, 'ibl5/images/player', '.jpg'),
                self::hit(3, 'ibl5/images'),
            ],
            self::scanSource($source, self::TEST_FILE),
        );
    }

    public function testDetectorCutsGlobPatternAtItsFirstWildcard(): void
    {
        $source = <<<'PHP'
<?php
glob(__DIR__ . '/../../docs/*.md');
glob(__DIR__ . '/../../classes/*/Contracts/*Interface.php');
PHP;

        self::assertSame(
            [
                self::hit(2, 'ibl5/docs', '.md'),
                self::hit(3, 'ibl5/classes'),
            ],
            self::scanSource($source, self::TEST_FILE),
        );
    }

    public function testDetectorExpandsLoopOverConstantDirectoryList(): void
    {
        $source = <<<'PHP'
<?php
class BarTest
{
    private const SCAN_ROOTS = ['classes', 'themes'];

    private static function scan(): void
    {
        $root = dirname(__DIR__, 2);
        foreach (self::SCAN_ROOTS as $directory) {
            new \RecursiveDirectoryIterator($root . '/' . $directory, \FilesystemIterator::SKIP_DOTS);
        }
    }
}
PHP;

        $hits = self::scanSource($source, self::TEST_FILE);

        self::assertSame([self::hit(10, 'ibl5/classes'), self::hit(10, 'ibl5/themes')], $hits);
        self::assertSame(
            ['UNCOVERED ibl5/themes/IBL/index.html <- ibl5/tests/Foo/BarTest.php:10'],
            self::uncoveredHits(
                $hits,
                ['ibl5/classes/A.php' => true, 'ibl5/themes/IBL/index.html' => true],
                ['ibl5/classes/A.php' => true],
            ),
        );
    }

    public function testDetectorExpandsInlineAndKeyedLoopLists(): void
    {
        $source = <<<'PHP'
<?php
$root = dirname(__DIR__, 3);
foreach (['ibl5/language', 'ibl5/includes',] as $dir) {
    $path = $root . '/' . $dir;
    $readme = $root . '/' . $dir . '/README.md';
    $any = $root . '/' . $dir . '/x-' . $id . '.json';
}
$sites = ['ibl5/a.txt' => 'needle', 'ibl5/b.txt' => ['nested']];
foreach ($sites as $rel => $needle) {
    file($root . '/' . $rel);
}
PHP;

        self::assertSame(
            [
                self::hit(4, 'ibl5/language'),
                self::hit(4, 'ibl5/includes'),
                self::hit(5, 'ibl5/language/README.md'),
                self::hit(5, 'ibl5/includes/README.md'),
                self::hit(6, 'ibl5/language', '.json'),
                self::hit(6, 'ibl5/includes', '.json'),
                self::hit(10, 'ibl5/a.txt'),
                self::hit(10, 'ibl5/b.txt'),
            ],
            self::scanSource($source, self::TEST_FILE),
        );
    }

    public function testDetectorForgetsLoopListWhenTheVariableIsReused(): void
    {
        $source = <<<'PHP'
<?php
$root = dirname(__DIR__, 2);
foreach (['themes'] as $dir) {
}
foreach (scandir($tmp) as $dir) {
    file($root . '/' . $dir);
}
foreach (['themes'] as $dir) {
    $dir = strtolower($name);
    file($root . '/' . $dir);
}
PHP;

        self::assertSame([], self::scanSource($source, self::TEST_FILE));
    }

    public function testDetectorIgnoresUnanchoredOutputLiteral(): void
    {
        $source = <<<'PHP'
<?php
$this->assertStringContainsString('images/player/12345.jpg', $html);
echo 'ibl5/jslib/ui-actions.js';
PHP;

        self::assertSame([], self::scanSource($source, self::TEST_FILE));
    }

    public function testDetectorIgnoresTempDirJoin(): void
    {
        $source = <<<'PHP'
<?php
mkdir($this->tmpDir . '/ibl5/docs', 0755, true);
file_put_contents(sys_get_temp_dir() . '/ibl5/docs/x.md', 'x');
$r = $root . '/bin/x';
PHP;

        self::assertSame([], self::scanSource($source, self::TEST_FILE));
    }

    public function testDetectorIgnoresPathsOutsideRepoAndUnderTestsTree(): void
    {
        $source = <<<'PHP'
<?php
file_get_contents(__DIR__ . '/../../../../../etc/passwd');
file_get_contents(__DIR__ . '/fixtures/a.json');
chdir(dirname(__DIR__, 3));
PHP;

        self::assertSame([], self::scanSource($source, self::TEST_FILE));

        // A sibling whose name only starts like the tests tree still needs a manifest entry.
        $sibling = <<<'PHP'
<?php file_get_contents(__DIR__ . '/../../testsx/a.json');
PHP;

        self::assertSame(
            [self::hit(1, 'ibl5/testsx/' . 'a.json')],
            self::scanSource($sibling, self::TEST_FILE),
        );
    }

    public function testCoverageCheckFailsForUncoveredTrackedFile(): void
    {
        $hits = [self::hit(1, 'ibl5/jslib/ui-actions.js')];
        $tracked = ['ibl5/jslib/ui-actions.js' => true];

        self::assertSame(
            ['UNCOVERED ibl5/jslib/ui-actions.js <- ibl5/tests/Foo/BarTest.php:1'],
            self::uncoveredHits($hits, $tracked, []),
        );
        self::assertSame([], self::uncoveredHits($hits, $tracked, $tracked));
    }

    public function testCoverageCheckReportsDirectoryWithUncoveredFile(): void
    {
        $tracked = [
            'ibl5/design/base.css' => true,
            'ibl5/design/components/navigation.css' => true,
            'ibl5/designer.txt' => true,
        ];

        self::assertSame(
            ['UNCOVERED ibl5/design/base.css <- ibl5/tests/Foo/BarTest.php:1'],
            self::uncoveredHits(
                [self::hit(1, 'ibl5/design')],
                $tracked,
                ['ibl5/design/components/navigation.css' => true],
            ),
        );
    }

    public function testCoverageCheckHonoursLiteralSuffix(): void
    {
        $tracked = [
            'ibl5/images/player/1.jpg' => true,
            'ibl5/images/schedule-icon.svg' => true,
        ];

        self::assertSame(
            ['UNCOVERED ibl5/images/player/1.jpg <- ibl5/tests/Foo/BarTest.php:1'],
            self::uncoveredHits([self::hit(1, 'ibl5/images', '.jpg')], $tracked, []),
        );
    }

    public function testCoverageCheckIgnoresUntrackedPath(): void
    {
        self::assertSame([], self::uncoveredHits([self::hit(1, 'untracked-dir/local.php')], [], []));
    }

    public function testExemptionsCarryReasonAndMatchALiveHit(): void
    {
        $root = dirname(__DIR__, 4);
        $live = [];
        foreach (self::scanAllTests($root, self::gitFiles($root, [])) as $hit) {
            $live[$hit['file'] . '|' . $hit['path']] = true;
        }

        $matched = [];
        $exempt = self::exemptions();
        foreach ($exempt as $key => $reason) {
            self::assertGreaterThanOrEqual(15, strlen($reason), "EXEMPT reason too short: {$key}");
            if (isset($live[$key])) {
                $matched[] = $key;
            }
        }

        self::assertCount(count($exempt), $matched, 'Every EXEMPT key must match a live hit.');
    }

    public function testEveryTestsManifestPathspecMatchesATrackedFile(): void
    {
        // bin/ci-memo exits 3 on a pathspec that matches nothing, which forces a memo miss.
        $root = dirname(__DIR__, 4);

        foreach (self::manifestSpecs($root) as $spec) {
            self::assertNotSame([], self::gitFiles($root, [$spec]), "Dead pathspec: {$spec}");
        }
        self::assertSame([], self::gitFiles($root, ['ibl5/jslib-gone']));
    }

    public function testEveryAnchoredTestReadIsCoveredByTestsManifest(): void
    {
        $root = dirname(__DIR__, 4);
        $probe = [];
        $rc = 0;
        exec('git -C ' . escapeshellarg($root) . ' rev-parse --is-inside-work-tree 2>&1', $probe, $rc);
        self::assertSame(0, $rc, 'guard needs a git work tree');

        $tracked = self::gitFiles($root, []);

        $covered = self::gitFiles($root, self::manifestSpecs($root));

        $exempt = self::exemptions();
        $hits = array_values(array_filter(
            self::scanAllTests($root, $tracked),
            static fn (array $hit): bool => !array_key_exists($hit['file'] . '|' . $hit['path'], $exempt),
        ));
        $uncovered = self::uncoveredHits($hits, $tracked, $covered);

        self::assertSame(
            [],
            $uncovered,
            "Tests read tracked files outside .github/ci-memo/tests.paths, so a memo hit would skip them. "
                . "Add each path to the manifest:\n" . implode("\n", $uncovered),
        );
    }

    /** @return array<string, string> */
    private static function exemptions(): array
    {
        return self::EXEMPT;
    }

    /**
     * @param string $source PHP source of one test file
     * @param string $testFileRel repo-relative path of that file
     * @return list<Hit>
     */
    public static function scanSource(string $source, string $testFileRel): array
    {
        $toks = self::tokenize($source);
        $bases = [];
        $lists = [];
        $items = [];
        $hits = [];
        $count = count($toks);
        $i = 0;

        while ($i < $count) {
            if ($toks[$i][0] === T_FOREACH) {
                foreach (self::loopVariables($toks, $i, $lists) as $name => $strings) {
                    $items[$name] = $strings;
                }
                $i++;
                continue;
            }

            $assignment = self::assignmentAt($toks, $i);
            if ($assignment !== null) {
                $rhs = $assignment['rhs'];
                $list = self::stringListAt($toks, $rhs);
                foreach ($assignment['keys'] as $key) {
                    unset($items[$key], $lists[$key]);
                    if ($list !== null) {
                        $lists[$key] = $list['list'];
                    }
                }
                if (($toks[$rhs][0] ?? null) === T_STRING_CAST) {
                    $rhs++;
                }
                $chain = self::parseAnchor($toks, $rhs, $bases, $testFileRel);
                if (
                    $chain !== null
                    && $chain['path'] !== null
                    && !$chain['prefix']
                    && ($toks[$chain['end']][0] ?? null) === ';'
                ) {
                    foreach ($assignment['keys'] as $key) {
                        $bases[$key] = $chain['path'];
                    }
                    $i = $chain['end'];
                } else {
                    foreach ($assignment['keys'] as $key) {
                        unset($bases[$key]);
                    }
                    $i = $rhs;
                }
                continue;
            }

            $chain = self::parseAnchor($toks, $i, $bases, $testFileRel);
            if ($chain === null) {
                $i++;
                continue;
            }

            $path = $chain['path'];
            $next = $toks[$chain['end']][0] ?? null;
            $bareUse = $chain['literals'] === 0
                && self::baseNameAt($toks, $i) !== null
                && ($next === ')' || $next === ',');

            if (($chain['literals'] > 0 || $bareUse) && $path !== null && !self::isAlwaysCovered($path)) {
                $hits[] = [
                    'file' => $testFileRel,
                    'line' => $toks[$i][2],
                    'path' => $path,
                    'suffix' => $chain['suffix'],
                ];
            }
            foreach (self::expandLoopVariable($toks, $chain, $items) as $expanded) {
                $hits[] = ['file' => $testFileRel, 'line' => $toks[$i][2]] + $expanded;
            }

            $i = $chain['end'];
        }

        return $hits;
    }

    /**
     * @param list<Hit> $hits
     * @param array<string, true> $tracked
     * @param array<string, true> $covered
     * @return list<string>
     */
    public static function uncoveredHits(array $hits, array $tracked, array $covered): array
    {
        $lines = [];
        foreach ($hits as $hit) {
            foreach (array_keys($tracked) as $file) {
                if ($file !== $hit['path'] && !str_starts_with($file, $hit['path'] . '/')) {
                    continue;
                }
                if ($hit['suffix'] !== '' && !str_ends_with($file, $hit['suffix'])) {
                    continue;
                }
                if (!isset($covered[$file])) {
                    $lines['UNCOVERED ' . $file . ' <- ' . $hit['file'] . ':' . $hit['line']] = true;
                }
            }
        }

        $sorted = array_keys($lines);
        sort($sorted, SORT_STRING);

        return $sorted;
    }

    /**
     * @param array<string, true> $tracked
     * @return list<Hit>
     */
    private static function scanAllTests(string $root, array $tracked): array
    {
        $hits = [];
        foreach (array_keys($tracked) as $path) {
            if (!str_starts_with($path, 'ibl5/tests/') || !str_ends_with($path, '.php')) {
                continue;
            }
            $file = $root . '/' . $path;
            if (!is_file($file)) {
                continue;
            }
            $source = file_get_contents($file);
            self::assertIsString($source, "cannot read {$path}");
            foreach (self::scanSource($source, $path) as $hit) {
                $hits[] = $hit;
            }
        }

        return $hits;
    }

    /**
     * @return non-empty-array<array-key, string>
     */
    private static function manifestSpecs(string $root): array
    {
        $specs = [];
        $rc = 0;
        exec(escapeshellarg($root . '/bin/ci-memo') . ' paths tests', $specs, $rc);
        self::assertSame(0, $rc, 'bin/ci-memo paths tests failed');
        self::assertNotSame([], $specs, 'bin/ci-memo paths tests printed no pathspec');

        return $specs;
    }

    /**
     * @param array<array-key, string> $specs pathspecs; empty means every tracked file
     * @return array<string, true>
     */
    private static function gitFiles(string $root, array $specs): array
    {
        $command = 'git -C ' . escapeshellarg($root) . ' -c core.quotepath=off ls-files';
        if ($specs !== []) {
            $command .= ' -- ' . implode(' ', array_map(escapeshellarg(...), $specs));
        }
        $files = [];
        $rc = 0;
        exec($command, $files, $rc);
        self::assertSame(0, $rc, 'git ls-files failed');

        $keyed = [];
        foreach ($files as $file) {
            $keyed[$file] = true;
        }

        return $keyed;
    }

    /** @return list<Token> */
    private static function tokenize(string $source): array
    {
        $toks = [];
        $line = 1;
        foreach (token_get_all($source) as $token) {
            if (is_string($token)) {
                $toks[] = [$token, $token, $line];
                continue;
            }
            [$id, $text, $line] = $token;
            if ($id === T_WHITESPACE) {
                // A following one-character token sits on the line the whitespace ends on.
                $line += substr_count($text, "\n");
                continue;
            }
            if ($id === T_COMMENT || $id === T_DOC_COMMENT) {
                continue;
            }
            $toks[] = [$id, $text, $line];
        }

        return $toks;
    }

    /**
     * A variable, `$this->name`, `self::NAME` or `static::NAME` starting at token $i.
     *
     * @param list<Token> $toks
     * @return array{name: string, end: int}|null
     */
    private static function baseNameAt(array $toks, int $i): ?array
    {
        $id = $toks[$i][0] ?? null;
        $text = $toks[$i][1] ?? '';
        $next = $toks[$i + 1][0] ?? null;
        $member = ($toks[$i + 2][0] ?? null) === T_STRING ? $toks[$i + 2][1] : null;

        if ($id === T_VARIABLE) {
            if ($text === '$this' && $next === T_OBJECT_OPERATOR && $member !== null) {
                return ['name' => '$this->' . $member, 'end' => $i + 3];
            }

            return ['name' => $text, 'end' => $i + 1];
        }

        $isSelf = $id === T_STATIC || ($id === T_STRING && $text === 'self');
        if ($isSelf && $next === T_DOUBLE_COLON && $member !== null) {
            return ['name' => $text . '::' . $member, 'end' => $i + 3];
        }

        return null;
    }

    /**
     * @param list<Token> $toks
     * @return array{keys: list<string>, rhs: int}|null
     */
    private static function assignmentAt(array $toks, int $i): ?array
    {
        if (($toks[$i][0] ?? null) === T_CONST) {
            // The name is the last token before `=`, after an optional constant type.
            for ($j = $i + 1; isset($toks[$j]) && $toks[$j][0] !== ';'; $j++) {
                if ($toks[$j][0] === '=') {
                    $name = $toks[$j - 1][1];

                    return ['keys' => ['self::' . $name, 'static::' . $name], 'rhs' => $j + 1];
                }
            }

            return null;
        }

        $base = self::baseNameAt($toks, $i);
        if ($base === null || ($toks[$base['end']][0] ?? null) !== '=') {
            return null;
        }
        $keys = [$base['name']];
        if ($toks[$i][0] === T_VARIABLE && $base['end'] === $i + 1) {
            $keys[] = '$this->' . substr($base['name'], 1);
        }

        return ['keys' => $keys, 'rhs' => $base['end'] + 1];
    }

    /**
     * A `[...]` literal at token $i. Elements that are not plain strings are left out.
     *
     * @param list<Token> $toks
     * @return array{list: StringList, end: int}|null
     */
    private static function stringListAt(array $toks, int $i): ?array
    {
        if (($toks[$i][0] ?? null) !== '[') {
            return null;
        }
        $keys = [];
        $values = [];
        $depth = 0;
        for ($j = $i; isset($toks[$j]); $j++) {
            $id = $toks[$j][0];
            if ($id === '[' || $id === '(' || $id === '{') {
                $depth++;
            } elseif ($id === ']' || $id === ')' || $id === '}') {
                $depth--;
                if ($depth === 0) {
                    return ['list' => ['keys' => $keys, 'values' => $values], 'end' => $j + 1];
                }
            } elseif ($depth === 1 && $id === T_CONSTANT_ENCAPSED_STRING) {
                $before = $toks[$j - 1][0];
                $after = $toks[$j + 1][0] ?? null;
                if ($after === T_DOUBLE_ARROW) {
                    $keys[] = substr($toks[$j][1], 1, -1);
                } elseif (
                    ($before === '[' || $before === ',' || $before === T_DOUBLE_ARROW)
                    && ($after === ',' || $after === ']')
                ) {
                    $values[] = substr($toks[$j][1], 1, -1);
                }
            }
        }

        return null;
    }

    /**
     * The variables a `foreach` at token $i binds, each with the strings it takes. A loop over
     * anything but a known list binds its variables to no strings, which clears an older loop's.
     *
     * @param list<Token> $toks
     * @param array<string, StringList> $lists
     * @return array<string, list<string>>
     */
    private static function loopVariables(array $toks, int $i, array $lists): array
    {
        $as = $i + 1;
        while (isset($toks[$as]) && $toks[$as][0] !== T_AS) {
            $as++;
        }

        $list = ['keys' => [], 'values' => []];
        $literal = self::stringListAt($toks, $i + 2);
        $named = self::baseNameAt($toks, $i + 2);
        if ($literal !== null && $literal['end'] === $as) {
            $list = $literal['list'];
        } elseif ($named !== null && $named['end'] === $as) {
            $list = $lists[$named['name']] ?? $list;
        }

        $first = $toks[$as + 1] ?? null;
        if ($first === null || $first[0] !== T_VARIABLE) {
            return [];
        }
        if (($toks[$as + 2][0] ?? null) !== T_DOUBLE_ARROW) {
            return [$first[1] => $list['values']];
        }
        $bound = [$first[1] => $list['keys']];
        $second = $toks[$as + 3] ?? null;
        if ($second !== null && $second[0] === T_VARIABLE) {
            $bound[$second[1]] = $list['values'];
        }

        return $bound;
    }

    /**
     * One path per string a loop variable takes, when the chain is joined to that variable.
     * Without this, `$root . '/' . $directory` reads as the bare root and is never checked.
     *
     * @param list<Token> $toks
     * @param array{path: string|null, end: int, prefix: bool, suffix: string, literals: int, joined: string} $chain
     * @param array<string, list<string>> $items
     * @return list<array{path: string, suffix: string}>
     */
    private static function expandLoopVariable(array $toks, array $chain, array $items): array
    {
        $variable = $toks[$chain['end'] + 1] ?? null;
        if (!$chain['prefix'] || $variable === null || $variable[0] !== T_VARIABLE) {
            return [];
        }

        $expanded = [];
        foreach ($items[$variable[1]] ?? [] as $item) {
            $resolved = self::joinLiterals($toks, $chain['end'] + 2, $chain['joined'] . $item);
            if ($resolved['path'] !== null && !self::isAlwaysCovered($resolved['path'])) {
                $expanded[] = ['path' => $resolved['path'], 'suffix' => $resolved['suffix']];
            }
        }

        return $expanded;
    }

    /**
     * The path a base expression names, without any trailing concatenation.
     *
     * @param list<Token> $toks
     * @param array<string, string> $bases
     * @return array{path: string, end: int, literals: int}|null `literals` counts those inside `realpath()`
     */
    private static function parseBase(array $toks, int $i, array $bases, string $testFileRel): ?array
    {
        $id = $toks[$i][0] ?? null;
        if ($id === self::ANCHOR_TOKEN) {
            return ['path' => dirname($testFileRel), 'end' => $i + 1, 'literals' => 0];
        }

        $previous = $toks[$i - 1][0] ?? null;
        $isCall = ($id === T_STRING || $id === T_NAME_FULLY_QUALIFIED)
            && $previous !== T_OBJECT_OPERATOR
            && $previous !== T_DOUBLE_COLON
            && ($toks[$i + 1][0] ?? null) === '(';
        if ($isCall) {
            $function = ltrim($toks[$i][1], '\\');
            if ($function === self::DIRNAME_FN) {
                return self::parseDirname($toks, $i + 2, $bases, $testFileRel);
            }
            if ($function === 'realpath') {
                $inner = self::parseAnchor($toks, $i + 2, $bases, $testFileRel);
                if (
                    $inner === null
                    || $inner['path'] === null
                    || $inner['prefix']
                    || ($toks[$inner['end']][0] ?? null) !== ')'
                ) {
                    return null;
                }

                return ['path' => $inner['path'], 'end' => $inner['end'] + 1, 'literals' => $inner['literals']];
            }

            return null;
        }

        $named = self::baseNameAt($toks, $i);
        if ($named === null) {
            return null;
        }
        $name = $named['name'];
        $base = $bases[$name] ?? null;

        return $base === null ? null : ['path' => $base, 'end' => $named['end'], 'literals' => 0];
    }

    /**
     * The arguments of a `dirname(` call, starting after the parenthesis.
     *
     * @param list<Token> $toks
     * @param array<string, string> $bases
     * @return array{path: string, end: int, literals: int}|null
     */
    private static function parseDirname(array $toks, int $i, array $bases, string $testFileRel): ?array
    {
        $inner = self::parseBase($toks, $i, $bases, $testFileRel);
        if ($inner === null) {
            return null;
        }
        $end = $inner['end'];
        $levels = 1;
        if (($toks[$end][0] ?? null) === ',' && ($toks[$end + 1][0] ?? null) === T_LNUMBER) {
            $levels = (int) $toks[$end + 1][1];
            $end += 2;
        }
        if (($toks[$end][0] ?? null) !== ')') {
            return null;
        }

        $path = self::normalize($inner['path']);
        for ($n = 0; $n < $levels; $n++) {
            if ($path === null || $path === '') {
                return null;
            }
            $path = self::parent($path);
        }

        return $path === null ? null : ['path' => $path, 'end' => $end + 1, 'literals' => 0];
    }

    /**
     * A base plus its `. 'literal'` pairs. `end` is the first token after the last literal, and
     * `path` is null when the chain leaves the repo.
     *
     * @param list<Token> $toks
     * @param array<string, string> $bases
     * @return array{path: string|null, end: int, prefix: bool, suffix: string, literals: int, joined: string}|null
     */
    private static function parseAnchor(array $toks, int $i, array $bases, string $testFileRel): ?array
    {
        $base = self::parseBase($toks, $i, $bases, $testFileRel);
        if ($base === null) {
            return null;
        }

        $chain = self::joinLiterals($toks, $base['end'], $base['path'] . '/');
        $chain['literals'] += $base['literals'];
        if ($chain['literals'] === 0) {
            $chain['suffix'] = '';
        }

        return $chain;
    }

    /**
     * Appends the `. 'literal'` pairs starting at token $end to $joined and resolves the result.
     *
     * @param list<Token> $toks
     * @return array{path: string|null, end: int, prefix: bool, suffix: string, literals: int, joined: string}
     */
    private static function joinLiterals(array $toks, int $end, string $joined): array
    {
        $literals = 0;
        while (($toks[$end][0] ?? null) === '.' && ($toks[$end + 1][0] ?? null) === T_CONSTANT_ENCAPSED_STRING) {
            $joined .= substr($toks[$end + 1][1], 1, -1);
            $literals++;
            $end += 2;
        }

        $prefix = false;
        if (($toks[$end][0] ?? null) === '.') {
            $prefix = true;
        }

        $path = self::normalize($joined);
        if ($prefix && $path !== null && $path !== '' && !str_ends_with($joined, '/')) {
            $path = self::parent($path);
        }

        $suffix = $prefix ? self::suffixOf($toks, $end) : '';
        if ($path !== null && preg_match(self::WILDCARD, $path) === 1) {
            [$path, $suffix] = self::cutAtWildcard($path);
        }

        return [
            'path' => $path,
            'end' => $end,
            'prefix' => $prefix,
            'suffix' => $suffix,
            'literals' => $literals,
            'joined' => $joined,
        ];
    }

    /**
     * A glob pattern names no tracked file, so it is checked as the directory above its first
     * wildcard. A closing `*.ext` segment narrows that directory to the extension.
     *
     * @return array{string, string} directory and suffix
     */
    private static function cutAtWildcard(string $path): array
    {
        $segments = explode('/', $path);
        $kept = [];
        foreach ($segments as $segment) {
            if (preg_match(self::WILDCARD, $segment) === 1) {
                break;
            }
            $kept[] = $segment;
        }
        $last = $segments[count($segments) - 1];
        $suffix = preg_match('/^\*(\.[A-Za-z0-9]+)$/', $last, $match) === 1 ? $match[1] : '';

        return [implode('/', $kept), $suffix];
    }

    /**
     * The chain's closing literal when it reads as a file extension, such as `.json`.
     *
     * @param list<Token> $toks
     */
    private static function suffixOf(array $toks, int $from): string
    {
        $depth = 0;
        $j = $from;
        for (; isset($toks[$j]); $j++) {
            $id = $toks[$j][0];
            if ($id === '(' || $id === '[' || $id === '{') {
                $depth++;
                continue;
            }
            $closes = $id === ')' || $id === ']' || $id === '}';
            if ($depth === 0 && ($closes || $id === ',' || $id === ';')) {
                break;
            }
            if ($closes) {
                $depth--;
            }
        }

        if (($toks[$j - 1][0] ?? null) !== T_CONSTANT_ENCAPSED_STRING) {
            return '';
        }
        $literal = substr($toks[$j - 1][1], 1, -1);

        return str_starts_with($literal, '.') && !str_contains($literal, '/') ? $literal : '';
    }

    /** Repo-relative form of a joined path, or null when it climbs above the repo root. */
    private static function normalize(string $joined): ?string
    {
        $segments = [];
        foreach (explode('/', $joined) as $segment) {
            if ($segment === '' || $segment === '.') {
                continue;
            }
            if ($segment !== '..') {
                $segments[] = $segment;
                continue;
            }
            if ($segments === []) {
                return null;
            }
            array_pop($segments);
        }

        return implode('/', $segments);
    }

    private static function parent(string $path): string
    {
        $parent = dirname($path);

        return $parent === '.' ? '' : $parent;
    }

    private static function isAlwaysCovered(string $path): bool
    {
        return in_array($path, ['', 'ibl5', 'ibl5/tests'], true)
            || str_starts_with($path, self::ALWAYS_COVERED_PREFIX);
    }

    /** @return Hit */
    private static function hit(int $line, string $path, string $suffix = ''): array
    {
        return ['file' => self::TEST_FILE, 'line' => $line, 'path' => $path, 'suffix' => $suffix];
    }
}
