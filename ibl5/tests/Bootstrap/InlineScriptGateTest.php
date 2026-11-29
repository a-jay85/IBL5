<?php

declare(strict_types=1);

namespace Tests\Bootstrap;

use PHPUnit\Framework\TestCase;

/**
 * Repo-wide gate for script that a CSP without 'unsafe-inline' would block.
 *
 * Inline `on*=` handler attributes and `javascript:` URL attributes fail the
 * gate. Inline `<script>` blocks without `src` are only reported to STDERR.
 * `application/json` and `ld+json` data blocks are never violations.
 *
 * This is a file scanner rather than a PHPStan rule because modules/, blocks/,
 * the top-level entry points, template HTML and JS-built strings all sit
 * outside what a `String_` node rule can see.
 *
 * Known false negatives: an attribute name split by concatenation
 * (`'on' . 'click="'`) or built by interpolation (`"on{$evt}="`).
 */
final class InlineScriptGateTest extends TestCase
{
    private const EVENTS = 'abort|blur|change|click|contextmenu|dblclick|drag\w*|drop|error|focus\w*|input|invalid'
        . '|key(?:down|press|up)|load|mouse\w+|pointer\w+|reset|resize|scroll|select|submit|touch\w+|wheel'
        . '|beforeunload|unload|toggle|animation\w+|transition\w+|copy|cut|paste|play|pause|ended';

    /**
     * Not preceded by a word char, $, ., -, : or > (excludes $onchange =, el.onclick =, data-onclick=, ->onerror).
     * Value must open with a quote (optionally backslash-escaped) or be identifier-then-paren (onclick=go()).
     */
    private const HANDLER_RE = '/(?<![\w$.\-:>])on(?:' . self::EVENTS . ')\s*=\s*(?:\\\\?["\']|[A-Za-z_$][\w$.]*\s*\()/i';

    private const JS_URL_RE = '/\b(?:href|src|action|formaction)\s*=\s*\\\\?["\']?\s*javascript:/i';

    private const SCRIPT_RE = '/<script\b([^>]*)>/i';

    private const SCRIPT_SRC_ATTR_RE = '/\bsrc\s*=/i';

    private const SCRIPT_DATA_TYPE_RE = '/\btype\s*=\s*\\\\?["\']?application\/(?:ld\+)?json/i';

    private const SCAN_ROOTS = ['classes', 'modules', 'themes', 'blocks', 'includes', 'language', 'scripts', 'jslib'];

    private const SCAN_EXTENSIONS = ['php', 'js', 'html', 'htm'];

    private const SKIPPED_SEGMENTS = ['/vendor/', '/node_modules/', '/tests/'];

    /** @var array{files: list<string>, handlers: list<string>, jsUrls: list<string>, scripts: list<string>}|null */
    private static ?array $repositoryScan = null;

    public function testFlagsSeededInlineOnclick(): void
    {
        $result = self::scanSource('<button type="button" onclick="go()">x</button>');

        self::assertSame([1], $result['handlers']);
    }

    public function testFlagsHandlerSplitAcrossLinesAtColumnZero(): void
    {
        $result = self::scanSource("<img src=\"a.png\"\nonerror=\"this.hidden=true\">");

        self::assertSame([2], $result['handlers']);
    }

    public function testFlagsEscapedQuoteAndUnquotedHandlers(): void
    {
        $escaped = self::scanSource('"<div class=\"v\" onclick=\"ShowAndHide{$code}()\">"');
        $unquoted = self::scanSource('<a onclick=go()>');
        $uppercase = self::scanSource('<input ONCHANGE="x()">');

        self::assertSame([1], $escaped['handlers'], 'escaped quote');
        self::assertSame([1], $unquoted['handlers'], 'unquoted call');
        self::assertSame([1], $uppercase['handlers'], 'uppercase attribute');
    }

