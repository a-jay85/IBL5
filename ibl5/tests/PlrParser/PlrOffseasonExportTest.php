<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\TestCase;
use PlrParser\Contracts\PlrExportRepositoryInterface;
use PlrParser\Contracts\PlrNewRowRepositoryInterface;
use PlrParser\PlrExportService;
use PlrParser\PlrFileWriter;
use PlrParser\PlrWriteResult;

/**
 * Offseason export end to end: FA signing relocation, new rookie rows, contract fields.
 *
 * Fixture: team 2 and team 4 blocks are empty. Ordinals 961-969 hold released players, and
 * ordinal 970 holds FA pid 500, whom the database has signed to team 4. Rookie 3001 belongs
 * to team 2. Undrafted rookie 3002 has tid 0.
 *
 * @phpstan-import-type RookieCandidate from PlrNewRowRepositoryInterface
 *
 * @covers \PlrParser\PlrExportService
 */
final class PlrOffseasonExportTest extends TestCase
{
    private const FA_ORDINAL = 970;
    private const TEAM_2_FIRST_SLOT = 31;
    private const TEAM_4_FIRST_SLOT = 91;

    /**
     * @return list<string>
     */
    private static function inputLines(): array
    {
        $players = [self::FA_ORDINAL => ['pid' => 500, 'teamid' => 0, 'name' => 'Signed Free Agent']];
        for ($ordinal = 961; $ordinal <= 969; $ordinal++) {
            $players[$ordinal] = ['pid' => 900 + $ordinal, 'teamid' => 0];
        }

        return JsbExportFixtures::lines(33, $players);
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
     * @param list<RookieCandidate> $extraCandidates
     * @return PlrExportRepositoryInterface&PlrNewRowRepositoryInterface
     */
    private static function stubRepository(array $extraCandidates = []): PlrExportRepositoryInterface&PlrNewRowRepositoryInterface
    {
        return new
        /**
         * @phpstan-import-type RookieCandidate from PlrNewRowRepositoryInterface
         */
        class ($extraCandidates) implements PlrExportRepositoryInterface, PlrNewRowRepositoryInterface {
            /**
             * @param list<RookieCandidate> $extraCandidates
             */
            public function __construct(private readonly array $extraCandidates)
            {
            }

            public function getAllPlayerChangeableFields(): array
            {
                $salaries = ['salary_yr1' => 0, 'salary_yr2' => 0, 'salary_yr3' => 0, 'salary_yr4' => 0, 'salary_yr5' => 0, 'salary_yr6' => 0];

                return [
                    500 => ['pid' => 500, 'name' => 'Signed Free Agent', 'teamid' => 4, 'bird' => 0, 'cy' => 1, 'cyt' => 2, 'fa_signing_flag' => 1, ...$salaries, 'salary_yr1' => 100],
                    3001 => ['pid' => 3001, 'name' => 'Drafted Rookie', 'teamid' => 2, 'bird' => 0, 'cy' => 1, 'cyt' => 3, 'fa_signing_flag' => 1, ...$salaries, 'salary_yr1' => 85],
                    3002 => ['pid' => 3002, 'name' => 'Undrafted Rookie', 'teamid' => 0, 'bird' => 0, 'cy' => 0, 'cyt' => 0, 'fa_signing_flag' => 0, ...$salaries],
                ];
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
     * @return array{lines: array<int, string>, result: PlrWriteResult}
     */
    private function runExport(bool $offseason, array $extraCandidates = []): array
    {
        $inputFile = tempnam(sys_get_temp_dir(), 'plr_offseason_');
        self::assertIsString($inputFile);
        $outputFile = $inputFile . '.out';
        file_put_contents($inputFile, implode("\r\n", self::inputLines()));

        try {
            $repository = self::stubRepository($extraCandidates);
            $service = $offseason ? new PlrExportService($repository, $repository) : new PlrExportService($repository);
            $result = $service->exportPlrFile($inputFile, $outputFile);

            return [
                'lines' => PlrFileWriter::splitIntoLines((string) file_get_contents($outputFile)),
                'result' => $result,
            ];
        } finally {
            unlink($inputFile);
            if (file_exists($outputFile)) {
                unlink($outputFile);
            }
        }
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

        self::assertContains('WARNING: pid 3003 (Classless Rookie) has no ibl_draft_class row; no .plr row written', $result->messages);
        self::assertContains('WARNING: no empty slot in team 34 block for new pid 3004; row not written', $result->messages);
        self::assertContains('New rookie rows written: 2', $result->messages);
    }

    public function testOffseasonExportWritesSigningContractFields(): void
    {
        $output = $this->runExport(true)['lines'];

        $signing = $output[self::TEAM_4_FIRST_SLOT];
        self::assertSame(' 1 2', substr($signing, 290, 4));
        self::assertSame(' 100', substr($signing, 298, 4));
        self::assertSame(' 4 3-1', substr($signing, 331, 6));
        self::assertSame(' 4', substr($signing, 44, 2));

        $rookie = $output[self::TEAM_2_FIRST_SLOT];
        self::assertSame(' 1 3', substr($rookie, 290, 4));
        self::assertSame(' 85', substr($rookie, 299, 3));
        self::assertSame('1', substr($rookie, 330, 1));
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
}
