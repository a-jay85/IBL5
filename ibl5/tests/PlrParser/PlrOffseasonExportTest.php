<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\TestCase;
use PlrParser\Contracts\PlrExportRepositoryInterface;
use PlrParser\Contracts\PlrNewRowRepositoryInterface;
use PlrParser\PlrExportService;
use PlrParser\PlrFileWriter;
use PlrParser\PlrNewRowWriter;
use PlrParser\PlrTradeRelocator;
use PlrParser\PlrWriteResult;

/**
 * Offseason export end to end: FA signing relocation, new rookie rows, contract fields.
 *
 * Fixture: team 2 and team 4 blocks are empty. Ordinals 961-969 hold released players, and
 * ordinal 970 holds FA pid 500, whom the database has signed to team 4. Rookie 3001 belongs
 * to team 2. Undrafted rookie 3002 has tid 0.
 *
 * @phpstan-import-type RookieCandidate from PlrNewRowRepositoryInterface
 * @phpstan-type DbPlayer array{pid: int, name: string, teamid: int, bird: int, cy: int, cyt: int, salary_yr1: int, salary_yr2: int, salary_yr3: int, salary_yr4: int, salary_yr5: int, salary_yr6: int, fa_signing_flag: int, exp: int, draftround: int, draftpickno: int, ordinal: int, droptime: int}
 * @phpstan-type FilePlayer array{pid: int, teamid: int, name?: string, bytes?: array<int, string>}
 *
 * @covers \PlrParser\PlrExportService
 */
final class PlrOffseasonExportTest extends TestCase
{
    private const FA_ORDINAL = 970;
    /** First snapshot of the season: 2023-07-22, before the 1700000000 drops (2023-11-14). */
    private const SEASON_START = 1_690_000_000;
    private const TEAM_2_FIRST_SLOT = 31;
    private const TEAM_4_FIRST_SLOT = 91;
    private const TEAM_5_FIRST_SLOT = 121;

    /**
     * @param array<int, FilePlayer> $extraFilePlayers ordinal => player
     * @return list<string>
     */
    private static function inputLines(array $extraFilePlayers = []): array
    {
        $players = [self::FA_ORDINAL => ['pid' => 500, 'teamid' => 0, 'name' => 'Signed Free Agent']];
        for ($ordinal = 961; $ordinal <= 969; $ordinal++) {
            $players[$ordinal] = ['pid' => 900 + $ordinal, 'teamid' => 0];
        }

        foreach ($extraFilePlayers as $ordinal => $player) {
            $players[$ordinal] = ['pid' => $player['pid'], 'teamid' => $player['teamid'], 'name' => $player['name'] ?? 'Test Player'];
        }
        $lines = JsbExportFixtures::lines(33, $players);
        // A player's "bytes" (offset => text) stand in for the contract a real file already holds.
        foreach ($extraFilePlayers as $ordinal => $player) {
            foreach ($player['bytes'] ?? [] as $offset => $text) {
                $lines[$ordinal] = substr_replace($lines[$ordinal], $text, $offset, strlen($text));
            }
        }

        return $lines;
    }

    /**
     * @param array<string, int|string|null> $overrides
     * @return RookieCandidate
     */
    public static function candidate(int $pid, int $teamid, string $name, array $overrides = []): array
    {
        $row = [
            'pid' => $pid, 'teamid' => $teamid, 'name' => $name, 'age' => 21, 'pos' => 'SG',
            'oo' => 5, 'od' => 9, 'r_drive_off' => 4, 'dd' => 9, 'po' => 3, 'pd' => 1, 'r_trans_off' => 1, 'td' => 9,
            'talent' => 3, 'skill' => 5, 'intangibles' => 5, 'draftround' => 0, 'draftpickno' => 0,
            'dc_name' => $name,
            'fga' => 50, 'fgp' => 45, 'fta' => 40, 'ftp' => 70, 'r_3ga' => 30, 'r_3gp' => 35,
            'orb' => 20, 'drb' => 30, 'ast' => 40, 'stl' => 25, 'tvr' => 30, 'blk' => 10,
            'height_in' => 77, 'weight_lb' => 200, 'peak_age' => null, 'clutch' => null,
            'consistency' => null, 'games' => null, 'avg_min' => null, 'pf' => null,
        ];
        foreach ($overrides as $key => $value) {
            $row[$key] = $value;
        }

        /** @var RookieCandidate $row */
        return $row;
    }

