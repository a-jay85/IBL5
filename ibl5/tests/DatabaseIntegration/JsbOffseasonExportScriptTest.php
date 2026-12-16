<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use JsbParser\TrnFileParser;
use LeagueConfig\LgeFileWriter;
use PHPUnit\Framework\Attributes\Group;
use PHPUnit\Framework\Attributes\PreserveGlobalState;
use PHPUnit\Framework\Attributes\RunInSeparateProcess;
use PlrParser\PlrFileWriter;
use PlrParser\PlrOffseasonContractPolicy;
use Season\Season;
use Security\CsrfGuard;
use Tests\PlrParser\JsbExportFixtures;

/**
 * Presses "Run Offseason Export" on the real scripts/jsbExport.php and checks which files it writes.
 *
 * The script is copied into a sandbox tree, so it reads and writes IBL5.* there and never in the
 * site root. The sandbox mainfile.php hands it this test's connection, so it sees the rows inserted
 * here before they roll back. Each test has its own process because is_user() and is_admin() are
 * global functions that cache their first answer.
 */
#[Group('database')]
final class JsbOffseasonExportScriptTest extends DatabaseTestCase
{
    private const PID = 900001;
    private const OLD_TEAM = 1;
    private const NEW_TEAM = 2;

    private string $sandbox = '';

    protected function setUp(): void
    {
        parent::setUp();

        $this->sandbox = sys_get_temp_dir() . '/jsb_offseason_export_' . bin2hex(random_bytes(6));
        self::assertTrue(mkdir($this->sandbox . '/scripts', 0700, true));
        self::assertTrue(copy(dirname(__DIR__, 2) . '/scripts/jsbExport.php', $this->sandbox . '/scripts/jsbExport.php'));
        self::assertNotFalse(file_put_contents(
            $this->sandbox . '/mainfile.php',
            '<?php require_once ' . var_export(dirname(__DIR__, 2) . '/classes/Bootstrap/LegacyFunctions.php', true) . ';',
        ));

        $this->seedSeason();
    }

    protected function tearDown(): void
    {
        if ($this->sandbox !== '') {
            foreach (['scripts/jsbExport.php', 'mainfile.php', ...$this->sandboxJsbFiles()] as $file) {
                if (is_file($this->sandbox . '/' . $file)) {
                    unlink($this->sandbox . '/' . $file);
                }
            }
            rmdir($this->sandbox . '/scripts');
            rmdir($this->sandbox);
        }

        parent::tearDown();
    }

    #[RunInSeparateProcess]
    #[PreserveGlobalState(false)]
    public function testSaveFromBeforeEndSeasonStopsAndWritesNoFile(): void
    {
        $this->writeSources(self::lge('1'));

        $html = $this->pressOffseasonExport();

        self::assertStringContainsString('ERROR: JSB has not ended the season in this save.', $html);
        self::assertStringContainsString('This run wrote no files.', $html);
        self::assertSame(['IBL5.lge', 'IBL5.plr', 'IBL5.trn'], $this->sandboxJsbFiles());
    }

    /**
     * Same inputs as the stop test apart from the two .lge phase bytes, so it also proves
     * that the stop test had a .plr and a .trn ready to write.
     */
    #[RunInSeparateProcess]
    #[PreserveGlobalState(false)]
    public function testEndedSaveWritesAllThreeFilesAndMarksTheLgePreCamp(): void
    {
        $this->writeSources(self::lge('3'));

        $html = $this->pressOffseasonExport();

        self::assertStringNotContainsString('ERROR', $html);
        self::assertSame(
            ['IBL5.lge', 'IBL5.plr', 'IBL5.trn', 'IBL5_export.lge', 'IBL5_export.plr', 'IBL5_export.trn'],
            $this->sandboxJsbFiles(),
        );
        self::assertSame(self::OLD_TEAM, $this->teamInPlr('IBL5.plr'));
        self::assertSame(self::NEW_TEAM, $this->teamInPlr('IBL5_export.plr'));
        self::assertSame(TrnFileParser::FILE_SIZE, strlen($this->read('IBL5_export.trn')));

        $marked = $this->read('IBL5_export.lge');
        self::assertSame(LgeFileWriter::markPreCamp(self::lge('3')), $marked);
        self::assertSame(['7', '7'], [$marked[12002], $marked[12004]]);
    }

