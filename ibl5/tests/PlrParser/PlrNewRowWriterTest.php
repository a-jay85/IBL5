<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\TestCase;
use PlrParser\PlrFileWriter;
use PlrParser\PlrLineParser;
use PlrParser\PlrNewRowWriter;

/**
 * Tony Jackson (pid 1999) and Tyrone Hill (pid 2016) are the JSB-written pre-camp rookie
 * rows from the 93-94 archive (set A). Tony is also the writer's template.
 *
 * @phpstan-type NewRowInput array{
     *     name: string, age: int, pid: int, teamid: int, peak: int, pos: string,
     *     stats: array<string, int>, digits: array<string, int>,
     *     clutch: int, consistency: int, talent: int, skill: int, intangibles: int,
     *     height: int, weight: int, draftRound: int, draftPick: int,
     *     bird?: int, cy?: int, cyt?: int,
     *     salary_yr1?: int, salary_yr2?: int, salary_yr3?: int, salary_yr4?: int, salary_yr5?: int, salary_yr6?: int,
     *     freeAgentSigningFlag?: int
     * }
 *
 * @covers \PlrParser\PlrNewRowWriter
 */
final class PlrNewRowWriterTest extends TestCase
{
    private const TONY_A_ROW = '   1                    Tony Jackson22  1999 1  29PG  672345 128 391  19  62  12  68  66 372 647 249 136   9  58 5 9 4 9 3 1 1 9 2 200000150   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0 3 5 5 1 3 2 2 5 4 0 0 1 3   0 258 277 297   0   0   01111 1 31 1 0 00000 0 0 0 0 0 0 0 0 0 0 0 0     0     0     0     0     0     0     0     0     0     0     0     0    0    0    0    0    0    0    0    0    0    0    0    0    0    0    0                                05100072188  0  0  0  0  0  0  0  0  0  0  0  0 0 0 0 0 0 0 0 0';
    private const TYRONE_A_ROW = '   4                     Tyrone Hill22  2016 1  28PF  762660 385 707 300 448   0   7 326 795  84  93 141  61 193 2 5 4 6 7 8 2 6 2 300000150   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0 2 4 5 3 2 2 1 2 3 0 0 1 3   0  85  91  97   0   0   01111 1201 1 0 00000 0 0 0 0 0 0 0 0 0 0 0 0     0     0     0     0     0     0     0     0     0     0     0     0    0    0    0    0    0    0    0    0    0    0    0    0    0    0    0                                05100081240  0  0  0  0  0  0  0  0  0  0  0  0 0 0 0 0 0 0 0 0';

    /**
     * Offsets where Tyrone's A row differs from the template and no site field feeds them:
     * the personality digits 275-285.
     */
    private const TYRONE_UNFED_DIFF_OFFSETS = [275, 277, 281, 283, 285];

    /** @return NewRowInput */
    private static function tonyInput(): array
    {
        return [
            'name' => 'Tony Jackson', 'age' => 22, 'pid' => 1999, 'teamid' => 1, 'peak' => 29, 'pos' => 'PG',
            'stats' => self::statsFrom([67, 2345, 128, 391, 19, 62, 12, 68, 66, 372, 647, 249, 136, 9, 58]),
            'digits' => self::digitsFrom([5, 9, 4, 9, 3, 1, 1, 9]),
            'clutch' => 2, 'consistency' => 2, 'talent' => 3, 'skill' => 5, 'intangibles' => 5,
            'height' => 72, 'weight' => 188, 'draftRound' => 1, 'draftPick' => 3,
            'bird' => 0, 'cy' => 1, 'cyt' => 3, 'salary_yr1' => 258, 'salary_yr2' => 277, 'salary_yr3' => 297,
            'freeAgentSigningFlag' => 1,
        ];
    }

