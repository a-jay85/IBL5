<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use PlrParser\PlrRookieDefaults;
use PlrParser\PlrStatLineConverter;

/**
 * Fixtures are players run through the JSB Player Editor "Calculate Stats" GUI
 * (fit41 set): ratings, games, AvgMin and the 14 stat counts the GUI produced.
 *
 * @covers \PlrParser\PlrStatLineConverter
 * @covers \PlrParser\PlrRookieDefaults
 * @phpstan-import-type Ratings from PlrStatLineConverter
 * @phpstan-import-type StatLine from PlrStatLineConverter
 */
final class PlrStatLineConverterTest extends TestCase
{
    /** Fixtures the converter reproduces to the digit. */
    private const EXPECTED_EXACT_FIXTURES = 40;

    /** Largest per-count delta among the non-exact fixtures (Greg Foster, ast). */
    private const NON_EXACT_MAX_DELTA = 1;

    private PlrStatLineConverter $converter;

    protected function setUp(): void
    {
        $this->converter = new PlrStatLineConverter();
    }

    /**
     * @param Ratings $ratings
     * @param StatLine $expected
     */
    #[DataProvider('guiFixtures')]
    public function testCalculateStatsReproducesGuiFixtures(array $ratings, int $games, int $avgMin, int $pf, array $expected, bool $exact): void
    {
        $actual = $this->converter->calculateStats($ratings, $games, $avgMin, $pf);

        $this->assertSame($pf, $actual['pf']);
        $delta = $exact ? 0 : self::NON_EXACT_MAX_DELTA;
        foreach ($expected as $key => $count) {
            $this->assertEqualsWithDelta($count, $actual[$key], $delta, $key);
        }
    }

    public function testCalculateStatsTonyJacksonRooLine(): void
    {
        $ratings = $this->ratingsFromList([21, 36, 8, 31, 10, 18, 9, 39, 77, 87, 77, 1]);

        $actual = $this->converter->calculateStats($ratings, 67, 35, 58);

        $this->assertSame(
            [67, 2345, 128, 391, 19, 62, 12, 68, 66, 372, 647, 249, 136, 9, 58],
            array_values($actual),
        );
        $this->assertSame(
            ['g', 'min', 'fgm', 'fga', 'ftm', 'fta', 'tgm', 'tga', 'orb', 'reb', 'ast', 'stl', 'to', 'blk', 'pf'],
            array_keys($actual),
        );
    }

    public function testCalculateStatsIgnoresMpgFactor(): void
    {
        $ratings = $this->ratingsFromList([50, 50, 50, 50, 50, 50, 50, 50, 77, 50, 50, 50]);

        $atMin24 = $this->converter->calculateStats($ratings, 82, 24, 0);

        // Count = trunc((77 + 1) * Min / 282.33) with Min = 82 * 24, no mpg scaling.
        $this->assertSame((int) (78 * 1968 / 282.33), $atMin24['ast']);
        $this->assertSame(1968, $atMin24['min']);
    }

    public function testCalculateRatingsAppliesMpgFactorBelow24(): void
    {
        // calculateStats rejects AvgMin 20, so build the stat line by hand: rAST 77
        // through the calculateStats formula (no mpg factor) with Min = 82 * 20.
        $min = 82 * 20;
        $ast = (int) (78 * $min / 282.33);
        $statLine = [
            'g' => 82, 'min' => $min, 'fgm' => 0, 'fga' => 0, 'ftm' => 0, 'fta' => 0,
            'tgm' => 0, 'tga' => 0, 'orb' => 0, 'reb' => 0, 'ast' => $ast, 'stl' => 0, 'to' => 0, 'blk' => 0,
        ];

        $result = $this->converter->calculateRatings($statLine);

        $this->assertLessThanOrEqual(75, $result['rast']);
        $this->assertGreaterThan(0, $result['rast']);
    }

    /**
     * @param Ratings $ratings
     */
    #[DataProvider('guiFixtures')]
    public function testRoundTripWithinOnePoint(array $ratings, int $games, int $avgMin, int $pf, mixed ...$unused): void
    {
        $stats = $this->converter->calculateStats($ratings, $games, $avgMin, $pf);
        $back = $this->converter->calculateRatings([
            'g' => $stats['g'], 'min' => $stats['min'], 'fgm' => $stats['fgm'], 'fga' => $stats['fga'],
            'ftm' => $stats['ftm'], 'fta' => $stats['fta'], 'tgm' => $stats['tgm'], 'tga' => $stats['tga'],
            'orb' => $stats['orb'], 'reb' => $stats['reb'], 'ast' => $stats['ast'], 'stl' => $stats['stl'],
            'to' => $stats['to'], 'blk' => $stats['blk'],
        ]);

        foreach ($ratings as $key => $rating) {
            $this->assertEqualsWithDelta($rating, $back[$key], 1, $key);
        }
    }

