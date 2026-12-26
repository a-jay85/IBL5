<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\TestCase;
use PlrParser\PlrRookieDefaults;
use PlrParser\PlrRookieRowAssembler;
use PlrParser\PlrStatLineConverter;

/**
 * @phpstan-import-type RookieCandidate from \PlrParser\Contracts\PlrNewRowRepositoryInterface
 *
 * @covers \PlrParser\PlrRookieRowAssembler
 */
final class PlrRookieRowAssemblerTest extends TestCase
{
    private const BODY_AVERAGES = [
        'PG' => ['height_in' => 75, 'weight_lb' => 190],
        'ALL' => ['height_in' => 79, 'weight_lb' => 215],
    ];

    /**
     * @param array<string, bool|int|string|null> $overrides
     * @return RookieCandidate
     */
    private static function candidate(array $overrides = []): array
    {
        $row = [
            'pid' => 3001, 'teamid' => 2, 'name' => 'Rookie One', 'age' => 21, 'pos' => 'PG',
            'oo' => 5, 'od' => 9, 'r_drive_off' => 4, 'dd' => 9, 'po' => 3, 'pd' => 1, 'r_trans_off' => 1, 'td' => 9,
            'talent' => 3, 'skill' => 5, 'intangibles' => 5, 'draftround' => 2, 'draftpickno' => 7,
            'dc_name' => 'Rookie One', 'dc_name_shared' => false,
            'fga' => 50, 'fgp' => 45, 'fta' => 40, 'ftp' => 70, 'r_3ga' => 30, 'r_3gp' => 35,
            'orb' => 20, 'drb' => 30, 'ast' => 40, 'stl' => 25, 'tvr' => 30, 'blk' => 10,
            'height_in' => 77, 'weight_lb' => 200, 'peak_age' => 27, 'clutch' => 4,
            'consistency' => 3, 'games' => 70, 'avg_min' => 30, 'pf' => 150,
        ];
        foreach ($overrides as $key => $value) {
            $row[$key] = $value;
        }

        /** @var RookieCandidate $row */
        return $row;
    }

    public function testDraftClassFgaFeedsTwoPointAttemptSlot(): void
    {
        $candidate = self::candidate();

        $assembled = PlrRookieRowAssembler::assemble([$candidate], self::BODY_AVERAGES, []);

        $expected = (new PlrStatLineConverter())->calculateStats([
            'r2ga' => 50, 'r2gp' => 45, 'rfta' => 40, 'rftp' => 70, 'r3ga' => 30, 'r3gp' => 35,
            'rorb' => 20, 'rdrb' => 30, 'rast' => 40, 'rstl' => 25, 'rtvr' => 30, 'rblk' => 10,
        ], 70, 30, 150);
        self::assertSame([], $assembled['warnings']);
        self::assertCount(1, $assembled['inputs']);
        self::assertSame($expected, $assembled['inputs'][0]['stats']);
        self::assertSame(3001, $assembled['inputs'][0]['pid']);
        self::assertSame(2, $assembled['inputs'][0]['teamid']);
        self::assertSame(77, $assembled['inputs'][0]['height']);
        self::assertSame(200, $assembled['inputs'][0]['weight']);
        self::assertSame(27, $assembled['inputs'][0]['peak']);
        self::assertSame(4, $assembled['inputs'][0]['clutch']);
        self::assertSame(3, $assembled['inputs'][0]['consistency']);
        self::assertSame(
            ['oo' => 5, 'od' => 9, 'do' => 4, 'dd' => 9, 'po' => 3, 'pd' => 1, 'to' => 1, 'td' => 9],
            $assembled['inputs'][0]['digits'],
        );
    }

    public function testAssemblerPassesDraftRoundAndPick(): void
    {
        $result = PlrRookieRowAssembler::assemble([self::candidate(['draftround' => 1, 'draftpickno' => 20])], self::BODY_AVERAGES, []);

        self::assertSame(1, $result['inputs'][0]['draftRound']);
        self::assertSame(20, $result['inputs'][0]['draftPick']);
    }

    public function testUndraftedCandidateAssemblesAsFreeAgentWithNoDraftSlot(): void
    {
        $candidate = self::candidate(['pid' => 90000, 'teamid' => 0, 'draftround' => 0, 'draftpickno' => 0]);

        $assembled = PlrRookieRowAssembler::assemble([$candidate], self::BODY_AVERAGES, []);

        self::assertSame([], $assembled['warnings']);
        self::assertSame(90000, $assembled['inputs'][0]['pid']);
        self::assertSame(0, $assembled['inputs'][0]['teamid']);
        self::assertSame(0, $assembled['inputs'][0]['draftRound']);
        self::assertSame(0, $assembled['inputs'][0]['draftPick']);
    }