    /**
     * A database row for the stub repository. It has no contract unless an override sets one.
     *
     * @param array<string, int> $overrides
     * @return DbPlayer
     */
    public static function dbRow(int $pid, string $name, int $teamid, array $overrides = []): array
    {
        $row = [
            'pid' => $pid, 'name' => $name, 'teamid' => $teamid, 'bird' => 0, 'cy' => 0, 'cyt' => 0,
            'salary_yr1' => 0, 'salary_yr2' => 0, 'salary_yr3' => 0, 'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0,
            'fa_signing_flag' => 0, 'exp' => 0, 'draftround' => 0, 'draftpickno' => 0, 'ordinal' => 1, 'droptime' => 0,
        ];
        foreach ($overrides as $key => $value) {
            $row[$key] = $value;
        }

        /** @var DbPlayer $row */
        return $row;
    }

    /**
     * @param list<RookieCandidate> $extraCandidates
     * @param array<int, DbPlayer> $extraDbPlayers
     * @param array<int, array{teamid: int, ordinal: int}> $preFa
     * @param list<string> $undraftedNames draft-class players with no ibl_plr row
     * @return PlrExportRepositoryInterface&PlrNewRowRepositoryInterface
     */
    private static function stubRepository(array $extraCandidates = [], array $extraDbPlayers = [], array $preFa = [], int $seasonStart = self::SEASON_START, bool $openPicks = false, bool $classDrafted = true, int $maxPid = 0, array $undraftedNames = []): PlrExportRepositoryInterface&PlrNewRowRepositoryInterface
    {
        return new
        /**
         * @phpstan-import-type RookieCandidate from PlrNewRowRepositoryInterface
         */
        class ($extraCandidates, $extraDbPlayers, $preFa, $seasonStart, $openPicks, $classDrafted, $maxPid, $undraftedNames) implements PlrExportRepositoryInterface, PlrNewRowRepositoryInterface {
            /**
             * @param array<int, array{teamid: int, ordinal: int}> $preFa
             * @param list<RookieCandidate> $extraCandidates
             * @param array<int, array{pid: int, name: string, teamid: int, bird: int, cy: int, cyt: int, salary_yr1: int, salary_yr2: int, salary_yr3: int, salary_yr4: int, salary_yr5: int, salary_yr6: int, fa_signing_flag: int, exp: int, draftround: int, draftpickno: int, ordinal: int, droptime: int}> $extraDbPlayers
             * @param list<string> $undraftedNames
             */
            public function __construct(private readonly array $extraCandidates, private readonly array $extraDbPlayers, private readonly array $preFa, private readonly int $seasonStart, private readonly bool $openPicks, private readonly bool $classDrafted, private readonly int $maxPid, private readonly array $undraftedNames)
            {
            }

            public function hasOpenDraftPicks(): bool
            {
                return $this->openPicks;
            }

            public function hasDraftedClassPlayer(): bool
            {
                return $this->classDrafted;
            }

            public function getMaxPid(): int
            {
                return $this->maxPid;
            }

            public function getUndraftedCandidates(int $firstPid): array
            {
                $candidates = [];
                foreach ($this->undraftedNames as $position => $name) {
                    $candidates[] = PlrOffseasonExportTest::candidate($firstPid + $position, 0, $name);
                }

                return $candidates;
            }

            public function getPreFaSnapshot(): array
            {
                return $this->preFa;
            }

            public function getSeasonStartTimestamp(): int
            {
                return $this->seasonStart;
            }

            public function getAllPlayerChangeableFields(): array
            {
                // The site stores a new signing at cy 0. The offseason export advances it to 1.
                return [
                    500 => PlrOffseasonExportTest::dbRow(500, 'Signed Free Agent', 4, ['exp' => 3, 'cyt' => 2, 'fa_signing_flag' => 1, 'salary_yr1' => 100, 'salary_yr2' => 110]),
                    3001 => PlrOffseasonExportTest::dbRow(3001, 'Drafted Rookie', 2, ['cy' => 1, 'cyt' => 3, 'fa_signing_flag' => 1, 'salary_yr1' => 85, 'draftround' => 1, 'draftpickno' => 20]),
                    3002 => PlrOffseasonExportTest::dbRow(3002, 'Undrafted Rookie', 0),
                ] + $this->extraDbPlayers;
            }

            public function getAllPlayerDepthCharts(): array
            {
                return [];
            }

            public function getRookieCandidates(): array
            {
                return [
                    PlrOffseasonExportTest::candidate(3001, 2, 'Drafted Rookie'),
                    PlrOffseasonExportTest::candidate(3002, 0, 'Undrafted Rookie'),
                    ...$this->extraCandidates,
                ];
            }

            public function getPositionBodyAverages(): array
            {
                return ['ALL' => ['height_in' => 78, 'weight_lb' => 210]];
            }
        };
    }