    /**
     * Submit the confirm form as a logged-in admin and return the result page.
     */
    private function pressOffseasonExport(): string
    {
        $GLOBALS['authService'] = new class () {
            public function isAuthenticated(): bool
            {
                return true;
            }

            public function isAdmin(): bool
            {
                return true;
            }
        };
        $_POST = [
            'confirmed' => '1',
            'mode' => 'offseason',
            '_csrf_token' => CsrfGuard::generateRawToken('jsb_export'),
        ];

        return (static function (string $script, \mysqli $mysqli_db): string {
            ob_start();
            try {
                require $script;
            } finally {
                $html = (string) ob_get_clean();
            }

            return $html;
        })($this->sandbox . '/scripts/jsbExport.php', $this->db);
    }

    /**
     * One player the site traded from team 1 to team 2, and the rosters from the Free Agency phase
     * change. The .plr export stops without those rosters.
     *
     * The test bootstrap aliases Season\Season to a mock with a fixed year and last sim date. The
     * export repository reads the year from ibl_settings, so this sets the two to the same year.
     */
    private function seedSeason(): void
    {
        $endingYear = (new Season($this->db))->endingYear;
        $stmt = $this->db->prepare("UPDATE ibl_settings SET setting_value = ? WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'");
        self::assertNotFalse($stmt);
        $yearSetting = (string) $endingYear;
        $stmt->bind_param('s', $yearSetting);
        self::assertTrue($stmt->execute());
        $stmt->close();

        $this->insertTestPlayer(self::PID, 'Export Script Player', ['teamid' => self::NEW_TEAM]);
        $this->insertRow('ibl_plr_snapshots', [
            'pid' => self::PID,
            'name' => 'Export Script Player',
            'season_year' => $endingYear,
            'snapshot_phase' => PlrOffseasonContractPolicy::PRE_FA_SNAPSHOT_PHASE,
            'source_archive' => 'test',
            'teamid' => self::OLD_TEAM,
            'ordinal' => 1,
        ]);
    }

    private function writeSources(string $lge): void
    {
        $sources = [
            'IBL5.plr' => JsbExportFixtures::content(32, [
                1 => ['pid' => self::PID, 'teamid' => self::OLD_TEAM, 'name' => 'Export Script Player'],
            ]),
            'IBL5.trn' => str_pad('0', TrnFileParser::FILE_SIZE),
            'IBL5.lge' => $lge,
        ];
        foreach ($sources as $name => $bytes) {
            self::assertSame(strlen($bytes), file_put_contents($this->sandbox . '/' . $name, $bytes));
        }
    }

    /**
     * The tracked IBL5.lge with both phase bytes set: '1' is a save from before End Season,
     * '3' is a save after it.
     */
    private static function lge(string $phase): string
    {
        $bytes = file_get_contents(dirname(__DIR__, 2) . '/IBL5.lge');
        self::assertIsString($bytes);
        $bytes = substr_replace($bytes, '1993', 3992, 4);
        $bytes[10432] = '0';
        $bytes[10482] = '0';
        $bytes[12002] = $phase;
        $bytes[12004] = $phase;

        return $bytes;
    }

    /**
     * @return list<string>
     */
    private function sandboxJsbFiles(): array
    {
        $paths = glob($this->sandbox . '/IBL5*');
        self::assertIsArray($paths);

        return array_map(basename(...), $paths);
    }

    private function read(string $name): string
    {
        $bytes = file_get_contents($this->sandbox . '/' . $name);
        self::assertIsString($bytes);

        return $bytes;
    }

    private function teamInPlr(string $name): int
    {
        $lines = PlrFileWriter::splitIntoLines($this->read($name));
        $lineIndex = array_search(self::PID, PlrFileWriter::indexPlayerRecords($lines), true);
        self::assertIsInt($lineIndex);

        return PlrFileWriter::readField($lines[$lineIndex], 'teamid');
    }
}
