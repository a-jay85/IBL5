<?php

declare(strict_types=1);

namespace Tests\Updater\SeasonRollover;

use PHPUnit\Framework\TestCase;
use Updater\SeasonRollover\RolloverOutcome;
use Updater\SeasonRollover\SeasonRolloverArchiveRelocator;
use Updater\SeasonRollover\SeasonRolloverDecisionResult;

/**
 * Real files in a per-test temp dir; the relocator never opens the zip.
 */
final class SeasonRolloverArchiveRelocatorTest extends TestCase
{
    private const NAME = 'IBL5-2026-Preseason.zip';

    private string $tmp;

    protected function setUp(): void
    {
        $this->tmp = sys_get_temp_dir() . '/ibl_relocator_' . uniqid('', true);
        mkdir($this->tmp . '/backups/25-26', 0777, true);
    }

    protected function tearDown(): void
    {
        if (!is_dir($this->tmp)) {
            return;
        }
        $items = new \RecursiveIteratorIterator(
            new \RecursiveDirectoryIterator($this->tmp, \FilesystemIterator::SKIP_DOTS),
            \RecursiveIteratorIterator::CHILD_FIRST,
        );
        foreach ($items as $item) {
            \assert($item instanceof \SplFileInfo);
            $item->isDir() ? rmdir($item->getPathname()) : unlink($item->getPathname());
        }
        rmdir($this->tmp);
    }

    public function testWithArchiveKeepsOutcomeTargetAndReason(): void
    {
        $result = SeasonRolloverDecisionResult::advance(2027, 'Preseason', 'r')->withArchive('/x/a.zip');

        self::assertSame(RolloverOutcome::Advance, $result->outcome);
        self::assertSame(2027, $result->targetYear);
        self::assertSame('Preseason', $result->targetPhase);
        self::assertSame('r', $result->reason);
        self::assertFalse($result->stopsRun);
        self::assertSame('/x/a.zip', $result->archivePath);
    }

    public function testMovesCurrentFolderSaveIntoTargetSeasonFolder(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'save-bytes');

        $moved = $this->relocate($source);

        $target = $this->tmp . '/backups/26-27/' . self::NAME;
        self::assertSame($target, $moved);
        self::assertStringEqualsFile($target, 'save-bytes');
        self::assertFileDoesNotExist($source);
    }

    /**
     * Pins the requested mode: owner and group can write, others can only read and enter.
     */
    public function testCreatesTargetFolderGroupWritable(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'save-bytes');

        // Clear the umask so the folder gets exactly the mode the relocator asks for.
        $previousUmask = umask(0);
        try {
            $this->relocate($source);
        } finally {
            umask($previousUmask);
        }

        clearstatcache();
        $perms = fileperms($this->tmp . '/backups/26-27');
        self::assertNotFalse($perms);
        self::assertSame('775', decoct($perms & 0777));
    }

    public function testMoveKeepsSaveModifiedTime(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'save-bytes');
        $mtime = time() - 86400;
        touch($source, $mtime);

        $moved = $this->relocate($source);

        clearstatcache();
        self::assertNotNull($moved);
        self::assertSame($mtime, filemtime($moved));
    }

    public function testLeavesSaveAlreadyInTargetFolderInPlace(): void
    {
        $source = $this->writeSave('backups/26-27/' . self::NAME, 'save-bytes');

        self::assertNull($this->relocate($source));
        self::assertStringEqualsFile($source, 'save-bytes');
    }

    public function testIgnoresNonAdvanceDecision(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'save-bytes');
        $relocator = new SeasonRolloverArchiveRelocator($this->tmp);

        self::assertNull($relocator->relocate(SeasonRolloverDecisionResult::refuse('r')->withArchive($source)));
        self::assertNull($relocator->relocate(SeasonRolloverDecisionResult::noOp('r')->withArchive($source)));
        self::assertFileExists($source);

        // A target year and a save are not enough: only an Advance outcome may move the file.
        foreach ([RolloverOutcome::Refused, RolloverOutcome::NoOp, RolloverOutcome::Halt] as $outcome) {
            $decision = new SeasonRolloverDecisionResult($outcome, 'r', 2027, 'Preseason', false, $source);
            self::assertNull($relocator->relocate($decision));
            self::assertFileExists($source);
        }
    }

    public function testIgnoresAdvanceWithoutArchivePath(): void
    {
        $relocator = new SeasonRolloverArchiveRelocator($this->tmp);

        self::assertNull($relocator->relocate(SeasonRolloverDecisionResult::advance(2027, 'Preseason', 'r')));
        self::assertDirectoryDoesNotExist($this->tmp . '/backups/26-27');
    }

    public function testRefusesToOverwriteExistingTargetFile(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'new-bytes');
        $existing = $this->writeSave('backups/26-27/' . self::NAME, 'old-bytes');

        try {
            $this->relocate($source);
            self::fail('expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('already holds', $e->getMessage());
        }
        self::assertStringEqualsFile($source, 'new-bytes');
        self::assertStringEqualsFile($existing, 'old-bytes');
    }

    public function testThrowsWhenTargetFolderPathIsAFile(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'save-bytes');
        $this->writeSave('backups/26-27', 'x');

        try {
            $this->relocate($source);
            self::fail('expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('is not a folder', $e->getMessage());
        }
        self::assertFileExists($source);
    }

    public function testRefusesSaveOutsideBackupsRoot(): void
    {
        $source = $this->writeSave('elsewhere/x/' . self::NAME, 'save-bytes');

        try {
            $this->relocate($source);
            self::fail('expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('outside', $e->getMessage());
        }
        self::assertFileExists($source);
    }

    public function testThrowsWhenSaveIsMissing(): void
    {
        try {
            $this->relocate($this->tmp . '/backups/25-26/' . self::NAME);
            self::fail('expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('is missing', $e->getMessage());
        }
        self::assertDirectoryDoesNotExist($this->tmp . '/backups/26-27');
    }

    /**
     * The `backups` rule at `.gitignore:33` keeps moved saves out of git. Asks git
     * itself, and checks the match comes from a repo .gitignore, not a global one.
     */
    public function testMovedSavePathIsGitignored(): void
    {
        $command = sprintf(
            'git -C %s check-ignore -v %s',
            escapeshellarg(dirname(__DIR__, 3)),
            escapeshellarg('backups/26-27/' . self::NAME),
        );
        exec($command, $output, $exitCode);

        self::assertSame(0, $exitCode);
        self::assertStringContainsString('.gitignore:', implode("\n", $output));
    }

    private function relocate(string $source): ?string
    {
        return (new SeasonRolloverArchiveRelocator($this->tmp))->relocate(
            SeasonRolloverDecisionResult::advance(2027, 'Preseason', 'r')->withArchive($source),
        );
    }

    private function writeSave(string $relativePath, string $bytes): string
    {
        $path = $this->tmp . '/' . $relativePath;
        if (!is_dir(dirname($path))) {
            mkdir(dirname($path), 0777, true);
        }
        file_put_contents($path, $bytes);

        return $path;
    }
}
