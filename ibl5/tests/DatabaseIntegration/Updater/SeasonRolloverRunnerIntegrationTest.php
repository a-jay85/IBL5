<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Updater;

use BulkImport\ArchiveExtractor;
use BulkImport\BackupArchiveLocator;
use LeagueControlPanel\LeagueControlPanelRepository;
use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Trading\BuyoutLedgerRepository;
use Updater\JsbSourceResolver;
use Updater\SeasonRollover\CashConsiderationsYearAdvancer;
use Updater\SeasonRollover\RolloverOutcome;
use Updater\SeasonRollover\SeasonRolloverApplier;
use Updater\SeasonRollover\SeasonRolloverArchiveRelocator;
use Updater\SeasonRollover\SeasonRolloverRunner;
use Updater\SeasonRollover\SeasonRolloverRunResult;
use Updater\SourceProvenance;

/**
 * Drives the real detector, applier, advancer and runner twice against real
 * ZIP archives built in a tmpDir, so the season-rollover and cash-year paths
 * are exercised end to end.
 */
#[Group('database')]
class SeasonRolloverRunnerIntegrationTest extends DatabaseTestCase
{
    use RolloverArchiveFixtures;

    private const MARKER_KEY = 'Cash Considerations Last Advanced Year';

    protected function setUp(): void
    {
        parent::setUp();

        // DatabaseTestCase::tearDown() rolls the transaction back, restoring these rows.
        $this->db->query(
            "UPDATE `ibl_settings` SET setting_value = '2026'"
            . " WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'"
        );
        $this->db->query(
            "UPDATE `ibl_settings` SET setting_value = 'Free Agency'"
            . " WHERE setting_key = 'Current Season Phase' AND league = 'ibl'"
        );

        $this->createRolloverTmpDir();
    }

    protected function tearDown(): void
    {
        $this->db->query("DELETE FROM `ibl_cash_considerations` WHERE label LIKE 'CY-ROLLOVER-TEST-%'");
        $this->removeRolloverTmpDir();
        parent::tearDown();
    }

    // ==================== Tests ====================

    public function testFirstRunAdvancesSeasonAndCashYears(): void
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        $this->stageNextSeasonArchive();

        $result = $this->runOnce();

