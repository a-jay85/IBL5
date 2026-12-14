<?php

declare(strict_types=1);

namespace Tests\Cli;

use PHPUnit\Framework\TestCase;
use PHPUnit\Framework\Attributes\Group;

/**
 * Characterization of the shared live-hold predicate bin/lib/pr-armable.sh.
 *
 * These rows pin the EXACT decision each function makes — the same logic that
 * /post-plan Phase 6.5 conditions (1)/(5)/(6)/(8)/(10) now call, so a refactor of
 * either consumer that diverges from these decisions fails here.
 */
#[Group('cli')]
final class PrArmableLibCliTest extends TestCase
{
    private string $libPath;
    private string $tmpDir;
    private string $shimDir;
    private string $harness;

    protected function setUp(): void
    {
        $resolved = realpath(__DIR__ . '/../../../bin/lib/pr-armable.sh');
        self::assertNotFalse($resolved, 'bin/lib/pr-armable.sh must exist');
        $this->libPath = $resolved;

        $this->tmpDir = sys_get_temp_dir() . '/pr-armable-test-' . bin2hex(random_bytes(8));
        $this->shimDir = $this->tmpDir . '/shims';
        mkdir($this->shimDir, 0755, true);

        // Dispatcher harness: source the lib, then invoke the named function.
        // Shell functions are callable via "$@" exactly like an executable.
        $this->harness = $this->tmpDir . '/harness.sh';
        file_put_contents(
            $this->harness,
            "#!/bin/bash\nset -uo pipefail\nsource " . escapeshellarg($this->libPath) . "\n\"\$@\"\n"
        );
        chmod($this->harness, 0755);
    }

    protected function tearDown(): void
    {
        $this->recursiveRm($this->tmpDir);
    }

    // --- (1) Manual-Testing clearance: the fail-closed positive-clearance axis ---

    public function testClearanceSentinelUnitE2eSuffixIsCleared(): void
    {
        $body = "# PR\n\n## Manual Testing\n\nNo manual testing needed — all changes are covered by unit and E2E tests.\n";
        self::assertSame('CLEARED', $this->runFn('pr_manual_testing_clearance', [$body])['output']);
    }

    public function testClearanceSentinelAutomatedSuffixIsCleared(): void
    {
        // The OTHER sentinel suffix the source writes (Phase 6 vs Phase 1).
        $body = "## Manual Testing\nNo manual testing needed — all changes are covered by automated tests.";
        self::assertSame('CLEARED', $this->runFn('pr_manual_testing_clearance', [$body])['output']);
    }

    public function testClearanceRealRowsIsHeld(): void
    {
        $body = "## Manual Testing\n\n- Review that the new <h1> renders correctly\n\n## Notes\nx";
        self::assertSame('HELD', $this->runFn('pr_manual_testing_clearance', [$body])['output']);
    }

    public function testClearanceNoSectionIsUnknownFailClosed(): void
    {
        // No `## Manual Testing` section at all -> UNKNOWN -> never auto-armable.
        $body = "# Some hand-made PR\n\nJust a description, no manual testing heading.";
        self::assertSame('UNKNOWN', $this->runFn('pr_manual_testing_clearance', [$body])['output']);
    }

    // --- (1) Manual-Testing clearance: tail-clause keyword gate (Phase 2 extension) ---

    public function testClearanceE2eClaimedWithNoSpecFileIsHeld(): void
    {
        // E2E named in tail clause; unit test present but no *.spec.ts → HELD (AND semantics).
        // With OR semantics the unit match would clear despite the missing spec file.
        $body = "## Manual Testing\nNo manual testing needed — all changes are covered by unit and E2E tests.";
        $changedFiles = "ibl5/tests/Cli/FooTest.php\nibl5/src/Foo.php";
        self::assertSame('HELD', $this->runFn('pr_manual_testing_clearance', [$body, $changedFiles])['output']);
    }

    public function testClearanceE2eClaimedWithSpecFileIsCleared(): void
    {
        // Both types named; both matching files present → CLEARED (AND semantics: all types satisfied).
        $body = "## Manual Testing\nNo manual testing needed — all changes are covered by unit and E2E tests.";
        $changedFiles = "ibl5/tests/e2e/foo.spec.ts\nibl5/tests/Cli/FooTest.php";
        self::assertSame('CLEARED', $this->runFn('pr_manual_testing_clearance', [$body, $changedFiles])['output']);
    }