    /**
     * @param list<RookieCandidate> $extraCandidates
     * @param array<int, FilePlayer> $extraFilePlayers ordinal => player
     * @param array<int, DbPlayer> $extraDbPlayers
     * @param array<int, array{teamid: int, ordinal: int}>|null $preFa null = every file player at its file team and ordinal
     * @param list<string> $undraftedNames
     * @return array{lines: array<int, string>, result: PlrWriteResult, output_exists: bool}
     */
    private function runExport(bool $offseason, array $extraCandidates = [], array $extraFilePlayers = [], array $extraDbPlayers = [], ?array $preFa = null, int $seasonStart = self::SEASON_START, bool $openPicks = false, bool $classDrafted = true, int $maxPid = 0, array $undraftedNames = []): array
    {
        $inputFile = tempnam(sys_get_temp_dir(), 'plr_offseason_');
        self::assertIsString($inputFile);
        $outputFile = $inputFile . '.out';
        file_put_contents($inputFile, implode("\r\n", self::inputLines($extraFilePlayers)));

        try {
            $repository = self::stubRepository($extraCandidates, $extraDbPlayers, $preFa ?? self::preFaFromFile($extraFilePlayers), $seasonStart, $openPicks, $classDrafted, $maxPid, $undraftedNames);
            $service = $offseason ? new PlrExportService($repository, $repository) : new PlrExportService($repository);
            $result = $service->exportPlrFile($inputFile, $outputFile);
            $outputExists = file_exists($outputFile);

            return [
                'lines' => $outputExists ? PlrFileWriter::splitIntoLines((string) file_get_contents($outputFile)) : [],
                'result' => $result,
                'output_exists' => $outputExists,
            ];
        } finally {
            unlink($inputFile);
            if (file_exists($outputFile)) {
                unlink($outputFile);
            }
        }
    }

    /**
     * The pre-FA snapshot as the site would hold it: every file player at its file team and ordinal.
     *
     * @param array<int, FilePlayer> $extraFilePlayers ordinal => player
     * @return array<int, array{teamid: int, ordinal: int}>
     */
    private static function preFaFromFile(array $extraFilePlayers): array
    {
        $snapshot = [500 => ['teamid' => 0, 'ordinal' => self::FA_ORDINAL]];
        for ($ordinal = 961; $ordinal <= 969; $ordinal++) {
            $snapshot[900 + $ordinal] = ['teamid' => 0, 'ordinal' => $ordinal];
        }
        foreach ($extraFilePlayers as $ordinal => $player) {
            $snapshot[$player['pid']] = ['teamid' => $player['teamid'], 'ordinal' => $ordinal];
        }

        return $snapshot;
    }

    /**
     * A new signing on team 1 that the site stores at cy 0.
     *
     * @return array{0: array<int, FilePlayer>, 1: array<int, DbPlayer>}
     */
    private static function newSigningOnTeamOne(): array
    {
        return [
            [1 => ['pid' => 600, 'teamid' => 1, 'name' => 'New Signing', 'bytes' => [290 => ' 0 1', 298 => ' 700', 330 => '1']]],
            [600 => self::dbRow(600, 'New Signing', 1, ['exp' => 3, 'cyt' => 1, 'salary_yr1' => 700, 'fa_signing_flag' => 1])],
        ];
    }

    public function testOffseasonExportByteDiff(): void
    {
        $input = self::inputLines();

        $run = $this->runExport(true);
        $output = $run['lines'];

        $changed = [];
        foreach ($output as $index => $line) {
            if ($line !== ($input[$index] ?? null)) {
                $changed[] = $index;
            }
        }

        self::assertCount(count($input), $output);
        self::assertSame(0, $run['result']->errors);
        // The line index equals the ordinal (the header sits at index 0).
        // The fixture lines hold ordinals 31, 91 and 970, so exactly these three lines change:
        // the signing leaves 970 and a new row takes it, and the two other rows are new.
        self::assertSame([self::TEAM_2_FIRST_SLOT, self::TEAM_4_FIRST_SLOT, self::FA_ORDINAL], $changed);
        self::assertSame(500, (int) substr($output[self::TEAM_4_FIRST_SLOT], 38, 6));
        self::assertSame(3001, (int) substr($output[self::TEAM_2_FIRST_SLOT], 38, 6));
        self::assertSame(3002, (int) substr($output[self::FA_ORDINAL], 38, 6));
        self::assertContains('New rookie rows written: 2', $run['result']->messages);
    }