    /** @return NewRowInput */
    private static function tyroneInput(): array
    {
        return [
            'name' => 'Tyrone Hill', 'age' => 22, 'pid' => 2016, 'teamid' => 1, 'peak' => 28, 'pos' => 'PF',
            'stats' => self::statsFrom([76, 2660, 385, 707, 300, 448, 0, 7, 326, 795, 84, 93, 141, 61, 193]),
            'digits' => self::digitsFrom([2, 5, 4, 6, 7, 8, 2, 6]),
            'clutch' => 2, 'consistency' => 3, 'talent' => 2, 'skill' => 4, 'intangibles' => 5,
            'height' => 81, 'weight' => 240, 'draftRound' => 1, 'draftPick' => 20,
            'bird' => 0, 'cy' => 1, 'cyt' => 3, 'salary_yr1' => 85, 'salary_yr2' => 91, 'salary_yr3' => 97,
            'freeAgentSigningFlag' => 1,
        ];
    }

    /**
     * @param list<int> $values
     * @return array<string, int>
     */
    private static function statsFrom(array $values): array
    {
        return array_combine(PlrNewRowWriter::STAT_KEYS, $values);
    }

    /**
     * @param list<int> $values
     * @return array<string, int>
     */
    private static function digitsFrom(array $values): array
    {
        return array_combine(PlrNewRowWriter::DIGIT_KEYS, $values);
    }

    /**
     * @param NewRowInput $input
     */
    private static function build(array $input, int $ordinal): string
    {
        return PlrNewRowWriter::buildRecord($input, $ordinal);
    }

    public function testBuildRecordReproducesTonyJacksonPreCampRow(): void
    {
        $built = self::build(self::tonyInput(), 1);

        self::assertSame(607, strlen($built));
        // Depth and active bytes 132-137 belong to the export's depth pass.
        self::assertSame(
            substr_replace(self::TONY_A_ROW, '', 132, 6),
            substr_replace($built, '', 132, 6),
        );
    }

    public function testWritesDraftRoundAndPick(): void
    {
        $built = self::build(['draftRound' => 2, 'draftPick' => 28] + self::tonyInput(), 1);

        self::assertSame(' 2', substr($built, 326, 2));
        self::assertSame('28', substr($built, 328, 2));
    }

    public function testWritesUndraftedAsZeroRoundZeroPick(): void
    {
        $built = self::build(['draftRound' => 0, 'draftPick' => 0] + self::tonyInput(), 1);

        self::assertSame(' 0', substr($built, 326, 2));
        self::assertSame(' 0', substr($built, 328, 2));
    }

    public function testTyroneHillDiffersFromTemplateOnlyAtPinnedOffsets(): void
    {
        $built = self::build(self::tyroneInput(), 4);

        $differing = [];
        for ($offset = 0; $offset < 607; $offset++) {
            if ($offset >= 132 && $offset <= 137) {
                continue;
            }
            if ($built[$offset] !== self::TYRONE_A_ROW[$offset]) {
                $differing[] = $offset;
            }
        }

        self::assertSame(self::TYRONE_UNFED_DIFF_OFFSETS, $differing);
    }

    public function testBuiltRecordParsesBackThroughPlrLineParser(): void
    {
        $built = self::build(self::tyroneInput(), 4);
        $parsed = PlrLineParser::parse($built);

        self::assertSame(607, strlen($built));
        self::assertIsArray($parsed);
        self::assertSame('Tyrone Hill', $parsed['name']);
        self::assertSame(2016, $parsed['pid']);
        self::assertSame(1, $parsed['teamid']);
        self::assertSame(4, $parsed['ordinal']);
        self::assertSame('PF', $parsed['pos']);
        self::assertSame(2660, $parsed['realLifeMIN']);
        self::assertSame(385, $parsed['realLifeFGM']);
        self::assertSame(193, $parsed['realLifePF']);
        self::assertSame(2, $parsed['unk_112']);
        self::assertSame(6, $parsed['unk_126']);
    }