    public function testClearanceAutomatedSuffixNoTypeNamedIsCleared(): void
    {
        // "automated tests" names no explicit type → keyword gate never fires → CLEARED
        // even when changed files contain no test file at all.
        $body = "## Manual Testing\nNo manual testing needed — all changes are covered by automated tests.";
        $changedFiles = "ibl5/src/Foo.php";
        self::assertSame('CLEARED', $this->runFn('pr_manual_testing_clearance', [$body, $changedFiles])['output']);
    }

    public function testClearanceNoSentinelIsUnknown(): void
    {
        // No ## Manual Testing section → UNKNOWN regardless of the changed-files arg.
        // Regression guard: the second arg must not change the UNKNOWN decision.
        $body = "# Hand-made PR\n\nJust a description, no manual testing heading.";
        $changedFiles = "ibl5/tests/e2e/foo.spec.ts";
        self::assertSame('UNKNOWN', $this->runFn('pr_manual_testing_clearance', [$body, $changedFiles])['output']);
    }

    // --- (5) golden-snapshot touch ---

    public function testGoldenHoldFiresWhenGoldenTouched(): void
    {
        $files = '[{"filename":"ibl5/x.php","status":"modified"},{"filename":"engine/internal/sim/testdata/golden.json","status":"modified"}]';
        self::assertSame('golden-changed', $this->runFn('pr_golden_hold', [$files])['output']);
    }

    public function testGoldenHoldEmptyWhenGoldenUntouched(): void
    {
        $files = '[{"filename":"ibl5/x.php","status":"modified"}]';
        self::assertSame('', $this->runFn('pr_golden_hold', [$files])['output']);
    }

    public function testGoldenHoldCountsPreviousFilenameOfRename(): void
    {
        $files = '[{"filename":"engine/internal/sim/testdata/golden_v2.json","status":"renamed","previous_filename":"engine/internal/sim/testdata/golden.json"}]';
        self::assertSame('golden-changed', $this->runFn('pr_golden_hold', [$files])['output']);
    }

    public function testGoldenHoldFailsClosedOnGhPrViewShape(): void
    {
        $files = '[{"path":"ibl5/x.php","changeType":"MODIFIED"}]';
        self::assertSame('golden-changed', $this->runFn('pr_golden_hold', [$files])['output']);
    }

    public function testGoldenHoldFailsClosedOnEmptyInput(): void
    {
        self::assertSame('golden-changed', $this->runFn('pr_golden_hold', [''])['output']);
    }

    public function testGoldenHoldFailsClosedOnRenameWithoutOldPath(): void
    {
        $files = '[{"filename":"ibl5/x.php","status":"renamed"}]';
        self::assertSame('golden-changed', $this->runFn('pr_golden_hold', [$files])['output']);
    }

    public function testDocsRefreshHoldCountsPreviousFilenameOfRename(): void
    {
        $files = '[{"filename":"ibl5/docs/guide.md","status":"renamed","previous_filename":"bin/x"}]';
        self::assertSame(
            'docs-refresh:paths:bin/x',
            $this->runFn('pr_docs_refresh_hold', ['docs-stale-refresh-20261120', $files, 'TWO-WAY', 'READY'])['output']
        );
    }

    public function testDocsRefreshHoldFailsClosedOnGhPrViewShape(): void
    {
        self::assertSame(
            'docs-refresh:paths:bad-shape',
            $this->runFn('pr_docs_refresh_hold', ['docs-stale-refresh-20261120', '[{"path":"ibl5/docs/guide.md"}]', 'TWO-WAY', 'READY'])['output']
        );
    }

    // --- (8) UI floor — path-keyed, label-aware ---

    public function testUiHoldFiresOnCssChangeWithoutLabel(): void
    {
        self::assertSame(
            'ui-awaiting-signoff',
            $this->runFn('pr_ui_hold', ['[{"filename":"ibl5/design/input.css","status":"modified"}]', '[]'])['output']
        );
    }