    public function testOffseasonExportLogsNewRowOrdinals(): void
    {
        $result = $this->runExport(true)['result'];

        self::assertContains(
            ['pid' => 3001, 'name' => 'Drafted Rookie', 'changes' => [['field' => 'ordinal', 'old' => 0, 'new' => self::TEAM_2_FIRST_SLOT]]],
            $result->changeLog,
        );
    }

    public function testOffseasonExportReportsSkippedRookies(): void
    {
        $result = $this->runExport(true, [
            self::candidate(3003, 2, 'Classless Rookie', ['dc_name' => null]),
            self::candidate(3004, 34, 'Blockless Rookie'),
        ])['result'];

        self::assertContains('WARNING: pid 3003 (Classless Rookie) has no single matching ibl_draft_class row; no .plr row written', $result->messages);
        self::assertContains('WARNING: no empty slot in team 34 block for new pid 3004; row not written', $result->messages);
        self::assertContains('New rookie rows written: 2', $result->messages);
    }

    public function testOffseasonExportWritesSigningContractFields(): void
    {
        $output = $this->runExport(true)['lines'];

        $signing = $output[self::TEAM_4_FIRST_SLOT];
        self::assertSame(' 1 2', substr($signing, 290, 4));
        self::assertSame(' 100 110', substr($signing, 298, 8));
        self::assertSame(' 4 3-1', substr($signing, 331, 6));
        self::assertSame(' 4', substr($signing, 44, 2));

        $rookie = $output[self::TEAM_2_FIRST_SLOT];
        self::assertSame(' 1 3', substr($rookie, 290, 4));
        self::assertSame(' 85', substr($rookie, 299, 3));
        self::assertSame('1', substr($rookie, 330, 1));
    }

    public function testOffseasonExportWritesAdvancedContractYear(): void
    {
        [$filePlayers, $dbPlayers] = self::newSigningOnTeamOne();

        $row = $this->runExport(true, [], $filePlayers, $dbPlayers)['lines'][1];

        self::assertSame(600, (int) substr($row, 38, 6));
        self::assertSame(' 1', substr($row, 290, 2));
        self::assertSame(' 700', substr($row, 298, 4));
        self::assertSame('0', substr($row, 330, 1));
    }

    public function testStandardExportKeepsDatabaseContractYear(): void
    {
        [$filePlayers, $dbPlayers] = self::newSigningOnTeamOne();

        $row = $this->runExport(false, [], $filePlayers, $dbPlayers)['lines'][1];

        self::assertSame(600, (int) substr($row, 38, 6));
        self::assertSame(' 0', substr($row, 290, 2));
        self::assertSame('1', substr($row, 330, 1));
    }

    public function testOffseasonExportMovesExpiredVeteranToFreeAgentSlot(): void
    {
        $run = $this->runExport(
            true,
            [],
            [self::TEAM_5_FIRST_SLOT => ['pid' => 700, 'teamid' => 5, 'name' => 'Expired Veteran', 'bytes' => [288 => ' 3 2 2', 298 => ' 300 320   0   0   0   0', 330 => '1']]],
            [700 => self::dbRow(700, 'Expired Veteran', 5, ['exp' => 6, 'bird' => 3, 'cy' => 2, 'cyt' => 2, 'salary_yr1' => 300, 'salary_yr2' => 320])],
        );
        $output = $run['lines'];

        self::assertSame(0, (int) substr($output[self::TEAM_5_FIRST_SLOT], 38, 6));
        $found = null;
        foreach ($output as $index => $line) {
            if ($index >= 961 && (int) substr($line, 38, 6) === 700) {
                $found = $line;
            }
        }
        self::assertNotNull($found, 'The expired veteran must land in a free-agent slot');
        self::assertGreaterThanOrEqual(961, (int) substr($found, 0, 4));
        self::assertSame(' 5', substr($found, 44, 2));
        self::assertSame(' 3', substr($found, 288, 2));
        self::assertSame(' 0 0', substr($found, 290, 4));
        self::assertSame(str_repeat('   0', 6), substr($found, 298, 24));
        self::assertSame('0', substr($found, 330, 1));
        self::assertSame(' 5-1-1', substr($found, 331, 6));
        self::assertSame(0, $run['result']->errors);
    }