    public function testBuildRecordKeepsNameLongerThanSixteenChars(): void
    {
        $input = self::tonyInput();
        $input['name'] = 'Bartholomew Longname-Smythe';

        $parsed = PlrLineParser::parse(self::build($input, 1));

        self::assertIsArray($parsed);
        self::assertSame('Bartholomew Longname-Smythe', $parsed['name']);
    }

    public function testBuildRecordRejectsValueWiderThanField(): void
    {
        $input = self::tonyInput();
        $input['weight'] = 1000;

        $this->expectException(\InvalidArgumentException::class);
        self::build($input, 1);
    }

    public function testPlaceNewRowsUsesFirstEmptySlotInTeamBlock(): void
    {
        // Team 2 block = ordinals 31..60. 31 and 32 filled, 33 is the first empty slot.
        $lines = JsbExportFixtures::lines(2, [
            31 => ['pid' => 201, 'teamid' => 2],
            32 => ['pid' => 202, 'teamid' => 2],
        ]);
        $input = self::tonyInput();
        $input['teamid'] = 2;

        $result = PlrNewRowWriter::placeNewRows($lines, [$input]);

        self::assertSame(1999, (int) substr($result->lines[33], 38, 6));
        self::assertSame(33, (int) substr($result->lines[33], 0, 4));
        self::assertSame(0, (int) substr($result->lines[34], 38, 6));
        self::assertSame(
            [['pid' => 1999, 'name' => 'Tony Jackson', 'oldOrdinal' => 0, 'newOrdinal' => 33, 'oldTid' => 0, 'newTid' => 2]],
            $result->moves,
        );
        self::assertSame([], $result->warnings);
    }

    public function testPlaceNewRowsKeepsGoingAfterFullTeamBlock(): void
    {
        $players = [];
        for ($ordinal = 31; $ordinal <= 60; $ordinal++) {
            $players[$ordinal] = ['pid' => 1000 + $ordinal, 'teamid' => 2];
        }
        $lines = JsbExportFixtures::lines(3, $players);
        $blocked = self::tonyInput();
        $blocked['teamid'] = 2;
        $blocked['pid'] = 7;
        $placed = self::tyroneInput();
        $placed['teamid'] = 3;

        $result = PlrNewRowWriter::placeNewRows($lines, [$blocked, $placed]);

        self::assertSame([2016], array_column($result->moves, 'pid'));
        self::assertSame([61], array_column($result->moves, 'newOrdinal'));
        self::assertSame(2016, (int) substr($result->lines[61], 38, 6));
        self::assertSame(['WARNING: no empty slot in team 2 block for new pid 7; row not written'], $result->warnings);
    }

    public function testPlaceNewRowsPutsUndraftedAtOrdinal961WhenEmpty(): void
    {
        $lines = JsbExportFixtures::lines(33, []);
        $input = self::tonyInput();
        $input['teamid'] = 0;

        $result = PlrNewRowWriter::placeNewRows($lines, [$input]);

        self::assertSame([961], array_column($result->moves, 'newOrdinal'));
    }

    public function testReadNameReturnsTrimmedName(): void
    {
        $input = self::tonyInput();
        $input['name'] = 'Abe Vigoda';

        self::assertSame('Abe Vigoda', PlrNewRowWriter::readName(self::build($input, 1)));
    }

    public function testFreeAgentInputLandsInFreeAgentArea(): void
    {
        $lines = JsbExportFixtures::lines(33, [961 => ['pid' => 901, 'teamid' => 0]]);
        $input = self::tonyInput();
        $input['teamid'] = 0;

        $result = PlrNewRowWriter::placeNewRows($lines, [$input]);

        $ordinal = $result->moves[0]['newOrdinal'] ?? 0;
        self::assertGreaterThanOrEqual(961, $ordinal);
        self::assertLessThanOrEqual(1440, $ordinal);
        $row = $result->lines[$ordinal];
        self::assertSame(0, PlrFileWriter::readField($row, 'teamid'));
        self::assertSame(-1, PlrFileWriter::readField($row, 'previousTeamIndex'));
    }