    public function testUiHoldClearedByHumanApprovedLabel(): void
    {
        self::assertSame(
            '',
            $this->runFn('pr_ui_hold', ['[{"filename":"ibl5/design/input.css","status":"modified"}]', '[{"name":"human-approved"}]'])['output']
        );
    }

    public function testUiHoldEmptyForBackendOnlyChange(): void
    {
        self::assertSame(
            '',
            $this->runFn('pr_ui_hold', ['[{"filename":"ibl5/classes/Trade/TradeService.php","status":"modified"}]', '[]'])['output']
        );
    }

    public function testUiHoldFailsClosedOnEmptyFileList(): void
    {
        self::assertSame('ui-classifier-error', $this->runFn('pr_ui_hold', ['[]', '[]'])['output']);
    }

    public function testUiHoldCountsPreviousFilenameOfRename(): void
    {
        self::assertSame(
            'ui-awaiting-signoff',
            $this->runFn('pr_ui_hold', ['[{"filename":"ibl5/classes/X.php","previous_filename":"ibl5/design/input.css","status":"renamed"}]', '[]'])['output']
        );
    }

    public function testUiHoldFailsClosedOnRenameWithoutOldPath(): void
    {
        self::assertSame(
            'ui-classifier-error',
            $this->runFn('pr_ui_hold', ['[{"filename":"ibl5/classes/X.php","status":"renamed"}]', '[]'])['output']
        );
    }

    public function testUiHoldPassesJustBelowFileCap(): void
    {
        $files = json_encode(array_fill(0, 2999, ['filename' => 'ibl5/classes/X.php', 'status' => 'modified']), JSON_THROW_ON_ERROR);
        self::assertSame('', $this->runUiHoldWithFileArg($files, '[]'));
    }

    public function testUiHoldFailsClosedAtFileCap(): void
    {
        $files = json_encode(array_fill(0, 3000, ['filename' => 'ibl5/classes/X.php', 'status' => 'modified']), JSON_THROW_ON_ERROR);
        self::assertSame('ui-classifier-error', $this->runUiHoldWithFileArg($files, '[]'));
    }

    public function testUiHoldFailsClosedOnGhPrViewShape(): void
    {
        // gh pr view returns {path, changeType} and never a rename's old path.
        foreach ([
            '[{"path":"ibl5/classes/X.php","changeType":"RENAMED","additions":1,"deletions":1}]',
            '[{"path":"ibl5/classes/Trade/TradeService.php","changeType":"MODIFIED"}]',
        ] as $files) {
            self::assertSame('ui-classifier-error', $this->runFn('pr_ui_hold', [$files, '[]'])['output']);
        }
    }

    public function testUiHoldFailsClosedOnNonArrayFileList(): void
    {
        foreach (['{}', ''] as $files) {
            self::assertSame('ui-classifier-error', $this->runFn('pr_ui_hold', [$files, '[]'])['output']);
        }
    }

    // --- (10) pipeline-authored floor — UNCONDITIONAL (no override label) ---

    public function testPipelineAuthoredHoldFiresWhenLabelPresent(): void
    {
        self::assertSame(
            'pipeline-authored',
            $this->runFn('pr_pipeline_authored_hold', ['[{"name":"pipeline-authored"}]'])['output']
        );
    }

    public function testPipelineAuthoredHoldEmptyWhenLabelAbsent(): void
    {
        self::assertSame(
            '',
            $this->runFn('pr_pipeline_authored_hold', ['[{"name":"chore"}]'])['output']
        );
    }

    // --- (6) Depends-on merge-order (needs a gh shim for predecessor state) ---

    public function testDepHoldsFiresOnUnmergedPredecessor(): void
    {
        $this->writeGhShim(['1100' => 'OPEN']);
        $body = "body line\nDepends-on: #1100\nmore";
        $result = $this->runFn('pr_dep_holds', [$body], ['GH_CMD' => $this->shimDir . '/gh']);
        self::assertSame('depends-on:#1100', $result['output']);
    }

    public function testDepHoldsEmptyWhenPredecessorMerged(): void
    {
        $this->writeGhShim(['1071' => 'MERGED']);
        $result = $this->runFn('pr_dep_holds', ["Depends-on: #1071"], ['GH_CMD' => $this->shimDir . '/gh']);
        self::assertSame('', $result['output']);
    }