    public function testOffseasonExportWritesReleasedNewRookieInFreeAgentArea(): void
    {
        // JSB row: pid 2055 Kevin Pritchard, a04 ordinal 1265, tid 27, owner 27, team indexes -1.
        $run = $this->runExport(
            true,
            [self::candidate(3003, 4, 'Released Rookie')],
            [],
            [3003 => self::dbRow(3003, 'Released Rookie', 4, ['ordinal' => 1000, 'droptime' => 1700000000])],
        );

        $rows = array_filter($run['lines'], static fn (string $line): bool => trim(substr($line, 38, 6)) === '3003');
        self::assertCount(1, $rows);
        $row = (string) reset($rows);
        self::assertGreaterThanOrEqual(961, PlrTradeRelocator::readOrdinal($row));
        self::assertSame(4, PlrFileWriter::readField($row, 'teamid'));
        self::assertSame(1, PlrFileWriter::readField($row, 'cy'));
        self::assertSame(4, PlrFileWriter::readField($row, 'contractOwnedBy'));
        self::assertSame(-1, PlrFileWriter::readField($row, 'currentTeamIndex'));
        self::assertSame(-1, PlrFileWriter::readField($row, 'previousTeamIndex'));
    }

    public function testOffseasonExportFillsRookieScaleOnNewRookieRow(): void
    {
        $output = $this->runExport(
            true,
            [self::candidate(3005, 2, 'First Round Rookie', ['draftround' => 1, 'draftpickno' => 20])],
            [],
            [3005 => self::dbRow(3005, 'First Round Rookie', 2, ['draftround' => 1, 'draftpickno' => 20])],
        )['lines'];

        $row = $output[self::TEAM_2_FIRST_SLOT + 1];
        self::assertSame(3005, (int) substr($row, 38, 6));
        self::assertSame('  85  91  97   0   0   0', substr($row, 298, 24));
        self::assertSame(' 1 3', substr($row, 290, 4));
        self::assertSame('1', substr($row, 330, 1));
        self::assertSame(' 120', substr($row, 326, 4));
    }

    public function testStandardModeAppendsNoRows(): void
    {
        $input = self::inputLines();

        $run = $this->runExport(false);
        $output = $run['lines'];

        self::assertSame(500, (int) substr($output[self::FA_ORDINAL], 38, 6));
        self::assertSame(0, (int) substr($output[self::TEAM_2_FIRST_SLOT], 38, 6));
        self::assertSame(0, (int) substr($output[self::TEAM_4_FIRST_SLOT], 38, 6));
        self::assertSame($input[self::TEAM_2_FIRST_SLOT], $output[self::TEAM_2_FIRST_SLOT]);
        foreach ($run['result']->messages as $message) {
            self::assertStringNotContainsString('New rookie rows', $message);
        }
    }

    public function testOffseasonExportFailsClosedWithoutPreFaSnapshot(): void
    {
        $run = $this->runExport(true, [], [], [], []);

        self::assertFalse($run['output_exists']);
        self::assertSame(1, $run['result']->errors);
        self::assertSame(
            ['ERROR: Offseason export stopped: no offseason-prefa snapshot for this season.'
                . ' JSB previousTeamIndex needs the rosters from the Free Agency phase change.'],
            $run['result']->messages,
        );
    }

    public function testOffseasonExportReportsContractPolicyWarnings(): void
    {
        $dropped = [800 => self::dbRow(800, 'Dropped Player', 0, ['exp' => 4, 'ordinal' => 1000, 'droptime' => 1700000000])];

        $run = $this->runExport(true, [], [], $dropped);

        self::assertContains(
            'WARNING: pid 800 (Dropped Player) is marked released but has teamid 0; export before Set Waivers To Free Agents',
            $run['result']->messages,
        );
    }

    public function testOffseasonExportSkipsWaiverDropsFromPastSeasons(): void
    {
        $dropped = [
            801 => self::dbRow(801, 'Old Drop', 0, ['exp' => 4, 'ordinal' => 1000, 'droptime' => self::SEASON_START - 1]),
            802 => self::dbRow(802, 'New Drop', 0, ['exp' => 4, 'ordinal' => 1000, 'droptime' => self::SEASON_START]),
        ];

        $messages = implode("\n", $this->runExport(true, [], [], $dropped)['result']->messages);

        self::assertStringNotContainsString('pid 801', $messages);
        self::assertStringContainsString('WARNING: pid 802 (New Drop) is marked released', $messages);
        self::assertStringNotContainsString('no player snapshot for this season', $messages);
    }