    public function testBlankOptionalColumnsUseDefaults(): void
    {
        $candidate = self::candidate([
            'peak_age' => null, 'clutch' => null, 'consistency' => null,
            'games' => null, 'avg_min' => null, 'pf' => null,
        ]);

        $assembled = PlrRookieRowAssembler::assemble([$candidate], self::BODY_AVERAGES, []);

        $games = PlrRookieDefaults::GAMES;
        $avgMin = PlrRookieDefaults::AVG_MIN;
        $expectedPf = (int) round(PlrRookieDefaults::PF_PER_1000_MIN * $games * $avgMin / 1000);
        $expectedStats = (new PlrStatLineConverter())->calculateStats([
            'r2ga' => 50, 'r2gp' => 45, 'rfta' => 40, 'rftp' => 70, 'r3ga' => 30, 'r3gp' => 35,
            'rorb' => 20, 'rdrb' => 30, 'rast' => 40, 'rstl' => 25, 'rtvr' => 30, 'rblk' => 10,
        ], $games, $avgMin, $expectedPf);
        $input = $assembled['inputs'][0];
        self::assertSame(21 + PlrRookieDefaults::PEAK_AGE_OFFSET, $input['peak']);
        self::assertSame(PlrRookieDefaults::CLUTCH, $input['clutch']);
        self::assertSame(PlrRookieDefaults::CONSISTENCY, $input['consistency']);
        self::assertSame($expectedStats, $input['stats']);
    }

    public function testHeightWeightFallBackToPositionAverage(): void
    {
        $withPosition = self::candidate(['height_in' => null, 'weight_lb' => null, 'pos' => 'PG']);
        $withoutPosition = self::candidate(['pid' => 3002, 'height_in' => null, 'weight_lb' => null, 'pos' => 'C']);

        $assembled = PlrRookieRowAssembler::assemble([$withPosition, $withoutPosition], self::BODY_AVERAGES, []);

        self::assertSame(75, $assembled['inputs'][0]['height']);
        self::assertSame(190, $assembled['inputs'][0]['weight']);
        self::assertSame(79, $assembled['inputs'][1]['height']);
        self::assertSame(215, $assembled['inputs'][1]['weight']);
    }

    public function testNoAveragesFallsBackToRookieDefaults(): void
    {
        $candidate = self::candidate(['height_in' => null, 'weight_lb' => null]);

        $assembled = PlrRookieRowAssembler::assemble([$candidate], [], []);

        self::assertSame(PlrRookieDefaults::FALLBACK_HEIGHT_IN, $assembled['inputs'][0]['height']);
        self::assertSame(PlrRookieDefaults::FALLBACK_WEIGHT_LB, $assembled['inputs'][0]['weight']);
    }

    public function testCandidateWithAmbiguousSharedNameIsWarnedAndSkipped(): void
    {
        $candidate = self::candidate(['dc_name' => null, 'dc_name_shared' => true, 'fga' => null]);

        $assembled = PlrRookieRowAssembler::assemble([$candidate], self::BODY_AVERAGES, []);

        self::assertSame([], $assembled['inputs']);
        self::assertSame(
            ['WARNING: pid 3001 (Rookie One) shares a name with another prospect and no single ibl_draft_class row matches; no .plr row written'],
            $assembled['warnings'],
        );
    }

    public function testCandidateWithoutDraftClassRowIsWarnedAndSkipped(): void
    {
        $candidate = self::candidate(['dc_name' => null, 'fga' => null]);

        $assembled = PlrRookieRowAssembler::assemble([$candidate], self::BODY_AVERAGES, []);

        self::assertSame([], $assembled['inputs']);
        self::assertSame(
            ['WARNING: pid 3001 (Rookie One) has no ibl_draft_class row; no .plr row written'],
            $assembled['warnings'],
        );
    }

    public function testCandidateAlreadyInFileIsSkippedSilently(): void
    {
        $assembled = PlrRookieRowAssembler::assemble([self::candidate()], self::BODY_AVERAGES, [3001]);

        self::assertSame([], $assembled['inputs']);
        self::assertSame([], $assembled['warnings']);
    }