        self::assertTrue($result->rolledOver());
        self::assertGreaterThanOrEqual(2, $result->cashRowsAdvanced);
        self::assertSame('2027', $this->readSetting('Current Season Ending Year'));
        self::assertSame('2027', $this->readMarker());
        self::assertSame(2, $this->readCy('CY-ROLLOVER-TEST-A'));
        self::assertSame(4, $this->readCy('CY-ROLLOVER-TEST-B'));
    }

    public function testSecondRunWithSameArchiveIsNoOp(): void
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        $this->stageNextSeasonArchive();

        $this->runOnce();
        $second = $this->runOnce();

        self::assertFalse($second->rolledOver());
        self::assertNull($second->cashRowsAdvanced);
        self::assertFalse($second->decision->shouldWrite());
        self::assertSame('2027', $this->readSetting('Current Season Ending Year'));
        self::assertSame('2027', $this->readMarker());
        self::assertSame(2, $this->readCy('CY-ROLLOVER-TEST-A'));
        self::assertSame(4, $this->readCy('CY-ROLLOVER-TEST-B'));
    }

    /**
     * Resetting only the season year makes the detector advance again, but the
     * marker guard in CashConsiderationsYearAdvancer::advance() keeps cy from
     * moving a second time.
     */
    public function testRerunAfterSeasonResetDoesNotDoubleAdvanceCash(): void
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        $this->stageNextSeasonArchive();

        $this->runOnce();

        // Reset only the season year; the cash marker stays at 2027.
        $this->db->query(
            "UPDATE `ibl_settings` SET setting_value = '2026'"
            . " WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'"
        );

        $second = $this->runOnce();

        self::assertTrue($second->rolledOver());
        self::assertSame(0, $second->cashRowsAdvanced);
        self::assertSame(2, $this->readCy('CY-ROLLOVER-TEST-A'));
        self::assertSame(4, $this->readCy('CY-ROLLOVER-TEST-B'));
        self::assertSame('2027', $this->readMarker());
        self::assertSame('2027', $this->readSetting('Current Season Ending Year'));
    }

    public function testPlayoffsPhaseRefusesRolloverAndChangesNothing(): void
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        $this->stageNextSeasonArchive();
        $this->db->query(
            "UPDATE `ibl_settings` SET setting_value = 'Playoffs'"
            . " WHERE setting_key = 'Current Season Phase' AND league = 'ibl'"
        );

        $result = $this->runOnce();

        self::assertSame(RolloverOutcome::Refused, $result->decision->outcome);
        self::assertFalse($result->rolledOver());
        self::assertNull($result->cashRowsAdvanced);
        self::assertSame('2026', $this->readSetting('Current Season Ending Year'));
        self::assertSame('Playoffs', $this->readSetting('Current Season Phase'));
        self::assertSame('2026', $this->readMarker());
        self::assertSame(1, $this->readCy('CY-ROLLOVER-TEST-A'));
        self::assertSame(3, $this->readCy('CY-ROLLOVER-TEST-B'));
    }

    public function testRunWithoutNextSeasonArchiveChangesNothing(): void
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        $this->makeBackupDirs(['25-26']);
        $this->createArchive('25-26', '25-26_04_reg-sim', 2025);

        $result = $this->runOnce();

        self::assertFalse($result->rolledOver());
        self::assertNull($result->cashRowsAdvanced);
        self::assertSame('2026', $this->readSetting('Current Season Ending Year'));
        self::assertSame('2026', $this->readMarker());
        self::assertSame(1, $this->readCy('CY-ROLLOVER-TEST-A'));
        self::assertSame(3, $this->readCy('CY-ROLLOVER-TEST-B'));
    }

    public function testRunLeavesOlympicsSettingsUntouched(): void
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        // Guarantee both Olympics rows exist so the comparison is never null-vs-null.
        foreach (['Current Season Ending Year', self::MARKER_KEY] as $key) {
            $stmt = $this->db->prepare(
                "INSERT INTO `ibl_settings` (setting_key, setting_value, league) VALUES (?, '2003', 'olympics')"
                . " ON DUPLICATE KEY UPDATE setting_value = '2003'"
            );
            self::assertNotFalse($stmt, 'Failed to prepare Olympics seed: ' . $this->db->error);
            $stmt->bind_param('s', $key);
            $stmt->execute();
            $stmt->close();
        }

        $seasonBefore = $this->readLeagueSetting('Current Season Ending Year', 'olympics');
        $markerBefore = $this->readLeagueSetting(self::MARKER_KEY, 'olympics');
        self::assertSame('2003', $seasonBefore);
        self::assertSame('2003', $markerBefore);

        $this->stageNextSeasonArchive();
        $this->runOnce();

        self::assertSame($seasonBefore, $this->readLeagueSetting('Current Season Ending Year', 'olympics'));
        self::assertSame($markerBefore, $this->readLeagueSetting(self::MARKER_KEY, 'olympics'));
        self::assertSame('2027', $this->readSetting('Current Season Ending Year'));
    }

    public function testMissingMarkerLeavesSeasonYearUnchanged(): void
    {
        $this->seedLedgerRows();
        $this->stageNextSeasonArchive();
        // Transaction rollback restores the deleted marker row.
        $this->db->query(
            "DELETE FROM `ibl_settings`"
            . " WHERE setting_key = 'Cash Considerations Last Advanced Year' AND league = 'ibl'"
        );

        try {
            $this->runOnce();
            self::fail('expected RuntimeException');
        } catch (\RuntimeException) {
            self::assertSame('2026', $this->readSetting('Current Season Ending Year'));
            self::assertSame(1, $this->readCy('CY-ROLLOVER-TEST-A'));
            self::assertSame(3, $this->readCy('CY-ROLLOVER-TEST-B'));
        }
    }

    public function testRetryAfterBadMarkerAdvancesCashExactlyOnce(): void
    {
        $this->seedLedgerRows();
        $this->stageNextSeasonArchive();
        $this->setMarker('not-a-year');

        try {
            $this->runOnce();
            self::fail('expected RuntimeException');
        } catch (\RuntimeException) {
            $this->setMarker('2026');
        }

        $retry = $this->runOnce();

        self::assertTrue($retry->rolledOver());
        self::assertGreaterThanOrEqual(2, $retry->cashRowsAdvanced);
        self::assertSame('2027', $this->readSetting('Current Season Ending Year'));
        self::assertSame('2027', $this->readMarker());
        self::assertSame(2, $this->readCy('CY-ROLLOVER-TEST-A'));
        self::assertSame(4, $this->readCy('CY-ROLLOVER-TEST-B'));
    }

    public function testCurrentFolderSaveMovesIntoNewSeasonFolderAndResolverReadsIt(): void
    {
        [$priorSave, $trigger] = $this->stageCurrentFolderRollover();
        file_put_contents($this->tmpDir . '/IBL5.lge', $this->buildLgeBuffer(2020));

        $result = $this->runOnce();

        self::assertTrue($result->rolledOver());
        self::assertFileExists($this->tmpDir . '/backups/26-27/IBL5-2026-Preseason.zip');
        self::assertFileDoesNotExist($trigger);
        self::assertFileExists($priorSave);

        $extractor = new ArchiveExtractor();
        $resolver = new JsbSourceResolver(
            new BackupArchiveLocator($extractor),
            $extractor,
            $this->tmpDir . '/backups/26-27',
            $this->tmpDir,
            'IBL5',
        );
        self::assertNotNull($resolver->getContents('lge'));
        $source = $resolver->describeLastSource();
        self::assertNotNull($source);
        self::assertSame(SourceProvenance::KIND_ARCHIVE, $source->kind);
        self::assertSame('IBL5-2026-Preseason.zip', $source->name);
    }

    public function testRolloverMovesOlderNextSeasonSaveAndResolverReadsPriorSave(): void
    {
        [$priorSave, $trigger] = $this->stageCurrentFolderRollover();
        $older = $this->stageCurrentSeasonArchive('older-new-season', 2026, time() - 5400);
        file_put_contents($this->tmpDir . '/IBL5.lge', $this->buildLgeBuffer(2020));

        $result = $this->runOnce();

        self::assertTrue($result->rolledOver());
        self::assertFileExists($this->tmpDir . '/backups/26-27/IBL5-2026-Preseason.zip');
        self::assertFileExists($this->tmpDir . '/backups/26-27/older-new-season.zip');
        self::assertFileDoesNotExist($trigger);
        self::assertFileDoesNotExist($older);
        self::assertFileExists($priorSave);

        $locator = new BackupArchiveLocator(new ArchiveExtractor());
        self::assertSame($priorSave, $locator->findLatestArchive($this->tmpDir . '/backups/25-26'));
    }

    public function testNewerCurrentFolderSiblingBlocksRolloverAndMovesNothing(): void
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        $this->stageNextSeasonArchive();
        $chosen = $this->tmpDir . '/backups/26-27/26-27_01_preseason.zip';
        touch($chosen, time() - 7200);
        $sibling = $this->stageCurrentSeasonArchive('newer-sibling', 2026, time());

        try {
            $this->runOnce();
            self::fail('expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('is newer than rollover save', $e->getMessage());
        }
        self::assertSame('2026', $this->readSetting('Current Season Ending Year'));
        self::assertFileExists($chosen);
        self::assertFileExists($sibling);
    }

    public function testPriorSeasonFolderLatestSaveIsItsOwnAfterRollover(): void
    {
        [$priorSave] = $this->stageCurrentFolderRollover();

        $this->runOnce();

        $locator = new BackupArchiveLocator(new ArchiveExtractor());
        self::assertSame($priorSave, $locator->findLatestArchive($this->tmpDir . '/backups/25-26'));
    }

    public function testSecondRunAfterCurrentFolderRolloverDoesNotRollAgain(): void
    {
        $this->stageCurrentFolderRollover();

        self::assertTrue($this->runOnce()->rolledOver());
        $second = $this->runOnce();

        self::assertFalse($second->rolledOver());
        self::assertSame('2027', $this->readSetting('Current Season Ending Year'));
        self::assertFileExists($this->tmpDir . '/backups/26-27/IBL5-2026-Preseason.zip');
    }

    public function testCashFailureAfterMoveRetriesFromNewSeasonFolder(): void
    {
        $this->stageCurrentFolderRollover();
        $this->setMarker('not-a-year');
        $moved = $this->tmpDir . '/backups/26-27/IBL5-2026-Preseason.zip';

        try {
            $this->runOnce();
            self::fail('expected RuntimeException');
        } catch (\RuntimeException) {
            self::assertFileExists($moved);
            self::assertSame('2026', $this->readSetting('Current Season Ending Year'));
            $this->setMarker('2026');
        }

        $retry = $this->runOnce();

        self::assertTrue($retry->rolledOver());
        self::assertSame('2027', $this->readSetting('Current Season Ending Year'));
        self::assertFileExists($moved);
    }

    public function testBlockedMoveThrowsAndLeavesSeasonUnwritten(): void
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        $this->setSitePhase('Preseason');
        $this->makeBackupDirs(['25-26']);
        $trigger = $this->stageCurrentSeasonArchive('IBL5-2026-Preseason', 2026, time() - 3600);
        file_put_contents($this->tmpDir . '/backups/26-27', 'x');

        try {
            $this->runOnce();
            self::fail('expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertStringContainsString('is not a folder', $e->getMessage());
        }
        self::assertSame('2026', $this->readSetting('Current Season Ending Year'));
        self::assertSame('2026', $this->readMarker());
        self::assertSame(1, $this->readCy('CY-ROLLOVER-TEST-A'));
        self::assertSame(3, $this->readCy('CY-ROLLOVER-TEST-B'));
        self::assertFileExists($trigger);
    }

    public function testNoRolloverRunLeavesCurrentFolderSaveInPlace(): void
    {
        $this->setMarker('2026');
        $this->setSitePhase('Preseason');
        $this->makeBackupDirs(['25-26']);
        $save = $this->stageCurrentSeasonArchive('IBL5-2025-Preseason', 2025, time() - 3600);

        $result = $this->runOnce();

        self::assertFalse($result->rolledOver());
        self::assertDirectoryDoesNotExist($this->tmpDir . '/backups/26-27');
        self::assertFileExists($save);
    }

    public function testRefusedRunLeavesCurrentFolderSaveInPlace(): void
    {
        $this->setMarker('2026');
        $this->setSitePhase('Playoffs');
        $this->makeBackupDirs(['25-26']);
        $save = $this->stageCurrentSeasonArchive('IBL5-2026-Preseason', 2026, time() - 3600);

        $result = $this->runOnce();

        self::assertSame(RolloverOutcome::Refused, $result->decision->outcome);
        self::assertDirectoryDoesNotExist($this->tmpDir . '/backups/26-27');
        self::assertFileExists($save);
    }

    public function testRunAfterFailedPhaseWriteDetectsAdvanceAgain(): void
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        $this->stageNextSeasonArchive();

        $failingRepository = new class ($this->db) extends LeagueControlPanelRepository {
            public function setSeasonPhase(string $phase): never
            {
                throw new \RuntimeException('forced phase write failure');
            }
        };
        $failingRunner = new SeasonRolloverRunner(
            $this->buildDetector(),
            new SeasonRolloverApplier($failingRepository),
            new CashConsiderationsYearAdvancer(
                new BuyoutLedgerRepository($this->db),
                new LeagueControlPanelRepository($this->db, null),
            ),
            new SeasonRolloverArchiveRelocator($this->tmpDir, new ArchiveExtractor(), 'IBL5'),
        );

        try {
            $failingRunner->run(2025, 2026, 'Free Agency');
            self::fail('expected RuntimeException');
        } catch (\RuntimeException $e) {
            self::assertSame('forced phase write failure', $e->getMessage());
        }

        $retry = $this->runOnce();

        self::assertTrue($retry->rolledOver());
        self::assertSame('2027', $this->readSetting('Current Season Ending Year'));
        self::assertSame('Preseason', $this->readSetting('Current Season Phase'));
        self::assertSame(2, $this->readCy('CY-ROLLOVER-TEST-A'));
        self::assertSame(4, $this->readCy('CY-ROLLOVER-TEST-B'));
    }

    // ==================== Helpers ====================

    private function seedLedgerRows(): void
    {
        $this->insertRow('ibl_cash_considerations', [
            'teamid' => 1,
            'type' => 'cash',
            'label' => 'CY-ROLLOVER-TEST-A',
            'cy' => 1,
            'cyt' => 3,
            'salary_yr1' => 0,
            'salary_yr2' => 0,
            'salary_yr3' => 0,
            'salary_yr4' => 0,
            'salary_yr5' => 0,
            'salary_yr6' => 0,
        ]);
        $this->insertRow('ibl_cash_considerations', [
            'teamid' => 1,
            'type' => 'cash',
            'label' => 'CY-ROLLOVER-TEST-B',
            'cy' => 3,
            'cyt' => 6,
            'salary_yr1' => 0,
            'salary_yr2' => 0,
            'salary_yr3' => 0,
            'salary_yr4' => 0,
            'salary_yr5' => 0,
            'salary_yr6' => 0,
        ]);
    }

    private function buildRunner(): SeasonRolloverRunner
    {
        return new SeasonRolloverRunner(
            $this->buildDetector(),
            new SeasonRolloverApplier(new LeagueControlPanelRepository($this->db, null)),
            new CashConsiderationsYearAdvancer(
                new BuyoutLedgerRepository($this->db),
                new LeagueControlPanelRepository($this->db, null),
            ),
            new SeasonRolloverArchiveRelocator($this->tmpDir, new ArchiveExtractor(), 'IBL5'),
        );
    }

    /**
     * Mirrors the script, which rebuilds Season from the DB on each run.
     */
    private function runOnce(): SeasonRolloverRunResult
    {
        $ending = (int) $this->readSetting('Current Season Ending Year');

        $phase = $this->readSetting('Current Season Phase');

        return $this->buildRunner()->run($ending - 1, $ending, (string) $phase);
    }

    private function stageNextSeasonArchive(): void
    {
        $this->makeBackupDirs(['25-26', '26-27']);
        $this->createArchive('25-26', '25-26_04_reg-sim', 2025);
        $this->createArchive('26-27', '26-27_01_preseason', 2026);
    }

    /**
     * Sets the site to Preseason and puts last season's end-of-season save plus a
     * newer next-season save in backups/25-26/.
     *
     * @return array{string, string} prior-season save path, triggering save path
     */
    private function stageCurrentFolderRollover(): array
    {
        $this->seedLedgerRows();
        $this->setMarker('2026');
        $this->setSitePhase('Preseason');
        $this->makeBackupDirs(['25-26']);

        return [
            $this->stageCurrentSeasonArchive('IBL5-2025-EndOfSeason', 2025, time() - 7200),
            $this->stageCurrentSeasonArchive('IBL5-2026-Preseason', 2026, time() - 3600),
        ];
    }

    private function stageCurrentSeasonArchive(string $name, int $beginYear, int $mtime): string
    {
        $this->createArchive('25-26', $name, $beginYear);
        $path = $this->tmpDir . '/backups/25-26/' . $name . '.zip';
        touch($path, $mtime);
        clearstatcache();

        return $path;
    }

    private function setSitePhase(string $phase): void
    {
        $stmt = $this->db->prepare(
            "UPDATE `ibl_settings` SET setting_value = ?"
            . " WHERE setting_key = 'Current Season Phase' AND league = 'ibl'"
        );
        self::assertNotFalse($stmt, 'Failed to prepare setSitePhase: ' . $this->db->error);
        $stmt->bind_param('s', $phase);
        $stmt->execute();
        $stmt->close();
    }

    private function readLeagueSetting(string $key, string $league): ?string
    {
        $stmt = $this->db->prepare(
            "SELECT setting_value FROM `ibl_settings` WHERE setting_key = ? AND league = ?"
        );
        self::assertNotFalse($stmt, 'Failed to prepare readLeagueSetting: ' . $this->db->error);
        $stmt->bind_param('ss', $key, $league);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        return is_array($row) ? (string) $row['setting_value'] : null;
    }

    private function setMarker(string $year): void
    {
        $stmt = $this->db->prepare(
            "UPDATE `ibl_settings` SET setting_value = ?"
            . " WHERE setting_key = 'Cash Considerations Last Advanced Year' AND league = 'ibl'"
        );
        self::assertNotFalse($stmt, 'Failed to prepare setMarker: ' . $this->db->error);
        $stmt->bind_param('s', $year);
        $stmt->execute();
        $stmt->close();
    }

    private function readMarker(): ?string
    {
        $stmt = $this->db->prepare(
            "SELECT setting_value FROM `ibl_settings`"
            . " WHERE setting_key = 'Cash Considerations Last Advanced Year' AND league = 'ibl'"
        );
        self::assertNotFalse($stmt, 'Failed to prepare readMarker: ' . $this->db->error);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        return is_array($row) ? (string) $row['setting_value'] : null;
    }

    private function readCy(string $label): int
    {
        $stmt = $this->db->prepare(
            "SELECT cy FROM `ibl_cash_considerations` WHERE label = ?"
        );
        self::assertNotFalse($stmt, 'Failed to prepare readCy: ' . $this->db->error);
        $stmt->bind_param('s', $label);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        return (int) ($row['cy'] ?? 0);
    }
}
