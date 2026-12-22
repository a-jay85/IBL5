<?php

declare(strict_types=1);

namespace Tests\Updater\SeasonRollover;

use BulkImport\Contracts\ArchiveExtractorInterface;
use LeagueConfig\LgeFileParser;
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

    public function testSweepsOlderNextSeasonSiblingIntoTargetFolder(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'chosen');
        $sibling = $this->writeSave('backups/25-26/older-new-season.zip', 'older');
        touch($source, 2000);
        touch($sibling, 1000);

        $moved = $this->relocate($source, [
            self::NAME => self::lgeFor(2027),
            'older-new-season.zip' => self::lgeFor(2027),
        ]);

        self::assertSame($this->tmp . '/backups/26-27/' . self::NAME, $moved);
        self::assertFileExists($this->tmp . '/backups/26-27/' . self::NAME);
        self::assertFileExists($this->tmp . '/backups/26-27/older-new-season.zip');
        self::assertFileDoesNotExist($source);
        self::assertFileDoesNotExist($sibling);
    }

    public function testSweepsCurrentFolderWhenChosenSaveIsInTargetFolder(): void
    {
        $source = $this->writeSave('backups/26-27/' . self::NAME, 'chosen');
        $sibling = $this->writeSave('backups/25-26/older-new-season.zip', 'older');
        touch($source, 2000);
        touch($sibling, 1000);

        $moved = $this->relocate($source, ['older-new-season.zip' => self::lgeFor(2027)]);

        self::assertNull($moved);
        self::assertFileExists($this->tmp . '/backups/26-27/older-new-season.zip');
        self::assertFileDoesNotExist($sibling);
        self::assertFileExists($source);
    }

    public function testLeavesPriorSeasonSaveInCurrentFolder(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'chosen');
        $finals = $this->writeSave('backups/25-26/IBL5-2026-Finals.zip', 'finals');
        touch($source, 2000);
        touch($finals, 1000);

        $this->relocate($source, [
            self::NAME => self::lgeFor(2027),
            'IBL5-2026-Finals.zip' => self::lgeFor(2026),
        ]);

        self::assertFileExists($finals);
        self::assertFileDoesNotExist($this->tmp . '/backups/26-27/IBL5-2026-Finals.zip');
    }

    public function testLeavesSaveTwoSeasonsAheadInPlace(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'chosen');
        $ahead = $this->writeSave('backups/25-26/far-ahead.zip', 'ahead');
        touch($source, 2000);
        touch($ahead, 1000);

        $this->relocate($source, ['far-ahead.zip' => self::lgeFor(2028)]);

        self::assertFileExists($ahead);
        self::assertFileDoesNotExist($this->tmp . '/backups/26-27/far-ahead.zip');
    }

    public function testLeavesSaveWithoutLgeInPlace(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'chosen');
        $noLge = $this->writeSave('backups/25-26/no-lge.zip', 'x');
        touch($source, 2000);
        touch($noLge, 1000);

        $this->relocate($source);

        self::assertFileExists($noLge);
        self::assertFileDoesNotExist($this->tmp . '/backups/26-27/no-lge.zip');
    }

    public function testSweepsEveryNextSeasonSibling(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'chosen');
        $first = $this->writeSave('backups/25-26/a-new-season.zip', 'a');
        $second = $this->writeSave('backups/25-26/b-new-season.zip', 'b');
        touch($source, 2000);
        touch($first, 1000);
        touch($second, 1000);

        $this->relocate($source, [
            'a-new-season.zip' => self::lgeFor(2027),
            'b-new-season.zip' => self::lgeFor(2027),
        ]);

        self::assertFileExists($this->tmp . '/backups/26-27/a-new-season.zip');
        self::assertFileExists($this->tmp . '/backups/26-27/b-new-season.zip');
        self::assertFileDoesNotExist($first);
        self::assertFileDoesNotExist($second);
    }

    /**
     * A save with no .lge sorts first, so the scan must keep going past it.
     */
    public function testSweepsSiblingListedAfterSaveWithoutLge(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'chosen');
        $noLge = $this->writeSave('backups/25-26/a-no-lge.zip', 'x');
        $sibling = $this->writeSave('backups/25-26/b-new-season.zip', 'b');
        touch($source, 2000);
        touch($noLge, 1000);
        touch($sibling, 1000);

        $this->relocate($source, ['b-new-season.zip' => self::lgeFor(2027)]);

        self::assertFileExists($noLge);
        self::assertFileExists($this->tmp . '/backups/26-27/b-new-season.zip');
        self::assertFileDoesNotExist($sibling);
    }

    public function testSiblingCollisionMovesNothing(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'chosen');
        $sibling = $this->writeSave('backups/25-26/older-new-season.zip', 'older');
        $this->writeSave('backups/26-27/older-new-season.zip', 'already-there');
        touch($source, 2000);
        touch($sibling, 1000);

        try {
            $this->relocate($source, ['older-new-season.zip' => self::lgeFor(2027)]);
            self::fail('expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('already holds older-new-season.zip', $e->getMessage());
        }
        self::assertFileExists($source);
        self::assertFileExists($sibling);
        self::assertFileDoesNotExist($this->tmp . '/backups/26-27/' . self::NAME);
    }

    public function testThrowsWhenSiblingIsNewerThanChosenSave(): void
    {
        $source = $this->writeSave('backups/26-27/' . self::NAME, 'chosen');
        $sibling = $this->writeSave('backups/25-26/newer.zip', 'newer');
        touch($source, 1000);
        touch($sibling, 2000);

        try {
            $this->relocate($source, ['newer.zip' => self::lgeFor(2027)]);
            self::fail('expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('is newer than rollover save', $e->getMessage());
        }
        self::assertFileExists($sibling);
    }

    public function testMovesSiblingWithSameModifiedTimeAsChosen(): void
    {
        $source = $this->writeSave('backups/26-27/' . self::NAME, 'chosen');
        $sibling = $this->writeSave('backups/25-26/tie.zip', 'tie');
        touch($source, 1500);
        touch($sibling, 1500);

        $this->relocate($source, ['tie.zip' => self::lgeFor(2027)]);

        self::assertFileExists($this->tmp . '/backups/26-27/tie.zip');
        self::assertFileDoesNotExist($sibling);
    }

    public function testIgnoresNonAdvanceDecision(): void
    {
        $source = $this->writeSave('backups/25-26/' . self::NAME, 'save-bytes');
        $relocator = new SeasonRolloverArchiveRelocator($this->tmp, $this->extractor([]), 'IBL5');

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
        $relocator = new SeasonRolloverArchiveRelocator($this->tmp, $this->extractor([]), 'IBL5');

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

    /**
     * @param array<string, string> $lgeByName basename => .lge bytes
     */
    private function relocate(string $source, array $lgeByName = []): ?string
    {
        return (new SeasonRolloverArchiveRelocator($this->tmp, $this->extractor($lgeByName), 'IBL5'))->relocate(
            SeasonRolloverDecisionResult::advance(2027, 'Preseason', 'r')->withArchive($source),
        );
    }

    /** @param array<string, string> $lgeByName basename => .lge bytes; an unlisted save has no .lge */
    private function extractor(array $lgeByName): ArchiveExtractorInterface
    {
        $stub = self::createStub(ArchiveExtractorInterface::class);
        $stub->method('extractToString')->willReturnCallback(
            static fn (string $path, string $file): string|false => $lgeByName[basename($path)] ?? false,
        );

        return $stub;
    }

    private static function lgeFor(int $endingYear): string
    {
        return str_pad('', LgeFileParser::SEASON_INFO_OFFSET) . ($endingYear - 1) . '   1' . '  ' . '16';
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