    public function testCalculateRatingsZeroAttemptsGivesZeroPercentage(): void
    {
        $result = $this->converter->calculateRatings([
            'g' => 82, 'min' => 2788, 'fgm' => 300, 'fga' => 600, 'ftm' => 0, 'fta' => 0,
            'tgm' => 0, 'tga' => 0, 'orb' => 50, 'reb' => 300, 'ast' => 100, 'stl' => 40, 'to' => 120, 'blk' => 20,
        ]);

        $this->assertSame(0, $result['rftp']);
        $this->assertSame(0, $result['r3gp']);
        $this->assertSame(50, $result['r2gp']);
    }

    public function testCalculateRatingsScalesShortMinutesAndClampsAtBothEnds(): void
    {
        // 20 minutes per game: factor (20 + 72) / 96. rblk lands above 99 and rstl at 0.
        $result = $this->converter->calculateRatings([
            'g' => 10, 'min' => 200, 'fgm' => 21, 'fga' => 40, 'ftm' => 20, 'fta' => 30,
            'tgm' => 1, 'tga' => 4, 'orb' => 10, 'reb' => 40, 'ast' => 37, 'stl' => 0, 'to' => 10, 'blk' => 300,
        ]);

        $this->assertSame(
            ['r2ga' => 27, 'r2gp' => 56, 'rfta' => 48, 'rftp' => 67, 'r3ga' => 7, 'r3gp' => 25,
                'rorb' => 16, 'rdrb' => 43, 'rast' => 50, 'rstl' => 0, 'rtvr' => 81, 'rblk' => 99],
            $result,
        );
    }

    public function testCalculateRatingsWithNoGamesSkipsTheMpgFactor(): void
    {
        // g = 0 leaves the factor at 1.0. Turnovers far past the scale clamp rtvr to 0,
        // and a perfect 2-point line caps r2gp at 99.
        $result = $this->converter->calculateRatings([
            'g' => 0, 'min' => 1000, 'fgm' => 10, 'fga' => 10, 'ftm' => 1, 'fta' => 3,
            'tgm' => 0, 'tga' => 0, 'orb' => 50, 'reb' => 150, 'ast' => 100, 'stl' => 20, 'to' => 2000, 'blk' => 30,
        ]);

        $this->assertSame(
            ['r2ga' => 1, 'r2gp' => 99, 'rfta' => 1, 'rftp' => 33, 'r3ga' => 0, 'r3gp' => 0,
                'rorb' => 17, 'rdrb' => 30, 'rast' => 28, 'rstl' => 16, 'rtvr' => 0, 'rblk' => 15],
            $result,
        );
    }

    public function testCalculateRatingsRejectsZeroMinutes(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        $this->expectExceptionMessageIs('Stat line has no minutes');

        $this->converter->calculateRatings([
            'g' => 10, 'min' => 0, 'fgm' => 1, 'fga' => 2, 'ftm' => 1, 'fta' => 2,
            'tgm' => 0, 'tga' => 0, 'orb' => 1, 'reb' => 2, 'ast' => 1, 'stl' => 1, 'to' => 1, 'blk' => 1,
        ]);
    }

    #[DataProvider('outOfRangeAvgMin')]
    public function testCalculateStatsRejectsAvgMinOutsideRange(int $avgMin): void
    {
        $this->expectException(\InvalidArgumentException::class);

        $this->converter->calculateStats(
            $this->ratingsFromList([50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50]),
            82,
            $avgMin,
            0,
        );
    }

    public function testCalculateStatsAcceptsRangeBounds(): void
    {
        $ratings = $this->ratingsFromList([50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50]);

        $low = $this->converter->calculateStats($ratings, 82, PlrRookieDefaults::MIN_AVG_MIN, 0);
        $high = $this->converter->calculateStats($ratings, 82, PlrRookieDefaults::MAX_AVG_MIN, 0);

        $this->assertSame(82 * 24, $low['min']);
        $this->assertSame(82 * 48, $high['min']);
    }

    /**
     * @return array<string, array{int}>
     */
    public static function outOfRangeAvgMin(): array
    {
        return [
            'below minimum' => [PlrRookieDefaults::MIN_AVG_MIN - 1],
            'zero' => [0],
            'above maximum' => [PlrRookieDefaults::MAX_AVG_MIN + 1],
        ];
    }

    /**
     * @param list<int> $values r2ga r2gp rfta rftp r3ga r3gp rorb rdrb rast rstl rtvr rblk
     * @return Ratings
     */
    private function ratingsFromList(array $values): array
    {
        return [
            'r2ga' => $values[0], 'r2gp' => $values[1], 'rfta' => $values[2], 'rftp' => $values[3],
            'r3ga' => $values[4], 'r3gp' => $values[5], 'rorb' => $values[6], 'rdrb' => $values[7],
            'rast' => $values[8], 'rstl' => $values[9], 'rtvr' => $values[10], 'rblk' => $values[11],
        ];
    }