    public function testOffseasonExportWithoutASeasonSnapshotCountsEveryDropAndWarns(): void
    {
        $dropped = [
            801 => self::dbRow(801, 'Old Drop', 0, ['exp' => 4, 'ordinal' => 1000, 'droptime' => 1]),
        ];

        $messages = $this->runExport(true, [], [], $dropped, null, 0)['result']->messages;

        self::assertContains('WARNING: no player snapshot for this season, so every waiver drop on record counts as a release.', $messages);
        self::assertStringContainsString('WARNING: pid 801 (Old Drop) is marked released', implode("\n", $messages));
    }

    /**
     * pid 600 sits at ordinal 1, new rookie 3001 at ordinal 31, and pid 610 at ordinal 121.
     * The pre-FA snapshot moves pid 610 to team 7, so his previousTeamIndex becomes 6.
     *
     * @return array{0: array<int, FilePlayer>, 1: array<int, DbPlayer>, 2: array<int, array{teamid: int, ordinal: int}>}
     */
    private static function laterPlayerOnTeamFive(): array
    {
        [$filePlayers, $dbPlayers] = self::newSigningOnTeamOne();
        $filePlayers[self::TEAM_5_FIRST_SLOT] = ['pid' => 610, 'teamid' => 5, 'name' => 'Team Five Vet'];
        $dbPlayers[610] = self::dbRow(610, 'Team Five Vet', 5, ['exp' => 3, 'cy' => 1, 'cyt' => 2, 'salary_yr1' => 100, 'salary_yr2' => 110]);
        $preFa = self::preFaFromFile($filePlayers);
        $preFa[610] = ['teamid' => 7, 'ordinal' => 190];

        return [$filePlayers, $dbPlayers, $preFa];
    }

    /**
     * @return list<array{field: string, old: int, new: int}>
     */
    private static function previousTeamChanges(PlrWriteResult $result, int $pid): array
    {
        $found = [];
        foreach ($result->changeLog as $entry) {
            foreach ($entry['changes'] as $change) {
                if ($entry['pid'] === $pid && $change['field'] === 'previousTeamIndex') {
                    $found[] = $change;
                }
            }
        }

        return $found;
    }

    public function testOffseasonExportWritesPreviousTeamAfterUnchangedAndNewRows(): void
    {
        [$filePlayers, $dbPlayers, $preFa] = self::laterPlayerOnTeamFive();
        $input = self::inputLines($filePlayers);
        // pid 600's snapshot team 1 gives index 0, which the file already holds.
        self::assertSame(' 0', substr($input[1], 335, 2));

        $run = $this->runExport(true, [], $filePlayers, $dbPlayers, $preFa);

        self::assertSame(' 6', substr($run['lines'][self::TEAM_5_FIRST_SLOT], 335, 2));
        self::assertSame([['field' => 'previousTeamIndex', 'old' => 4, 'new' => 6]], self::previousTeamChanges($run['result'], 610));
        self::assertSame([], self::previousTeamChanges($run['result'], 600));
        foreach ($run['result']->messages as $message) {
            self::assertStringNotContainsString('no pre-FA snapshot row', $message);
        }
    }

    public function testOffseasonExportWritesPreviousTeamAfterASnapshotMiss(): void
    {
        [$filePlayers, $dbPlayers, $preFa] = self::laterPlayerOnTeamFive();
        unset($preFa[600]);

        $run = $this->runExport(true, [], $filePlayers, $dbPlayers, $preFa);

        self::assertSame(' 6', substr($run['lines'][self::TEAM_5_FIRST_SLOT], 335, 2));
        self::assertContains('1 players have no pre-FA snapshot row; previousTeamIndex left as written', $run['result']->messages);
    }

    public function testOffseasonExportWritesPreviousTeamFromSnapshot(): void
    {
        [$filePlayers, $dbPlayers] = self::newSigningOnTeamOne();
        $preFa = self::preFaFromFile($filePlayers);
        $preFa[600] = ['teamid' => 7, 'ordinal' => 190];

        $run = $this->runExport(true, [], $filePlayers, $dbPlayers, $preFa);

        self::assertSame(0, $run['result']->errors);
        self::assertSame(6, (int) substr($run['lines'][1], 335, 2));
    }