    public function testDepHoldsIgnoresInlineProseMention(): void
    {
        // An inline (not start-of-line) mention of the marker must NOT be parsed.
        $this->writeGhShim(['1100' => 'OPEN']);
        $body = "see the `Depends-on: #1100` gate documented inline";
        $result = $this->runFn('pr_dep_holds', [$body], ['GH_CMD' => $this->shimDir . '/gh']);
        self::assertSame('', $result['output']);
    }

    /**
     * @param list<string> $args
     * @param array<string,string> $env
     * @return array{output: string, exit: int}
     */
    /**
     * Run pr_ui_hold with the file list read from a temp file inside bash.
     * A 3000-entry list is ~165 KB, over Linux's 128 KB per-argument exec cap,
     * so it cannot go on the command line. A bash function call has no such cap.
     */
    private function runUiHoldWithFileArg(string $filesJson, string $labelsJson): string
    {
        $filesPath = $this->tmpDir . '/files.json';
        file_put_contents($filesPath, $filesJson);
        $script = $this->tmpDir . '/ui-hold-from-file.sh';
        file_put_contents(
            $script,
            "#!/bin/bash\nset -uo pipefail\nsource " . escapeshellarg($this->libPath)
            . "\npr_ui_hold \"\$(cat \"\$1\")\" \"\$2\"\n"
        );
        $cmd = 'bash ' . escapeshellarg($script) . ' ' . escapeshellarg($filesPath) . ' ' . escapeshellarg($labelsJson) . ' 2>&1';
        $output = [];
        $exit = 0;
        exec($cmd, $output, $exit);
        return trim(implode("\n", $output));
    }

    /**
     * @param list<string> $args
     * @param array<string, string> $env
     * @return array{output: string, exit: int}
     */
    private function runFn(string $fn, array $args, array $env = []): array
    {
        // The Manual Testing reader renders the body through GitHub. Read the recorded
        // render instead; IBL5_MANUAL_HTML_RECORD in the outer env still wins when set.
        $envPrefix = 'IBL5_MANUAL_HTML_FIXTURES='
            . escapeshellarg(dirname(__DIR__, 3) . '/tools/postplan-harness/tests/fixtures/manual_html') . ' ';
        foreach ($env as $k => $v) {
            $envPrefix .= $k . '=' . escapeshellarg($v) . ' ';
        }
        $cmd = $envPrefix . 'bash ' . escapeshellarg($this->harness) . ' ' . escapeshellarg($fn);
        foreach ($args as $arg) {
            $cmd .= ' ' . escapeshellarg($arg);
        }
        $cmd .= ' 2>&1';

        $output = [];
        $exit = 0;
        exec($cmd, $output, $exit);
        return ['output' => trim(implode("\n", $output)), 'exit' => $exit];
    }

    /**
     * @param array<int,string> $states  map of PR number => state
     *        (PHP coerces the numeric-string keys to int)
     */
    private function writeGhShim(array $states): void
    {
        $cases = '';
        foreach ($states as $n => $state) {
            $cases .= "    $n) echo '{\"state\":\"$state\"}' ;;\n";
        }
        $script = "#!/bin/bash\n"
            . "# Shim: `gh pr view <n> --json state` -> {\"state\":...}\n"
            . "if [ \"\$1\" = \"pr\" ] && [ \"\$2\" = \"view\" ]; then\n"
            . "  case \"\$3\" in\n"
            . $cases
            . "    *) echo '{\"state\":\"OPEN\"}' ;;\n"
            . "  esac\n"
            . "  exit 0\n"
            . "fi\n"
            . "exit 1\n";
        file_put_contents($this->shimDir . '/gh', $script);
        chmod($this->shimDir . '/gh', 0755);
    }

    private function recursiveRm(string $dir): void
    {
        if (!is_dir($dir)) {
            return;
        }
        $items = scandir($dir);
        if ($items === false) {
            return;
        }
        foreach ($items as $item) {
            if ($item === '.' || $item === '..') {
                continue;
            }
            $path = $dir . '/' . $item;
            if (is_dir($path)) {
                $this->recursiveRm($path);
            } else {
                unlink($path);
            }
        }
        rmdir($dir);
    }
}