    public function testIgnoresJsPropertyAssignmentPhpVariableAndProse(): void
    {
        $nearMisses = [
            'window.onclick = function (e) {}',
            '$onchange = "if(window.htmx)return;"',
            'el.onerror = null;',
            '<td data-onclick="x">',
            '$this->onerror = 1;',
            '// Inline onchange provides a fallback',
            '// onclick = handled by delegation',
        ];

        foreach ($nearMisses as $source) {
            self::assertSame([], self::scanSource($source)['handlers'], $source);
        }
    }

    public function testFlagsJavascriptUrlAttributeButNotSanitizerLiteral(): void
    {
        $plain = self::scanSource('<a href="javascript:history.back()">');
        $escaped = self::scanSource('define("_GOBACK", "[ <a href=\"javascript:history.go(-1)\">Go Back</a> ]");');
        $sanitizer = self::scanSource('if (str_starts_with($url, \'javascript:\')) {');

        self::assertSame([1], $plain['jsUrls']);
        self::assertSame([1], $escaped['jsUrls']);
        self::assertSame([], $sanitizer['jsUrls']);
    }

    public function testReportsInlineScriptButPassesSrcAndJsonDataBlocks(): void
    {
        self::assertSame([1], self::scanSource('<script>var a=1;</script>')['scripts']);

        $passing = [
            '<script src="jslib/x.js" defer></script>',
            '<script type="application/json" id="cfg">{}</script>',
            '<script type="application/ld+json">{}</script>',
        ];

        foreach ($passing as $source) {
            self::assertSame([], self::scanSource($source)['scripts'], $source);
        }
    }

    public function testRepositoryScanCoversRequiredRootsAndSkipsVendorAndTests(): void
    {
        $files = self::scanRepository()['files'];

        $required = [
            'block.php',
            'uploadDraftClass.php',
            'includes/demo-403.php',
            'language/lang-english.php',
            'scripts/jsbExport.php',
            'classes/Bootstrap/HeadersBootstrap.php',
            'jslib/htmx-init.js',
        ];
        foreach ($required as $path) {
            self::assertContains($path, $files);
        }

        foreach (['modules/', 'blocks/', 'themes/'] as $prefix) {
            self::assertNotSame(
                [],
                array_filter($files, static fn (string $file): bool => str_starts_with($file, $prefix)),
                "no scanned file under {$prefix}",
            );
        }

        foreach ($files as $file) {
            self::assertStringNotContainsString('vendor/', $file);
            self::assertStringNotContainsString('tests/', $file);
            self::assertStringEndsNotWith('.min.js', $file);
        }
    }

    public function testRepositoryHasNoInlineHandlersOrJavascriptUrls(): void
    {
        $scan = self::scanRepository();

        self::assertSame(
            [],
            $scan['handlers'],
            "Inline on*= handlers (use a data-ibl-* attribute and jslib/ui-actions.js):\n"
                . implode("\n", $scan['handlers']),
        );
        self::assertSame(
            [],
            $scan['jsUrls'],
            "javascript: URL attributes:\n" . implode("\n", $scan['jsUrls']),
        );
    }

    public function testInlineScriptBlocksAreReportedNotEnforced(): void
    {
        $scripts = self::scanRepository()['scripts'];

        fwrite(STDERR, 'INLINE <script> REPORT (not enforced): ' . count($scripts) . "\n" . implode("\n", $scripts) . "\n");

        foreach ($scripts as $entry) {
            self::assertMatchesRegularExpression('/^[\w\/.-]+:\d+$/', $entry);
        }
    }

    /**
     * A demo session is needed to reach this page in a browser, so the page is rendered here.
     */
    public function testDemo403RendersHistoryBackWithoutJavascriptUrl(): void
    {
        $script = dirname(__DIR__, 2) . '/includes/demo-403.php';
        $lines = [];
        $code = 1;
        exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($script) . ' 2>&1', $lines, $code);
        $html = implode("\n", $lines);