    public function testOffseasonExportLeavesPreviousTeamForPidMissingFromSnapshot(): void
    {
        [$filePlayers, $dbPlayers] = self::newSigningOnTeamOne();
        $preFa = self::preFaFromFile($filePlayers);
        unset($preFa[600]);
        $input = self::inputLines($filePlayers);

        $run = $this->runExport(true, [], $filePlayers, $dbPlayers, $preFa);

        self::assertSame(substr($input[1], 335, 2), substr($run['lines'][1], 335, 2));
        self::assertContains('1 players have no pre-FA snapshot row; previousTeamIndex left as written', $run['result']->messages);
    }

    public function testUndraftedDraftClassPlayerWrittenAsFreeAgent(): void
    {
        $run = $this->runExport(true, undraftedNames: ['Undrafted Camper']);

        $rows = array_filter($run['lines'], static fn (string $line): bool => trim(substr($line, 38, 6)) === '90000');
        self::assertCount(1, $rows);
        $row = (string) reset($rows);
        self::assertGreaterThanOrEqual(961, PlrTradeRelocator::readOrdinal($row));
        self::assertLessThanOrEqual(1440, PlrTradeRelocator::readOrdinal($row));
        self::assertSame('Undrafted Camper', PlrNewRowWriter::readName($row));
        self::assertSame(0, PlrFileWriter::readField($row, 'teamid'));
        self::assertSame(-1, PlrFileWriter::readField($row, 'previousTeamIndex'));
        self::assertSame(str_repeat('   0', 6), substr($row, 298, 24));
        self::assertContains('Undrafted draft-class players written as free agents: 1', $run['result']->messages);
        // The stub holds two rookies of its own. The undrafted player counts only in his own message.
        self::assertContains('New rookie rows written: 2', $run['result']->messages);
        self::assertSame(0, $run['result']->errors);
    }

    public function testUndraftedSkippedWhenDraftHasOpenPicks(): void
    {
        $run = $this->runExport(true, openPicks: true, undraftedNames: ['Undrafted Camper']);

        self::assertStringNotContainsString('Undrafted Camper', implode("\n", $run['lines']));
        self::assertContains('New rookie rows written: 2', $run['result']->messages);
        self::assertContains(
            'WARNING: the draft has open picks; undrafted draft-class players get no .plr row until it ends',
            $run['result']->messages,
        );
    }

    public function testUndraftedSkippedWhenNoClassPlayerIsMarkedDrafted(): void
    {
        $run = $this->runExport(true, classDrafted: false, undraftedNames: ['Undrafted Camper']);

        self::assertStringNotContainsString('Undrafted Camper', implode("\n", $run['lines']));
        self::assertContains(
            'WARNING: no draft-class player is marked drafted; undrafted draft-class players get no .plr row until the draft results are in the draft class',
            $run['result']->messages,
        );
        self::assertStringNotContainsString('open picks', implode("\n", $run['result']->messages));
    }

    public function testUnfinishedDraftWritesNoUndraftedRowAndWarns(): void
    {
        $run = $this->runExport(true, openPicks: true, undraftedNames: ['Undrafted Camper', 'Second Camper']);

        $rows = array_filter($run['lines'], static fn (string $line): bool => str_contains($line, ' Camper'));
        self::assertCount(0, $rows);
        self::assertNotContains('Undrafted draft-class players written as free agents: 2', $run['result']->messages);
        self::assertContains(
            'WARNING: the draft has open picks; undrafted draft-class players get no .plr row until it ends',
            $run['result']->messages,
        );
    }

    public function testUndraftedWarningNamesOpenPicksFirstWhenBothCausesHold(): void
    {
        $run = $this->runExport(true, openPicks: true, classDrafted: false, undraftedNames: ['Undrafted Camper']);

        $messages = implode("\n", $run['result']->messages);
        self::assertStringContainsString('the draft has open picks', $messages);
        self::assertStringNotContainsString('is marked drafted', $messages);
    }

    public function testUndraftedPidStartsAboveFileAndDbMax(): void
    {
        $run = $this->runExport(
            true,
            extraFilePlayers: [972 => ['pid' => 90005, 'teamid' => 0]],
            maxPid: 90002,
            undraftedNames: ['Undrafted Camper'],
        );

        $rows = array_filter($run['lines'], static fn (string $line): bool => str_contains($line, 'Undrafted Camper'));
        self::assertCount(1, $rows);
        self::assertSame(90006, (int) substr((string) reset($rows), 38, 6));
    }

    public function testUndraftedPidStartsAboveDbMaxWhenFileMaxIsLower(): void
    {
        $run = $this->runExport(true, maxPid: 90002, undraftedNames: ['Undrafted Camper']);

        $rows = array_filter($run['lines'], static fn (string $line): bool => str_contains($line, 'Undrafted Camper'));
        self::assertCount(1, $rows);
        self::assertSame(90003, (int) substr((string) reset($rows), 38, 6));
    }