    public function testAvgMinOutsideSupportedRangeIsWarnedAndSkipped(): void
    {
        $candidate = self::candidate(['avg_min' => 200]);

        $assembled = PlrRookieRowAssembler::assemble([$candidate], self::BODY_AVERAGES, []);

        self::assertSame([], $assembled['inputs']);
        self::assertCount(1, $assembled['warnings']);
        self::assertStringStartsWith('WARNING: pid 3001 (Rookie One): ', $assembled['warnings'][0]);
        self::assertStringEndsWith('; no .plr row written', $assembled['warnings'][0]);
    }

    public function testAvgMinWarningCarriesTheConverterMessage(): void
    {
        $assembled = PlrRookieRowAssembler::assemble([self::candidate(['avg_min' => 200])], self::BODY_AVERAGES, []);

        self::assertSame(
            ['WARNING: pid 3001 (Rookie One): AvgMin 200 is outside 24..48; no .plr row written'],
            $assembled['warnings'],
        );
    }

    public function testSkippedCandidatesDoNotStopLaterOnes(): void
    {
        $assembled = PlrRookieRowAssembler::assemble(
            [
                self::candidate(['pid' => 3001]),
                self::candidate(['pid' => 3002, 'dc_name' => null]),
                self::candidate(['pid' => 3003, 'avg_min' => 200]),
                self::candidate(['pid' => 3004]),
            ],
            self::BODY_AVERAGES,
            [3001],
        );

        self::assertSame([3004], array_column($assembled['inputs'], 'pid'));
        self::assertCount(2, $assembled['warnings']);
    }

    public function testBlankPfRoundsGamesTimesMinutesToNearest(): void
    {
        // 74 * 10 * 48 / 1000 = 35.52, which rounds to 36.
        $candidate = self::candidate(['games' => 10, 'avg_min' => 48, 'pf' => null]);

        $assembled = PlrRookieRowAssembler::assemble([$candidate], self::BODY_AVERAGES, []);

        self::assertSame(36, $assembled['inputs'][0]['stats']['pf']);
    }

    public function testPeakAgeColumnWinsOverTheAgeDefault(): void
    {
        $assembled = PlrRookieRowAssembler::assemble([self::candidate(['peak_age' => 30])], self::BODY_AVERAGES, []);

        self::assertSame(30, $assembled['inputs'][0]['peak']);
    }

    /**
     * @return array<string, array{string, string}>
     */
    public static function ratingColumns(): array
    {
        return [
            'fga' => ['fga', 'r2ga'], 'fgp' => ['fgp', 'r2gp'], 'fta' => ['fta', 'rfta'], 'ftp' => ['ftp', 'rftp'],
            'r_3ga' => ['r_3ga', 'r3ga'], 'r_3gp' => ['r_3gp', 'r3gp'], 'orb' => ['orb', 'rorb'], 'drb' => ['drb', 'rdrb'],
            'ast' => ['ast', 'rast'], 'stl' => ['stl', 'rstl'], 'tvr' => ['tvr', 'rtvr'], 'blk' => ['blk', 'rblk'],
        ];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('ratingColumns')]
    public function testBlankRatingColumnReadsAsZero(string $column, string $ratingKey): void
    {
        $candidate = self::candidate([
            'fga' => 50, 'fgp' => 50, 'fta' => 50, 'ftp' => 50, 'r_3ga' => 50, 'r_3gp' => 50,
            'orb' => 50, 'drb' => 50, 'ast' => 50, 'stl' => 50, 'tvr' => 50, 'blk' => 50,
            'games' => 82, 'avg_min' => 48, 'pf' => 100,
            $column => null,
        ]);
        $r = static fn (string $key): int => $key === $ratingKey ? 0 : 50;
        $ratings = [
            'r2ga' => $r('r2ga'), 'r2gp' => $r('r2gp'), 'rfta' => $r('rfta'), 'rftp' => $r('rftp'),
            'r3ga' => $r('r3ga'), 'r3gp' => $r('r3gp'), 'rorb' => $r('rorb'), 'rdrb' => $r('rdrb'),
            'rast' => $r('rast'), 'rstl' => $r('rstl'), 'rtvr' => $r('rtvr'), 'rblk' => $r('rblk'),
        ];

        $assembled = PlrRookieRowAssembler::assemble([$candidate], self::BODY_AVERAGES, []);

        self::assertSame(
            (new PlrStatLineConverter())->calculateStats($ratings, 82, 48, 100),
            $assembled['inputs'][0]['stats'],
        );
    }
}