    /**
     * @return array<string, array{Ratings, int, int, int, StatLine, bool}>
     */
    public static function guiFixtures(): array
    {
        $fixtures = [
        'Juan Antonio San' => [
            ['r2ga' => 65, 'r2gp' => 51, 'rfta' => 47, 'rftp' => 79, 'r3ga' => 44, 'r3gp' => 44, 'rorb' => 18, 'rdrb' => 42, 'rast' => 86, 'rstl' => 46, 'rtvr' => 70, 'rblk' => 17],
            80,
            35,
            190,
            ['g' => 80, 'min' => 2800, 'fgm' => 738, 'fga' => 1494, 'ftm' => 314, 'fta' => 397, 'tgm' => 147, 'tga' => 336, 'orb' => 151, 'reb' => 544, 'ast' => 862, 'stl' => 159, 'to' => 209, 'blk' => 97],
            true,
        ],
        'Julius Erving' => [
            ['r2ga' => 92, 'r2gp' => 54, 'rfta' => 33, 'rftp' => 79, 'r3ga' => 3, 'r3gp' => 21, 'rorb' => 22, 'rdrb' => 74, 'rast' => 44, 'rstl' => 50, 'rtvr' => 47, 'rblk' => 28],
            80,
            35,
            302,
            ['g' => 80, 'min' => 2800, 'fgm' => 887, 'fga' => 1661, 'ftm' => 222, 'fta' => 281, 'tgm' => 6, 'tga' => 29, 'orb' => 183, 'reb' => 869, 'ast' => 446, 'stl' => 172, 'to' => 365, 'blk' => 157],
            true,
        ],
        'Gary Payton' => [
            ['r2ga' => 58, 'r2gp' => 55, 'rfta' => 39, 'rftp' => 72, 'r3ga' => 28, 'r3gp' => 30, 'rorb' => 12, 'rdrb' => 17, 'rast' => 64, 'rstl' => 55, 'rtvr' => 65, 'rblk' => 2],
            82,
            36,
            201,
            ['g' => 82, 'min' => 2952, 'fgm' => 669, 'fga' => 1320, 'ftm' => 251, 'fta' => 349, 'tgm' => 68, 'tga' => 228, 'orb' => 109, 'reb' => 282, 'ast' => 679, 'stl' => 199, 'to' => 256, 'blk' => 17],
            true,
        ],
        'Toni Kukoc' => [
            ['r2ga' => 53, 'r2gp' => 54, 'rfta' => 30, 'rftp' => 74, 'r3ga' => 37, 'r3gp' => 40, 'rorb' => 32, 'rdrb' => 34, 'rast' => 60, 'rstl' => 33, 'rtvr' => 62, 'rblk' => 4],
            62,
            35,
            86,
            ['g' => 62, 'min' => 2170, 'fgm' => 483, 'fga' => 953, 'ftm' => 147, 'fta' => 199, 'tgm' => 87, 'tga' => 219, 'orb' => 204, 'reb' => 452, 'ast' => 468, 'stl' => 89, 'to' => 204, 'blk' => 21],
            true,
        ],
        'arunas Jasikevi' => [
            ['r2ga' => 59, 'r2gp' => 49, 'rfta' => 37, 'rftp' => 79, 'r3ga' => 38, 'r3gp' => 45, 'rorb' => 15, 'rdrb' => 32, 'rast' => 66, 'rstl' => 29, 'rtvr' => 74, 'rblk' => 4],
            69,
            35,
            238,
            ['g' => 69, 'min' => 2415, 'fgm' => 557, 'fga' => 1159, 'ftm' => 214, 'fta' => 271, 'tgm' => 112, 'tga' => 251, 'orb' => 110, 'reb' => 370, 'ast' => 573, 'stl' => 87, 'to' => 157, 'blk' => 23],
            true,
        ],
        'Vern Mikkelsen' => [
            ['r2ga' => 53, 'r2gp' => 53, 'rfta' => 51, 'rftp' => 74, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 36, 'rdrb' => 71, 'rast' => 34, 'rstl' => 10, 'rtvr' => 54, 'rblk' => 73],
            74,
            35,
            57,
            ['g' => 74, 'min' => 2590, 'fgm' => 465, 'fga' => 883, 'ftm' => 295, 'fta' => 398, 'tgm' => 0, 'tga' => 6, 'orb' => 273, 'reb' => 882, 'ast' => 321, 'stl' => 34, 'to' => 294, 'blk' => 371],
            true,
        ],
        'Dan Issel' => [
            ['r2ga' => 83, 'r2gp' => 49, 'rfta' => 77, 'rftp' => 81, 'r3ga' => 1, 'r3gp' => 18, 'rorb' => 45, 'rdrb' => 62, 'rast' => 13, 'rstl' => 15, 'rtvr' => 73, 'rblk' => 5],
            83,
            39,
            323,
            ['g' => 83, 'min' => 3237, 'fgm' => 838, 'fga' => 1722, 'ftm' => 604, 'fta' => 746, 'tgm' => 3, 'tga' => 17, 'orb' => 424, 'reb' => 1091, 'ast' => 160, 'stl' => 62, 'to' => 219, 'blk' => 37],
            true,
        ],
        'Cedric Ceballos' => [
            ['r2ga' => 79, 'r2gp' => 47, 'rfta' => 33, 'rftp' => 71, 'r3ga' => 42, 'r3gp' => 43, 'rorb' => 30, 'rdrb' => 51, 'rast' => 23, 'rstl' => 22, 'rtvr' => 44, 'rblk' => 6],
            66,
            35,
            215,
            ['g' => 66, 'min' => 2310, 'fgm' => 657, 'fga' => 1422, 'ftm' => 165, 'fta' => 232, 'tgm' => 113, 'tga' => 264, 'orb' => 204, 'reb' => 596, 'ast' => 196, 'stl' => 64, 'to' => 318, 'blk' => 31],
            true,
        ],
        'Lionel Simmons' => [
            ['r2ga' => 59, 'r2gp' => 46, 'rfta' => 31, 'rftp' => 76, 'r3ga' => 22, 'r3gp' => 38, 'rorb' => 32, 'rdrb' => 56, 'rast' => 40, 'rstl' => 39, 'rtvr' => 55, 'rblk' => 29],
            73,
            35,
            263,
            ['g' => 73, 'min' => 2555, 'fgm' => 501, 'fga' => 1117, 'ftm' => 183, 'fta' => 241, 'tgm' => 59, 'tga' => 156, 'orb' => 240, 'reb' => 716, 'ast' => 371, 'stl' => 123, 'to' => 284, 'blk' => 148],
            true,
        ],
        'Mahmoud Abdul-Ra' => [
            ['r2ga' => 71, 'r2gp' => 47, 'rfta' => 35, 'rftp' => 96, 'r3ga' => 34, 'r3gp' => 41, 'rorb' => 10, 'rdrb' => 19, 'rast' => 53, 'rstl' => 26, 'rtvr' => 60, 'rblk' => 2],
            72,
            35,
            93,
            ['g' => 72, 'min' => 2520, 'fgm' => 630, 'fga' => 1372, 'ftm' => 257, 'fta' => 268, 'tgm' => 96, 'tga' => 235, 'orb' => 79, 'reb' => 243, 'ast' => 481, 'stl' => 82, 'to' => 249, 'blk' => 14],
            true,
        ],
        'Tyrone Hill' => [
            ['r2ga' => 41, 'r2gp' => 55, 'rfta' => 56, 'rftp' => 67, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 42, 'rdrb' => 53, 'rast' => 8, 'rstl' => 28, 'rtvr' => 79, 'rblk' => 11],
            76,
            35,
            193,
            ['g' => 76, 'min' => 2660, 'fgm' => 385, 'fga' => 707, 'ftm' => 300, 'fta' => 448, 'tgm' => 0, 'tga' => 7, 'orb' => 326, 'reb' => 795, 'ast' => 84, 'stl' => 93, 'to' => 141, 'blk' => 61],
            true,
        ],
        'Bo Kimble' => [
            ['r2ga' => 74, 'r2gp' => 44, 'rfta' => 44, 'rftp' => 86, 'r3ga' => 60, 'r3gp' => 37, 'rorb' => 22, 'rdrb' => 38, 'rast' => 17, 'rstl' => 54, 'rtvr' => 68, 'rblk' => 7],
            78,
            35,
            224,
            ['g' => 78, 'min' => 2730, 'fgm' => 729, 'fga' => 1727, 'ftm' => 312, 'fta' => 363, 'tgm' => 164, 'tga' => 444, 'orb' => 179, 'reb' => 527, 'ast' => 174, 'stl' => 181, 'to' => 217, 'blk' => 42],
            true,
        ],
        'Kendall Gill' => [
            ['r2ga' => 59, 'r2gp' => 46, 'rfta' => 22, 'rftp' => 83, 'r3ga' => 32, 'r3gp' => 36, 'rorb' => 25, 'rdrb' => 27, 'rast' => 55, 'rstl' => 44, 'rtvr' => 49, 'rblk' => 12],
            76,
            35,
            188,
            ['g' => 76, 'min' => 2660, 'fgm' => 544, 'fga' => 1234, 'ftm' => 149, 'fta' => 180, 'tgm' => 84, 'tga' => 234, 'orb' => 197, 'reb' => 440, 'ast' => 527, 'stl' => 144, 'to' => 334, 'blk' => 66],
            true,
        ],
        'Elden Campbell' => [
            ['r2ga' => 41, 'r2gp' => 50, 'rfta' => 29, 'rftp' => 62, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 43, 'rdrb' => 50, 'rast' => 10, 'rstl' => 23, 'rtvr' => 79, 'rblk' => 58],
            73,
            35,
            179,
            ['g' => 73, 'min' => 2555, 'fgm' => 336, 'fga' => 678, 'ftm' => 140, 'fta' => 226, 'tgm' => 0, 'tga' => 6, 'orb' => 320, 'reb' => 746, 'ast' => 99, 'stl' => 74, 'to' => 135, 'blk' => 292],
            true,
        ],
        'Tony Jackson' => [
            ['r2ga' => 21, 'r2gp' => 36, 'rfta' => 8, 'rftp' => 31, 'r3ga' => 10, 'r3gp' => 18, 'rorb' => 9, 'rdrb' => 39, 'rast' => 77, 'rstl' => 87, 'rtvr' => 77, 'rblk' => 1],
            67,
            35,
            58,
            ['g' => 67, 'min' => 2345, 'fgm' => 128, 'fga' => 391, 'ftm' => 19, 'fta' => 62, 'tgm' => 12, 'tga' => 68, 'orb' => 66, 'reb' => 372, 'ast' => 647, 'stl' => 249, 'to' => 136, 'blk' => 9],
            true,
        ],
        'Gianmarco Pozzec' => [
            ['r2ga' => 46, 'r2gp' => 48, 'rfta' => 30, 'rftp' => 83, 'r3ga' => 24, 'r3gp' => 35, 'rorb' => 11, 'rdrb' => 33, 'rast' => 77, 'rstl' => 34, 'rtvr' => 36, 'rblk' => 3],
            62,
            35,
            84,
            ['g' => 62, 'min' => 2170, 'fgm' => 357, 'fga' => 783, 'ftm' => 165, 'fta' => 199, 'tgm' => 50, 'tga' => 144, 'orb' => 74, 'reb' => 315, 'ast' => 599, 'stl' => 91, 'to' => 340, 'blk' => 16],
            true,
        ],
        'Loy Vaught' => [
            ['r2ga' => 42, 'r2gp' => 54, 'rfta' => 20, 'rftp' => 71, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 48, 'rdrb' => 65, 'rast' => 11, 'rstl' => 28, 'rtvr' => 74, 'rblk' => 6],
            72,
            35,
            165,
            ['g' => 72, 'min' => 2520, 'fgm' => 367, 'fga' => 685, 'ftm' => 111, 'fta' => 156, 'tgm' => 0, 'tga' => 6, 'orb' => 352, 'reb' => 896, 'ast' => 107, 'stl' => 88, 'to' => 164, 'blk' => 34],
            true,
        ],
        'Scott Williams' => [
            ['r2ga' => 53, 'r2gp' => 49, 'rfta' => 48, 'rftp' => 61, 'r3ga' => 2, 'r3gp' => 20, 'rorb' => 35, 'rdrb' => 49, 'rast' => 15, 'rstl' => 19, 'rtvr' => 74, 'rblk' => 15],
            38,
            35,
            112,
            ['g' => 38, 'min' => 1330, 'fgm' => 223, 'fga' => 460, 'ftm' => 117, 'fta' => 192, 'tgm' => 2, 'tga' => 10, 'orb' => 136, 'reb' => 353, 'ast' => 75, 'stl' => 32, 'to' => 86, 'blk' => 41],
            true,
        ],
        'Teresa Weathersp' => [
            ['r2ga' => 25, 'r2gp' => 55, 'rfta' => 36, 'rftp' => 65, 'r3ga' => 19, 'r3gp' => 32, 'rorb' => 9, 'rdrb' => 30, 'rast' => 61, 'rstl' => 76, 'rtvr' => 58, 'rblk' => 1],
            31,
            29,
            72,
            ['g' => 31, 'min' => 899, 'fgm' => 95, 'fga' => 193, 'ftm' => 64, 'fta' => 98, 'tgm' => 15, 'tga' => 47, 'orb' => 25, 'reb' => 116, 'ast' => 197, 'stl' => 83, 'to' => 93, 'blk' => 3],
            true,
        ],
        'Duane Causwell' => [
            ['r2ga' => 37, 'r2gp' => 51, 'rfta' => 23, 'rftp' => 65, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 42, 'rdrb' => 44, 'rast' => 14, 'rstl' => 23, 'rtvr' => 67, 'rblk' => 57],
            37,
            35,
            106,
            ['g' => 37, 'min' => 1295, 'fgm' => 157, 'fga' => 311, 'ftm' => 59, 'fta' => 91, 'tgm' => 0, 'tga' => 3, 'orb' => 158, 'reb' => 348, 'ast' => 68, 'stl' => 37, 'to' => 106, 'blk' => 145],
            true,
        ],
        'Earl Boykins' => [
            ['r2ga' => 50, 'r2gp' => 45, 'rfta' => 29, 'rftp' => 88, 'r3ga' => 34, 'r3gp' => 32, 'rorb' => 7, 'rdrb' => 16, 'rast' => 58, 'rstl' => 22, 'rtvr' => 78, 'rblk' => 0],
            82,
            35,
            84,
            ['g' => 82, 'min' => 2870, 'fgm' => 498, 'fga' => 1184, 'ftm' => 224, 'fta' => 254, 'tgm' => 85, 'tga' => 267, 'orb' => 65, 'reb' => 224, 'ast' => 599, 'stl' => 79, 'to' => 159, 'blk' => 5],
            true,
        ],
        'Felton Spencer' => [
            ['r2ga' => 37, 'r2gp' => 50, 'rfta' => 41, 'rftp' => 61, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 40, 'rdrb' => 58, 'rast' => 6, 'rstl' => 24, 'rtvr' => 67, 'rblk' => 32],
            80,
            35,
            91,
            ['g' => 80, 'min' => 2800, 'fgm' => 334, 'fga' => 674, 'ftm' => 212, 'fta' => 347, 'tgm' => 0, 'tga' => 7, 'orb' => 327, 'reb' => 867, 'ast' => 69, 'stl' => 84, 'to' => 230, 'blk' => 179],
            true,
        ],
        'Bimbo Coles' => [
            ['r2ga' => 40, 'r2gp' => 47, 'rfta' => 18, 'rftp' => 77, 'r3ga' => 28, 'r3gp' => 33, 'rorb' => 15, 'rdrb' => 19, 'rast' => 51, 'rstl' => 35, 'rtvr' => 62, 'rblk' => 4],
            79,
            35,
            141,
            ['g' => 79, 'min' => 2765, 'fgm' => 404, 'fga' => 923, 'ftm' => 119, 'fta' => 155, 'tgm' => 70, 'tga' => 213, 'orb' => 126, 'reb' => 306, 'ast' => 509, 'stl' => 120, 'to' => 260, 'blk' => 26],
            true,
        ],
        'Jud Buechler' => [
            ['r2ga' => 55, 'r2gp' => 47, 'rfta' => 7, 'rftp' => 66, 'r3ga' => 58, 'r3gp' => 40, 'rorb' => 20, 'rdrb' => 29, 'rast' => 25, 'rstl' => 31, 'rtvr' => 71, 'rblk' => 4],
            78,
            35,
            164,
            ['g' => 78, 'min' => 2730, 'fgm' => 621, 'fga' => 1387, 'ftm' => 42, 'fta' => 64, 'tgm' => 171, 'tga' => 429, 'orb' => 163, 'reb' => 430, 'ast' => 251, 'stl' => 105, 'to' => 197, 'blk' => 26],
            true,
        ],
        'Rumeal Robinson' => [
            ['r2ga' => 56, 'r2gp' => 43, 'rfta' => 29, 'rftp' => 57, 'r3ga' => 16, 'r3gp' => 35, 'rorb' => 16, 'rdrb' => 20, 'rast' => 68, 'rstl' => 48, 'rtvr' => 49, 'rblk' => 5],
            78,
            35,
            131,
            ['g' => 78, 'min' => 2730, 'fgm' => 462, 'fga' => 1098, 'ftm' => 138, 'fta' => 242, 'tgm' => 43, 'tga' => 123, 'orb' => 132, 'reb' => 319, 'ast' => 667, 'stl' => 161, 'to' => 343, 'blk' => 31],
            true,
        ],
        'Antonija Misura' => [
            ['r2ga' => 33, 'r2gp' => 44, 'rfta' => 37, 'rftp' => 79, 'r3ga' => 30, 'r3gp' => 29, 'rorb' => 26, 'rdrb' => 39, 'rast' => 44, 'rstl' => 36, 'rtvr' => 33, 'rblk' => 17],
            68,
            35,
            294,
            ['g' => 68, 'min' => 2380, 'fgm' => 279, 'fga' => 703, 'ftm' => 211, 'fta' => 267, 'tgm' => 56, 'tga' => 196, 'orb' => 183, 'reb' => 494, 'ast' => 379, 'stl' => 106, 'to' => 391, 'blk' => 83],
            true,
        ],
        'Anthony Bonner' => [
            ['r2ga' => 40, 'r2gp' => 46, 'rfta' => 22, 'rftp' => 57, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 37, 'rdrb' => 42, 'rast' => 22, 'rstl' => 41, 'rtvr' => 69, 'rblk' => 3],
            82,
            35,
            24,
            ['g' => 82, 'min' => 2870, 'fgm' => 339, 'fga' => 744, 'ftm' => 111, 'fta' => 195, 'tgm' => 0, 'tga' => 7, 'orb' => 311, 'reb' => 714, 'ast' => 233, 'stl' => 145, 'to' => 221, 'blk' => 22],
            true,
        ],
        'Shoni Schimmel' => [
            ['r2ga' => 22, 'r2gp' => 40, 'rfta' => 12, 'rftp' => 84, 'r3ga' => 72, 'r3gp' => 37, 'rorb' => 6, 'rdrb' => 26, 'rast' => 42, 'rstl' => 28, 'rtvr' => 56, 'rblk' => 2],
            85,
            35,
            76,
            ['g' => 85, 'min' => 2975, 'fgm' => 386, 'fga' => 1008, 'ftm' => 96, 'fta' => 114, 'tgm' => 214, 'tga' => 579, 'orb' => 59, 'reb' => 321, 'ast' => 453, 'stl' => 104, 'to' => 323, 'blk' => 17],
            true,
        ],
        'Gerald Glass' => [
            ['r2ga' => 72, 'r2gp' => 44, 'rfta' => 22, 'rftp' => 61, 'r3ga' => 16, 'r3gp' => 32, 'rorb' => 26, 'rdrb' => 49, 'rast' => 33, 'rstl' => 30, 'rtvr' => 66, 'rblk' => 12],
            70,
            35,
            32,
            ['g' => 70, 'min' => 2450, 'fgm' => 528, 'fga' => 1232, 'ftm' => 101, 'fta' => 166, 'tgm' => 35, 'tga' => 111, 'orb' => 188, 'reb' => 588, 'ast' => 295, 'stl' => 91, 'to' => 207, 'blk' => 61],
            true,
        ],
        'Steve Henson' => [
            ['r2ga' => 26, 'r2gp' => 45, 'rfta' => 17, 'rftp' => 90, 'r3ga' => 25, 'r3gp' => 33, 'rorb' => 6, 'rdrb' => 14, 'rast' => 45, 'rstl' => 42, 'rtvr' => 78, 'rblk' => 0],
            68,
            35,
            83,
            ['g' => 68, 'min' => 2380, 'fgm' => 235, 'fga' => 567, 'ftm' => 113, 'fta' => 126, 'tgm' => 54, 'tga' => 165, 'orb' => 47, 'reb' => 163, 'ast' => 387, 'stl' => 123, 'to' => 132, 'blk' => 4],
            true,
        ],
        'Tony Smith' => [
            ['r2ga' => 50, 'r2gp' => 46, 'rfta' => 24, 'rftp' => 71, 'r3ga' => 20, 'r3gp' => 35, 'rorb' => 22, 'rdrb' => 16, 'rast' => 25, 'rstl' => 29, 'rtvr' => 81, 'rblk' => 4],
            73,
            35,
            128,
            ['g' => 73, 'min' => 2555, 'fgm' => 426, 'fga' => 960, 'ftm' => 133, 'fta' => 188, 'tgm' => 50, 'tga' => 143, 'orb' => 167, 'reb' => 309, 'ast' => 235, 'stl' => 92, 'to' => 123, 'blk' => 24],
            true,
        ],
        'Willie Burton' => [
            ['r2ga' => 61, 'r2gp' => 45, 'rfta' => 37, 'rftp' => 78, 'r3ga' => 24, 'r3gp' => 30, 'rorb' => 24, 'rdrb' => 35, 'rast' => 19, 'rstl' => 31, 'rtvr' => 58, 'rblk' => 8],
            76,
            35,
            207,
            ['g' => 76, 'min' => 2660, 'fgm' => 518, 'fga' => 1211, 'ftm' => 233, 'fta' => 299, 'tgm' => 53, 'tga' => 177, 'orb' => 189, 'reb' => 502, 'ast' => 188, 'stl' => 102, 'to' => 276, 'blk' => 46],
            true,
        ],
        'Steve Scheffler' => [
            ['r2ga' => 23, 'r2gp' => 51, 'rfta' => 18, 'rftp' => 91, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 27, 'rdrb' => 40, 'rast' => 7, 'rstl' => 18, 'rtvr' => 91, 'rblk' => 4],
            71,
            35,
            157,
            ['g' => 71, 'min' => 2485, 'fgm' => 190, 'fga' => 379, 'ftm' => 126, 'fta' => 139, 'tgm' => 0, 'tga' => 6, 'orb' => 198, 'reb' => 531, 'ast' => 70, 'stl' => 57, 'to' => 60, 'blk' => 24],
            true,
        ],
        'Tate George' => [
            ['r2ga' => 53, 'r2gp' => 43, 'rfta' => 30, 'rftp' => 81, 'r3ga' => 3, 'r3gp' => 10, 'rorb' => 18, 'rdrb' => 26, 'rast' => 49, 'rstl' => 31, 'rtvr' => 56, 'rblk' => 2],
            57,
            35,
            81,
            ['g' => 57, 'min' => 1995, 'fgm' => 292, 'fga' => 696, 'ftm' => 147, 'fta' => 182, 'tgm' => 2, 'tga' => 21, 'orb' => 108, 'reb' => 284, 'ast' => 353, 'stl' => 77, 'to' => 216, 'blk' => 11],
            true,
        ],
        'Negele Knight' => [
            ['r2ga' => 49, 'r2gp' => 44, 'rfta' => 32, 'rftp' => 59, 'r3ga' => 24, 'r3gp' => 30, 'rorb' => 12, 'rdrb' => 17, 'rast' => 73, 'rstl' => 18, 'rtvr' => 48, 'rblk' => 5],
            74,
            35,
            154,
            ['g' => 74, 'min' => 2590, 'fgm' => 408, 'fga' => 984, 'ftm' => 149, 'fta' => 252, 'tgm' => 51, 'tga' => 172, 'orb' => 96, 'reb' => 248, 'ast' => 678, 'stl' => 59, 'to' => 331, 'blk' => 30],
            true,
        ],
        'Kevin Pritchard' => [
            ['r2ga' => 31, 'r2gp' => 52, 'rfta' => 28, 'rftp' => 78, 'r3ga' => 9, 'r3gp' => 9, 'rorb' => 3, 'rdrb' => 20, 'rast' => 67, 'rstl' => 16, 'rtvr' => 60, 'rblk' => 17],
            62,
            35,
            204,
            ['g' => 62, 'min' => 2170, 'fgm' => 231, 'fga' => 492, 'ftm' => 145, 'fta' => 186, 'tgm' => 5, 'tga' => 57, 'orb' => 24, 'reb' => 173, 'ast' => 522, 'stl' => 44, 'to' => 215, 'blk' => 75],
            true,
        ],
        'Pops Mensah-Bons' => [
            ['r2ga' => 40, 'r2gp' => 42, 'rfta' => 50, 'rftp' => 59, 'r3ga' => 1, 'r3gp' => 0, 'rorb' => 47, 'rdrb' => 48, 'rast' => 5, 'rstl' => 19, 'rtvr' => 73, 'rblk' => 11],
            61,
            35,
            82,
            ['g' => 61, 'min' => 2135, 'fgm' => 230, 'fga' => 559, 'ftm' => 190, 'fta' => 322, 'tgm' => 0, 'tga' => 11, 'orb' => 292, 'reb' => 634, 'ast' => 45, 'stl' => 51, 'to' => 144, 'blk' => 49],
            true,
        ],
        'Dwayne Schintziu' => [
            ['r2ga' => 44, 'r2gp' => 44, 'rfta' => 20, 'rftp' => 55, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 30, 'rdrb' => 58, 'rast' => 12, 'rstl' => 8, 'rtvr' => 59, 'rblk' => 39],
            79,
            35,
            100,
            ['g' => 79, 'min' => 2765, 'fgm' => 343, 'fga' => 787, 'ftm' => 94, 'fta' => 171, 'tgm' => 0, 'tga' => 7, 'orb' => 244, 'reb' => 777, 'ast' => 127, 'stl' => 30, 'to' => 280, 'blk' => 214],
            true,
        ],
        'A.J. English' => [
            ['r2ga' => 57, 'r2gp' => 46, 'rfta' => 26, 'rftp' => 71, 'r3ga' => 10, 'r3gp' => 6, 'rorb' => 15, 'rdrb' => 27, 'rast' => 41, 'rstl' => 14, 'rtvr' => 55, 'rblk' => 6],
            69,
            35,
            27,
            ['g' => 69, 'min' => 2415, 'fgm' => 408, 'fga' => 948, 'ftm' => 136, 'fta' => 192, 'tgm' => 4, 'tga' => 70, 'orb' => 110, 'reb' => 331, 'ast' => 359, 'stl' => 43, 'to' => 268, 'blk' => 32],
            true,
        ],
        'Jerrod Mustaf' => [
            ['r2ga' => 34, 'r2gp' => 47, 'rfta' => 21, 'rftp' => 63, 'r3ga' => 0, 'r3gp' => 0, 'rorb' => 26, 'rdrb' => 36, 'rast' => 14, 'rstl' => 13, 'rtvr' => 62, 'rblk' => 9],
            65,
            35,
            116,
            ['g' => 65, 'min' => 2275, 'fgm' => 235, 'fga' => 505, 'ftm' => 93, 'fta' => 148, 'tgm' => 0, 'tga' => 6, 'orb' => 175, 'reb' => 450, 'ast' => 120, 'stl' => 38, 'to' => 214, 'blk' => 44],
            true,
        ],
        'Greg Foster' => [
            ['r2ga' => 33, 'r2gp' => 48, 'rfta' => 20, 'rftp' => 70, 'r3ga' => 1, 'r3gp' => 0, 'rorb' => 31, 'rdrb' => 43, 'rast' => 10, 'rstl' => 9, 'rtvr' => 68, 'rblk' => 13],
            66,
            35,
            172,
            ['g' => 66, 'min' => 2310, 'fgm' => 236, 'fga' => 504, 'ftm' => 100, 'fta' => 143, 'tgm' => 0, 'tga' => 12, 'orb' => 210, 'reb' => 542, 'ast' => 89, 'stl' => 27, 'to' => 184, 'blk' => 62],
            false,
        ],

        ];

        $exact = count(array_filter($fixtures, static fn (array $fixture): bool => $fixture[5]));
        if ($exact !== self::EXPECTED_EXACT_FIXTURES) {
            throw new \LogicException(sprintf('Expected %d exact fixtures, found %d', self::EXPECTED_EXACT_FIXTURES, $exact));
        }

        return $fixtures;
    }
}