    public function testNoUndraftedMessageWhenNoneWritten(): void
    {
        $run = $this->runExport(true);

        self::assertStringNotContainsString('Undrafted draft-class players written', implode("\n", $run['result']->messages));
    }

    public function testUndraftedPlayersAfterADuplicateNameAreAllWritten(): void
    {
        $run = $this->runExport(
            true,
            extraFilePlayers: [972 => ['pid' => 6939, 'teamid' => 0, 'bytes' => [4 => sprintf('%32s', 'Undrafted Camper')]]],
            undraftedNames: ['Undrafted Camper', 'Second Camper', 'Third Camper'],
        );

        $pidByName = [];
        foreach ($run['lines'] as $line) {
            if (str_contains($line, ' Camper')) {
                $pidByName[PlrNewRowWriter::readName($line)] = (int) substr($line, 38, 6);
            }
        }
        ksort($pidByName);
        self::assertSame(['Second Camper' => 90001, 'Third Camper' => 90002, 'Undrafted Camper' => 6939], $pidByName);
        self::assertContains('Undrafted draft-class players written as free agents: 2', $run['result']->messages);
    }

    public function testUndraftedNameAlreadyInFileNotDuplicated(): void
    {
        $run = $this->runExport(
            true,
            // A real file right-aligns the name in its 32-byte field.
            extraFilePlayers: [972 => ['pid' => 6939, 'teamid' => 0, 'bytes' => [4 => sprintf('%32s', 'Undrafted Camper')]]],
            undraftedNames: ['Undrafted Camper'],
        );

        $rows = array_filter($run['lines'], static fn (string $line): bool => str_contains($line, 'Undrafted Camper'));
        self::assertCount(1, $rows);
        self::assertSame(6939, (int) substr((string) reset($rows), 38, 6));
        self::assertContains(
            'WARNING: Undrafted Camper is already in the .plr file under another pid; no new row written',
            $run['result']->messages,
        );
    }

    public function testUndraftedNamesakeOfAKnownFilePlayerIsWritten(): void
    {
        $run = $this->runExport(
            true,
            extraFilePlayers: [972 => ['pid' => 6939, 'teamid' => 0, 'bytes' => [4 => str_pad('Undrafted Camper', 32, ' ', STR_PAD_LEFT)]]],
            extraDbPlayers: [6939 => self::dbRow(6939, 'Undrafted Camper', 0, ['exp' => 3, 'draftround' => 1])],
            undraftedNames: ['Undrafted Camper'],
        );

        self::assertEqualsCanonicalizing([6939, 90000], self::pidsNamed($run['lines'], 'Undrafted Camper'));
        foreach ($run['result']->messages as $message) {
            self::assertStringNotContainsString('is already in the .plr file', $message);
        }
    }

    public function testFilePlayerSpelledDifferentlyInTheDatabaseStillBlocks(): void
    {
        $run = $this->runExport(
            true,
            extraFilePlayers: [972 => ['pid' => 6939, 'teamid' => 0, 'bytes' => [4 => str_pad('Undrafted Camper', 32, ' ', STR_PAD_LEFT)]]],
            extraDbPlayers: [6939 => self::dbRow(6939, 'Undrafted Campr', 0, ['exp' => 3, 'draftround' => 1])],
            undraftedNames: ['Undrafted Camper'],
        );

        self::assertNotContains(90000, self::pidsNamed($run['lines'], 'Undrafted Camper'));
        self::assertContains(
            'WARNING: Undrafted Camper is already in the .plr file under another pid; no new row written',
            $run['result']->messages,
        );
    }

    public function testUndraftedNamesakeOfANewRookieIsWrittenBesideHim(): void
    {
        $run = $this->runExport(true, undraftedNames: ['Drafted Rookie']);

        self::assertEqualsCanonicalizing([3001, 90000], self::pidsNamed($run['lines'], 'Drafted Rookie'));
    }

    /**
     * @param array<int, string> $lines
     * @return list<int>
     */
    private static function pidsNamed(array $lines, string $name): array
    {
        $pids = [];
        foreach ($lines as $line) {
            if (strlen($line) >= 44 && PlrNewRowWriter::readName($line) === $name) {
                $pids[] = (int) substr($line, 38, 6);
            }
        }

        return $pids;
    }
}