    /**
     * @return array<string, array{int, int}>
     */
    public static function previousTeamIndexCases(): array
    {
        return ['free agent' => [0, -1], 'team 5' => [5, 4]];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('previousTeamIndexCases')]
    public function testBuildRecordSetsPreviousTeamIndexToCurrentTeam(int $teamid, int $expected): void
    {
        $input = self::tonyInput();
        $input['teamid'] = $teamid;

        self::assertSame($expected, PlrFileWriter::readField(self::build($input, 1), 'previousTeamIndex'));
    }

    public function testBuildRecordNamesTheDigitInWidthError(): void
    {
        $input = self::tonyInput();
        $input['digits']['oo'] = 100;

        try {
            self::build($input, 1);
            self::fail('Expected InvalidArgumentException');
        } catch (\InvalidArgumentException $e) {
            self::assertSame('Value "100" for digit oo is 3 characters but field width is 2', $e->getMessage());
        }
    }

    public function testPlaceNewRowsPutsUndraftedAboveOrdinal960(): void
    {
        $lines = JsbExportFixtures::lines(33, [961 => ['pid' => 901, 'teamid' => 0]]);
        $input = self::tonyInput();
        $input['teamid'] = 0;
        $input['freeAgentSigningFlag'] = 0;

        $result = PlrNewRowWriter::placeNewRows($lines, [$input]);

        self::assertSame([962], array_column($result->moves, 'newOrdinal'));
        self::assertSame(1999, (int) substr($result->lines[962], 38, 6));
        self::assertSame(0, (int) substr($result->lines[962], 44, 2));
    }

    public function testPlaceNewRowsWarnsWhenTeamBlockFull(): void
    {
        $players = [];
        for ($ordinal = 31; $ordinal <= 60; $ordinal++) {
            $players[$ordinal] = ['pid' => 1000 + $ordinal, 'teamid' => 2];
        }
        $lines = JsbExportFixtures::lines(2, $players);
        $input = self::tonyInput();
        $input['teamid'] = 2;
        $input['pid'] = 7;

        $result = PlrNewRowWriter::placeNewRows($lines, [$input]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
        self::assertSame(['WARNING: no empty slot in team 2 block for new pid 7; row not written'], $result->warnings);
    }

    public function testPlaceNewRowsPutsReleasedRookieInFreeAgentAreaWithRights(): void
    {
        // JSB row: pid 2055 Kevin Pritchard, a04 ordinal 1265, tid 27, owner 27, team indexes -1/-1.
        $lines = JsbExportFixtures::lines(33, [961 => ['pid' => 901, 'teamid' => 0]]);
        $input = self::tonyInput();
        $input['teamid'] = 27;

        $result = PlrNewRowWriter::placeNewRows($lines, [$input], [1999 => true]);

        self::assertSame([962], array_column($result->moves, 'newOrdinal'));
        $row = $result->lines[962];
        self::assertSame(962, (int) substr($row, 0, 4));
        self::assertSame(27, PlrFileWriter::readField($row, 'teamid'));
        self::assertSame(27, PlrFileWriter::readField($row, 'contractOwnedBy'));
        self::assertSame(-1, PlrFileWriter::readField($row, 'currentTeamIndex'));
        self::assertSame(-1, PlrFileWriter::readField($row, 'previousTeamIndex'));
        self::assertSame(0, (int) substr($result->lines[781], 38, 6));
    }

    public function testPlaceNewRowsWarnsWhenFreeAgentAreaFullForReleasedRookie(): void
    {
        $lines = JsbExportFixtures::lines(32, []);
        $input = self::tonyInput();
        $input['teamid'] = 27;

        $result = PlrNewRowWriter::placeNewRows($lines, [$input], [1999 => true]);

        self::assertSame([], $result->moves);
        self::assertSame(['WARNING: no empty slot in free-agent area for new pid 1999; row not written'], $result->warnings);
    }
}