        self::assertSame(0, $code, $html);
        self::assertStringContainsString('data-ibl-action="history-back"', $html);
        self::assertStringContainsString('src="/ibl5/jslib/ui-actions.js?v=', $html);
        self::assertStringNotContainsString('javascript:', $html);
    }

    /**
     * #site-content is boosted. A boosted Go Back link would also load index.php.
     */
    public function testGoBackLinkOptsOutOfHtmxBoost(): void
    {
        // phpunit-hygiene-allow: the link lives in a define() whose rendered page needs a disabled module
        $source = (string) file_get_contents(dirname(__DIR__, 2) . '/language/lang-english.php');

        self::assertStringContainsString('data-ibl-action=\\"history-back\\" hx-boost=\\"false\\"', $source);
    }

    /**
     * Runs each pattern over the whole source, so `\s` spans newlines.
     *
     * @return array{handlers: list<int>, jsUrls: list<int>, scripts: list<int>}
     */
    private static function scanSource(string $src): array
    {
        $scripts = [];
        preg_match_all(self::SCRIPT_RE, $src, $matches, PREG_SET_ORDER | PREG_OFFSET_CAPTURE);
        foreach ($matches as $match) {
            $attributes = $match[1][0];
            if (
                preg_match(self::SCRIPT_SRC_ATTR_RE, $attributes) === 1
                || preg_match(self::SCRIPT_DATA_TYPE_RE, $attributes) === 1
            ) {
                continue;
            }
            $scripts[] = self::lineAt($src, $match[0][1]);
        }

        return [
            'handlers' => self::matchLines(self::HANDLER_RE, $src),
            'jsUrls' => self::matchLines(self::JS_URL_RE, $src),
            'scripts' => $scripts,
        ];
    }

    /**
     * @param non-empty-string $pattern
     * @return list<int>
     */
    private static function matchLines(string $pattern, string $src): array
    {
        $lines = [];
        preg_match_all($pattern, $src, $matches, PREG_SET_ORDER | PREG_OFFSET_CAPTURE);
        foreach ($matches as $match) {
            $lines[] = self::lineAt($src, $match[0][1]);
        }

        return $lines;
    }

    private static function lineAt(string $src, int $offset): int
    {
        return substr_count($src, "\n", 0, max(0, $offset)) + 1;
    }

    /**
     * Scans the shipped source roots plus the top-level PHP entry points.
     *
     * @return array{files: list<string>, handlers: list<string>, jsUrls: list<string>, scripts: list<string>}
     */
    private static function scanRepository(): array
    {
        if (self::$repositoryScan !== null) {
            return self::$repositoryScan;
        }

        $root = dirname(__DIR__, 2);

        $paths = glob($root . '/*.php');
        self::assertNotFalse($paths);

        foreach (self::SCAN_ROOTS as $directory) {
            $iterator = new \RecursiveIteratorIterator(
                new \RecursiveDirectoryIterator($root . '/' . $directory, \FilesystemIterator::SKIP_DOTS),
            );
            foreach ($iterator as $file) {
                if ($file instanceof \SplFileInfo && $file->isFile()) {
                    $paths[] = $file->getPathname();
                }
            }
        }

        $scan = ['files' => [], 'handlers' => [], 'jsUrls' => [], 'scripts' => []];
        sort($paths);

        foreach ($paths as $path) {
            $relative = substr($path, strlen($root) + 1);
            if (!self::isScannable($relative)) {
                continue;
            }
            // phpunit-hygiene-allow: the gate asserts the shape of every shipped source file
            $source = file_get_contents($path);
            self::assertNotFalse($source);

            $scan['files'][] = $relative;
            $result = self::scanSource($source);
            foreach (['handlers', 'jsUrls', 'scripts'] as $category) {
                foreach ($result[$category] as $line) {
                    $scan[$category][] = $relative . ':' . $line;
                }
            }
        }

        self::$repositoryScan = $scan;

        return $scan;
    }

    private static function isScannable(string $relative): bool
    {
        if (str_ends_with($relative, '.min.js')) {
            return false;
        }
        if (!in_array(strtolower(pathinfo($relative, PATHINFO_EXTENSION)), self::SCAN_EXTENSIONS, true)) {
            return false;
        }
        foreach (self::SKIPPED_SEGMENTS as $segment) {
            if (str_contains('/' . $relative, $segment)) {
                return false;
            }
        }

        return true;
    }
}
